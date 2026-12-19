"""yt-dlp 메타데이터·자막·클립 다운로드와 ffprobe 유틸."""

from __future__ import annotations

import json
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from . import config

BOT_CHECK_HINT = (
    "YouTube가 이 네트워크를 봇으로 판단했습니다. "
    "INTERVIEW_REELS_COOKIES 환경변수에 cookies.txt 경로를 넣거나, "
    "INTERVIEW_REELS_COOKIES_FROM_BROWSER=chrome 처럼 로그인된 브라우저를 지정하면 통과합니다. "
    "또는 이미 내려받은 영상 파일 경로(.mp4)를 url 대신 넘겨도 됩니다."
)


class MediaError(RuntimeError):
    def __init__(self, code: str, message: str, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint

    def as_dict(self) -> dict[str, Any]:
        d = {"ok": False, "error": self.code, "message": self.message}
        if self.hint:
            d["hint"] = self.hint
        return d


# ---------------------------------------------------------------- yt-dlp


def _ytdlp_opts(extra: dict | None = None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "socket_timeout": 30,
        "retries": 3,
        "extractor_retries": 2,
        "cachedir": False,
    }
    opts.update(config.ytdlp_cookie_opts())
    if extra:
        opts.update(extra)
    return opts


def _hint_for(exc: Exception) -> tuple[str, str | None]:
    text = str(exc)
    low = text.lower()
    if "sign in to confirm" in low or "not a bot" in low:
        return "YOUTUBE_BOT_CHECK", BOT_CHECK_HINT
    if "private video" in low or "members-only" in low:
        return "VIDEO_PRIVATE", "비공개·멤버십 전용 영상입니다. 공개 영상 URL을 쓰세요."
    if "video unavailable" in low:
        return "VIDEO_UNAVAILABLE", "삭제·지역 제한된 영상일 수 있습니다. 다른 영상을 고르세요."
    if "unsupported url" in low:
        return "UNSUPPORTED_URL", "yt-dlp가 지원하지 않는 URL입니다. YouTube·Vimeo 등 영상 페이지 URL을 쓰세요."
    if "timed out" in low or "timeout" in low:
        return "TIMEOUT", "네트워크가 느립니다. 잠시 뒤 다시 시도하세요."
    return "YTDLP_ERROR", None


def _import_ytdlp():
    try:
        import yt_dlp  # noqa: F401
    except ImportError as exc:  # pragma: no cover
        raise MediaError(
            "YTDLP_MISSING",
            "yt-dlp가 설치되어 있지 않습니다.",
            "pip install -U 'yt-dlp[default]' 로 설치한 뒤 다시 시도하세요.",
        ) from exc
    return yt_dlp


def fetch_info(url: str) -> dict[str, Any]:
    """영상 메타데이터(제목·채널·업로드일·길이·자막 트랙 등)를 가져온다."""
    local = _as_local_path(url)
    if local is not None:
        p = probe(local)
        mtime = local.stat().st_mtime
        import datetime as _dt

        return {
            "id": local.stem,
            "webpage_url": str(local),
            "title": local.name,
            "uploader": "local file",
            "duration": p["duration_sec"],
            "timestamp": int(mtime),
            "formats": [{"height": p["height"]}],
            "subtitles": {},
            "automatic_captions": {},
            "extractor": "local",
        }
    yt_dlp = _import_ytdlp()
    try:
        with yt_dlp.YoutubeDL(_ytdlp_opts()) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        code, hint = _hint_for(exc)
        raise MediaError(code, str(exc).splitlines()[0][:500], hint) from exc
    if info.get("_type") == "playlist":
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            raise MediaError("EMPTY_PLAYLIST", "재생목록에서 영상을 찾지 못했습니다.")
        info = entries[0]
    if not info.get("duration"):  # 직접 mp4/webm 링크는 길이를 안 알려준다 → ffprobe로 보충
        try:
            proc = run([config.FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=height",
                        "-of", "json", url], timeout=45)
            meta = json.loads(proc.stdout or "{}")
            dur = float((meta.get("format") or {}).get("duration") or 0)
            if dur:
                info["duration"] = dur
            heights = [s.get("height") for s in (meta.get("streams") or []) if s.get("height")]
            if heights:
                info.setdefault("formats", []).append({"height": max(heights)})
        except Exception:
            pass
    return info


def normalize_info(info: dict[str, Any]) -> dict[str, Any]:
    """inspect_video 응답용으로 요약."""
    upload_date = info.get("upload_date")  # YYYYMMDD
    iso_date = None
    if upload_date and re.fullmatch(r"\d{8}", upload_date):
        iso_date = f"{upload_date[0:4]}-{upload_date[4:6]}-{upload_date[6:8]}"
    timestamp = info.get("timestamp") or info.get("release_timestamp")
    published_iso = None
    if timestamp:
        import datetime as _dt

        try:
            published_iso = _dt.datetime.fromtimestamp(int(timestamp), _dt.timezone.utc).isoformat()
        except Exception:
            published_iso = None

    subs = info.get("subtitles") or {}
    autos = info.get("automatic_captions") or {}
    chapters = [
        {"start": round(float(c.get("start_time") or 0), 2), "title": (c.get("title") or "").strip()}
        for c in (info.get("chapters") or [])
        if isinstance(c, dict)
    ]
    heights = [
        f.get("height") for f in (info.get("formats") or []) if isinstance(f, dict) and f.get("height")
    ]
    return {
        "ok": True,
        "url": info.get("webpage_url") or info.get("original_url"),
        "video_id": info.get("id"),
        "title": info.get("title"),
        "channel": info.get("uploader") or info.get("channel"),
        "channel_id": info.get("channel_id"),
        "channel_url": info.get("channel_url") or info.get("uploader_url"),
        "upload_date": iso_date,
        "published_at": published_iso,
        "duration_sec": round(float(info.get("duration") or 0), 2),
        "duration_hms": _hms(info.get("duration") or 0),
        "view_count": info.get("view_count"),
        "like_count": info.get("like_count"),
        "comment_count": info.get("comment_count"),
        "description": (info.get("description") or "")[:1200],
        "tags": (info.get("tags") or [])[:20],
        "chapters": chapters,
        "thumbnail": info.get("thumbnail"),
        "max_height": max(heights) if heights else None,
        "has_manual_subtitles": bool(subs),
        "manual_subtitle_langs": sorted(subs.keys()),
        "auto_caption_langs": sorted(autos.keys())[:60],
        "language": info.get("language"),
        "is_live": info.get("is_live"),
        "live_status": info.get("live_status"),
        "age_limit": info.get("age_limit"),
        "extractor": info.get("extractor_key") or info.get("extractor"),
    }


# ------------------------------------------------------------- subtitles

_SUB_PRIORITY = ("json3", "srv3", "vtt", "srt", "ttml")


def pick_subtitle_track(info: dict[str, Any], lang: str = "en") -> dict[str, Any] | None:
    """lang에 맞는 자막 트랙을 고른다. 수동 자막 우선, 없으면 자동 자막."""
    manual = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    want = (lang or "").lower().strip() or "en"

    def langs_matching(container: dict[str, Any]) -> list[str]:
        keys = list(container.keys())
        exact = [k for k in keys if k.lower() == want]
        prefix = [k for k in keys if k.lower().split("-")[0] == want.split("-")[0] and k not in exact]
        if want == "en":
            # 자동 자막에는 en-orig(원어) 트랙이 흔하다
            prefix += [k for k in keys if k.lower() in ("en-orig",) and k not in exact and k not in prefix]
        return exact + prefix

    for is_auto, container in ((False, manual), (True, auto)):
        for key in langs_matching(container):
            formats = container.get(key) or []
            best = None
            for ext in _SUB_PRIORITY:
                for f in formats:
                    if (f.get("ext") or "").lower() == ext and f.get("url"):
                        best = f
                        break
                if best:
                    break
            if best is None and formats:
                f = formats[0]
                if f.get("url"):
                    best = f
            if best:
                return {
                    "lang": key,
                    "ext": (best.get("ext") or "vtt").lower(),
                    "url": best["url"],
                    "is_auto": is_auto,
                }
    return None


def download_text(url: str, timeout: float | None = None) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout or max(30.0, config.HTTP_TIMEOUT)) as resp:
        raw = resp.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", "ignore")


# --------------------------------------------------------------------- clip

_PREFERRED_FORMAT = "bv*[height<=1080][vcodec^=avc1]+ba[acodec^=mp4a]/bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b"


def download_clip(url: str, start_sec: float, end_sec: float, workdir: Path) -> Path:
    """start~end 구간만 내려받아 mp4로 만든다. 로컬 파일 경로면 그대로 복사."""
    local = _as_local_path(url)
    if local is not None:
        if start_sec <= 0 and end_sec >= _probe_duration(local) - 0.05:
            return local
        out = workdir / "clip_src.mp4"
        run_ffmpeg(
            [
                "-ss", f"{start_sec:.3f}",
                "-to", f"{end_sec:.3f}",
                "-i", str(local),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(out),
            ]
        )
        return out

    yt_dlp = _import_ytdlp()
    outtmpl = str(workdir / "source.%(ext)s")

    def _range(info_dict, ctx):  # noqa: ANN001
        return [{"start_time": float(start_sec), "end_time": float(end_sec)}]

    opts = _ytdlp_opts(
        {
            "skip_download": False,
            "format": _PREFERRED_FORMAT,
            "outtmpl": outtmpl,
            "merge_output_format": "mp4",
            "download_ranges": _range,
            "force_keyframes_at_cuts": True,
            "overwrites": True,
            "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
        }
    )
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as exc:
        code, hint = _hint_for(exc)
        raise MediaError(code, str(exc).splitlines()[0][:500], hint) from exc

    candidates = sorted(workdir.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
    for c in candidates:
        if c.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov"):
            return c
    raise MediaError("DOWNLOAD_FAILED", "구간 다운로드 결과 파일을 찾지 못했습니다.")


def _as_local_path(url: str) -> Path | None:
    text = (url or "").strip()
    if text.startswith("file://"):
        text = text[7:]
    if re.match(r"^(https?|ytsearch\d*):", text):
        return None
    p = Path(text).expanduser()
    if p.exists() and p.is_file():
        return p
    return None


# ------------------------------------------------------------------ ffmpeg


def run(cmd: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-1500:]
        raise MediaError("FFMPEG_ERROR", f"{Path(cmd[0]).name} 실패: {tail}")
    return proc


def run_ffmpeg(args: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    return run([config.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], timeout=timeout)


def probe(path: Path) -> dict[str, Any]:
    proc = run(
        [
            config.FFPROBE, "-v", "error",
            "-print_format", "json",
            "-show_format", "-show_streams", str(path),
        ]
    )
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    fmt = data.get("format") or {}
    fps = None
    rate = video.get("avg_frame_rate") or video.get("r_frame_rate")
    if rate and rate != "0/0" and "/" in rate:
        num, den = rate.split("/")
        if float(den):
            fps = round(float(num) / float(den), 3)
    return {
        "duration_sec": round(float(fmt.get("duration") or video.get("duration") or 0), 3),
        "size_bytes": int(fmt.get("size") or 0),
        "width": video.get("width"),
        "height": video.get("height"),
        "video_codec": video.get("codec_name"),
        "pix_fmt": video.get("pix_fmt"),
        "fps": fps,
        "audio_codec": audio.get("codec_name"),
        "has_audio": bool(audio),
        "sample_rate": audio.get("sample_rate"),
    }


def _probe_duration(path: Path) -> float:
    try:
        return probe(path)["duration_sec"]
    except Exception:
        return 0.0


def extract_frame(video: Path, at_sec: float, out: Path) -> Path:
    run_ffmpeg(["-ss", f"{max(0.0, at_sec):.3f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out)])
    return out


def _hms(seconds: float) -> str:
    seconds = max(0, int(round(float(seconds or 0))))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

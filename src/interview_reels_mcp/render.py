"""매거진 릴스 렌더: 구간 다운로드 → 세로 크롭 → 헤더·자막 번인 → 검증."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from PIL import Image

from . import config, media, overlays

RATIOS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
}

# 화면 스타일 프리셋
#   magazine = 2줄 설명형 매거진 헤더(기본)
#   comedy   = 1줄 밈/리액션 제목(스포일러·설명조 금지)
STYLE_MAGAZINE = "magazine"
STYLE_COMEDY = "comedy"
COMEDY_STYLE_ALIASES = {"comedy", "comedy_funny"}
MAGAZINE_STYLE_ALIASES = {"magazine", "editorial", "note", "default", "band", "top", ""}
DEFAULT_BRAND = overlays.DEFAULT_BRAND
# 코미디 클립 길이(초): 15~30초, 최대 35초
COMEDY_MIN_SEC = 15.0
COMEDY_MAX_SEC = 35.0


def resolve_style(style: str | None = None, category: str | None = None, brand: str | None = None) -> tuple[str, list[str]]:
    """style/category/brand로 화면 스타일을 고른다. (style, warnings)

    "comedy"(또는 category="comedy_funny", brand="comedy") → 1줄 밈 제목 코미디 프리셋,
    그 외는 매거진 양식. 명시적으로 style="magazine"을 주면 brand="comedy"여도 매거진.
    """
    warnings: list[str] = []
    raw = (style or "auto").strip().lower()
    cat = (category or "").strip().lower()
    br = (brand or "").strip().lower()
    if raw in COMEDY_STYLE_ALIASES:
        return STYLE_COMEDY, warnings
    if raw in MAGAZINE_STYLE_ALIASES and raw not in ("auto",):
        return STYLE_MAGAZINE, warnings
    if raw not in ("auto",):
        warnings.append(f"style='{style}'는 없는 값입니다. brand·category 기준으로 골랐습니다.")
    if cat in COMEDY_STYLE_ALIASES or br == "comedy":
        return STYLE_COMEDY, warnings
    return STYLE_MAGAZINE, warnings


def comedy_length_warnings(duration: float) -> list[str]:
    """코미디 클립 길이 검사(15~30초, 최대 35초)."""
    out: list[str] = []
    dur = float(duration)
    if dur < COMEDY_MIN_SEC:
        out.append(
            f"코미디 프리셋은 15~30초 클립입니다(요청 {dur:.1f}초). 바로 터지는 대목부터 {COMEDY_MIN_SEC:.0f}초 이상으로 자르세요."
        )
    elif dur > COMEDY_MAX_SEC:
        out.append(
            f"코미디 프리셋은 최대 {COMEDY_MAX_SEC:.0f}초입니다(요청 {dur:.1f}초). 펀치라인 직후에서 끊으세요."
        )
    return out


def _slug(text: str, limit: int = 42) -> str:
    base = re.sub(r"[^\w가-힣]+", "-", (text or "reel")).strip("-")
    return (base[:limit] or "reel").lower()


def _normalize_cues(raw: Any, time_base: str, clip_start: float, clip_end: float) -> list[dict[str, Any]]:
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise media.MediaError(
                "BAD_SUBTITLES",
                f"subtitles_json을 JSON으로 읽지 못했습니다: {exc}",
                '예: [{"start":0.0,"end":3.2,"text":"..."}]',
            ) from exc
    else:
        data = raw
    if isinstance(data, dict):
        data = data.get("subtitles") or data.get("cues") or []
    if not isinstance(data, list):
        raise media.MediaError("BAD_SUBTITLES", "subtitles_json은 배열이어야 합니다.")

    cues: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or item.get("line") or "").strip()
        if not text:
            continue
        try:
            start = float(item.get("start", item.get("start_sec", 0)))
            end = float(item.get("end", item.get("end_sec", start + 2.0)))
        except (TypeError, ValueError):
            continue
        if time_base == "source":
            start -= clip_start
            end -= clip_start
        if end <= 0:
            continue
        cues.append({"start": max(0.0, start), "end": max(end, start + 0.3), "text": text})
    cues.sort(key=lambda c: c["start"])
    return cues


def render_magazine_reel(
    url: str,
    start_sec: float,
    end_sec: float,
    headline: str = "",
    subtitles_json: Any = "[]",
    brand: str = DEFAULT_BRAND,
    output_dir: str | None = None,
    ratio: str = "9:16",
    kicker: str | None = None,
    brand_label: str | None = None,
    accent_color: str | None = None,
    source_label: str | None = None,
    focus_x: float = 0.5,
    focus_y: float = 0.42,
    subtitle_style: str | None = None,
    time_base: str = "clip",
    fps: int = 30,
    fade: bool = True,
    fade_in: bool = False,
    normalize_audio: bool = True,
    accent_rule: bool = True,
    keep_work: bool = False,
    headline_mode: str = "top",
    headline_sec: float = 2.2,
    frame_mode: str = "band",
    date_label: str | None = None,
    credit: str | None = None,
    band_fit: str = "cover",
    style: str = "auto",
    category: str | None = None,
) -> dict[str, Any]:
    """매거진 릴스 렌더.

    frame_mode="band"(기본): 검은 매거진 캔버스 + 상단 마스트헤드 + 중단 1080x608 영상 밴드
    + 밴드 안쪽 한국어 자막 + 우측 크레딧. 0.0초 페이드인 없음(trim 0.06s만).
    frame_mode="top": 영상 풀블리드 위 상단 헤더(기존 방식, headline_mode 사용).
    frame_mode="none": 영상 + 하단 자막만.

    style="comedy"(또는 category="comedy_funny", brand="comedy")이면 코미디 프리셋:
    마스트헤드는 그대로 두고 제목만 '코난 레전드 ㅋㅋ'처럼 1줄 밈/리액션으로 크게 넣는다.
    """
    visual_style, style_warnings = resolve_style(style, category, brand)
    comedy = visual_style == STYLE_COMEDY
    mode = (frame_mode or "band").strip().lower()
    if mode not in {"band", "top", "none"}:
        mode = "band"
    if mode == "band":
        return _render_band_frame(
            url=url, start_sec=start_sec, end_sec=end_sec, headline=headline,
            subtitles_json=subtitles_json, brand=brand, output_dir=output_dir,
            ratio=ratio, kicker=kicker, brand_label=brand_label,
            accent_color=accent_color, source_label=source_label,
            subtitle_style=subtitle_style, time_base=time_base, fps=fps,
            fade=fade, fade_in=fade_in, normalize_audio=normalize_audio,
            keep_work=keep_work, date_label=date_label, credit=credit,
            band_fit=band_fit, comedy=comedy, style_warnings=style_warnings,
        )
    if mode == "none":
        headline_mode = "none"
    subtitle_style = subtitle_style or "outline"
    t0 = time.time()
    ratio = ratio if ratio in RATIOS else "9:16"
    w, h = RATIOS[ratio]
    start_sec = max(0.0, float(start_sec))
    end_sec = float(end_sec)
    if end_sec <= start_sec:
        raise media.MediaError("BAD_RANGE", "end_sec는 start_sec보다 커야 합니다.")
    want_dur = end_sec - start_sec
    if want_dur < 1.0:
        raise media.MediaError("BAD_RANGE", "클립 길이는 1초 이상이어야 합니다.")
    warnings: list[str] = style_warnings[:]
    if want_dur > 120:
        warnings.append(f"클립이 {want_dur:.0f}초로 깁니다. 릴스는 20~60초가 적당합니다.")
    if comedy:
        warnings.append(
            "코미디 프리셋(1줄 밈 제목)은 frame_mode='band'(9:16) 전용입니다. "
            "지금은 매거진 헤더로 렌더했습니다."
        )
        warnings.extend(comedy_length_warnings(want_dur))
        warnings.extend(overlays.comedy_title_warnings(headline))

    headline_mode = (headline_mode or "none").strip().lower()
    if headline_mode not in {"none", "intro_2s", "top"}:
        warnings.append(
            f"headline_mode='{headline_mode}'는 없는 값입니다. 'none'으로 렌더했습니다."
        )
        headline_mode = "none"
    if headline_mode == "none" and headline:
        warnings.append("headline_mode='none'이라 헤드라인은 화면에 넣지 않았습니다(본문 글에 넣으세요).")
    if headline_mode == "top" and not headline and not kicker:
        warnings.append("headline_mode='top'인데 헤드라인·키커가 없어 상단에는 브랜드 라벨만 들어갑니다.")

    preset = overlays.BRAND_PRESETS.get((brand or "").lower(), overlays.BRAND_PRESETS[DEFAULT_BRAND])
    label = brand_label if brand_label is not None else preset["label"]
    accent = accent_color or preset["accent"]

    out_root = Path(output_dir).expanduser() if output_dir else config.output_root()
    out_root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}_{_slug(headline or (label or 'reel'))}_{ratio.replace(':', 'x')}"

    workdir = Path(tempfile.mkdtemp(prefix=".work_", dir=str(out_root)))
    try:
        source = media.download_clip(url, start_sec, end_sec, workdir)
        src_probe = media.probe(source)
        clip_dur = src_probe["duration_sec"] or want_dur
        if clip_dur + 0.4 < want_dur:
            warnings.append(
                f"요청 구간 {want_dur:.1f}초보다 실제 받은 클립이 {clip_dur:.1f}초입니다(키프레임/영상 끝)."
            )
        effective_dur = min(want_dur, clip_dur) if clip_dur else want_dur

        cues = _normalize_cues(subtitles_json, time_base, start_sec, end_sec)
        cues = [c for c in cues if c["start"] < effective_dur]
        if not cues:
            warnings.append("자막이 없습니다. 자막 없이 영상만 렌더했습니다.")

        # full-bleed 기본: 영상이 화면을 꽉 차고, 위쪽은 어둡히지 않는다.
        if headline_mode == "top":
            grad = overlays.gradient(w, h, top_alpha=190, bottom_alpha=225, bottom_start=0.56)
        else:
            grad = overlays.gradient(w, h, top_alpha=0, bottom_alpha=200, bottom_start=0.60)
        grad_path = workdir / "gradient.png"
        grad.save(grad_path)

        header_path = None
        layout: dict[str, Any] = {}
        if headline_mode != "none":
            header, layout = overlays.header_overlay(
                w, h, headline, label or "", accent,
                kicker=kicker, source_label=source_label, accent_rule=accent_rule,
                top_scrim=headline_mode == "intro_2s",
            )
            header_path = workdir / "header.png"
            header.save(header_path)

        ass_path = None
        if cues and subtitle_style != "none":
            ass_text = overlays.build_ass(cues, w, h, style=subtitle_style)
            ass_path = workdir / "subs.ass"
            ass_path.write_text(ass_text, encoding="utf-8")
            # 렌더에 쓰이는 폰트가 fontsdir에 있어야 libass가 찾는다
            shutil.copy(config.FONT_SUBTITLE, workdir / config.FONT_SUBTITLE.name)

        out_path = out_root / f"{name}.mp4"
        cmd_inputs: list[str] = ["-i", str(source), "-loop", "1", "-framerate", str(fps), "-i", str(grad_path)]
        if header_path is not None:
            cmd_inputs += ["-loop", "1", "-framerate", str(fps), "-i", str(header_path)]

        # 인물 중심 구도: 세로로 자를 때 focus_x/focus_y 위치를 유지
        fx = min(max(float(focus_x), 0.0), 1.0)
        fy = min(max(float(focus_y), 0.0), 1.0)
        crop = (
            f"scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}:(iw-{w})*{fx:.4f}:(ih-{h})*{fy:.4f},setsar=1"
        )
        if fps:
            crop += f",fps={int(fps)}"

        filters = [f"[0:v]{crop},format=yuv420p[base]", "[base][1:v]overlay=0:0[g]"]
        last = "g"
        if header_path is not None:
            if headline_mode == "intro_2s":
                # 상단 헤드라인은 인트로에서만 잠깐 떴다가 부드럽게 사라진다 (0.0초 커버는 영상 그대로).
                hold = max(0.4, float(headline_sec))
                fade_out_st = max(0.3, hold - 0.45)
                filters.append(
                    f"[2:v]format=rgba,"
                    f"fade=t=in:st=0:d=0.25:alpha=1,"
                    f"fade=t=out:st={fade_out_st:.2f}:d=0.45:alpha=1[hdr]"
                )
                filters.append(f"[{last}][hdr]overlay=0:0[h]")
            else:
                filters.append(f"[{last}][2:v]overlay=0:0[h]")
            last = "h"
        if ass_path is not None:
            fontsdir = _escape_filter_path(str(config.FONT_DIR))
            filters.append(f"[{last}]ass={_escape_filter_path(str(ass_path))}:fontsdir={fontsdir}[s]")
            last = "s"
        if fade or fade_in:
            parts = []
            if fade_in:
                # 인스타 그리드 커버는 0.0초 프레임을 쓴다. 켜면 커버가 검게 나간다.
                parts.append("fade=t=in:st=0:d=0.22")
                warnings.append("fade_in=True: 인스타 피드 커버(0.0초)가 검은 화면으로 나갑니다.")
            if fade:
                fade_out = max(0.0, effective_dur - 0.30)
                parts.append(f"fade=t=out:st={fade_out:.3f}:d=0.30")
            filters.append(f"[{last}]{','.join(parts)}[f]")
            last = "f"
        if last != "v":
            # 그라데이션·PNG 오버레이 뒤에는 full-range(yuvj420p)로 떨어지므로
            # 인스타 표준(limited range yuv420p)으로 되돌린다.
            filters.append(f"[{last}]scale=out_range=tv,format=yuv420p[v]")

        cmd = [*cmd_inputs, "-filter_complex", ";".join(filters), "-map", "[v]"]
        if src_probe["has_audio"]:
            cmd += ["-map", "0:a:0"]
            if normalize_audio:
                cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
            cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        else:
            warnings.append("원본에 오디오 스트림이 없습니다.")
        cmd += [
            "-c:v", "libx264", "-preset", "medium", "-crf", "19",
            "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
            "-t", f"{effective_dur:.3f}",
            "-movflags", "+faststart",
            str(out_path),
        ]
        media.run_ffmpeg(cmd, timeout=1800)

        probe = media.probe(out_path)
        checks = _validate(probe, w, h, effective_dur, want_audio=src_probe["has_audio"])

        # 인스타는 0.0초 프레임을 그리드 커버로 쓴다 → 첫 프레임이 선명한지 검사.
        cover = out_root / f"{name}_cover_0s.png"
        media.extract_frame(out_path, 0.0, cover)
        cover_luma = _mean_luma(cover)
        checks.append({
            "check": "cover_first_frame",
            "ok": cover_luma >= 32,
            "detail": f"0.0초 평균 밝기 {cover_luma:.0f}/255",
            **({"fix": "fade_in=False로 두거나 0.0초가 밝은 장면에서 시작하게 start_sec을 옮기세요."} if cover_luma < 32 else {}),
        })
        if cover_luma < 32:
            warnings.append(
                f"0.0초 첫 프레임이 어둡습니다(평균 밝기 {cover_luma:.0f}/255). 인스타 그리드 커버가 검게 나갈 수 있습니다."
            )
        for c in checks:
            if not c["ok"]:
                warnings.append(c["detail"])

        preview = out_root / f"{name}_preview.png"
        media.extract_frame(out_path, min(max(effective_dur * 0.35, 0.4), effective_dur - 0.2), preview)
        sheet = _contact_sheet(out_path, out_root / f"{name}_preview_sheet.png", effective_dur)

        result = {
            "ok": True,
            "out_mp4": str(out_path),
            "preview_frame": str(preview),
            "cover_frame": str(cover),
            "preview_sheet": str(sheet),
            "ratio": ratio,
            "resolution": f"{w}x{h}",
            "requested_range": {"start_sec": start_sec, "end_sec": end_sec, "duration_sec": round(want_dur, 2)},
            "rendered_duration_sec": probe["duration_sec"],
            "size_mb": round(probe["size_bytes"] / 1e6, 2),
            "brand": brand,
            "brand_label": label,
            "accent": accent,
            "headline": headline,
            "frame_mode": mode,
            "style": visual_style,
            "comedy": comedy,
            "headline_mode": headline_mode,
            "headline_layout": layout,
            "subtitle_cues": len(cues),
            "subtitle_style": subtitle_style,
            "cover_luma_0s": round(cover_luma, 1),
            "has_audio": probe["has_audio"],
            "probe": probe,
            "checks": checks,
            "warnings": warnings,
            "elapsed_sec": round(time.time() - t0, 2),
        }
        return result
    finally:
        if keep_work:
            pass
        else:
            shutil.rmtree(workdir, ignore_errors=True)


BAND_TRIM_START = 0.06  # 오버레이 체인에서 0.0초가 검게 되는 것을 막는 선행 트림(검증된 값)
BAND_CUE_BATCH = 18     # 자막 PNG 오버레이를 한 ffmpeg 패스에 넣는 최대 개수(넘으면 단계별 합성)


def _render_band_frame(
    url: str,
    start_sec: float,
    end_sec: float,
    headline: str = "",
    subtitles_json: Any = "[]",
    brand: str = DEFAULT_BRAND,
    output_dir: str | None = None,
    ratio: str = "9:16",
    kicker: str | None = None,
    brand_label: str | None = None,
    accent_color: str | None = None,
    source_label: str | None = None,
    subtitle_style: str | None = None,
    time_base: str = "clip",
    fps: int = 30,
    fade: bool = True,
    fade_in: bool = False,
    normalize_audio: bool = True,
    keep_work: bool = False,
    date_label: str | None = None,
    credit: str | None = None,
    band_fit: str = "cover",
    comedy: bool = False,
    style_warnings: list[str] | None = None,
) -> dict[str, Any]:
    """9:16 매거진 밴드 프레임 렌더.

    상단 여백 마스트헤드 + 중단 1080x608 영상 밴드 + 밴드 안쪽 한국어 자막 + 우측 크레딧.
    0.0초 페이드인은 넣지 않고, 오버레이 체인 첫 프레임 검게 되는 문제를 막기 위해
    영상·오디오를 0.06초만 앞에서 잘라 쓴다.

    comedy=True면 코미디 프리셋: 마스트헤드는 그대로, 제목만 1줄 밈/리액션(스포일러·설명조 금지),
    클립 길이는 15~30초(최대 35초)를 권장한다.
    """
    t0 = time.time()
    ratio_key = ratio if ratio in RATIOS else "9:16"
    if ratio_key != "9:16":
        result = render_magazine_reel(
            url=url, start_sec=start_sec, end_sec=end_sec, headline=headline,
            subtitles_json=subtitles_json, brand=brand, output_dir=output_dir,
            ratio=ratio_key, kicker=kicker, brand_label=brand_label,
            accent_color=accent_color, source_label=source_label,
            focus_x=0.5, focus_y=0.42, subtitle_style=subtitle_style,
            time_base=time_base, fps=fps, fade=fade, fade_in=fade_in,
            normalize_audio=normalize_audio, keep_work=keep_work,
            headline_mode="top", frame_mode="top",
        )
        result.setdefault("warnings", []).insert(
            0, f"frame_mode='band'는 9:16 전용입니다. {ratio_key} 요청이라 'top'(풀블리드)으로 렌더했습니다."
        )
        return result

    w, h = RATIOS["9:16"]
    geo = overlays.band_geometry(w, h)
    start_sec = max(0.0, float(start_sec))
    end_sec = float(end_sec)
    if end_sec <= start_sec:
        raise media.MediaError("BAD_RANGE", "end_sec는 start_sec보다 커야 합니다.")
    want_dur = end_sec - start_sec
    if want_dur < 1.0:
        raise media.MediaError("BAD_RANGE", "클립 길이는 1초 이상이어야 합니다.")
    warnings: list[str] = list(style_warnings or [])
    if want_dur > 120:
        warnings.append(f"클립이 {want_dur:.0f}초로 깁니다. 릴스는 20~60초가 적당합니다.")
    if comedy:
        warnings.extend(comedy_length_warnings(want_dur))
        warnings.extend(overlays.comedy_title_warnings(headline))
        if kicker and len(kicker.strip()) > 26:
            warnings.append(
                "코미디는 배경 설명 없이 가는 게 좋습니다. kicker는 인물·채널 이름 정도로만 짧게 두세요."
            )
    if fade_in:
        warnings.append("fade_in=True: 인스타 피드 커버(0.0초)가 검은 화면으로 나갑니다.")
    subtitle_style = (subtitle_style or "box").strip().lower()
    if subtitle_style not in {"box", "outline", "none"}:
        warnings.append(f"subtitle_style='{subtitle_style}'는 없는 값입니다. 'box'로 렌더했습니다.")
        subtitle_style = "box"
    band_fit = (band_fit or "cover").strip().lower()
    if band_fit not in {"cover", "contain"}:
        warnings.append(f"band_fit='{band_fit}'는 없는 값입니다. 'cover'로 렌더했습니다.")
        band_fit = "cover"
    if not headline and not kicker and not comedy:
        warnings.append("헤드라인·서브라벨이 없어 상단에는 마스트헤드·날짜만 들어갑니다.")

    preset = overlays.BRAND_PRESETS.get((brand or "").lower(), overlays.BRAND_PRESETS[DEFAULT_BRAND])
    label = brand_label if brand_label is not None else preset["label"]
    accent = accent_color or preset["accent"]
    date_label = date_label if date_label is not None else time.strftime("%Y.%m.%d")
    credit_text = credit if credit is not None else (source_label or "")

    out_root = Path(output_dir).expanduser() if output_dir else config.output_root()
    out_root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}_{_slug(headline or (label or 'reel'))}_{ratio_key.replace(':', 'x')}"

    workdir = Path(tempfile.mkdtemp(prefix=".work_", dir=str(out_root)))
    try:
        source = media.download_clip(url, start_sec, end_sec, workdir)
        src_probe = media.probe(source)
        clip_dur = src_probe["duration_sec"] or want_dur
        if clip_dur + 0.4 < want_dur:
            warnings.append(
                f"요청 구간 {want_dur:.1f}초보다 실제 받은 클립이 {clip_dur:.1f}초입니다(키프레임/영상 끝)."
            )
        effective_dur = max(0.4, min(want_dur, clip_dur) - BAND_TRIM_START)

        cues = _normalize_cues(subtitles_json, time_base, start_sec, end_sec)
        cues = [
            {**c, "start": max(0.0, c["start"] - BAND_TRIM_START), "end": max(0.0, c["end"] - BAND_TRIM_START)}
            for c in cues
        ]
        cues = [c for c in cues if c["end"] > 0.05 and c["start"] < effective_dur]
        for c in cues:
            c["end"] = min(c["end"], effective_dur)
        if not cues:
            warnings.append("자막이 없습니다. 영상만 렌더했습니다.")

        # 배경: 클립 중간 프레임을 흐리고 어둡게 깐다.
        bg_frame_src = workdir / "bg_src.png"
        try:
            at = min(max(effective_dur * 0.35, 0.2), max(0.2, clip_dur - 0.2))
            media.extract_frame(source, at, bg_frame_src)
            with Image.open(bg_frame_src) as frm:
                bg = overlays.band_background(frm, geo)
        except Exception:  # noqa: BLE001 - 프레임 추출 실패 시 단색 배경
            warnings.append("배경 프레임을 뽑지 못해 단색 배경으로 렌더했습니다.")
            bg = Image.new("RGB", (w, h), (10, 11, 14))
        bg_path = workdir / "bg.png"
        bg.save(bg_path)

        header, layout = overlays.band_header(
            geo, label or "", date_label, kicker, headline, accent, comedy=comedy
        )
        if "kicker_truncated" in layout:
            warnings.append("서브라벨이 너무 길어 한 줄에 맞게 줄였습니다.")
        if any(str(line).endswith("…") for line in (layout.get("headline_lines") or [])):
            warnings.append("헤드라인이 상단 2줄에 들어가지 않아 줄여 썼습니다(끝에 …).")
        header_path = workdir / "header.png"
        header.save(header_path)

        if band_fit == "cover":
            band_geom = (
                f"scale={w}:{geo['band_height']}:force_original_aspect_ratio=increase,"
                f"crop={w}:{geo['band_height']}"
            )
        else:
            band_geom = (
                f"scale={w}:{geo['band_height']}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{geo['band_height']}:(ow-iw)/2:(oh-ih)/2:color=black"
            )
        base_band_filter = (
            f"[0:v]trim=start={BAND_TRIM_START},setpts=PTS-STARTPTS,{band_geom},setsar=1,"
            f"fps={int(fps)},hqdn3d=2:2:5:5,eq=contrast=1.06:saturation=1.04,"
            f"unsharp=5:5:0.3:5:5:0.0[band]"
        )

        # 자막 큐 → 밴드 좌표계 PNG. (자막은 밴드 안쪽에만 놓이므로 작은 캔버스에 합성)
        cue_files: list[dict[str, Any]] = []
        if cues and subtitle_style == "box":
            for i, cue in enumerate(cues):
                cue_img, cue_top = overlays.band_subtitle_cue(geo, cue["text"])
                cue_path = workdir / f"sub_{i:02d}.png"
                cue_img.save(cue_path)
                cue_files.append({
                    "path": cue_path,
                    "y": max(0, cue_top - geo["band_top"]),
                    "start": cue["start"],
                    "end": cue["end"],
                })

        inputs: list[str] = []

        def add_input(path: Path) -> int:
            inputs.append(str(path))
            return len(inputs) - 1

        filters: list[str] = []
        # 큐가 많으면 오버레이 노드가 많아져 ffmpeg 메모리가 부족해진다.
        # 그때는 밴드에 자막을 미리 합성한 중간 파일을 만들어 단계별로 처리한다.
        staged = len(cue_files) > BAND_CUE_BATCH
        if staged:
            stage = workdir / "stage_band_00.mp4"
            media.run_ffmpeg([
                "-i", str(source), "-filter_complex", base_band_filter, "-map", "[band]",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "12",
                "-pix_fmt", "yuv420p", "-t", f"{effective_dur:.3f}", str(stage),
            ], timeout=1800)
            for n, bi in enumerate(range(0, len(cue_files), BAND_CUE_BATCH), start=1):
                chunk = cue_files[bi:bi + BAND_CUE_BATCH]
                nxt = workdir / f"stage_band_{n:02d}.mp4"
                chain: list[str] = []
                last_label = "0:v"
                for pos, c in enumerate(chunk, start=1):
                    node = f"v{pos}"
                    chain.append(
                        f"[{last_label}][{pos}:v]overlay=0:{c['y']}:"
                        f"enable='between(t,{c['start']:.3f},{c['end']:.3f})'[{node}]"
                    )
                    last_label = node
                media.run_ffmpeg([
                    "-i", str(stage), *[arg for c in chunk for arg in ("-i", str(c["path"]))],
                    "-filter_complex", ";".join(chain), "-map", f"[{last_label}]",
                    "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "12",
                    "-pix_fmt", "yuv420p", "-t", f"{effective_dur:.3f}", str(nxt),
                ], timeout=1800)
                stage = nxt
            add_input(stage)
            bg_i = add_input(bg_path)
            head_i = add_input(header_path)
            filters.append(f"[{bg_i}:v]scale={w}:{h},format=rgba[bg]")
            filters.append(f"[bg][0:v]overlay=0:{geo['band_top']}[vband]")
        else:
            add_input(source)
            bg_i = add_input(bg_path)
            head_i = add_input(header_path)
            filters.append(base_band_filter)
            last = "band"
            if cue_files:
                for c in cue_files:
                    idx = add_input(c["path"])
                    node = f"v{idx}"
                    filters.append(
                        f"[{last}][{idx}:v]overlay=0:{c['y']}:"
                        f"enable='between(t,{c['start']:.3f},{c['end']:.3f})'[{node}]"
                    )
                    last = node
            elif cues and subtitle_style == "outline":
                # 밴드 좌표계(1080x608)로 ASS를 만든다.
                band_margin = max(10, geo["band_bottom"] - geo["sub_bottom"] + round(geo["f_sub"] * 0.35))
                ass_text = overlays.build_ass(
                    cues, w, geo["band_height"], style="outline", margin_v=band_margin
                )
                ass_path = workdir / "subs.ass"
                ass_path.write_text(ass_text, encoding="utf-8")
                shutil.copy(config.FONT_SUBTITLE, workdir / config.FONT_SUBTITLE.name)
                fontsdir = _escape_filter_path(str(config.FONT_DIR))
                filters.append(f"[{last}]ass={_escape_filter_path(str(ass_path))}:fontsdir={fontsdir}[vass]")
                last = "vass"
            filters.append(f"[{bg_i}:v]scale={w}:{h},format=rgba[bg]")
            filters.append(f"[bg][{last}]overlay=0:{geo['band_top']}[vband]")

        filters.append(f"[vband][{head_i}:v]overlay=0:0[vhead]")
        last = "vhead"

        if credit_text:
            credit_path = workdir / "credit.png"
            overlays.band_credit(geo, credit_text).save(credit_path)
            credit_i = add_input(credit_path)
            filters.append(f"[{last}][{credit_i}:v]overlay=0:0[vcredit]")
            last = "vcredit"

        post: list[str] = []
        if fade:
            post.append(f"fade=t=out:st={max(0.0, effective_dur - 0.30):.3f}:d=0.30")
        post.append("scale=out_range=tv")
        filters.append(f"[{last}]{','.join(post)},format=yuv420p[vout]")

        audio_i = add_input(source) if staged else 0
        if src_probe["has_audio"]:
            audio_chain = [f"atrim=start={BAND_TRIM_START}", "asetpts=PTS-STARTPTS"]
            if normalize_audio:
                audio_chain.append("loudnorm=I=-14:TP=-1.5:LRA=11")
            if fade:
                audio_chain.append(f"afade=t=out:st={max(0.0, effective_dur - 0.45):.3f}:d=0.45")
            filters.append(f"[{audio_i}:a]{','.join(audio_chain)}[aout]")
        else:
            warnings.append("원본에 오디오 스트림이 없습니다.")

        cmd_inputs = [arg for p in inputs for arg in ("-i", p)]
        cmd = [*cmd_inputs, "-filter_complex", ";".join(filters), "-map", "[vout]"]
        if src_probe["has_audio"]:
            cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]

        out_path = out_root / f"{name}.mp4"
        cmd += [
            "-c:v", "libx264", "-preset", "medium", "-crf", "19",
            "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
            "-t", f"{effective_dur:.3f}",
            "-movflags", "+faststart",
            str(out_path),
        ]
        media.run_ffmpeg(cmd, timeout=1800)

        probe = media.probe(out_path)
        checks = _validate(probe, w, h, effective_dur, want_audio=src_probe["has_audio"])

        cover = out_root / f"{name}_cover_0s.png"
        media.extract_frame(out_path, 0.0, cover)
        cover_luma = _mean_luma(cover)
        band_luma = _mean_luma(cover, box=(0, geo["band_top"], w, geo["band_bottom"]))
        checks.append({
            "check": "cover_first_frame",
            "ok": cover_luma >= 18,
            "detail": f"0.0초 평균 밝기 {cover_luma:.0f}/255 (매거진 프레임은 원래 어둡습니다)",
        })
        checks.append({
            "check": "cover_band_visible",
            "ok": band_luma >= 24,
            "detail": f"0.0초 영상 밴드 밝기 {band_luma:.0f}/255",
            **({"fix": "0.0초가 어두운 장면이면 start_sec을 밝은 장면으로 옮기거나 밴드 배경 대신 앞 구간을 쓰세요."} if band_luma < 24 else {}),
        })
        checks.append({
            "check": "band_subtitle_inside",
            "ok": geo["sub_bottom"] <= geo["band_bottom"],
            "detail": f"자막 박스 하단 y={geo['sub_bottom']} / 밴드 끝 y={geo['band_bottom']}",
        })
        checks.append({
            "check": "band_start_trim",
            "ok": BAND_TRIM_START >= 0.0,
            "detail": f"영상·오디오 {BAND_TRIM_START:.2f}초 트림, 0.0초 페이드인 없음",
        })
        for c in checks:
            if not c["ok"]:
                warnings.append(c["detail"])

        preview = out_root / f"{name}_preview.png"
        media.extract_frame(out_path, min(max(effective_dur * 0.35, 0.4), effective_dur - 0.2), preview)
        sheet = _contact_sheet(out_path, out_root / f"{name}_preview_sheet.png", effective_dur)

        return {
            "ok": True,
            "out_mp4": str(out_path),
            "preview_frame": str(preview),
            "cover_frame": str(cover),
            "preview_sheet": str(sheet),
            "ratio": ratio_key,
            "resolution": f"{w}x{h}",
            "frame_mode": "band",
            "band": {
                "top": geo["band_top"],
                "height": geo["band_height"],
                "bottom": geo["band_bottom"],
                "fit": band_fit,
                "sub_bottom": geo["sub_bottom"],
            },
            "date_label": date_label,
            "credit": credit_text or None,
            "requested_range": {"start_sec": start_sec, "end_sec": end_sec, "duration_sec": round(want_dur, 2)},
            "rendered_duration_sec": probe["duration_sec"],
            "size_mb": round(probe["size_bytes"] / 1e6, 2),
            "brand": brand,
            "brand_label": label,
            "accent": accent,
            "headline": headline,
            "style": STYLE_COMEDY if comedy else STYLE_MAGAZINE,
            "comedy": comedy,
            "title_rule": (
                "1줄 밈/리액션 (스포일러·설명조 금지)" if comedy else "2줄 설명형 매거진 제목"
            ),
            "clip_length_guide": (
                {"min_sec": COMEDY_MIN_SEC, "ideal_max_sec": 30.0, "max_sec": COMEDY_MAX_SEC}
                if comedy else None
            ),
            "headline_layout": layout,
            "subtitle_cues": len(cues),
            "subtitle_style": subtitle_style,
            "cover_luma_0s": round(cover_luma, 1),
            "cover_band_luma_0s": round(band_luma, 1),
            "has_audio": probe["has_audio"],
            "probe": probe,
            "checks": checks,
            "warnings": warnings,
            "elapsed_sec": round(time.time() - t0, 2),
        }
    finally:
        if not keep_work:
            shutil.rmtree(workdir, ignore_errors=True)


def _escape_filter_path(path: str) -> str:
    return path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _mean_luma(frame: Path, box: tuple[int, int, int, int] | None = None) -> float:
    with Image.open(frame) as im:
        gray = im.convert("L")
        if box:
            gray = gray.crop(box)
        small = gray.resize((64, 64))
        return sum(small.getdata()) / 4096.0


def _validate(probe: dict[str, Any], w: int, h: int, want_dur: float, want_audio: bool) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str, fix: str | None = None) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail, **({"fix": fix} if fix and not ok else {})})

    add("resolution", probe["width"] == w and probe["height"] == h,
        f"{probe['width']}x{probe['height']} (기대 {w}x{h})")
    add("codec_h264", (probe["video_codec"] or "") == "h264", f"codec={probe['video_codec']}")
    add("pix_fmt_yuv420p", (probe["pix_fmt"] or "") == "yuv420p", f"pix_fmt={probe['pix_fmt']}")
    dur_ok = abs(probe["duration_sec"] - want_dur) <= 0.6
    add("duration", dur_ok, f"{probe['duration_sec']:.2f}초 (요청 {want_dur:.2f}초)")
    add("audio", probe["has_audio"] == want_audio, f"has_audio={probe['has_audio']}")
    return checks


def _contact_sheet(video: Path, out: Path, duration: float) -> Path:
    frames: list[Image.Image] = []
    tmpdir = Path(tempfile.mkdtemp(prefix="sheet_"))
    try:
        for i, frac in enumerate((0.12, 0.5, 0.86)):
            t = max(0.2, min(duration * frac, max(0.2, duration - 0.15)))
            f = tmpdir / f"f{i}.png"
            media.extract_frame(video, t, f)
            img = Image.open(f).convert("RGB")
            img.thumbnail((360, 640))
            frames.append(img)
        if not frames:
            raise media.MediaError("PREVIEW_FAILED", "미리보기 프레임을 만들지 못했습니다.")
        fw = sum(im.width for im in frames)
        fh = max(im.height for im in frames)
        sheet = Image.new("RGB", (fw, fh), (10, 10, 12))
        x = 0
        for im in frames:
            sheet.paste(im, (x, 0))
            x += im.width
        sheet.save(out)
        return out
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

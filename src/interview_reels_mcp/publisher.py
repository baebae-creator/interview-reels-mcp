"""공식 API 멀티 업로더 — YouTube Data API v3 · Instagram Graph(Reels) · Threads API.

브라우저 로그인·로봇 확인·기기 승인 없이, 한 번 발급한 토큰으로 계속 올린다.

- YouTube : OAuth2 refresh token → `videos.insert`(resumable). 채널별 프로필 분리.
- Instagram: `graph.facebook.com/{v}/{{ig-user-id}}/media` → 처리 폴링 → `media_publish`.
             영상 URL이 필요하므로 Supabase Storage / S3·R2 / GitHub Release에 임시 공개한다.
- Threads  : `graph.threads.net/v1.0/{{user-id}}/threads` → `threads_publish`.

자격 증명은 `~/.config/interview-reels-mcp/publishers.json`(0600)에만 둔다.
외부 의존성 없이 표준 라이브러리(urllib)만 쓴다.

채널(브랜드) 프로필은 publishers.json의 `channels` 키 이름으로 자유롭게 정한다.
설정 파일이 없으면 `default` 채널 하나로 시작한다.

CLI:
  python -m interview_reels_mcp.publisher status [--brand default] [--live]
  python -m interview_reels_mcp.publisher auth-url --channel default
  python -m interview_reels_mcp.publisher auth-exchange --channel default --code ...
  python -m interview_reels_mcp.publisher set --channel default --platform instagram \
      --field ig_user_id --value 1784...
  python -m interview_reels_mcp.publisher discover --fb-token ...
  python -m interview_reels_mcp.publisher publish reel.mp4 --brand default \
      --platforms youtube,instagram,threads --title "..." --caption-file caption.txt
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, NamedTuple

from . import config, media

PLATFORMS = ("youtube", "instagram", "threads")
PLATFORM_ALIASES = {
    "youtube": "youtube", "yt": "youtube", "shorts": "youtube", "유튜브": "youtube",
    "instagram": "instagram", "ig": "instagram", "reels": "instagram", "인스타": "instagram", "인스타그램": "instagram",
    "threads": "threads", "th": "threads", "스레드": "threads",
}
DEFAULT_CHANNEL = "default"
CHANNEL_ALIASES = {"default": "default", "main": "default", "primary": "default"}

YT_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
YT_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_API = "https://www.googleapis.com/youtube/v3"
YT_UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
YT_SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
)
DEFAULT_REDIRECT = "http://localhost:8080/oauth2callback"
GRAPH_BASE = "https://graph.facebook.com"
THREADS_BASE = "https://graph.threads.net"
DEFAULT_GRAPH_VERSION = "v21.0"
DEFAULT_THREADS_VERSION = "v1.0"
USER_AGENT = "interview-reels-mcp-publisher/0.3 (+https://github.com/baebae-creator/interview-reels-mcp)"

REQUIRED_FIELDS = {
    "youtube": ("client_id", "client_secret", "refresh_token"),
    "instagram": ("ig_user_id", "access_token"),
    "threads": ("user_id", "access_token"),
}


class PublishError(RuntimeError):
    def __init__(self, code: str, message: str, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"ok": False, "error": self.code, "message": self.message}
        if self.hint:
            d["hint"] = self.hint
        return d


class Response(NamedTuple):
    status: int
    headers: dict[str, str]
    json: dict[str, Any]
    text: str


# ---------------------------------------------------------------- config


def config_path() -> Path:
    return config.publisher_config_file()


def normalize_channel(name: str) -> str:
    key = (name or "").strip().lower().replace(" ", "")
    if key in CHANNEL_ALIASES:
        key = CHANNEL_ALIASES[key]
    # 설정 파일(또는 환경변수 JSON)의 channels에 정의한 채널이면 어떤 이름이든 허용
    try:
        defined = list((load_config().get("channels") or {}).keys())
    except PublishError:
        defined = []
    for ch in defined:
        if ch.lower() == key:
            return ch
    if key == DEFAULT_CHANNEL:
        # 채널을 직접 정의했는데 default 키가 없으면 첫 번째 채널을 기본으로 쓴다
        return defined[0] if defined else DEFAULT_CHANNEL
    available = ", ".join(defined) or DEFAULT_CHANNEL
    raise PublishError(
        "UNKNOWN_CHANNEL",
        f"'{name}' 채널을 모릅니다.",
        f"쓸 수 있는 채널: {available} (설정 파일 channels의 키 이름)",
    )


def normalize_platforms(platforms: Any) -> list[str]:
    if platforms is None:
        return list(PLATFORMS)
    if isinstance(platforms, str):
        raw = re.split(r"[,\s]+", platforms.strip())
    else:
        raw = [str(p) for p in platforms]
    out: list[str] = []
    for item in raw:
        key = item.strip().lower()
        if not key:
            continue
        target = PLATFORM_ALIASES.get(key, key if key in PLATFORMS else None)
        if target is None:
            raise PublishError(
                "UNKNOWN_PLATFORM", f"'{item}' 플랫폼을 모릅니다.",
                f"쓸 수 있는 플랫폼: {', '.join(PLATFORMS)}",
            )
        if target not in out:
            out.append(target)
    return out or list(PLATFORMS)


def _blank_config() -> dict[str, Any]:
    return {
        "hosting": {
            "provider": "none",
            "supabase": {"url": "", "service_key": "", "bucket": "reels", "prefix": "reels"},
            "s3": {
                "endpoint": "", "bucket": "", "region": "auto",
                "access_key_id": "", "secret_access_key": "", "public_base_url": "",
            },
            "github": {"repo": "", "token": "", "tag_prefix": "media"},
        },
        "channels": {},
    }


def _default_channels() -> dict[str, Any]:
    """설정 파일에 channels가 없을 때 쓰는 기본 채널 하나."""
    return {DEFAULT_CHANNEL: {"label": "DEFAULT", "youtube": {}, "instagram": {}, "threads": {}}}


def _apply_channel_defaults(cfg: dict[str, Any]) -> dict[str, Any]:
    """사용자가 정의한 채널마다 빠진 플랫폼 블록·기본값을 채운다."""
    for name, profile in (cfg.get("channels") or {}).items():
        if not isinstance(profile, dict):
            continue
        profile.setdefault("label", name.replace("_", " ").replace("-", " ").upper())
        yt = profile.setdefault("youtube", {})
        if isinstance(yt, dict):
            yt.setdefault("privacy_status", "public")
            yt.setdefault("category_id", "28")
        profile.setdefault("instagram", {})
        profile.setdefault("threads", {})
    return cfg


def _merge_config(base: dict[str, Any], loaded: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(base))
    for key, value in (loaded or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge_config(out[key], value)
        else:
            out[key] = value
    return out


def _env_config() -> dict[str, Any]:
    """INTERVIEW_REELS_PUBLISHERS_JSON: publishers.json과 같은 모양의 JSON 문자열.

    파일을 둘 수 없는 서버(Render 등)에서 비밀 환경변수 하나로 채널별 토큰을 모두 넘길 때 쓴다.
    파일 값 위에 덮어쓴다.
    """
    raw = os.environ.get("INTERVIEW_REELS_PUBLISHERS_JSON") or ""
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PublishError("BAD_CONFIG", f"INTERVIEW_REELS_PUBLISHERS_JSON을 읽지 못했습니다: {exc}") from exc
    return data if isinstance(data, dict) else {}


def load_config(path: Path | None = None) -> dict[str, Any]:
    p = path or config_path()
    cfg = _blank_config()
    if p.exists():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise PublishError("BAD_CONFIG", f"설정 파일을 읽지 못했습니다: {exc}", str(p)) from exc
        cfg = _merge_config(cfg, loaded if isinstance(loaded, dict) else {})
    if path is None:
        cfg = _merge_config(cfg, _env_config())
    if not cfg.get("channels"):
        cfg["channels"] = _default_channels()
    return _apply_channel_defaults(cfg)


def save_config(cfg: dict[str, Any], path: Path | None = None) -> Path:
    p = path or config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cfg, ensure_ascii=False, indent=2)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(payload + "\n")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return p


def channel_profile(channel: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    name = normalize_channel(channel)
    cfg = cfg or load_config()
    profile = (cfg.get("channels") or {}).get(name)
    if not isinstance(profile, dict):
        raise PublishError("UNKNOWN_CHANNEL", f"설정에 '{name}' 채널 프로필이 없습니다.", str(config_path()))
    return profile


def set_credential(channel: str, platform: str, path: Path | None = None, **fields: Any) -> dict[str, Any]:
    name = normalize_channel(channel)
    plat = normalize_platforms([platform])[0]
    cfg = load_config(path or config_path())  # 파일만 읽어 환경변수 비밀값이 파일로 새지 않게
    profile = cfg.setdefault("channels", {}).setdefault(name, {})
    target = profile.setdefault(plat, {})
    for key, value in fields.items():
        if value is None:
            continue
        target[key] = value
    save_config(cfg, path)
    return mask_record(target)


SENSITIVE_FIELDS = {
    "client_secret", "refresh_token", "access_token", "service_key",
    "secret_access_key", "token", "password", "page_access_token",
}


def mask(value: Any) -> Any:
    text = str(value or "")
    if len(text) <= 8:
        return "••••" if text else ""
    return f"{text[:4]}…{text[-4:]}"


def mask_record(record: dict[str, Any]) -> dict[str, Any]:
    return {k: (mask(v) if k in SENSITIVE_FIELDS else v) for k, v in record.items()}


# ------------------------------------------------------------------ http


def _error_message(payload: Any, fallback: str) -> str:
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            for key in ("error_user_msg", "message", "description", "type"):
                if err.get(key):
                    return str(err[key])
            return json.dumps(err, ensure_ascii=False)[:400]
        if isinstance(err, str) and err:
            return err
        for key in ("message", "error_description", "detail"):
            if payload.get(key):
                return str(payload[key])
    return fallback


def _http_json(
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    form: dict[str, Any] | None = None,
    json_body: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = 120,
) -> Response:
    """JSON 요청. 4xx/5xx면 PublishError로 바꾼다(본문의 error 메시지를 살린다)."""
    if params:
        query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
        url = f"{url}{'&' if '?' in url else '?'}{query}"
    body: bytes | None = None
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if form is not None:
        body = urllib.parse.urlencode({k: v for k, v in form.items() if v is not None}).encode()
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    if json_body is not None:
        body = json.dumps(json_body, ensure_ascii=False).encode()
        hdrs["Content-Type"] = "application/json; charset=UTF-8"
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
        resp_headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
    except urllib.error.URLError as exc:
        raise PublishError(
            "NETWORK_ERROR", f"네트워크 오류: {exc.reason}",
            "인터넷 연결을 확인하세요.",
        ) from exc
    text = raw.decode("utf-8", "ignore")
    try:
        payload = json.loads(text) if text.strip() else {}
    except json.JSONDecodeError:
        payload = {"raw": text[:800]}
    if status >= 400:
        raise PublishError(
            "API_ERROR",
            f"HTTP {status}: {_error_message(payload, text[:300]) or '알 수 없는 오류'}",
            _hint_for_error(payload, status),
        )
    return Response(status=status, headers=resp_headers, json=payload if isinstance(payload, dict) else {"data": payload}, text=text)


def _hint_for_error(payload: Any, status: int) -> str | None:
    text = json.dumps(payload, ensure_ascii=False).lower() if payload else ""
    if "invalid_grant" in text:
        return "refresh token이 만료·폐기됐습니다. auth-url → auth-exchange로 다시 발급하세요."
    if "invalid_client" in text or "unauthorized_client" in text:
        return "client_id/client_secret이 틀렸거나 OAuth 클라이언트 종류(Desktop app)가 다릅니다."
    if "expired" in text and "token" in text:
        return "토큰이 만료됐습니다. 새 토큰으로 교체하세요(Meta 장기 토큰은 60일)."
    if "permission" in text or "scope" in text or status == 403:
        return "권한(scope)이 부족합니다. 앱 검수/권한 설정과 계정 연결을 확인하세요."
    if "quota" in text:
        return "YouTube API 일일 할당량(기본 10,000)을 넘었습니다. 내일 다시 시도하세요."
    return None


def _http_upload(
    url: str,
    path: Path,
    *,
    method: str = "PUT",
    headers: dict[str, str] | None = None,
    timeout: float = 1800,
    content_type: str = "video/mp4",
) -> Response:
    """파일 본문을 그대로 올린다(YouTube resumable PUT, Supabase/GitHub 업로드)."""
    size = path.stat().st_size
    hdrs = {
        "User-Agent": USER_AGENT,
        "Content-Type": content_type,
        "Content-Length": str(size),
    }
    hdrs.update(headers or {})
    with path.open("rb") as fh:
        req = urllib.request.Request(url, data=fh, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                status = resp.status
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
            resp_headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
        except urllib.error.URLError as exc:
            raise PublishError("NETWORK_ERROR", f"네트워크 오류: {exc.reason}") from exc
    text = raw.decode("utf-8", "ignore")
    try:
        payload = json.loads(text) if text.strip() else {}
    except json.JSONDecodeError:
        payload = {"raw": text[:800]}
    if status >= 400:
        raise PublishError(
            "UPLOAD_ERROR",
            f"HTTP {status}: {_error_message(payload, text[:300]) or '업로드 실패'}",
        )
    return Response(status=status, headers=resp_headers, json=payload if isinstance(payload, dict) else {}, text=text)


def _rfc3339(value: str) -> str:
    """'2026-12-08 09:00' 같은 값도 YouTube가 받는 RFC3339로. 시간대 없으면 KST(+09:00)."""
    text = str(value).strip().replace(" ", "T")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", text):
        text += ":00"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", text):
        text += "+09:00"
    return text


# --------------------------------------------------------------- YouTube


def _yt(channel: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    return channel_profile(channel, cfg).get("youtube") or {}


def _yt_client(channel: str, cfg: dict[str, Any] | None = None) -> tuple[str, str]:
    yt = _yt(channel, cfg)
    client_id = yt.get("client_id") or os.environ.get("INTERVIEW_REELS_YT_CLIENT_ID") or ""
    client_secret = yt.get("client_secret") or os.environ.get("INTERVIEW_REELS_YT_CLIENT_SECRET") or ""
    return client_id, client_secret


def youtube_auth_url(channel: str, redirect_uri: str | None = None, state: str | None = None,
                     login_hint: str | None = None) -> dict[str, Any]:
    """1회 동의용 URL. access_type=offline + prompt=consent로 refresh token을 받는다."""
    name = normalize_channel(channel)
    cfg = load_config()
    client_id, _ = _yt_client(name, cfg)
    if not client_id:
        raise PublishError(
            "YT_NOT_CONFIGURED", "YouTube client_id가 없습니다.",
            "Google Cloud Console에서 OAuth 클라이언트(Desktop app)를 만들고 "
            "`publisher set --channel <채널> --platform youtube --field client_id --value ...`로 저장하세요.",
        )
    yt = _yt(name, cfg)
    redirect_uri = redirect_uri or yt.get("redirect_uri") or DEFAULT_REDIRECT
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(YT_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    if state:
        params["state"] = state
    if login_hint:
        params["login_hint"] = login_hint
    return {
        "ok": True,
        "channel": name,
        "url": f"{YT_AUTH_URL}?{urllib.parse.urlencode(params)}",
        "redirect_uri": redirect_uri,
        "scopes": list(YT_SCOPES),
        "how_to": (
            "1) 위 URL을 이 채널의 Google 계정으로 로그인한 브라우저에서 연다. "
            "2) 동의하면 http://localhost:8080/oauth2callback?code=... 로 이동하며 화면이 안 뜰 수 있다. "
            "3) 주소창의 code 값을 복사해 auth-exchange에 넣는다."
        ),
    }


def youtube_exchange_code(channel: str, code: str, redirect_uri: str | None = None,
                          save: bool = True) -> dict[str, Any]:
    name = normalize_channel(channel)
    cfg = load_config()
    client_id, client_secret = _yt_client(name, cfg)
    if not client_id or not client_secret:
        raise PublishError("YT_NOT_CONFIGURED", "YouTube client_id/client_secret이 없습니다.",
                           "publisher set으로 먼저 저장하세요.")
    yt = _yt(name, cfg)
    redirect_uri = redirect_uri or yt.get("redirect_uri") or DEFAULT_REDIRECT
    resp = _http_json("POST", YT_TOKEN_URL, form={
        "code": code.strip(),
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    })
    data = resp.json
    refresh_token = data.get("refresh_token")
    if not refresh_token:
        raise PublishError(
            "YT_NO_REFRESH_TOKEN", "응답에 refresh_token이 없습니다.",
            "같은 계정으로 이미 동의한 적이 있으면 Google이 refresh token을 다시 주지 않습니다. "
            "Google 계정 → 보안 → 타사 액세스에서 이 앱 연결을 삭제한 뒤 auth-url을 다시 여세요.",
        )
    access_token = data.get("access_token") or ""
    info: dict[str, Any] = {"ok": True, "channel": name, "refresh_token_saved": False}
    if save:
        set_credential(name, "youtube", refresh_token=refresh_token, redirect_uri=redirect_uri)
        info["refresh_token_saved"] = True
        info["config_path"] = str(config_path())
    if access_token:
        try:
            info["account"] = youtube_channel_info(name, access_token=access_token)
        except PublishError as exc:
            info["account_error"] = exc.as_dict()
    return info


_TOKEN_CACHE: dict[str, tuple[str, float]] = {}


def youtube_access_token(channel: str, force: bool = False) -> str:
    name = normalize_channel(channel)
    cached = _TOKEN_CACHE.get(name)
    if cached and not force and cached[1] > time.time() + 30:
        return cached[0]
    client_id, client_secret = _yt_client(name, load_config())
    refresh_token = _yt(name).get("refresh_token") or os.environ.get(f"INTERVIEW_REELS_{name.upper()}_YT_REFRESH_TOKEN") or ""
    if not (client_id and client_secret and refresh_token):
        raise PublishError(
            "YT_NOT_CONFIGURED", f"'{name}' YouTube 토큰이 설정되지 않았습니다.",
            "client_id · client_secret · refresh_token 세 개가 필요합니다(auth-exchange로 저장).",
        )
    resp = _http_json("POST", YT_TOKEN_URL, form={
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    })
    token = resp.json.get("access_token")
    if not token:
        raise PublishError("YT_TOKEN_FAILED", "access_token을 받지 못했습니다.", resp.text[:300])
    expires_in = float(resp.json.get("expires_in") or 3500)
    _TOKEN_CACHE[name] = (token, time.time() + expires_in)
    return token


def youtube_channel_info(channel: str, access_token: str | None = None) -> dict[str, Any]:
    token = access_token or youtube_access_token(channel)
    resp = _http_json(
        "GET", f"{YT_API}/channels",
        params={"part": "snippet,statistics,contentDetails", "mine": "true"},
        headers={"Authorization": f"Bearer {token}"},
    )
    items = resp.json.get("items") or []
    if not items:
        raise PublishError("YT_NO_CHANNEL", "이 Google 계정에 YouTube 채널이 없습니다.",
                           "YouTube 채널을 먼저 만들고 같은 계정으로 동의하세요.")
    ch = items[0]
    stats = ch.get("statistics") or {}
    return {
        "ok": True,
        "channel_id": ch.get("id"),
        "title": (ch.get("snippet") or {}).get("title"),
        "custom_url": (ch.get("snippet") or {}).get("customUrl"),
        "subscribers": stats.get("subscriberCount"),
        "videos": stats.get("videoCount"),
    }


def _short_check(video_path: Path, description: str, as_short: bool) -> tuple[str, list[str]]:
    notes: list[str] = []
    if not as_short:
        return description, notes
    try:
        probe = media.probe(video_path)
        duration = probe.get("duration_sec") or 0
        width, height = probe.get("width") or 0, probe.get("height") or 0
        if duration > 180:
            notes.append(f"{duration:.0f}초는 쇼츠 최대 길이(3분)를 넘어 일반 영상으로 올라갑니다.")
        if height and width and height <= width:
            notes.append(f"{width}x{height} 가로 영상이라 쇼츠로 분류되지 않을 수 있습니다.")
    except Exception:  # noqa: BLE001 - ffprobe 없이도 업로드는 계속
        notes.append("ffprobe로 길이·비율을 확인하지 못했습니다.")
    if "#shorts" not in description.lower():
        description = (description.rstrip() + "\n\n#Shorts") if description.strip() else "#Shorts"
    return description, notes


def youtube_upload(
    channel: str,
    video_path: str | Path,
    title: str,
    description: str = "",
    tags: list[str] | None = None,
    privacy_status: str | None = None,
    category_id: str | None = None,
    made_for_kids: bool = False,
    publish_at: str | None = None,
    as_short: bool = True,
    default_language: str = "ko",
    timeout: float = 1800,
) -> dict[str, Any]:
    """`videos.insert`(resumable). 파일 크기 제한 없이 청크 없이 한 번에 PUT한다."""
    name = normalize_channel(channel)
    path = Path(video_path).expanduser()
    if not path.exists():
        raise PublishError("FILE_NOT_FOUND", f"파일이 없습니다: {path}")
    if path.suffix.lower() not in {".mp4", ".mov", ".m4v"}:
        raise PublishError("BAD_FORMAT", "YouTube 업로드는 mp4/mov만 지원합니다.", f"현재: {path.suffix}")
    cfg = load_config()
    yt = _yt(name, cfg)
    privacy = privacy_status or yt.get("privacy_status") or "public"
    if privacy not in {"public", "unlisted", "private"}:
        raise PublishError("BAD_PRIVACY", f"privacy_status='{privacy}'는 없습니다.", "public / unlisted / private")
    if publish_at and privacy != "private":
        raise PublishError("BAD_PUBLISH_AT", "예약 공개는 privacy_status='private' + publish_at 조합이어야 합니다.",
                           "예약하려면 privacy_status='private'로 두세요.")
    token = youtube_access_token(name)

    description, short_notes = _short_check(path, description, as_short)
    tags = [t.lstrip("#").strip() for t in (tags or yt.get("default_tags") or []) if str(t).strip()]
    while sum(len(t) + 1 for t in tags) > 450 and tags:
        tags.pop()

    snippet: dict[str, Any] = {
        "title": (title or path.stem)[:100],
        "description": description[:4900],
        "categoryId": str(category_id or yt.get("category_id") or "22"),
    }
    if tags:
        snippet["tags"] = tags
    if default_language:
        snippet["defaultLanguage"] = default_language
        snippet["defaultAudioLanguage"] = default_language
    status: dict[str, Any] = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": bool(made_for_kids),
    }
    if publish_at:
        status["publishAt"] = _rfc3339(publish_at)
    body = {"snippet": snippet, "status": status}

    init = _http_json(
        "POST", YT_UPLOAD,
        params={"uploadType": "resumable", "part": "snippet,status"},
        json_body=body,
        headers={
            "Authorization": f"Bearer {token}",
            "X-Upload-Content-Length": str(path.stat().st_size),
            "X-Upload-Content-Type": "video/mp4",
        },
        timeout=120,
    )
    location = init.headers.get("location") or init.headers.get("Location")
    if not location:
        raise PublishError("YT_NO_UPLOAD_URL", "resumable 업로드 URL을 받지 못했습니다.", init.text[:300])
    done = _http_upload(location, path, method="PUT", content_type="video/mp4", timeout=timeout)
    video = done.json or {}
    vid = video.get("id")
    if not vid:
        raise PublishError("YT_UPLOAD_NO_ID", "업로드는 끝났지만 video id를 받지 못했습니다.", done.text[:300])
    return {
        "ok": True,
        "platform": "youtube",
        "channel": name,
        "video_id": vid,
        "url": f"https://www.youtube.com/watch?v={vid}",
        "shorts_url": f"https://www.youtube.com/shorts/{vid}",
        "privacy_status": (video.get("status") or {}).get("privacyStatus", privacy),
        "publish_at": (video.get("status") or {}).get("publishAt") or (status.get("publishAt")),
        "title": snippet["title"],
        "notes": short_notes,
    }


# ------------------------------------------------------------ video host


def _hosting(cfg: dict[str, Any]) -> dict[str, Any]:
    return cfg.get("hosting") or {}


def _env_first(*names: str) -> str:
    for n in names:
        value = os.environ.get(n)
        if value:
            return value
    return ""


def resolve_video_url(
    video_path: str | Path,
    hosting_provider: str | None = None,
    existing_url: str | None = None,
) -> dict[str, Any]:
    """Instagram·Threads에 넘길 임시 공개 URL을 만든다."""
    if existing_url:
        return {"ok": True, "url": existing_url, "provider": "external", "saved": False}
    path = Path(video_path).expanduser()
    if not path.exists():
        raise PublishError("FILE_NOT_FOUND", f"파일이 없습니다: {path}")
    cfg = load_config()
    hosting = _hosting(cfg)
    provider = (hosting_provider or hosting.get("provider") or "none").strip().lower()
    if provider in {"", "none", "off"}:
        raise PublishError(
            "NO_HOSTING",
            "영상 공개 URL을 만들 호스팅이 설정되지 않았습니다.",
            "Instagram·Threads는 영상 URL을 받아야 합니다. Supabase Storage(가장 쉬움) · Cloudflare R2/S3 · "
            "GitHub Release 중 하나를 publishers.json의 hosting에 넣거나, 이미 올린 URL을 instagram_url로 넘기세요.",
        )
    if provider == "supabase":
        return _supabase_upload(path, hosting.get("supabase") or {})
    if provider in {"s3", "r2", "cloudflare"}:
        return _s3_upload(path, hosting.get("s3") or hosting.get("r2") or {})
    if provider in {"github", "gh"}:
        return _github_upload(path, hosting.get("github") or {})
    raise PublishError("UNKNOWN_HOSTING", f"호스팅 '{provider}'를 모릅니다.", "supabase / s3(r2) / github")


def _object_key(path: Path, prefix: str = "reels") -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", path.name)[:80] or "reel.mp4"
    return f"{prefix.strip('/')}/{stamp}-{safe}" if prefix else f"{stamp}-{safe}"


def _supabase_upload(path: Path, conf: dict[str, Any]) -> dict[str, Any]:
    base = (conf.get("url") or _env_first("SUPABASE_URL", "INTERVIEW_REELS_SUPABASE_URL")).rstrip("/")
    key = conf.get("service_key") or _env_first("SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_SERVICE_KEY",
                                                "INTERVIEW_REELS_SUPABASE_SERVICE_KEY")
    bucket = conf.get("bucket") or _env_first("SUPABASE_BUCKET") or "reels"
    if not base or not key:
        raise PublishError("SUPABASE_NOT_CONFIGURED", "Supabase URL/서비스 키가 없습니다.",
                           "hosting.supabase.url 과 service_key를 넣으세요(Storage 쓰기 권한).")
    object_key = _object_key(path, conf.get("prefix") or "reels")
    endpoint = f"{base}/storage/v1/object/{bucket}/{urllib.parse.quote(object_key)}"
    _http_upload(endpoint, path, method="POST", content_type="video/mp4", headers={
        "Authorization": f"Bearer {key}",
        "x-upsert": "true",
        "cache-control": "max-age=3600",
    })
    public_url = f"{base}/storage/v1/object/public/{bucket}/{urllib.parse.quote(object_key)}"
    url = public_url
    try:
        head = urllib.request.Request(public_url, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(head, timeout=30) as resp:
            if resp.status >= 400:
                raise PublishError("SUPABASE_PRIVATE", "public URL이 열리지 않습니다.")
    except Exception:  # noqa: BLE001 - 비공개 버킷이면 서명 URL로 대체
        signed = _http_json("POST", f"{base}/storage/v1/object/sign/{bucket}/{urllib.parse.quote(object_key)}",
                            json_body={"expiresIn": 604800}, headers={"Authorization": f"Bearer {key}"})
        rel = signed.json.get("signedURL") or signed.json.get("signedUrl") or ""
        url = rel if rel.startswith("http") else f"{base}{rel}"
    return {"ok": True, "provider": "supabase", "url": url, "key": object_key, "bucket": bucket, "saved": True}


def _sigv4_presign_put(
    endpoint: str, bucket: str, key: str, region: str,
    access_key: str, secret_key: str, expires: int = 3600,
) -> str:
    """S3 호환(R2·AWS) PUT presigned URL. UNSIGNED-PAYLOAD + path-style."""
    import hashlib
    import hmac

    parsed = urllib.parse.urlsplit(endpoint if "://" in endpoint else f"https://{endpoint}")
    host = parsed.netloc
    base_path = parsed.path.rstrip("/")
    canonical_uri = f"{base_path}/{urllib.parse.quote(bucket)}/{urllib.parse.quote(key)}".replace("//", "/")
    now = time.gmtime()
    amz_date = time.strftime("%Y%m%dT%H%M%SZ", now)
    date_stamp = time.strftime("%Y%m%d", now)
    scope = f"{date_stamp}/{region}/s3/aws4_request"
    query = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{access_key}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(expires),
        "X-Amz-SignedHeaders": "host",
    }
    canonical_query = "&".join(
        f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}"
        for k, v in sorted(query.items())
    )
    canonical_request = "\n".join([
        "PUT", canonical_uri, canonical_query,
        f"host:{host}\n", "host", "UNSIGNED-PAYLOAD",
    ])
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256", amz_date, scope,
        hashlib.sha256(canonical_request.encode()).hexdigest(),
    ])

    def _sign(key_bytes: bytes, msg: str) -> bytes:
        return hmac.new(key_bytes, msg.encode(), hashlib.sha256).digest()

    k_date = _sign(f"AWS4{secret_key}".encode(), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, "s3")
    k_signing = _sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode(), hashlib.sha256).hexdigest()
    return f"{parsed.scheme}://{host}{canonical_uri}?{canonical_query}&X-Amz-Signature={signature}"


def _s3_upload(path: Path, conf: dict[str, Any]) -> dict[str, Any]:
    endpoint = conf.get("endpoint") or _env_first("INTERVIEW_REELS_S3_ENDPOINT", "R2_ENDPOINT", "S3_ENDPOINT")
    bucket = conf.get("bucket") or _env_first("INTERVIEW_REELS_S3_BUCKET", "R2_BUCKET", "S3_BUCKET")
    region = conf.get("region") or _env_first("INTERVIEW_REELS_S3_REGION", "R2_REGION") or "auto"
    access_key = conf.get("access_key_id") or _env_first("INTERVIEW_REELS_S3_ACCESS_KEY_ID", "R2_ACCESS_KEY_ID", "AWS_ACCESS_KEY_ID")
    secret_key = conf.get("secret_access_key") or _env_first("INTERVIEW_REELS_S3_SECRET_ACCESS_KEY", "R2_SECRET_ACCESS_KEY", "AWS_SECRET_ACCESS_KEY")
    public_base = (conf.get("public_base_url") or _env_first("INTERVIEW_REELS_S3_PUBLIC_BASE_URL")).rstrip("/")
    if not all([endpoint, bucket, access_key, secret_key]):
        raise PublishError("S3_NOT_CONFIGURED", "S3/R2 설정이 부족합니다.",
                           "hosting.s3의 endpoint·bucket·access_key_id·secret_access_key를 채우세요.")
    object_key = _object_key(path, conf.get("prefix") or "reels")
    url = _sigv4_presign_put(endpoint, bucket, object_key, region, access_key, secret_key)
    _http_upload(url, path, content_type="video/mp4")
    public_url = public_base or f"{endpoint.rstrip('/')}/{bucket}"
    return {"ok": True, "provider": "s3", "url": f"{public_url}/{urllib.parse.quote(object_key)}",
            "key": object_key, "bucket": bucket, "saved": True}


def _github_upload(path: Path, conf: dict[str, Any]) -> dict[str, Any]:
    token = conf.get("token") or _env_first("GITHUB_TOKEN", "GH_TOKEN")
    repo = conf.get("repo") or _env_first("INTERVIEW_REELS_GITHUB_REPO") or ""
    if not token or not repo:
        raise PublishError("GITHUB_NOT_CONFIGURED", "GitHub repo/token이 없습니다.",
                           "hosting.github에 repo('owner/name')와 token(Contents 쓰기)을 넣으세요.")
    prefix = conf.get("tag_prefix") or "media"
    tag = f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    release = _http_json("POST", f"https://api.github.com/repos/{repo}/releases", json_body={
        "tag_name": tag, "name": tag, "prerelease": True, "draft": False,
    }, headers=headers)
    upload_url = (release.json.get("upload_url") or "").split("{")[0]
    if not upload_url:
        raise PublishError("GITHUB_RELEASE_FAILED", "Release를 만들지 못했습니다.", release.text[:300])
    asset = _http_upload(
        f"{upload_url}?name={urllib.parse.quote(path.name)}", path,
        method="POST", content_type="video/mp4", headers=headers,
    )
    url = (asset.json or {}).get("browser_download_url")
    if not url:
        raise PublishError("GITHUB_ASSET_FAILED", "자산 업로드 URL을 받지 못했습니다.", asset.text[:300])
    return {"ok": True, "provider": "github", "url": url, "key": path.name, "tag": tag, "saved": True}


# -------------------------------------------------------------- Instagram


def _ig(channel: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    return channel_profile(channel, cfg).get("instagram") or {}


def _ig_creds(channel: str) -> tuple[str, str, str]:
    ig = _ig(channel)
    user_id = ig.get("ig_user_id") or os.environ.get("INTERVIEW_REELS_IG_USER_ID") or ""
    token = ig.get("access_token") or os.environ.get("INTERVIEW_REELS_IG_ACCESS_TOKEN") or ""
    version = ig.get("api_version") or DEFAULT_GRAPH_VERSION
    if not user_id or not token:
        raise PublishError(
            "IG_NOT_CONFIGURED", f"'{channel}' Instagram 자격 증명이 없습니다.",
            "ig_user_id(숫자 ID)와 PAGE_ACCESS_TOKEN(장기 토큰)이 필요합니다.",
        )
    return user_id, token, version


def instagram_create_reel(channel: str, video_url: str, caption: str = "",
                          share_to_feed: bool = True, thumb_offset_ms: int | None = None) -> dict[str, Any]:
    user_id, token, version = _ig_creds(channel)
    if len(caption) > 2200:
        caption = caption[:2197] + "…"
    form: dict[str, Any] = {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "share_to_feed": "true" if share_to_feed else "false",
        "access_token": token,
    }
    if thumb_offset_ms is not None:
        form["thumb_offset"] = str(int(thumb_offset_ms))
    resp = _http_json("POST", f"{GRAPH_BASE}/{version}/{user_id}/media", form=form, timeout=180)
    container = resp.json.get("id")
    if not container:
        raise PublishError("IG_NO_CONTAINER", "미디어 컨테이너 id를 받지 못했습니다.", resp.text[:300])
    return {"ok": True, "container_id": container, "channel": channel}


def _poll_container(url: str, token: str, done: set[str], timeout: float,
                    interval: float, fields: str, error_field: str = "status") -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        resp = _http_json("GET", url, params={"fields": fields, "access_token": token}, timeout=60)
        data = resp.json
        last = data
        state = str(data.get(error_field) or data.get("status_code") or "").upper()
        if state in done:
            return data
        if state in {"ERROR", "EXPIRED", "FAILED"}:
            msg = data.get("error_message") or data.get("status") or state
            raise PublishError("CONTAINER_FAILED", f"미디어 처리 실패: {msg}", json.dumps(data, ensure_ascii=False)[:300])
        time.sleep(interval)
    raise PublishError("CONTAINER_TIMEOUT", f"{timeout:.0f}초 안에 처리가 끝나지 않았습니다.",
                       f"마지막 상태: {json.dumps(last, ensure_ascii=False)[:300]}")


def instagram_wait(container_id: str, token: str, version: str = DEFAULT_GRAPH_VERSION,
                   timeout: float = 600, interval: float = 5) -> dict[str, Any]:
    return _poll_container(
        f"{GRAPH_BASE}/{version}/{container_id}", token,
        done={"FINISHED", "PUBLISHED"}, timeout=timeout, interval=interval,
        fields="status_code,status", error_field="status_code",
    )


def instagram_publish(channel: str, container_id: str) -> dict[str, Any]:
    user_id, token, version = _ig_creds(channel)
    resp = _http_json("POST", f"{GRAPH_BASE}/{version}/{user_id}/media_publish",
                      form={"creation_id": container_id, "access_token": token}, timeout=180)
    media_id = resp.json.get("id")
    if not media_id:
        raise PublishError("IG_PUBLISH_FAILED", "게시 id를 받지 못했습니다.", resp.text[:300])
    info: dict[str, Any] = {"ok": True, "platform": "instagram", "channel": channel,
                            "media_id": media_id, "url": None}
    try:
        meta = _http_json("GET", f"{GRAPH_BASE}/{version}/{media_id}",
                          params={"fields": "permalink,media_type,timestamp", "access_token": token})
        info["url"] = meta.json.get("permalink")
        info["media_type"] = meta.json.get("media_type")
        info["timestamp"] = meta.json.get("timestamp")
    except PublishError:
        pass
    return info


def upload_instagram_reel(
    channel: str,
    video_path: str | Path,
    caption: str = "",
    video_url: str | None = None,
    hosting_provider: str | None = None,
    share_to_feed: bool = True,
    poll_timeout: float = 600,
) -> dict[str, Any]:
    path = Path(video_path)
    probe = None
    try:
        probe = media.probe(path)
        if probe.get("duration_sec") and probe["duration_sec"] > 900:
            raise PublishError("IG_TOO_LONG", "릴스는 15분을 넘을 수 없습니다.",
                               f"현재 {probe['duration_sec']:.0f}초")
    except media.MediaError:
        pass
    hosted = resolve_video_url(path, hosting_provider=hosting_provider, existing_url=video_url)
    created = instagram_create_reel(channel, hosted["url"], caption=caption, share_to_feed=share_to_feed)
    _, token, version = _ig_creds(channel)
    instagram_wait(created["container_id"], token, version=version, timeout=poll_timeout)
    result = instagram_publish(channel, created["container_id"])
    result["hosted_url_provider"] = hosted.get("provider")
    if probe:
        result["duration_sec"] = probe.get("duration_sec")
    return result


def meta_exchange_long_lived_token(app_id: str, app_secret: str, short_token: str,
                                   version: str = DEFAULT_GRAPH_VERSION) -> dict[str, Any]:
    """짧은 Facebook 사용자 토큰(1시간) → 장기 토큰(약 60일).

    여기서 받은 장기 사용자 토큰으로 /me/accounts를 부르면 페이지 토큰은 만료가 없습니다.
    """
    resp = _http_json("GET", f"{GRAPH_BASE}/{version}/oauth/access_token", params={
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": short_token,
    })
    token = resp.json.get("access_token")
    if not token:
        raise PublishError("FB_NO_TOKEN", "장기 토큰을 받지 못했습니다.", resp.text[:300])
    return {"ok": True, "access_token": token, "token_type": resp.json.get("token_type"),
            "expires_in": resp.json.get("expires_in"),
            "note": "이 장기 토큰으로 discover를 다시 실행해 페이지 토큰(만료 없음)을 받으세요."}


def threads_exchange_long_lived_token(app_secret: str, short_token: str) -> dict[str, Any]:
    """Threads 짧은 토큰 → 60일 장기 토큰."""
    resp = _http_json("GET", f"{THREADS_BASE}/access_token", params={
        "grant_type": "th_exchange_token",
        "client_secret": app_secret,
        "access_token": short_token,
    })
    token = resp.json.get("access_token")
    if not token:
        raise PublishError("THREADS_NO_TOKEN", "장기 토큰을 받지 못했습니다.", resp.text[:300])
    return {"ok": True, "access_token": token, "expires_in": resp.json.get("expires_in"),
            "note": "60일마다 threads-refresh로 갱신하세요."}


def threads_refresh_long_lived_token(token: str) -> dict[str, Any]:
    """Threads 60일 토큰을 한 번 더 60일로 갱신(만료 7일 전부터 가능)."""
    resp = _http_json("GET", f"{THREADS_BASE}/refresh_access_token", params={
        "grant_type": "th_refresh_token",
        "access_token": token,
    })
    refreshed = resp.json.get("access_token") or token
    return {"ok": True, "access_token": refreshed, "expires_in": resp.json.get("expires_in")}


def facebook_list_ig_accounts(fb_token: str, version: str = DEFAULT_GRAPH_VERSION) -> dict[str, Any]:
    """Facebook 페이지에 연결된 Instagram 프로페셔널 계정 id를 찾는다(ig_user_id 설정용)."""
    resp = _http_json(
        "GET", f"{GRAPH_BASE}/{version}/me/accounts",
        params={"fields": "id,name,instagram_business_account{id,username},access_token", "access_token": fb_token, "limit": "100"},
    )
    pages = []
    for page in resp.json.get("data") or []:
        ig = page.get("instagram_business_account") or {}
        pages.append({
            "page_id": page.get("id"),
            "page_name": page.get("name"),
            "ig_user_id": ig.get("id"),
            "ig_username": ig.get("username"),
            "page_access_token": page.get("access_token"),
        })
    return {"ok": True, "pages": pages}


# ---------------------------------------------------------------- Threads


def _th(channel: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    return channel_profile(channel, cfg).get("threads") or {}


def _threads_creds(channel: str) -> tuple[str, str, str]:
    th = _th(channel)
    user_id = th.get("user_id") or os.environ.get("INTERVIEW_REELS_THREADS_USER_ID") or "me"
    token = th.get("access_token") or os.environ.get("INTERVIEW_REELS_THREADS_ACCESS_TOKEN") or ""
    version = th.get("api_version") or DEFAULT_THREADS_VERSION
    if not token:
        raise PublishError(
            "THREADS_NOT_CONFIGURED", f"'{channel}' Threads 액세스 토큰이 없습니다.",
            "Threads API 장기 액세스 토큰(60일)을 넣으세요. user_id는 'me'로 두면 자동 해석합니다.",
        )
    return user_id, token, version


def threads_create(channel: str, text: str = "", video_url: str | None = None,
                   media_type: str | None = None) -> dict[str, Any]:
    user_id, token, version = _threads_creds(channel)
    if len(text) > 500:
        text = text[:497] + "…"
    form: dict[str, Any] = {"media_type": media_type or ("VIDEO" if video_url else "TEXT"), "access_token": token}
    if text:
        form["text"] = text
    if video_url:
        form["video_url"] = video_url
    resp = _http_json("POST", f"{THREADS_BASE}/{version}/{user_id}/threads", form=form, timeout=180)
    container = resp.json.get("id")
    if not container:
        raise PublishError("THREADS_NO_CONTAINER", "컨테이너 id를 받지 못했습니다.", resp.text[:300])
    return {"ok": True, "container_id": container, "channel": channel}


def threads_wait(container_id: str, token: str, version: str = DEFAULT_THREADS_VERSION,
                 timeout: float = 600, interval: float = 5) -> dict[str, Any]:
    return _poll_container(
        f"{THREADS_BASE}/{version}/{container_id}", token,
        done={"FINISHED", "PUBLISHED"}, timeout=timeout, interval=interval,
        fields="status,error_message", error_field="status",
    )


def threads_publish(channel: str, container_id: str) -> dict[str, Any]:
    user_id, token, version = _threads_creds(channel)
    resp = _http_json("POST", f"{THREADS_BASE}/{version}/{user_id}/threads_publish",
                      form={"creation_id": container_id, "access_token": token}, timeout=180)
    media_id = resp.json.get("id")
    if not media_id:
        raise PublishError("THREADS_PUBLISH_FAILED", "게시 id를 받지 못했습니다.", resp.text[:300])
    info: dict[str, Any] = {"ok": True, "platform": "threads", "channel": channel,
                            "media_id": media_id, "url": None}
    try:
        meta = _http_json("GET", f"{THREADS_BASE}/{version}/{media_id}",
                          params={"fields": "permalink,timestamp,media_type", "access_token": token})
        info["url"] = meta.json.get("permalink")
        info["timestamp"] = meta.json.get("timestamp")
    except PublishError:
        pass
    return info


def post_threads(
    channel: str,
    text: str | None = None,
    video_path: str | Path | None = None,
    video_url: str | None = None,
    hosting_provider: str | None = None,
    poll_timeout: float = 600,
) -> dict[str, Any]:
    hosted_url = video_url
    provider = None
    if not hosted_url and video_path:
        hosted = resolve_video_url(video_path, hosting_provider=hosting_provider)
        hosted_url, provider = hosted["url"], hosted.get("provider")
    created = threads_create(channel, text=text or "", video_url=hosted_url)
    _, token, version = _threads_creds(channel)
    if hosted_url:
        threads_wait(created["container_id"], token, version=version, timeout=poll_timeout)
    result = threads_publish(channel, created["container_id"])
    if provider:
        result["hosted_url_provider"] = provider
    return result


# ------------------------------------------------------------------ status


def check_status(brand: str | None = None, live: bool = False) -> dict[str, Any]:
    """어떤 채널/플랫폼 토큰이 준비됐고 무엇이 비었는지 한눈에."""
    cfg = load_config()
    names = [normalize_channel(brand)] if brand else list((cfg.get("channels") or {}).keys())
    channels: dict[str, Any] = {}
    remaining = 0
    done = 0
    next_steps: list[str] = []
    for name in names:
        profile = (cfg.get("channels") or {}).get(name) or {}
        entry: dict[str, Any] = {"label": profile.get("label") or name.upper()}
        for platform in PLATFORMS:
            conf = profile.get(platform) or {}
            missing = [f for f in REQUIRED_FIELDS[platform] if not str(conf.get(f) or "").strip()]
            item: dict[str, Any] = {"configured": not missing, "missing": missing}
            if not missing:
                done += 1
                if live:
                    try:
                        item["live"] = _live_check(name, platform)
                    except PublishError as exc:
                        item["live"] = exc.as_dict()
            else:
                remaining += 1
                next_steps.append(f"{name}/{platform}: {', '.join(missing)} 설정")
            if platform == "youtube":
                item["privacy_status"] = conf.get("privacy_status") or "public"
            if platform == "instagram" and conf.get("ig_user_id"):
                item["ig_user_id"] = conf.get("ig_user_id")
            if platform == "threads" and conf.get("user_id"):
                item["user_id"] = conf.get("user_id")
            entry[platform] = item
        channels[name] = entry

    hosting = _hosting(cfg)
    provider = (hosting.get("provider") or "none").lower()
    hosting_ready = provider not in {"", "none", "off"}
    if not hosting_ready:
        next_steps.append("hosting: Instagram·Threads용 Supabase Storage / S3(R2) / GitHub Release 중 하나 설정")
    return {
        "ok": True,
        "config_path": str(config_path()),
        "config_exists": config_path().exists(),
        "hosting": {"provider": provider, "configured": hosting_ready},
        "channels": channels,
        "summary": {"ready": done, "remaining": remaining,
                    "platform_total": len(names) * len(PLATFORMS)},
        "next_steps": next_steps,
    }


def _live_check(channel: str, platform: str) -> dict[str, Any]:
    if platform == "youtube":
        info = youtube_channel_info(channel)
        return {k: info.get(k) for k in ("ok", "channel_id", "title", "subscribers", "videos")}
    if platform == "instagram":
        user_id, token, version = _ig_creds(channel)
        resp = _http_json("GET", f"{GRAPH_BASE}/{version}/{user_id}",
                          params={"fields": "id,username,followers_count,media_count", "access_token": token})
        return {"ok": True, **(resp.json or {})}
    user_id, token, version = _threads_creds(channel)
    resp = _http_json("GET", f"{THREADS_BASE}/{version}/{user_id}",
                      params={"fields": "id,username,threads_profile_picture_url", "access_token": token})
    return {"ok": True, **(resp.json or {})}


# -------------------------------------------------------------- orchestrate


def publish(
    file_path: str | Path,
    brand: str = DEFAULT_CHANNEL,
    platforms: Any = None,
    title: str = "",
    description: str = "",
    caption: str = "",
    tags: list[str] | None = None,
    privacy_status: str | None = None,
    publish_at: str | None = None,
    as_short: bool = True,
    instagram_video_url: str | None = None,
    threads_text: str | None = None,
    hosting_provider: str | None = None,
    dry_run: bool = False,
    poll_timeout: float = 600,
) -> dict[str, Any]:
    """한 파일을 여러 플랫폼에 올린다. 플랫폼별 성공/실패를 따로 돌려준다."""
    name = normalize_channel(brand)
    plats = normalize_platforms(platforms)
    path = Path(file_path).expanduser()
    if not path.exists():
        raise PublishError("FILE_NOT_FOUND", f"파일이 없습니다: {path}")
    cfg = load_config()
    profile = channel_profile(name, cfg)
    caption = caption or description
    results: dict[str, Any] = {}
    hosted_url = instagram_video_url
    hosted_provider = None

    for platform in plats:
        try:
            if platform == "youtube":
                if dry_run:
                    yt = _yt(name, cfg)
                    results[platform] = {
                        "ok": True, "status": "planned", "platform": platform,
                        "title": title or path.stem,
                        "privacy_status": privacy_status or yt.get("privacy_status") or "public",
                        "publish_at": publish_at,
                        "endpoint": f"{YT_UPLOAD}?uploadType=resumable&part=snippet,status",
                    }
                    continue
                results[platform] = youtube_upload(
                    name, path, title=title or path.stem, description=description or caption,
                    tags=tags, privacy_status=privacy_status, publish_at=publish_at,
                    as_short=as_short,
                )
            elif platform == "instagram":
                if not hosted_url:
                    if dry_run:
                        results[platform] = {
                            "ok": True, "status": "planned", "platform": platform,
                            "caption_chars": len(caption),
                            "note": "게시하려면 영상 공개 URL(호스팅)이 필요합니다.",
                            "hosting": (_hosting(cfg).get("provider") or "none"),
                        }
                        continue
                    hosted = resolve_video_url(path, hosting_provider=hosting_provider)
                    hosted_url, hosted_provider = hosted["url"], hosted.get("provider")
                if dry_run:
                    results[platform] = {"ok": True, "status": "planned", "platform": platform,
                                         "video_url": hosted_url, "caption_chars": len(caption)}
                    continue
                results[platform] = upload_instagram_reel(
                    name, path, caption=caption, video_url=hosted_url,
                    hosting_provider=hosting_provider, poll_timeout=poll_timeout,
                )
                if publish_at:
                    results[platform]["note"] = "Instagram API는 예약 게시를 지원하지 않아 바로 올라갑니다."
            elif platform == "threads":
                text = threads_text if threads_text is not None else (caption or title)
                if dry_run:
                    results[platform] = {"ok": True, "status": "planned", "platform": platform,
                                         "text_chars": len(text or ""),
                                         "with_video": bool(hosted_url or _hosting(cfg).get("provider") not in {None, "", "none", "off"})}
                    continue
                results[platform] = post_threads(
                    name, text=text, video_path=None if hosted_url else path,
                    video_url=hosted_url, hosting_provider=hosting_provider,
                    poll_timeout=poll_timeout,
                )
        except PublishError as exc:
            results[platform] = {**exc.as_dict(), "status": "failed", "platform": platform}
        except Exception as exc:  # noqa: BLE001 - 한 플랫폼 실패가 나머지를 막지 않게
            results[platform] = {"ok": False, "status": "failed", "platform": platform,
                                 "error": type(exc).__name__, "message": str(exc)[:500]}
        if results.get(platform, {}).get("ok"):
            results[platform].setdefault("status", "published")

    ok_count = sum(1 for r in results.values() if r.get("ok"))
    return {
        "ok": bool(results) and ok_count == len(results),
        "dry_run": dry_run,
        "channel": name,
        "file": str(path),
        "results": results,
        "summary": {
            "requested": len(plats),
            "ok": ok_count,
            "failed": len(plats) - ok_count,
        },
    }


# --------------------------------------------------------------------- CLI


def _print(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="interview_reels_mcp.publisher",
                                     description="공식 API 멀티 업로더 (YouTube · Instagram · Threads)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="토큰 설정 현황")
    p_status.add_argument("--brand", default=None)
    p_status.add_argument("--live", action="store_true", help="실제 API로 계정 확인")

    p_url = sub.add_parser("auth-url", help="YouTube 1회 동의 URL")
    p_url.add_argument("--channel", required=True)
    p_url.add_argument("--redirect-uri", default=None)

    p_ex = sub.add_parser("auth-exchange", help="YouTube code → refresh token 저장")
    p_ex.add_argument("--channel", required=True)
    p_ex.add_argument("--code", required=True)
    p_ex.add_argument("--redirect-uri", default=None)

    p_set = sub.add_parser("set", help="자격 증명 저장")
    p_set.add_argument("--channel", required=True)
    p_set.add_argument("--platform", required=True)
    p_set.add_argument("--field", required=True)
    p_set.add_argument("--value", required=True)

    p_host = sub.add_parser("hosting", help="영상 호스팅 설정 저장")
    p_host.add_argument("--provider", required=True, choices=["none", "supabase", "s3", "r2", "github"])
    p_host.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                        help="예: --set url=https://xxx.supabase.co --set service_key=...")

    p_discover = sub.add_parser("discover", help="Facebook 페이지에서 IG 계정 id 찾기")
    p_discover.add_argument("--fb-token", required=True)

    p_fb = sub.add_parser("fb-long-token", help="Facebook 단기 토큰 → 약 60일 장기 토큰")
    p_fb.add_argument("--app-id", required=True)
    p_fb.add_argument("--app-secret", required=True)
    p_fb.add_argument("--token", required=True)

    p_th = sub.add_parser("threads-long-token", help="Threads 단기 토큰 → 60일 장기 토큰")
    p_th.add_argument("--app-secret", required=True)
    p_th.add_argument("--token", required=True)

    p_thr = sub.add_parser("threads-refresh", help="Threads 60일 토큰 갱신")
    p_thr.add_argument("--token", required=True)

    p_pub = sub.add_parser("publish", help="파일 업로드")
    p_pub.add_argument("file")
    p_pub.add_argument("--brand", default=DEFAULT_CHANNEL)
    p_pub.add_argument("--platforms", default="youtube,instagram,threads")
    p_pub.add_argument("--title", default="")
    p_pub.add_argument("--description", default="")
    p_pub.add_argument("--caption-file", default=None)
    p_pub.add_argument("--tags", default="")
    p_pub.add_argument("--privacy", default=None, choices=["public", "unlisted", "private"])
    p_pub.add_argument("--publish-at", default=None)
    p_pub.add_argument("--no-short", action="store_true")
    p_pub.add_argument("--video-url", default=None)
    p_pub.add_argument("--threads-text", default=None)
    p_pub.add_argument("--hosting", default=None)
    p_pub.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "status":
            _print(check_status(brand=args.brand, live=args.live))
        elif args.cmd == "auth-url":
            _print(youtube_auth_url(args.channel, redirect_uri=args.redirect_uri))
        elif args.cmd == "auth-exchange":
            _print(youtube_exchange_code(args.channel, args.code, redirect_uri=args.redirect_uri))
        elif args.cmd == "set":
            _print({"ok": True, "saved": set_credential(args.channel, args.platform,
                                                        **{args.field: args.value})})
        elif args.cmd == "hosting":
            cfg = load_config(config_path())
            provider = "s3" if args.provider == "r2" else args.provider
            cfg.setdefault("hosting", {})["provider"] = provider
            target_key = provider if provider in {"supabase", "s3", "github"} else None
            if target_key:
                for pair in args.set:
                    k, _, v = pair.partition("=")
                    cfg["hosting"].setdefault(target_key, {})[k.strip()] = v.strip()
            save_config(cfg)
            _print({"ok": True, "hosting": mask_record(cfg["hosting"].get(provider) or {}),
                    "path": str(config_path())})
        elif args.cmd == "discover":
            _print(facebook_list_ig_accounts(args.fb_token))
        elif args.cmd == "fb-long-token":
            _print(meta_exchange_long_lived_token(args.app_id, args.app_secret, args.token))
        elif args.cmd == "threads-long-token":
            _print(threads_exchange_long_lived_token(args.app_secret, args.token))
        elif args.cmd == "threads-refresh":
            _print(threads_refresh_long_lived_token(args.token))
        elif args.cmd == "publish":
            caption = args.description
            if args.caption_file:
                caption = Path(args.caption_file).expanduser().read_text(encoding="utf-8")
            _print(publish(
                args.file, brand=args.brand, platforms=args.platforms,
                title=args.title or Path(args.file).stem, description=caption,
                caption=caption, tags=[t for t in re.split(r"[,\s]+", args.tags) if t],
                privacy_status=args.privacy, publish_at=args.publish_at,
                as_short=not args.no_short, instagram_video_url=args.video_url,
                threads_text=args.threads_text, hosting_provider=args.hosting,
                dry_run=args.dry_run,
            ))
        return 0
    except PublishError as exc:
        _print(exc.as_dict())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

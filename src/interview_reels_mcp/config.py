"""경로·환경변수 설정.

환경변수 (모두 선택):
  INTERVIEW_REELS_OUTPUT              결과물 기본 저장 폴더 (기본: ./reels)
  INTERVIEW_REELS_SOURCES             사용자 추가 채널 목록 JSON 경로
  INTERVIEW_REELS_COOKIES             yt-dlp cookies.txt 경로 (YouTube 봇 차단 우회)
  INTERVIEW_REELS_COOKIES_B64         cookies.txt 내용을 base64로 (파일을 못 두는 원격 서버용)
  INTERVIEW_REELS_REMOTE              1이면 원격 모드(파일 경로를 결과물 폴더 안으로 제한)
  INTERVIEW_REELS_AUTH_TOKEN          원격(--http) 접근 키, 24자 이상 필수
  INTERVIEW_REELS_PUBLISHERS_JSON     publishers.json 내용을 통째로(서버 비밀 환경변수용)
  INTERVIEW_REELS_COOKIES_FROM_BROWSER  예: chrome / safari / edge / firefox
  INTERVIEW_REELS_FONT_HEADLINE       헤드라인용 폰트(.ttf) 경로 덮어쓰기
  INTERVIEW_REELS_FONT_SUBTITLE       자막용 폰트(.ttf) 경로 덮어쓰기
  INTERVIEW_REELS_FFMPEG / _FFPROBE   실행 파일 경로 덮어쓰기
  INTERVIEW_REELS_HTTP_TIMEOUT        RSS·검색 HTTP 타임아웃(초, 기본 15)
  INTERVIEW_REELS_PUBLISHER_CONFIG    업로더 설정 JSON 경로 (기본 ~/.config/interview-reels-mcp/publishers.json)

업로더(publisher.py)는 추가로 SUPABASE_URL · SUPABASE_SERVICE_ROLE_KEY · GITHUB_TOKEN ·
INTERVIEW_REELS_S3_* 환경변수를 설정 파일 대신 받을 수 있다.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

APP_NAME = "interview-reels-mcp"

PACKAGE_DIR = Path(__file__).resolve().parent
ASSET_DIR = PACKAGE_DIR / "assets"
FONT_DIR = ASSET_DIR / "fonts"

# Noto Sans KR을 이름만 정리해 번들한 static 폰트 (VF 아님)
FONT_HEADLINE = Path(os.environ.get("INTERVIEW_REELS_FONT_HEADLINE") or FONT_DIR / "InterviewReels-Black.ttf")
FONT_SUBTITLE = Path(os.environ.get("INTERVIEW_REELS_FONT_SUBTITLE") or FONT_DIR / "InterviewReels-Bold.ttf")

FFMPEG = os.environ.get("INTERVIEW_REELS_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = os.environ.get("INTERVIEW_REELS_FFPROBE") or shutil.which("ffprobe") or "ffprobe"

HTTP_TIMEOUT = float(os.environ.get("INTERVIEW_REELS_HTTP_TIMEOUT", "15"))
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)


def output_root() -> Path:
    """결과물을 저장할 기본 폴더."""
    raw = os.environ.get("INTERVIEW_REELS_OUTPUT")
    return Path(raw).expanduser() if raw else Path.cwd() / "reels"


def sources_file() -> Path:
    """사용자가 추가한 채널 목록을 보관하는 JSON 파일."""
    raw = os.environ.get("INTERVIEW_REELS_SOURCES")
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".config" / APP_NAME / "sources.json"


def publisher_config_file() -> Path:
    """업로더 자격 증명·호스팅 설정 JSON 경로."""
    raw = os.environ.get("INTERVIEW_REELS_PUBLISHER_CONFIG")
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".config" / APP_NAME / "publishers.json"


def cache_dir() -> Path:
    d = Path.home() / ".cache" / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cookies_from_b64() -> str:
    """INTERVIEW_REELS_COOKIES_B64(cookies.txt를 base64로)를 0600 파일로 풀어 경로를 돌려준다.

    파일을 올릴 수 없는 원격 서버용. 데이터센터 IP는 YouTube 봇 확인에 자주 걸린다.
    """
    raw = (os.environ.get("INTERVIEW_REELS_COOKIES_B64") or "").strip()
    if not raw:
        return ""
    import base64

    target = cache_dir() / "cookies.txt"
    try:
        data = base64.b64decode(raw)
    except ValueError:
        return ""
    if not target.exists() or target.read_bytes() != data:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    return str(target)


def ytdlp_cookie_opts() -> dict:
    """yt-dlp 옵션에 넣을 쿠키 설정."""
    opts: dict = {}
    cookie_file = os.environ.get("INTERVIEW_REELS_COOKIES") or _cookies_from_b64()
    if cookie_file and Path(cookie_file).expanduser().exists():
        opts["cookiefile"] = str(Path(cookie_file).expanduser())
    browser = os.environ.get("INTERVIEW_REELS_COOKIES_FROM_BROWSER")
    if browser:
        # "chrome" 또는 "chrome:Profile 1"
        if ":" in browser:
            name, profile = browser.split(":", 1)
            opts["cookiesfrombrowser"] = (name.strip(), profile.strip(), None, None)
        else:
            opts["cookiesfrombrowser"] = (browser.strip(),)
    return opts

"""원격 배포 보안 장치 테스트 — 접근 키, 파일 경로 가두기, 환경변수 설정, 사용자 채널.

실행: pytest tests/remote_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from interview_reels_mcp import publisher as pub  # noqa: E402
from interview_reels_mcp import remote  # noqa: E402

TOKEN = "t" * 32


@pytest.fixture
def remote_env(tmp_path, monkeypatch):
    out = tmp_path / "reels"
    out.mkdir()
    monkeypatch.setenv("INTERVIEW_REELS_REMOTE", "1")
    monkeypatch.setenv("INTERVIEW_REELS_OUTPUT", str(out))
    monkeypatch.setenv("INTERVIEW_REELS_PUBLISHER_CONFIG", str(tmp_path / "publishers.json"))
    return out


# ------------------------------------------------------------------ paths


def test_paths_outside_output_rejected(remote_env):
    with pytest.raises(remote.RemotePathError):
        remote.ensure_local_allowed("/etc/passwd")
    with pytest.raises(remote.RemotePathError):
        remote.ensure_local_allowed(str(remote_env / ".." / "secret.mp4"))
    with pytest.raises(remote.RemotePathError):
        remote.check_output_dir("/tmp/elsewhere")


def test_paths_inside_output_and_urls_allowed(remote_env):
    remote.ensure_local_allowed(str(remote_env / "a" / "reel.mp4"))
    remote.ensure_local_allowed("https://www.youtube.com/watch?v=abc")
    remote.ensure_local_allowed(None)
    remote.ensure_local_allowed("")


def test_local_mode_is_unrestricted(monkeypatch):
    monkeypatch.delenv("INTERVIEW_REELS_REMOTE", raising=False)
    remote.ensure_local_allowed("/etc/passwd")  # 로컬(stdio)은 기존 동작 그대로


def test_server_tool_refuses_outside_path(remote_env):
    from interview_reels_mcp import server

    out = json.loads(server.publish_reel(file_path="/etc/passwd", dry_run=True))
    assert out["ok"] is False and out["error"] == "PATH_NOT_ALLOWED"
    out = json.loads(server.inspect_video(url="/etc/hostname"))
    assert out["error"] == "PATH_NOT_ALLOWED"


# ------------------------------------------------------------------- auth


def _call(app, path="/mcp", query=b"", headers=()):
    sent = []

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"inner"})

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(msg):
        sent.append(msg)

    scope = {"type": "http", "path": path, "query_string": query,
             "headers": [(k.encode(), v.encode()) for k, v in headers]}
    asyncio.run(remote.AuthMiddleware(inner, TOKEN)(scope, receive, send))
    return sent[0]["status"], sent[1]["body"]


def test_auth_requires_key():
    assert _call(None)[0] == 401
    assert _call(None, headers=[("authorization", "Bearer wrong")])[0] == 401
    assert _call(None, query=b"key=wrong")[0] == 401


def test_auth_accepts_header_or_query():
    assert _call(None, headers=[("authorization", f"Bearer {TOKEN}")]) == (200, b"inner")
    assert _call(None, query=f"key={TOKEN}".encode()) == (200, b"inner")


def test_healthz_open():
    assert _call(None, path="/healthz") == (200, b"ok")


def test_short_token_refuses_to_start(monkeypatch):
    monkeypatch.setenv("INTERVIEW_REELS_AUTH_TOKEN", "short")
    with pytest.raises(SystemExit):
        remote.build_http_app(object())


def test_build_http_app_wraps_mcp(monkeypatch):
    from interview_reels_mcp import server

    monkeypatch.setenv("INTERVIEW_REELS_AUTH_TOKEN", TOKEN)
    app = remote.build_http_app(server.mcp)
    assert isinstance(app, remote.AuthMiddleware)


# ----------------------------------------------------------- env config


def test_env_json_config_and_custom_channel(remote_env, monkeypatch):
    monkeypatch.setenv("INTERVIEW_REELS_PUBLISHERS_JSON", json.dumps({
        "channels": {
            "alpha": {"label": "Alpha Channel",
                      "threads": {"user_id": "me", "access_token": "THREADS_SECRET_TOKEN"}},
            "beta": {"instagram": {"ig_user_id": "1784", "access_token": "IG_SECRET_TOKEN"}},
        }
    }))
    cfg = pub.load_config()
    assert cfg["channels"]["beta"]["instagram"]["ig_user_id"] == "1784"
    assert cfg["channels"]["beta"]["youtube"]["category_id"] == "28"  # 기본값 유지
    assert pub.normalize_channel("Alpha") == "alpha"
    assert pub._threads_creds("alpha")[1] == "THREADS_SECRET_TOKEN"
    assert pub.normalize_channel("beta") == "beta"
    pub.channel_profile("beta")

    # set_credential은 환경변수 비밀값을 파일로 옮겨 적지 않는다
    pub.set_credential("beta", "youtube", refresh_token="R" * 20)
    saved = Path(os.environ["INTERVIEW_REELS_PUBLISHER_CONFIG"]).read_text()
    assert "IG_SECRET_TOKEN" not in saved and "THREADS_SECRET_TOKEN" not in saved
    assert "R" * 20 in saved


def test_unknown_channel_still_rejected(remote_env, monkeypatch):
    monkeypatch.delenv("INTERVIEW_REELS_PUBLISHERS_JSON", raising=False)
    with pytest.raises(pub.PublishError):
        pub.normalize_channel("nope")

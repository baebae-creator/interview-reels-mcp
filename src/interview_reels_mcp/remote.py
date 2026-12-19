"""원격(HTTP) 배포용 보안 장치.

로컬(stdio)에서는 아무것도 바꾸지 않는다. 원격 모드(INTERVIEW_REELS_REMOTE=1 또는 --http)에서만:

1) 접근 키: INTERVIEW_REELS_AUTH_TOKEN 이 있어야 서버가 뜬다.
   요청은 `Authorization: Bearer <키>` 헤더 또는 `?key=<키>` 쿼리 중 하나로 키를 보내야 한다.
   (claude.ai 커스텀 커넥터는 헤더를 못 넣으므로 URL 끝에 ?key=... 를 붙인다.)
2) 파일 경로 가두기: 렌더·업로드가 다루는 로컬 파일은 결과물 폴더(INTERVIEW_REELS_OUTPUT) 안만 허용.
   원격에서 누가 `/etc/...` 같은 서버 파일을 영상 URL·업로드 경로로 넘겨 빼내는 것을 막는다.
"""

from __future__ import annotations

import hmac
import os
import sys
from pathlib import Path
from urllib.parse import parse_qs

from . import config

TRUE_VALUES = {"1", "true", "yes", "on"}


class RemotePathError(ValueError):
    """원격 모드에서 허용되지 않은 경로."""

    def as_dict(self) -> dict:
        return {
            "ok": False,
            "error": "PATH_NOT_ALLOWED",
            "message": str(self),
            "hint": "원격 서버에서는 render_magazine_reel이 만든 결과물 폴더 안의 파일만 쓸 수 있습니다. "
                    "원본 영상은 http(s) URL로 넘기세요.",
        }


def is_remote() -> bool:
    return (os.environ.get("INTERVIEW_REELS_REMOTE") or "").strip().lower() in TRUE_VALUES


def _is_url(value: str) -> bool:
    return value.strip().lower().startswith(("http://", "https://"))


def ensure_local_allowed(value: str | os.PathLike | None, *, kind: str = "파일") -> None:
    """원격 모드에서 로컬 경로가 결과물 폴더 밖이면 거절한다. URL과 빈 값은 통과."""
    if not is_remote() or value is None:
        return
    text = str(value).strip()
    if not text or _is_url(text):
        return
    root = config.output_root().expanduser().resolve()
    target = Path(text).expanduser().resolve()
    if target != root and root not in target.parents:
        raise RemotePathError(f"{kind} 경로가 허용 폴더({root}) 밖입니다: {text}")


def check_output_dir(output_dir: str | None) -> str | None:
    """원격 모드에서는 output_dir 지정을 결과물 폴더 안으로만 허용한다."""
    if output_dir:
        ensure_local_allowed(output_dir, kind="output_dir")
    return output_dir


# ------------------------------------------------------------- auth (ASGI)


class AuthMiddleware:
    """Bearer 헤더 또는 ?key= 쿼리로 접근 키를 확인하는 ASGI 미들웨어. /healthz는 열어 둔다."""

    def __init__(self, app, token: str):  # noqa: ANN001
        self.app = app
        self.token = token.encode()

    def _authorized(self, scope) -> bool:  # noqa: ANN001
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers") or []}
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            if hmac.compare_digest(auth[7:].strip().encode(), self.token):
                return True
        query = parse_qs((scope.get("query_string") or b"").decode())
        for value in query.get("key", []):
            if hmac.compare_digest(value.encode(), self.token):
                return True
        return False

    async def __call__(self, scope, receive, send):  # noqa: ANN001
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope.get("path") == "/healthz":
            await send({"type": "http.response.start", "status": 200,
                        "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"ok"})
            return
        if not self._authorized(scope):
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"www-authenticate", b"Bearer")]})
            await send({"type": "http.response.body",
                        "body": b'{"error":"unauthorized","message":"access key required"}'})
            return
        return await self.app(scope, receive, send)


def build_http_app(mcp):  # noqa: ANN001
    """MCP 서버를 streamable-http ASGI 앱으로 만들고 접근 키 검사를 씌운다."""
    token = (os.environ.get("INTERVIEW_REELS_AUTH_TOKEN") or "").strip()
    if len(token) < 24:
        raise SystemExit(
            "INTERVIEW_REELS_AUTH_TOKEN(24자 이상)이 없어서 원격 서버를 띄우지 않습니다. "
            "예: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
        )
    try:  # mcp 2.x
        app = mcp.streamable_http_app(host="0.0.0.0", stateless_http=True)
    except TypeError:  # mcp 1.x
        mcp.settings.stateless_http = True
        mcp.settings.host = "0.0.0.0"
        app = mcp.streamable_http_app()
    return AuthMiddleware(app, token)


def serve_http(mcp) -> None:  # noqa: ANN001
    import uvicorn

    os.environ.setdefault("INTERVIEW_REELS_REMOTE", "1")
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8765"))
    app = build_http_app(mcp)
    print(f"interview-reels-mcp HTTP on {host}:{port}/mcp (remote mode)", file=sys.stderr)
    # access_log=False: ?key=가 URL에 들어가므로 접속 로그에 키가 남지 않게 끈다
    uvicorn.run(app, host=host, port=port, proxy_headers=True, forwarded_allow_ips="*", access_log=False)

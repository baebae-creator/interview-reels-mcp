"""공식 API 멀티 업로더 단위 테스트 — 실제 외부 업로드 없이 요청 구성을 검증한다.

실행: python tests/publisher_test.py   (또는 pytest)

무엇을 검사하나
- 설정 파일 0600 저장·병합, 채널/플랫폼 이름 정규화
- YouTube: 동의 URL 파라미터, code 교환, refresh token 업로드(resumable) 본문·#Shorts
- Instagram: 컨테이너 생성 → IN_PROGRESS/FINISHED 폴링 → publish → permalink
- Threads: 텍스트 게시, 영상 게시(폴링)
- 상태 점검: 빠진 자격 증명을 정확히 표시
- 호스팅: 미설정 오류, Supabase 공개/서명 URL, S3 SigV4 presign
- publish(): dry_run 계획, 한 플랫폼 실패해도 나머지 결과 유지
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from interview_reels_mcp import publisher as pub  # noqa: E402
from interview_reels_mcp.publisher import PublishError, Response  # noqa: E402

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"[{'OK ' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(f"{name}: {detail}")


@contextmanager
def patched(obj, name, value):
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, old)


@contextmanager
def temp_config(initial: dict | None = None):
    tmpdir = Path(tempfile.mkdtemp(prefix="pubtest_"))
    path = tmpdir / "publishers.json"
    if initial is not None:
        path.write_text(json.dumps(initial, ensure_ascii=False), encoding="utf-8")
    old = os.environ.get("INTERVIEW_REELS_PUBLISHER_CONFIG")
    os.environ["INTERVIEW_REELS_PUBLISHER_CONFIG"] = str(path)
    pub._TOKEN_CACHE.clear()
    try:
        yield path
    finally:
        if old is None:
            os.environ.pop("INTERVIEW_REELS_PUBLISHER_CONFIG", None)
        else:
            os.environ["INTERVIEW_REELS_PUBLISHER_CONFIG"] = old
        pub._TOKEN_CACHE.clear()


def sample_video() -> Path:
    path = ROOT / "tests" / ".sample_reel.mp4"
    if not path.exists():
        import subprocess
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30:duration=4",
             "-f", "lavfi", "-i", "sine=frequency=330:duration=4",
             "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-shortest", str(path)],
            check=True,
        )
    return path


def base_config() -> dict:
    return {
        "channels": {
            "news": {
                "youtube": {
                    "client_id": "cid.apps.googleusercontent.com",
                    "client_secret": "secret",
                    "refresh_token": "refresh-1",
                    "privacy_status": "unlisted",
                    "category_id": "28",
                },
                "instagram": {"ig_user_id": "17841400000000000", "access_token": "IGTOKEN"},
                "threads": {"user_id": "me", "access_token": "THTOKEN"},
            }
        }
    }


# ------------------------------------------------------------------ config


def test_config_roundtrip() -> None:
    with temp_config() as path:
        cfg = pub.load_config()
        check("config defaults", set(cfg["channels"]) == {"default"})
        pub.set_credential("default", "youtube", client_id="abc", client_secret="def")
        saved = json.loads(path.read_text(encoding="utf-8"))
        check("set_credential writes", saved["channels"]["default"]["youtube"]["client_id"] == "abc")
        mode = stat.S_IMODE(path.stat().st_mode)
        check("config mode 600", mode == 0o600, oct(mode))
        merged = pub.load_config()
        check("defaults merged into partial channel",
              merged["channels"]["default"]["youtube"]["privacy_status"] == "public")


def test_aliases() -> None:
    with temp_config():
        check("channel alias main → default", pub.normalize_channel("main") == "default")
    with temp_config(base_config()):
        check("custom channel name", pub.normalize_channel("News") == "news")
    check("platform alias ig", pub.normalize_platforms("ig,yt,스레드") == ["instagram", "youtube", "threads"])


# ----------------------------------------------------------------- YouTube


def test_auth_url() -> None:
    with temp_config(base_config()):
        info = pub.youtube_auth_url("news")
        url = info["url"]
        check("auth url host", url.startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
        check("auth url offline", "access_type=offline" in url and "prompt=consent" in url)
        check("auth url scope", "youtube.upload" in url)
        check("auth url redirect", "localhost%3A8080%2Foauth2callback" in url)


def test_exchange_code() -> None:
    with temp_config(base_config()):
        def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
            check("token endpoint", url == pub.YT_TOKEN_URL and form["grant_type"] == "authorization_code",
                  str(form))
            return Response(200, {}, {"refresh_token": "refresh-NEW", "access_token": "at"}, "")
        with patched(pub, "_http_json", fake_json), \
             patched(pub, "youtube_channel_info", lambda *a, **k: {"ok": True, "title": "뉴스 채널"}):
            info = pub.youtube_exchange_code("news", "CODE123")
        saved = pub.load_config()["channels"]["news"]["youtube"]["refresh_token"]
        check("refresh token saved", saved == "refresh-NEW", saved)
        check("account resolved", info.get("account", {}).get("title") == "뉴스 채널")


def test_access_token_refresh() -> None:
    with temp_config(base_config()):
        def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
            check("refresh grant", form["grant_type"] == "refresh_token" and form["refresh_token"] == "refresh-1")
            return Response(200, {}, {"access_token": "AT", "expires_in": 3600}, "")
        with patched(pub, "_http_json", fake_json):
            token = pub.youtube_access_token("news")
            again = pub.youtube_access_token("news")
        check("access token", token == "AT")
        check("access token cached", again == "AT")


def test_youtube_upload() -> None:
    video = sample_video()
    calls: list[tuple] = []
    with temp_config(base_config()):
        def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
            calls.append(("json", method, url, params, json_body, headers))
            return Response(200, {"location": "https://upload.google/session/1"}, {}, "")

        def fake_upload(url, path, *, method="PUT", headers=None, timeout=1800, content_type="video/mp4"):
            calls.append(("upload", url, method, path.name, content_type))
            return Response(200, {}, {"id": "VID123", "status": {"privacyStatus": "unlisted"}}, "")

        with patched(pub, "_http_json", fake_json), \
             patched(pub, "_http_upload", fake_upload), \
             patched(pub, "youtube_access_token", lambda *a, **k: "AT"):
            result = pub.youtube_upload(
                "news", video, title="테스트 제목", description="설명", tags=["#경제", "AI"],
                as_short=True,
            )
    init = calls[0]
    body = init[4]
    check("resumable init part", init[3]["uploadType"] == "resumable" and init[3]["part"] == "snippet,status")
    check("snippet title", body["snippet"]["title"] == "테스트 제목")
    check("shorts hashtag", "#Shorts" in body["snippet"]["description"])
    check("tags stripped", body["snippet"]["tags"] == ["경제", "AI"])
    check("privacy from channel", body["status"]["privacyStatus"] == "unlisted")
    check("upload put", calls[1][:4] == ("upload", "https://upload.google/session/1", "PUT", video.name))
    check("video id result", result["video_id"] == "VID123" and result["url"].endswith("VID123"))


def test_publish_at_requires_private() -> None:
    video = sample_video()
    with temp_config(base_config()):
        try:
            pub.youtube_upload("news", video, title="t", publish_at="2026-12-08 09:00",
                               privacy_status="public")
            check("publish_at guard", False, "예외가 없었음")
        except PublishError as exc:
            check("publish_at guard", exc.code == "BAD_PUBLISH_AT", exc.code)


def test_rfc3339() -> None:
    check("rfc3339 minute", pub._rfc3339("2026-12-08 09:00") == "2026-12-08T09:00:00+09:00")
    check("rfc3339 seconds", pub._rfc3339("2026-12-08T09:00:30") == "2026-12-08T09:00:30+09:00")
    check("rfc3339 keep tz", pub._rfc3339("2026-12-08T09:00:30Z") == "2026-12-08T09:00:30Z")


# --------------------------------------------------------------- Instagram


def test_instagram_reel_flow() -> None:
    with temp_config(base_config()):
        seq = [
            Response(200, {}, {"id": "container-1"}, ""),
            Response(200, {}, {"status_code": "IN_PROGRESS"}, ""),
            Response(200, {}, {"status_code": "FINISHED"}, ""),
            Response(200, {}, {"id": "media-1"}, ""),
            Response(200, {}, {"permalink": "https://www.instagram.com/reel/abc/"}, ""),
        ]
        seen: list[tuple] = []

        def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
            seen.append((method, url, params, form))
            return seq.pop(0)

        with patched(pub, "_http_json", fake_json), \
             patched(pub.time, "sleep", lambda *_: None):
            result = pub.upload_instagram_reel(
                "news", sample_video(), caption="캡션 #경제",
                video_url="https://cdn.example/reel.mp4", poll_timeout=5,
            )
    create = seen[0]
    check("ig container endpoint", create[1].endswith("/17841400000000000/media"), create[1])
    check("ig REELS type", create[3]["media_type"] == "REELS" and create[3]["video_url"].startswith("https://"))
    check("ig published", result["media_id"] == "media-1")
    check("ig permalink", result["url"].endswith("/reel/abc/"))


def test_instagram_timeout() -> None:
    with temp_config(base_config()):
        def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
            return Response(200, {}, {"status_code": "IN_PROGRESS"}, "")
        with patched(pub, "_http_json", fake_json), \
             patched(pub.time, "sleep", lambda *_: None), \
             patched(pub.time, "time", lambda: 0.0):
            try:
                pub.instagram_wait("c1", "tok", timeout=0)
                check("ig timeout raises", False, "예외 없음")
            except PublishError as exc:
                check("ig timeout raises", exc.code == "CONTAINER_TIMEOUT", exc.code)


# ----------------------------------------------------------------- Threads


def test_threads_text() -> None:
    with temp_config(base_config()):
        seen: list[tuple] = []
        seq = [
            Response(200, {}, {"id": "th-container"}, ""),
            Response(200, {}, {"id": "th-post"}, ""),
            Response(200, {}, {"permalink": "https://www.threads.net/@x/post/1"}, ""),
        ]

        def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
            seen.append((method, url, form))
            return seq.pop(0)

        with patched(pub, "_http_json", fake_json):
            result = pub.post_threads("news", text="오늘의 경제 한 입")
    check("threads create", seen[0][1].endswith("/me/threads") and seen[0][2]["media_type"] == "TEXT")
    check("threads publish", seen[1][1].endswith("/threads_publish") and seen[1][2]["creation_id"] == "th-container")
    check("threads permalink", result["url"].startswith("https://www.threads.net/"))


def test_threads_video() -> None:
    with temp_config(base_config()):
        states = ["IN_PROGRESS", "FINISHED"]
        seen: list[tuple] = []

        def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
            seen.append((method, url, form))
            if method == "POST" and url.endswith("/threads"):
                return Response(200, {}, {"id": "thv"}, "")
            if method == "GET" and url.endswith("/thv"):
                return Response(200, {}, {"status": states.pop(0)}, "")
            if method == "GET":
                return Response(200, {}, {"permalink": "https://www.threads.net/@x/post/9"}, "")
            return Response(200, {}, {"id": "thv-post"}, "")

        with patched(pub, "_http_json", fake_json), patched(pub.time, "sleep", lambda *_: None):
            result = pub.post_threads("news", text="영상", video_url="https://cdn/x.mp4", poll_timeout=5)
    check("threads video type", seen[0][2]["media_type"] == "VIDEO" and seen[0][2]["video_url"].endswith(".mp4"))
    check("threads video published", result["media_id"] == "thv-post")


# ------------------------------------------------------------------ status


def test_status_missing() -> None:
    with temp_config({}):
        status = pub.check_status()
    fn = status["channels"]["default"]
    check("status youtube missing", fn["youtube"]["missing"] == ["client_id", "client_secret", "refresh_token"])
    check("status ig missing", fn["instagram"]["missing"] == ["ig_user_id", "access_token"])
    check("status hosting missing", status["hosting"]["configured"] is False)
    check("status remaining", status["summary"]["remaining"] == 3, str(status["summary"]))
    check("status next steps", any("hosting" in s for s in status["next_steps"]))


def test_status_configured() -> None:
    with temp_config(base_config()):
        status = pub.check_status(brand="news")
    fn = status["channels"]["news"]
    check("status youtube ready", fn["youtube"]["configured"] is True)
    check("status ig ready", fn["instagram"]["configured"] is True)
    check("status threads ready", fn["threads"]["configured"] is True)
    check("status summary", status["summary"]["remaining"] == 0, str(status["summary"]))


# ----------------------------------------------------------------- hosting


def test_hosting_missing() -> None:
    with temp_config(base_config()):
        try:
            pub.resolve_video_url(sample_video())
            check("hosting guard", False, "예외 없음")
        except PublishError as exc:
            check("hosting guard", exc.code == "NO_HOSTING", exc.code)


def test_supabase_public() -> None:
    with temp_config({
        "hosting": {"provider": "supabase",
                    "supabase": {"url": "https://abc.supabase.co", "service_key": "sk", "bucket": "reels"}},
        "channels": base_config()["channels"],
    }):
        uploads: list[tuple] = []

        def fake_upload(url, path, *, method="PUT", headers=None, timeout=1800, content_type="video/mp4"):
            uploads.append((url, method, headers))
            return Response(200, {}, {}, "")

        class FakeHead:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with patched(pub, "_http_upload", fake_upload), \
             patched(pub.urllib.request, "urlopen", lambda *a, **k: FakeHead()):
            hosted = pub.resolve_video_url(sample_video())
    check("supabase upload url", uploads and "/storage/v1/object/reels/reels/" in uploads[0][0], uploads[0][0][:60])
    check("supabase public url", hosted["url"].startswith("https://abc.supabase.co/storage/v1/object/public/reels/"))


def test_supabase_signed_fallback() -> None:
    with temp_config({
        "hosting": {"provider": "supabase",
                    "supabase": {"url": "https://abc.supabase.co", "service_key": "sk", "bucket": "reels"}},
        "channels": base_config()["channels"],
    }):
        def fake_upload(*a, **k):
            return Response(200, {}, {}, "")

        def fake_head(*a, **k):
            raise pub.urllib.error.HTTPError("u", 400, "private", {}, None)

        def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
            check("sign endpoint", "/object/sign/reels/" in url, url)
            return Response(200, {}, {"signedURL": "/object/sign/reels/x.mp4?token=t"}, "")

        with patched(pub, "_http_upload", fake_upload), \
             patched(pub.urllib.request, "urlopen", fake_head), \
             patched(pub, "_http_json", fake_json):
            hosted = pub.resolve_video_url(sample_video())
    check("signed url", hosted["url"] == "https://abc.supabase.co/object/sign/reels/x.mp4?token=t", hosted["url"])


def test_meta_long_lived_tokens() -> None:
    calls: list[tuple] = []

    def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
        calls.append((url, params))
        if "oauth/access_token" in url:
            return Response(200, {}, {"access_token": "LONG_FB", "expires_in": 5184000}, "")
        if "refresh_access_token" in url:
            return Response(200, {}, {"access_token": "LONG_TH2", "expires_in": 5184000}, "")
        return Response(200, {}, {"access_token": "LONG_TH", "expires_in": 5184000}, "")

    with patched(pub, "_http_json", fake_json):
        fb = pub.meta_exchange_long_lived_token("appid", "secret", "short")
        th = pub.threads_exchange_long_lived_token("secret", "short")
        th2 = pub.threads_refresh_long_lived_token("LONG_TH")
    check("fb long token", fb["access_token"] == "LONG_FB" and calls[0][1]["grant_type"] == "fb_exchange_token")
    check("threads long token", th["access_token"] == "LONG_TH" and calls[1][1]["grant_type"] == "th_exchange_token")
    check("threads refresh", th2["access_token"] == "LONG_TH2" and calls[2][1]["grant_type"] == "th_refresh_token")


def test_facebook_pages() -> None:
    def fake_json(method, url, *, params=None, form=None, json_body=None, headers=None, timeout=120):
        check("accounts endpoint", url.endswith("/me/accounts"), url)
        return Response(200, {}, {"data": [
            {"id": "P1", "name": "뉴스 채널", "access_token": "PAGETOK",
             "instagram_business_account": {"id": "1784", "username": "news"}},
            {"id": "P2", "name": "페이지2"},
        ]}, "")
    with patched(pub, "_http_json", fake_json):
        out = pub.facebook_list_ig_accounts("USERTOK")
    check("pages parsed", len(out["pages"]) == 2 and out["pages"][0]["ig_user_id"] == "1784")
    check("page without ig", out["pages"][1]["ig_user_id"] is None)


def test_sigv4_presign() -> None:
    url = pub._sigv4_presign_put(
        "https://acc.r2.cloudflarestorage.com", "reels", "reels/a.mp4", "auto",
        "AKIDEXAMPLE", "SECRET", expires=600,
    )
    check("presign host", url.startswith("https://acc.r2.cloudflarestorage.com/reels/reels/a.mp4?"))
    check("presign algorithm", "X-Amz-Algorithm=AWS4-HMAC-SHA256" in url)
    check("presign scope", "X-Amz-Credential=AKIDEXAMPLE%2F" in url and "%2Fauto%2Fs3%2Faws4_request" in url)
    check("presign signature", "X-Amz-Signature=" in url and len(url.rsplit("X-Amz-Signature=", 1)[1]) == 64)


# ------------------------------------------------------------- orchestrate


def test_publish_dry_run() -> None:
    with temp_config(base_config()):
        result = pub.publish(sample_video(), brand="news", title="제목", dry_run=True)
    check("dry run ok", result["ok"] is True and result["dry_run"] is True)
    check("dry run planned all",
          all(result["results"][p]["status"] == "planned" for p in ("youtube", "instagram", "threads")),
          str(result["results"]))


def test_publish_partial_failure() -> None:
    with temp_config(base_config()):
        def boom(*a, **k):
            raise PublishError("TEST_FAIL", "유튜브 실패")

        with patched(pub, "youtube_upload", boom), \
             patched(pub, "upload_instagram_reel", lambda *a, **k: {"ok": True, "platform": "instagram", "media_id": "m"}), \
             patched(pub, "post_threads", lambda *a, **k: {"ok": True, "platform": "threads", "media_id": "t"}):
            result = pub.publish(sample_video(), brand="news",
                                 platforms=["youtube", "instagram", "threads"], caption="c",
                                 instagram_video_url="https://cdn.example/reel.mp4")
    check("partial ok false", result["ok"] is False)
    check("partial youtube failed", result["results"]["youtube"]["status"] == "failed")
    check("partial ig ok", result["results"]["instagram"]["ok"] is True)
    check("partial summary", result["summary"] == {"requested": 3, "ok": 2, "failed": 1}, str(result["summary"]))


def test_publish_unknown_platform() -> None:
    with temp_config(base_config()):
        try:
            pub.publish(sample_video(), platforms=["tiktok"])
            check("unknown platform", False, "예외 없음")
        except PublishError as exc:
            check("unknown platform", exc.code == "UNKNOWN_PLATFORM", exc.code)


TESTS = [
    test_config_roundtrip, test_aliases, test_auth_url, test_exchange_code,
    test_access_token_refresh, test_youtube_upload, test_publish_at_requires_private,
    test_rfc3339, test_instagram_reel_flow, test_instagram_timeout, test_threads_text,
    test_threads_video, test_status_missing, test_status_configured, test_hosting_missing,
    test_supabase_public, test_supabase_signed_fallback, test_sigv4_presign,
    test_meta_long_lived_tokens, test_facebook_pages,
    test_publish_dry_run, test_publish_partial_failure, test_publish_unknown_platform,
]


def main() -> int:
    for test in TESTS:
        print(f"\n== {test.__name__}")
        try:
            test()
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            FAILURES.append(f"{test.__name__}: {type(exc).__name__}: {exc}")
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED")
        for f in FAILURES:
            print(" -", f)
        return 1
    print(f"ALL {len(TESTS)} PUBLISHER TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

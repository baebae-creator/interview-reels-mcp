"""MCP 서버 스모크 테스트.

실제 stdio 클라이언트로 서버 프로세스를 띄워
 1) 도구 10개 등록 확인 (탐색·렌더 6 + 업로드 4)
 2) list_sources / inspect_video / extract_transcript(자막 없음) 호출
 3) discover_trending_clips 실제 RSS 탐색 (네트워크 필요)
 4) render_magazine_reel 실제 렌더(합성 테스트 영상) — 밴드 9:16 · 상단 헤더 4:5
 5) check_publisher_status (빈 설정에서 남은 항목 계산)

실행: python tests/smoke_test.py   (또는 pytest)
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SAMPLE = Path(tempfile.gettempdir()) / "interview_reels_sample.mp4"
SAMPLE_LONG = Path(tempfile.gettempdir()) / "interview_reels_sample_long.mp4"
TMP_OUT = Path(tempfile.gettempdir()) / "interview_reels_out"

EXPECTED_TOOLS = {
    "discover_trending_clips",
    "inspect_video",
    "extract_transcript",
    "render_magazine_reel",
    "list_sources",
    "add_channel_source",
    "publish_reel",
    "check_publisher_status",
    "youtube_auth_url",
    "youtube_auth_exchange",
}


def make_sample() -> Path:
    if SAMPLE.exists():
        return SAMPLE
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
            "-f", "lavfi", "-i", "sine=frequency=220:duration=8",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", str(SAMPLE),
        ],
        check=True,
    )
    return SAMPLE


def make_long_sample() -> Path:
    """코미디(15~30초) 렌더용 30초 샘플."""
    if SAMPLE_LONG.exists():
        return SAMPLE_LONG
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=30",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=30",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", str(SAMPLE_LONG),
        ],
        check=True,
    )
    return SAMPLE_LONG


async def main() -> int:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["INTERVIEW_REELS_OUTPUT"] = str(TMP_OUT)
    env["INTERVIEW_REELS_PUBLISHER_CONFIG"] = str(Path(tempfile.gettempdir()) / "interview_reels_smoke_publishers.json")
    Path(env["INTERVIEW_REELS_PUBLISHER_CONFIG"]).unlink(missing_ok=True)
    params = StdioServerParameters(command=sys.executable, args=["-m", "interview_reels_mcp.server"], env=env)

    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"[{'OK ' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        if not ok:
            failures.append(f"{name}: {detail}")

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            info = getattr(init, "server_info", None) or getattr(init, "serverInfo", None)
            check("initialize", bool(info), getattr(info, "name", "?"))
            tools = (await session.list_tools()).tools
            names = {t.name for t in tools}
            check("tool schema", names == EXPECTED_TOOLS, f"{len(names)}개: {sorted(names)}")
            for t in tools:
                schema = getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}
                props = schema.get("properties", {})
                check(f"schema:{t.name}", bool(props) or t.name == "list_sources", f"{len(props)} params")

            r = await session.call_tool("list_sources", {"domain": "business_tech"})
            data = json.loads(r.content[0].text)
            check("list_sources", data.get("ok") and data.get("count", 0) >= 30, f"{data.get('count')}개 채널")

            r = await session.call_tool("inspect_video", {"url": str(SAMPLE)})
            data = json.loads(r.content[0].text)
            check("inspect_video(local)", data.get("ok") and data.get("duration_sec", 0) > 5,
                  f"{data.get('title')} {data.get('duration_sec')}s")

            r = await session.call_tool("extract_transcript", {"url": str(SAMPLE)})
            data = json.loads(r.content[0].text)
            check("extract_transcript(no subs)", data.get("error") == "NO_SUBTITLE", str(data.get("error")))

            r = await session.call_tool(
                "discover_trending_clips",
                {"domain": "culture_art", "days": 14, "limit": 5, "use_search": False},
            )
            data = json.loads(r.content[0].text)
            ok = data.get("ok") and data.get("stats", {}).get("videos_scanned", 0) > 100
            check("discover_trending_clips(rss)", ok, f"{data.get('stats')}")
            if data.get("items"):
                item = data["items"][0]
                check("discover item fields", all(k in item for k in ("title", "url", "channel", "views", "score")),
                      item.get("title", "")[:40])

            r = await session.call_tool(
                "discover_trending_clips",
                {"domain": "comedy_funny", "days": 30, "limit": 5, "use_search": False},
            )
            data = json.loads(r.content[0].text)
            ok = data.get("ok") and data.get("stats", {}).get("channels", 0) >= 20
            check("discover_trending_clips(comedy_funny)", ok, f"{data.get('stats')}")
            guide = data.get("clip_length_guide") or {}
            check("comedy 길이 가이드 15~30/최대 35",
                  (guide.get("min_sec"), guide.get("ideal_max_sec"), guide.get("max_sec")) == (15, 30, 35),
                  str(guide))
            check("comedy 응답에 style·title_guide·comedy_tiers",
                  data.get("style") == "comedy" and bool(data.get("title_guide"))
                  and "comedy_tiers" in data.get("stats", {}),
                  str(data.get("title_guide"))[:40])
            if data.get("items"):
                first = data["items"][0]
                check("comedy 상위 항목은 짧은 클립 tier",
                      first.get("comedy_tier") in (0, 1) and bool(first.get("comedy_format")),
                      f"tier={first.get('comedy_tier')} {first.get('comedy_format')} {first.get('title', '')[:30]}")
                tiers = [i.get("comedy_tier") for i in data["items"]]
                check("comedy 정렬은 tier 우선", tiers == sorted(tiers), str(tiers))

            subs = [
                {"start": 0.0, "end": 2.2, "text": "첫 번째 한국어 자막입니다"},
                {"start": 2.2, "end": 4.4, "text": "두 번째 자막은 두 줄로 나뉘는지 확인합니다"},
            ]
            render_cases = [
                {"ratio": "9:16", "frame_mode": "band", "headline": "AI가 바꾸는 기업의 다음 3년",
                 "kicker": "샘 올트먼, OpenAI CEO", "credit": "영상 © a16z · 2026.12.06"},
                {"ratio": "4:5", "frame_mode": "top", "headline": "AI가 바꾸는 기업의 다음 3년",
                 "kicker": "샘 올트먼, OpenAI CEO", "headline_mode": "intro_2s"},
            ]
            for case in render_cases:
                r = await session.call_tool(
                    "render_magazine_reel",
                    {
                        "url": str(SAMPLE),
                        "start_sec": 1.0,
                        "end_sec": 5.0,
                        "subtitles_json": json.dumps(subs, ensure_ascii=False),
                        "brand": "magazine",
                        **case,
                    },
                )
                data = json.loads(r.content[0].text)
                ok = data.get("ok") and Path(data.get("out_mp4", "")).exists() and Path(
                    data.get("preview_frame", "")).exists()
                checks_ok = all(c["ok"] for c in data.get("checks", []))
                label = f"render {case['ratio']} ({case['frame_mode']})"
                check(label, bool(ok) and checks_ok,
                      f"{data.get('resolution')} {data.get('rendered_duration_sec')}s "
                      f"cover={data.get('cover_luma_0s')} "
                      f"band={data.get('cover_band_luma_0s')} {data.get('warnings') or ''}")
                if case["frame_mode"] == "band":
                    check("band layout", (data.get("band") or {}).get("top") == 650
                          and data.get("subtitle_style") == "box",
                          str(data.get("band")))

            # 코미디 프리셋: 1줄 밈 제목, 15~30초 클립
            r = await session.call_tool(
                "render_magazine_reel",
                {
                    "url": str(make_long_sample()),
                    "start_sec": 1.0,
                    "end_sec": 21.0,
                    "headline": "코난 레전드 ㅋㅋ",
                    "subtitles_json": json.dumps(
                        [{"start": 0.0, "end": 2.4, "text": "이건 진짜 못 참지 ㅋㅋ"}], ensure_ascii=False
                    ),
                    "brand": "comedy",
                    "style": "comedy",
                    "credit": "영상 © Team Coco",
                },
            )
            data = json.loads(r.content[0].text)
            layout = data.get("headline_layout") or {}
            check("render comedy(1줄 제목)",
                  data.get("ok") and data.get("style") == "comedy" and data.get("comedy") is True
                  and layout.get("headline_line_count") == 1 and layout.get("headline_size", 0) >= 100
                  and all(c["ok"] for c in data.get("checks", [])),
                  f"{data.get('resolution')} {data.get('rendered_duration_sec')}s "
                  f"size={layout.get('headline_size')} lines={layout.get('headline_lines')} "
                  f"{data.get('warnings') or ''}")
            check("render comedy 길이경고 없음(20초)", not any("초 클립" in w or "최대 35" in w for w in data.get("warnings", [])),
                  str(data.get("warnings")))
            check("render comedy 가이드·라벨",
                  (data.get("clip_length_guide") or {}).get("max_sec") == 35
                  and data.get("brand_label") == "COMEDY",
                  f"{data.get('clip_length_guide')} label={data.get('brand_label')!r}")

            # 매거진은 그대로: 같은 제목도 comedy 표시가 붙지 않아야 한다
            r = await session.call_tool(
                "render_magazine_reel",
                {
                    "url": str(SAMPLE),
                    "start_sec": 1.0,
                    "end_sec": 5.0,
                    "headline": "AI가 바꾸는 기업의 다음 3년",
                    "brand": "magazine",
                },
            )
            data = json.loads(r.content[0].text)
            check("render magazine 기본 유지",
                  data.get("ok") and data.get("style") == "magazine" and data.get("comedy") is False
                  and data.get("clip_length_guide") is None,
                  f"{data.get('style')} {data.get('warnings')}")

            r = await session.call_tool("check_publisher_status", {})
            data = json.loads(r.content[0].text)
            check("check_publisher_status", bool(data.get("ok")) and data.get("summary", {}).get("remaining") == 3,
                  str(data.get("summary")))

    print()
    if failures:
        print(f"{len(failures)} FAILED")
        for f in failures:
            print(" -", f)
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    make_sample()
    make_long_sample()
    raise SystemExit(asyncio.run(main()))

"""짧은 코미디(comedy_funny) 기준 단위 테스트 — 네트워크·ffmpeg 없이 규칙만 검증한다.

실행: python tests/comedy_test.py   (또는 pytest)

무엇을 검사하나
- 소스: 코미디 채널 tier 구성(tier 1 = 크라우드워크·거리·리액션·사고·바이럴, tier 3 = SNL 콩트·장편),
  채널 ID 형식, 형식 힌트
- 탐색: 클립 길이 가이드(15~30초, 최대 35초), comedy_format 분류, 길이 파싱,
  짧은 크라우드워크가 긴 콩트보다 위로 오는 점수 규칙
- 화면: style/category/brand → comedy 프리셋 해석, 1줄 밈 제목 레이아웃,
  스포일러·설명조·줄바꿈·잘린 제목 경고, 코미디 클립 길이 경고
"""

from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from interview_reels_mcp import discovery, overlays, render, sources  # noqa: E402

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"[{'OK ' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(f"{name}: {detail}")


# ------------------------------------------------------------------ sources


def test_sources() -> None:
    comedy = sources.COMEDY_FUNNY
    tiers = {}
    for ch in comedy:
        tiers.setdefault(ch.get("tier"), []).append(ch["name"])

    check("comedy 채널 30개 이상", len(comedy) >= 30, f"{len(comedy)}개")
    check("tier 1(짧은 클립 특화) 8개 이상", len(tiers.get(1, [])) >= 8, str(len(tiers.get(1, []))))
    check("tier 3(콩트·장편) 후순위 유지", len(tiers.get(3, [])) >= 6, str(len(tiers.get(3, []))))
    check("SNL은 tier 3으로 후순위", next(c["tier"] for c in comedy if c["name"] == "Saturday Night Live") == 3)
    check("긴 토크쇼(The Daily Show)도 tier 3",
          next(c["tier"] for c in comedy if c["name"] == "The Daily Show") == 3)
    check("짧은 클립 채널은 tier 1", all(
        next(c["tier"] for c in comedy if c["name"] == n) == 1
        for n in ("Jimmy Carr", "America's Funniest Home Videos", "FailArmy", "Don't Tell Comedy")
    ))
    bad_ids = [c["name"] for c in comedy if not re.fullmatch(r"UC[\w-]{22}", c.get("channel_id") or "")]
    check("채널 ID 형식", not bad_ids, str(bad_ids))
    check("채널 tier/format 필드", all(c.get("tier") in (1, 2, 3) and c.get("format") for c in comedy))
    check("기본 검색어가 짧은 코미디 중심",
          any("crowd work" in q for q in sources.DEFAULT_QUERIES["comedy_funny"])
          and not any("talk show" in q for q in sources.DEFAULT_QUERIES["comedy_funny"]),
          str(sources.DEFAULT_QUERIES["comedy_funny"]))
    # 비즈니스·문화 채널은 그대로 남아 있어야 한다
    check("비즈니스 채널 유지", len(sources.BUSINESS_TECH) == 38, str(len(sources.BUSINESS_TECH)))
    check("문화 채널 유지", len(sources.CULTURE_ART) == 35, str(len(sources.CULTURE_ART)))
    check("코미디 tier 설명", set(sources.COMEDY_TIER_LABELS) == {1, 2, 3})


# ----------------------------------------------------------------- discovery


def test_guide() -> None:
    guide = discovery.COMEDY_CLIP_GUIDE
    check("코미디 길이 15~30초·최대 35초",
          (guide["min_sec"], guide["ideal_max_sec"], guide["max_sec"]) == (15, 30, 35), str(guide))
    check("긴 풀에피소드 제외 기준", discovery.COMEDY_DROP_OVER_SEC == 1200.0)


def test_comedy_format() -> None:
    cases = {
        "Jimmy Carr TAKES DOWN a heckler in the front row": "crowd_work",
        "Conan roast crowd work with the audience": "crowd_work",
        "Lie Witness News: street interview gone wrong": "street",
        "Prank: guy asks 100 strangers for their number": "street",
        "Live TV blooper caught on air": "live_fail",
        "Conan reacts to the worst answer ever": "reaction",
        "Try not to laugh challenge": "viral",
        "Tommy Brennan has thoughts on his siblings #standup": "standup",
        "SNL cold open sketch": "sketch",
        "Jon Stewart on the Senate impeachment hearing": "talk",
        "Conan O'Brien Needs A Friend (Full Episode)": "long_form",
    }
    for title, want in cases.items():
        got, reasons = discovery.comedy_format(title)
        check(f"comedy_format: {title[:34]}", got == want, f"{got} (기대 {want}) {reasons}")

    check("형식 tier: 크라우드워크=0, SNL콩트=3",
          discovery.COMEDY_TIER["crowd_work"] == 0 and discovery.COMEDY_TIER["sketch"] == 3)
    check("형식 가중: 크라우드워크 > 스탠드업 > 콩트",
          discovery.COMEDY_WEIGHT["crowd_work"] > discovery.COMEDY_WEIGHT["standup"] > discovery.COMEDY_WEIGHT["sketch"])


def test_duration() -> None:
    check("길이 0:45", discovery.parse_duration_text("0:45") == 45.0)
    check("길이 4:12", discovery.parse_duration_text("4:12") == 252.0)
    check("길이 1:02:03", discovery.parse_duration_text("1:02:03") == 3723.0)
    check("길이 없음", discovery.parse_duration_text("") is None)
    f = discovery.comedy_duration_factor
    check("길이 배율: 24초 > 90초 > 15분",
          f(24) > f(90) > f(900) > 0, f"{f(24)} {f(90)} {f(900)}")
    check("길이 미확인은 중립", f(None) == 1.0)


def _item(title: str, views: int, age: float, **extra) -> dict:
    now = dt.datetime(2026, 12, 8, tzinfo=dt.timezone.utc)
    published = (now - dt.timedelta(days=age)).isoformat()
    return {"title": title, "views": views, "published": published, "age_days": None, **extra}


def test_scoring() -> None:
    now = dt.datetime(2026, 12, 8, tzinfo=dt.timezone.utc)

    short = _item("Jimmy Carr crowd work heckler destroyed", 120_000, 1.0, tier=1, duration_sec=28.0)
    sketch = _item("SNL cold open sketch", 3_000_000, 1.0, tier=3, duration_sec=420.0)
    mono = _item("Trump goes on a rant about the Nobel Peace Prize", 5_000_000, 0.5, tier=1, duration_sec=None)

    s_short, r_short = discovery._score(short, now, "comedy_funny")
    s_sketch, _ = discovery._score(sketch, now, "comedy_funny")
    s_mono, _ = discovery._score(mono, now, "comedy_funny")

    check("짧은 크라우드워크 > 조회수 25배 SNL 콩트", s_short > s_sketch, f"{s_short:,.0f} vs {s_sketch:,.0f}")
    check("정치 모놀로그는 talk로 분류", mono.get("comedy_format") == "talk", str(mono.get("comedy_format")))
    check("tier 0이 tier 2보다 먼저 정렬", short["comedy_tier"] == 0 and mono["comedy_tier"] == 2,
          f"{short['comedy_tier']} / {mono['comedy_tier']}")
    check("이유에 크라우드워크 표시", any("크라우드워크" in r for r in r_short), str(r_short))

    long_ep = _item("Kill Tony KT #797", 900_000, 0.2, tier=3, duration_sec=5400.0)
    discovery._score(long_ep, now, "comedy_funny")
    check("20분 넘는 풀에피소드는 tier 3", long_ep["comedy_tier"] == 3, str(long_ep["comedy_tier"]))

    # 같은 조건에서 매거진(비즈니스) 점수 규칙은 그대로여야 한다
    biz = _item("Sam Altman interview", 120_000, 1.0)
    s_biz, r_biz = discovery._score(biz, now, "business_tech")
    check("매거진 점수 규칙 유지", biz["format"] == "interview" and s_biz > 0, f"{s_biz} {r_biz}")


# -------------------------------------------------------------------- style


def test_style_resolution() -> None:
    check("style=comedy", render.resolve_style("comedy", None, "magazine")[0] == "comedy")
    check("category=comedy_funny", render.resolve_style("auto", "comedy_funny", "magazine")[0] == "comedy")
    check("brand=comedy 자동", render.resolve_style("auto", None, "comedy")[0] == "comedy")
    check("brand=comedy여도 magazine 강제", render.resolve_style("magazine", None, "comedy")[0] == "magazine")
    check("magazine은 매거진", render.resolve_style("auto", None, "magazine")[0] == "magazine")
    check("editorial은 매거진", render.resolve_style("auto", None, "editorial")[0] == "magazine")
    check("note는 매거진", render.resolve_style("auto", None, "note")[0] == "magazine")
    style, warnings = render.resolve_style("bogus", None, "editorial")
    check("모르는 style은 경고 후 매거진", style == "magazine" and warnings, str(warnings))
    check("코미디 길이 상수", (render.COMEDY_MIN_SEC, render.COMEDY_MAX_SEC) == (15.0, 35.0))


def test_length_warnings() -> None:
    check("14초는 짧음 경고", bool(render.comedy_length_warnings(14)))
    check("15초 통과", render.comedy_length_warnings(15) == [])
    check("30초 통과", render.comedy_length_warnings(30) == [])
    check("35초 통과", render.comedy_length_warnings(35) == [])
    check("36초는 김 경고", bool(render.comedy_length_warnings(36)))


def test_title_rules() -> None:
    w = overlays.comedy_title_warnings
    for good in ("코난 레전드 ㅋㅋ", "생방 대참사 ㅋㅋ", "이건 못 참지 ㅋㅋ"):
        check(f"좋은 제목 통과: {good}", w(good) == [], str(w(good)))
    check("빈 제목 경고", bool(w("")))
    check("설명조 '이유' 경고", any("이유" in x for x in w("그가 웃긴 이유")))
    check("설명조 '결국' 경고", bool(w("결국 이렇게 됐다 ㅋㅋ")))
    check("스포일러 '?' 경고", bool(w("무슨 일이 있었던 걸까?")))
    check("2줄 제목 경고", bool(w("코난\n레전드")))
    check("잘린 제목 경고", bool(w("생방 대참…")))
    check("긴 제목 경고", bool(w("코난이 오늘 방송에서 보여준 역대급 장면 모음")))
    check("15자 이하는 통과", w("코난 레전드 ㅋㅋㅋㅋㅋ") == [], str(w("코난 레전드 ㅋㅋㅋㅋㅋ")))


def test_header_layout() -> None:
    geo = overlays.band_geometry()
    check("코미디 제목 폰트가 매거진보다 큼", geo["f_headline_comedy"] > geo["f_headline"],
          f"{geo['f_headline_comedy']} vs {geo['f_headline']}")

    _, info = overlays.band_header(geo, "COMEDY", "2026.12.08", None, "코난 레전드 ㅋㅋ", "#FFC53D", comedy=True)
    check("코미디 제목 1줄", info["headline_line_count"] == 1, str(info["headline_lines"]))
    check("코미디 제목이 크게", info["headline_size"] >= 100, str(info["headline_size"]))
    check("코미디 레이아웃 표시", info.get("comedy") is True and info.get("title_rule"))

    _, info2 = overlays.band_header(geo, "COMEDY", "2026.12.08", None, "코난 레전드 ㅋㅋ", "#FFC53D")
    check("매거진 모드에는 comedy 표시 없음", "comedy" not in info2)

    _, info3 = overlays.band_header(
        geo, "MAGAZINE", "2026.12.08", "샘 올트먼, OpenAI CEO", "AI가 바꾸는 기업의 다음 3년", "#2B41FF"
    )
    check("매거진 2줄 규칙 유지", info3["headline_line_count"] >= 1 and "comedy" not in info3,
          str(info3["headline_lines"]))

    long_title = "코난이 오늘 방송에서 보여준 역대급 장면을 모두 모아봤습니다 정말 웃기죠"
    _, info4 = overlays.band_header(geo, "COMEDY", "2026.12.08", None, long_title, "#FFC53D", comedy=True)
    check("긴 제목은 줄여서라도 화면에 넣음", info4["headline_line_count"] <= 2, str(info4["headline_line_count"]))


def main() -> int:
    for fn in (
        test_sources,
        test_guide,
        test_comedy_format,
        test_duration,
        test_scoring,
        test_style_resolution,
        test_length_warnings,
        test_title_rules,
        test_header_layout,
    ):
        print(f"\n== {fn.__name__}")
        fn()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED")
        for f in FAILURES:
            print(" -", f)
        return 1
    print("ALL COMEDY CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

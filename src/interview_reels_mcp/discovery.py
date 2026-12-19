"""자동 탐색: 큐레이션 채널 RSS + 키워드 검색을 병렬로 훑어 최근 핫한 영상 목록을 만든다.

비즈니스·문화는 '인터뷰·키노트·비하인드'를 우선하지만, 코미디(`comedy_funny`)는
**배경 설명 없이 3~5초에 터지는 15~30초 클립**이 목표라 규칙이 다릅니다.
코미디는 콩트·긴 토크쇼 썰·풀에피소드를 후순위(tier 3)로 내리고, 크라우드워크·거리 인터뷰·
리액션·생방 사고·바이럴 클립을 먼저 올립니다(`comedy_format`, `COMEDY_WEIGHT`).
"""

from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from . import config, sources

RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
SEARCH_URL = "https://www.youtube.com/results?search_query={q}&hl=en&gl=US"
NS = {
    "a": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}

INTERVIEW_HINTS = (
    "interview", "conversation", "fireside", "q&a", "qa", "podcast", "in the studio",
    "panel", "masterclass", "lecture", "rewatches", "in the bag", "7 questions", "ask me",
    "인터뷰", "대담", "토크", "강연", "문답",
)
KEYNOTE_HINTS = (
    "keynote", "gtc", "ces ", "computex", "launch event", "opening address", "vision",
    "presentation", "demo day", "기조연설", "발표", "키노트",
)
BEHIND_HINTS = (
    "behind the scenes", "making of", "how we made", "inside", "tour", "workflow", "breakdown",
    "비하인드", "제작기", "작업기",
)
DOC_HINTS = ("documentary", "story of", "history of", "다큐", "이야기")
NOISE_HINTS = (
    "trailer", "teaser", "official video", "music video", "now playing", "lyric", "예고", "티저",
    "공식 예고편", "뮤직비디오", "mv)", "ost",
)
LIVE_HINTS = ("| live", "live stream", "livestream", "24/7", "실시간", "생방송", "live now")
NEWS_HINTS = ("breaking", "속보", "전체보기", "뉴스", "hourly", "market wrap")

# 콘텐츠 형식별 정렬 우선순위(작을수록 위)와 가산 배율
FORMAT_TIER = {
    "interview": 0,
    "keynote": 0,
    "behind": 0,
    "documentary": 1,
    "talk": 1,
    "other": 1,
    "news": 2,
    "trailer": 3,
    "live": 3,
}
FORMAT_WEIGHT = {
    "interview": 1.8,
    "keynote": 1.35,
    "behind": 1.2,
    "documentary": 1.1,
    "talk": 1.05,
    "other": 1.0,
    "news": 0.9,
    "trailer": 0.6,
    "live": 0.5,
}
SHORTS_HINTS = ("#shorts", "shorts")

# ------------------------------------------------------- comedy (짧은 코미디 기준)
# 코미디는 '배경 설명 없이 3~5초에 터지는' 한 호흡 클립만 씁니다.
COMEDY_CLIP_GUIDE: dict[str, Any] = {
    "min_sec": 15,
    "ideal_min_sec": 15,
    "ideal_max_sec": 30,
    "max_sec": 35,
    "note": "15~30초(최대 35초). 질문·인사말·배경 설명이 앞에 붙는 구간은 버리고 바로 터지는 대목부터 자릅니다.",
}
# 20분이 넘는 풀에피소드·라이브 스트림은 15~30초 릴스 원본으로 쓰지 않는다.
COMEDY_DROP_OVER_SEC = 1200.0

COMEDY_CROWD_HINTS = (
    "crowd work", "crowdwork", "crowd reacts", "heckler", "heckles", "heckling",
    "audience", "roast", "roasted", "roasting", "burns the", "bombing", "bombs",
    "aita", "picks on", "asks the audience", "관객", "크라우드워크", "극딜",
)
COMEDY_STREET_HINTS = (
    "street interview", "man on the street", "asks strangers", "strangers", "public interview",
    "lie witness", "prank", "pranks", "social experiment", "out in public", "street",
    "거리 인터뷰", "몰래카메라", "시민",
)
COMEDY_FAIL_HINTS = (
    "live tv", "live on air", "on air", "blooper", "bloopers", "caught live", "goes wrong",
    "went wrong", "fail", "fails", "fails compilation", "caught on camera", "accident",
    "생방", "방송 사고", "돌발",
)
COMEDY_REACTION_HINTS = (
    "reacts", "reacting", "reaction", "can't keep a straight face", "loses it", "breaks character",
    "리액션", "빵 터",
)
COMEDY_VIRAL_HINTS = (
    "try not to laugh", "don't laugh", "unhinged", "savage", "destroyed", "demolished",
    "insane", "no way", "wtf", "hilarious", "😭", "💀", "🤣", "ㅋㅋ",
)
COMEDY_SKETCH_HINTS = (
    "sketch", "cold open", "weekend update", "monologue", "parody", "impression",
    "콩트", "스케치",
)
# 늦은밤 정치·뉴스 모놀로그와 설명형 토크는 '썰'로 보고 뒤로 민다(해외 짧은 웃긴 개그 위주).
COMEDY_TALK_HINTS = (
    "trump", "president", "senate", "hearing", "testimony", "impeachment", "white house",
    "election", "tariff", "nobel", "policy", "war crimes", "military", "economy", "inflation",
    "stock market", "a closer look", "jon stewart on",
)
COMEDY_LONG_HINTS = (
    "full episode", "full interview", "full show", "podcast", "episode",
    "ep.", "part 1", "part 2", "livestream", "live stream", "highlights", "compilation",
    "documentary", "storytime", "explained", "deep dive", "the making of", "behind the scenes",
    "풀영상", "하이라이트",
)

# 작을수록 위. 0 = 먼저 보고 싶은 형식, 3 = 후순위
COMEDY_TIER: dict[str, int] = {
    "crowd_work": 0,
    "street": 0,
    "live_fail": 0,
    "reaction": 0,
    "viral": 0,
    "clip": 1,
    "standup": 1,
    "other": 1,
    "talk": 2,
    "sketch": 3,
    "long_form": 3,
}
COMEDY_WEIGHT: dict[str, float] = {
    "crowd_work": 2.2,
    "live_fail": 2.1,
    "street": 2.0,
    "reaction": 1.9,
    "viral": 1.8,
    "standup": 1.4,
    "clip": 1.3,
    "other": 0.7,
    "talk": 0.45,
    "sketch": 0.3,
    "long_form": 0.25,
}
# 채널 tier(1 최우선 ~ 3 후순위) 배율
COMEDY_CHANNEL_TIER_WEIGHT = {1: 2.0, 2: 1.0, 3: 0.4}

# 같은 채널이 상위를 독차지하지 않도록 프로세스 안에서 짧게 캐시
_RSS_CACHE: dict[str, tuple[float, list[dict[str, Any]], str | None]] = {}
_CACHE_TTL = 300.0


def _fetch(url: str, timeout: float | None = None) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": config.USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "application/rss+xml, text/xml, text/html;q=0.9, */*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout or config.HTTP_TIMEOUT) as resp:
        return resp.read().decode("utf-8", "ignore")


# ------------------------------------------------------------------- RSS


def _parse_rss(xml: str, channel: dict[str, Any]) -> list[dict[str, Any]]:
    root = ET.fromstring(xml)
    feed_title = (root.findtext("a:title", default="", namespaces=NS) or channel.get("name") or "").strip()
    items: list[dict[str, Any]] = []
    for entry in root.findall("a:entry", NS):
        vid = entry.findtext("yt:videoId", default="", namespaces=NS)
        if not vid:
            continue
        title = (entry.findtext("a:title", default="", namespaces=NS) or "").strip()
        published = entry.findtext("a:published", default="", namespaces=NS)
        link_el = entry.find("a:link", NS)
        link = link_el.get("href") if link_el is not None else f"https://www.youtube.com/watch?v={vid}"
        group = entry.find("media:group", NS)
        views = None
        desc = ""
        thumb = None
        if group is not None:
            stat = group.find("media:community/media:statistics", NS)
            if stat is not None and stat.get("views"):
                try:
                    views = int(stat.get("views"))
                except ValueError:
                    views = None
            desc_el = group.find("media:description", NS)
            desc = (desc_el.text or "").strip() if desc_el is not None else ""
            th = group.find("media:thumbnail", NS)
            thumb = th.get("url") if th is not None else None
        is_short = "/shorts/" in (link or "") or "#shorts" in title.lower()
        items.append(
            {
                "video_id": vid,
                "title": title,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "channel": feed_title or channel.get("name"),
                "channel_id": channel.get("channel_id"),
                "published": published,
                "views": views,
                "description": desc[:400],
                "thumbnail": thumb,
                "is_short": is_short,
                "domain": channel.get("domain"),
                "topics": channel.get("topics") or [],
                "region": channel.get("region"),
                "tier": channel.get("tier"),
                "channel_format": channel.get("format"),
                "source": "rss",
            }
        )
    return items


def _rss_channel(channel: dict[str, Any]) -> tuple[str, list[dict[str, Any]], str | None]:
    cid = channel.get("channel_id")
    if not cid:
        cid = sources.resolve_channel_id(channel.get("handle") or "")
        if cid:
            channel = dict(channel, channel_id=cid)
    if not cid:
        return (channel.get("name") or "?", [], "channel_id를 찾지 못했습니다")
    now = time.time()
    cached = _RSS_CACHE.get(cid)
    if cached and now - cached[0] < _CACHE_TTL:
        return (channel.get("name") or cid, cached[1], cached[2])
    try:
        xml = _fetch(RSS_URL.format(cid=cid))
        items = _parse_rss(xml, channel)
        _RSS_CACHE[cid] = (now, items, None)
        return (channel.get("name") or cid, items, None)
    except Exception as exc:  # noqa: BLE001
        _RSS_CACHE[cid] = (now, [], str(exc)[:120])
        return (channel.get("name") or cid, [], str(exc)[:120])


# ---------------------------------------------------------------- search


def _parse_int(text: str) -> int | None:
    digits = re.sub(r"[^\d]", "", text or "")
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def parse_duration_text(text: str) -> float | None:
    """'0:45' / '4:12' / '1:02:03' → 초. 읽을 수 없으면 None."""
    t = (text or "").strip()
    if not t or ":" not in t:
        return None
    parts = t.split(":")
    if len(parts) > 3:
        return None
    try:
        secs = 0.0
        for part in parts:
            secs = secs * 60 + float(re.sub(r"[^\d.]", "", part) or 0)
    except ValueError:
        return None
    return round(secs, 1) if secs > 0 else None


_AGE_UNITS = {
    "s": 1 / 86400, "sec": 1 / 86400, "second": 1 / 86400,
    "m": 1 / 1440, "min": 1 / 1440, "minute": 1 / 1440,
    "h": 1 / 24, "hr": 1 / 24, "hour": 1 / 24,
    "d": 1, "day": 1,
    "w": 7, "week": 7,
    "mo": 30.4, "month": 30.4,
    "y": 365, "year": 365,
}
_AGE_RE = re.compile(
    r"(\d+)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|w|months?|mos?|mo|years?|yrs?|y)\s*ago"
)
_UNIT_ALIAS = {
    "s": "s", "sec": "sec", "secs": "sec", "second": "second", "seconds": "second",
    "m": "m", "min": "min", "mins": "min", "minute": "minute", "minutes": "minute",
    "h": "h", "hr": "hr", "hrs": "hr", "hour": "hour", "hours": "hour",
    "d": "d", "day": "day", "days": "day",
    "w": "w", "week": "week", "weeks": "week",
    "mo": "mo", "mos": "mo", "month": "month", "months": "month",
    "y": "y", "yr": "y", "yrs": "y", "year": "year", "years": "year",
}


def parse_age_days(text: str) -> float | None:
    """'3d ago' / '1mo ago' / 'Streamed 2 years ago' / '어제' → 일 단위."""
    t = (text or "").lower()
    m = _AGE_RE.search(t)
    if not m:
        if "yesterday" in t or "어제" in t:
            return 1.0
        if "today" in t or "오늘" in t or "방금" in t:
            return 0.1
        return None
    unit = _UNIT_ALIAS.get(m.group(2), "day")
    return round(int(m.group(1)) * _AGE_UNITS[unit], 2)


def comedy_duration_factor(sec: float | None) -> float:
    """클립 길이 배율 — 코미디는 15~35초가 이상적, 길수록 급하게 떨어진다."""
    if not sec or sec <= 0:
        return 1.0
    if sec <= COMEDY_CLIP_GUIDE["max_sec"]:
        return 2.2
    if sec <= 60:
        return 1.4
    if sec <= 180:
        return 0.95
    if sec <= 600:
        return 0.55
    return 0.25


def comedy_format(title: str) -> tuple[str, list[str]]:
    """코미디 제목으로 '어떤 형식의 짧은 클립인지'를 고른다.

    반환값: (crowd_work | street | live_fail | reaction | viral | standup | sketch | talk | long_form | other, 이유)
    배경 설명이 필요한 콩트·토크쇼·풀에피소드는 뒤로 밀린다.
    """
    low = (title or "").lower()

    def has(hints: tuple[str, ...]) -> bool:
        return any(h in low for h in hints)

    if has(COMEDY_LONG_HINTS):
        return "long_form", ["풀에피소드·팟캐스트(길고 배경 설명 필요)"]
    if has(COMEDY_SKETCH_HINTS):
        return "sketch", ["콩트·스케치(상황 설명 필요)"]
    if has(COMEDY_TALK_HINTS):
        return "talk", ["정치·뉴스·설명형 토크(썰)"]
    if has(COMEDY_CROWD_HINTS):
        return "crowd_work", ["관객 소통·극딜(크라우드워크)"]
    if has(COMEDY_STREET_HINTS):
        return "street", ["거리 인터뷰·몰래카메라"]
    if has(COMEDY_FAIL_HINTS):
        return "live_fail", ["생방 사고·실패 장면"]
    if has(COMEDY_REACTION_HINTS):
        return "reaction", ["리액션"]
    if has(COMEDY_VIRAL_HINTS):
        return "viral", ["짧은 바이럴 클립"]
    if any(k in low for k in ("stand up", "stand-up", "standup", "#standup", "set ")):
        return "standup", ["스탠드업 클립"]
    return "other", []


def _walk(obj: Any, key: str):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and isinstance(v, dict):
                yield v
            else:
                yield from _walk(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v, key)


def search_videos(query: str, limit: int = 12) -> list[dict[str, Any]]:
    """YouTube 검색 결과 HTML을 읽어 (제목·채널·조회수·업로드 경과·길이)를 뽑는다."""
    url = SEARCH_URL.format(q=urllib.parse.quote_plus(query))
    html = _fetch(url)
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        m = re.search(r'ytInitialData"?\s*=\s*(\{.*?\});', html, re.S)
    if not m:
        raise RuntimeError("검색 결과 구조를 읽지 못했습니다 (ytInitialData 없음)")
    data = json.loads(m.group(1))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for v in _walk(data, "videoRenderer"):
        vid = v.get("videoId")
        if not vid or vid in seen:
            continue
        seen.add(vid)
        title = ""
        tr = v.get("title") or {}
        if tr.get("runs"):
            title = "".join(r.get("text", "") for r in tr["runs"])
        elif tr.get("simpleText"):
            title = tr["simpleText"]
        views_text = ((v.get("viewCountText") or {}).get("simpleText") or "").strip()
        if not views_text:
            runs = (v.get("viewCountText") or {}).get("runs") or []
            views_text = "".join(r.get("text", "") for r in runs)
        published_text = (v.get("publishedTimeText") or {}).get("simpleText") or ""
        channel = ""
        owner = v.get("ownerText") or v.get("longBylineText") or {}
        if owner.get("runs"):
            channel = owner["runs"][0].get("text", "")
        channel_id = None
        if owner.get("runs"):
            try:
                channel_id = (
                    owner["runs"][0]["navigationEndpoint"]["browseEndpoint"]
                    ["browseEndpointContextSupportedConfigs"]["baseUrl"].split("/")[-1]
                )
            except Exception:
                channel_id = None
        duration = (v.get("lengthText") or {}).get("simpleText")
        is_short = "/shorts/" in json.dumps(v)[:4000] and "reelWatchEndpoint" in json.dumps(v)
        out.append(
            {
                "video_id": vid,
                "title": title,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "channel": channel,
                "channel_id": channel_id,
                "published": None,
                "published_text": published_text,
                "age_days": parse_age_days(published_text),
                "views": _parse_int(views_text),
                "description": "",
                "duration_text": duration,
                "duration_sec": parse_duration_text(duration or ""),
                "is_short": bool(is_short),
                "is_live": "LIVE" in json.dumps(v.get("badges") or "") or "watching" in views_text.lower(),
                "source": "search",
                "search_query": query,
                "domain": None,
                "topics": [],
            }
        )
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- scoring


def classify_format(title: str) -> tuple[str, list[str]]:
    """제목으로 콘텐츠 형식을 분류한다 (trailer/live/news/interview/keynote/behind/documentary/talk/other)."""
    low = (title or "").lower()

    def has(hints: tuple[str, ...]) -> bool:
        return any(h in low for h in hints)

    if has(LIVE_HINTS):
        return "live", ["실시간·라이브 방송"]
    if has(NOISE_HINTS):
        return "trailer", ["예고편·뮤직비디오"]
    if has(INTERVIEW_HINTS):
        return "interview", ["인터뷰·대담 형식"]
    if has(KEYNOTE_HINTS):
        return "keynote", ["키노트·발표"]
    if has(BEHIND_HINTS):
        return "behind", ["비하인드·제작기"]
    if has(DOC_HINTS):
        return "documentary", ["다큐·스토리"]
    if has(NEWS_HINTS):
        return "news", ["뉴스·방송 프로그램"]
    if any(k in low for k in ("talk", "interview", "대담")):
        return "talk", ["토크"]
    return "other", []


def _score(item: dict[str, Any], now: dt.datetime, domain: str | None = None) -> tuple[float, list[str]]:
    reasons: list[str] = []
    views = item.get("views") or 0
    age = item.get("age_days")
    if age is None and item.get("published"):
        try:
            pub = dt.datetime.fromisoformat(item["published"].replace("Z", "+00:00"))
            age = max(0.0, (now - pub).total_seconds() / 86400)
        except Exception:
            age = None
    item["age_days"] = round(age, 2) if age is not None else None
    window = max(age if age is not None else 2.0, 0.35)
    score = views / window

    if domain == "comedy_funny" or item.get("domain") == "comedy_funny":
        # 코미디: 형식(크라우드워크·거리·사고·리액션) > 길이(15~35초) > 채널 tier 순으로 가중
        fmt, fmt_reasons = comedy_format(item.get("title", ""))
        item["comedy_format"] = fmt
        item["comedy_tier"] = COMEDY_TIER.get(fmt, 1)
        item["format"] = fmt
        reasons.extend(fmt_reasons)
        score *= COMEDY_WEIGHT.get(fmt, 1.0)

        channel_tier = item.get("tier")
        if channel_tier in COMEDY_CHANNEL_TIER_WEIGHT:
            score *= COMEDY_CHANNEL_TIER_WEIGHT[int(channel_tier)]
            if int(channel_tier) == 1:
                reasons.append("짧은 클립 특화 채널")
            elif int(channel_tier) == 3:
                reasons.append("콩트·긴 토크쇼 채널이라 후순위")
                # 채널이 콩트·장편 위주면 제목이 중립적이어도(예: "Market Talk - SNL") 뒤로 민다.
                item["comedy_tier"] = max(item["comedy_tier"], 2)

        dur = item.get("duration_sec")
        if dur:
            score *= comedy_duration_factor(dur)
            if dur <= COMEDY_CLIP_GUIDE["max_sec"]:
                reasons.append(f"{int(dur)}초 짧은 클립")
            elif dur <= 60:
                reasons.append(f"{int(dur)}초 클립(15~30초만 사용)")
            else:
                reasons.append(f"{int(dur // 60)}분 길이(15~30초 대목만 사용)")
            if dur > 600:
                item["comedy_tier"] = 3
            elif dur > 180:
                item["comedy_tier"] = max(item["comedy_tier"], 2)

        if item.get("is_short"):
            reasons.append("이미 세로 쇼츠")
        if age is not None and age <= 2:
            score *= 1.1
            reasons.append("이틀 이내 업로드")
        if views >= 100_000:
            reasons.append("조회수 10만+")
        return round(score, 1), reasons

    fmt, fmt_reasons = classify_format(item.get("title", ""))
    item["format"] = fmt
    reasons.extend(fmt_reasons)
    score *= FORMAT_WEIGHT.get(fmt, 1.0)
    if age is not None and age <= 2:
        score *= 1.12
        reasons.append("이틀 이내 업로드")
    if views >= 100_000:
        reasons.append("조회수 10만+")
    return round(score, 1), reasons


# --------------------------------------------------------------- discover


def discover(
    domain: str = "business_tech",
    days: float = 7,
    limit: int = 20,
    queries: list[str] | None = None,
    channels: list[str] | None = None,
    topics: list[str] | None = None,
    include_shorts: bool = False,
    min_views: int = 0,
    use_search: bool = True,
    per_query: int = 10,
    max_per_channel: int = 2,
    include_live: bool = False,
) -> dict[str, Any]:
    t0 = time.time()
    now = dt.datetime.now(dt.timezone.utc)
    limit = max(1, min(int(limit), 100))
    days = max(0.5, float(days))

    if domain not in ("business_tech", "culture_art", "comedy_funny", "all"):
        raise ValueError("domain은 business_tech | culture_art | comedy_funny | all")

    pool = sources.all_channels(domain)
    if channels:
        for ident in channels:
            cid, handle = sources.parse_channel_identifier(ident)
            pool.append({"name": handle or cid or ident, "handle": handle, "channel_id": cid,
                         "domain": "business_tech" if domain == "all" else domain, "topics": [], "custom": True})
    if topics:
        want = {t.lower() for t in topics}
        pool = [c for c in pool if want & {t.lower() for t in (c.get("topics") or [])}] or pool
        if not pool:
            raise ValueError(f"topics={topics}에 해당하는 채널이 없습니다.")

    rss_items: list[dict[str, Any]] = []
    feed_report: list[dict[str, Any]] = []
    workers = min(24, max(4, len(pool)))
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(_rss_channel, ch): ch for ch in pool}
        for fut in cf.as_completed(futures):
            name, items, err = fut.result()
            feed_report.append({"channel": name, "items": len(items), "error": err})
            rss_items.extend(items)

    # 기간 필터
    def in_window(item: dict[str, Any]) -> bool:
        pub = item.get("published")
        if pub:
            try:
                when = dt.datetime.fromisoformat(pub.replace("Z", "+00:00"))
            except Exception:
                return True
            return (now - when).total_seconds() / 86400 <= days
        age = item.get("age_days")
        return True if age is None else age <= days

    rss_in_window = [i for i in rss_items if in_window(i)]

    search_items: list[dict[str, Any]] = []
    search_report: list[dict[str, Any]] = []
    search_error = None
    if use_search:
        qs = list(queries) if queries else list(sources.DEFAULT_QUERIES.get(
            "business_tech" if domain == "all" else domain, []))
        if qs:
            with cf.ThreadPoolExecutor(max_workers=min(6, len(qs))) as ex:
                futs = {ex.submit(search_videos, q, per_query): q for q in qs}
                for fut in cf.as_completed(futs):
                    q = futs[fut]
                    try:
                        found = fut.result()
                        search_items.extend(found)
                        search_report.append({"query": q, "items": len(found), "error": None})
                    except Exception as exc:  # noqa: BLE001
                        msg = str(exc)[:160]
                        search_report.append({"query": q, "items": 0, "error": msg})
                        search_error = search_error or msg

    # 합치기 (video_id 중복은 정보가 많은 쪽 유지)
    merged: dict[str, dict[str, Any]] = {}
    unknown_date_items: list[dict[str, Any]] = []
    for item in rss_in_window:
        merged[item["video_id"]] = item
    for item in search_items:
        if item.get("age_days") is None:
            unknown_date_items.append(item)
            continue
        if item["age_days"] > days:
            continue
        prev = merged.get(item["video_id"])
        if prev:
            for key in ("views", "duration_text", "published_text", "age_days"):
                if prev.get(key) in (None, "", 0) and item.get(key) not in (None, ""):
                    prev[key] = item[key]
            prev["source"] = "rss+search"
        else:
            merged[item["video_id"]] = item

    candidates = list(merged.values())
    total_scanned = len(rss_items) + len(search_items)

    filtered: list[dict[str, Any]] = []
    dropped_long = 0
    for item in candidates:
        if not include_shorts and item.get("is_short"):
            continue
        if not include_live and (item.get("is_live") or (item.get("format") or "") == "live"):
            continue
        if min_views and (item.get("views") or 0) < min_views:
            continue
        if domain == "comedy_funny":
            dur = item.get("duration_sec")
            if dur and dur > COMEDY_DROP_OVER_SEC:
                dropped_long += 1
                continue
        score, reasons = _score(item, now, domain)
        if not include_live and item.get("format") == "live":
            continue
        item["score"] = score
        item["reasons"] = reasons
        item["views_per_day"] = round((item.get("views") or 0) / max(item.get("age_days") or 2.0, 0.35))
        filtered.append(item)

    if domain == "comedy_funny":
        # 형식 tier(0 최우선 ~ 3 후순위)를 먼저 보고, 같은 tier 안에서 점수순.
        # 조회수만으로는 늦은밤 모놀로그·콩트가 항상 이기므로 tier를 먼저 가른다.
        filtered.sort(key=lambda i: (i.get("comedy_tier", 1), -i["score"]))
    else:
        # 형식 우선순위(인터뷰·키노트 먼저) → 그 안에서 점수순
        filtered.sort(key=lambda i: (FORMAT_TIER.get(i.get("format") or "other", 1), -i["score"]))

    picked: list[dict[str, Any]] = []
    per_channel: dict[str, int] = {}
    for item in filtered:
        cid = item.get("channel_id") or item.get("channel") or "?"
        if per_channel.get(cid, 0) >= max_per_channel:
            continue
        per_channel[cid] = per_channel.get(cid, 0) + 1
        picked.append(item)
        if len(picked) >= limit:
            break
    if len(picked) < limit:  # 채널 다양성 제한을 풀고 남은 자리를 채운다
        for item in filtered:
            if item in picked:
                continue
            picked.append(item)
            if len(picked) >= limit:
                break

    for rank, item in enumerate(picked, 1):
        item["rank"] = rank

    failed = [f for f in feed_report if f["error"]]
    stats: dict[str, Any] = {
        "channels": len(pool),
        "feeds_ok": len(feed_report) - len(failed),
        "feeds_failed": len(failed),
        "videos_scanned": total_scanned,
        "rss_in_window": len(rss_in_window),
        "search_results": len(search_items),
        "search_dropped_no_date": len(unknown_date_items),
        "candidates": len(filtered),
        "returned": len(picked),
        "elapsed_sec": round(time.time() - t0, 2),
    }
    result: dict[str, Any] = {
        "ok": True,
        "domain": domain,
        "window_days": days,
        "generated_at": now.isoformat(),
        "stats": stats,
        "search": {"queries": [r["query"] for r in search_report], "report": search_report,
                   "error": search_error},
        "feed_errors": failed[:10],
        "items": picked,
    }

    if domain == "comedy_funny":
        tier_counts: dict[int, int] = {}
        for item in picked:
            t = int(item.get("comedy_tier", 1))
            tier_counts[t] = tier_counts.get(t, 0) + 1
        stats["dropped_long_form"] = dropped_long
        stats["comedy_tiers"] = {str(k): tier_counts.get(k, 0) for k in (0, 1, 2, 3)}
        result["style"] = "comedy"
        result["clip_length_guide"] = COMEDY_CLIP_GUIDE
        result["title_guide"] = (
            "스포일러·설명조 금지. '코난 레전드 ㅋㅋ', '생방 대참사 ㅋㅋ'처럼 6~12자 1줄 밈/리액션 제목만."
        )
        result["next_step"] = (
            "comedy_format이 crowd_work·street·live_fail·reaction·viral인 항목을 먼저 고르세요. "
            "자막 없이도 3~5초에 터지는 지점을 찾아 15~30초(최대 35초)만 자르고, "
            "render_magazine_reel(url, start_sec, end_sec, headline='코난 레전드 ㅋㅋ', "
            "brand='comedy', style='comedy')로 렌더하세요. "
            "SNL 콩트·긴 토크쇼 썰은 뒤로 밀립니다."
        )
    else:
        result["next_step"] = (
            "마음에 드는 항목을 골라 extract_transcript(url)로 자막을 뽑고, "
            "20~60초 구간을 정해 한국어 자막·헤드라인을 만든 뒤 "
            "render_magazine_reel(url, start_sec, end_sec, headline, subtitles_json, brand=...)"
            "로 릴스를 렌더하세요. brand는 'magazine'(기본) · 'editorial' · 'note' · 'comedy' 프리셋."
        )
    return result

"""MCP 서버 정의 (FastMCP, stdio 기본).

탐색·렌더 도구 6개:
  discover_trending_clips  최근 핫한 영상 자동 탐색 (comedy_funny는 15~30초 짧은 코미디 위주)
  inspect_video            영상 메타데이터(제목·채널·길이·자막 트랙·챕터) 조회
  extract_transcript       자막(수동/자동) → 타임스탬프 큐
  render_magazine_reel     구간 잘라 9:16 매거진 밴드 프레임으로 렌더(headline_mode·style="comedy")
  list_sources             탐색 대상 채널 목록 보기
  add_channel_source       채널을 탐색 목록에 추가

업로드(공식 API) 도구 4개:
  publish_reel             YouTube · Instagram · Threads에 한 번에 업로드
  check_publisher_status   채널별 토큰 준비 상태 점검
  youtube_auth_url         YouTube 1회 동의 URL
  youtube_auth_exchange    code → refresh token 저장
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

try:  # mcp 1.x (FastMCP)
    from mcp.server.fastmcp import FastMCP as _Server
    _MCP_MAJOR = 1
except Exception:  # pragma: no cover - mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server  # type: ignore
    _MCP_MAJOR = 2

from . import __version__, discovery, media, publisher, remote, render, sources, transcript

mcp = _Server(
    "interview-reels-mcp",
    instructions=(
        "인터뷰·기업·문화 영상을 인스타 릴스/유튜브 쇼츠용 세로 영상으로 바꾸고, "
        "공식 API로 YouTube·Instagram·Threads에 바로 올리는 도구 모음입니다. "
        "1) discover_trending_clips로 최근 핫한 영상을 찾고, "
        "2) inspect_video / extract_transcript로 구간을 고른 뒤, "
        "3) render_magazine_reel로 매거진 밴드 프레임 mp4를 만들고, "
        "4) publish_reel로 세 플랫폼에 한 번에 올립니다. "
        "화면 프리셋(brand)은 magazine(기본) · editorial · note · comedy · none 이고, "
        "brand_label·accent_color로 마스트헤드 문구와 포인트 컬러를 직접 바꿀 수 있습니다. "
        "업로드 채널 프로필은 publishers.json의 channels 키 이름을 brand/channel로 넘깁니다(기본 default). "
        "코미디(style='comedy' 또는 brand='comedy')는 1줄 밈 제목, 15~30초(최대 35초) 클립을 씁니다."
    ),
)


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


def _fail(exc: Exception) -> str:
    if isinstance(exc, (media.MediaError, remote.RemotePathError, publisher.PublishError)):
        return _json(exc.as_dict())
    return _json({"ok": False, "error": type(exc).__name__, "message": str(exc)[:800]})


# ------------------------------------------------------------------ tools


@mcp.tool()
def discover_trending_clips(
    domain: str = "business_tech",
    days: float = 7,
    limit: int = 20,
    queries: Optional[list[str]] = None,
    channels: Optional[list[str]] = None,
    topics: Optional[list[str]] = None,
    include_shorts: bool = False,
    min_views: int = 0,
    use_search: bool = True,
    max_per_channel: int = 2,
) -> str:
    """최근 며칠 안에 올라온 '핫한' 영상을 자동으로 찾아 URL 목록을 돌려줍니다.

    큐레이션한 기업·VC·테크 미디어 채널과 영화·미술·건축·음악 채널의 YouTube RSS(채널당 최근 15편)를
    병렬로 훑고, 키워드 검색 결과까지 합쳐 조회수·업로드 경과일로 점수를 매깁니다.
    네트워크만 있으면 되고 yt-dlp가 필요 없습니다(봇 차단 영향 없음).

    domain="comedy_funny"는 규칙이 다릅니다. **배경 설명 없이 3~5초에 터지는 15~30초 클립**만
    목표로, 크라우드워크(관객 소통·극딜)·황당한 거리 인터뷰·리액션·생방 사고·바이럴 클립을 먼저 올리고
    SNL식 콩트·긴 설명형 토크쇼/팟캐스트는 뒤로 밀거나(20분 초과는 제외) 뺍니다.
    응답에 `clip_length_guide`(15~30초, 최대 35초)와 `title_guide`(1줄 밈/리액션 제목)가 함께 오고,
    각 항목의 `comedy_format`(crowd_work·street·live_fail·reaction·viral·standup·sketch·talk·long_form)과
    `comedy_tier`(0 최우선~3 후순위)로 고르면 됩니다.

    Args:
        domain: "business_tech" (기업·VC·테크·경제) | "culture_art" (영화·미술·건축·음악·문학) | "comedy_funny" (크라우드워크·거리 인터뷰·리액션·생방 사고·바이럴) | "all"
        days: 최근 며칠 이내 영상만 (기본 7일, 0.5~90)
        limit: 돌려줄 최대 개수 (기본 20, 최대 100)
        queries: 직접 지정하는 검색어 목록. 비우면 도메인 기본 검색어 3~4개 사용
        channels: 추가로 훑을 채널(@handle, 채널 URL, UC... ID). 예: ["@OpenAI", "@a16z"]
        topics: 채널 주제 필터. 예: ["ai"], ["film","art"], ["crowdwork"]
        include_shorts: 쇼츠(세로 짧은 영상)도 포함할지. 기본 False(릴스 원본으로 부적합)
        min_views: 최소 조회수
        use_search: False면 큐레이션 채널 RSS만 사용 (훨씬 빠름)

    Returns:
        JSON 문자열: items[]에 rank, title, channel, url, published, age_days, views, score, reasons.
        코미디면 comedy_format · comedy_tier · clip_length_guide · title_guide가 함께 옵니다.
        next_step에 이어서 할 호출 순서가 들어 있습니다.
    """
    try:
        result = discovery.discover(
            domain=domain,
            days=days,
            limit=limit,
            queries=queries,
            channels=channels,
            topics=topics,
            include_shorts=include_shorts,
            min_views=min_views,
            use_search=use_search,
            max_per_channel=max_per_channel,
        )
        return _json(result)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@mcp.tool()
def inspect_video(url: str) -> str:
    """영상의 제목·채널·업로드일·길이·조회수·챕터·자막 트랙 유무를 확인합니다.

    yt-dlp로 메타데이터만 읽습니다(다운로드 없음). 클립 후보를 고르기 전에
    자막이 있는지, 어느 언어 자막이 있는지(manual_subtitle_langs / auto_caption_langs),
    챕터가 있는지 확인하는 용도입니다.

    Args:
        url: YouTube 등 영상 페이지 URL, 또는 이미 받아둔 로컬 mp4 경로
    """
    try:
        remote.ensure_local_allowed(url, kind="영상")
        info = media.fetch_info(url)
        return _json(media.normalize_info(info))
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@mcp.tool()
def extract_transcript(
    url: str,
    lang: str = "en",
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    remove_noise: bool = True,
    max_cues: int = 1500,
) -> str:
    """영상 자막(수동 자막 우선, 없으면 자동 자막)을 타임스탬프와 함께 뽑습니다.

    반환값의 cues는 영상 절대 시간(초)입니다. 이걸 읽고 20~60초 구간을 골라
    한국어 자막을 만든 뒤, render_magazine_reel에 넘길 subtitles_json은
    **클립 시작을 0초로 한 상대 시간**으로 다시 계산하는 것이 기본값입니다.
    (절대 시간 그대로 넘기려면 render_magazine_reel(time_base="source")를 씁니다.)

    Args:
        url: 영상 URL (로컬 파일이면 자막이 없어 실패합니다)
        lang: 자막 언어 코드. "en", "ko", "ja" 등. 없으면 비슷한 트랙을 찾습니다
        start_sec: 이 시간 이후 자막만 (구간 탐색용)
        end_sec: 이 시간 이전 자막만
        remove_noise: [Music], >> 같은 잡음을 제거
        max_cues: 반환할 최대 큐 수
    """
    try:
        remote.ensure_local_allowed(url, kind="영상")
        info = media.fetch_info(url)
        track = media.pick_subtitle_track(info, lang)
        if track is None:
            return _json(
                {
                    "ok": False,
                    "error": "NO_SUBTITLE",
                    "message": f"'{lang}' 자막 트랙이 없습니다.",
                    "manual_subtitle_langs": sorted((info.get("subtitles") or {}).keys()),
                    "auto_caption_langs": sorted((info.get("automatic_captions") or {}).keys())[:40],
                    "hint": "다른 lang으로 다시 시도하거나, 자막이 있는 다른 영상을 고르세요. "
                            "자막이 전혀 없는 영상은 자동 음성인식(Whisper)이 필요합니다.",
                }
            )
        raw = media.download_text(track["url"])
        cues_all = transcript.tidy(transcript.parse(raw, track["ext"]), remove_noise=remove_noise)
        cues = transcript.window(cues_all, start_sec, end_sec)
        if len(cues) > max_cues:
            cues = cues[:max_cues]
        blocks = transcript.merge_blocks(cues)
        duration = media.normalize_info(info).get("duration_sec") or 0
        return _json(
            {
                "ok": True,
                "url": url,
                "title": info.get("title"),
                "channel": info.get("uploader") or info.get("channel"),
                "duration_sec": duration,
                "lang_used": track["lang"],
                "is_auto": track["is_auto"],
                "window": {"start_sec": start_sec, "end_sec": end_sec},
                "cue_count": len(cues),
                "cues": cues,
                "blocks": blocks,
                "timed_text": transcript.timed_text(cues),
                "how_to_use": (
                    "blocks에서 20~60초 구간을 고르고, 그 구간의 cues를 한국어로 번역해 "
                    'subtitles_json=[{"start":0.0(s 클립 기준),"end":3.2,"text":"..."}] 형태로 만든 뒤 '
                    "render_magazine_reel(url, start_sec, end_sec, headline, subtitles_json)를 호출하세요."
                ),
            }
        )
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@mcp.tool()
def render_magazine_reel(
    url: str,
    start_sec: float,
    end_sec: float,
    headline: str = "",
    subtitles_json: str = "[]",
    brand: str = "magazine",
    output_dir: Optional[str] = None,
    ratio: str = "9:16",
    kicker: Optional[str] = None,
    brand_label: Optional[str] = None,
    accent_color: Optional[str] = None,
    source_label: Optional[str] = None,
    focus_x: float = 0.5,
    focus_y: float = 0.42,
    subtitle_style: Optional[str] = None,
    time_base: str = "clip",
    fps: int = 30,
    fade: bool = True,
    fade_in: bool = False,
    normalize_audio: bool = True,
    accent_rule: bool = True,
    headline_mode: str = "top",
    headline_sec: float = 2.2,
    frame_mode: str = "band",
    date_label: Optional[str] = None,
    credit: Optional[str] = None,
    band_fit: str = "cover",
    style: str = "auto",
    category: Optional[str] = None,
) -> str:
    """영상의 한 구간을 잘라 세로 릴스(mp4)로 렌더합니다.

    기본값 frame_mode="band": 검은 매거진 캔버스(1080x1920)에
    상단 마스트헤드(브랜드 + 날짜 + 얇은 선 + 서브라벨 + 굵은 제목),
    중단 1080x608 영상 밴드(잘림 없이), 밴드 안쪽 하단 한국어 자막, 우측 크레딧을 얹습니다.
    0.0초 페이드인 없이 시작해 첫 프레임이 그대로 인스타 그리드 커버가 됩니다.

    frame_mode="top"이면 영상 풀블리드 위에 상단 헤더(헤드라인)를 얹고,
    frame_mode="none"이면 영상 + 하단 자막만 넣습니다. 밴드 프레임은 9:16 전용입니다.

    화면 스타일(style):
      "magazine"(기본) = 매거진 양식. kicker + 2줄 설명형 제목.
      "comedy" = 코미디 양식. 마스트헤드·밴드는 같고 **제목만 1줄 밈/리액션**.\n
        - 스포일러·설명조 금지: "코난 레전드 ㅋㅋ", "생방 대참사 ㅋㅋ", "이건 못 참지 ㅋㅋ"처럼 6~12자.\n
        - "...왜 웃긴지", "...한 이유", "결국..." 같은 설명형·반전 공개형 제목은 쓰지 않습니다.\n
        - 클립은 15~30초(최대 35초). 배경 설명 없이 3~5초 안에 터지는 대목부터 자르고 펀치라인 직후 끝냅니다.\n
        - kicker는 비우거나 인물/채널 이름 정도로만(배경 설명 X). 자막도 짧게.\n
        - style="comedy"를 생략해도 brand="comedy"이거나 category="comedy_funny"면 자동 적용됩니다.

    Args:
        url: 영상 URL 또는 로컬 mp4 경로
        start_sec: 클립 시작(초). extract_transcript에서 고른 구간
        end_sec: 클립 끝(초). 매거진 20~60초 / 코미디 15~30초(최대 35초)
        headline: 헤드라인 문구. comedy면 1줄 밈/리액션("생방 대참사 ㅋㅋ"), magazine이면 2줄 설명형
        subtitles_json: '[{"start":0.0,"end":3.2,"text":"한국어 자막"}]' (클립 시작=0초 기준)
        brand: "magazine"(기본) | "editorial" | "note" | "comedy" | "none" (라벨·포인트 컬러 프리셋)
        output_dir: 결과물 폴더. 기본은 환경변수 INTERVIEW_REELS_OUTPUT 또는 ./reels
        ratio: "9:16"(1080x1920, 릴스·쇼츠) | "4:5"(1080x1350, 인스타 피드) | "1:1"
        kicker: 헤드라인 위 작은 줄 (예: "샘 올트먼, OpenAI CEO"). comedy면 비우거나 이름만
        brand_label: 마스트헤드 라벨 문구 직접 지정 (기본 MAGAZINE / EDITORIAL / COMEDY / NOTE)
        accent_color: 포인트 컬러 hex (기본 magazine #2B41FF, editorial #E8402A, comedy #FFC53D, note #C6FF3D)
        source_label: 우상단 작은 출처(밴드 모드에서는 credit이 없을 때 크레딧으로도 쓰임)
        focus_x: 가로 크롭 기준 0~1. frame_mode="top"에서만 사용
        focus_y: 세로 크롭 기준 0~1. frame_mode="top"에서만 사용
        subtitle_style: 밴드 기본 "box"(둥근 반투명 박스) | "outline"(흰 글씨 + 그림자) | "none"
        time_base: "clip"(자막 시간이 클립 0초 기준) | "source"(원본 영상 절대 시간)
        fps: 출력 프레임레이트 (기본 30)
        fade: 끝부분 페이드아웃(0.3초). 시작 페이드인은 넣지 않습니다
        fade_in: 시작 페이드인. 기본 False — 0.0초 프레임이 인스타 그리드 커버로 쓰여 검게 나갑니다
        normalize_audio: 음량을 인스타 기준(-14 LUFS)으로 정규화
        accent_rule: frame_mode="top"에서 헤드라인 아래 포인트 라인 표시
        headline_mode: frame_mode="top"일 때 "top" | "none" | "intro_2s"
        headline_sec: headline_mode="intro_2s"일 때 제목이 보이는 시간(초, 기본 2.2)
        frame_mode: "band"(기본, 매거진 밴드 프레임) | "top"(풀블리드 + 상단 헤더) | "none"(자막만)
        date_label: 마스트헤드 오른쪽 날짜. 기본은 오늘(YYYY.MM.DD)
        credit: 밴드 아래 우측 크레딧. 예: "영상 © a16z · 2026.12.06"
        band_fit: "cover"(밴드를 꽉 채우고 남는 쪽만 잘라냄, 검증된 기본값) | "contain"(레터박스로 원본 전체 유지)
        style: "auto"(기본, brand·category로 결정) | "magazine"(2줄 설명형) | "comedy"(1줄 밈)
        category: "comedy_funny"를 주면 style="comedy"와 같습니다

    Returns:
        JSON 문자열: out_mp4, preview_frame, cover_frame(0.0초), probe(해상도·길이·코덱),
        style/comedy/title_rule/clip_length_guide, checks(해상도/코덱/길이/오디오/첫 프레임·밴드 밝기), warnings
    """
    try:
        remote.ensure_local_allowed(url, kind="영상")
        remote.check_output_dir(output_dir)
        result = render.render_magazine_reel(
            url=url,
            start_sec=start_sec,
            end_sec=end_sec,
            headline=headline,
            subtitles_json=subtitles_json,
            brand=brand,
            output_dir=output_dir,
            ratio=ratio,
            kicker=kicker,
            brand_label=brand_label,
            accent_color=accent_color,
            source_label=source_label,
            focus_x=focus_x,
            focus_y=focus_y,
            subtitle_style=subtitle_style,
            time_base=time_base,
            fps=fps,
            fade=fade,
            fade_in=fade_in,
            normalize_audio=normalize_audio,
            accent_rule=accent_rule,
            headline_mode=headline_mode,
            headline_sec=headline_sec,
            frame_mode=frame_mode,
            date_label=date_label,
            credit=credit,
            band_fit=band_fit,
            style=style,
            category=category,
        )
        return _json(result)
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@mcp.tool()
def list_sources(domain: str = "all") -> str:
    """자동 탐색이 훑는 채널 목록을 보여줍니다.

    Args:
        domain: "business_tech" | "culture_art" | "comedy_funny" | "all"
    """
    try:
        chans = sources.all_channels(domain)
        return _json(
            {
                "ok": True,
                "domain": domain,
                "count": len(chans),
                "channels": [
                    {
                        "name": c.get("name"),
                        "handle": c.get("handle"),
                        "channel_id": c.get("channel_id"),
                        "domain": c.get("domain"),
                        "region": c.get("region"),
                        "topics": c.get("topics"),
                        "tier": c.get("tier"),
                        "format": c.get("format"),
                        "custom": bool(c.get("custom")),
                    }
                    for c in chans
                ],
            }
        )
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@mcp.tool()
def add_channel_source(identifier: str, domain: str = "business_tech", name: Optional[str] = None) -> str:
    """탐색 목록에 채널을 추가합니다(이후 discover_trending_clips가 함께 훑습니다).

    Args:
        identifier: "@handle", 채널 URL, 또는 UC로 시작하는 채널 ID
        domain: "business_tech" | "culture_art" | "comedy_funny"
        name: 표시 이름 (비우면 handle 사용)
    """
    try:
        entry = sources.add_channel(identifier, domain=domain, name=name)
        return _json({"ok": True, "added": entry, "saved_to": str(sources.config.sources_file())})
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


# ------------------------------------------------------- publish (공식 API)


@mcp.tool()
def publish_reel(
    file_path: str,
    brand: str = "default",
    platforms: Optional[list[str]] = None,
    title: str = "",
    description: str = "",
    caption: str = "",
    tags: Optional[list[str]] = None,
    privacy_status: Optional[str] = None,
    publish_at: Optional[str] = None,
    as_short: bool = True,
    instagram_video_url: Optional[str] = None,
    threads_text: Optional[str] = None,
    hosting_provider: Optional[str] = None,
    dry_run: bool = False,
) -> str:
    """렌더한 mp4를 YouTube · Instagram · Threads에 한 번에 업로드합니다(공식 API, 브라우저 로그인 없음).

    - YouTube: refresh token으로 `videos.insert`. 제목·설명·태그·공개 상태·예약 공개 지원.
      as_short=True면 세로·3분 이내를 확인하고 설명에 #Shorts를 붙입니다.
    - Instagram: 릴스 컨테이너 생성 → 처리 폴링 → media_publish. 영상 공개 URL이 필요해
      설정된 호스팅(Supabase Storage / S3·R2 / GitHub Release)에 먼저 올립니다.
    - Threads: 텍스트·영상 게시(threads → threads_publish).

    한 플랫폼이 실패해도 나머지는 계속 올리고, results에 플랫폼별 결과가 따로 담깁니다.

    Args:
        file_path: 업로드할 mp4 경로(render_magazine_reel의 out_mp4)
        brand: publishers.json의 채널 프로필 키(기본 "default", 또는 설정에서 정의한 임의 이름)
        platforms: ["youtube","instagram","threads"] 중 선택. 비우면 셋 다
        title: YouTube 제목(100자). 비우면 파일명
        description: YouTube 설명
        caption: Instagram 캡션(2200자) · Threads 본문(500자). 비우면 description 사용
        tags: YouTube 태그
        privacy_status: "public" | "unlisted" | "private" (기본은 채널 설정값)
        publish_at: YouTube 예약 공개 시각. 예: "2026-12-08 09:00" (privacy_status는 private이어야 함)
        as_short: 쇼츠로 올리기(세로·3분 검사 + #Shorts)
        instagram_video_url: 이미 공개된 영상 URL이 있으면 호스팅을 건너뜁니다
        threads_text: Threads 본문을 캡션과 다르게 쓰고 싶을 때
        hosting_provider: "supabase" | "s3" | "github" — 설정값 대신 직접 지정
        dry_run: True면 실제 요청 없이 무엇을 올릴지 계획만 돌려줍니다

    Returns:
        JSON: ok, channel, results(플랫폼별 video_id·url·에러), summary
    """
    try:
        remote.ensure_local_allowed(file_path, kind="업로드 파일")
        return _json(publisher.publish(
            file_path=file_path, brand=brand, platforms=platforms,
            title=title, description=description, caption=caption, tags=tags,
            privacy_status=privacy_status, publish_at=publish_at, as_short=as_short,
            instagram_video_url=instagram_video_url, threads_text=threads_text,
            hosting_provider=hosting_provider, dry_run=dry_run,
        ))
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@mcp.tool()
def check_publisher_status(brand: Optional[str] = None, live: bool = False) -> str:
    """어떤 채널/플랫폼의 토큰이 준비됐고 무엇이 남았는지 한눈에 보여줍니다.

    Args:
        brand: 채널 프로필 키(예: "default"). 비우면 설정된 모든 채널
        live: True면 실제 API를 호출해 계정 이름·구독자까지 확인합니다(네트워크 필요)

    Returns:
        JSON: 채널별 youtube/instagram/threads 준비 상태·빠진 항목, hosting 설정, next_steps
    """
    try:
        return _json(publisher.check_status(brand=brand, live=live))
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@mcp.tool()
def youtube_auth_url(channel: str = "default", redirect_uri: Optional[str] = None) -> str:
    """YouTube 1회 동의 URL을 만듭니다. 이 URL로 동의한 뒤 받은 code를 youtube_auth_exchange에 넣습니다.

    Args:
        channel: 토큰을 저장할 채널 프로필(publishers.json channels의 키, 기본 "default")
        redirect_uri: OAuth 리다이렉트 URI. 기본 http://localhost:8080/oauth2callback
    """
    try:
        return _json(publisher.youtube_auth_url(channel, redirect_uri=redirect_uri))
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


@mcp.tool()
def youtube_auth_exchange(channel: str, code: str, redirect_uri: Optional[str] = None) -> str:
    """OAuth code를 refresh token으로 바꿔 설정 파일(0600)에 저장하고 채널을 확인합니다.

    Args:
        channel: 저장할 채널 프로필
        code: 동의 후 리다이렉트 URL의 code 값
        redirect_uri: auth-url에 쓴 것과 같은 URI
    """
    try:
        return _json(publisher.youtube_exchange_code(channel, code, redirect_uri=redirect_uri))
    except Exception as exc:  # noqa: BLE001
        return _fail(exc)


def self_check() -> dict[str, Any]:
    """설치 환경 점검: ffmpeg/ffprobe, 번들 폰트, 도구 목록, 설정 파일 상태."""
    import shutil
    from . import config

    def _tool(name: str) -> dict[str, Any]:
        path = shutil.which(name) or (name if Path(name).exists() else "")
        return {"found": bool(path), "path": path or None}

    tools = sorted(t.name for t in mcp._tool_manager.list_tools()) if hasattr(mcp, "_tool_manager") else []
    font_headline = config.FONT_HEADLINE.exists()
    font_subtitle = config.FONT_SUBTITLE.exists()
    ffmpeg = _tool(config.FFMPEG)
    ffprobe = _tool(config.FFPROBE)
    checks = {
        "ffmpeg": ffmpeg["found"],
        "ffprobe": ffprobe["found"],
        "font_headline": font_headline,
        "font_subtitle": font_subtitle,
        "output_dir_parent": config.output_root().expanduser().parent.exists(),
    }
    return {
        "ok": all(checks.values()),
        "name": "interview-reels-mcp",
        "version": __version__,
        "python": sys.version.split()[0],
        "tools": tools,
        "checks": checks,
        "ffmpeg": ffmpeg,
        "ffprobe": ffprobe,
        "fonts": {"headline": str(config.FONT_HEADLINE), "subtitle": str(config.FONT_SUBTITLE)},
        "output_root": str(config.output_root()),
        "publisher_config": {
            "path": str(config.publisher_config_file()),
            "exists": config.publisher_config_file().exists(),
        },
    }


def main() -> None:
    """stdio(기본) 또는 `--http`로 실행. `--check`는 설치 환경만 점검하고 끝낸다.

    `--http`는 원격 배포용이다: INTERVIEW_REELS_AUTH_TOKEN(접근 키)이 필수이고,
    HOST/PORT 환경변수(기본 0.0.0.0:8765)로 뜨며 파일 경로를 결과물 폴더 안으로 가둔다.
    """
    if "--check" in sys.argv:
        info = self_check()
        print(_json(info))
        raise SystemExit(0 if info["ok"] else 1)
    if "--http" in sys.argv or remote.is_remote():
        remote.serve_http(mcp)
    else:
        mcp.run()


if __name__ == "__main__":
    main()

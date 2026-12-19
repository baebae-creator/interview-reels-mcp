<!-- mcp-name: io.github.baebae-creator/interview-reels-mcp -->
# 인터뷰 릴스 MCP (interview-reels-mcp)

[English README](README_EN.md)

비즈니스·기업 인터뷰, 키노트, 문화·예술 인터뷰, 해외 짧은 코미디 클립을 **찾아서 → 자막을 뽑아 → 구간을 잘라 인스타 릴스·유튜브 쇼츠용 세로 영상(mp4)** 으로 만들고, **공식 API로 YouTube·Instagram·Threads에 바로 올리는** MCP 서버입니다.
브라우저 로그인·로봇 확인·기기 승인 없이, 한 번 발급한 토큰으로 계속 올립니다.

기본 양식(`frame_mode="band"`)은 **검은 매거진 캔버스(1080×1920) + 상단 마스트헤드 + 중단 1080×608 영상 밴드 + 밴드 안쪽 한국어 자막 + 우측 크레딧**입니다.
브랜드 라벨·날짜·얇은 선·서브라벨·굵은 제목이 영상 위에 겹치지 않고 위쪽 여백에 놓이고,
0.0초 첫 프레임이 그대로 인스타 그리드 커버가 되도록 페이드인은 넣지 않습니다(영상·오디오를 0.06초만 앞에서 잘라 검은 첫 프레임을 막습니다).
영상 풀블리드 위에 헤더만 얹는 양식은 `frame_mode="top"`, 자막만 원하면 `frame_mode="none"`을 주세요.

매거진 프레임은 뼈대가 하나이고 **제목 규칙만 두 가지 스타일**로 나뉩니다.

| 스타일 | 구간 | 제목 |
|---|---|---|
| `magazine` (기본) | 20~60초 | 서브라벨 + 2줄 설명형 매거진 제목 |
| `comedy` | 15~30초(최대 35초) | 1줄 밈/리액션 — 스포일러·설명조 금지 |

Claude에 연결한 뒤 이렇게 말하면 됩니다.

> "이번 주 AI 인터뷰 영상 중에 핫한 거 찾아서, 30초짜리 릴스 2편 만들어서 유튜브·인스타·스레드에 올려 줘. 브랜드는 magazine."

> "코미디 채널로 크라우드워크나 생방 사고 영상 찾아서 20초짜리 3편 만들어 줘. 제목은 짧게 ㅋㅋ 붙여서."

Claude가 `discover_trending_clips` → `extract_transcript` → `render_magazine_reel` → `publish_reel` 순서로 알아서 호출합니다.

---

## 제공 도구 10개

| 도구 | 하는 일 |
|---|---|
| `discover_trending_clips(domain, days, limit, ...)` | **자동 탐색.** 기업·VC·테크 미디어 / 영화·미술·건축·음악 / 짧은 코미디 채널의 YouTube RSS와 키워드 검색을 병렬로 훑어 최근 N일 안의 핫한 영상을 점수화해 돌려줍니다(매거진은 인터뷰·키노트 우선, 코미디는 크라우드워크·거리 인터뷰·리액션·생방 사고·15~30초 클립 우선). **yt-dlp·로그인 없이 동작** |
| `inspect_video(url)` | 제목·채널·업로드일·길이·조회수·챕터·자막 트랙(수동/자동, 언어 목록) 조회 |
| `extract_transcript(url, lang)` | 자막(수동 우선, 없으면 자동)을 타임스탬프 큐 + 12초 블록으로 반환 → 구간 고르기·번역용 |
| `render_magazine_reel(url, start_sec, end_sec, subtitles_json, ...)` | **핵심.** 구간만 다운로드 → **매거진 밴드 프레임**(상단 마스트헤드 + 중단 1080×608 밴드 + 밴드 안쪽 자막 + 크레딧) 또는 풀블리드(9:16/4:5) → `ffprobe` 검증 + 0.0초 커버·밴드 밝기·미리보기. `style="comedy"`면 1줄 밈 제목 |
| `publish_reel(file_path, brand, platforms, ...)` | **업로드.** YouTube(`videos.insert`) · Instagram Reels(컨테이너→폴링→`media_publish`) · Threads(`threads`→`threads_publish`)에 한 번에. 플랫폼별 성공/실패를 따로 반환 |
| `check_publisher_status(brand, live)` | 채널별 YouTube/Instagram/Threads 토큰이 준비됐는지, 무엇이 비었는지, 호스팅 설정까지 한눈에 |
| `youtube_auth_url(channel)` | YouTube 1회 동의 URL(offline refresh token용) |
| `youtube_auth_exchange(channel, code)` | 동의 후 받은 code를 refresh token으로 바꿔 `~/.config/interview-reels-mcp/publishers.json`(0600)에 저장 |
| `list_sources(domain)` | 탐색 대상 채널 목록(이름·핸들·채널ID·지역·주제·코미디 tier) 보기 |
| `add_channel_source(identifier, domain)` | 채널을 탐색 목록에 추가(@handle / 채널 URL / UC ID). 이후 탐색에 자동 포함 |

탐색 대상 기본 채널 **105개** (비즈니스·테크 38 + 문화·예술 35 + 코미디 32): Y Combinator, a16z, Sequoia, OpenAI,
Anthropic, NVIDIA, Tesla, Bloomberg Tech, CNBC, Lex Fridman, Dwarkesh Patel, TED, Google DeepMind,
Microsoft, Stripe, MIT Technology Review, HBR, McKinsey, Goldman Sachs, Lenny's Podcast, 20VC,
All-In, No Priors, Figma, Notion, Shopify, Samsung, The Information, 삼프로TV, 슈카월드 …
Criterion, A24, MUBI, BAFTA, Oscars, Vanity Fair, Vogue, Architectural Digest, Tate, NOWNESS,
NPR Music, MoMA, The Met, Guggenheim, Netflix, Letterboxd, IndieWire, Berlinale, Design Museum,
Dazed, Pitchfork, KEXP, COLORSxSTUDIOS, Boiler Room, Art21, SFMOMA, Centre Pompidou, LACMA,
Fondation Louis Vuitton, Wallpaper*, National Gallery, The New Yorker, The Atlantic, ARTE, Seoul Arts Center.
Team Coco(코난), Conan O'Brien, The Tonight Show, Jimmy Kimmel Live, Late Night with Seth Meyers,
The Daily Show, Last Week Tonight, SNL, Comedy Central, Comedy Central Stand-Up·UK, Netflix Is A Joke,
Dry Bar Comedy, Comedy Dynamics, Kill Tony, Theo Von, First We Feast(Hot Ones), Don't Tell Comedy,
Jimmy Carr, Matt Rife, Bert Kreischer, Stavros Halkias, Shane Gillis, Mark Normand, Sam Morril,
Gianmarco Soresi, Ricky Gervais, Laugh Factory, Billy on the Street, Channel 5(Andrew Callaghan),
America's Funniest Home Videos, FailArmy.

코미디 채널은 **tier 1(8) · tier 2(16) · tier 3(8)** 로 나뉩니다. 자세한 기준은 [9. 코미디 기준](#9-코미디-기준)에 있습니다.

한 번 호출에 채널 105곳 × 최근 15편 = **1,500편 이상**을 훑고, 키워드 검색 결과까지 합칩니다(약 1~3초).

---

## 1. 요구사항

- Python **3.10+**
- **ffmpeg / ffprobe** (PATH에 있어야 함)
  - macOS: `brew install ffmpeg`
  - Windows: `winget install Gyan.FFmpeg` 또는 ffmpeg.org 빌드 압축 해제 후 PATH 추가
- 인터넷 연결

## 2. 설치

```bash
git clone https://github.com/baebae-creator/interview-reels-mcp.git
cd interview-reels-mcp
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .                 # 개발·테스트까지: pip install -e ".[dev]"
```

설치 확인:

```bash
interview-reels-mcp --check
```

`--check`는 ffmpeg·ffprobe·번들 폰트·도구 10개·설정 파일 상태를 JSON으로 점검하고, 모두 정상이면 종료 코드 0을 돌려줍니다.

## 3. Claude Desktop 연결

`claude_desktop_config.json` 위치

- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

아래 블록을 붙여넣고 **경로 2곳만 본인 환경에 맞게** 바꾸세요.
(이미 다른 MCP 서버가 있으면 `mcpServers` 안에 `"interview-reels"` 항목만 추가하면 됩니다.)

```json
{
  "mcpServers": {
    "interview-reels": {
      "command": "/path/to/interview-reels-mcp/.venv/bin/python",
      "args": ["-m", "interview_reels_mcp.server"],
      "env": {
        "INTERVIEW_REELS_OUTPUT": "/path/to/Movies/interview-reels",
        "INTERVIEW_REELS_COOKIES_FROM_BROWSER": "chrome"
      }
    }
  }
}
```

Windows 예시:

```json
{
  "mcpServers": {
    "interview-reels": {
      "command": "C:\\path\\to\\interview-reels-mcp\\.venv\\Scripts\\python.exe",
      "args": ["-m", "interview_reels_mcp.server"],
      "env": {
        "INTERVIEW_REELS_OUTPUT": "C:\\Users\\<you>\\Videos\\interview-reels",
        "INTERVIEW_REELS_COOKIES_FROM_BROWSER": "chrome"
      }
    }
  }
}
```

> `command`에는 venv의 python 전체 경로를 넣는 것이 가장 안전합니다.
> macOS/Linux에서 확인: `source .venv/bin/activate && which python`
> Windows에서 확인: `.venv\Scripts\where python` → `.venv\Scripts\python.exe`

저장 후 Claude Desktop을 **완전히 종료했다가 다시 실행**하면 도구 10개가 뜹니다.
(설정 JSON에 주석을 넣으면 Claude Desktop이 읽지 못합니다. 주석 없이 붙여넣으세요.)

### 선택 환경변수

전체 목록은 [`.env.example`](.env.example)에 있습니다.

| 변수 | 설명 |
|---|---|
| `INTERVIEW_REELS_OUTPUT` | 결과물 기본 폴더 (기본: 실행 위치의 `./reels`) |
| `INTERVIEW_REELS_COOKIES` | `cookies.txt` 경로 (YouTube 봇 차단 우회) |
| `INTERVIEW_REELS_COOKIES_FROM_BROWSER` | `chrome` / `safari` / `edge` / `firefox`, 또는 `chrome:Profile 1` |
| `INTERVIEW_REELS_SOURCES` | 사용자 추가 채널 JSON 경로 (기본 `~/.config/interview-reels-mcp/sources.json`) |
| `INTERVIEW_REELS_FONT_HEADLINE` | 헤드라인 폰트(.ttf) 교체 |
| `INTERVIEW_REELS_FONT_SUBTITLE` | 자막 폰트(.ttf) 교체 |
| `INTERVIEW_REELS_FFMPEG` / `_FFPROBE` | 실행 파일 경로 직접 지정 |
| `INTERVIEW_REELS_HTTP_TIMEOUT` | RSS·검색 타임아웃(초, 기본 15) |
| `INTERVIEW_REELS_PUBLISHER_CONFIG` | 업로더 설정 파일 경로 (기본 `~/.config/interview-reels-mcp/publishers.json`) |
| `INTERVIEW_REELS_PUBLISHERS_JSON` | `publishers.json` 내용을 한 줄 JSON 문자열로 (원격 서버용) |
| `INTERVIEW_REELS_AUTH_TOKEN` | 원격 HTTP 서버 접근 키(24자 이상) |
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | 설정 파일 대신 환경변수로 Supabase 호스팅 |
| `INTERVIEW_REELS_S3_ENDPOINT` · `_S3_BUCKET` · `_S3_REGION` · `_S3_ACCESS_KEY_ID` · `_S3_SECRET_ACCESS_KEY` · `_S3_PUBLIC_BASE_URL` | R2/S3 호스팅 |
| `GITHUB_TOKEN` (+ `INTERVIEW_REELS_GITHUB_REPO`) | GitHub Release 호스팅 |

---

## 4. 쓰는 법

### (1) 영상 찾기 — `discover_trending_clips`

```
discover_trending_clips(domain="business_tech", days=7, limit=20)
discover_trending_clips(domain="comedy_funny", days=14, limit=10)
discover_trending_clips(domain="culture_art", days=14, limit=10, topics=["film","art"])
discover_trending_clips(domain="business_tech", queries=["Jensen Huang interview", "AI agent keynote"], days=3)
discover_trending_clips(domain="all", channels=["@OpenAI", "@a16z", "@MUBI"], limit=15)
```

- `domain`: `business_tech` | `culture_art` | `comedy_funny` | `all`
- `days`: 최근 며칠 (기본 7)
- `queries`: 직접 검색어 지정(비우면 도메인 기본 검색어 3~4개)
- `channels`: 추가로 훑을 채널(@handle / URL / UC ID)
- `topics`: 채널 주제 필터 — `ai`, `vc`, `markets`, `film`, `art`, `design`, `music`, `literature`, `architecture` …
- `use_search=false`: RSS만(가장 빠름, 봇 차단 영향 없음)
- `min_views`, `include_shorts`, `max_per_channel`(기본 2 — 한 채널이 상위를 독차지하지 않게)

응답의 각 항목:

```json
{
  "rank": 1, "score": 281207.4,
  "title": "...", "channel": "Lex Fridman", "channel_id": "UCSHZ...",
  "url": "https://www.youtube.com/watch?v=...",
  "published": "2026-12-02T...", "age_days": 5.5,
  "views": 861246, "views_per_day": 156000,
  "format": "interview", "reasons": ["인터뷰·대담 형식", "이틀 이내 업로드"],
  "is_short": false, "topics": ["interview", "ai"]
}
```

`format`은 `interview` / `keynote` / `behind` / `documentary` / `talk` / `other` / `news` / `trailer` / `live`로
분류되고, 인터뷰·키노트·비하인드가 먼저 오도록 정렬됩니다. 예고편·라이브 방송·뉴스 전체보기는 뒤로 밀립니다.

`domain="comedy_funny"`일 때는 분류·정렬이 달라집니다(→ [9. 코미디 기준](#9-코미디-기준)).
각 항목에 `comedy_format`(crowd_work·street·live_fail·reaction·viral·standup·sketch·talk·long_form)과
`comedy_tier`(0 최우선 ~ 3 후순위)가 붙고, 응답에 `clip_length_guide`·`title_guide`가 함께 옵니다.

### (2) 뜯어보기 — `inspect_video` / `extract_transcript`

```
inspect_video("https://www.youtube.com/watch?v=...")
extract_transcript("https://www.youtube.com/watch?v=...", lang="en")
extract_transcript("https://www.youtube.com/watch?v=...", lang="en", start_sec=600, end_sec=760)
```

`extract_transcript` 응답:

- `cues`: `[{"start": 12.4, "end": 15.0, "text": "..."}]` — **영상 절대 시간**
- `blocks`: 12초 단위로 묶은 문단(구간 고르기용)
- `timed_text`: `[12.40] 문장` 형태의 읽기용 텍스트
- `lang_used`, `is_auto`

자막이 없는 영상은 `{"ok": false, "error": "NO_SUBTITLE", "auto_caption_langs": [...]}`와 함께
사용 가능한 언어 목록을 돌려줍니다(Whisper 같은 음성인식은 포함하지 않았습니다).

### (3) 렌더 — `render_magazine_reel`

```json
{
  "url": "https://www.youtube.com/watch?v=...",
  "start_sec": 612.0,
  "end_sec": 648.0,
  "subtitles_json": "[{\"start\":0.0,\"end\":3.4,\"text\":\"AI는 이제 도구가 아니라 동료입니다\"},{\"start\":3.4,\"end\":7.1,\"text\":\"기업의 절반이 3년 안에 에이전트를 씁니다\"}]",
  "brand": "magazine",
  "ratio": "9:16",
  "frame_mode": "band"
}
```

기본값은 **매거진 밴드 프레임(`frame_mode="band"`)** 입니다. 1080×1920 캔버스 위쪽 여백에
`MAGAZINE | 2026.12.07` 마스트헤드·얇은 선·서브라벨(`kicker`)·굵은 2줄 제목이 놓이고,
중단 650~1258px에 원본 영상이 1080×608 밴드로 들어가며, 밴드 안쪽 하단에 자막,
밴드 아래 우측에 `credit`이 붙습니다.

```json
{
  "headline": "그가 죽은 다음 날,\nTV는 이렇게 말했다",
  "kicker": "테라야마 슈지 · 1983년 5월",
  "credit": "영상 © TV아사히 · 1983",
  "frame_mode": "band"
}
```

- 영상 풀블리드 위에 상단 헤더만 얹는 양식: `frame_mode="top"` (+ `headline_mode`)
- 자막만(헤더 없음): `frame_mode="none"`
- 밴드 프레임은 **9:16 전용**입니다. 4:5·1:1 요청이면 `top`으로 자동 전환하고 경고를 남깁니다.

**자막 시간은 클립 시작(=`start_sec`)을 0초로 한 상대 시간**입니다.
원본 영상의 절대 시간을 그대로 넣고 싶으면 `time_base="source"`를 주세요.

주요 옵션

| 옵션 | 기본 | 설명 |
|---|---|---|
| `frame_mode` | `band` | `band`(매거진 밴드, 기본, 9:16) · `top`(풀블리드 + 상단 헤더) · `none`(자막만) |
| `ratio` | `9:16` | `9:16`(1080×1920, 릴스·쇼츠) · `4:5`(1080×1350, 피드) · `1:1` |
| `date_label` | 오늘 | 마스트헤드 오른쪽 날짜(`2026.12.07`). 고정하려면 지정 |
| `credit` | — | 밴드 아래 우측 크레딧(`영상 © a16z · 2026.12.06`). 없으면 `source_label` 사용 |
| `band_fit` | `cover` | `cover`(밴드를 꽉 채우고 남는 쪽만 잘라냄) · `contain`(원본 전체 유지, 레터박스) |
| `headline_mode` | `top` | `frame_mode="top"`일 때 `top` · `none` · `intro_2s`(첫 2초만 제목) |
| `headline_sec` | 2.2 | `intro_2s`에서 제목이 보이는 시간(초) |
| `brand` | `magazine` | 아래 화면 프리셋 표 (마스트헤드 라벨·포인트 컬러) |
| `style` | `auto` | `auto`(brand·category로 결정) · `magazine`(2줄 설명형) · `comedy`(1줄 밈 제목) |
| `category` | — | `comedy_funny`를 주면 `style="comedy"`와 같습니다 |
| `brand_label` | 프리셋 | 마스트헤드 문구 직접 지정 (예: `"MY BRAND"`) |
| `accent_color` | 프리셋 | 포인트 컬러 hex (예: `"#FF4D00"`) |
| `kicker` | — | 헤드라인 위 작은 줄(인물·직함) |
| `source_label` | — | 우상단 작은 출처 |
| `focus_x` / `focus_y` | 0.5 / 0.42 | 세로 크롭 기준점. **인물이 왼쪽이면 `focus_x=0.35`, 오른쪽이면 `0.65`** |
| `subtitle_style` | 모드별 | 밴드는 `box`(둥근 반투명 박스), `top`은 `outline`이 기본. `outline` · `box` · `none` 선택 |
| `fps` | 30 | 출력 프레임레이트 |
| `fade` | true | 끝 0.30초 페이드아웃만. **시작 페이드인은 없음**(0.0초가 인스타 커버) |
| `fade_in` | false | 시작 페이드인. 켜면 그리드 커버가 검게 나갑니다 |
| `normalize_audio` | true | 음량 -14 LUFS(인스타 기준) 정규화 |
| `accent_rule` | true | 헤드라인 아래 포인트 컬러 라인 |

응답: `out_mp4`, `preview_frame`, `cover_frame`(0.0초 = 인스타 그리드 커버), `preview_sheet`(3컷),
`probe`(해상도·길이·코덱·오디오), `checks`(해상도/h264/yuv420p/길이/오디오/첫 프레임 밝기 검사),
`style`·`comedy`·`title_rule`·`clip_length_guide`, `warnings`, `elapsed_sec`.

코미디는 이렇게 부릅니다(`brand="comedy"`면 `style`을 빼도 자동):

```json
{
  "url": "https://www.youtube.com/watch?v=...",
  "start_sec": 732.0,
  "end_sec": 754.0,
  "headline": "코난 레전드 ㅋㅋ",
  "brand": "comedy",
  "style": "comedy",
  "credit": "영상 © Team CoCo"
}
```

제목이 길거나 `이유`·`결국`·`?` 같은 스포일러·설명조가 들어가면 `warnings`에 걸립니다.
클립이 15초 미만이거나 35초를 넘어도 경고가 붙습니다.

> **첫 프레임 = 커버.** 인스타는 업로드 영상의 0.0초 프레임을 그리드 썸네일로 잡습니다.
> 그래서 렌더는 시작 페이드인을 넣지 않고, `checks`의 `cover_first_frame`으로 0.0초 평균 밝기를 검사합니다.

화면 프리셋

| `brand` | 마스트헤드 라벨 | 포인트 컬러 | 어울리는 곳 |
|---|---|---|---|
| `magazine` (기본) | `MAGAZINE` | `#2B41FF` (코발트) | 비즈니스·테크·뉴스 |
| `editorial` | `EDITORIAL` | `#E8402A` (버밀리언) | 문화·예술·영화·문학 |
| `comedy` | `COMEDY` | `#FFC53D` (앰버) | 해외 짧은 코미디·스탠드업 |
| `note` | `NOTE` | `#C6FF3D` (라임) | 경제·시황 |
| `none` | — | 흰색 | 라벨 없이 |

채널 이름·브랜드를 그대로 쓰고 싶으면 `brand_label="MY BRAND"`, `accent_color="#FF4D00"`을 함께 넘기면 됩니다.

---

## 5. 자동 업로드 — YouTube · Instagram · Threads (공식 API)

브라우저 로그인·로봇 확인·기기 승인 없이 **토큰만으로** 올립니다. 값은 채널 프로필별로 따로 넣습니다.
업로드는 `publish_reel` MCP 도구 하나로 세 플랫폼에 동시에 보내고, 한 플랫폼이 실패해도 나머지는 계속 올라갑니다.

채널 프로필 이름(키)은 `publishers.json`의 `channels` 아래에서 **자유롭게 정합니다**. 설정 파일이 없으면 `default` 하나로 시작하고, `brand`를 비우거나 `default`로 두면 `channels`의 첫 번째 채널을 씁니다. 여러 채널을 운영하면 `news`, `culture`, `comedy`처럼 키를 만들고 `publish_reel(brand="news")`처럼 넘기세요.

### 5-1. 한 번만 하면 되는 설정

**A. YouTube (채널마다 5분)**
1. Google Cloud Console → 새 프로젝트 → **YouTube Data API v3** 사용 설정
2. 사용자 인증 정보 → OAuth 클라이언트 ID 만들기 → 유형 **데스크톱 앱** → `client_id` / `client_secret` 복사
3. 그 채널의 YouTube 계정으로 로그인한 브라우저에서 `youtube_auth_url` 호출(또는 CLI `auth-url`) → 동의 → 주소창의 `code=` 값 복사
4. `youtube_auth_exchange`에 code를 넣으면 refresh token이 설정 파일(0600)에 저장됩니다

> 앱이 "테스트" 상태면 OAuth 동의 화면의 **테스트 사용자**에 그 Google 계정을 넣어야 합니다.
> 테스트 상태의 refresh token은 7일 만료되므로, 계속 쓰려면 앱을 "프로덕션"으로 게시하세요(개인용은 심사 없이 가능).

**B. Instagram + Threads (Meta)**
1. Instagram 앱에서 계정을 **프로페셔널(비즈니스/크리에이터)** 로 전환하고 Facebook 페이지에 연결
2. developers.facebook.com → 앱 만들기(비즈니스) → 제품 **Instagram Graph API** 추가
3. Graph API Explorer에서 사용자 토큰 발급 — 권한 `instagram_basic`, `instagram_content_publish`,
   `pages_show_list`, `pages_read_engagement`, `business_management`
4. **장기 토큰으로 교환**(단기 토큰은 1시간): `publisher fb-long-token --app-id ... --app-secret ... --token <단기>`
5. `publisher discover --fb-token <장기 토큰>` 으로 페이지별 **`ig_user_id`** 와 **페이지 토큰**을 확인해
   `instagram.ig_user_id` / `instagram.access_token` 에 저장 (장기 사용자 토큰으로 받은 페이지 토큰은 만료 없음)
6. Threads: 같은 앱에 **Threads API** 추가 → `threads_basic`, `threads_content_publish` 권한으로 토큰 발급
   → `publisher threads-long-token --app-secret ... --token <단기>` 로 60일 토큰을 받아
   `user_id: "me"`, `access_token` 저장. 60일마다 `publisher threads-refresh --token ...`

**C. 영상 임시 호스팅 (Instagram·Threads는 영상 URL을 받아야 함 — 하나만)**

| 방법 | 준비물 | 특징 |
|---|---|---|
| **Supabase Storage** (가장 쉬움) | 프로젝트 URL + `service_role` 키 + Public 버킷(`reels`) | 업로드 후 공개 URL, 비공개 버킷이면 서명 URL로 대체 |
| Cloudflare R2 / S3 | endpoint · bucket · region · access key · secret · public base URL | SigV4 presigned PUT, 외부 의존성 없음 |
| GitHub Release | repo(`owner/name`) + token(Contents 쓰기) | release 자산으로 올리고 다운로드 URL 사용 |

```bash
python -m interview_reels_mcp.publisher hosting --provider supabase \
  --set url=https://xxxx.supabase.co --set service_key=YOUR_SERVICE_ROLE_KEY --set bucket=reels
```

### 5-2. 설정 파일

`publishers.example.json`을 복사해 `~/.config/interview-reels-mcp/publishers.json`에 두고 값만 채웁니다(권한 0600, `INTERVIEW_REELS_PUBLISHER_CONFIG`로 경로 변경).

```json
{
  "hosting": {
    "provider": "supabase",
    "supabase": {"url": "https://xxxx.supabase.co", "service_key": "...", "bucket": "reels", "prefix": "reels"}
  },
  "channels": {
    "default": {
      "label": "MY CHANNEL",
      "youtube": {"client_id": "...", "client_secret": "...", "refresh_token": "...",
                   "privacy_status": "public", "category_id": "28"},
      "instagram": {"ig_user_id": "17841400000000000", "access_token": "EAAG..."},
      "threads": {"user_id": "me", "access_token": "THAA..."}
    },
    "culture": {
      "label": "CULTURE",
      "youtube": {"client_id": "...", "client_secret": "...", "refresh_token": "...",
                   "privacy_status": "public", "category_id": "24"},
      "instagram": {},
      "threads": {}
    }
  }
}
```

`channels` 아래 키(`default`, `culture` …)가 곧 업로드 프로필 이름입니다. `check_publisher_status`가 빠진 항목을 정확히 알려줍니다.
`publishers.json`·`.env`는 `.gitignore`에 들어 있으니 절대 커밋하지 마세요.

### 5-3. CLI

```bash
python -m interview_reels_mcp.publisher status --live
python -m interview_reels_mcp.publisher auth-url --channel default
python -m interview_reels_mcp.publisher auth-exchange --channel default --code 4/0Ab...
python -m interview_reels_mcp.publisher set --channel default --platform instagram \
  --field ig_user_id --value 17841400000000000
python -m interview_reels_mcp.publisher discover --fb-token EAAG...
python -m interview_reels_mcp.publisher fb-long-token --app-id 1234 --app-secret abc --token EAAG...
python -m interview_reels_mcp.publisher threads-long-token --app-secret abc --token THAA...
python -m interview_reels_mcp.publisher threads-refresh --token THAA...
python -m interview_reels_mcp.publisher publish reel.mp4 --brand default \
  --platforms youtube,instagram,threads --title "..." --caption-file caption.txt
```

### 5-4. 동작과 한계

- **YouTube**: `videos.insert`(resumable). 공개/일부공개/비공개, 태그, 예약 공개(`privacy_status="private"` + `publish_at`) 지원.
  쇼츠는 세로·3분 이내를 검사하고 설명에 `#Shorts`를 붙입니다. API 일일 할당량(기본 10,000)에서 업로드 1편≈1,600.
- **Instagram**: `media_type=REELS` 컨테이너 → 상태 폴링(IN_PROGRESS→FINISHED) → `media_publish`.
  영상은 공개 URL로 받아야 하고 3초~15분·mp4/mov. **API는 예약 게시를 지원하지 않아 호출 즉시 올라갑니다**(예약은 스케줄러가 호출 시점을 정하면 됨). 캡션 2,200자.
- **Threads**: `threads` → `threads_publish`. 텍스트 500자, 영상은 위와 같은 공개 URL. 24시간 250개 제한.
- 토큰은 설정 파일에만 저장되고 결과·로그에는 마스킹되어 나옵니다.

---

## 6. 좋은 릴스를 만드는 작업 규칙 (Claude에게 그대로 시키면 됩니다)

- **길이**: 20~60초. 한 문장이 끝나는 지점에서 자르고, `end_sec`는 다음 문장 시작 직전으로.
- **구간**: `extract_transcript`의 `blocks`에서 **말이 완결되는 25~45초**를 고른다. 질문만 있는 구간, 인사말은 피한다.
- **자막**: 한 큐에 **16자 안팎 1~2줄**, 0.8~4초. 말이 빠르면 2~3초마다 끊고, 숫자·고유명사는 표기 통일.
  클립 시작 0초 기준으로 다시 계산한다(`start_sec`을 빼면 된다).
- **헤드라인**: 기본은 상단 매거진 헤더(`frame_mode="band"`). 마스트헤드·키커·2줄 제목을 위쪽 여백에 넣고,
  영상 위에는 글자를 겹치지 않는다. 자막만 원하면 `none`, 2초만 띄우려면 `intro_2s`.
- **구도**: 인물이 화면 가운데가 아니면 `focus_x`를 조정한다. 렌더 후 `preview_frame`을 꼭 눈으로 확인한다.
- **출처**: `credit`과 게시물 본문에 원본 링크를 남긴다.
- **코미디**: 15~30초(최대 35초), 배경 설명 없이 3~5초에 터지는 대목부터 자르고 펀치라인 직후에 끊는다.
  제목은 `코난 레전드 ㅋㅋ`처럼 1줄 밈/리액션(스포일러·설명조 금지), 렌더는 `style="comedy"`.

---

## 7. YouTube 봇 차단(`Sign in to confirm you're not a bot`)이 뜨면

서버 PC의 IP가 의심스럽다고 판단되면 yt-dlp가 막힙니다. 해결 순서:

1. **가장 쉬운 방법** — 로그인된 브라우저를 지정: `INTERVIEW_REELS_COOKIES_FROM_BROWSER=chrome`
   (Chrome이 켜져 있으면 종종 잠금 때문에 실패합니다. 그때는 Chrome을 닫고 시도하거나 아래 방법)
2. **cookies.txt** — 브라우저 확장(Get cookies.txt)으로 YouTube 쿠키를 내보내
   `INTERVIEW_REELS_COOKIES=/path/to/cookies.txt` 지정
3. **이미 받아둔 파일 사용** — `url` 자리에 `.mp4` 파일 경로를 넘기면 다운로드 없이 그 파일로 렌더합니다.
   (자막 추출은 안 되므로, 자막이 필요하면 1·2번을 쓰세요)
4. `pip install -U yt-dlp`로 최신 버전 유지.

`discover_trending_clips`는 yt-dlp를 쓰지 않으므로 이 차단과 무관하게 항상 동작합니다.

---

## 8. 채널 추가하기

```
add_channel_source("@YourChannel", domain="business_tech")
add_channel_source("https://www.youtube.com/@MUBI", domain="culture_art")
add_channel_source("UCXZCJLdBC09xxGZ6gcdrc6A", domain="business_tech", name="OpenAI")
```

`~/.config/interview-reels-mcp/sources.json`에 쌓이고, 다음 탐색부터 함께 훑습니다.
직접 편집해도 됩니다:

```json
{"channels": [{"name": "OpenAI", "handle": "OpenAI", "channel_id": "UCXZCJLdBC09xxGZ6gcdrc6A", "domain": "business_tech"}]}
```

---

## 9. 코미디 기준

`comedy_funny` 도메인과 `style="comedy"`는 **배경 설명 없이 3~5초 안에 터지는 짧은 클립**을 위한 기준입니다.
매거진 프레임(마스트헤드·밴드·자막·크레딧)은 같고, **소재 우선순위와 제목 규칙**만 다릅니다.

### 9-1. 소재 — `domain="comedy_funny"`

| `comedy_tier` | 무엇이 여기 오나 | 예 |
|---|---|---|
| **0 (최우선)** | 관객 소통·극딜(크라우드워크), 황당한 거리 인터뷰, 리액션, 생방 사고, 짧은 바이럴 | `Jimmy Carr` 헥클러 클립, `Billy on the Street`, `AFV`, `FailArmy`, `Comedy Central Stand-Up·UK`, `Don't Tell Comedy` |
| **1** | 스탠드업 클립·중립적인 짧은 클립 | `Mark Normand`, `Sam Morril`, `Dry Bar Comedy`, `Hot Ones`, `Jimmy Kimmel Live`, `Conan O'Brien` |
| **2** | 정치·뉴스·설명형 토크 | 늦은밤 모놀로그, 시사 인터뷰 |
| **3 (후순위)** | SNL식 콩트, 긴 설명형 토크쇼·팟캐스트 | `Saturday Night Live`, `The Daily Show`, `Last Week Tonight`, `Kill Tony`, `Theo Von` |

채널에도 tier가 붙습니다 — **tier 1(8개)** 짧은 클립만 올리는 채널, **tier 2(16개)** 클립·인터뷰가 섞인 채널,
**tier 3(8개)** 콩트·장편 위주(제목이 중립적이어도 `comedy_tier`를 2 이상으로 내림).

- 점수는 **형식 → 길이 → 채널 tier → 조회수** 순서로 매깁니다. 제목이 `crowd work`·`heckler`·`street interview`·`blooper`·`reacts`·`ㅋㅋ` 같은 신호를 담으면 위로,
  `sketch`·`monologue`·`full episode`·`podcast`·정치 뉴스 같은 신호면 아래로 갑니다.
- 길이를 알 수 있는 항목(검색 결과)은 **35초 이내가 가장 높고**, 3분이 넘으면 크게 떨어지며 **20분이 넘는 풀에피소드는 제외**합니다.
- 응답에 `clip_length_guide`(15~30초, 최대 35초)와 `title_guide`, `stats.comedy_tiers`가 같이 옵니다.

### 9-2. 클립 길이 — 15~30초(최대 35초)

인사말·질문·상황설명을 잘라내고 **바로 터지는 대목부터** 시작해서 **펀치라인 직후**에 끊습니다.
15초 미만·35초 초과면 렌더 응답의 `warnings`에 걸립니다.

### 9-3. 제목 — 1줄 밈/리액션, 스포일러 금지

| 좋은 예 | 피하는 예 |
|---|---|
| `코난 레전드 ㅋㅋ` | `코난이 오늘 방송에서 보여준 역대급 장면` (설명형·김) |
| `생방 대참사 ㅋㅋ` | `생방송에서 벌어진 사고의 이유` (스포일러·설명조) |
| `이건 못 참지 ㅋㅋ` | `결국 이렇게 됐다` (반전 공개형) |

- 6~12자, 1줄. 화면에서는 매거진보다 큰 글씨(1080 기준 112px부터)로 1줄에 꽉 차게 들어가고,
  길어지면 글씨를 줄여 한 줄에 밀어넣습니다(2줄은 최후).
- `kicker`는 비우거나 인물·채널 이름 정도만. 배경 설명은 넣지 않습니다.
- `style="comedy"`(또는 `category="comedy_funny"`, `brand="comedy"`)로 렌더합니다.

---

## 10. 개발·테스트

```bash
pytest tests -q                       # 단위 테스트 전체 (업로더 23 · 코미디 9 · 원격 11 · 환경 2)
python tests/smoke_test.py            # MCP 서버 stdio 스모크(도구 10개 스키마 + 실제 RSS·렌더)
interview-reels-mcp --check           # 설치 환경 점검 (ffmpeg·폰트·도구 목록·설정 경로)
```

- `smoke_test.py`는 실제 stdio로 서버를 띄워 도구 10개 스키마 확인 → `list_sources` → `inspect_video` →
  `extract_transcript`(자막 없음 처리) → `discover_trending_clips`(실제 RSS, 코미디 가이드·tier 정렬 확인) →
  `render_magazine_reel`(밴드 9:16 · 상단 헤더 4:5 · 코미디 1줄 제목 실제 렌더) → `check_publisher_status`까지 검사합니다.
- `comedy_test.py`는 코미디 규칙을 고정합니다: 코미디 채널 tier 구성, 15~30초(최대 35초) 가이드, 길이 파싱,
  `comedy_format` 분류, 짧은 크라우드워크가 긴 콩트보다 위로 오는지, `style`/`category`/`brand` 해석,
  1줄 밈 제목 레이아웃과 스포일러·설명조 경고.
- `publisher_test.py`는 YouTube resumable 본문·#Shorts, Instagram 컨테이너→폴링→publish,
  Threads 텍스트/영상, 상태 점검, Supabase 공개·서명 URL, S3 SigV4 presign, dry_run과 부분 실패를 검증합니다.
- `remote_test.py`는 접근 키, 파일 경로 가두기, 환경변수(`INTERVIEW_REELS_PUBLISHERS_JSON`) 설정을 검증합니다.

```bash
python -m interview_reels_mcp.server          # stdio
python -m interview_reels_mcp.server --http   # http://127.0.0.1:8765 (streamable-http)
python -m interview_reels_mcp.server --check  # 환경 점검 후 종료
```

패키지 구조

```
src/interview_reels_mcp/
  server.py      FastMCP 도구 10개 (탐색·렌더 6 + 업로드 4, mcp 1.x/2.x 모두 지원) + --check
  discovery.py   RSS + 검색 병렬 탐색, 형식 분류·점수화(매거진 / 코미디 tier)
  media.py       yt-dlp 메타데이터·자막·구간 다운로드, ffprobe
  transcript.py  json3/srv3/VTT/SRT 파서, 큐 정리·블록 묶기
  overlays.py    PIL 매거진 밴드 프레임·그라데이션·헤드라인(코미디 1줄)·자막 박스, ASS 자막
  render.py      ffmpeg 합성(밴드/풀블리드)·style(magazine/comedy) 해석·검증·미리보기
  publisher.py   공식 API 업로더: YouTube OAuth/업로드, Instagram Reels, Threads, 호스팅, CLI
  remote.py      원격 HTTP 모드(접근 키·경로 가두기)
  sources.py     큐레이션 채널 105개(비즈니스·테크/문화·예술/코미디 tier), 사용자 채널 추가
  assets/fonts/  InterviewReels-Black.ttf / -Bold.ttf (Noto Sans KR static, OFL 1.1)
```

## 10-1. 원격 서버로 배포하기 (폰의 Claude 앱에서도 쓰기)

로컬(Claude Desktop)은 PC가 켜져 있어야만 동작합니다. 서버에 올리면 claude.ai 웹·모바일 앱에서 커스텀 커넥터로 쓸 수 있습니다.

**원격 모드에서 자동으로 켜지는 보안 장치**

| 장치 | 이유 |
|---|---|
| 접근 키 필수 (`INTERVIEW_REELS_AUTH_TOKEN`, 24자 이상) | 키가 없으면 서버가 아예 뜨지 않습니다. 주소를 아는 누구나 내 계정으로 업로드하는 것을 막습니다 |
| 파일 경로 가두기 | 렌더 원본·업로드 파일은 결과물 폴더(`/data/reels`) 안만 허용. 서버 파일(`/etc/...`) 유출 차단 |
| 접속 로그 끔 | URL의 `?key=`가 로그에 남지 않게 합니다 |
| `/healthz` | 호스팅의 헬스체크용(키 없이 `ok`만 응답) |

**Render에 올리기 (Docker)**

1. Render 대시보드 → New → Blueprint → 이 저장소 선택 (`render.yaml`이 서비스를 만듭니다)
2. Environment에서:
   - `INTERVIEW_REELS_AUTH_TOKEN`: 자동 생성된 값을 복사해 둡니다
   - `INTERVIEW_REELS_PUBLISHERS_JSON`: 로컬 `~/.config/interview-reels-mcp/publishers.json` 내용을 통째로 붙여넣기
   - (선택) `INTERVIEW_REELS_COOKIES_B64`: `base64 -i cookies.txt` 결과. 서버(데이터센터) IP는 YouTube 봇 확인에 자주 걸립니다
3. 배포가 끝나면 claude.ai → 설정 → 커넥터 → 커스텀 커넥터 추가 →
   `https://<서비스이름>.onrender.com/mcp?key=<접근 키>`

**구독료 없이: 집 PC + Cloudflare Tunnel**

Render 대신 집에 늘 켜 두는 PC·노트북(또는 무료 VM)에서 `docker compose up -d`로 돌립니다.
`docker-compose.yml`이 서버와 Cloudflare 터널을 함께 띄웁니다. 공유기 포트를 열 필요가 없고,
집 인터넷(가정용 IP)이라 서버 IP보다 YouTube 봇 차단에 덜 걸립니다.
커넥터 주소: `https://<내 도메인의 하위 주소>/mcp?key=<접근 키>`

**무료 VM 한 대에 자동 설치 (Oracle Cloud, 선택)**

`deploy/oracle/cloud-init.sh`는 Oracle Cloud 무료 인스턴스(Ubuntu, ARM)를 만들 때
"고급 옵션 → 관리 → 초기화 스크립트(cloud-init)"에 붙여넣는 스크립트입니다.
`AUTH_TOKEN`(24자 이상)만 바꾸고, 선택으로 `PUBLISHERS_JSON`을 넣으면 Caddy 자동 HTTPS로 바로 뜹니다.

**알아 둘 점**

- 컨테이너 디스크는 재배포 때 지워집니다. 토큰은 환경변수(JSON)에 두고, 결과 mp4는 업로드 후 사라져도 되는 임시 파일로 취급하세요.
  Threads 60일 토큰을 갱신하면 새 값을 환경변수에 다시 넣어야 합니다.
- 무료 플랜은 15분 쉬면 잠들어 첫 요청이 느립니다. Starter($7/월)는 항상 켜져 있지만 메모리는 512MB로 같아서, 렌더가 메모리 부족으로 죽으면 Standard(2GB)로 올리세요.
- 직접 실행: `INTERVIEW_REELS_AUTH_TOKEN=... interview-reels-mcp --http` (HOST/PORT 환경변수, 기본 0.0.0.0:8765)

## 11. 라이선스

코드: MIT (`LICENSE`).
번들 폰트: Noto Sans KR, SIL Open Font License 1.1 (`src/interview_reels_mcp/assets/fonts/OFL.txt`).
영상 소스의 저작권은 원본 게시자에게 있습니다. 인용·2차 편집 범위와 출처 표기는 사용하는 채널 정책을 따르세요.

## 12. MCP Registry 등록 정보

- `server.json`: `io.github.baebae-creator/interview-reels-mcp`, PyPI 패키지 `interview-reels-mcp`, stdio(`uvx`)
- README 첫 줄의 `<!-- mcp-name: io.github.baebae-creator/interview-reels-mcp -->` 주석은 PyPI 패키지 소유 확인용입니다. 지우지 마세요.

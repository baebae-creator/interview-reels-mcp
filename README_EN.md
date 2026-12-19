# interview-reels-mcp

[한국어 README](README.md)

An MCP server that **finds** business/tech interviews, keynotes, culture & arts interviews, and short comedy clips, **pulls their transcripts**, **cuts a segment**, **renders a vertical (9:16) magazine-style reel or YouTube Short (mp4)**, and **publishes it directly to YouTube, Instagram and Threads through their official APIs** — no browser login, bot check, or device approval; one token keeps posting.

The default look (`frame_mode="band"`) is a **black magazine canvas (1080×1920) with a top masthead, a centre 1080×608 video band, subtitles inside the band, and a credit line**. The brand label, date, thin rule, kicker, and bold two-line headline live in the top margin and never overlap the video. There is no fade-in so the 0.0 s frame works as the Instagram grid cover (the first 0.06 s is trimmed to avoid a black first frame). Use `frame_mode="top"` for a full-bleed video with a top header, or `frame_mode="none"` for subtitles only.

The magazine frame is one skeleton with **two title styles**:

| Style | Length | Title |
|---|---|---|
| `magazine` (default) | 20–60 s | kicker + two-line editorial headline |
| `comedy` | 15–30 s (max 35 s) | one-line meme/reaction title — no spoilers, no explainers |

Once connected to Claude, just ask:

> "Find hot AI interview videos from this week, make two 30-second reels, and post them to YouTube, Instagram and Threads. Brand: magazine."

> "Find crowd-work or live-TV fails on the comedy channels, make three 20-second clips, and keep the titles short with ㅋㅋ."

Claude calls `discover_trending_clips` → `extract_transcript` → `render_magazine_reel` → `publish_reel` on its own.

---

## The 10 tools

| Tool | What it does |
|---|---|
| `discover_trending_clips(domain, days, limit, ...)` | **Discovery.** Scans YouTube RSS feeds (latest 15 uploads per channel) of curated business/VC/tech media, film/art/architecture/music channels, and short-comedy channels in parallel, merges keyword search, and scores recent videos (magazine: interviews & keynotes first; comedy: crowd work, street interviews, reactions, live fails, 15–30 s clips first). **No yt-dlp or login needed** |
| `inspect_video(url)` | Title, channel, upload date, duration, views, chapters, subtitle tracks (manual/auto and languages) |
| `extract_transcript(url, lang)` | Manual subtitles first, auto captions otherwise → timestamped cues + 12-second blocks for choosing a segment / translating |
| `render_magazine_reel(url, start_sec, end_sec, subtitles_json, ...)` | **Core.** Downloads only the segment → **magazine band frame** (masthead + 1080×608 band + in-band subtitles + credit) or full-bleed (9:16/4:5) → `ffprobe` validation, 0.0 s cover & band brightness checks, preview frames. `style="comedy"` renders a one-line meme title |
| `publish_reel(file_path, brand, platforms, ...)` | **Publishing.** YouTube (`videos.insert`), Instagram Reels (container → poll → `media_publish`), Threads (`threads` → `threads_publish`) in one call, with per-platform results even when one fails |
| `check_publisher_status(brand, live)` | Shows which channel/profile has YouTube/Instagram/Threads tokens ready, what is missing, and hosting status |
| `youtube_auth_url(channel)` | One-time YouTube consent URL (offline refresh token) |
| `youtube_auth_exchange(channel, code)` | Exchanges the consent `code` for a refresh token and saves it to `~/.config/interview-reels-mcp/publishers.json` (mode 0600) |
| `list_sources(domain)` | Lists the discovery channels (name, handle, channel ID, region, topics, comedy tier) |
| `add_channel_source(identifier, domain)` | Adds a channel (`@handle` / channel URL / UC ID) to the discovery list |

**105 curated channels** by default (business/tech 38 + culture/arts 35 + comedy 32), including Y Combinator, a16z, Sequoia, OpenAI, Anthropic, NVIDIA, Bloomberg Tech, CNBC, Lex Fridman, Dwarkesh Patel, TED, Google DeepMind, Microsoft, Stripe, MIT Technology Review, HBR, McKinsey, Goldman Sachs, Lenny's Podcast, 20VC, All-In, No Priors, Figma, Notion, Shopify, Samsung, The Information, 삼프로TV, 슈카월드; Criterion, A24, MUBI, BAFTA, Oscars, Vanity Fair, Vogue, Architectural Digest, Tate, NOWNESS, NPR Music, MoMA, The Met, Guggenheim, Netflix, Letterboxd, IndieWire, Berlinale, Pitchfork, KEXP, COLORSxSTUDIOS, Boiler Room, Art21, SFMOMA, Centre Pompidou, LACMA, Wallpaper*, National Gallery, The New Yorker, The Atlantic, ARTE, Seoul Arts Center; Team Coco, Conan O'Brien, The Tonight Show, Jimmy Kimmel Live, The Daily Show, Last Week Tonight, SNL, Comedy Central, Netflix Is A Joke, Dry Bar Comedy, Kill Tony, Theo Von, First We Feast (Hot Ones), Don't Tell Comedy, Jimmy Carr, Matt Rife, Bert Kreischer, Shane Gillis, Mark Normand, Sam Morril, Ricky Gervais, Laugh Factory, Billy on the Street, Channel 5, AFV, FailArmy, and more.

Comedy channels are split into **tier 1 (8) · tier 2 (16) · tier 3 (8)** — see [9. Comedy style](#9-comedy-style).
One call scans 105 channels × 15 recent videos = **1,500+ videos** plus keyword search (about 1–3 seconds).

---

## 1. Requirements

- Python **3.10+**
- **ffmpeg / ffprobe** on `PATH`
  - macOS: `brew install ffmpeg`
  - Windows: `winget install Gyan.FFmpeg` or unpack an ffmpeg.org build and add it to `PATH`
- Internet connection

## 2. Install

```bash
git clone https://github.com/baebae-creator/interview-reels-mcp.git
cd interview-reels-mcp
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .                 # with dev tools: pip install -e ".[dev]"
```

Verify the installation:

```bash
interview-reels-mcp --check
```

`--check` prints a JSON report of ffmpeg/ffprobe, bundled fonts, the 10 registered tools, and config paths, and exits 0 when everything is healthy.

## 3. Connect to Claude Desktop

`claude_desktop_config.json` locations

- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

Paste the block below and change **two paths** for your machine. If you already have other MCP servers, just add the `"interview-reels"` entry under `mcpServers`.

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

Windows example:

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

> Using the full path to the venv's python in `command` is safest.
> macOS/Linux: `source .venv/bin/activate && which python`
> Windows: `.venv\Scripts\where python` → `.venv\Scripts\python.exe`

Fully quit and reopen Claude Desktop; the 10 tools will appear. (No comments in the JSON — Claude Desktop will not parse them.)

### Optional environment variables

The full list is in [`.env.example`](.env.example).

| Variable | Description |
|---|---|
| `INTERVIEW_REELS_OUTPUT` | Default output folder (default: `./reels` in the working directory) |
| `INTERVIEW_REELS_COOKIES` | Path to `cookies.txt` (for YouTube bot challenges) |
| `INTERVIEW_REELS_COOKIES_FROM_BROWSER` | `chrome` / `safari` / `edge` / `firefox`, or `chrome:Profile 1` |
| `INTERVIEW_REELS_SOURCES` | JSON file with user-added channels (default `~/.config/interview-reels-mcp/sources.json`) |
| `INTERVIEW_REELS_FONT_HEADLINE` | Override headline font (.ttf) |
| `INTERVIEW_REELS_FONT_SUBTITLE` | Override subtitle font (.ttf) |
| `INTERVIEW_REELS_FFMPEG` / `_FFPROBE` | Override binary paths |
| `INTERVIEW_REELS_HTTP_TIMEOUT` | RSS/search timeout in seconds (default 15) |
| `INTERVIEW_REELS_PUBLISHER_CONFIG` | Publisher config path (default `~/.config/interview-reels-mcp/publishers.json`) |
| `INTERVIEW_REELS_PUBLISHERS_JSON` | `publishers.json` content as a one-line JSON string (for remote hosts) |
| `INTERVIEW_REELS_AUTH_TOKEN` | Access key for the remote HTTP server (24+ characters) |
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | Supabase hosting via env instead of the config file |
| `INTERVIEW_REELS_S3_ENDPOINT` · `_S3_BUCKET` · `_S3_REGION` · `_S3_ACCESS_KEY_ID` · `_S3_SECRET_ACCESS_KEY` · `_S3_PUBLIC_BASE_URL` | R2/S3 hosting |
| `GITHUB_TOKEN` (+ `INTERVIEW_REELS_GITHUB_REPO`) | GitHub Release hosting |

---

## 4. Usage

### (1) Find videos — `discover_trending_clips`

```
discover_trending_clips(domain="business_tech", days=7, limit=20)
discover_trending_clips(domain="comedy_funny", days=14, limit=10)
discover_trending_clips(domain="culture_art", days=14, limit=10, topics=["film","art"])
discover_trending_clips(domain="business_tech", queries=["Jensen Huang interview", "AI agent keynote"], days=3)
discover_trending_clips(domain="all", channels=["@OpenAI", "@a16z", "@MUBI"], limit=15)
```

- `domain`: `business_tech` | `culture_art` | `comedy_funny` | `all`
- `days`: look-back window (default 7)
- `queries`: custom search queries (defaults to 3–4 per domain)
- `channels`: extra channels to scan (@handle / URL / UC ID)
- `topics`: topic filter — `ai`, `vc`, `markets`, `film`, `art`, `design`, `music`, `literature`, `architecture` …
- `use_search=false`: RSS only (fastest, immune to bot checks)
- `min_views`, `include_shorts`, `max_per_channel` (default 2)

Each item looks like:

```json
{
  "rank": 1, "score": 281207.4,
  "title": "...", "channel": "Lex Fridman", "channel_id": "UCSHZ...",
  "url": "https://www.youtube.com/watch?v=...",
  "published": "2026-12-02T...", "age_days": 5.5,
  "views": 861246, "views_per_day": 156000,
  "format": "interview", "reasons": ["interview format", "uploaded within two days"],
  "is_short": false, "topics": ["interview", "ai"]
}
```

`format` is one of `interview` / `keynote` / `behind` / `documentary` / `talk` / `other` / `news` / `trailer` / `live`; interviews, keynotes and behind-the-scenes rank first, trailers/live streams/news digests sink.

`domain="comedy_funny"` changes classification and ranking (see [9. Comedy style](#9-comedy-style)): items carry `comedy_format` (`crowd_work`, `street`, `live_fail`, `reaction`, `viral`, `standup`, `sketch`, `talk`, `long_form`) and `comedy_tier` (0 highest – 3 lowest), and the response includes `clip_length_guide` and `title_guide`.

### (2) Inspect — `inspect_video` / `extract_transcript`

```
inspect_video("https://www.youtube.com/watch?v=...")
extract_transcript("https://www.youtube.com/watch?v=...", lang="en")
extract_transcript("https://www.youtube.com/watch?v=...", lang="en", start_sec=600, end_sec=760)
```

`extract_transcript` returns:

- `cues`: `[{"start": 12.4, "end": 15.0, "text": "..."}]` — absolute video time
- `blocks`: 12-second paragraphs for choosing a segment
- `timed_text`: `[12.40] sentence` reading text
- `lang_used`, `is_auto`

Videos with no subtitle track return `{"ok": false, "error": "NO_SUBTITLE", "auto_caption_langs": [...]}` (speech recognition such as Whisper is not included).

### (3) Render — `render_magazine_reel`

```json
{
  "url": "https://www.youtube.com/watch?v=...",
  "start_sec": 612.0,
  "end_sec": 648.0,
  "subtitles_json": "[{\"start\":0.0,\"end\":3.4,\"text\":\"AI is no longer a tool but a colleague\"},{\"start\":3.4,\"end\":7.1,\"text\":\"Half of companies will use agents within three years\"}]",
  "brand": "magazine",
  "ratio": "9:16",
  "frame_mode": "band"
}
```

The default is the **magazine band frame (`frame_mode="band"`)**: a 1080×1920 black canvas with `MAGAZINE | 2026.12.07` masthead, thin rule, kicker and bold two-line headline in the top margin; the source video sits in a 1080×608 band (y 650–1258) with subtitles inside the band and `credit` below it on the right.

```json
{
  "headline": "The day after he died,\nTV said it like this",
  "kicker": "Shuji Terayama · May 1983",
  "credit": "Video © TV Asahi · 1983",
  "frame_mode": "band"
}
```

- Full-bleed with a top header: `frame_mode="top"` (+ `headline_mode`)
- Subtitles only (no header): `frame_mode="none"`
- The band frame is **9:16 only**; a 4:5 or 1:1 request falls back to `top` with a warning.

**Subtitle times are relative to the clip start (`start_sec` = 0)**. Pass `time_base="source"` to use absolute source times instead.

Main options

| Option | Default | Description |
|---|---|---|
| `frame_mode` | `band` | `band` (magazine band, 9:16) · `top` (full-bleed + header) · `none` (subtitles only) |
| `ratio` | `9:16` | `9:16` (1080×1920) · `4:5` (1080×1350) · `1:1` |
| `date_label` | today | Masthead date (`2026.12.07`) |
| `credit` | — | Credit line under the band (falls back to `source_label`) |
| `band_fit` | `cover` | `cover` (fill and crop the sides) · `contain` (letterbox, keep everything) |
| `headline_mode` | `top` | For `frame_mode="top"`: `top` · `none` · `intro_2s` |
| `headline_sec` | 2.2 | How long the title shows in `intro_2s` |
| `brand` | `magazine` | Visual preset (masthead label + accent colour), see below |
| `style` | `auto` | `auto` (from brand/category) · `magazine` · `comedy` |
| `category` | — | `comedy_funny` is equivalent to `style="comedy"` |
| `brand_label` | preset | Override the masthead text (e.g. `"MY BRAND"`) |
| `accent_color` | preset | Override the accent colour hex (e.g. `"#FF4D00"`) |
| `kicker` | — | Small line above the headline (person / role) |
| `source_label` | — | Small source label at the top right |
| `focus_x` / `focus_y` | 0.5 / 0.42 | Crop anchor for vertical cropping (`focus_x=0.35` if the person is on the left) |
| `subtitle_style` | per mode | `box` (rounded translucent box, band default) · `outline` · `none` |
| `fps` | 30 | Output frame rate |
| `fade` | true | 0.30 s fade-out at the end only; no fade-in (0.0 s is the IG cover) |
| `fade_in` | false | Turning it on makes the grid cover black |
| `normalize_audio` | true | Loudness normalize to -14 LUFS (Instagram reference) |
| `accent_rule` | true | Accent rule under the headline in `top` mode |

Response: `out_mp4`, `preview_frame`, `cover_frame` (0.0 s = IG grid cover), `preview_sheet` (3 frames), `probe` (resolution/duration/codec/audio), `checks` (resolution/h264/yuv420p/duration/audio/first-frame brightness), `style`/`comedy`/`title_rule`/`clip_length_guide`, `warnings`, `elapsed_sec`.

Comedy example (`brand="comedy"` implies `style="comedy"`):

```json
{
  "url": "https://www.youtube.com/watch?v=...",
  "start_sec": 732.0,
  "end_sec": 754.0,
  "headline": "Conan legend ㅋㅋ",
  "brand": "comedy",
  "style": "comedy",
  "credit": "Video © Team Coco"
}
```

Long titles, spoilers or explainer wording (`이유`, `결국`, `?`) add `warnings`. Clips under 15 s or over 35 s warn too.

> **First frame = cover.** Instagram uses the 0.0 s frame as the grid thumbnail, so rendering has no fade-in and `checks.cover_first_frame` verifies the 0.0 s brightness.

Visual presets

| `brand` | Masthead label | Accent | Best for |
|---|---|---|---|
| `magazine` (default) | `MAGAZINE` | `#2B41FF` (cobalt) | business, tech, news |
| `editorial` | `EDITORIAL` | `#E8402A` (vermilion) | culture, arts, film, literature |
| `comedy` | `COMEDY` | `#FFC53D` (amber) | short comedy, stand-up |
| `note` | `NOTE` | `#C6FF3D` (lime) | economy, markets |
| `none` | — | white | no label |

To use your own channel name, pass `brand_label="MY BRAND"` and/or `accent_color="#FF4D00"`.

---

## 5. Auto-publishing — YouTube · Instagram · Threads (official APIs)

Publishing uses tokens only — no browser login, bot check or device approval. Credentials are stored per channel profile. `publish_reel` sends to all three platforms in one call; if one fails the others still proceed.

Channel profile names are **whatever keys you put under `channels` in `publishers.json`**. With no config file there is a single `default` channel; leaving `brand` empty or `default` uses the first configured channel. With several channels, create keys like `news`, `culture`, `comedy` and call `publish_reel(brand="news")`.

### 5-1. One-time setup

**A. YouTube (about 5 minutes per channel)**
1. Google Cloud Console → new project → enable **YouTube Data API v3**
2. Credentials → Create credentials → OAuth client ID → **Desktop app** → copy `client_id` / `client_secret`
3. In a browser signed in to that channel's Google account, call `youtube_auth_url` (or CLI `auth-url`) → consent → copy `code=` from the address bar
4. Pass the code to `youtube_auth_exchange`; the refresh token is saved to the config file (mode 0600)

> While the OAuth app is in "Testing", add that Google account to **Test users**. Refresh tokens in testing expire after 7 days — publish the app to "Production" for long-lived tokens (no review needed for personal use).

**B. Instagram + Threads (Meta)**
1. Switch the Instagram account to **Professional (Business/Creator)** and link it to a Facebook Page
2. developers.facebook.com → create an app (Business) → add **Instagram Graph API**
3. Issue a user token in Graph API Explorer with `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`, `business_management`
4. **Exchange for a long-lived token** (short tokens last 1 hour): `publisher fb-long-token --app-id ... --app-secret ... --token <short>`
5. Run `publisher discover --fb-token <long-lived token>` to get each Page's **`ig_user_id`** and **Page token**; save them as `instagram.ig_user_id` / `instagram.access_token` (Page tokens from a long-lived user token do not expire)
6. Threads: add **Threads API** to the same app → get a token with `threads_basic`, `threads_content_publish` → `publisher threads-long-token --app-secret ... --token <short>` for a 60-day token → save `user_id: "me"` and `access_token`. Refresh every 60 days with `publisher threads-refresh --token ...`

**C. Temporary video hosting (Instagram and Threads need a public video URL — pick one)**

| Option | What you need | Notes |
|---|---|---|
| **Supabase Storage** (easiest) | project URL + `service_role` key + public bucket (`reels`) | public URL after upload; falls back to a signed URL for private buckets |
| Cloudflare R2 / S3 | endpoint · bucket · region · access key · secret · public base URL | SigV4 presigned PUT, no extra dependencies |
| GitHub Release | repo (`owner/name`) + token (Contents write) | uploads a release asset and uses its download URL |

```bash
python -m interview_reels_mcp.publisher hosting --provider supabase \
  --set url=https://xxxx.supabase.co --set service_key=YOUR_SERVICE_ROLE_KEY --set bucket=reels
```

### 5-2. Config file

Copy `publishers.example.json` to `~/.config/interview-reels-mcp/publishers.json` and fill in the values (mode 0600; change the path with `INTERVIEW_REELS_PUBLISHER_CONFIG`).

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

The keys under `channels` (`default`, `culture`, …) are the profile names used for publishing. `check_publisher_status` reports exactly which fields are missing. `publishers.json` and `.env` are git-ignored — never commit them.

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

### 5-4. Behaviour and limits

- **YouTube**: `videos.insert` (resumable). Public/unlisted/private, tags, scheduled publishing (`privacy_status="private"` + `publish_at`). Shorts checks for vertical and ≤ 3 minutes and appends `#Shorts` to the description. Daily API quota is 10,000; one upload costs about 1,600.
- **Instagram**: `media_type=REELS` container → poll (IN_PROGRESS → FINISHED) → `media_publish`. Needs a public video URL, 3 s–15 min, mp4/mov. **The API does not support scheduled publishing — it posts immediately** (schedule the call from your own scheduler). Caption up to 2,200 chars.
- **Threads**: `threads` → `threads_publish`. Text up to 500 chars, video via the same public URL. 250 posts per 24 hours.
- Tokens are stored only in the config file and masked in results and logs.

---

## 6. Rules for a good reel (tell Claude exactly this)

- **Length**: 20–60 s; cut where a sentence ends, and set `end_sec` just before the next sentence starts.
- **Segment**: pick a complete 25–45 s stretch from `extract_transcript`'s `blocks`; avoid question-only stretches and greetings.
- **Subtitles**: 1–2 lines of about 16 characters per cue, 0.8–4 s each; split every 2–3 s when speech is fast; keep numbers and proper nouns consistent. Re-base to clip time (subtract `start_sec`).
- **Headline**: the top magazine header is the default. Put masthead, kicker and the two-line title in the top margin, never over the video. Use `none` for subtitles only, `intro_2s` for a two-second title.
- **Framing**: adjust `focus_x` when the person is not centred. Always look at `preview_frame` after rendering.
- **Credit**: keep `credit` and the original link in the post body.
- **Comedy**: 15–30 s (max 35 s); start at the punch that lands in 3–5 s without setup and stop right after the punchline. One-line meme/reaction title (no spoilers or explainers), rendered with `style="comedy"`.

---

## 7. If YouTube blocks yt-dlp (`Sign in to confirm you're not a bot`)

Try in this order:

1. **Easiest** — point to a logged-in browser: `INTERVIEW_REELS_COOKIES_FROM_BROWSER=chrome` (a running Chrome may lock the profile; close it and retry or use the next option)
2. **cookies.txt** — export YouTube cookies with a browser extension (Get cookies.txt) and set `INTERVIEW_REELS_COOKIES=/path/to/cookies.txt`
3. **Use an existing file** — pass a local `.mp4` path as `url` and it renders without downloading (transcript extraction is unavailable this way)
4. Keep yt-dlp current with `pip install -U yt-dlp`

`discover_trending_clips` does not use yt-dlp, so it is unaffected.

---

## 8. Adding channels

```
add_channel_source("@YourChannel", domain="business_tech")
add_channel_source("https://www.youtube.com/@MUBI", domain="culture_art")
add_channel_source("UCXZCJLdBC09xxGZ6gcdrc6A", domain="business_tech", name="OpenAI")
```

They are stored in `~/.config/interview-reels-mcp/sources.json` and included from the next discovery call. You can also edit it directly:

```json
{"channels": [{"name": "OpenAI", "handle": "OpenAI", "channel_id": "UCXZCJLdBC09xxGZ6gcdrc6A", "domain": "business_tech"}]}
```

---

## 9. Comedy style

The `comedy_funny` domain and `style="comedy"` are tuned for **short clips that land within 3–5 seconds with no setup**. The magazine frame (masthead, band, subtitles, credit) is identical; only source priority and title rules differ.

### 9-1. Sources — `domain="comedy_funny"`

| `comedy_tier` | What lands here | Examples |
|---|---|---|
| **0 (highest)** | crowd work / roasting the audience, absurd street interviews, reactions, live TV fails, short viral clips | Jimmy Carr heckler clips, Billy on the Street, AFV, FailArmy, Comedy Central Stand-Up·UK, Don't Tell Comedy |
| **1** | stand-up clips, neutral short clips | Mark Normand, Sam Morril, Dry Bar Comedy, Hot Ones, Jimmy Kimmel Live, Conan O'Brien |
| **2** | politics/news/explainer talk | late-night monologues, news interviews |
| **3 (lowest)** | SNL-style sketches, long talk shows/podcasts | Saturday Night Live, The Daily Show, Last Week Tonight, Kill Tony, Theo Von |

Channels also carry a tier — **tier 1 (8)** short-clip channels, **tier 2 (16)** mixed, **tier 3 (8)** sketch/long-form (their `comedy_tier` is pushed to 2 or higher even with neutral titles).

- Scoring order is **format → duration → channel tier → views**. Titles with `crowd work`, `heckler`, `street interview`, `blooper`, `reacts`, `ㅋㅋ` move up; `sketch`, `monologue`, `full episode`, `podcast`, political news move down.
- When duration is known (search results), **≤ 35 s scores highest**, over 3 minutes drops steeply, and **full episodes over 20 minutes are dropped**.
- Responses include `clip_length_guide` (15–30 s, max 35 s), `title_guide` and `stats.comedy_tiers`.

### 9-2. Length — 15–30 s (max 35 s)

Drop greetings, questions and setup; start **where it lands** and stop **right after the punchline**. Under 15 s or over 35 s adds a `warnings` entry.

### 9-3. Title — one-line meme/reaction, no spoilers

| Good | Avoid |
|---|---|
| `코난 레전드 ㅋㅋ` | `Conan's greatest moments on the show today` (explainer, long) |
| `생방 대참사 ㅋㅋ` | `Why the live broadcast accident happened` (spoiler/explainer) |
| `이건 못 참지 ㅋㅋ` | `So that's how it ended` (twist reveal) |

- 6–12 characters, one line. On screen it starts at 112 px (1080 px canvas) and shrinks to fit one line (two lines only as a last resort).
- Leave `kicker` empty or use just the person/channel name — no background explanation.
- Render with `style="comedy"` (or `category="comedy_funny"`, `brand="comedy"`).

---

## 10. Development & tests

```bash
pytest tests -q                       # all unit tests (publisher 23 · comedy 9 · remote 11 · environment 2)
python tests/smoke_test.py            # MCP stdio smoke test (10 tool schemas + live RSS + real renders)
interview-reels-mcp --check           # environment check (ffmpeg, fonts, tools, config paths)
```

- `smoke_test.py` launches the server over stdio, checks the 10 tool schemas, then `list_sources`, `inspect_video`, `extract_transcript` (no-subtitle path), `discover_trending_clips` (live RSS, comedy guide & tier ordering), `render_magazine_reel` (band 9:16, top header 4:5, comedy one-line title) and `check_publisher_status`.
- `comedy_test.py` locks the comedy rules: channel tiers, 15–30 s (max 35 s) guide, duration parsing, `comedy_format` classification, short crowd work outranking long sketches, style resolution, one-line title layout and spoiler/explainer warnings.
- `publisher_test.py` covers the YouTube resumable body and #Shorts, Instagram container → poll → publish, Threads text/video, status checks, Supabase public/signed URLs, S3 SigV4 presigning, dry runs and partial failures.
- `remote_test.py` covers the access key, path confinement, and `INTERVIEW_REELS_PUBLISHERS_JSON` config merging.

```bash
python -m interview_reels_mcp.server          # stdio
python -m interview_reels_mcp.server --http   # http://127.0.0.1:8765 (streamable-http)
python -m interview_reels_mcp.server --check  # environment check, then exit
```

Package layout

```
src/interview_reels_mcp/
  server.py      FastMCP tools (6 discovery/render + 4 publish, supports mcp 1.x/2.x) + --check
  discovery.py   parallel RSS + search discovery, format classification & scoring (magazine / comedy tiers)
  media.py       yt-dlp metadata, subtitles, segment download, ffprobe
  transcript.py  json3/srv3/VTT/SRT parsers, cue cleanup, block grouping
  overlays.py    PIL magazine band frame, gradient, headline (comedy one-line), subtitle boxes, ASS subtitles
  render.py      ffmpeg composition (band/full-bleed), style resolution (magazine/comedy), validation, previews
  publisher.py   official-API publisher: YouTube OAuth/upload, Instagram Reels, Threads, hosting, CLI
  remote.py      remote HTTP mode (access key, path confinement)
  sources.py     105 curated channels (business/tech, culture/arts, comedy tiers) + user-added channels
  assets/fonts/  InterviewReels-Black.ttf / -Bold.ttf (Noto Sans KR static, OFL 1.1)
```

## 10-1. Deploy as a remote server (use from the Claude mobile app)

Local (Claude Desktop) needs your PC to be on. On a server you can add it as a custom connector in claude.ai web and mobile.

**Security built into remote mode**

| Mechanism | Why |
|---|---|
| Access key required (`INTERVIEW_REELS_AUTH_TOKEN`, 24+ chars) | The server refuses to start without one; nobody who guesses the URL can upload to your accounts |
| Path confinement | Render inputs and upload files must be inside the output folder (`/data/reels`); blocks reading server files (`/etc/...`) |
| Access log off | Keeps `?key=` out of logs |
| `/healthz` | Host health check (returns `ok` without a key) |

**Deploy on Render (Docker)**

1. Render dashboard → New → Blueprint → select this repo (`render.yaml` defines the service)
2. In Environment:
   - `INTERVIEW_REELS_AUTH_TOKEN`: copy the generated value
   - `INTERVIEW_REELS_PUBLISHERS_JSON`: paste the whole local `~/.config/interview-reels-mcp/publishers.json`
   - (optional) `INTERVIEW_REELS_COOKIES_B64`: output of `base64 -i cookies.txt` — datacenter IPs often hit YouTube bot checks
3. After deploy: claude.ai → Settings → Connectors → Add custom connector →
   `https://<service>.onrender.com/mcp?key=<access key>`

**No subscription: home PC + Cloudflare Tunnel**

Run `docker compose up -d` on an always-on PC/laptop (or a free VM); `docker-compose.yml` starts the server and a Cloudflare Tunnel together. No router ports to open, and a residential IP hits fewer YouTube bot checks.
Connector URL: `https://<your tunnel hostname>/mcp?key=<access key>`

**Automatic install on a free VM (Oracle Cloud, optional)**

`deploy/oracle/cloud-init.sh` is meant to be pasted into "Advanced options → Management → Initialization script (cloud-init)" when creating an Oracle Cloud free-tier instance (Ubuntu, ARM). Change `AUTH_TOKEN` (24+ chars) and optionally `PUBLISHERS_JSON`; Caddy provides automatic HTTPS.

**Things to know**

- Container disk is wiped on redeploy. Keep tokens in the env JSON and treat rendered mp4s as temporary after upload. When you refresh a 60-day Threads token, update the env variable too.
- Free plans sleep after 15 minutes idle (slow first request). Starter ($7/mo) is always on but still 512 MB; upgrade to Standard (2 GB) if renders run out of memory.
- Run directly: `INTERVIEW_REELS_AUTH_TOKEN=... interview-reels-mcp --http` (HOST/PORT env vars, default 0.0.0.0:8765)

## 11. License

Code: MIT (`LICENSE`).
Bundled fonts: Noto Sans KR, SIL Open Font License 1.1 (`src/interview_reels_mcp/assets/fonts/OFL.txt`).
Source videos remain the property of their original publishers. Follow the policies of the channels you use for quotation, secondary editing and attribution.

## 12. MCP Registry metadata

- `server.json`: `io.github.baebae-creator/interview-reels-mcp`, PyPI package `interview-reels-mcp`, stdio (`uvx`)
- The `<!-- mcp-name: io.github.baebae-creator/interview-reels-mcp -->` comment on line 1 of `README.md` is required for PyPI package ownership verification. Do not remove it.

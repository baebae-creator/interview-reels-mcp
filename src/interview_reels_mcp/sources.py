"""자동 탐색에 쓰는 큐레이션 채널 목록.

- `CHANNELS`: 기본 제공 채널 (channel_id는 2026-12-07에 실제로 확인한 값)
- 사용자 추가 채널은 `sources_file()` JSON에 쌓인다: {"channels": [ {...}, ... ]}
- handle만 있는 채널은 처음 쓸 때 YouTube 채널 페이지에서 channel_id로 해석해 캐시한다.
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any

from . import config

DOMAINS = ("business_tech", "culture_art", "comedy_funny")

# 기업·VC·테크 미디어·경제 채널
BUSINESS_TECH: list[dict[str, Any]] = [
    {"name": "Y Combinator", "handle": "ycombinator", "channel_id": "UCcefcZRL2oaA_uBNeo5UOWg", "region": "US", "topics": ["startups", "vc"]},
    {"name": "a16z", "handle": "a16z", "channel_id": "UC9cn0TuPq4dnbTY-CBsm8XA", "region": "US", "topics": ["vc", "ai"]},
    {"name": "Sequoia Capital", "handle": "SequoiaCapital", "channel_id": "UCWrF0oN6unbXrWsTN7RctTw", "region": "US", "topics": ["vc"]},
    {"name": "OpenAI", "handle": "OpenAI", "channel_id": "UCXZCJLdBC09xxGZ6gcdrc6A", "region": "US", "topics": ["ai"]},
    {"name": "Anthropic", "handle": "anthropic-ai", "channel_id": "UCrDwWp7EBBv4NwvScIpBDOA", "region": "US", "topics": ["ai"]},
    {"name": "NVIDIA", "handle": "nvidia", "channel_id": "UCHuiy8bXnmK5nisYHUd1J5g", "region": "US", "topics": ["ai", "chips"]},
    {"name": "Tesla", "handle": "Tesla", "channel_id": "UC5WjFrtBdufl6CZojX3D8dQ", "region": "US", "topics": ["mobility", "energy"]},
    {"name": "Bloomberg Tech", "handle": "BloombergTech", "channel_id": "UCrM7B7SL_g1edFOnmj-SDKg", "region": "US", "topics": ["markets", "tech"]},
    {"name": "CNBC", "handle": "CNBC", "channel_id": "UCvJJ_dzjViJCoLf5uKUTwoA", "region": "US", "topics": ["markets", "business"]},
    {"name": "Lex Fridman Podcast", "handle": "lexfridman", "channel_id": "UCSHZKyawb77ixDdsGog4iWA", "region": "US", "topics": ["interview", "ai"]},
    {"name": "Dwarkesh Patel", "handle": "DwarkeshPatel", "channel_id": "UCXl4i9dYBrFOabk0xGmbkRA", "region": "US", "topics": ["interview", "ai"]},
    {"name": "TED", "handle": "TED", "channel_id": "UCAuUUnT6oDeKwE6v1NGQxug", "region": "US", "topics": ["talk", "ideas"]},
    {"name": "Google DeepMind", "handle": "GoogleDeepMind", "channel_id": "UCP7jMXSY2xbc3KCAE0MHQ-A", "region": "UK", "topics": ["ai", "research"]},
    {"name": "Microsoft", "handle": "Microsoft", "channel_id": "UCFtEEv80fQVKkD4h1PF-Xqw", "region": "US", "topics": ["bigtech", "ai"]},
    {"name": "Stripe", "handle": "stripe", "channel_id": "UCM1guA1E-RHLO2OyfQPOkEQ", "region": "US", "topics": ["fintech"]},
    {"name": "TechCrunch", "handle": "TechCrunch", "channel_id": "UCCjyq_K1Xwfg8Lndy7lKMpA", "region": "US", "topics": ["startups"]},
    {"name": "The Verge", "handle": "TheVerge", "channel_id": "UCddiUEpeqJcYeBxX1IVBKvQ", "region": "US", "topics": ["tech"]},
    {"name": "WIRED", "handle": "WIRED", "channel_id": "UCftwRNsjfRo08xYE31tkiyw", "region": "US", "topics": ["tech", "culture"]},
    {"name": "MIT Technology Review", "handle": "technologyreview", "channel_id": "UCgy4Mf_tlZGqesYNqPNxjPw", "region": "US", "topics": ["tech", "research"]},
    {"name": "Harvard Business Review", "handle": "HarvardBusinessReview", "channel_id": "UCWo4IA01TXzBeGJJKWHOG9g", "region": "US", "topics": ["business", "leadership"]},
    {"name": "McKinsey & Company", "handle": "McKinsey", "channel_id": "UCQMqUlg362Hhar_iCZ9tcjQ", "region": "US", "topics": ["business", "consulting"]},
    {"name": "Goldman Sachs", "handle": "GoldmanSachs", "channel_id": "UCyz6-taovlaOkPsPtK4KNEg", "region": "US", "topics": ["markets", "finance"]},
    {"name": "Lenny's Podcast", "handle": "LennysPodcast", "channel_id": "UC6t1O76G0jYXOAoYCm153dA", "region": "US", "topics": ["interview", "product"]},
    {"name": "20VC", "handle": "20VC", "channel_id": "UCf0PBRjhf0rF8fWBIxTuoWA", "region": "UK", "topics": ["interview", "vc"]},
    {"name": "The All-In Podcast", "handle": "TheAllInPodcast", "channel_id": "UCyqPyEUPlHeAPMdOrKPArgw", "region": "US", "topics": ["markets", "tech"]},
    {"name": "No Priors", "handle": "NoPriorsPodcast", "channel_id": "UCSI7h9hydQ40K5MJHnCrQvw", "region": "US", "topics": ["interview", "ai"]},
    {"name": "Figma", "handle": "figma", "channel_id": "UCQsVmhSa4X-G3lHlUtejzLA", "region": "US", "topics": ["design", "product"]},
    {"name": "Notion", "handle": "Notion", "channel_id": "UCoSvlWS5XcwaSzIcbuJ-Ysg", "region": "US", "topics": ["product", "ai"]},
    {"name": "Shopify", "handle": "Shopify", "channel_id": "UCIv38OrggTu3vNkCAo96-CQ", "region": "CA", "topics": ["commerce"]},
    {"name": "Samsung", "handle": "Samsung", "channel_id": "UCWwgaK7x0_FR1goeSRazfsQ", "region": "KR", "topics": ["bigtech", "hardware"]},
    {"name": "Business Insider", "handle": "businessinsider", "channel_id": "UCcyq283he07B7_KUX07mmtA", "region": "US", "topics": ["business"]},
    {"name": "Forbes", "handle": "Forbes", "channel_id": "UCmh7afBz-uWwOSSNTqUBAhg", "region": "US", "topics": ["business"]},
    {"name": "First Round Capital", "handle": "FirstRoundCapital", "channel_id": "UC_oji6l_-xwhmZqCxRGuAXw", "region": "US", "topics": ["vc", "startups"]},
    {"name": "Lightspeed", "handle": "lightspeedvp", "channel_id": "UCwBTFE_6Bsb_EtmXlW2aTlg", "region": "US", "topics": ["vc"]},
    {"name": "Ai2", "handle": "allenai", "channel_id": "UCEqgmyWChwvt6MFGGlmUQCQ", "region": "US", "topics": ["research", "ai"]},
    {"name": "The Information", "handle": "theinformation", "channel_id": "UCoKqUtcUtf8QPb0GWxe5e7Q", "region": "US", "topics": ["tech"]},
    {"name": "삼프로TV", "handle": "3protv", "channel_id": "UChlv4GSd7OQl3js-jkLOnFA", "region": "KR", "topics": ["markets", "economy"]},
    {"name": "슈카월드", "handle": "syukaworld", "channel_id": "UCsJ6RuBiTVWRX156FVbeaGg", "region": "KR", "topics": ["economy", "business"]},
]

# 영화·미술·건축·음악·문학 채널
CULTURE_ART: list[dict[str, Any]] = [
    {"name": "Criterion Collection", "handle": "CriterionCollection", "channel_id": "UCAP57cF-FSjJKzzXg7ntPlQ", "region": "US", "topics": ["film"]},
    {"name": "A24", "handle": "A24", "channel_id": "UCuPivVjnfNo4mb3Oog_frZg", "region": "US", "topics": ["film"]},
    {"name": "MUBI", "handle": "MUBI", "channel_id": "UCb6-VM5UQ4Czj_d3m9EPGfg", "region": "UK", "topics": ["film"]},
    {"name": "BAFTA", "handle": "BAFTA", "channel_id": "UCtggghgcffr7-OSjiRXRM3Q", "region": "UK", "topics": ["film", "interview"]},
    {"name": "Oscars (Academy)", "handle": "Oscars", "channel_id": "UCb-vZWBeWA5Q2818JmmJiqQ", "region": "US", "topics": ["film"]},
    {"name": "Vanity Fair", "handle": "VanityFair", "channel_id": "UCIsbLox_y9dCIMLd8tdC6qg", "region": "US", "topics": ["culture", "interview"]},
    {"name": "Vogue", "handle": "Vogue", "channel_id": "UCRXiA3h1no_PFkb1JCP0yMA", "region": "US", "topics": ["fashion", "culture"]},
    {"name": "Architectural Digest", "handle": "archdigest", "channel_id": "UC0k238zFx-Z8xFH0sxCrPJg", "region": "US", "topics": ["architecture", "design"]},
    {"name": "Tate", "handle": "tate", "channel_id": "UC2isDei-lrNSrgGYE4Np3PA", "region": "UK", "topics": ["art"]},
    {"name": "NOWNESS", "handle": "NOWNESS", "channel_id": "UCpYHEAhSUx1hBn2SkvXvTrg", "region": "UK", "topics": ["art", "design", "film"]},
    {"name": "NPR Music (Tiny Desk)", "handle": "nprmusic", "channel_id": "UC4eYXhJI4-7wSWc8UNRwD4A", "region": "US", "topics": ["music"]},
    {"name": "MoMA", "handle": "TheMuseumofModernArt", "channel_id": "UC9CswYtb5rL31CHwyVoyJvQ", "region": "US", "topics": ["art"]},
    {"name": "The Met", "handle": "metmuseum", "channel_id": "UCDlz9C2bhSW6dcVn_PO5mYw", "region": "US", "topics": ["art"]},
    {"name": "Guggenheim", "handle": "guggenheim", "channel_id": "UChrvkZPNMeC6nwMzoD6Gj6w", "region": "US", "topics": ["art"]},
    {"name": "Netflix", "handle": "netflix", "channel_id": "UCWOA1ZGywLbqmigxE4Qlvuw", "region": "US", "topics": ["film"]},
    {"name": "Letterboxd", "handle": "LetterboxdHQ", "channel_id": "UClkMwShoqUJtuXEEhP8bH7w", "region": "US", "topics": ["film"]},
    {"name": "IndieWire", "handle": "IndieWire", "channel_id": "UCtHwCi9Em8nWcpyF4z3aTNw", "region": "US", "topics": ["film"]},
    {"name": "Berlinale", "handle": "Berlinale", "channel_id": "UCTi2mbvlXh0jPEXLXztQE8Q", "region": "DE", "topics": ["film"]},
    {"name": "the Design Museum", "handle": "designmuseum", "channel_id": "UCDju8ZN6ve6MLWe5jZssezQ", "region": "UK", "topics": ["design"]},
    {"name": "Dazed", "handle": "Dazed", "channel_id": "UCJATm9C8Xp8gMBKDIKPnvog", "region": "UK", "topics": ["fashion", "culture"]},
    {"name": "Pitchfork", "handle": "Pitchfork", "channel_id": "UC7kI8WjpCfFoMSNDuRh_4lA", "region": "US", "topics": ["music"]},
    {"name": "KEXP", "handle": "kexp", "channel_id": "UC3I2GFN_F8WudD_2jUZbojA", "region": "US", "topics": ["music"]},
    {"name": "COLORSxSTUDIOS", "handle": "COLORS", "channel_id": "UCTiOxjxmB4RRdbGinK43LrA", "region": "DE", "topics": ["music"]},
    {"name": "Boiler Room", "handle": "boilerroom", "channel_id": "UCGBpxWJr9FNOcFYA5GkKrMg", "region": "UK", "topics": ["music"]},
    {"name": "Art21", "handle": "art21org", "channel_id": "UC6Z_Gbfo7xwSMs6Ahkv-m3Q", "region": "US", "topics": ["art"]},
    {"name": "SFMOMA", "handle": "SFMOMA", "channel_id": "UC-T9CjFxdi-mQt-5gM4404w", "region": "US", "topics": ["art"]},
    {"name": "Centre Pompidou", "handle": "CentrePompidou", "channel_id": "UCMmB6sRDf_aka92CTX--Trw", "region": "FR", "topics": ["art"]},
    {"name": "LACMA", "handle": "LACMA", "channel_id": "UCBrtMtJE5tqHLpCCqoPw-lg", "region": "US", "topics": ["art"]},
    {"name": "Fondation Louis Vuitton", "handle": "FondationLouisVuitton", "channel_id": "UCRrzi1CflCpPMfBHU45NRog", "region": "FR", "topics": ["art"]},
    {"name": "Wallpaper*", "handle": "wallpapermag", "channel_id": "UCFyK2Fi66OPCIHiXfWjl_ng", "region": "UK", "topics": ["design", "architecture"]},
    {"name": "The National Gallery", "handle": "NationalGallery", "channel_id": "UCrPOgNsUldOtQsTf9Kjlm_A", "region": "UK", "topics": ["art"]},
    {"name": "The New Yorker", "handle": "NewYorker", "channel_id": "UCsD-Qms-AkXDrsU962OicLw", "region": "US", "topics": ["literature", "culture"]},
    {"name": "The Atlantic", "handle": "TheAtlantic", "channel_id": "UCK0z0_5uL7mb9IjntOKi5XQ", "region": "US", "topics": ["culture", "ideas"]},
    {"name": "ARTE", "handle": "arte", "channel_id": "UCwI-JbGNsojunnHbFAc0M4Q", "region": "EU", "topics": ["culture", "documentary"]},
    {"name": "Seoul Arts Center", "handle": "SeoulArtsCenter", "channel_id": "UCUn8h6aG6rCM1zvXKIuNpVQ", "region": "KR", "topics": ["music", "art"]},
]

# ------------------------------------------------------------------
# 코미디 소스: '배경 설명 없이 3~5초에 터지는' 짧은 클립 중심
#
# 조회수·업로드 경과일만 보면 SNL 콩트나 긴 토크쇼 '썰'이 늘 이깁니다.
# 그래서 코미디 채널은 tier로 순위를 나눕니다(2026-12-08, 실제 RSS 최신 업로드 확인).
#   tier 1 = 크라우드워크·관객 극딜, 황당한 거리 인터뷰, 리액션, 생방 사고, 15~30초 바이럴 클립
#   tier 2 = 스탠드업 클립·토크쇼 바이럴 비트(짧은 클립이 섞여 있음)
#   tier 3 = SNL식 콩트·긴 설명형 토크쇼/팟캐스트(후순위: 길고 배경 설명이 필요)
# format은 채널 성격 힌트(discovery.comedy_format과 같은 이름)입니다.
COMEDY_FUNNY: list[dict[str, Any]] = [
    # --- tier 1 -------------------------------------------------------
    {"name": "Comedy Central Stand-Up", "handle": "standup", "channel_id": "UCtw7q4SyOeoCwM1i_3x8lDg", "region": "US", "topics": ["comedy", "standup", "crowdwork"], "tier": 1, "format": "crowd_work"},
    {"name": "Comedy Central UK", "handle": "ComedyCentralUK", "channel_id": "UCsv4YOF2RBYh0NQ1vuHQ-hg", "region": "UK", "topics": ["comedy", "crowdwork"], "tier": 1, "format": "crowd_work"},
    {"name": "Jimmy Carr", "handle": "JimmyCarr", "channel_id": "UCf9BO33b-MnIxB5y0azrxmg", "region": "UK", "topics": ["comedy", "crowdwork", "heckler"], "tier": 1, "format": "crowd_work"},
    {"name": "Team Coco (Conan O'Brien)", "handle": "TeamCoco", "channel_id": "UCi7GJNg51C3jgmYTUwqoUXA", "region": "US", "topics": ["comedy", "reaction"], "tier": 2, "format": "reaction"},
    {"name": "Jimmy Kimmel Live", "handle": "JimmyKimmelLive", "channel_id": "UCa6vGFO9ty8v5KZJXQxdhaw", "region": "US", "topics": ["comedy", "street"], "tier": 2, "format": "street"},
    {"name": "Billy on the Street", "handle": "billyonthestreettv", "channel_id": "UCc81WI54KgJoei06f_3mWgQ", "region": "US", "topics": ["comedy", "street"], "tier": 1, "format": "street"},
    {"name": "America's Funniest Home Videos", "handle": "afv", "channel_id": "UC_zEzzq54Rm0iy7lmmZbCIg", "region": "US", "topics": ["comedy", "viral"], "tier": 1, "format": "viral"},
    {"name": "FailArmy", "handle": "FailArmy", "channel_id": "UCPDis9pjXuqyI7RYLJ-TTSA", "region": "US", "topics": ["comedy", "viral", "fail"], "tier": 1, "format": "live_fail"},
    {"name": "Don't Tell Comedy", "handle": "DontTellComedy", "channel_id": "UC7MgijK9WL_EqCo1juUERwg", "region": "US", "topics": ["comedy", "standup", "crowdwork"], "tier": 1, "format": "crowd_work"},

    # --- tier 2 -------------------------------------------------------
    {"name": "Conan O'Brien", "handle": "ConanOBrien", "channel_id": "UCo3nWXH_6vVJ5-xbF3bKb3Q", "region": "US", "topics": ["comedy", "reaction"], "tier": 2, "format": "reaction"},
    {"name": "The Tonight Show Starring Jimmy Fallon", "handle": "FallonTonight", "channel_id": "UC8-Th83bH_thdKZDJCrn88g", "region": "US", "topics": ["comedy", "talkshow"], "tier": 2, "format": "clip"},
    {"name": "First We Feast (Hot Ones)", "handle": "FirstWeFeast", "channel_id": "UCPD_bxCRGpmmeQcbe2kpPaA", "region": "US", "topics": ["comedy", "reaction"], "tier": 2, "format": "reaction"},
    {"name": "Netflix Is A Joke", "handle": "NetflixIsAJoke", "channel_id": "UCObk_g1hQBy0RKKriVX_zOQ", "region": "US", "topics": ["comedy", "viral"], "tier": 1, "format": "viral"},
    {"name": "Dry Bar Comedy", "handle": "DryBarComedy", "channel_id": "UCvlVuntLjdURVD3b3Hx7kxw", "region": "US", "topics": ["comedy", "standup"], "tier": 2, "format": "standup"},
    {"name": "Comedy Central", "handle": "ComedyCentral", "channel_id": "UCUsN5ZwHx2kILm84-jPDeXw", "region": "US", "topics": ["comedy", "clip"], "tier": 2, "format": "clip"},
    {"name": "Comedy Dynamics", "handle": "ComedyDynamics", "channel_id": "UCDUhp92NhqVc0K3jSmWhgvA", "region": "US", "topics": ["comedy", "standup"], "tier": 2, "format": "standup"},
    {"name": "Laugh Factory", "handle": "laughfactorycomedy", "channel_id": "UCM6JGIS8Jb81Pfxb8uyiKzA", "region": "US", "topics": ["comedy", "standup"], "tier": 2, "format": "standup"},
    {"name": "Mark Normand", "handle": "MarkNormand", "channel_id": "UCGmMFJB36GBXTgaLtfGd6Jg", "region": "US", "topics": ["comedy", "standup"], "tier": 2, "format": "standup"},
    {"name": "Sam Morril", "handle": "SamMorril", "channel_id": "UCTrOYaMDI7QiPnRzwWdYK6Q", "region": "US", "topics": ["comedy", "standup"], "tier": 2, "format": "standup"},
    {"name": "Ricky Gervais", "handle": "RickyGervais", "channel_id": "UCry7B7DGVgUIa6k4Tis_DJQ", "region": "UK", "topics": ["comedy", "standup"], "tier": 2, "format": "clip"},
    {"name": "Gianmarco Soresi", "handle": "GianmarcoSoresi", "channel_id": "UCCYWagpWEequTwx61dYGT0w", "region": "US", "topics": ["comedy", "standup", "crowdwork"], "tier": 2, "format": "crowd_work"},
    {"name": "Shane Gillis", "handle": "shanegilliscomedy", "channel_id": "UCeC47u7njmfFgwkN8zKdL-Q", "region": "US", "topics": ["comedy", "standup"], "tier": 2, "format": "standup"},
    {"name": "Matt Rife", "handle": "MattRifeComedy", "channel_id": "UC2mKA8JTOCeodl9bEK7w42Q", "region": "US", "topics": ["comedy", "crowdwork"], "tier": 2, "format": "crowd_work"},
    {"name": "Channel 5 (Andrew Callaghan)", "handle": "Channel5", "channel_id": "UC-AQKm7HUNMmxjdS371MSwg", "region": "US", "topics": ["comedy", "street"], "tier": 2, "format": "street"},

    # --- tier 3: 콩트·긴 설명형 토크쇼 (후순위) -------------------------
    {"name": "Saturday Night Live", "handle": "SaturdayNightLive", "channel_id": "UCqFzWxSCi39LnW1JKFR3efg", "region": "US", "topics": ["comedy", "sketch"], "tier": 3, "format": "sketch"},
    {"name": "The Daily Show", "handle": "TheDailyShow", "channel_id": "UCwWhs_6x42TyRM4Wstoq8HA", "region": "US", "topics": ["comedy", "satire"], "tier": 3, "format": "talk"},
    {"name": "Last Week Tonight (John Oliver)", "handle": "LastWeekTonight", "channel_id": "UC3XTzVzaHQEd30rQbuvCtTQ", "region": "US", "topics": ["comedy", "satire"], "tier": 3, "format": "talk"},
    {"name": "Late Night with Seth Meyers", "handle": "LateNightSeth", "channel_id": "UCVTyTA7-g9nopHeHbeuvpRA", "region": "US", "topics": ["comedy", "talkshow"], "tier": 3, "format": "talk"},
    {"name": "Kill Tony", "handle": "KillTony", "channel_id": "UCwzCMiicL-hBUzyjWiJaseg", "region": "US", "topics": ["comedy", "roast"], "tier": 3, "format": "long_form"},
    {"name": "Theo Von", "handle": "TheoVon", "channel_id": "UC5AQEUAwCh1sGDvkQtkDWUQ", "region": "US", "topics": ["comedy", "interview"], "tier": 3, "format": "long_form"},
    {"name": "Bert Kreischer", "handle": "bertkreischer", "channel_id": "UCz_sgiKcwX6V52KPn_B6PxQ", "region": "US", "topics": ["comedy", "podcast"], "tier": 3, "format": "long_form"},
    {"name": "Stavros Halkias", "handle": "StavvyBaby", "channel_id": "UC7bouvhSTd2RQwYOi7zq0hQ", "region": "US", "topics": ["comedy", "standup"], "tier": 3, "format": "long_form"},
]

COMEDY_TIER_LABELS: dict[int, str] = {
    1: "크라우드워크·거리 인터뷰·리액션·생방 사고·바이럴 클립",
    2: "스탠드업 클립·토크쇼 바이럴 비트",
    3: "콩트·긴 설명형 토크쇼(후순위)",
}

BUILTIN: dict[str, list[dict[str, Any]]] = {
    "business_tech": BUSINESS_TECH,
    "culture_art": CULTURE_ART,
    "comedy_funny": COMEDY_FUNNY,
}

# 키워드 동적 검색 기본 질의 (필요하면 discover_trending_clips의 queries=로 덮어쓴다)
DEFAULT_QUERIES: dict[str, list[str]] = {
    "business_tech": [
        "AI CEO interview",
        "startup founder interview AI",
        "NVIDIA Jensen Huang keynote",
    ],
    "culture_art": [
        "director interview film",
        "artist interview studio",
        "architect interview design",
    ],
    # 코미디: 배경 설명 없이 바로 터지는 짧은 클립을 찾는 질의
    "comedy_funny": [
        "crowd work heckler stand up",
        "street interview funny",
        "caught on live tv fail",
        "try not to laugh stand up",
    ],
}


def _read_user_sources() -> list[dict[str, Any]]:
    path = config.sources_file()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if isinstance(data, dict):
        data = data.get("channels", [])
    return [c for c in data if isinstance(c, dict)]


def _write_user_sources(channels: list[dict[str, Any]]) -> None:
    path = config.sources_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"channels": channels}, ensure_ascii=False, indent=2), encoding="utf-8")


def all_channels(domain: str = "all") -> list[dict[str, Any]]:
    """기본 + 사용자 추가 채널을 합쳐 반환."""
    domains = DOMAINS if domain in ("all", None, "") else (domain,)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    default_domain = "business_tech" if domain in ("all", None, "") else domain
    for d in domains:
        for ch in BUILTIN[d]:
            item = dict(ch, domain=d)
            key = item.get("channel_id") or item.get("handle")
            if key and key not in seen:
                seen.add(key)
                out.append(item)
    for ch in _read_user_sources():
        d = ch.get("domain") or default_domain
        if d not in domains:
            continue
        item = dict(ch, domain=d, custom=True)
        key = item.get("channel_id") or item.get("handle")
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def add_channel(identifier: str, domain: str = "business_tech", name: str | None = None) -> dict[str, Any]:
    """채널 URL·@handle·UC ID를 받아 사용자 목록에 추가."""
    if domain not in DOMAINS:
        raise ValueError(f"domain은 {DOMAINS} 중 하나여야 합니다.")
    channel_id, handle = parse_channel_identifier(identifier)
    if channel_id is None:
        channel_id = resolve_channel_id(handle or identifier)
    if not channel_id:
        raise ValueError(f"채널을 찾지 못했습니다: {identifier}")
    entry = {"name": name or handle or channel_id, "handle": handle, "channel_id": channel_id, "domain": domain}
    current = _read_user_sources()
    current = [c for c in current if c.get("channel_id") != channel_id]
    current.append(entry)
    _write_user_sources(current)
    return entry


def parse_channel_identifier(identifier: str) -> tuple[str | None, str | None]:
    """채널 URL/@handle/UC ID를 (channel_id, handle)로 분해."""
    text = (identifier or "").strip()
    m = re.search(r"(UC[\w-]{22})", text)
    channel_id = m.group(1) if m else None
    handle = None
    m = re.search(r"@([\w.\-]+)", text)
    if m:
        handle = m.group(1)
    elif channel_id is None and re.fullmatch(r"[\w.\-]{2,60}", text):
        handle = text
    return channel_id, handle


def resolve_channel_id(handle: str) -> str | None:
    """@handle → channel_id (YouTube 채널 페이지에서 읽고 캐시)."""
    if not handle:
        return None
    cache_path = config.cache_dir() / "channel_ids.json"
    cache: dict[str, str] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    if handle.lower() in cache:
        return cache[handle.lower()]
    url = f"https://www.youtube.com/@{handle.lstrip('@')}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
        html = urllib.request.urlopen(req, timeout=config.HTTP_TIMEOUT).read().decode("utf-8", "ignore")
    except Exception:
        return None
    m = re.search(r'"externalId":"(UC[\w-]{22})"', html) or re.search(
        r'rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"', html
    )
    if not m:
        return None
    cache[handle.lower()] = m.group(1)
    try:
        cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    except Exception:
        pass
    return m.group(1)

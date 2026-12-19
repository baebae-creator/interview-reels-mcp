"""번들 폰트를 다시 만들 때 쓰는 스크립트.

Noto Sans KR static TTF는 Black/Bold/Medium 모두 name 테이블 family가
`Noto Sans KR Thin`으로 들어 있는 경우가 있다. 그러면 libass가 굵기를 구분하지 못하므로
패밀리 이름을 `InterviewReels Black` / `InterviewReels Bold`로 분리한다.

사용:
    python scripts/prepare_fonts.py /path/to/NotoSansKR-Black.ttf /path/to/NotoSansKR-Bold.ttf
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parents[1] / "src" / "interview_reels_mcp" / "assets" / "fonts"
TARGETS = [("Black", 900), ("Bold", 700)]


def rename(src: Path, family: str, weight: int, dst: Path) -> None:
    font = TTFont(str(src))
    name = font["name"]
    for nid in (1, 2, 3, 4, 6, 16, 17, 21, 22):
        try:
            name.removeNames(nameID=nid)
        except Exception:
            pass
    full = family
    values = {1: family, 2: "Regular", 3: f"{family};{weight};2026", 4: full,
              6: full.replace(" ", ""), 16: family, 17: "Regular"}
    for platform, encoding, lang in ((3, 1, 0x409), (1, 0, 0)):
        for nid, value in values.items():
            name.setName(value, nid, platform, encoding, lang)
    os2 = font["OS/2"]
    os2.usWeightClass = weight
    os2.fsSelection = (os2.fsSelection & ~0x40) | (0x20 if weight >= 700 else 0)
    font["head"].macStyle = 1 if weight >= 700 else 0
    font.save(str(dst))
    print(f"{src.name} → {dst.name} ({family}, {weight})")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 1
    for src, (style, weight) in zip(argv, TARGETS):
        rename(Path(src), f"InterviewReels {style}", weight, OUT / f"InterviewReels-{style}.ttf")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

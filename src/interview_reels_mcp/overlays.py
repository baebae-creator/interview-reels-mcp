"""PIL로 만드는 정적 오버레이(그라데이션·매거진 헤더·출처 라벨)와 ASS 자막."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config

DEFAULT_BRAND = "magazine"

# 라벨·포인트 컬러 프리셋. 마스트헤드 문구는 brand_label로, 색은 accent_color로 직접 덮어쓸 수 있다.
BRAND_PRESETS: dict[str, dict[str, str]] = {
    "magazine": {"label": "MAGAZINE", "accent": "#2B41FF"},   # 코발트 — 뉴스·비즈니스·테크
    "editorial": {"label": "EDITORIAL", "accent": "#E8402A"}, # 버밀리언 — 문화·예술·영화
    "comedy": {"label": "COMEDY", "accent": "#FFC53D"},       # 앰버 — 짧은 밈·리액션 클립
    "note": {"label": "NOTE", "accent": "#C6FF3D"},          # 라임 — 경제·시황
    "none": {"label": "", "accent": "#FFFFFF"},
}


# ------------------------------------------------------------- primitives


def _hex(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    c = (color or "#FFFFFF").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except Exception:
        r, g, b = 255, 255, 255
    return (r, g, b, alpha)


def gradient(
    w: int,
    h: int,
    top_alpha: int = 190,
    bottom_alpha: int = 240,
    bottom_start: float = 0.52,
) -> Image.Image:
    """상·하단이 어두워지는 세로 그라데이션 (가운데는 투명).

    top_alpha=0이면 위쪽을 전혀 어둡게 하지 않는다(자막만 얹는 풀블리드용).
    """
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    ys = np.arange(h) / max(1, h - 1)
    alpha = np.zeros(h, dtype=float)
    # 위: 0 → 0.34 지점까지 top_alpha → 0
    top_end = 0.34
    if top_alpha > 0:
        top = ys <= top_end
        alpha[top] = top_alpha * (1 - ys[top] / top_end) ** 1.25
    # 아래: bottom_start → 1.0 지점까지 0 → bottom_alpha
    bot_start = min(max(bottom_start, 0.0), 0.98)
    bot = ys >= bot_start
    alpha[bot] = bottom_alpha * ((ys[bot] - bot_start) / (1 - bot_start)) ** 1.35
    arr[:, :, 3] = np.clip(alpha, 0, 255).astype(np.uint8)[:, None]
    arr[:, :, 0:3] = 6  # 살짝 푸른기 도는 블랙
    return Image.alpha_composite(img, Image.fromarray(arr, "RGBA"))


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size=max(8, int(size)))


def _text_w(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, tracking: float = 0.0) -> float:
    if not text:
        return 0.0
    if tracking <= 0:
        return draw.textlength(text, font=font)
    return sum(draw.textlength(ch, font=font) for ch in text) + tracking * (len(text) - 1)


def _draw_tracked(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    tracking: float = 0.0,
) -> float:
    x, y = xy
    if tracking <= 0:
        draw.text((x, y), text, font=font, fill=fill)
        return x + draw.textlength(text, font=font)
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + tracking
    return x


def wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: float) -> list[str]:
    """공백 기준 줄바꿈, 한 단어가 넘치면 글자 단위로 자른다. `\\n`은 강제 줄바꿈."""
    lines: list[str] = []
    for para in str(text).replace("\\n", "\n").split("\n"):
        words = para.split(" ")
        cur = ""
        for word in words:
            trial = f"{cur} {word}".strip()
            if _text_w(draw, trial, font) <= max_width or not cur:
                if _text_w(draw, trial, font) <= max_width:
                    cur = trial
                    continue
                # 단어 하나가 폭을 넘는다 → 글자 단위로 쪼갠다
                piece = ""
                for ch in word:
                    if _text_w(draw, piece + ch, font) <= max_width:
                        piece += ch
                    else:
                        if cur:
                            lines.append(cur)
                            cur = ""
                        lines.append(piece)
                        piece = ch
                cur = piece
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    return lines or [""]


# ----------------------------------------------------------------- header


def header_overlay(
    w: int,
    h: int,
    headline: str,
    brand_label: str,
    accent: str,
    kicker: str | None = None,
    source_label: str | None = None,
    accent_rule: bool = True,
    top_scrim: bool = False,
) -> tuple[Image.Image, dict[str, Any]]:
    """상단 매거진 헤더 PNG. (image, layout_info)

    top_scrim=True면 헤더 그림 안에 위쪽이 어두워지는 그라데이션을 함께 깔아,
    이 헤더 한 장만 페이드아웃시키면 배경 어둡기까지 같이 사라진다(인트로 모드용).
    """
    if top_scrim:
        img = gradient(w, h, top_alpha=165, bottom_alpha=0)
    else:
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    margin = round(w * 0.078)
    top = round(h * 0.055)
    max_width = w - 2 * margin

    f_brand = _font(config.FONT_SUBTITLE, round(w * 0.0305))
    f_source = _font(config.FONT_SUBTITLE, round(w * 0.0225))
    f_kicker = _font(config.FONT_SUBTITLE, round(w * 0.0305))

    y = top
    info: dict[str, Any] = {"brand_label": brand_label, "accent": accent}

    if brand_label:
        square = round(w * 0.0165)
        draw.rectangle([margin, y + round(square * 0.42), margin + square, y + round(square * 1.42)], fill=_hex(accent))
        brand_x = margin + square + round(w * 0.016)
        _draw_tracked(draw, (brand_x, y), brand_label.upper(), f_brand, (255, 255, 255, 242), tracking=w * 0.0042)
        if source_label:
            sw = draw.textlength(source_label, font=f_source)
            draw.text((w - margin - sw, y + round(w * 0.006)), source_label, font=f_source, fill=(255, 255, 255, 165))
        y += round(w * 0.062)

    if kicker:
        lines = wrap(draw, kicker, f_kicker, max_width)[:2]
        for line in lines:
            draw.text((margin, y), line, font=f_kicker, fill=(255, 255, 255, 224))
            y += round(w * 0.042)
        y += round(w * 0.010)

    if not headline:
        return img, info

    # 헤드라인: 최대 3줄에 들어오는 가장 큰 크기를 고른다. 마지막 줄이 한 단어만 남으면 한 단계 줄인다.
    max_lines = 3
    size = round(w * 0.098)
    min_size = round(w * 0.052)
    chosen = None
    fallback = None
    while size >= min_size:
        font = _font(config.FONT_HEADLINE, size)
        lines = wrap(draw, headline, font, max_width)
        line_h = round(size * 1.26)
        fits = len(lines) <= max_lines and y + line_h * len(lines) <= h * 0.46
        if fits and fallback is None:
            fallback = (font, lines, line_h, size)
        widow = len(lines) > 1 and _text_w(draw, lines[-1], font) < max_width * 0.30
        if fits and not widow:
            chosen = (font, lines, line_h, size)
            break
        size -= 2
    if chosen is None:
        chosen = fallback
    if chosen is None:
        font = _font(config.FONT_HEADLINE, min_size)
        lines = wrap(draw, headline, font, max_width)
        chosen = (font, lines[:max_lines], round(min_size * 1.26), min_size)
    font, lines, line_h, size = chosen

    text_top = y + round(w * 0.012)
    # 부드러운 그림자 → 흰 글자
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    for i, line in enumerate(lines):
        draw_y = text_top + i * line_h
        sdraw.text((margin, draw_y + round(size * 0.055)), line, font=font, fill=(0, 0, 0, 190))
    shadow = shadow.filter(ImageFilter.GaussianBlur(round(size * 0.10)))
    img = Image.alpha_composite(img, shadow)
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((margin, text_top + i * line_h), line, font=font, fill=(255, 255, 255, 255))

    bottom = text_top + line_h * len(lines)
    if accent_rule:
        rule_w = round(w * 0.085)
        rule_h = max(4, round(w * 0.0055))
        draw.rectangle([margin, bottom + round(w * 0.028), margin + rule_w, bottom + round(w * 0.028) + rule_h], fill=_hex(accent))

    info.update(
        {
            "headline_size": size,
            "headline_line_count": len(lines),
            "headline_lines": lines,
            "header_bottom_px": bottom + round(w * 0.05),
        }
    )
    return img, info


# ------------------------------------------------------------ comedy titles

# 코미디 제목 규칙: 스포일러·설명조 없이 '코난 레전드 ㅋㅋ', '생방 대참사 ㅋㅋ'처럼
# 6~12자 1줄 밈/리액션. 넘으면 경고만 남기고 글씨를 줄여 화면에 넣는다.
COMEDY_TITLE_MAX_CHARS = 14
COMEDY_TITLE_BANNED = (
    "이유", "때문", "왜냐", "결국", "라고 말", "라고 했", "충격", "알고 보니",
    "정체", "무슨 일", "속내", "의미", "?",
)


def comedy_title_warnings(headline: str) -> list[str]:
    """코미디 제목이 코미디 규칙(1줄·밈·설명 없음)에 맞는지 경고 목록으로 돌려준다."""
    text = (headline or "").strip()
    if not text:
        return ["코미디 프리셋인데 제목이 비었습니다. '생방 대참사 ㅋㅋ' 같은 1줄 제목을 넣으세요."]
    out: list[str] = []
    flat = " ".join(text.split())
    if "\n" in text:
        out.append("코미디 제목은 1줄입니다(줄바꿈을 빼고 넣으세요).")
    if len(flat) > COMEDY_TITLE_MAX_CHARS:
        out.append(
            f"코미디 제목은 '코난 레전드 ㅋㅋ'처럼 6~12자 1줄 밈/리액션입니다(현재 {len(flat)}자)."
        )
    low = flat.lower()
    for banned in COMEDY_TITLE_BANNED:
        if banned in low:
            out.append(f"'{banned}' 같은 스포일러·설명조는 코미디 프리셋에서 쓰지 않습니다.")
            break
    if flat.endswith("…") or flat.endswith("..."):
        out.append("잘린 제목(…)은 쓰지 않습니다. 제목을 짧게 다시 쓰세요.")
    return out


# ------------------------------------------------------------- band frame

# 9:16 매거진 밴드 프레임: 검은 여백 위 마스트헤드 + 중단 1080x608 영상 밴드 + 밴드 안쪽 자막.
# 1080x1920 매거진 양식에서 실제 렌더로 검증한 좌표를 그대로 쓴다.
BAND_REF_W = 1080
BAND_REF_H = 1920
BAND_REF_TOP = 650        # 영상 밴드 시작 y
BAND_REF_HEIGHT = 608     # 16:9 원본이 그대로 들어가는 높이
BAND_REF_SUB_BOTTOM = 1244  # 자막 박스 하단(밴드 안쪽)


def band_geometry(
    w: int = BAND_REF_W,
    h: int = BAND_REF_H,
    band_top: int | None = None,
    band_height: int | None = None,
    sub_bottom: int | None = None,
) -> dict[str, int]:
    """1080x1920 기준 좌표를 캔버스 크기에 맞게 비율로 옮긴다."""
    sx = w / BAND_REF_W
    sy = h / BAND_REF_H
    top = round(BAND_REF_TOP * sy) if band_top is None else int(band_top)
    bh = round(BAND_REF_HEIGHT * sy) if band_height is None else int(band_height)
    sb = round(BAND_REF_SUB_BOTTOM * sy) if sub_bottom is None else int(sub_bottom)
    return {
        "w": w,
        "h": h,
        "margin": round(72 * sx),
        "masthead_y": round(318 * sy),
        "rule_gap": max(2, round(20 * sy)),
        "rule_width": max(1, round(2 * sx)),
        "kicker_y": round(400 * sy),
        "headline_y": round(512 * sy),
        "headline_gap": round(104 * sy),
        "band_top": top,
        "band_height": bh,
        "band_bottom": top + bh,
        "sub_bottom": sb,
        "credit_y": round(1340 * sy),
        "f_masthead": max(10, round(28 * sx)),
        "f_date": max(10, round(26 * sx)),
        "f_kicker": max(10, round(34 * sx)),
        "f_headline": max(20, round(86 * sx)),
        "f_headline_min": max(16, round(58 * sx)),
        # 코미디 1줄 제목은 더 크게 뽑혀야 화면에서 툭 던지는 맛이 난다
        "f_headline_comedy": max(24, round(112 * sx)),
        "f_sub": max(14, round(52 * sx)),
        "f_sub_min": max(12, round(34 * sx)),
        "f_credit": max(10, round(25 * sx)),
    }


def _draw_tracked_ls(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    tracking: float = 0.0,
) -> float:
    """baseline(anchor='ls') 기준 자간 벌린 텍스트."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill, anchor="ls")
        x += draw.textlength(ch, font=font) + tracking
    return x


def band_background(frame: Image.Image, geo: dict[str, int], *, blur: int = 48, dim_alpha: int = 197) -> Image.Image:
    """영상 프레임을 크게 흐리고 어둡게 깐 매거진 배경."""
    w, h = geo["w"], geo["h"]
    src = frame.convert("RGB")
    scale = max(w / max(1, src.width), h / max(1, src.height))
    src = src.resize((max(w, int(src.width * scale)), max(h, int(src.height * scale))), Image.LANCZOS)
    left = (src.width - w) // 2
    top = (src.height - h) // 2
    blurred = src.crop((left, top, left + w, top + h)).filter(ImageFilter.GaussianBlur(blur))
    arr = np.asarray(blurred, dtype=np.float32)
    a = dim_alpha / 255.0
    arr = arr * (1 - a) + np.array([8.0, 9.0, 12.0], dtype=np.float32) * a

    # 위·아래를 한 번 더 눌러 텍스트가 얹힐 여백을 만든다.
    ys = np.arange(h, dtype=np.float32)
    extra = np.zeros(h, dtype=np.float32)
    bt, bb = geo["band_top"], geo["band_bottom"]
    top_mask = ys < bt
    if bt > 0:
        extra[top_mask] = 60 * (1 - ys[top_mask] / bt) ** 0.8
    bottom_mask = ys > bb
    if h > bb:
        extra[bottom_mask] = 55 * ((ys[bottom_mask] - bb) / (h - bb)) ** 0.8
    arr = np.clip(arr - extra[:, None, None], 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def _fit_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font_path: Path,
    max_width: float,
    max_lines: int,
    start_size: int,
    min_size: int,
) -> tuple[ImageFont.FreeTypeFont, list[str], int]:
    """max_lines 안에 들어오는 가장 큰 폰트 크기를 고른다(마지막 줄 외톨이 단어는 한 단계 줄임)."""
    size = start_size
    fallback: tuple[ImageFont.FreeTypeFont, list[str], int] | None = None
    while size >= min_size:
        font = _font(font_path, size)
        lines = wrap(draw, text, font, max_width)
        if len(lines) <= max_lines:
            if fallback is None:
                fallback = (font, lines, size)
            widow = len(lines) > 1 and _text_w(draw, lines[-1], font) < max_width * 0.28
            if not widow:
                return font, lines, size
        size -= 2
    if fallback is not None:
        return fallback
    font = _font(font_path, min_size)
    lines = wrap(draw, text, font, max_width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip() + "…"
    return font, lines, min_size


def _fit_comedy_title(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: float,
    geo: dict[str, int],
) -> tuple[ImageFont.FreeTypeFont, list[str], int]:
    """코미디 제목: 1줄 고정.

    '코난 레전드 ㅋㅋ'처럼 짧은 제목은 큰 글씨로 한 줄에 꽉 차게, 길어지면 글씨를 줄여
    끝까지 한 줄에 넣는다. 아무리 줄여도 1줄이 안 되면 그때만 2줄로 떨어뜨린다(…로 자르지 않음).
    """
    clean = text.strip().replace("\n", " ")
    size = geo["f_headline_comedy"]
    min_size = geo["f_headline_min"]
    while size >= min_size:
        font = _font(config.FONT_HEADLINE, size)
        if len(wrap(draw, clean, font, max_width)) <= 1:
            return font, [clean], size
        size -= 2
    return _fit_lines(
        draw, clean, config.FONT_HEADLINE, max_width, 2, geo["f_headline"], min_size,
    )


def band_header(
    geo: dict[str, int],
    brand_label: str,
    date_label: str,
    kicker: str | None,
    headline: str,
    accent: str,
    comedy: bool = False,
) -> tuple[Image.Image, dict[str, Any]]:
    """상단 여백 마스트헤드: 브랜드 + 날짜 + 얇은 선 + 서브라벨 + 굵은 제목.

    코미디(`comedy=True`)는 매거진과 같은 마스트헤드를 쓰되 제목을 **1줄 밈/리액션**으로
    크게 넣는다(2줄 설명형 제목 금지).
    """
    w, h = geo["w"], geo["h"]
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    margin = geo["margin"]
    max_width = w - 2 * margin
    info: dict[str, Any] = {"brand_label": brand_label, "accent": accent, "date_label": date_label}

    # 마스트헤드 + 날짜 + 얇은 선
    y = geo["masthead_y"]
    if brand_label:
        _draw_tracked_ls(
            draw, (margin, y), brand_label.upper(),
            _font(config.FONT_SUBTITLE, geo["f_masthead"]),
            (255, 255, 255, 240), tracking=round(7.5 * w / BAND_REF_W, 2),
        )
    if date_label:
        draw.text(
            (w - margin, y), date_label,
            font=_font(config.FONT_SUBTITLE, geo["f_date"]),
            fill=(255, 255, 255, 175), anchor="rs",
        )
    rule_y = y + geo["rule_gap"]
    draw.line([(margin, rule_y), (w - margin, rule_y)],
              fill=(255, 255, 255, 95), width=geo["rule_width"])

    # 서브라벨(인물·직함)
    if kicker:
        f_kicker = _font(config.FONT_SUBTITLE, geo["f_kicker"])
        label = kicker.strip().replace("\n", " ")
        while _text_w(draw, label, f_kicker) > max_width and len(label) > 4:
            label = label[:-2]
        if label != kicker.strip().replace("\n", " "):
            label = label.rstrip(" ·,") + "…"
            info["kicker_truncated"] = True
        draw.text((margin, geo["kicker_y"]), label, font=f_kicker, fill=(255, 255, 255, 238), anchor="ls")
        info["kicker"] = label

    # 굵은 흰 제목(최대 2줄 / 코미디는 1줄)
    if headline:
        if comedy:
            font, lines, size = _fit_comedy_title(draw, headline, max_width, geo)
        else:
            font, lines, size = _fit_lines(
                draw, headline, config.FONT_HEADLINE, max_width, 2,
                geo["f_headline"], geo["f_headline_min"],
            )
        gap = geo["headline_gap"] if size >= geo["f_headline"] * 0.9 else round(size * 1.21)
        text_top = geo["headline_y"]
        shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shadow)
        for i, line in enumerate(lines):
            sdraw.text((margin, text_top + i * gap + round(size * 0.08)), line,
                       font=font, fill=(0, 0, 0, 170), anchor="ls")
        shadow = shadow.filter(ImageFilter.GaussianBlur(max(2, round(size * 0.14))))
        img = Image.alpha_composite(img, shadow)
        draw = ImageDraw.Draw(img)
        for i, line in enumerate(lines):
            draw.text((margin, text_top + i * gap), line, font=font, fill=(255, 255, 255, 255), anchor="ls")
        info.update({"headline_size": size, "headline_lines": lines, "headline_line_count": len(lines)})
        if comedy:
            info["comedy"] = True
            info["title_rule"] = "1줄 밈/리액션(스포일러·설명조 금지)"

    # 영상 밴드 상·하단 헤어라인
    draw.line([(0, geo["band_top"]), (w, geo["band_top"])],
              fill=(255, 255, 255, 50), width=geo["rule_width"])
    draw.line([(0, geo["band_bottom"]), (w, geo["band_bottom"])],
              fill=(255, 255, 255, 50), width=geo["rule_width"])
    return img, info


def band_subtitle_cue(
    geo: dict[str, int],
    text: str,
    max_lines: int = 3,
) -> tuple[Image.Image, int]:
    """밴드 안쪽 하단에 붙는 둥근 자막 박스 한 장.

    반환값은 (잘라낸 PNG, 화면에서의 top y). 1080x1920 전체 캔버스를 매 큐마다
    입력하지 않도록 박스 높이만큼만 잘라 ffmpeg 오버레이 비용을 줄인다.
    """
    w = geo["w"]
    cx = w // 2
    size = geo["f_sub"]
    min_size = geo["f_sub_min"]
    measure = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    pad_x = round(size * 0.846)
    max_width = w - 2 * geo["margin"] - 2 * pad_x
    font = _font(config.FONT_SUBTITLE, size)
    lines = wrap(measure, text, font, max_width)
    while len(lines) > max_lines and size - 2 >= min_size:
        size -= 2
        pad_x = round(size * 0.846)
        max_width = w - 2 * geo["margin"] - 2 * pad_x
        font = _font(config.FONT_SUBTITLE, size)
        lines = wrap(measure, text, font, max_width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip() + "…"

    pad_y = round(size * 0.5)
    line_h = round(size * 1.346)
    box_w = int(max(_text_w(measure, line, font) for line in lines)) + pad_x * 2
    box_w = min(box_w, w - 2 * geo["margin"])
    box_h = line_h * len(lines) + pad_y * 2 - round(size * 0.23)
    box_top = geo["sub_bottom"] - box_h

    canvas = Image.new("RGBA", (w, box_h + 12), (0, 0, 0, 0))
    box = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    ImageDraw.Draw(box).rounded_rectangle(
        [0, 0, box_w - 1, box_h - 1], radius=max(8, round(size * 0.385)), fill=(10, 10, 12, 175)
    )
    canvas.alpha_composite(box, (cx - box_w // 2, 6))
    draw = ImageDraw.Draw(canvas)
    y = 6 + pad_y + round(size * 0.85)
    for line in lines:
        draw.text((cx, y), line, font=font, fill=(255, 255, 255, 255), anchor="ms",
                  stroke_width=max(2, round(size * 0.058)), stroke_fill=(0, 0, 0, 95))
        y += line_h
    return canvas, box_top - 6


def band_credit(geo: dict[str, int], text: str) -> Image.Image:
    """영상 밴드 아래 우측 작은 출처 크레딧."""
    img = Image.new("RGBA", (geo["w"], geo["h"]), (0, 0, 0, 0))
    if text:
        ImageDraw.Draw(img).text(
            (geo["w"] - geo["margin"], geo["credit_y"]), text,
            font=_font(config.FONT_SUBTITLE, geo["f_credit"]),
            fill=(255, 255, 255, 170), anchor="rs",
        )
    return img


# --------------------------------------------------------------- subtitles


def _ass_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec - h * 3600 - m * 60
    return f"{h}:{m:02d}:{s:04.2f}"


def _ass_escape(text: str) -> str:
    t = str(text).replace("\\", "＼").replace("{", "｛").replace("}", "｝")
    t = re.sub(r"\s*\n\s*", r"\\N", t.strip())
    return t


def build_ass(
    cues: list[dict[str, Any]],
    w: int,
    h: int,
    style: str = "box",
    font_size: int | None = None,
    margin_v: int | None = None,
    max_lines: int = 2,
) -> str:
    """한국어 자막을 번인할 ASS 파일 내용."""
    base_size = font_size or round(w * 0.060)
    side = round(w * 0.083)
    # 하단 여백: 인스타 릴스/피드의 하단 UI(프로필·캡션·오디오·버튼)에 자막이 가리지 않도록
    # 바닥에서 화면 높이의 28%만큼 띄운다(1080x1920에서 자막 밑단 y≈1382).
    margin_v = margin_v if margin_v is not None else round(h * 0.28)

    # 줄바꿈 미리 계산 (ASS는 폭 계산이 애매해서 직접 넣는다)
    measure_img = Image.new("RGBA", (10, 10))
    mdraw = ImageDraw.Draw(measure_img)
    max_width = w - 2 * side
    box = style == "box"
    lines_all: list[list[str]] = []
    size = base_size
    while size >= round(w * 0.036):
        font = _font(config.FONT_SUBTITLE, size)
        ok = all(len(wrap(mdraw, c["text"], font, max_width)) <= max_lines for c in cues)
        if ok:
            break
        size -= 2
    font = _font(config.FONT_SUBTITLE, size)
    for c in cues:
        lines_all.append(wrap(mdraw, c["text"], font, max_width)[:max_lines])

    # box: 반투명 검정 박스 / outline: 얇은 검정 외곽선 + 부드러운 그림자(박스 없음)
    back_alpha = "66" if box else "96"
    outline_alpha = "66" if box else "8C"
    border = round(size * 0.30) if box else max(3, round(size * 0.055))
    shadow = 0 if box else max(3, round(size * 0.060))
    style_line = (
        f"Style: Reel,{config.FONT_SUBTITLE.stem.replace('InterviewReels-', 'InterviewReels ')},"
        f"{size},&H00FFFFFF,&H00FFFFFF,&H{outline_alpha}000000,&H{back_alpha}000000,"
        f"-1,0,0,0,100,100,0,0,{3 if box else 1},{border},{shadow},2,{side},{side},{margin_v},1"
    )
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w}\n"
        f"PlayResY: {h}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"{style_line}\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = []
    for cue, lines in zip(cues, lines_all):
        text = "\\N".join(_ass_escape(line) for line in lines if line)
        if not text:
            continue
        start = max(0.0, float(cue["start"]))
        end = max(start + 0.25, float(cue["end"]))
        events.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Reel,,0,0,0,,{text}")
    return header + "\n".join(events) + "\n"

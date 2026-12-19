"""자막 파싱: json3 / srv3 / WebVTT / SRT → 큐(start,end,text)."""

from __future__ import annotations

import html
import json
import re
from typing import Any

Cue = dict[str, Any]

NOISE_PATTERNS = [
    r"\[(music|applause|laughter|음악|박수|웃음)\]",
    r"\((music|applause|laughter)\)",
    r"^\s*>>\s*",
    r"^\s*-{2,}\s*$",
]


def _clean_text(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", "", text)  # <c>, <00:00:01.000>, <i> 등
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _strip_noise(text: str) -> str:
    out = text
    for pat in NOISE_PATTERNS:
        out = re.sub(pat, " ", out, flags=re.IGNORECASE)
    return re.sub(r"\s{2,}", " ", out).strip()


def parse_json3(raw: str) -> list[Cue]:
    data = json.loads(raw)
    events = data.get("events") or []
    cues: list[Cue] = []
    for ev in events:
        segs = ev.get("segs") or []
        text = _clean_text("".join(s.get("utf8", "") for s in segs))
        if not text:
            continue
        start = float(ev.get("tStartMs", 0)) / 1000.0
        dur = float(ev.get("dDurationMs", 0)) / 1000.0
        cues.append({"start": round(start, 2), "end": round(start + dur, 2) if dur else None, "text": text})
    return cues


def parse_srv3(raw: str) -> list[Cue]:
    cues: list[Cue] = []
    for m in re.finditer(r'<text[^>]*start="([\d.]+)"(?:\s+dur="([\d.]+)")?[^>]*>(.*?)</text>', raw, re.S):
        start = float(m.group(1))
        dur = float(m.group(2)) if m.group(2) else 0.0
        # srv3의 start/dur는 ms 단위
        start /= 1000.0
        dur /= 1000.0
        text = _clean_text(m.group(3).replace("<br>", " ").replace("<br/>", " "))
        if text:
            cues.append({"start": round(start, 2), "end": round(start + dur, 2) if dur else None, "text": text})
    return cues


def _ts_to_sec(ts: str) -> float:
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    if len(parts) == 2:
        m, s = parts
        h = 0.0
    elif len(parts) == 3:
        h, m, s = parts
    else:
        return float(ts)
    return float(h) * 3600 + float(m) * 60 + float(s)


def parse_vtt(raw: str) -> list[Cue]:
    cues: list[Cue] = []
    blocks = re.split(r"\n\s*\n", raw.replace("\r\n", "\n").replace("\r", "\n"))
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        idx = 0
        if "-->" not in lines[0] and len(lines) > 1 and "-->" in lines[1]:
            idx = 1
        if "-->" not in lines[idx]:
            continue
        timing = lines[idx]
        m = re.match(r"\s*([\d:.,]+)\s*-->\s*([\d:.,]+)", timing)
        if not m:
            continue
        start = _ts_to_sec(m.group(1))
        end = _ts_to_sec(m.group(2))
        text = _clean_text(" ".join(lines[idx + 1:]))
        if text:
            cues.append({"start": round(start, 2), "end": round(end, 2), "text": text})
    return cues


def parse_srt(raw: str) -> list[Cue]:
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", raw.replace("\r\n", "\n").replace("\r", "\n")):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        m = re.search(r"([\d:,.]+)\s*-->\s*([\d:,.]+)", block)
        if not m:
            continue
        start = _ts_to_sec(m.group(1))
        end = _ts_to_sec(m.group(2))
        text_lines = [ln for ln in lines if "-->" not in ln and not re.fullmatch(r"\d+", ln.strip())]
        text = _clean_text(" ".join(text_lines))
        if text:
            cues.append({"start": round(start, 2), "end": round(end, 2), "text": text})
    return cues


def parse(raw: str, ext: str) -> list[Cue]:
    ext = (ext or "vtt").lower()
    if ext in ("json3", "json"):
        return parse_json3(raw)
    if ext in ("srv3", "srv2", "srv1", "xml", "ttml"):
        cues = parse_srv3(raw)
        return cues or _parse_ttml(raw)
    if ext in ("srt",):
        return parse_srt(raw)
    return parse_vtt(raw)


def _parse_ttml(raw: str) -> list[Cue]:
    cues: list[Cue] = []
    for m in re.finditer(r'<p[^>]*begin="([^"]+)"[^>]*(?:end="([^"]+)")?[^>]*>(.*?)</p>', raw, re.S):
        start = _ts_to_sec(m.group(1))
        end = _ts_to_sec(m.group(2)) if m.group(2) else None
        text = _clean_text(m.group(3))
        if text:
            cues.append({"start": round(start, 2), "end": round(end, 2) if end else None, "text": text})
    return cues


def tidy(cues: list[Cue], remove_noise: bool = True) -> list[Cue]:
    """겹치는 자동 자막의 중복 줄을 정리하고 end를 채운다."""
    cleaned: list[Cue] = []
    for cue in cues:
        text = _strip_noise(cue["text"]) if remove_noise else cue["text"]
        if not text:
            continue
        cleaned.append({"start": float(cue["start"]), "end": cue.get("end"), "text": text})

    # 자동 자막은 같은 문장이 계속 쌓이며 늘어난다 → 앞 줄을 지우고 긴 줄만 남긴다
    deduped: list[Cue] = []
    for cue in cleaned:
        if deduped:
            prev = deduped[-1]
            if cue["text"] == prev["text"]:
                prev["end"] = cue.get("end") or prev.get("end")
                continue
            if prev["text"] and cue["text"].startswith(prev["text"]) and len(cue["text"]) > len(prev["text"]):
                deduped[-1] = cue
                continue
        deduped.append(cue)

    for i, cue in enumerate(deduped):
        if not cue.get("end"):
            nxt = deduped[i + 1]["start"] if i + 1 < len(deduped) else cue["start"] + 2.0
            cue["end"] = round(max(nxt, cue["start"] + 0.4), 2)
        cue["start"] = round(cue["start"], 2)
        cue["end"] = round(cue["end"], 2)
    return deduped


def merge_blocks(cues: list[Cue], target_sec: float = 12.0, max_chars: int = 320) -> list[dict[str, Any]]:
    """읽기 좋은 ~12초 문단으로 묶는다 (클로드가 구간을 고르기 쉽게)."""
    blocks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for cue in cues:
        if cur is None:
            cur = {"start": cue["start"], "end": cue["end"], "text": cue["text"]}
            continue
        long_enough = cue["end"] - cur["start"] >= target_sec
        too_long = len(cur["text"]) + len(cue["text"]) > max_chars
        gap = cue["start"] - cur["end"]
        if long_enough or too_long or gap > 2.0:
            blocks.append(cur)
            cur = {"start": cue["start"], "end": cue["end"], "text": cue["text"]}
        else:
            joiner = "" if _is_cjk(cur["text"][-1:]) and _is_cjk(cue["text"][:1]) else " "
            cur["text"] = f"{cur['text']}{joiner}{cue['text']}"
            cur["end"] = max(cur["end"], cue["end"])
    if cur:
        blocks.append(cur)
    for b in blocks:
        b["start"] = round(b["start"], 2)
        b["end"] = round(b["end"], 2)
        b["dur"] = round(b["end"] - b["start"], 2)
    return blocks


def _is_cjk(ch: str) -> bool:
    return bool(ch) and "\uac00" <= ch <= "\ud7a3"


def fmt_ts(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    m, s = divmod(seconds, 60)
    return f"{int(m):02d}:{s:05.2f}"


def window(cues: list[Cue], start_sec: float | None, end_sec: float | None) -> list[Cue]:
    if start_sec is None and end_sec is None:
        return cues
    lo = float(start_sec or 0)
    hi = float(end_sec) if end_sec is not None else float("inf")
    return [c for c in cues if c["end"] > lo and c["start"] < hi]


def timed_text(cues: list[Cue], limit: int = 400) -> str:
    lines = [f"[{fmt_ts(c['start'])}] {c['text']}" for c in cues[:limit]]
    if len(cues) > limit:
        lines.append(f"... ({len(cues) - limit}개 큐 생략. start_sec/end_sec로 구간을 좁히세요)")
    return "\n".join(lines)


def clip_cues(cues: list[Cue], clip_start: float, clip_end: float) -> list[Cue]:
    """영상 절대 시간 → 클립 상대 시간(0부터)으로 변환."""
    out = []
    for c in cues:
        start = max(c["start"], clip_start) - clip_start
        end = min(c["end"], clip_end) - clip_start
        if end <= 0 or start >= (clip_end - clip_start):
            continue
        out.append({"start": round(start, 2), "end": round(max(end, start + 0.3), 2), "text": c["text"]})
    return out

"""설치 환경 점검(`--check`)과 공개 기본값 테스트.

실행: pytest tests/environment_test.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from interview_reels_mcp import overlays, publisher, render, server  # noqa: E402


def test_self_check():
    info = server.self_check()
    assert info["ok"] is True, info["checks"]
    assert info["name"] == "interview-reels-mcp"
    assert len(info["tools"]) == 10
    assert "render_magazine_reel" in info["tools"]


def test_generic_defaults():
    assert render.DEFAULT_BRAND == "magazine"
    assert overlays.BRAND_PRESETS["magazine"]["label"] == "MAGAZINE"
    assert publisher.DEFAULT_CHANNEL == "default"
    assert render.resolve_style("auto", None, "comedy")[0] == "comedy"
    assert render.resolve_style("auto", None, "magazine")[0] == "magazine"

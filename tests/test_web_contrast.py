from __future__ import annotations

import re
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "src" / "anyface" / "templates" / "page.html"

PAIRS = [
    ("--text", "--bg"),
    ("--text", "--card"),
    ("--muted", "--bg"),
    ("--muted", "--card"),
    ("--accent", "--bg"),
    ("--accent", "--card"),
    ("--error", "--error-bg"),
    ("--on-accent", "--accent"),
]
MIN_CONTRAST = 4.5


def _themes() -> list[tuple[str, dict[str, str]]]:
    blocks = re.findall(r":root\s*\{([^}]+)\}", PAGE.read_text(encoding="utf-8"))
    assert len(blocks) >= 2, "page.html must define light and dark :root themes"
    return [
        (label, dict(re.findall(r"(--[a-z-]+):\s*(#[0-9a-fA-F]{6})", block)))
        for label, block in zip(("light", "dark"), blocks, strict=False)
    ]


def _luminance(color: str) -> float:
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_theme_text_colors_meet_wcag_aa():
    for label, colors in _themes():
        for fg, bg in PAIRS:
            assert fg in colors and bg in colors, f"{label}: missing {fg} or {bg}"
            ratio = _contrast(colors[fg], colors[bg])
            assert ratio >= MIN_CONTRAST, f"{label}: {fg} on {bg} has contrast {ratio:.2f} < {MIN_CONTRAST}"


def test_contrast_formula_rejects_low_contrast_pair():
    assert _contrast("#ffffff", "#ffffff") == 1.0
    assert _contrast("#000000", "#ffffff") > 20.0

from __future__ import annotations

import json
import re
from html import unescape

from anyface.results import colored_json, text_block


def wcag_contrast(first: str, second: str) -> float:
    def expand(colour: str) -> str:
        return colour if len(colour) == 7 else "#" + "".join(ch * 2 for ch in colour[1:])

    def luminance(colour: str) -> float:
        colour = expand(colour)
        channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_json_tokens_are_coloured_without_changing_the_plain_text():
    value = {"name": "Ada", "count": 3, "ok": True, "missing": None, "nested": [1.5, False]}
    text = json.dumps(value, indent=2)
    html = colored_json(text)
    for kind in ("key", "string", "number", "bool", "null"):
        assert f'class="json-{kind}"' in html
    assert '<span class="json-key">&quot;name&quot;</span>' in html
    assert '<span class="json-string">&quot;Ada&quot;</span>' in html
    assert '<span class="json-number">3</span>' in html
    assert '<span class="json-bool">true</span>' in html
    assert '<span class="json-null">null</span>' in html
    assert unescape(re.sub(r"</?span\b[^>]*>", "", re.sub(r"</?a\b[^>]*>", "", html))) == text


def test_colored_json_escapes_script_values_and_keeps_urls_linked():
    value = {"code": "<script>alert(1)</script>", "site": "https://example.com/a"}
    html = text_block(value)
    assert "<script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert '<span class="json-string">&quot;&lt;script&gt;' in html
    assert '<a href="https://example.com/a" target="_blank" rel="noopener noreferrer">https://example.com/a</a>' in html

    assert '<pre dir="auto">{\n' in html
    copied = re.search(r'<pre hidden dir="auto">(.*?)</pre>', html, re.S)[1]
    assert json.loads(unescape(copied)) == value


def test_plain_text_and_numbers_are_not_coloured():
    assert "json-" not in text_block("hello <script>")
    assert "json-" not in text_block("https://example.com/a")
    assert "json-" not in text_block(42)
    assert "json-" not in text_block(3.5)
    assert text_block(None) == "<p>Done.</p>"


def test_json_colours_meet_wcag_aa_in_light_dark_and_print():
    from pathlib import Path

    page = (Path(__file__).parent.parent / "src" / "anyface" / "templates" / "page.html").read_text(encoding="utf-8")
    blocks = re.findall(r":root\s*\{([^}]*)\}", page)
    assert len(blocks) == 3
    for block in blocks:
        variables = dict(re.findall(r"(--[a-z-]+):\s*(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\b", block))
        background = variables["--bg"]
        for kind in ("key", "string", "number", "bool", "null"):
            assert wcag_contrast(variables[f"--json-{kind}"], background) >= 4.5, (background, kind)

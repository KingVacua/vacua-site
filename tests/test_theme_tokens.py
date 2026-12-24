"""Tests for the shared theme token stylesheet."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = ROOT / "app" / "static" / "css" / "tokens.css"
STYLE = ROOT / "app" / "static" / "style.css"

COLOR_TOKENS = ("ground", "text", "muted", "accent", "line")
CONTRAST_PAIRS = (
    ("text", "ground"),
    ("muted", "ground"),
    ("accent", "ground"),
    ("ground", "accent"),
    ("ground", "text"),
)


def variables(css, theme="dark"):
    if theme == "light":
        match = re.search(
            r"@media\s*\(\s*prefers-color-scheme:\s*light\s*\)\s*\{\s*:root\s*\{([^}]*)\}",
            css,
            re.S,
        )
    elif theme == "dark":
        match = re.search(r"html\[data-theme=\"dark\"\]\s*\{([^}]*)\}", css, re.S)
        if not match:
            match = re.search(r":root\s*\{([^}]*)\}", css, re.S)
    else:
        match = re.search(r":root\s*\{([^}]*)\}", css, re.S)
    assert match, theme
    return {
        name: value.strip()
        for name, value in re.findall(r"--([a-zA-Z0-9-]+)\s*:\s*([^;]+);", match.group(1))
    }


def hex_to_rgb(value):
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    assert len(text) == 6, value
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


def relative_luminance(value):
    channels = []
    for channel in hex_to_rgb(value):
        channel /= 255
        if channel <= 0.04045:
            channels.append(channel / 12.92)
        else:
            channels.append(((channel + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(one, two):
    high, low = sorted((relative_luminance(one), relative_luminance(two)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_token_file_exists_and_groups_tokens():
    text = TOKENS.read_text(encoding="utf-8")
    assert TOKENS.is_file()
    assert ":root" in text
    for group in ("color", "space", "font-size", "radius"):
        assert group in text.lower() or group.replace("-", " ") in text.lower()
    assert "html[data-theme=\"dark\"]" in text


def test_color_tokens_have_light_and_dark_values():
    text = TOKENS.read_text(encoding="utf-8")
    dark = variables(text, "dark")
    light = variables(text, "light")
    for name in COLOR_TOKENS:
        assert name in dark and dark[name], name
        assert name in light and light[name], name


def test_dark_defines_every_color_token_light_defines():
    text = TOKENS.read_text(encoding="utf-8")
    dark = variables(text, "dark")
    light = variables(text, "light")
    assert set(light) <= set(dark)


def test_text_pairs_meet_wcag_aa_in_both_themes():
    text = TOKENS.read_text(encoding="utf-8")
    for theme in ("dark", "light"):
        values = variables(text, theme)
        for foreground, background in CONTRAST_PAIRS:
            ratio = contrast_ratio(values[foreground], values[background])
            assert ratio >= 4.5, (theme, foreground, background, ratio)


def test_page_stylesheet_does_not_hardcode_covered_hex_colors():
    css = STYLE.read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css), "hex color remains in page stylesheet"


def test_tokens_define_radius_and_space_values():
    text = TOKENS.read_text(encoding="utf-8")
    match = re.search(r":root\s*\{([^}]*)\}", text, re.S)
    values = {name: value.strip() for name, value in re.findall(r"--([a-zA-Z0-9-]+)\s*:\s*([^;]+);", match.group(1))}
    assert values["radius"]
    assert values["space-1"]
    assert values["font-small"]

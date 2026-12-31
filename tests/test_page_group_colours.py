"""Tests for per-page-group colour schemes."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = ROOT / "app" / "static" / "css" / "tokens.css"

GROUPS = ("landing", "services", "checks", "sample-report", "legal", "contact", "owner")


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


def root_variables(theme="dark"):
    text = TOKENS.read_text(encoding="utf-8")
    if theme == "light":
        match = re.search(
            r"@media\s*\(\s*prefers-color-scheme:\s*light\s*\)\s*\{\s*:root\s*\{([^}]*)\}",
            text,
            re.S,
        )
    else:
        match = re.search(r":root\s*\{([^}]*)\}", text, re.S)
    assert match, theme
    return {
        name: value.strip()
        for name, value in re.findall(r"--([a-zA-Z0-9-]+)\s*:\s*([^;]+);", match.group(1))
    }


def resolve(value, variables):
    value = value.strip()
    match = re.search(r"var\(\s*--([a-zA-Z0-9-]+)\s*\)", value)
    if match:
        name = match.group(1)
        assert name in variables, name
        return variables[name]
    return value


def group_block(selector):
    text = TOKENS.read_text(encoding="utf-8")
    pattern = re.compile(r"[^{}]*" + re.escape(selector) + r"[^{}]*\{([^}]*)\}", re.S)
    match = pattern.search(text)
    assert match, selector
    values = {}
    for name, value in re.findall(r"--([a-zA-Z0-9-]+)\s*:\s*([^;]+);", match.group(1)):
        values[name] = value.strip()
    return values


def block_for(selector, theme="dark"):
    variables = root_variables(theme)
    raw = group_block(selector)
    return {name: resolve(value, variables) for name, value in raw.items()}


def test_every_page_group_has_a_colour_scheme():
    text = TOKENS.read_text(encoding="utf-8")
    for group in GROUPS:
        selector = ".page-" + group
        assert selector in text, group


def test_page_group_pairs_meet_wcag_aa():
    for group in GROUPS:
        selector = ".page-" + group
        for theme in ("dark", "light"):
            values = block_for(selector, theme)
            for foreground_name in ("text", "accent"):
                ratio = contrast_ratio(values[foreground_name], values["surface"])
                assert ratio >= 4.5, (group, theme, foreground_name, ratio)

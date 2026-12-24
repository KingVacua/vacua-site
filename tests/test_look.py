"""Tests for the shared look, page basics, and contrast."""
import importlib.util
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STYLE = ROOT / "app" / "static" / "css" / "tokens.css"
STYLE_CSS = ROOT / "app" / "static" / "style.css"
TEMPLATES = ROOT / "app" / "templates"
LOOK = ROOT / "docs" / "LOOK.md"
CHECKER_SCRIPT = ROOT / "scripts" / "public_words_check.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("public_words_check", CHECKER_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()
PAGES = None


def all_pages():
    global PAGES
    if PAGES is None:
        PAGES = checker.render_public_pages()
    return PAGES


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.h1_count = 0
        self.images = []
        self.lang = None
        self.viewport = None
        self.controls = []
        self._open = []

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        if tag == "html":
            self.lang = values.get("lang")
        elif tag == "meta" and values.get("name", "").lower() == "viewport":
            self.viewport = values.get("content", "")
        elif tag == "h1":
            self.h1_count += 1
        elif tag == "img":
            self.images.append(values)
        elif tag in ("a", "button"):
            self._open.append({"tag": tag, "attrs": values, "text": []})

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_data(self, data):
        for item in self._open:
            item["text"].append(data)

    def handle_endtag(self, tag):
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index]["tag"] == tag:
                item = self._open.pop(index)
                label = "".join(item["text"]).strip()
                if not label:
                    label = item["attrs"].get("aria-label", "").strip()
                self.controls.append((item["tag"], label, item["attrs"]))
                break


def parsed(html):
    page = PageParser()
    page.feed(html)
    return page


def test_every_page_has_exactly_one_h1():
    for label, html in all_pages():
        assert parsed(html).h1_count == 1, label


def test_every_image_has_alt_text():
    seen_image = False
    for label, html in all_pages():
        for image in parsed(html).images:
            seen_image = True
            assert image.get("alt", "").strip(), (label, image.get("src"))
    assert seen_image, "no image state was rendered"


def test_every_link_and_button_has_a_label():
    seen_control = False
    for label, html in all_pages():
        for tag, text, attrs in parsed(html).controls:
            seen_control = True
            assert text, (label, tag, attrs.get("href"), attrs.get("class"))
    assert seen_control, "no link or button was rendered"


def test_every_page_sets_language_and_viewport():
    for label, html in all_pages():
        page = parsed(html)
        assert page.lang and page.lang.strip(), label
        assert page.viewport and "width=device-width" in page.viewport, label


ASSET_ATTRS = {
    "link": ("href",),
    "script": ("src",),
    "img": ("src", "srcset"),
    "source": ("src", "srcset"),
    "video": ("src", "poster"),
    "audio": ("src",),
    "iframe": ("src",),
    "embed": ("src",),
    "object": ("data",),
}


def is_external_url(value):
    url = value.strip().lower()
    return url.startswith(("http://", "https://", "//"))


class AssetParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.external = []

    def _check(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        if tag == "link":
            rel = set(values.get("rel", "").lower().split())
            if "canonical" in rel or "image_src" in rel:
                return
        for attr in ASSET_ATTRS.get(tag, ()):
            value = values.get(attr, "")
            if not value:
                continue
            if attr == "srcset":
                urls = [part.strip().split(" ")[0] for part in value.split(",") if part.strip()]
            else:
                urls = [value]
            for url in urls:
                if is_external_url(url):
                    self.external.append((tag, attr, url))

    def handle_starttag(self, tag, attrs):
        self._check(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._check(tag, attrs)


def external_asset_urls(html):
    parser = AssetParser()
    parser.feed(html)
    return parser.external


def external_css_urls(text):
    urls = re.findall(r"url\(\s*['\"]?([^'\")]+)", text, re.I)
    imports = re.findall(r"@import\s+(?:url\(\s*)?['\"]?([^'\";)]+)", text, re.I)
    return [url.strip() for url in urls + imports if is_external_url(url)]


def test_no_template_or_page_asks_for_an_outside_asset():
    assert external_css_urls(STYLE.read_text(encoding="utf-8")) == []
    for path in sorted(TEMPLATES.glob("*.html")):
        source = path.read_text(encoding="utf-8")
        assert external_asset_urls(source) == [], path.name
        assert external_css_urls(source) == [], path.name
    for label, html in all_pages():
        assert external_asset_urls(html) == [], label
        assert external_css_urls(html) == [], label


def test_the_outside_asset_check_catches_remote_requests():
    assert external_asset_urls('<img src="https://fonts.example/x.png" alt="x">')
    assert external_asset_urls('<script src="//cdn.example/x.js"></script>')
    assert external_css_urls('@import url("https://fonts.example/x.css");')
    assert external_asset_urls('<link rel="stylesheet" href="https://cdn.example/x.css">')
    assert external_asset_urls('<img src="/static/local.png" alt="local">') == []


def theme_root_blocks(css):
    dark = re.search(r":root\s*\{([^}]*)\}", css, re.S)
    light = re.search(
        r"@media\s*\(prefers-color-scheme:\s*light\)\s*\{\s*:root\s*\{([^}]*)\}\s*\}",
        css,
        re.S,
    )
    return dark, light


def read_style_variables(css=None, theme="dark"):
    text = STYLE.read_text(encoding="utf-8") if css is None else css
    dark, light = theme_root_blocks(text)
    root = light if theme == "light" else dark
    assert root, "style.css has no %s :root block" % theme
    return {
        name: value.strip()
        for name, value in re.findall(
            r"--([a-zA-Z0-9-]+)\s*:\s*([^;]+);", root.group(1)
        )
    }


def test_root_has_the_colour_and_space_values():
    variables = read_style_variables()
    for name in (
        "ground",
        "text",
        "muted",
        "accent",
        "line",
        "space-1",
        "space-2",
        "space-3",
        "space-4",
        "space-5",
        "space-6",
        "measure",
    ):
        assert name in variables and variables[name], name
    css = STYLE.read_text(encoding="utf-8")
    used = set(re.findall(r"var\(--([a-zA-Z0-9-]+)\)", css))
    assert used <= set(variables), sorted(used - set(variables))


def test_colours_are_only_in_the_root_blocks():
    css = STYLE.read_text(encoding="utf-8")
    dark, light = theme_root_blocks(css)
    assert dark, "style.css has no dark :root block"
    assert light, "style.css has no light :root block"
    rest = css
    for block in (dark, light):
        rest = rest.replace(block.group(0), "")
    for selector in ('html[data-theme="dark"]', 'html[data-theme="light"]'):
        for match in re.finditer(re.escape(selector) + r"\s*\{[^}]*\}", rest):
            rest = rest.replace(match.group(0), "")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", rest), "colour outside :root"
    assert not re.search(r"\b(?:rgb|rgba|hsl|hsla)\s*\(", rest), "colour outside :root"


def test_spacing_declarations_use_space_variables():
    css = STYLE_CSS.read_text(encoding="utf-8")
    rest = css
    declarations = re.findall(
        r"(margin(?:-[a-z]+)?|padding(?:-[a-z]+)?|gap|row-gap|column-gap)\s*:\s*([^;]+);",
        rest,
    )
    for prop, value in declarations:
        assert not re.search(
            r"\b\d+(?:\.\d+)?(?:px|rem|em|vh|vw)\b", value
        ), (prop, value)


def hex_to_rgb(value):
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    assert len(text) == 6, value
    return tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))


def relative_luminance(value):
    channels = []
    for channel in hex_to_rgb(value):
        channel = channel / 255
        if channel <= 0.04045:
            channels.append(channel / 12.92)
        else:
            channels.append(((channel + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(one, two):
    high, low = sorted(
        (relative_luminance(one), relative_luminance(two)), reverse=True
    )
    return (high + 0.05) / (low + 0.05)


CONTRAST_PAIRS = (
    ("text", "ground", "main text on ground"),
    ("muted", "ground", "quiet text on ground"),
    ("accent", "ground", "accent on ground"),
    ("ground", "accent", "button text on accent"),
    ("ground", "text", "skip link text on light strip"),
)


@pytest.mark.parametrize("foreground,background,use", CONTRAST_PAIRS)
def test_text_pairs_meet_the_contrast_minimum(foreground, background, use):
    variables = read_style_variables()
    ratio = contrast_ratio(variables[foreground], variables[background])
    assert ratio >= 4.5, "%s: %.2f:1" % (use, ratio)


def test_light_theme_text_pairs_meet_the_contrast_minimum():
    variables = read_style_variables(theme="light")
    for foreground, background in (
        ("text", "ground"),
        ("muted", "ground"),
        ("accent", "ground"),
        ("ground", "accent"),
        ("ground", "text"),
    ):
        ratio = contrast_ratio(variables[foreground], variables[background])
        assert ratio >= 4.5, "%s on %s: %.2f:1" % (foreground, background, ratio)


@pytest.mark.parametrize("size,weight,required", [(24, 400, 3.0), (18.66, 700, 3.0), (22, 650, 4.5), (17, 400, 4.5)])
def test_large_text_minimum_is_three_to_one(size, weight, required):
    large = size >= 24 or (size >= 18.66 and weight >= 700)
    assert (3.0 if large else 4.5) == required


def test_look_doc_records_values_and_ratios():
    doc = LOOK.read_text(encoding="utf-8")
    variables = read_style_variables()
    for name in ("--ground", "--text", "--muted", "--accent", "--line", "--space-1", "--space-6"):
        assert name in doc, name
    for theme in ("dark", "light"):
        theme_variables = read_style_variables(theme=theme)
        for name in ("ground", "text", "muted", "accent", "line"):
            assert theme_variables[name] in doc, (theme, name)
        for foreground, background, use in CONTRAST_PAIRS:
            ratio = contrast_ratio(theme_variables[foreground], theme_variables[background])
            assert ("%.1f:1" % ratio) in doc, (theme, use, ratio)

"""Tests for keyboard use, screen readers, structure and first-screen speed."""
import importlib.util
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import assets, main, security

ROOT = Path(__file__).resolve().parent.parent
STYLE = ROOT / "app" / "static" / "style.css"
CHECKER_SCRIPT = ROOT / "scripts" / "public_words_check.py"
ACCESSIBILITY_DOC = ROOT / "docs" / "ACCESSIBILITY.md"

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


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


class Node:
    def __init__(self, tag, attrs=None):
        self.tag = tag
        self.attrs = attrs or {}
        self.content = []

    @property
    def classes(self):
        return set(self.attrs.get("class", "").split())

    def find_all(self, tag=None):
        found = []
        for item in self.content:
            if isinstance(item, Node):
                if tag is None or item.tag == tag:
                    found.append(item)
                found.extend(item.find_all(tag))
        return found

    def text(self):
        parts = []
        for item in self.content:
            if isinstance(item, str):
                parts.append(item)
            else:
                parts.append(item.text())
        return "".join(parts)


class DOMParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        node = Node(tag, values)
        self.stack[-1].content.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.stack.pop()

    def handle_data(self, data):
        self.stack[-1].content.append(data)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break


def parse(html):
    parser = DOMParser()
    parser.feed(html)
    return parser.root


def nodes(html, tag=None):
    return parse(html).find_all(tag)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_every_page_has_one_main_header_footer_nav_and_language():
    for label, html in all_pages():
        root = parse(html)
        assert len(root.find_all("main")) == 1, label
        assert len(root.find_all("header")) == 1, label
        assert len(root.find_all("nav")) == 1, label
        assert len(root.find_all("footer")) == 1, label
        html_nodes = root.find_all("html")
        assert len(html_nodes) == 1, label
        assert re.fullmatch(
            r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*",
            html_nodes[0].attrs.get("lang", "").strip(),
        ), label


def test_every_page_has_a_descriptive_title():
    for label, html in all_pages():
        titles = nodes(html, "title")
        assert len(titles) == 1, label
        text = titles[0].text().strip()
        assert len(re.findall(r"[A-Za-z0-9]+", text)) >= 2, (label, text)


def test_every_page_has_ordered_headings():
    for label, html in all_pages():
        headings = [
            node for node in nodes(html)
            if node.tag in ("h1", "h2", "h3", "h4", "h5", "h6")
        ]
        levels = [int(node.tag[1]) for node in headings]
        assert levels, label
        assert levels[0] == 1, (label, levels)
        assert levels.count(1) == 1, (label, levels)
        for previous, current in zip(levels, levels[1:]):
            assert current <= previous + 1, (label, levels)


def test_every_field_has_a_label_tied_to_it():
    seen_field = False
    for label, html in all_pages():
        root = parse(html)
        label_targets = {
            node.attrs.get("for", "")
            for node in root.find_all("label")
            if node.attrs.get("for", "").strip()
        }
        for node in root.find_all("input"):
            if node.attrs.get("type", "text").lower() in (
                "hidden", "submit", "button", "reset",
            ):
                continue
            seen_field = True
            field_id = node.attrs.get("id", "").strip()
            assert field_id, (label, node.attrs)
            assert field_id in label_targets, (label, field_id)
        for node in root.find_all("select") + root.find_all("textarea"):
            seen_field = True
            field_id = node.attrs.get("id", "").strip()
            assert field_id, (label, node.attrs)
            assert field_id in label_targets, (label, field_id)
    assert seen_field, "no form field was rendered"


def test_no_stylesheet_rule_removes_an_outline():
    css = STYLE.read_text(encoding="utf-8")
    assert not re.search(
        r"\boutline(?:-width)?\s*:\s*(?:none|0(?:px)?)\s*(?:;|})", css
    ), "a stylesheet rule removes an outline"
    blocks = re.findall(r"([^{}]+)\{([^{}]*)\}", css)
    focus_blocks = [
        (selectors, body)
        for selectors, body in blocks
        if ":focus-visible" in selectors
        and re.search(r"\boutline\s*:\s*[1-9][^;]*;", body)
    ]
    assert focus_blocks, "no visible focus-visible outline rule"
    selectors = " ".join(item[0] for item in focus_blocks)
    for part in ("a:focus-visible", "button:focus-visible", "input:focus-visible"):
        assert part in selectors, part


def test_skip_link_is_first_in_tab_order_and_targets_main():
    focusable_tags = {"a", "button", "input", "select", "textarea"}
    for label, html in all_pages():
        root = parse(html)
        focusable = []
        for node in nodes(html):
            if node.tag in focusable_tags:
                if node.tag == "a" and not node.attrs.get("href"):
                    continue
                if node.tag == "input" and node.attrs.get("type", "").lower() == "hidden":
                    continue
                if node.attrs.get("tabindex") == "-1":
                    continue
                focusable.append(node)
            elif node.attrs.get("tabindex") not in (None, "", "-1"):
                focusable.append(node)
        assert focusable, label
        first = focusable[0]
        assert first.tag == "a", label
        assert first.attrs.get("href") == "#main", label
        assert "skip" in first.classes, label
        assert any(node.attrs.get("id") == "main" for node in root.find_all()), label


def assert_live_area(node, label, kind):
    assert node.attrs.get("role", "").strip(), (label, kind, node.attrs)
    assert node.attrs.get("aria-live", "").strip() in (
        "polite", "assertive",
    ), (label, kind, node.attrs)


def test_every_error_and_result_area_has_role_and_live_setting():
    error_count = 0
    result_count = 0
    for label, html in all_pages():
        root = parse(html)
        for node in nodes(html):
            if "error" in node.classes:
                error_count += 1
                assert_live_area(node, label, "error")
            if node.tag == "section" and {"join", "done"} <= node.classes:
                result_count += 1
                assert_live_area(node, label, "result")
        if label.startswith(("leave result", "signup link")):
            sections = [node for node in root.find_all("section") if "join" in node.classes]
            assert sections, label
            for node in sections:
                result_count += 1
                assert_live_area(node, label, "result")
    assert error_count > 0 and result_count > 0


def test_logo_image_has_fixed_size_and_loads_lazily():
    state = dict(all_pages())["page: form"]
    images = nodes(state, "img")
    assert len(images) == 1
    image = images[0]
    assert image.attrs.get("alt", "").strip()
    assert image.attrs.get("loading") != "lazy"
    width = image.attrs.get("width", "")
    height = image.attrs.get("height", "")
    assert width.isdigit() and height.isdigit(), image.attrs
    assert int(width) == int(height), image.attrs


def resource_requests(html):
    root = parse(html)
    stylesheets = []
    eager = []
    lazy = []
    for node in nodes(html):
        if node.tag == "link":
            rel = node.attrs.get("rel", "").lower().split()
            href = node.attrs.get("href", "").strip()
            if "stylesheet" in rel and href:
                stylesheets.append(href)
                eager.append(href)
        elif node.tag == "script":
            src = node.attrs.get("src", "").strip()
            if src:
                eager.append(src)
        elif node.tag in ("img", "source", "video", "audio", "iframe", "embed", "object"):
            src = (
                node.attrs.get("src")
                or node.attrs.get("srcset")
                or node.attrs.get("poster")
                or node.attrs.get("data")
                or ""
            ).strip()
            if not src:
                continue
            if node.tag == "img" and node.attrs.get("loading") == "lazy":
                lazy.append(src)
            else:
                eager.append(src)
    return stylesheets, eager, lazy


def assert_versioned_stylesheet(sheets):
    assert len(sheets) == 1, sheets
    assert re.fullmatch(r"/static/style\.css\?v=[0-9a-f]{6}", sheets[0]), sheets


def test_first_screen_asks_for_one_extra_file_at_most():
    for label, html in all_pages():
        stylesheets, eager, _lazy = resource_requests(html)
        assert_versioned_stylesheet(stylesheets)
        expected = 4 if "game-logo" in html else 2
        assert len(eager) == expected, (label, eager)
        assert re.fullmatch(r"/static/theme\.js\?v=[0-9a-f]{6}", eager[0]), (label, eager)
        assert eager[1] == stylesheets[0], (label, eager)
    stylesheets, eager, lazy = resource_requests(dict(all_pages())["page: form"])
    assert_versioned_stylesheet(stylesheets)
    assert len(eager) == 4, eager
    assert re.fullmatch(r"/static/theme\.js\?v=[0-9a-f]{6}", eager[0]), eager
    assert eager[1] == stylesheets[0], eager
    assert lazy == []


def max_age(header):
    match = re.search(r"max-age=(\d+)", header)
    assert match, header
    return int(match.group(1))


def test_cache_headers_for_pages_and_static_files(client):
    page = client.get("/universe")
    static = client.get("/static/style.css")
    missing = client.get("/no-such-page")
    form_page = client.get("/")

    assert page.headers["cache-control"] == security.PAGE_CACHE_CONTROL
    assert static.headers["cache-control"] == security.STATIC_CACHE_CONTROL
    assert missing.headers["cache-control"] == security.PAGE_CACHE_CONTROL
    assert form_page.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert form_page.headers["pragma"] == security.NO_CACHE_PRAGMA
    assert max_age(static.headers["cache-control"]) >= 31536000
    assert 0 < max_age(page.headers["cache-control"]) <= 300
    assert max_age(static.headers["cache-control"]) > max_age(page.headers["cache-control"])
    assert static.headers["x-content-type-options"] == "nosniff"


def test_all_text_sizes_are_at_least_16_pixels():
    css = STYLE.read_text(encoding="utf-8")
    declarations = re.findall(r"(?<![\w-])font(?:-size)?\s*:\s*([^;]+);", css)
    assert declarations, "no font declarations found"
    for declaration in declarations:
        for size in re.findall(r"(\d+(?:\.\d+)?)px", declaration):
            assert float(size) >= 16, declaration


def test_links_say_where_they_go():
    generic = {
        "click here", "here", "read more", "more", "learn more",
        "link", "this link", "back to the page",
    }
    for label, html in all_pages():
        for node in nodes(html, "a"):
            text = node.text().strip() or node.attrs.get("aria-label", "").strip()
            assert text, (label, node.attrs.get("href"))
            assert text.lower() not in generic, (label, text)


def test_lists_are_real_lists():
    seen_list = False
    for label, html in all_pages():
        for node in nodes(html, "ul") + nodes(html, "ol"):
            seen_list = True
            child_nodes = [item for item in node.content if isinstance(item, Node)]
            assert child_nodes, label
            assert all(child.tag == "li" for child in child_nodes), label
    assert seen_list, "no list was rendered"


def test_signup_form_has_hints_linked_error_and_live_message_area():
    pages = dict(all_pages())
    root = parse(pages["page: form"])
    forms = [
        node for node in root.find_all("form")
        if node.attrs.get("action") == "/join"
    ]
    assert len(forms) == 1
    form = forms[0]
    fields = [
        node for node in form.find_all()
        if node.tag == "select"
        or (
            node.tag == "input"
            and node.attrs.get("type", "text").lower() != "hidden"
        )
    ]
    assert {field.attrs.get("id") for field in fields} == {
        "email",
        "found-via",
        "age",
        "person-check",
    }
    label_targets = {
        node.attrs.get("for")
        for node in form.find_all("label")
        if node.text().strip()
    }
    ids = {node.attrs.get("id"): node for node in root.find_all() if node.attrs.get("id")}
    for field in fields:
        field_id = field.attrs.get("id")
        assert field_id in label_targets, field_id
        assert not field.attrs.get("placeholder"), field_id
        described = field.attrs.get("aria-describedby", "").split()
        assert any(
            ref in ids and ids[ref].text().strip()
            for ref in described
        ), (field_id, described)
    live = [
        node for node in form.find_all()
        if node.attrs.get("role") == "status"
        and node.attrs.get("aria-live") == "polite"
    ]
    assert live, "signup form has no live message area"

    error_root = parse(pages["page: error bad"])
    error_form = error_root.find_all("form")[0]
    error_lines = [
        node for node in error_form.find_all()
        if "error" in node.classes
    ]
    assert len(error_lines) == 1
    error = error_lines[0]
    assert error.attrs.get("role") == "alert"
    assert error.attrs.get("aria-live") == "assertive"
    assert error.text().strip()
    error_id = error.attrs.get("id", "")
    assert error_id
    email = next(
        node for node in error_form.find_all("input")
        if node.attrs.get("id") == "email"
    )
    assert error_id in email.attrs.get("aria-describedby", "").split()
    assert email.attrs.get("aria-invalid") == "true"


def test_reduced_motion_and_skip_focus_rules_exist():
    css = STYLE.read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert ".skip:focus" in css
    focus = re.search(r"\.skip:focus\s*\{([^}]*)\}", css, re.S)
    assert focus
    body = focus.group(1)
    assert "outline" in body
    assert "left" in body or "top" in body


def test_no_keyboard_trap_or_unreachable_controls():
    focusable_tags = {"a", "button", "input", "select", "textarea"}
    for label, html in all_pages():
        for node in nodes(html):
            if node.tag not in focusable_tags:
                continue
            if node.tag == "input" and node.attrs.get("type", "").lower() == "hidden":
                continue
            raw = node.attrs.get("tabindex", "").strip()
            if raw:
                assert int(raw) >= 0, (label, node.tag, raw)
                assert int(raw) == 0, (label, node.tag, raw)


def test_accessibility_doc_mentions_focus_style():
    doc = ACCESSIBILITY_DOC.read_text(encoding="utf-8")
    assert "app/static/style.css" in doc
    assert "focus-visible" in doc
    assert "Skip" in doc or "skip link" in doc

"""Tests for the public sample report page and its phone-width check."""
import importlib.util
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app import main
from app.content import CONTENT
from app.sample_report import SAMPLE_REPORT

ROOT = Path(__file__).resolve().parent.parent
LAYOUT_SCRIPT = ROOT / "scripts" / "check_phone_layout.py"
STYLE = ROOT / "app" / "static" / "style.css"


def load_layout():
    spec = importlib.util.spec_from_file_location("check_phone_layout", LAYOUT_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


layout = load_layout()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


class MainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.text = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag == "main":
            self.depth += 1
        if self.depth and tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag == "main" and self.depth:
            self.depth -= 1
        if self.depth and tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self.depth and not self._skip and data.strip():
            self.text.append(" ".join(data.split()))


def main_text(html):
    parser = MainText()
    parser.feed(html)
    return parser.text


def test_sample_report_page_builds_and_shows_three_findings(client):
    answer = client.get("/sample-report")

    assert answer.status_code == 200
    assert "<title>%s</title>" % CONTENT["sample_report"]["title"] in answer.text
    assert CONTENT["sample_report"]["example_line"] in answer.text
    assert SAMPLE_REPORT["checked"] in answer.text
    for item in SAMPLE_REPORT["counts"]:
        assert "%s: %s" % (item["level"], item["count"]) in answer.text
    assert len(SAMPLE_REPORT["findings"]) == 3
    for finding in SAMPLE_REPORT["findings"]:
        assert "File %s, line %s" % (finding["file"], finding["line"]) in answer.text
        assert finding["title"] in answer.text
        assert finding["detail"] in answer.text
        assert finding["fix"] in answer.text
    assert SAMPLE_REPORT["fix_first"] in answer.text
    assert CONTENT["services"]["price"] in answer.text
    for line in CONTENT["services"]["what"]:
        assert line in answer.text
    assert "noindex" not in answer.headers.get("x-robots-tag", "").lower()


def test_sample_report_page_has_no_more_than_stated_facts(client):
    html = client.get("/sample-report").text
    allowed = set()
    for value in CONTENT["sample_report"].values():
        if isinstance(value, str):
            allowed.add(value)
    allowed.update({SAMPLE_REPORT["checked"], SAMPLE_REPORT["fix_first"]})
    for item in SAMPLE_REPORT["counts"]:
        allowed.add("%s: %s" % (item["level"], item["count"]))
    for finding in SAMPLE_REPORT["findings"]:
        allowed.add("File %s, line %s" % (finding["file"], finding["line"]))
        allowed.add("%s: %s" % (finding["level"], finding["title"]))
        allowed.add(finding["detail"])
        allowed.add(finding["fix"])
    allowed.add(CONTENT["services"]["price"])
    allowed.add(CONTENT["services"]["price_note"])
    allowed.update(CONTENT["services"]["what"])
    allowed.add("·")

    for text in main_text(html):
        assert text in allowed, text


def test_sitemap_lists_sample_report(client):
    answer = client.get("/sitemap.xml")

    assert answer.status_code == 200
    root = ElementTree.fromstring(answer.text)
    namespace = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    paths = [
        "/" + node.text.split("://", 1)[-1].split("/", 1)[-1]
        for node in root.findall("s:url/s:loc", namespace)
    ]
    assert "/sample-report" in paths


def test_services_page_links_to_sample_report(client):
    html = client.get("/services").text

    assert 'href="/sample-report"' in html
    assert CONTENT["services"]["sample_link"] in html


def test_sample_report_data_is_sanitized():
    text = (ROOT / "app" / "sample_report.py").read_text(encoding="utf-8")
    for forbidden in (
        "2026-12-16",
        "KingVacua",
        "Stocks-Financial",
        "apollyon-core",
        "vacua-bridge",
        "pre-push-audit",
        ".github/",
        ".yml",
        "workflow",
        "Decision",
        "Reason",
        "First read",
        "PR #",
        "merge",
    ):
        assert forbidden not in text, forbidden


def test_phone_layout_checker_accepts_sample_report(client):
    html = client.get("/sample-report").text
    css = STYLE.read_text(encoding="utf-8")

    assert layout.check_page(html, css) == []


def test_phone_layout_checker_catches_fixed_width():
    html = (
        '<html><head><meta name="viewport" content="width=device-width">'
        "</head><body><p>ok</p></body></html>"
    )
    css = ".x { width: 900px; }"

    problems = layout.check_page(html, css)

    assert any("width 900px" in item for item in problems), problems


PHONE_HTML = (
    '<html><head><meta name="viewport" content="width=device-width">'
    "</head><body><p>ok</p></body></html>"
)
PHONE_CSS = "body { overflow-wrap: anywhere; box-sizing: border-box; }"


def test_phone_layout_checker_catches_missing_viewport_and_safety_rules():
    missing_viewport = layout.check_page("<html><body><p>ok</p></body></html>", PHONE_CSS)
    assert any("viewport" in item for item in missing_viewport), missing_viewport

    missing_wrap = layout.check_page(PHONE_HTML, "body { box-sizing: border-box; }")
    assert any("overflow-wrap" in item for item in missing_wrap), missing_wrap

    missing_box = layout.check_page(PHONE_HTML, "body { overflow-wrap: anywhere; }")
    assert any("box-sizing" in item for item in missing_box), missing_box


@pytest.mark.parametrize(
    "declaration, expected",
    [
        (".x { min-width: 600px; }", "min-width 600px"),
        (".x { white-space: nowrap; }", "white-space nowrap"),
        (".x { white-space: pre; }", "white-space pre"),
        (".x { overflow-x: auto; }", "overflow-x auto"),
        (".x { overflow-x: scroll; }", "overflow-x scroll"),
    ],
)
def test_phone_layout_checker_catches_bad_css_declarations(declaration, expected):
    problems = layout.check_page(PHONE_HTML, PHONE_CSS + " " + declaration)

    assert expected in problems, problems


def test_phone_layout_checker_catches_width_without_trailing_semicolon():
    problems = layout.check_page(PHONE_HTML, PHONE_CSS + " .x { width: 900px }")

    assert "width 900px" in problems, problems


def test_phone_layout_checker_catches_long_word_table_and_inline_width():
    long_word = "a" * 60
    long_html = PHONE_HTML.replace("<p>ok</p>", "<p>%s</p>" % long_word)
    long_problems = layout.check_page(long_html, PHONE_CSS)
    assert any("long unbroken word" in item for item in long_problems), long_problems

    for tag in ("table", "pre"):
        tag_html = PHONE_HTML.replace(
            "<p>ok</p>", "<%s>ok</%s>" % (tag, tag)
        )
        tag_problems = layout.check_page(tag_html, PHONE_CSS)
        assert "element can overflow: %s" % tag in tag_problems, tag_problems

    inline_html = PHONE_HTML.replace(
        "<p>ok</p>", '<p style="width: 900px">ok</p>'
    )
    inline_problems = layout.check_page(inline_html, PHONE_CSS)
    assert "inline width 900px" in inline_problems, inline_problems


def test_phone_layout_command_fails_when_page_cannot_be_read(monkeypatch):
    def broken(url):
        raise OSError("offline")

    monkeypatch.setattr(layout, "fetch", broken)
    lines = []

    status = layout.main(["http://127.0.0.1:9"], out=lines.append)

    assert status == 1
    assert lines[0].startswith("FAIL Phone layout: could not read the page"), lines


def test_phone_layout_command_fails_on_bad_page(monkeypatch):
    def fake_fetch(url):
        if url.endswith("/sample-report"):
            return "<html><body><p>%s</p></body></html>" % ("a" * 60)
        return PHONE_CSS

    monkeypatch.setattr(layout, "fetch", fake_fetch)
    lines = []

    status = layout.main(["http://127.0.0.1:9"], out=lines.append)

    assert status == 1, lines
    assert any(line.startswith("FAIL Phone layout:") for line in lines), lines

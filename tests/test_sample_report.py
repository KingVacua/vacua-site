"""Tests for the public sample report page and its phone-width check."""
import importlib.util
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app import dates, main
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
    for check in SAMPLE_REPORT["checks"]:
        assert check in answer.text
    assert SAMPLE_REPORT["checked"] in answer.text
    for item in SAMPLE_REPORT["counts"]:
        assert "%s: %s" % (item["level"], item["count"]) in answer.text
    assert len(SAMPLE_REPORT["findings"]) == 3
    for finding in SAMPLE_REPORT["findings"]:
        assert "File %s, line %s." % (finding["file"], finding["line"]) in answer.text
        assert "%s: %s" % (finding["level"], finding["title"]) in answer.text
    assert SAMPLE_REPORT["fix_first"] in answer.text
    assert SAMPLE_REPORT["clean_findings"] in answer.text
    assert SAMPLE_REPORT["clean_fix"] in answer.text
    assert SAMPLE_REPORT["monthly_line"] in answer.text
    assert "noindex" not in answer.headers.get("x-robots-tag", "").lower()


def test_sample_report_has_every_section_the_real_report_has(client):
    html = client.get("/sample-report").text

    for heading in (
        "What was checked",
        "Counts by severity",
        "The three worst findings",
        "What to fix first and why",
        "When no problems are found",
        "What you get each month",
    ):
        assert heading in html, heading
    assert {item["level"] for item in SAMPLE_REPORT["counts"]} == {
        "High",
        "Medium",
        "Low",
        "Total",
    }
    total = SAMPLE_REPORT["counts"][-1]["count"]
    assert total == sum(
        item["count"] for item in SAMPLE_REPORT["counts"] if item["level"] != "Total"
    )
    assert SAMPLE_REPORT["checks"]
    assert "files read" in SAMPLE_REPORT["checked"].lower()
    assert CONTENT["pricing"]["price"] in html
    assert CONTENT["pricing"]["note"] in html
    assert CONTENT["pricing"]["cta"] in html
    assert "advice" in html.lower()


def test_sample_report_page_shows_no_internal_names(client):
    html = client.get("/sample-report").text.lower()

    for forbidden in (
        "workflow",
        "github.com",
        "kingvacua",
        "pre-push-audit",
        "stocks-financial",
        "apollyon",
        "buffy",
        "freebuff",
        ".github/",
        ".yml",
        "scripts/",
        "app/",
        "acme/widgets",
        "example-owner",
        "2026-12-16",
        "commit",
        "token",
        "key",
        "note",
        "fixed",
    ):
        assert forbidden not in html, forbidden


def test_sample_report_page_has_no_more_than_stated_facts(client):
    html = client.get("/sample-report").text
    allowed = {"·"}
    for value in CONTENT["sample_report"].values():
        if isinstance(value, str):
            allowed.add(value)
    for value in CONTENT["pricing"].values():
        if isinstance(value, str):
            allowed.add(value)
    for value in CONTENT["first_visit"]["strip"].values():
        if isinstance(value, str):
            allowed.add(value)
    for value in SAMPLE_REPORT.values():
        if isinstance(value, str):
            allowed.add(value)
        elif isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, str):
                    allowed.add(item)
    allowed.update(SAMPLE_REPORT["checks"])
    allowed.add("See what I check")
    for item in SAMPLE_REPORT["counts"]:
        allowed.add("%s: %s" % (item["level"], item["count"]))
    for finding in SAMPLE_REPORT["findings"]:
        allowed.add("File %s, line %s." % (finding["file"], finding["line"]))
        allowed.add("%s: %s" % (finding["level"], finding["title"]))
    allowed.add(CONTENT["sample_report"]["last_updated_label"])
    allowed.add(dates.LAST_UPDATED)
    allowed.add(
        "%s %s" % (CONTENT["sample_report"]["last_updated_label"], dates.LAST_UPDATED)
    )
    for result in main.sample_report.validate()["check_results"]:
        line = "%s: %s" % (result["status"], result["check"])
        if result["line"]:
            line += " \u2014 " + result["line"]
        allowed.add(line)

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
        "Buffy",
        "Freebuff",
        "Apollyon",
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
        "acme/widgets",
        "example-owner",
    ):
        assert forbidden not in text, forbidden


def test_phone_layout_checker_accepts_sample_report(client):
    html = client.get("/sample-report").text
    css = STYLE.read_text(encoding="utf-8")

    assert layout.check_page(html, css) == []


def test_phone_layout_checker_fails_when_one_rendered_element_is_widened(client):
    html = client.get("/services").text.replace(
        "</main>", '<div style="width: 900px">Too wide</div></main>'
    )
    lines = []

    status = layout.run(
        out=lines.append,
        pages=[layout.Page("page: /services widened", "/services", html)],
        answers=[],
        css=STYLE.read_text(encoding="utf-8"),
    )

    assert status == 1, lines
    assert any(
        "page=page: /services widened" in line
        and "inline width 900px" in line
        for line in lines
    ), lines


def test_phone_layout_checker_catches_long_word_in_plain_answer():
    problems = layout.check_answer(
        layout.FormAnswer("answer: test", "a" * 60)
    )

    assert any("long unbroken word" in item for item in problems), problems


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

    missing_wrap = layout.check_page(PHONE_HTML, "body { overflow-wrap: anywhere; box-sizing: border-box; }")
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


def test_phone_layout_command_fails_when_pages_cannot_render(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(layout, "render_site", broken)
    lines = []

    status = layout.run(
        out=lines.append,
        pages=[layout.Page("page: /services widened", "/services", html)],
        answers=[],
        css=STYLE.read_text(encoding="utf-8"),
    )

    assert status == 1, lines
    assert lines[0].startswith("FAIL Phone layout: could not render the pages"), lines


def test_real_site_passes_phone_layout_check_with_all_public_states():
    answer = subprocess.run(
        [sys.executable, str(LAYOUT_SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stdout.startswith("PASS Phone layout:"), answer.stdout
    assert "FAIL" not in answer.stdout
    match = re.search(
        r"PASS Phone layout: (\d+) pages and (\d+) form answers checked",
        answer.stdout,
    )
    assert match, answer.stdout
    assert int(match.group(1)) >= 25
    assert int(match.group(2)) >= 13


def test_phone_layout_page_list_matches_real_public_routes():
    with layout.check_environment():
        client = TestClient(main.app)
        pages, answers = layout.render_site(
            client, main, main.store, main.tokens
        )

    rendered_paths = {urlsplit(page.url).path for page in pages}
    real_routes = {
        route.path
        for route in main.app.routes
        if "GET" in (getattr(route, "methods", None) or set())
        and getattr(route, "path", "") in main.PUBLIC_PAGES
    }
    assert real_routes == set(main.PUBLIC_PAGES)
    assert real_routes <= rendered_paths
    assert set(layout.public_page_paths(main)) == real_routes

    urls = {page.url for page in urls}
    for url in (
        "/?joined=1&mail=sent",
        "/?error=expired",
        "/?error=link",
        "/?already=1",
        "/leave",
        "/no-such-page",
    ):
        assert url in urls, url
    assert any(url.startswith("/leave?token=") for url in urls)

    labels = {answer.label for answer in answers}
    for label in (
        "waitlist answer: bad_form",
        "waitlist answer: too_big",
        "waitlist answer: too_long",
        "waitlist answer: too_many",
        "services answer: bad_form",
        "services answer: too_big",
        "services answer: too_long",
        "services answer: name",
        "services answer: email",
        "services answer: repository",
        "services answer: sent",
        "services answer: too_many",
        "services answer: unavailable",
    ):
        assert label in labels, label

"""Tests for the plain /fix/ library, its index, links and public checks."""
from __future__ import annotations

import html as html_lib
import importlib.util
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import fix_pages, main
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
checker_spec = importlib.util.spec_from_file_location(
    "public_words_check_fix_library", ROOT / "scripts" / "public_words_check.py"
)
checker = importlib.util.module_from_spec(checker_spec)
sys.modules[checker_spec.name] = checker
checker_spec.loader.exec_module(checker)

KINDS = ("schedule", "test", "cost", "deploy", "timing")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.in_fix_related = False
        self.related = []

    def handle_starttag(self, tag, attrs):
        values = {key: (value or "") for key, value in attrs}
        if "fix-related" in values.get("class", ""):
            self.in_fix_related = True
        if tag == "a":
            href = values.get("href", "")
            self.links.append(href)
            if self.in_fix_related:
                self.related.append(href)

    def handle_endtag(self, tag):
        if tag == "section" and self.in_fix_related:
            self.in_fix_related = False


def parsed_links(html):
    parser = LinkParser()
    parser.feed(html)
    return parser


def test_fix_library_has_twelve_records_across_five_kinds():
    assert len(fix_pages.PAGES) == 12
    assert len({record["slug"] for record in fix_pages.PAGES}) == 12
    assert tuple(kind for kind, _label in fix_pages.GROUPS) == KINDS
    assert {record["kind"] for record in fix_pages.PAGES} == set(KINDS)
    for record in fix_pages.PAGES:
        assert record["kind"] in KINDS
        assert len(record["related"]) == 2
        assert len(set(record["related"])) == 2
        assert record["slug"] not in record["related"]
        for field in ("see", "causes", "steps", "proof"):
            assert record[field], (record["slug"], field)


def test_every_record_builds_a_page_with_every_required_block(client):
    blocks = fix_pages.INDEX["blocks"]
    for record in fix_pages.PAGES:
        path = "/fix/" + record["slug"]
        answer = client.get(path)
        assert answer.status_code == 200, path
        html = answer.text
        plain_html = html_lib.unescape(html)
        html_check = re.sub(
            r'<script\b[^>]*src\s*=\s*["\']?/static/theme\.js["\']?[^>]*>.*?</script>|<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>.*?</script>|<script\b[^>]*>.*?ad_consent.*?</script>',
            "",
            html.lower(),
            flags=re.S,
        )
        assert "<script" not in html_check, path

        for field in ("see", "causes", "steps", "proof"):
            assert f"<h2>{blocks[field]}</h2>" in html, (path, field)
            for line in record[field]:
                assert line in plain_html, (path, field, line)
        assert blocks["scan_heading"] in html, path
        assert blocks["scan_body"] in html, path
        assert (
            f'<a class="button" href="{CONTENT["pricing"]["cta_href"]}">'
            f'{CONTENT["pricing"]["cta"]}</a>'
        ) in html, path
        assert record["symptom"] in html, path
        assert record["heading"] in html, path
        assert record["lead"] in html, path


def test_index_lists_all_twelve_symptoms_grouped_by_kind(client):
    answer = client.get("/fix")
    assert answer.status_code == 200
    html = answer.text
    html_check = re.sub(
        r'<script\b[^>]*src\s*=\s*["\']?/static/theme\.js["\']?[^>]*>.*?</script>|<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>.*?</script>|<script\b[^>]*>.*?ad_consent.*?</script>',
        "",
        html.lower(),
        flags=re.S,
    )
    assert "<script" not in html_check

    sections = re.findall(
        r'<section class="content-section">\s*<h2>(.*?)</h2>(.*?)</section>',
        html,
        re.S,
    )
    assert len(sections) == len(KINDS)
    by_label = {label: body for label, body in sections}
    total_links = 0
    for kind, label in fix_pages.GROUPS:
        assert label in by_label, label
        body = by_label[label]
        expected = [record for record in fix_pages.PAGES if record["kind"] == kind]
        links = re.findall(r'<a href="(/fix/[^"]+)">(.*?)</a>', body)
        assert {
            href for href, _text in links
        } == {"/fix/" + record["slug"] for record in expected}, kind
        for record in expected:
            link = '<a href="/fix/%s">%s</a>' % (record["slug"], record["symptom"])
            assert link in body, (kind, record["slug"])
        total_links += len(links)
    assert total_links == 12

    home = client.get("/").text
    assert CONTENT["home"]["heading"] in home
    guides = parsed_links(client.get("/guides").text).links
    assert "/fix" in guides
    faqs = parsed_links(client.get("/faq").text).links
    assert "/fix" in faqs


def test_related_links_point_to_real_fix_pages(client):
    slugs = {record["slug"] for record in fix_pages.PAGES}
    for record in fix_pages.PAGES:
        path = "/fix/" + record["slug"]
        page = parsed_links(client.get(path).text)
        assert len(page.related) == 2, (path, page.related)
        assert set(page.related) == {
            "/fix/" + target for target in record["related"]
        }, path
        for href in page.related:
            assert href[len("/fix/"):] in slugs, (path, href)
            assert href != path, path
            assert client.get(href).status_code == 200, href


def test_sitemap_and_web_check_lists_include_all_fix_pages(client):
    sitemap = client.get("/sitemap.xml").text
    assert "<loc>http://testserver/fix</loc>" in sitemap
    for record in fix_pages.PAGES:
        assert "http://testserver/fix/%s" % record["slug"] in sitemap
    labels = {label for label, _page, _template, _context in checker.public_page_specs()}
    assert "page: fix index" in labels
    for record in fix_pages.PAGES:
        assert "page: fix " + record["slug"] in labels


def test_public_words_phone_layout_and_accessibility_pass_on_new_pages():
    scripts = (
        "scripts/public_words_check.py",
        "scripts/check_phone_layout.py",
        "scripts/a11y_check.py",
    )
    for script in scripts:
        answer = subprocess.run(
            [sys.executable, str(ROOT / script)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert answer.returncode == 0, (script, answer.stdout + answer.stderr)
        assert "FAIL" not in answer.stdout, (script, answer.stdout)
        assert answer.stdout.startswith("PASS"), (script, answer.stdout)

    pages = dict(checker.render_public_pages())
    entries = checker.active_allow_entries()
    used = set()
    for label, _page, template, _context in checker.public_page_specs():
        if template not in ("fix_index.html", "fix_page.html"):
            continue
        found = checker.find_banned_words(pages[label], entries, label, used)
        assert found == [], (label, found)

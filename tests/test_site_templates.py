"""Tests for the shared layout, one pricing source, sample page and meta data."""
from __future__ import annotations

import copy
import importlib.util
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, sample_report, structured_data
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app" / "templates"
CHECKER_SCRIPT = ROOT / "scripts" / "public_words_check.py"
HEADER_RE = re.compile(r'<header class="site-header".*?</header>', re.S)
FOOTER_RE = re.compile(r"<footer>.*?</footer>", re.S)
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input",
             "link", "meta", "param", "source", "track", "wbr"}


def load_checker():
    spec = importlib.util.spec_from_file_location(
        "public_words_check_tpl", CHECKER_SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def extract(pattern, html, label):
    found = pattern.findall(html)
    assert len(found) == 1, (label, len(found))
    return found[0]


def _normalize_snippet(value):
    value = re.sub(r">\s+<", "><", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def test_every_public_page_uses_the_same_header_and_footer(client):
    pages = []
    for path in main.PUBLIC_PAGES:
        answer = client.get(path)
        assert answer.status_code == 200, path
        pages.append((path, answer.text))
    for path in ("/no-such-page", "/leave"):
        answer = client.get(path)
        pages.append((path, answer.text))

    headers = set()
    footers = set()
    for path, html in pages:
        assert html.count("<header") == 1, path
        assert html.count("<footer") == 1, path
        assert html.count("<nav") == 1, path
        header = _normalize_snippet(extract(HEADER_RE, html, path))
        footer = _normalize_snippet(extract(FOOTER_RE, html, path))
        assert 'class="site-name" href="/"' in header
        assert CONTENT["site"]["name"] in header
        assert 'class="button" href="%s"' % CONTENT["site"]["game_link"]["href"] in header
        assert ">%s</a>" % CONTENT["site"]["game_link"]["label"] in header
        for item in CONTENT["site"]["nav"]:
            assert 'href="%s"' % item["href"] in header, (path, item)
            assert item["label"] in header, (path, item)
        assert CONTENT["site"]["footer_promise"] in footer, path
        assert 'href="%s"' % CONTENT["site"]["contact_href"] in footer, path
        assert CONTENT["site"]["contact_label"] in footer, path
        assert CONTENT["site"]["footer"] in footer
        headers.add(header)
        footers.add(footer)

    assert len(headers) <= 2
    assert len(footers) == 1


def test_no_page_carries_its_own_header_or_footer_copy():
    for path in sorted(TEMPLATES.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        assert "<header" not in text, path.name
        assert "<footer" not in text, path.name
        if path.name != "base.html":
            assert '{% extends "base.html" %}' in text, path.name

    assert "<header" in (TEMPLATES / "partials" / "header.html").read_text(
        encoding="utf-8"
    )
    assert "<footer" in (TEMPLATES / "partials" / "footer.html").read_text(
        encoding="utf-8"
    )
    for path in TEMPLATES.rglob("*.html"):
        if "partials" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        assert "<header" not in text and "<footer" not in text, path.name


def test_private_pages_share_the_layout_and_stay_out_of_search(client):
    status_html = main.templates.env.get_template("status.html").render(
        audit={
            "repository": "sample-app",
            "status": "Not started",
            "changed": "2026-01-01",
            "report_url": "",
        }
    )

    home_html = client.get("/").text
    assert '<header class="site-header">' in status_html
    assert 'class="site-name" href="/"' in status_html
    for item in CONTENT["site"]["nav"]:
        assert 'href="%s"' % item["href"] in status_html
    assert extract(FOOTER_RE, status_html, "status") == extract(
        FOOTER_RE, home_html, "home"
    )
    assert '<meta name="robots" content="noindex, nofollow">' in status_html
    assert "itemscope" not in status_html
    assert "canonical" not in status_html
    assert 'property="og:' not in status_html


def test_the_price_number_appears_in_one_place_in_code():
    hits = []
    for path in sorted((ROOT / "app").rglob("*")):
        if path.suffix not in (".py", ".html", ".css", ".js"):
            continue
        if "__pycache__" in path.parts:
            continue
        for line_no, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1
        ):
            if "9.77" in line:
                hits.append(
                    (path.relative_to(ROOT).as_posix(), line_no, line.strip())
                )

    assert len(hits) == 4, hits
    path, _line_no, line = hits[0]
    assert path == "app/content.py"
    assert line == '"price": "$9.77 a month for each repository",'
    assert CONTENT["pricing"]["price"] == "$9.77 a month for each repository"


def test_every_price_appearance_uses_the_one_pricing_block(client):
    price = CONTENT["pricing"]["price"]
    note = CONTENT["pricing"]["note"]
    cta = CONTENT["pricing"]["cta"]
    href = CONTENT["pricing"]["cta_href"]
    link = '<a class="button" href="%s">%s</a>' % (href, cta)

    for path in ("/services", "/sample-report", "/services/sample",
                 "/sample-work", "/faq"):
        html = client.get(path).text
        assert 'class="pricing"' in html, path
        assert html.count(price) == 1, path
        assert note in html, path
        assert link in html, path


def test_one_price_edit_changes_every_place(client, monkeypatch):
    changed = copy.deepcopy(CONTENT)
    changed["pricing"]["price"] = "$24.00 a month for each repository"
    monkeypatch.setitem(main.templates.env.globals, "content", changed)

    for path in ("/services", "/sample-report", "/sample-work"):
        html = client.get(path).text
        assert "$24.00 a month for each repository" in html, path
        assert "9.77" not in html, path

    offer = find_item(parse_microdata(client.get("/services").text), "Offer")
    assert offer["props"]["price"] == ["24.00"]


def test_new_sample_page_shows_checked_found_fixed_and_cost(client):
    html = client.get("/sample-work").text
    main_html = html.split("<main", 1)[1].split("</main>", 1)[0]

    for heading in (
        CONTENT["sample_work"]["checked_heading"],
        CONTENT["sample_work"]["found_heading"],
        CONTENT["sample_work"]["fixed_heading"],
        CONTENT["sample_work"]["cost_heading"],
    ):
        assert heading in main_html, heading
    for check in sample_report.SAMPLE_REPORT["checks"]:
        assert check in main_html
    assert sample_report.SAMPLE_REPORT["checked"] in main_html
    for finding in sample_report.SAMPLE_REPORT["findings"]:
        assert finding["title"] in main_html
    for line in CONTENT["sample_work"]["fixed"]:
        assert line in main_html
    assert CONTENT["pricing"]["price"] in main_html
    assert CONTENT["pricing"]["note"] in main_html
    assert CONTENT["pricing"]["cta"] in main_html
    lowered = main_html.lower()
    for forbidden in ("kingvacua", "vacua-site", "pre-push-audit", "@"):
        assert forbidden not in lowered, forbidden
    services_html = client.get("/services").text
    assert 'href="/sample-report"' in services_html
    report_html = client.get("/sample-report").text
    assert 'href="/sample-work"' in report_html


def test_public_pages_show_no_internal_word_or_repo_link():
    pages = checker.render_public_pages()
    names = [name for name, _ in pages]
    assert "page: what you get" in names
    assert "page: sample work" not in names
    entries = checker.active_allow_entries()
    used = set()
    assert checker.scan(pages, entries, used) == []
    assert checker.direction_findings(pages) == []
    for name, html in pages:
        assert checker.find_banned_words(html, entries, name, used) == [], name
        for word in ("github.com", "KingVacua", "vacua-site", "pre-push-audit"):
            assert word.lower() not in html.lower(), (name, word)
        assert not re.search(
            r"https?://(?:www\.)?(?:github|gitlab|bitbucket|codeberg)\.[\w.-]+/\S+",
            html,
            re.I,
        ), name
    sample = checker.scan(
        [("page: what you get", "<p>https://github.com/KingVacua/vacua-site</p>")]
    )
    assert sample, "the public words check must catch a repo link"


class HeadReader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.title = []
        self.meta = []
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        if tag == "title":
            self.in_title = True
        elif tag == "meta":
            self.meta.append(values)
        elif tag == "script":
            self.scripts.append(values)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)


class MicrodataParser(HTMLParser):
    """Small schema.org microdata reader for itemscope/itemprop markup."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.current = None
        self.stack = []

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        opened = False
        previous = None
        if "itemscope" in values:
            kind = values.get("itemtype", "").rstrip("/").rsplit("/", 1)[-1]
            item = {"type": kind, "props": {}}
            if self.current is not None and "itemprop" in values:
                prop = values["itemprop"]
                self.current["props"].setdefault(prop, []).append(item)
            else:
                self.items.append(item)
            previous = self.current
            self.current = item
            opened = True
        elif "itemprop" in values and self.current is not None:
            if tag == "meta":
                prop = values["itemprop"]
                self.current["props"].setdefault(prop, []).append(
                    values.get("content", "")
                )
        if tag not in VOID_TAGS:
            self.stack.append((tag, opened, previous))

    def handle_endtag(self, tag):
        while self.stack:
            open_tag, opened, previous = self.stack.pop()
            if opened:
                self.current = previous
            if open_tag == tag:
                break


def parse_microdata(html):
    parser = MicrodataParser()
    parser.feed(html)
    return parser.items


def find_item(items, kind):
    found = []

    def walk(item):
        if item["type"] == kind:
            found.append(item)
        for values in item["props"].values():
            for value in values:
                if isinstance(value, dict):
                    walk(value)

    for item in items:
        walk(item)
    assert found, kind
    return found[0]


def test_meta_titles_descriptions_and_structured_data_are_plain_and_true(client):
    titles = []
    descriptions = []
    for path in main.PUBLIC_PAGES:
        html = client.get(path).text
        reader = HeadReader()
        reader.feed(html)
        title = "".join(reader.title).strip()
        meta = {
            item.get("property", item.get("name", "")): item.get("content", "")
            for item in reader.meta
        }
        assert title and CONTENT["site"]["name"] in title, path
        assert meta.get("description", "").strip(), path
        titles.append(title)
        descriptions.append(meta["description"])
        html_for_script_check = re.sub(
            r'<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>.*?</script>',
            "",
            html.lower(),
            flags=re.S,
        )
        html_for_script_check = re.sub(
            r'<script\b[^>]*src\s*=\s*["\']?/static/theme\.[0-9a-f]{6}\.js["\']?[^>]*>.*?</script>|<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>.*?</script>|<script\b[^>]*>.*?ad_consent.*?</script>',
            "",
            html_for_script_check,
            flags=re.S,
        )
        assert "<script" not in html_for_script_check, path
        items = parse_microdata(html)
        site = find_item(items, "WebSite")
        assert site["props"]["name"] == [CONTENT["site"]["name"]], path
        assert site["props"]["url"] == ["https://vacuainterval.com/"], path
        if path in ("/services", "/sample-report", "/services/sample",
                    "/sample-work", "/faq"):
            service = find_item(items, "Service")
            offer = find_item(items, "Offer")
            assert service["props"]["name"] == [CONTENT["site"]["service_name"]]
            assert service["props"]["serviceType"] == [
                CONTENT["site"]["service_name"]
            ]
            assert service["props"]["offers"][0] is offer
            assert offer["props"]["price"] == ["9.77"]
            assert offer["props"]["priceCurrency"] == ["USD"]
            assert offer["props"]["url"] == ["HTTPS://vacuainterval.com/services"]
            assert offer["props"]["availability"] == [
                "HTTPS://schema.org/InStock"
            ]
    assert len(set(titles)) == len(titles)
    assert len(set(descriptions)) == len(descriptions)


def test_structured_data_price_comes_from_the_pricing_line():
    amount, currency = structured_data.price_parts(
        "$9.77 a month for each repository"
    )
    assert (amount, currency) == ("9.77", "USD")
    assert structured_data.price_parts("no number here") == ("", "USD")

    data = structured_data.build(CONTENT)
    assert data["site_name"] == CONTENT["site"]["name"]
    assert data["site_url"] == "https://vacuainterval.com/"
    assert data["service_name"] == CONTENT["site"]["service_name"]
    assert data["offer_url"] == "HTTPS://vacuainterval.com/services"
    assert data["price"] == "9.77"
    assert data["price_currency"] == "USD"
    assert data["availability"] == "HTTPS://schema.org/InStock"
    assert data["website_type"] == "HTTPS://schema.org/WebSite"
    assert data["service_type"] == "HTTPS://schema.org/Service"
    assert data["offer_type"] == "HTTPS://schema.org/Offer"

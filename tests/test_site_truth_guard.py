"""Tests for the site truth guard, one fact source, search files and share meta."""
from __future__ import annotations

import copy
import importlib.util
import re
import sys
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app import dates, fix_pages, fixes_data, guides, limits, main, sample_report
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
GUARD_SCRIPT = ROOT / "scripts" / "truth_guard.py"
WORDS_SCRIPT = ROOT / "scripts" / "public_words_check.py"
SITEMAP_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
HTML_RAW_BUDGET = 7150
HTML_GZIP_BUDGET = 2500

PAGE_CONTENT_KEYS = {
    "/": "home",
    "/universe": "universe",
    "/novel": "novel",
    "/game": "game",
    "/services": "services",
    "/report": "report",
    "/pack": "pack",
    "/checks": "checks",
    "/services/sample": "services_sample",
    "/sample-report": "sample_report",
    "/sample-work": "sample_work",
    "/faq": "faq",
    "/limits": "limits",
    "/privacy": "privacy",
    "/terms": "terms",
    "/contact": "contact",
    "/read": "read",
    "/productions": "productions",
}


def load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


truth_guard = load_script("truth_guard_test", GUARD_SCRIPT)
checker = load_script("public_words_check_truth", WORDS_SCRIPT)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def render_pages(content):
    env = checker.template_env()
    pages = []
    for path, template in main.PAGE_ROUTES:
        context = {}
        if template == "fix_page.html":
            context["fix_page"] = fix_pages.page(path[len("/fix/"):])
        if template == "guide.html":
            context["guide"] = guides.page(path[len("/guides/"):])
        if template == "fixes.html" and path != "/fixes":
            context["fixes_entry"] = fixes_data.page(path[len("/fix/"):])
        html = env.get_template(template).render(
            page_path=path,
            state="form",
            error="",
            count=None,
            panel=None,
            content=content,
            **context,
        )
        pages.append((path, html))
    return pages


def shown_date():
    return datetime.strptime(dates.LAST_UPDATED, "%B %d, %Y").date()


def evaluate(pages, content=None, fix_module=None):
    return truth_guard.evaluate(
        pages,
        CONTENT if content is None else content,
        limits,
        sample_report.report(),
        shown_date(),
        shown_date(),
        fix_module,
    )


class HeadParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.title = []
        self.meta = {}
        self.links = {}

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        if tag == "title":
            self.in_title = True
        elif tag == "meta":
            key = values.get("property") or values.get("name")
            if key:
                self.meta[key] = values.get("content", "")
        elif tag == "link":
            rel = values.get("rel")
            if rel:
                self.links[rel] = values.get("href", "")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)


def parse_head(html):
    parser = HeadParser()
    parser.feed(html)
    return "".join(parser.title), parser.meta, parser.links


def test_one_price_and_cancel_edit_changes_every_public_page(client, monkeypatch):
    changed = copy.deepcopy(CONTENT)
    changed["pricing"]["price"] = "$24.00 a month for each repository"
    changed["pricing"]["note"] = "Stop any time."
    changed["pricing"]["price_lines"] = ()
    monkeypatch.setitem(main.templates.env.globals, "content", changed)
    pricing_paths = {
        "/services",
        "/sample-report",
        "/services/sample",
        "/sample-work",
        "/faq",
    }

    for path in main.PUBLIC_PAGES:
        if path == "/":
            continue
        html = client.get(path).text
        assert "9.77" not in html, path
        assert "Cancel any time" not in html, path
        if path in pricing_paths:
            assert "$24.00 a month for each repository" in html, path
            assert "Stop any time." in html, path


def test_price_and_cancel_each_have_one_source_in_app_code():
    cancel_hits = []
    price_hits = []
    for path in sorted((ROOT / "app").rglob("*")):
        if path.suffix not in (".py", ".html", ".css", ".js"):
            continue
        if "__pycache__" in path.parts:
            continue
        for line_no, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1
        ):
            if "Cancel any time" in line:
                cancel_hits.append(
                    (path.relative_to(ROOT).as_posix(), line_no, line.strip())
                )
            if "9.77" in line:
                price_hits.append(
                    (path.relative_to(ROOT).as_posix(), line_no, line.strip())
                )

    assert len(cancel_hits) == 2, cancel_hits
    assert cancel_hits[0][0] == "app/content.py"
    assert cancel_hits[0][2] == '"note": "Cancel any time.",'
    assert len(price_hits) == 4, price_hits
    assert price_hits[0][0] == "app/content.py"


def test_truth_guard_passes_on_the_current_site():
    lines = []
    status = truth_guard.run(out=lines.append, today=shown_date())

    assert status == 0, lines
    assert any(line.startswith("PASS: site truth and dates ok") for line in lines)
    assert not any(line.startswith("FAIL:") for line in lines)


def test_drift_removing_a_claimed_report_section_fails_with_one_line():
    pages = dict(render_pages(CONTENT))
    html = pages["/sample-report"]
    pages["/sample-report"] = re.sub(
        r"<section>\s*<h2>Counts by severity</h2>.*?</section>",
        "",
        html,
        count=1,
        flags=re.S,
    )
    failures, _warnings = evaluate(list(pages.items()))

    assert len(failures) == 1, failures
    assert failures[0].startswith("FAIL: /sample-report:")
    assert 'report section "Counts by severity"' in failures[0]


def test_drift_faq_answer_contradicting_limits_fails_with_one_line():
    changed = copy.deepcopy(CONTENT)
    for item in changed["faq"]["questions"]:
        if item["q"] == "What do the 30 days of watching cover?":
            item["a"] = item["a"].replace("30 days", "60 days")
    pages = render_pages(changed)
    failures, _warnings = evaluate(pages, changed)

    assert len(failures) == 1, failures
    assert failures[0].startswith("FAIL: /faq:")
    assert "What do the 30 days of watching cover?" in failures[0]
    assert "A month of watching is 30 days for one repository." in failures[0]


def test_drift_unbacked_feature_claim_on_a_public_page_fails_with_one_line():
    pages = render_pages(CONTENT)
    pages.append(
        (
            "/extra",
            "<!doctype html><html><body><main>"
            "<h1>Extra</h1><p>I also deploy your app.</p>"
            "</main></body></html>",
        )
    )
    failures, _warnings = evaluate(pages)

    assert len(failures) == 1, failures
    assert failures[0].startswith("FAIL: /extra:")
    assert 'feature claim "I also deploy your app."' in failures[0]


def test_drift_dropping_the_not_a_customer_label_fails_with_one_line():
    changed = copy.deepcopy(CONTENT)
    changed["sample_report"]["sample_note"] = (
        "Sample repository only. This is a sample report."
    )
    pages = render_pages(changed)
    failures, _warnings = evaluate(pages, changed)

    assert len(failures) == 1, failures
    assert failures[0].startswith("FAIL: /sample-report:")
    assert 'sample label "not a customer"' in failures[0]


def test_drift_removing_a_fix_block_fails_with_a_line_naming_the_page():
    pages = dict(render_pages(CONTENT))
    html = pages["/fix/flaky-timeout"]
    pages["/fix/flaky-timeout"] = re.sub(
        r'<section class="content-section">\s*<h2>How to prove it is fixed</h2>.*?</section>',
        "",
        html,
        count=1,
        flags=re.S,
    )
    failures, _warnings = evaluate(list(pages.items()))

    assert failures, "a missing fix block must fail"
    assert all(line.startswith("FAIL: /fix/flaky-timeout:") for line in failures), failures
    assert any('block "How to prove it is fixed"' in line for line in failures), failures


def test_drift_broken_related_fix_record_fails_with_one_line():
    records = [dict(record) for record in fix_pages.PAGES]
    records[0]["related"] = ("no-such-fix", records[0]["related"][1])
    fake = type(
        "FakeFixPages",
        (),
        {
            "PAGES": tuple(records),
            "GROUPS": fix_pages.GROUPS,
            "INDEX": fix_pages.INDEX,
            "grouped": staticmethod(fix_pages.grouped),
        },
    )
    failures, _warnings = evaluate(render_pages(CONTENT), fix_module=fake)

    assert len(failures) == 1, failures
    assert failures[0].startswith("FAIL: /fix/scheduled-workflow-never-runs:")
    assert 'related link "/fix/no-such-fix"' in failures[0]


def test_drift_invented_number_or_fast_fix_promise_on_a_fix_page_fails():
    records = [dict(record) for record in fix_pages.PAGES]
    records[0]["lead"] = "I fix this in 2 hours for 400 teams."
    fake = type(
        "FakeFixPages",
        (),
        {
            "PAGES": tuple(records),
            "GROUPS": fix_pages.GROUPS,
            "INDEX": fix_pages.INDEX,
            "grouped": staticmethod(fix_pages.grouped),
        },
    )
    failures, _warnings = evaluate(render_pages(CONTENT), fix_module=fake)
    lines = [line for line in failures if line.startswith("FAIL: /fix/scheduled-workflow-never-runs:")]

    assert any('number "2"' in line for line in lines), failures
    assert any('number "400"' in line for line in lines), failures
    assert any('fix promise "fix this in 2 hours"' in line for line in lines), failures


def test_staleness_fails_when_a_fix_page_has_a_newer_date():
    pages = dict(render_pages(CONTENT))
    pages["/fix/flaky-timeout"] = pages["/fix/flaky-timeout"].replace(
        "</main>",
        "<p>Changed January 3, 2027.</p></main>",
    )
    failures, _warnings = truth_guard.check_staleness(
        pages, date(2027, 1, 2), date(2027, 1, 2)
    )

    assert failures == [
        "FAIL: /fix/flaky-timeout: content date 2027-01-03 is newer than Last updated 2027-01-02"
    ], failures


def test_staleness_fails_when_page_text_has_a_newer_date_than_last_updated():
    pages = dict(render_pages(CONTENT))
    pages["/faq"] = pages["/faq"].replace(
        "</main>",
        "<p>Changed January 3, 2027.</p></main>",
    )
    failures, _warnings = truth_guard.check_staleness(
        pages, date(2027, 1, 2), date(2027, 1, 2)
    )

    assert len(failures) == 1, failures
    assert failures[0] == (
        "FAIL: /faq: content date 2027-01-03 is newer than Last updated 2027-01-02"
    )


def test_staleness_warns_without_failing_when_date_is_over_45_days_old():
    pages = render_pages(CONTENT)
    lines = []
    status = truth_guard.run(
        out=lines.append,
        pages=pages,
        shown_date=date(2027, 1, 2),
        today=date(2027, 2, 17),
    )

    assert status == 0, lines
    assert not any(line.startswith("FAIL:") for line in lines)
    warnings = [line for line in lines if line.startswith("WARN: ")]
    assert warnings
    assert any(
        "/faq" in line and "2027-01-02" in line and "45 days" in line
        for line in warnings
    ), warnings


def test_every_public_page_has_canonical_and_share_meta_from_its_page_data(client):
    pages = dict(PAGE_CONTENT_KEYS)
    pages["/fix"] = fix_pages.INDEX
    for record in fix_pages.PAGES:
        pages["/fix/" + record["slug"]] = record
    pages["/fixes"] = fixes_data.INDEX
    pages["/music"] = {"title": "Music — VacuaInterval", "description": "Music by .WannaApocalypse."}
    pages["/fix-log"] = {"title": "Fix log — VacuaInterval", "description": "Paste one failed build log."}
    pages["/sponsor"] = {
        "title": "Sponsor spots — VacuaInterval",
        "description": "Sponsor spots on VacuaInterval public pages: one header spot and one footer spot. No third-party ads and no tracking.",
    }
    pages["/pricing"] = {
        "title": "Pricing — VacuaInterval",
        "description": "Prices and limits for GitHub Actions checks and fixes.",
    }
    pages["/security"] = {
        "title": "Security — VacuaInterval",
        "description": "How to report a security problem to VacuaInterval.",
    }
    pages["/checks/github-actions-failures"] = {
        "title": "GitHub Actions workflow failures on pull requests — VacuaInterval",
        "description": "Explains how to read a failing GitHub Actions run on a pull request and fix the common causes.",
    }
    pages["/productions/submit"] = {
        "title": "List a production — VacuaInterval",
        "description": CONTENT["productions"]["submit_lead"],
    }
    for record in fixes_data.FIXES:
        pages["/fix/" + record["slug"]] = record
    for record in guides.GUIDES:
        pages["/guides/" + record["slug"]] = record
    pages["/guides"] = guides.INDEX
    assert set(pages) == set(main.PUBLIC_PAGES)
    domain = CONTENT["site"]["domain"].strip().rstrip("/")
    if not domain.startswith(("http://", "https://")):
        domain = "https://" + domain
    image = domain + CONTENT["site"]["preview_image"]

    for path, data in pages.items():
        answer = client.get(path)
        assert answer.status_code == 200, path
        title, meta, links = parse_head(answer.text)
        if isinstance(data, dict):
            expected_title = data["title"]
            if "VacuaInterval" not in expected_title:
                expected_title = expected_title + " — VacuaInterval"
            expected_description = data.get("description", data.get("symptom", ""))
            if path.startswith("/fix/") and "symptom" in data and "description" not in data:
                expected_description = "GitHub Actions: " + expected_description
        else:
            expected_title = CONTENT[data]["title"]
            expected_description = CONTENT[data]["description"].replace(
                "{cancel}", CONTENT["pricing"]["note"]
            )
        assert title == expected_title, path
        assert meta.get("description") == expected_description, path
        assert links.get("canonical") == domain + path, path
        assert meta.get("og:title") == expected_title, path
        assert meta.get("og:description") == expected_description, path
        assert meta.get("og:image") == image, path
        assert meta.get("og:image"), path


def test_sitemap_and_robots_use_one_base_address_and_hide_placeholder(client, monkeypatch):
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    root = ElementTree.fromstring(sitemap.text)
    locs = [node.text for node in root.findall("s:url/s:loc", SITEMAP_NS)]
    assert [urlsplit(loc).path for loc in locs] == list(main.PUBLIC_PAGES)
    assert "vacuainterval.com" not in sitemap.text
    assert {urlsplit(loc).netloc for loc in locs} == {"testserver"}
    robots = client.get("/robots.txt")
    assert "Sitemap: http://testserver/sitemap.xml" in robots.text
    assert "vacuainterval.com" not in robots.text

    monkeypatch.setitem(CONTENT["site"], "domain", "preview.example.test")
    sitemap = client.get("/sitemap.xml")
    root = ElementTree.fromstring(sitemap.text)
    locs = [node.text for node in root.findall("s:url/s:loc", SITEMAP_NS)]
    assert {urlsplit(loc).netloc for loc in locs} == {"preview.example.test"}
    assert all(urlsplit(loc).scheme == "https" for loc in locs)
    robots = client.get("/robots.txt")
    assert "Sitemap: https://preview.example.test/sitemap.xml" in robots.text


def test_sitemap_fits_the_s31_byte_budgets(client):
    answer = client.get("/sitemap.xml", headers={"Accept-Encoding": "gzip"})
    assert answer.status_code == 200
    assert len(answer.content) <= HTML_RAW_BUDGET, len(answer.content)
    assert answer.headers.get("content-encoding") == "gzip"
    sent = int(answer.headers["content-length"])
    assert sent <= HTML_GZIP_BUDGET, sent

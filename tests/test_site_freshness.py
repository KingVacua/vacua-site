"""Tests for the site freshness pass: claims, FAQ, limits, dates and budgets."""
from __future__ import annotations

import html as html_lib
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import dates, limits, main, sample_report
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
HTML_RAW_BUDGET = 7800
HTML_GZIP_BUDGET = 2500


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def source(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def folded(text: str) -> str:
    return " ".join(text.lower().split())


def resolved(text: str) -> str:
    pricing = CONTENT["pricing"]
    return text.replace("{price}", pricing["price"]).replace(
        "{cancel}", pricing["note"]
    )


def page_text(html: str) -> str:
    html = html_lib.unescape(html)
    main_html = html.split("<main", 1)[1].split("</main>", 1)[0]
    had_space = lambda chunk: " ".join(chunk.split())
    plain = []
    for chunk in main_html.replace("<", " <").split(">"):
        text = had_space(chunk)
        if text:
            plain.append(text)
    return folded(" ".join(plain))


# Every FAQ question and each promise it makes must map to a backing line in
# the report code or the limits code. Add a row here when a promise is added.
FAQ_BACKING = {
    "What does a scan check?": (
        (
            "finds problems you can fix",
            "app/limits.py",
            "A scan reads the automation files in one repository and finds problems you can fix. Covered checks are listed in the report you receive.",
        ),
    ),
    "How long does a fix take?": (
        (
            "There is no set time for a fix.",
            "app/limits.py",
            "There is no set time for a fix.",
        ),
        (
            "I reply by email with the next step and a payment link.",
            "app/limits.py",
            "I reply by email with the next step and a payment link.",
        ),
        (
            "Fixes are sent as small changes you review and accept.",
            "app/limits.py",
            "Fixes are sent as small changes you review and accept.",
        ),
    ),
    "What happens when a check keeps failing?": (
        (
            "When a check keeps failing, it stays on the list.",
            "app/limits.py",
            "When a check keeps failing, it stays on the list.",
        ),
        (
            "Each month you get a new report with the same checks and a list of new findings.",
            "app/sample_report.py",
            "Each month you get a new report with the same checks",
        ),
        (
            "Fixes are sent as small changes you review and accept.",
            "app/limits.py",
            "Fixes are sent as small changes you review and accept.",
        ),
        (
            "I do not promise green checks during a third-party outage.",
            "app/limits.py",
            "I do not promise green checks during a third-party outage.",
        ),
    ),
    "What do I need to give you?": (
        (
            "The request form asks for your name, your email and the repository address, plus one optional line.",
            "app/limits.py",
            "The request form asks for your name, your email and the repository address, plus one optional line.",
        ),
        (
            "Do not send secrets or access details.",
            "app/limits.py",
            "Do not send secrets or access details.",
        ),
        (
            "100 characters for your name",
            "app/limits.py",
            "REQUEST_NAME_MAX_LENGTH = 100",
        ),
        ("254 for your email", "app/limits.py", "REQUEST_EMAIL_MAX_LENGTH = 254"),
        (
            "300 for the repository address",
            "app/limits.py",
            "REQUEST_REPOSITORY_MAX_LENGTH = 300",
        ),
        ("500 for the optional line", "app/limits.py", "REQUEST_NOTE_MAX_LENGTH = 500"),
    ),
    "How do I reach you?": (
        (
            "I reply by email to the address you give me.",
            "app/limits.py",
            "I reply by email to the address you give me.",
        ),
    ),
    "How does billing and cancel work?": (
        (
            "The price is one flat monthly fee for each repository.",
            "app/limits.py",
            "The price is one flat monthly fee for each repository.",
        ),
        (
            "The site takes no payment.",
            "app/limits.py",
            "The site takes no payment.",
        ),
        (
            "I reply by email with the next step and a payment link.",
            "app/limits.py",
            "I reply by email with the next step and a payment link.",
        ),
        (
            "Cancel any time. Send a note and I stop the watch for that repository.",
            "app/limits.py",
            "{cancel} Send a note and I stop the watch for that repository.",
        ),
    ),
    "What will you not touch in my repository?": (
        (
            "Only automation files that the scan finds and you accept are changed.",
            "app/limits.py",
            "Only automation files that the scan finds and you accept are changed.",
        ),
        (
            "I do not build new automation or add features to your repository.",
            "app/limits.py",
            "I do not build new automation or add features to your repository.",
        ),
        (
            "You decide what your product does.",
            "app/limits.py",
            "No product choices. You decide what your product does.",
        ),
        (
            "the repository you name",
            "app/limits.py",
            "No work outside the repository you name.",
        ),
    ),
    "What happens to secrets?": (
        (
            "I do not ask for secrets, store them or handle secret values.",
            "app/limits.py",
            "I do not ask for secrets, store them or handle secret values.",
        ),
        (
            "Do not send secrets or access details.",
            "app/limits.py",
            "Do not send secrets or access details.",
        ),
        (
            "no access to your data beyond what you send",
            "app/limits.py",
            "No access to your data beyond what you send me.",
        ),
        (
            "file and line to check without seeing the value",
            "app/sample_report.py",
            "File %s, line %s: %s",
        ),
    ),
    "What do the 30 days of watching cover?": (
        (
            "A month of watching is 30 days for one repository.",
            "app/limits.py",
            "A month of watching is 30 days for one repository.",
        ),
        ("WATCH_PERIOD_DAYS = 30", "app/limits.py", "WATCH_PERIOD_DAYS = 30"),
        (
            "WATCH_REPOSITORY_COUNT = 1",
            "app/limits.py",
            "WATCH_REPOSITORY_COUNT = 1",
        ),
        (
            "Each month you get a new report with the same checks and a list of new findings.",
            "app/sample_report.py",
            "Each month you get a new report with the same checks",
        ),
        (
            "New breaks found in that period are fixed the same way.",
            "app/limits.py",
            "New breaks found in that period are fixed the same way.",
        ),
        (
            "Fixes are sent as small changes you review and accept.",
            "app/limits.py",
            "Fixes are sent as small changes you review and accept.",
        ),
    ),
}


def test_every_faq_question_has_a_backing_line_in_report_or_limits_code():
    items = {
        item["q"]: resolved(item["a"]) for item in CONTENT["faq"]["questions"]
    }

    assert set(items) == set(FAQ_BACKING)
    for question, answer in items.items():
        for phrase, relative, backing in FAQ_BACKING[question]:
            if question == "What do the 30 days of watching cover?" and phrase.startswith(
                "WATCH_"
            ):
                assert phrase in source(relative)
                continue
            assert folded(phrase) in folded(answer), (question, phrase)
            assert folded(backing) in folded(source(relative)), (question, backing)


def test_every_service_promise_in_limits_code_appears_in_the_faq():
    answers = folded(
        resolved(" ".join(item["a"] for item in CONTENT["faq"]["questions"]))
    )
    for promise in limits.SERVICE_PROMISES:
        assert folded(resolved(promise)).rstrip(".") in answers, promise


def test_limits_page_shows_every_plain_limit_from_limits_code(client):
    html = client.get("/limits").text
    text = page_text(html)
    limits_source = folded(source("app/limits.py"))

    assert len(limits.SERVICE_LIMITS) == 6
    for line in limits.SERVICE_LIMITS:
        assert folded(line) in limits_source
        assert folded(line) in text, line
    for topic in (
        "No new features",
        "No product choices",
        "No secrets handling",
        "No access to your data",
        "No guarantee of green checks",
        "No work outside the repository",
    ):
        assert topic in html, topic


def test_faq_has_every_question_and_short_answer_and_the_six_checks(client):
    html = client.get("/faq").text
    text = page_text(html)

    assert len(CONTENT["faq"]["questions"]) == 9
    for item in CONTENT["faq"]["questions"]:
        assert item["q"] in html
        assert folded(resolved(item["a"])) in text
    assert "Covered checks are listed in the report you receive." in html
    assert CONTENT["pricing"]["price"] in html
    assert CONTENT["pricing"]["cta"] in html


def test_sample_report_shows_real_pass_and_fail_lines_and_a_sample_note(client):
    html = client.get("/sample-report").text
    text = page_text(html)
    results = sample_report.validate()["check_results"]

    assert {item["status"] for item in results} == {"Pass", "Fail"}
    for item in results:
        line = "%s: %s" % (item["status"], item["check"])
        if item["line"]:
            line += " \u2014 " + item["line"]
        assert folded(line) in text, line
    assert "sample repository" in html.lower()
    assert "not a customer" in html.lower()


def test_sample_work_names_a_sample_repository_and_shows_pass_and_fail(client):
    html = client.get("/sample-work").text
    lowered = html.lower()

    assert "sample repository" in lowered
    assert "not a customer" in lowered
    for item in sample_report.validate()["check_results"]:
        assert item["check"] in html
        assert item["status"] in html


def test_faq_is_linked_from_the_footer_and_near_the_service_price(client):
    home = client.get("/").text
    assert CONTENT["home"]["heading"] in home
    assert CONTENT["pricing"]["price"] not in home
    services = client.get("/services").text
    price_at = services.index(CONTENT["pricing"]["price"])
    faq_at = services.index('href="/faq"')
    assert price_at < faq_at
    for path in main.PUBLIC_PAGES:
        html = client.get(path).text
        footer = html.split("<footer>", 1)[1]
        assert 'href="/faq"' in footer, path
        assert 'href="/limits"' in footer, path


def test_last_updated_is_present_and_comes_from_one_place(client, monkeypatch):
    parsed = datetime.strptime(dates.LAST_UPDATED, "%B %d, %Y")
    assert dates.LAST_UPDATED == "%s %d, %d" % (
        parsed.strftime("%B"),
        parsed.day,
        parsed.year,
    )
    for path in ("/sample-report", "/faq", "/limits"):
        html = client.get(path).text
        assert "Last updated %s" % dates.LAST_UPDATED in html, path

    monkeypatch.setitem(
        main.templates.env.globals, "last_updated", "January 2, 2027"
    )
    for path in ("/sample-report", "/faq", "/limits"):
        html = client.get(path).text
        assert "Last updated January 2, 2027" in html, path
        assert dates.LAST_UPDATED not in html, path


def test_sample_report_faq_and_limits_fit_the_s31_byte_budgets(client):
    for path in ("/faq", "/limits", "/sample-report"):
        answer = client.get(path, headers={"Accept-Encoding": "gzip"})
        assert answer.status_code == 200, path
        assert len(answer.content) <= HTML_RAW_BUDGET, (path, len(answer.content))
        assert answer.headers.get("content-encoding") == "gzip", path
        sent = int(answer.headers["content-length"])
        assert sent <= HTML_GZIP_BUDGET, (path, sent)

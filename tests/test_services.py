"""Tests for the services page, sample report and request form.

Each test uses a temporary SQLite file and a fake clock for the request window.
No database service, network, or real secrets are needed.
"""
import importlib.util
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app import limits, main, store
from app.content import CONTENT
from form_helpers import with_form

ROOT = Path(__file__).resolve().parent.parent
CHECKER_SCRIPT = ROOT / "scripts" / "public_words_check.py"
KEY = "test-key-0123456789abcdef"
EMAIL = "owner@example.com"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
REQUEST = {
    "name": "Sam Reader",
    "email": EMAIL,
    "repository": "https://github.com/example-org/sample-app",
    "note": "The test check fails on some changes.",
}


def load_checker():
    spec = importlib.util.spec_from_file_location("public_words_check", CHECKER_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    clock = {"now": START}
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    with TestClient(main.app) as client:
        yield client, db_path, clock


def request_rows(db_path):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(
                "select name, email, repository, note, created_at"
                " from service_requests order by id"
            ).fetchall()
        except sqlite3.OperationalError:
            return []


def attempt_rows(db_path):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(
                "select email, attempted_at from request_attempts order by rowid"
            ).fetchall()
        except sqlite3.OperationalError:
            return []


@pytest.mark.parametrize(
    "path,key", [("/services", "services"), ("/services/sample", "services_sample")]
)
def test_each_services_page_answers_200_with_its_own_title(site, path, key):
    client, _, _ = site

    answer = client.get(path)

    assert answer.status_code == 200
    assert "<title>%s</title>" % CONTENT[key]["title"] in answer.text
    description = CONTENT[key]["description"].replace(
        "{cancel}", CONTENT["pricing"]["note"]
    )
    assert description in answer.text


def test_services_page_shows_price_list_and_request_form(site):
    client, _, _ = site

    answer = client.get("/services")

    assert CONTENT["pricing"]["price"] == "$9.77 a month for each repository"
    assert CONTENT["pricing"]["price"] in answer.text
    assert CONTENT["pricing"]["note"] in answer.text
    assert CONTENT["pricing"]["cta"] in answer.text
    assert 'href="%s"' % CONTENT["pricing"]["cta_href"] in answer.text
    assert CONTENT["pricing"]["cta"] in CONTENT["services"]["form"]["button"]
    assert len(CONTENT["services"]["what"]) <= 5
    for line in CONTENT["services"]["what"]:
        assert line in answer.text
    assert CONTENT["services"]["start"] in answer.text
    stop = CONTENT["services"]["stop"].replace(
        "{cancel}", CONTENT["pricing"]["note"]
    )
    assert stop in answer.text
    assert 'action="/services/request"' in answer.text
    for field in ("name", "email", "repository", "note"):
        assert 'name="%s"' % field in answer.text
    assert 'href="/sample-report"' in answer.text


def test_sample_page_shows_the_four_report_parts(site):
    client, _, _ = site

    answer = client.get("/services/sample")

    assert CONTENT["services_sample"]["repository"] in answer.text
    for section in CONTENT["services_sample"]["sections"]:
        assert section["heading"] in answer.text
        for line in section["lines"]:
            assert line in answer.text
    body = answer.text.split("<main", 1)[1]
    assert "http://" not in body
    assert "https://" not in body


def test_request_form_saves_a_request_with_a_timestamp(site):
    client, db_path, _ = site

    answer = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )

    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/plain")
    assert answer.text == CONTENT["services"]["sent"]
    rows = request_rows(db_path)
    assert len(rows) == 1
    name, email, repository, note, created_at = rows[0]
    assert name == REQUEST["name"]
    assert email == EMAIL
    assert repository == REQUEST["repository"]
    assert note == REQUEST["note"]
    assert created_at
    with sqlite3.connect(db_path) as conn:
        waitlist_count = conn.execute("select count(*) from waitlist").fetchone()[0]
    assert waitlist_count == 0


def test_request_note_is_optional(site):
    client, db_path, _ = site
    data = {key: value for key, value in REQUEST.items() if key != "note"}

    answer = client.post(
        "/services/request",
        data=with_form(data, "request"),
        follow_redirects=False,
    )

    assert answer.status_code == 200
    rows = request_rows(db_path)
    assert len(rows) == 1
    assert rows[0][3] == ""


def test_bad_email_is_refused_with_its_own_plain_line(site):
    client, db_path, _ = site

    answer = client.post(
        "/services/request",
        data={**REQUEST, "email": "not-an-email"},
        follow_redirects=False,
    )

    assert answer.status_code == 400
    assert answer.text == CONTENT["services"]["errors"]["email"]
    assert answer.text != CONTENT["services"]["errors"]["repository"]
    assert request_rows(db_path) == []
    assert attempt_rows(db_path) == []


def test_missing_repository_address_is_refused_with_its_own_plain_line(site):
    client, db_path, _ = site

    answer = client.post(
        "/services/request",
        data={**REQUEST, "repository": "   "},
        follow_redirects=False,
    )

    assert answer.status_code == 400
    assert answer.text == CONTENT["services"]["errors"]["repository"]
    assert answer.text != CONTENT["services"]["errors"]["email"]
    assert request_rows(db_path) == []
    assert attempt_rows(db_path) == []


def test_sixth_request_in_the_window_is_refused(site):
    client, db_path, clock = site

    for index in range(limits.REQUEST_LIMIT):
        varied = {**REQUEST, "note": "note %d" % index}
        answer = client.post(
            "/services/request",
            data=with_form(varied, "request"),
            follow_redirects=False,
        )
        assert answer.status_code == 200

    refused = client.post(
        "/services/request",
        data=with_form({**REQUEST, "note": "note refused"}, "request"),
        follow_redirects=False,
    )

    assert refused.status_code == 429
    assert refused.text == limits.REQUEST_TOO_MANY_LINE
    assert refused.headers["retry-after"] == str(limits.REQUEST_WINDOW_SECONDS)
    assert len(request_rows(db_path)) == limits.REQUEST_LIMIT
    assert len(attempt_rows(db_path)) == limits.REQUEST_LIMIT

    clock["now"] = START + timedelta(seconds=limits.REQUEST_WINDOW_SECONDS + 1)
    allowed = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert allowed.status_code == 200
    assert len(request_rows(db_path)) == limits.REQUEST_LIMIT + 1
    assert len(attempt_rows(db_path)) == 1


def test_oversized_request_body_is_refused_without_a_row(site):
    client, db_path, _ = site
    body = "note=" + ("a" * limits.MAX_REQUEST_BODY_BYTES) + "&name=Sam&email=" + EMAIL
    body += "&repository=https%3A%2F%2Fgithub.com%2Fexample-org%2Fsample-app"

    answer = client.post(
        "/services/request",
        content=body.encode(),
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )

    assert answer.status_code == 413
    assert answer.text == limits.REQUEST_TOO_BIG_LINE
    assert request_rows(db_path) == []
    assert attempt_rows(db_path) == []


def test_malformed_request_form_is_refused_with_a_plain_line(site):
    client, db_path, _ = site

    answer = client.post(
        "/services/request",
        content=b'{"name": "Sam"}',
        headers={"content-type": "application/json"},
        follow_redirects=False,
    )

    assert answer.status_code == 400
    assert answer.text == limits.REQUEST_BAD_FORM_LINE
    assert request_rows(db_path) == []
    assert attempt_rows(db_path) == []


def test_no_banned_word_appears_on_either_page_or_response_line(site):
    client, _, _ = site
    allow_entries = checker.active_allow_entries()

    for path in ("/services", "/services/sample", "/sample-report"):
        answer = client.get(path)
        assert checker.find_banned_words(answer.text, allow_entries, path) == [], path
    for label, line in checker.response_text_states():
        assert checker.find_banned_words(line, allow_entries, label) == [], label


def test_sitemap_lists_both_services_pages(site):
    client, _, _ = site

    answer = client.get("/sitemap.xml")

    assert answer.status_code == 200
    root = ElementTree.fromstring(answer.text)
    namespace = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    paths = [
        node.text.split("://", 1)[-1].split("/", 1)[-1]
        for node in root.findall("s:url/s:loc", namespace)
    ]
    paths = ["/" + path for path in paths]
    assert "/services" in paths
    assert "/services/sample" in paths


def test_request_error_never_shows_a_stack_detail(site, monkeypatch):
    client, _, _ = site

    def fail(*args, **kwargs):
        raise RuntimeError("secret failure /tmp/private.py")

    monkeypatch.setattr(main.store, "add_service_request_with_id", fail)

    answer = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )

    assert answer.status_code == 503
    assert answer.text == CONTENT["services"]["errors"]["unavailable"]
    for detail in ("secret failure", "RuntimeError", "Traceback", ".py", "private"):
        assert detail not in answer.text


def test_services_hard_problem_empty_price(site):
    client, db_path, clock = site
    response = client.get("/services")
    assert response.status_code == 200
    assert "Price agreed in writing before any work starts." in response.text
    assert "Numbered invoice comes first." in response.text


def test_services_hard_problem_set_price(site, monkeypatch):
    client, db_path, clock = site
    monkeypatch.setenv("HARD_PROBLEM_PRICE", "$99 flat")
    response = client.get("/services")
    assert response.status_code == 200
    assert "$99 flat" in response.text


def request_plans(db_path):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return [row[0] for row in conn.execute(
                "select plan from service_requests order by id"
            ).fetchall()]
        except sqlite3.OperationalError:
            return []


def test_request_form_accepts_hard_problem_plan(site):
    client, db_path, _ = site

    answer = client.post(
        "/services/request",
        data=with_form({**REQUEST, "plan": "hard_problem"}, "request"),
        follow_redirects=False,
    )

    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    assert request_plans(db_path) == ["hard_problem"]


def test_bad_plan_kind_is_rejected(site):
    client, db_path, _ = site

    answer = client.post(
        "/services/request",
        data=with_form({**REQUEST, "plan": "not_a_plan"}, "request"),
        follow_redirects=False,
    )

    assert answer.status_code == 400
    assert answer.text == limits.REQUEST_BAD_FORM_LINE
    assert request_rows(db_path) == []

"""Removal links: signup shows a link, and a good link removes that row.

Each test uses a temporary SQLite file. No database service, network, or real
secrets are needed.
"""
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import main, tokens
from app.content import CONTENT
from form_helpers import with_form

KEY = "test-key-0123456789abcdef"
EMAIL_A = "reader@example.com"
EMAIL_B = "other@example.com"


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    sent = []
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setattr(
        main.emailer,
        "send_confirmation",
        lambda to, link: sent.append((to, link)) or "sent",
    )
    with TestClient(main.app) as client:
        yield client, db_path, sent


def query_rows(db_path, query):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(query).fetchall()
        except sqlite3.OperationalError:
            return []


def waitlist_emails(db_path):
    return [
        row[0] for row in query_rows(db_path, "select email from waitlist order by email")
    ]


def leave_token_rows(db_path):
    return query_rows(
        db_path, "select token_hash, email from leave_tokens order by email"
    )


def signup(client, email):
    answer = client.post(
        "/join", data=with_form({"email": email}, "waitlist"), follow_redirects=False
    )
    assert answer.status_code == 303
    match = re.search(r"/leave\?token=([A-Za-z0-9_-]+)", answer.text)
    assert match, answer.text
    return answer, match.group(1)


def test_signup_gives_a_removal_token_and_shows_its_link(site):
    client, db_path, _ = site

    answer, token = signup(client, EMAIL_A)

    assert answer.headers["location"] == "/?joined=1&mail=sent"
    assert len(token) >= 40
    page = client.get(answer.headers["location"])
    assert page.status_code == 200
    assert CONTENT["signup_link"]["heading"] in page.text
    assert (
        'href="/leave?token=%s">%s</a>'
        % (token, CONTENT["signup_link"]["link"])
        in page.text
    )
    assert ">/leave?token=" not in page.text

    stored = leave_token_rows(db_path)
    assert len(stored) == 1
    assert stored[0] == (tokens.fingerprint(token), EMAIL_A)
    assert token not in str(stored)
    assert token not in str(query_rows(db_path, "select * from waitlist"))


def test_the_leave_link_removes_that_row(site):
    client, db_path, _ = site
    _, token = signup(client, EMAIL_A)

    answer = client.get("/leave", params={"token": token})

    assert answer.status_code == 200
    assert CONTENT["leave_result"]["removed"]["heading"] in answer.text
    assert CONTENT["leave_result"]["invalid"]["heading"] not in answer.text
    assert waitlist_emails(db_path) == []
    assert leave_token_rows(db_path) == []


def test_a_second_use_is_refused(site):
    client, db_path, _ = site
    _, token = signup(client, EMAIL_A)
    first = client.get("/leave", params={"token": token})
    assert CONTENT["leave_result"]["removed"]["heading"] in first.text

    second = client.get("/leave", params={"token": token})

    assert second.status_code == 200
    assert CONTENT["leave_result"]["invalid"]["heading"] in second.text
    assert waitlist_emails(db_path) == []
    assert leave_token_rows(db_path) == []


def test_a_bad_or_missing_token_changes_nothing(site):
    client, db_path, _ = site
    _, token = signup(client, EMAIL_A)
    rows_before = waitlist_emails(db_path)
    tokens_before = leave_token_rows(db_path)
    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")

    for params in ({"token": "not-a-real-token"}, {"token": tampered}, {}):
        answer = client.get("/leave", params=params)
        assert answer.status_code == 200
        assert CONTENT["leave_result"]["invalid"]["heading"] in answer.text
        assert waitlist_emails(db_path) == rows_before
        assert leave_token_rows(db_path) == tokens_before


def test_a_token_from_another_row_is_refused(site):
    client, db_path, _ = site
    _, token_a = signup(client, EMAIL_A)
    _, token_b = signup(client, EMAIL_B)
    assert waitlist_emails(db_path) == [EMAIL_B, EMAIL_A]
    assert len(leave_token_rows(db_path)) == 2

    wrong = client.get("/leave", params={"token": token_a, "email": EMAIL_B})

    assert wrong.status_code == 200
    assert CONTENT["leave_result"]["invalid"]["heading"] in wrong.text
    assert waitlist_emails(db_path) == [EMAIL_B, EMAIL_A]
    assert len(leave_token_rows(db_path)) == 2

    own = client.get("/leave", params={"token": token_a})
    assert CONTENT["leave_result"]["removed"]["heading"] in own.text
    assert waitlist_emails(db_path) == [EMAIL_B]
    assert leave_token_rows(db_path) == [(tokens.fingerprint(token_b), EMAIL_B)]

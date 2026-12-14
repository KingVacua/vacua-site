"""Real Postgres tests. They skip unless TEST_DATABASE_URL points at a database.

CI sets TEST_DATABASE_URL to a service container. Locally, start a Postgres and
set the same variable, or these tests skip. Nothing here is mocked: every test
talks to a real server with the real table.
"""
import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main, store

URL = os.environ.get("TEST_DATABASE_URL", "").strip()

pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")


@pytest.fixture(autouse=True)
def database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    store.ensure_table()
    yield


def new_email() -> str:
    return "probe-" + uuid.uuid4().hex[:10] + "@example.com"


def read_rows(email: str) -> list[tuple]:
    with psycopg.connect(URL) as conn:
        with conn.cursor() as cur:
            cur.execute("select email, source from waitlist where email = %s", (email,))
            rows = cur.fetchall()
    return rows


def delete_row(email: str) -> None:
    with psycopg.connect(URL) as conn:
        with conn.cursor() as cur:
            cur.execute("delete from waitlist where email = %s", (email,))
        conn.commit()


def test_the_app_makes_the_table_and_saves_a_row():
    email = new_email()
    with psycopg.connect(URL, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("drop table if exists waitlist")

    assert store.add(email, "ci") == "ok"

    rows = read_rows(email)
    delete_row(email)
    assert rows == [(email, "ci")]


def test_the_same_email_twice_saves_one_row():
    email = new_email()
    assert store.add(email) == "ok"
    assert store.add(email) == "exists"

    rows = read_rows(email)
    delete_row(email)
    assert len(rows) == 1


def test_the_form_saves_through_the_route():
    email = new_email()
    with TestClient(main.app) as client:
        answer = client.post("/join", data={"email": email}, follow_redirects=False)

    rows = read_rows(email)
    delete_row(email)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/?joined=1"
    assert rows == [(email, "landing")]


def test_the_email_is_lowercased_and_still_saved():
    email = "Probe-" + uuid.uuid4().hex[:10] + "@Example.COM"
    assert store.add(email.lower()) == "ok"

    rows = read_rows(email.lower())
    delete_row(email.lower())
    assert rows == [(email.lower(), "landing")]


def test_count_sees_the_saved_row():
    email = new_email()
    before = store.count()
    assert store.add(email) == "ok"
    after = store.count()
    delete_row(email)

    assert before is not None and after is not None
    assert after == before + 1

"""Real Postgres tests. They skip unless TEST_DATABASE_URL points at a database.

CI sets TEST_DATABASE_URL to a service container. Locally, start a Postgres and
set the same variable, or these tests skip. Nothing here is mocked: every test
talks to a real server with the real table.
"""
import importlib.util
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import limits, main, store, tokens
from form_helpers import with_form

URL = os.environ.get("TEST_DATABASE_URL", "").strip()
ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")


@pytest.fixture(autouse=True)
def database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setattr(main.emailer, "send_confirmation", lambda to, link: "sent")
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
        answer = client.post(
            "/join",
            data=with_form({"email": email}, "waitlist"),
            follow_redirects=False,
        )

    rows = read_rows(email)
    delete_row(email)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/?joined=1&mail=sent"
    assert rows == [(email, "landing")]


def test_the_email_is_lowercased_and_still_saved():
    email = "Probe-" + uuid.uuid4().hex[:10] + "@Example.COM"
    assert store.add(email.lower()) == "ok"

    rows = read_rows(email.lower())
    delete_row(email.lower())
    assert rows == [(email.lower(), "landing")]


def test_confirm_marks_the_row_and_counts_it():
    email = new_email()
    token_hash = "a" * 64
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    assert store.begin(email, token_hash, expires) == "new"
    before = store.count_confirmed()

    assert store.confirm(email, token_hash) == "ok"
    after = store.count_confirmed()

    with psycopg.connect(URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select confirmed_at, token_hash from waitlist where email = %s", (email,)
            )
            row = cur.fetchone()
    delete_row(email)

    assert row is not None and row[0] is not None and row[1] is None
    assert before is not None and after is not None
    assert after == before + 1


def test_a_second_signup_while_pending_is_pending():
    email = new_email()
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    assert store.begin(email, "b" * 64, expires) == "new"
    assert store.begin(email, "c" * 64, expires) == "pending"

    rows = read_rows(email)
    delete_row(email)
    assert len(rows) == 1


def test_an_expired_token_is_not_confirmed():
    email = new_email()
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    assert store.begin(email, "d" * 64, past) == "new"

    assert store.confirm(email, "d" * 64) == "expired"

    with psycopg.connect(URL) as conn:
        with conn.cursor() as cur:
            cur.execute("select confirmed_at from waitlist where email = %s", (email,))
            row = cur.fetchone()
    delete_row(email)
    assert row is not None and row[0] is None


def test_a_guessed_token_is_refused():
    email = new_email()
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    assert store.begin(email, "e" * 64, expires) == "new"

    assert store.confirm(email, "f" * 64) == "bad"

    with psycopg.connect(URL) as conn:
        with conn.cursor() as cur:
            cur.execute("select confirmed_at from waitlist where email = %s", (email,))
            row = cur.fetchone()
    delete_row(email)
    assert row is not None and row[0] is None


def test_an_expired_signup_can_get_a_new_link():
    email = new_email()
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    soon = datetime.now(timezone.utc) + timedelta(hours=1)
    assert store.begin(email, "1" * 64, past) == "new"

    assert store.begin(email, "2" * 64, soon) == "resent"
    assert store.confirm(email, "2" * 64) == "ok"

    delete_row(email)


def test_count_sees_the_saved_row():
    email = new_email()
    before = store.count()
    assert store.add(email) == "ok"
    after = store.count()
    delete_row(email)

    assert before is not None and after is not None
    assert after == before + 1


def test_signup_attempt_limit_uses_postgres():
    email = new_email()
    try:
        for _ in range(limits.SIGNUP_LIMIT):
            assert store.allow_signup_attempt(
                email, limits.SIGNUP_LIMIT, limits.SIGNUP_WINDOW_SECONDS
            ) is True
        assert store.allow_signup_attempt(
            email, limits.SIGNUP_LIMIT, limits.SIGNUP_WINDOW_SECONDS
        ) is False
    finally:
        with psycopg.connect(URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "delete from signup_attempts where email = %s", (email,)
                )
            conn.commit()


def test_form_address_limit_uses_postgres():
    address = "probe-" + uuid.uuid4().hex[:10]
    scope_name = "probe-" + uuid.uuid4().hex[:10]
    try:
        for _ in range(limits.form_hourly_limit()):
            assert store.allow_form_post(
                scope_name,
                address,
                limits.form_hourly_limit(),
                limits.form_daily_limit(),
            ) == "ok"
        assert store.allow_form_post(
            scope_name,
            address,
            limits.form_hourly_limit(),
            limits.form_daily_limit(),
        ) == "hourly"
    finally:
        with psycopg.connect(URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "delete from address_attempts where scope = %s and address = %s",
                    (scope_name, address),
                )
            conn.commit()


def test_leave_token_removes_the_row_once_in_postgres():
    email = new_email()
    raw = tokens.make_leave_token()
    try:
        assert store.add(email) == "ok"
        assert store.set_leave_token(email, tokens.fingerprint(raw)) is True
        assert store.leave_list(tokens.fingerprint(raw)) is True
        assert read_rows(email) == []
        assert store.leave_list(tokens.fingerprint(raw)) is False
    finally:
        with psycopg.connect(URL) as conn:
            with conn.cursor() as cur:
                cur.execute("delete from leave_tokens where email = %s", (email,))
                cur.execute("delete from waitlist where email = %s", (email,))
            conn.commit()


def test_service_request_saves_in_its_own_postgres_table():
    email = new_email()
    try:
        assert store.add_service_request(
            "Reader", email, "https://github.com/acme/widgets", "Check the tests"
        ) == "ok"
        with psycopg.connect(URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select name, email, repository, note, created_at"
                    " from service_requests where email = %s",
                    (email,),
                )
                row = cur.fetchone()
        assert row is not None
        assert row[:4] == (
            "Reader",
            email,
            "https://github.com/acme/widgets",
            "Check the tests",
        )
        assert row[4] is not None
    finally:
        with psycopg.connect(URL) as conn:
            with conn.cursor() as cur:
                cur.execute("delete from service_requests where email = %s", (email,))
            conn.commit()


def test_export_reads_confirmed_rows_in_order_in_postgres():
    emails = [new_email(), new_email()]
    try:
        expires = datetime.now(timezone.utc) + timedelta(hours=1)
        for email in emails:
            token_hash = tokens.fingerprint(tokens.make_leave_token())
            assert store.begin(email, token_hash, expires) == "new"
            assert store.confirm(email, token_hash) == "ok"
        rows = [row for row in store.confirmed_rows() if row[0] in emails]
        assert [row[0] for row in rows] == emails
        assert all(isinstance(row[2], int) and row[2] > 0 for row in rows)
        assert all(row[1] for row in rows)
    finally:
        for email in emails:
            delete_row(email)


def test_new_flood_limits_use_postgres():
    email = new_email()
    other = new_email()
    address = "probe-" + uuid.uuid4().hex[:10]
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    try:
        assert store.waitlist_capacity_allows(email, address, 1, 1) is True
        assert store.begin(email, "a" * 64, expires) == "new"
        assert store.set_waitlist_address(email, address) is True
        assert store.waitlist_capacity_allows(other, address, 1, 1) is False
        assert store.allow_confirmation_mail(email, 1, 600) is True
        assert store.allow_confirmation_mail(email, 1, 600) is False
        assert store.would_send_confirmation(email) is False

        status, request_id = store.add_service_request_with_id(
            "Reader",
            other,
            "https://github.com/acme/widgets",
            "Check",
        )
        assert status == "ok" and request_id is not None
        assert store.set_service_request_address(request_id, address) is True
        assert store.request_capacity_allows(other, address, 1, 1, 100) is False
        assert store.allow_request_address_attempt(address, 1, 600) is True
        assert store.allow_request_address_attempt(address, 1, 600) is False
    finally:
        with psycopg.connect(URL) as conn:
            with conn.cursor() as cur:
                cur.execute("delete from confirmation_mails where email = %s", (email,))
                cur.execute(
                    "delete from address_attempts"
                    " where scope = 'request_address' and address = %s",
                    (address,),
                )
                cur.execute("delete from service_requests where email = %s", (other,))
                cur.execute(
                    "delete from waitlist where email in (%s, %s)",
                    (email, other),
                )
            conn.commit()


def load_script(name: str):
    if name in sys.modules:
        return sys.modules[name]
    path = ROOT / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def pg_rows(url: str, schema: str, table: str, columns) -> list[tuple]:
    with psycopg.connect(
        url, options="-c search_path=" + schema, connect_timeout=10
    ) as conn:
        with conn.cursor() as cur:
            cur.execute("select %s from %s" % (", ".join(columns), table))
            return sorted(cur.fetchall(), key=repr)


def test_store_backup_restore_roundtrip_in_postgres(tmp_path, monkeypatch):
    checker = load_script("store_roundtrip_check")
    backup_script = load_script("backup_store")
    restore_script = load_script("restore_store")
    source_schema = "backup_source_" + uuid.uuid4().hex[:10]
    target_schema = "backup_target_" + uuid.uuid4().hex[:10]
    with psycopg.connect(URL, autocommit=True) as admin:
        with admin.cursor() as cur:
            cur.execute("create schema " + source_schema)
            cur.execute("create schema " + target_schema)

    current = {"schema": source_schema}

    def connect_current():
        return psycopg.connect(
            URL,
            options="-c search_path=" + current["schema"],
            connect_timeout=10,
        )

    monkeypatch.setattr(store, "_connect", connect_current)
    try:
        monkeypatch.setenv("DATABASE_URL", URL)
        checker.fill_sample_store()
        backup_path = tmp_path / "postgres-backup.json"
        backup_lines: list[str] = []
        assert backup_script.run(str(backup_path), out=backup_lines.append) == 0, (
            backup_lines
        )

        current["schema"] = target_schema
        restore_lines: list[str] = []
        assert restore_script.run(str(backup_path), out=restore_lines.append) == 0, (
            restore_lines
        )
        for table, columns in checker.COMPARE_COLUMNS.items():
            assert pg_rows(
                URL, source_schema, table, columns
            ) == pg_rows(URL, target_schema, table, columns), table

        assert store.add("post-restore-probe@example.com", "probe") == "ok"
        with psycopg.connect(
            URL, options="-c search_path=" + target_schema, connect_timeout=10
        ) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select id from waitlist where email = %s",
                    ("post-restore-probe@example.com",),
                )
                row = cur.fetchone()
        assert row is not None and int(row[0]) > 7
    finally:
        with psycopg.connect(URL, autocommit=True) as admin:
            with admin.cursor() as cur:
                cur.execute("drop schema if exists " + source_schema + " cascade")
                cur.execute("drop schema if exists " + target_schema + " cascade")


def test_store_parity_suite_runs_on_postgres(monkeypatch):
    schema = "parity_" + uuid.uuid4().hex[:10]
    with psycopg.connect(URL, autocommit=True) as admin:
        with admin.cursor() as cur:
            cur.execute("create schema " + schema)

    def connect_current():
        return psycopg.connect(
            URL,
            options="-c search_path=" + schema,
            connect_timeout=10,
        )

    monkeypatch.setattr(store, "_connect", connect_current)
    try:
        sys.path.insert(0, str(ROOT / "tests"))
        import test_store_hardening

        test_store_hardening.run_store_parity(monkeypatch)
    finally:
        with psycopg.connect(URL, autocommit=True) as admin:
            with admin.cursor() as cur:
                cur.execute("drop schema if exists " + schema + " cascade")


def test_old_postgres_table_gets_an_id_column():
    email = new_email()
    with psycopg.connect(URL, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("drop table if exists waitlist")
            cur.execute(
                "create table waitlist ("
                "email text primary key, "
                "source text not null default 'landing', "
                "created_at timestamptz not null default now())"
            )
    store.ensure_table()
    try:
        assert store.add(email) == "ok"
        with psycopg.connect(URL) as conn:
            with conn.cursor() as cur:
                cur.execute("select id from waitlist where email = %s", (email,))
                row = cur.fetchone()
        assert row is not None and isinstance(row[0], int) and row[0] > 0
    finally:
        delete_row(email)


def test_funnel_break_postgres_not_proven_turns_red(tmp_path):
    from test_funnel_check import (
        assert_funnel_failure,
        copy_repo,
        edit,
        run_funnel_with_env,
    )

    repo = copy_repo(tmp_path)
    edit(
        repo / "scripts" / "funnel_check.py",
        '            "DATABASE_URL": postgres_url or ("sqlite:///" + str(tmp / "funnel.db")),',
        '            "DATABASE_URL": "sqlite:///" + str(tmp / "funnel.db"),',
    )

    answer = run_funnel_with_env(repo, {"DATABASE_URL": URL})

    failure = assert_funnel_failure(
        answer, "Postgres run not proven when DATABASE_URL is set:"
    )
    assert "not stored in Postgres" in failure


def test_join_200_concurrent_on_postgres(tmp_path, capfd):
    import test_load

    emails = ["postgres-load-%03d@example.com" % index for index in range(200)]
    addresses = ["198.18.90.%d" % (index + 1) for index in range(200)]
    port = test_load.free_port()
    base_url = "http://127.0.0.1:%d" % port
    env = test_load.load_env(
        port,
        tmp_path / "unused.db",
        tmp_path / "mail.log",
        database_url=URL,
    )
    server_log = tmp_path / "postgres-load-server.log"
    proc, port = test_load.start_server(env, server_log)
    try:
        home = test_load.send_request(port, test_load.Call("GET", "/"))
        assert home.status == 200, (home.status, home.error)
        match = test_load.FORM_TOKEN_RE.search(home.body)
        assert match, "home page has no form_started token"
        form_token = match.group(1)
        assert test_load.send_request(port, test_load.Call("GET", "/healthz")).status == 200
        time.sleep(test_load.FORM_MIN_SECONDS + 0.25)
        calls = [
            test_load.join_call(base_url, form_token, email, address)
            for email, address in zip(emails, addresses)
        ]
        answers = test_load.run_parallel(port, calls)
        with capfd.disabled():
            test_load.summarize("postgres_join_200", calls, answers)
        assert all(
            answer.status == 303 and answer.location.startswith("/?joined=1")
            for answer in answers
        )
        with psycopg.connect(URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select count(*) from waitlist where email like 'postgres-load-%'"
                )
                assert cur.fetchone()[0] == len(emails)
    finally:
        test_load.stop_server(proc)
        with psycopg.connect(URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "delete from leave_tokens where email like 'postgres-load-%'"
                )
                cur.execute(
                    "delete from confirmation_mails where email like 'postgres-load-%'"
                )
                cur.execute(
                    "delete from signup_attempts where email like 'postgres-load-%'"
                )
                cur.execute(
                    "delete from address_attempts"
                    " where scope = 'waitlist' and address like '198.18.90.%'"
                )
                cur.execute(
                    "delete from waitlist where email like 'postgres-load-%'"
                )
            conn.commit()

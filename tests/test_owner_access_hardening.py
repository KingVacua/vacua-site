"""Adversarial tests for owner access, cookies and signed tokens."""
from __future__ import annotations

import base64
import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import human, limits, main, owner, security, store, tokens
from form_helpers import with_form

KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
SECRET = "SECRET-owner-token-0123456789abcdef"
BAD_COOKIE = "bad-owner-cookie-0123456789abcdef"
EMAIL = "private-reader@example.com"


@pytest.fixture
def owner_site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    clock = {"now": START}
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    monkeypatch.setattr(owner, "_now", lambda: clock["now"].timestamp())
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path, clock


def seed_request(db_path, clock, note="Visitor note."):
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, owner_note, handled_at, created_at)"
            " values (?, ?, ?, ?, '', NULL, ?)",
            (
                "Sam Reader",
                "sam@example.com",
                "https://example.org/acme/widgets",
                note,
                clock["now"].isoformat(),
            ),
        )
        return cur.lastrowid


def seed_waitlist(db_path, clock):
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "insert into waitlist (email, source, created_at, confirmed_at)"
            " values (?, 'landing', ?, ?)",
            (EMAIL, clock["now"].isoformat(), clock["now"].isoformat()),
        )


def reset_owner_tries(db_path):
    with sqlite3.connect(db_path) as conn:
        try:
            conn.execute("delete from address_attempts where scope = 'owner'")
        except sqlite3.OperationalError:
            pass


def row_dict(db_path, row_id):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "select * from service_requests where id = ?", (row_id,)
        ).fetchone()
    return dict(row) if row is not None else None


def cookie_value(answer):
    header = answer.headers.get("set-cookie", "")
    first = header.split(";", 1)[0]
    assert first.startswith("vacua_owner="), header
    return first.split("=", 1)[1]


def form_token_from(html):
    match = re.search(r'name="owner_form" value="([0-9a-f]{64})"', html)
    assert match, "owner form token not found"
    return match.group(1)


def tamper_cookie(value):
    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode()
    payload, _, signature = raw.rpartition("|")
    changed = ("0" if signature[0] != "0" else "1") + signature[1:]
    return (
        base64.urlsafe_b64encode((payload + "|" + changed).encode())
        .decode()
        .rstrip("=")
    )


def login(client):
    answer = client.get("/owner", params={"token": OWNER_TOKEN})
    assert answer.status_code == 200, answer.text
    return answer


def make_read_write_spies(monkeypatch):
    calls = []
    for name in (
        "owner_waitlist",
        "count",
        "owner_service_requests",
        "count_service_requests",
        "count_form_refusals",
        "count_unverified_entries",
        "mark_service_request_handled",
        "set_service_request_owner_note",
    ):
        original = getattr(store, name)

        def make_wrapper(label, target):
            def wrapper(*args, **kwargs):
                calls.append((label, args, kwargs))
                return target(*args, **kwargs)

            return wrapper

        monkeypatch.setattr(store, name, make_wrapper(name, original))

    def customer_spy():
        calls.append(("owner_customers", (), {}))
        return [], False

    monkeypatch.setattr(main, "_owner_customers", customer_spy)
    return calls


def assert_no_secret(text, secrets):
    for secret in secrets:
        assert secret not in text, secret


# owner.py unit tests


def test_owner_token_missing_empty_short_or_huge_is_refused(monkeypatch):
    for value in (None, "", "   ", "short-token", "x" * 31, "x" * 5000):
        if value is None:
            monkeypatch.delenv("VACUA_OWNER_TOKEN", raising=False)
        else:
            monkeypatch.setenv("VACUA_OWNER_TOKEN", value)
        assert owner.token() == ""
        assert owner.configured() is False
        assert owner.authorized(OWNER_TOKEN) is False
        assert owner.cookie_value() == ""
        assert owner.valid_cookie("something") is False
        assert owner.form_token("something") == ""
        assert owner.valid_form_token("something", "anything") is False


def test_owner_authorized_wrong_types_do_not_raise(monkeypatch):
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    for supplied in (None, "", 123, 12.5, b"bytes", ["list"], {"a": 1}, object(), "é" * 40):
        assert owner.authorized(supplied) is False
    assert owner.authorized(OWNER_TOKEN) is True
    assert owner.authorized(OWNER_TOKEN[:-1]) is False
    assert owner.authorized(OWNER_TOKEN + "x") is False
    assert owner.authorized("x" * 10000) is False


def test_owner_authorized_uses_constant_time_compare(monkeypatch):
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    calls = []
    original = owner.hmac.compare_digest

    def spy(left, right):
        calls.append((left, right))
        return original(left, right)

    monkeypatch.setattr(owner.hmac, "compare_digest", spy)
    assert owner.authorized("wrong-token") is False
    assert calls and calls[0][0] == OWNER_TOKEN and calls[0][1] == "wrong-token"


def test_owner_cookie_tampered_truncated_expired_replayed_and_wrong_type(
    monkeypatch,
):
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    now = START.timestamp()
    good = owner.cookie_value(now=now)
    assert owner.valid_cookie(good, now=now) is True
    assert owner.valid_cookie(tamper_cookie(good), now=now) is False
    assert owner.valid_cookie(good[:10], now=now) is False
    assert owner.valid_cookie(good + "AAAA", now=now) is False
    assert owner.valid_cookie(good, now=now + owner.COOKIE_MAX_AGE) is False
    assert owner.valid_cookie(good, now=now + owner.COOKIE_MAX_AGE + 1) is False
    for value in (
        None,
        "",
        123,
        b"bytes",
        ["x"],
        "bad-cookie",
        "!!!!",
        "é" * 40,
        "a" * 10000,
        OWNER_TOKEN,
        "x" * 32 + "=",
    ):
        assert owner.valid_cookie(value, now=now) is False

    monkeypatch.setenv("VACUA_OWNER_TOKEN", "new-owner-token-0123456789abcdefgh")
    assert owner.valid_cookie(good, now=now) is False
    old_for_other = owner.cookie_value(now=now + 1)
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    assert owner.valid_cookie(old_for_other, now=now) is False


def test_owner_cookie_signature_compare_is_constant_time(monkeypatch):
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    good = owner.cookie_value(now=START.timestamp())
    calls = []
    original = owner.hmac.compare_digest

    def spy(left, right):
        calls.append((left, right))
        return original(left, right)

    monkeypatch.setattr(owner.hmac, "compare_digest", spy)
    assert owner.valid_cookie(tamper_cookie(good), now=START.timestamp()) is False
    assert calls and len(calls[0][0]) == 64


def test_owner_form_token_is_bound_to_session_and_constant_time(monkeypatch):
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    now = START.timestamp()
    monkeypatch.setattr(owner, "_now", lambda: now)
    first = owner.cookie_value(now=now)
    second = owner.cookie_value(now=now + 1)
    token = owner.form_token(first)
    assert len(token) == 64
    assert owner.valid_form_token(first, token) is True
    assert owner.valid_form_token(second, token) is False
    assert owner.valid_form_token(first, token[:-1]) is False
    assert owner.valid_form_token(first, "0" * 64) is False
    assert owner.valid_form_token(first, "") is False
    assert owner.form_token(None) == ""
    assert owner.form_token(123) == ""
    for supplied in (None, 123, b"bytes", "x" * 10000, "not-hex", "é" * 64):
        assert owner.valid_form_token(first, supplied) is False
    expired = owner.cookie_value(now=now - owner.COOKIE_MAX_AGE - 1)
    assert owner.form_token(expired) == ""

    calls = []
    original = owner.hmac.compare_digest

    def spy(left, right):
        calls.append((left, right))
        return original(left, right)

    monkeypatch.setattr(owner.hmac, "compare_digest", spy)
    assert owner.valid_form_token(first, "0" * 64) is False
    assert any(left == token and right == "0" * 64 for left, right in calls)


def test_owner_tokens_cannot_be_used_for_another_purpose(monkeypatch):
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_SECRET_KEY", OWNER_TOKEN)
    now = START.timestamp()
    monkeypatch.setattr(owner, "_now", lambda: now)
    cookie = owner.cookie_value(now=now)
    form = owner.form_token(cookie)

    assert owner.valid_cookie(tokens.make("reader@example.com", now=now), now=now) is False
    assert owner.valid_form_token(cookie, tokens.make("reader@example.com", now=now)) is False
    with pytest.raises(tokens.BadToken):
        tokens.parse(cookie, now=now)
    with pytest.raises(tokens.BadToken):
        tokens.parse(form, now=now)
    with pytest.raises(tokens.BadToken):
        tokens.parse(OWNER_TOKEN, now=now)


# tokens.py unit tests


def test_tokens_missing_short_secret_refuses_parse(monkeypatch):
    token = tokens.make("reader@example.com", now=START.timestamp())
    for value in (None, "", "   ", "x" * 15):
        if value is None:
            monkeypatch.delenv("VACUA_SECRET_KEY", raising=False)
        else:
            monkeypatch.setenv("VACUA_SECRET_KEY", value)
        assert tokens.configured() is False
        with pytest.raises(tokens.BadToken):
            tokens.parse(token, now=START.timestamp())


def test_tokens_parse_refuses_bad_inputs_without_raising_other_errors(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    good = tokens.make("reader@example.com", now=START.timestamp())
    malformed = [
        None,
        "",
        123,
        b"bytes",
        ["list"],
        "guess",
        good[:12],
        good[:-1],
        good + "AAAA",
        "a" * 10000,
        "!!!!",
        "é" * 40,
        "x" * 32 + "=",
    ]
    for value in malformed:
        with pytest.raises(tokens.BadToken) as info:
            tokens.parse(value, now=START.timestamp())
        assert "Traceback" not in str(info.value)
        assert good not in str(info.value)


def test_tokens_tampered_retargeted_expired_and_wrong_purpose(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    now = START.timestamp()
    good = tokens.make("reader@example.com", now=now, ttl=10)
    raw = base64.urlsafe_b64decode(good + "=" * (-len(good) % 4)).decode()
    payload, _, signature = raw.rpartition("|")

    changed_payload = payload.replace("reader@example.com", "thief@example.com")
    forged = (
        base64.urlsafe_b64encode((changed_payload + "|" + signature).encode())
        .decode()
        .rstrip("=")
    )
    with pytest.raises(tokens.BadToken):
        tokens.parse(forged, now=now)

    changed_expiry = payload.rsplit("|", 1)[0] + "|9999999999"
    forged_expiry = (
        base64.urlsafe_b64encode((changed_expiry + "|" + signature).encode())
        .decode()
        .rstrip("=")
    )
    with pytest.raises(tokens.BadToken):
        tokens.parse(forged_expiry, now=now)

    with pytest.raises(tokens.ExpiredToken):
        tokens.parse(good, now=now + 10)
    with pytest.raises(tokens.ExpiredToken):
        tokens.parse(good, now=now + 100)

    form_token = human.form_token("waitlist", now=now)
    with pytest.raises(tokens.BadToken):
        tokens.parse(form_token, now=now)

    assert tokens.parse(good, now=now) == ("reader@example.com", int(now) + 10)
    pipe_token = tokens.make("a|b@example.com", now=now, ttl=10)
    assert tokens.parse(pipe_token, now=now) == ("a|b@example.com", int(now) + 10)
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    owner_cookie = owner.cookie_value(now=now)
    assert owner_cookie
    with pytest.raises(tokens.BadToken):
        tokens.parse(owner_cookie, now=now)

    monkeypatch.setenv("VACUA_SECRET_KEY", "another-key-0123456789abcdef")
    with pytest.raises(tokens.BadToken):
        tokens.parse(good, now=now)


def test_tokens_parse_signature_compare_is_constant_time(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    good = tokens.make("reader@example.com", now=START.timestamp())
    raw = base64.urlsafe_b64decode(good + "=" * (-len(good) % 4)).decode()
    payload, _, signature = raw.rpartition("|")
    changed = ("0" if signature[0] != "0" else "1") + signature[1:]
    forged = (
        base64.urlsafe_b64encode((payload + "|" + changed).encode())
        .decode()
        .rstrip("=")
    )
    calls = []
    original = tokens.hmac.compare_digest

    def spy(left, right):
        calls.append((left, right))
        return original(left, right)

    monkeypatch.setattr(tokens.hmac, "compare_digest", spy)
    with pytest.raises(tokens.BadToken):
        tokens.parse(forged, now=START.timestamp())
    assert calls and calls[0][0] == signature and calls[0][1] == changed


# Route guard tests


def test_owner_page_bad_tokens_and_cookies_refuse_before_any_read(
    owner_site, monkeypatch
):
    client, db_path, clock = owner_site
    seed_request(db_path, clock)
    seed_waitlist(db_path, clock)
    calls = make_read_write_spies(monkeypatch)
    unknown = client.get("/no-such-page")
    now = clock["now"].timestamp()
    good_cookie = owner.cookie_value(now=now)
    expired_cookie = owner.cookie_value(now=now - owner.COOKIE_MAX_AGE - 1)
    wrong_cookie = "wrong-cookie-value-0123456789abcdef"

    def run_case(method, path, **kwargs):
        reset_owner_tries(db_path)
        calls.clear()
        client.cookies.clear()
        answer = client.request(method, path, follow_redirects=False, **kwargs)
        assert calls == [], (method, path, kwargs, calls)
        assert not answer.headers.get("set-cookie"), (path, answer.headers)
        if method != "HEAD":
            assert EMAIL not in answer.text
            assert "sam@example.com" not in answer.text
            assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', answer.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text), (method, path, kwargs)
        return answer

    variants = [
        ("missing", "/owner", {}),
        ("empty token", "/owner?token=", {}),
        ("wrong token", "/owner?token=wrong-token", {}),
        ("truncated token", "/owner?token=" + OWNER_TOKEN[:20], {}),
        ("huge token", "/owner?token=" + "a" * 10000, {}),
        ("duplicate good", "/owner?token=%s&token=%s" % (OWNER_TOKEN, OWNER_TOKEN), {}),
        ("duplicate bad", "/owner?token=%s&token=bad" % OWNER_TOKEN, {}),
        ("wrong cookie", "/owner", {"headers": {"Cookie": "vacua_owner=" + wrong_cookie}}),
        ("raw token cookie", "/owner", {"headers": {"Cookie": "vacua_owner=" + OWNER_TOKEN}}),
        ("tampered cookie", "/owner", {"headers": {"Cookie": "vacua_owner=" + tamper_cookie(good_cookie)}}),
        ("truncated cookie", "/owner", {"headers": {"Cookie": "vacua_owner=" + good_cookie[:12]}}),
        ("expired cookie", "/owner", {"headers": {"Cookie": "vacua_owner=" + expired_cookie}}),
        ("header token", "/owner", {"headers": {"X-Owner-Token": OWNER_TOKEN}}),
        ("bearer header", "/owner", {"headers": {"Authorization": "Bearer " + OWNER_TOKEN}}),
        ("wrong header", "/owner", {"headers": {"X-Owner-Token": "wrong-token"}}),
        ("HEAD missing", "/owner", {}),
        ("HEAD bad query", "/owner?token=wrong", {}),
        ("HEAD good header", "/owner", {"headers": {"X-Owner-Token": OWNER_TOKEN}}),
        ("POST json bad token", "/owner", {"content": json.dumps({"token": "wrong"}), "headers": {"Content-Type": "application/json"}}),
        ("POST query bad token", "/owner?token=wrong", {}),
    ]
    for index, (_name, path, kwargs) in enumerate(variants):
        method = "HEAD" if _name.startswith("HEAD") else ("POST" if _name.startswith("POST") else "GET")
        answer = run_case(method, path, **kwargs)
        assert answer.status_code == 404, (_name, answer.status_code, answer.text)
        assert "Traceback" not in answer.text
        if method != "HEAD":
            assert OWNER_TOKEN not in answer.text

    # A valid token after all those bad tries still works, and the tries reset
    # for a clean session.
    reset_owner_tries(db_path)
    calls.clear()
    client.cookies.clear()
    allowed = client.get("/owner", params={"token": OWNER_TOKEN})
    assert allowed.status_code == 200
    assert calls


def test_owner_action_bad_tokens_cookies_and_json_refuse_before_read_or_write(
    owner_site, monkeypatch
):
    client, db_path, clock = owner_site
    request_id = seed_request(db_path, clock)
    before = row_dict(db_path, request_id)
    calls = make_read_write_spies(monkeypatch)
    handled_url = "/owner/requests/%d/handled" % request_id
    note_url = "/owner/requests/%d/note" % request_id
    now = clock["now"].timestamp()

    page = login(client)
    session_cookie = cookie_value(page)
    form_token = form_token_from(page.text)
    client.cookies.clear()

    expired_cookie = owner.cookie_value(now=now - owner.COOKIE_MAX_AGE - 1)
    tampered = tamper_cookie(session_cookie)

    # A second valid session has another session-bound form token.
    with TestClient(main.app, client=("10.0.0.22", 50000)) as other:
        now_two = now + 1
        old_now = owner._now
        monkeypatch.setattr(owner, "_now", lambda: now_two)
        try:
            other_page = other.get("/owner", params={"token": OWNER_TOKEN})
            other_token = form_token_from(other_page.text)
        finally:
            monkeypatch.setattr(owner, "_now", old_now)

    def post_case(url, *, method="POST", cookie=None, data=None, json_body=None, params=None, headers=None):
        reset_owner_tries(db_path)
        calls.clear()
        client.cookies.clear()
        request_headers = dict(headers or {})
        if cookie:
            request_headers["Cookie"] = "vacua_owner=" + cookie
        kwargs = {"headers": request_headers, "follow_redirects": False}
        if params is not None:
            kwargs["params"] = params
        if data is not None:
            kwargs["data"] = data
        if json_body is not None:
            kwargs["json"] = json_body
        answer = client.request(method, url, **kwargs)
        assert calls == [], (url, kwargs, calls)
        assert row_dict(db_path, request_id) == before
        return answer

    cases = [
        ("no cookie no form", handled_url, {}),
        ("no cookie form", handled_url, {"data": {"owner_form": form_token}}),
        ("wrong cookie", handled_url, {"cookie": BAD_COOKIE, "data": {"owner_form": form_token}}),
        ("raw owner cookie", handled_url, {"cookie": OWNER_TOKEN, "data": {"owner_form": form_token}}),
        ("tampered cookie", handled_url, {"cookie": tampered, "data": {"owner_form": form_token}}),
        ("expired cookie", handled_url, {"cookie": expired_cookie, "data": {"owner_form": form_token}}),
        ("raw owner query", handled_url, {"params": {"token": OWNER_TOKEN}, "data": {"owner_form": form_token}}),
        ("header token", handled_url, {"headers": {"X-Owner-Token": OWNER_TOKEN, "Authorization": "Bearer " + OWNER_TOKEN}, "data": {"owner_form": form_token}}),
        ("missing form", handled_url, {"cookie": session_cookie, "data": {}}),
        ("empty form", handled_url, {"cookie": session_cookie, "data": {"owner_form": ""}}),
        ("wrong form", handled_url, {"cookie": session_cookie, "data": {"owner_form": "0" * 64}}),
        ("truncated form", handled_url, {"cookie": session_cookie, "data": {"owner_form": form_token[:-2]}}),
        ("other session form", handled_url, {"cookie": session_cookie, "data": {"owner_form": other_token}}),
        ("json body token", handled_url, {"cookie": session_cookie, "json_body": {"owner_form": form_token, "note": "x"}}),
        ("json empty", handled_url, {"cookie": session_cookie, "json_body": {"note": "x"}}),
        ("bad query with good form", handled_url + "?token=wrong", {"cookie": session_cookie, "data": {"owner_form": form_token}}),
        ("empty query with good form", handled_url + "?token=", {"cookie": session_cookie, "data": {"owner_form": form_token}}),
        ("duplicate good bad query", handled_url + "?token=%s&token=bad" % OWNER_TOKEN, {"cookie": session_cookie, "data": {"owner_form": form_token}}),
        ("note no cookie", note_url, {"data": {"owner_form": form_token, "note": "x"}}),
        ("note json", note_url, {"cookie": session_cookie, "json_body": {"owner_form": form_token, "note": "x"}}),
        ("note bad query", note_url + "?token=wrong", {"cookie": session_cookie, "data": {"owner_form": form_token, "note": "x"}}),
        ("HEAD action", handled_url, {"method": "HEAD"}),
        ("HEAD action valid cookie", handled_url, {"method": "HEAD", "cookie": session_cookie}),
        ("GET action", handled_url, {"method": "GET"}),
        ("GET action valid cookie", handled_url, {"method": "GET", "cookie": session_cookie}),
    ]
    for name, url, kwargs in cases:
        answer = post_case(url, **kwargs)
        assert answer.status_code == 404, (name, answer.status_code, answer.text)
        body = answer.text
        assert "Traceback" not in body
        assert_no_secret(body, (OWNER_TOKEN, form_token, other_token, session_cookie, KEY, str(db_path)))
        assert not answer.headers.get("set-cookie")


def test_owner_token_rotation_and_expiry_replay_are_refused(owner_site, monkeypatch):
    client, db_path, clock = owner_site
    request_id = seed_request(db_path, clock)
    held_url = "/owner/requests/%d/handled" % request_id
    page = login(client)
    cookie = cookie_value(page)
    form_token = form_token_from(page.text)
    client.cookies.clear()

    # Expired session replay cannot read or write.
    clock["now"] = clock["now"] + timedelta(seconds=owner.COOKIE_MAX_AGE + 1)
    reset_owner_tries(db_path)
    with TestClient(main.app, client=("10.0.0.30", 50000)) as replay:
        expired_page = replay.get(
            "/owner", headers={"Cookie": "vacua_owner=" + cookie}
        )
        assert expired_page.status_code == 404
        expired_action = replay.post(
            held_url,
            headers={"Cookie": "vacua_owner=" + cookie},
            data={"owner_form": form_token},
            follow_redirects=False,
        )
        assert expired_action.status_code == 404
    # A fresh timestamp still fails after the owner token changes.
    clock["now"] = START
    reset_owner_tries(db_path)
    monkeypatch.setenv("VACUA_OWNER_TOKEN", "rotated-owner-token-0123456789abcdef")
    with TestClient(main.app, client=("10.0.0.31", 50000)) as rotated:
        old_cookie_page = rotated.get(
            "/owner", headers={"Cookie": "vacua_owner=" + cookie}
        )
        assert old_cookie_page.status_code == 404
        old_cookie_action = rotated.post(
            held_url,
            headers={"Cookie": "vacua_owner=" + cookie},
            data={"owner_form": form_token},
            follow_redirects=False,
        )
        assert old_cookie_action.status_code == 404
    assert row_dict(db_path, request_id)["handled_at"] is None


def test_owner_bad_attempts_hit_rate_limit_but_public_visitors_work(
    owner_site, monkeypatch
):
    client, db_path, clock = owner_site
    request_id = seed_request(db_path, clock)
    calls = make_read_write_spies(monkeypatch)
    unknown = client.get("/no-such-page")

    for index in range(limits.OWNER_TRY_LIMIT):
        answer = client.get("/owner", params={"token": "wrong-%d" % index})
        assert answer.status_code == 404
        assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', answer.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text)

    for method, path, kwargs in (
        ("GET", "/owner", {"params": {"token": OWNER_TOKEN}}),
        ("GET", "/owner", {"params": {"token": "wrong"}}),
        ("HEAD", "/owner", {"params": {"token": OWNER_TOKEN}}),
        (
            "POST",
            "/owner/requests/%d/handled" % request_id,
            {"data": {"owner_form": "0" * 64}},
        ),
    ):
        reset_before = len(calls)
        answer = client.request(method, path, follow_redirects=False, **kwargs)
        assert answer.status_code == 429, (method, path, answer.status_code)
        assert answer.headers["retry-after"] == str(limits.OWNER_TRY_WINDOW_SECONDS)
        if method != "HEAD":
            assert answer.text == limits.OWNER_WAIT_LINE
        assert len(calls) == reset_before
        assert not answer.headers.get("set-cookie")

    # Regular visitors from the same address are not locked out.
    assert client.get("/universe").status_code == 200
    joined = client.post(
        "/join",
        data=with_form({"email": "new-visitor@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert joined.status_code == 303, joined.text

    # A different address is not affected by the limited address.
    with TestClient(main.app, client=("10.0.0.9", 50000)) as other:
        allowed = other.get("/owner", params={"token": OWNER_TOKEN})
        assert allowed.status_code == 200

    clock["now"] = clock["now"] + timedelta(seconds=limits.OWNER_TRY_WINDOW_SECONDS + 1)
    later = client.get("/owner", params={"token": OWNER_TOKEN})
    assert later.status_code == 200


def test_owner_cookie_flags_and_no_cookie_on_refusal(owner_site):
    client, db_path, clock = owner_site
    reset_owner_tries(db_path)

    http_answer = login(client)
    header = http_answer.headers.get("set-cookie", "").lower()
    assert "httponly" in header
    assert "secure" not in header
    assert "samesite=lax" in header
    assert "path=/owner" in header
    assert "max-age=%d" % owner.COOKIE_MAX_AGE in header
    assert "domain=" not in header
    cookie = cookie_value(http_answer)
    assert cookie != OWNER_TOKEN
    assert len(cookie) < 512

    reset_owner_tries(db_path)
    with TestClient(main.app, base_url="https://testserver") as secure_client:
        secure_answer = secure_client.get("/owner", params={"token": OWNER_TOKEN})
        assert secure_answer.status_code == 200
        secure_header = secure_answer.headers.get("set-cookie", "").lower()
        assert "httponly" in secure_header
        assert "secure" in secure_header
        assert "samesite=lax" in secure_header
        assert "path=/owner" in secure_header

    for answer in (
        client.get("/owner", params={"token": "wrong"}),
        client.get("/owner", headers={"Cookie": "vacua_owner=" + BAD_COOKIE}),
    ):
        assert answer.status_code == 404
        assert not answer.headers.get("set-cookie")


def test_owner_no_secret_hash_key_or_cookie_in_html_errors_or_logs(
    owner_site, monkeypatch, caplog
):
    client, db_path, clock = owner_site
    request_id = seed_request(db_path, clock)
    handled_url = "/owner/requests/%d/handled" % request_id
    wrong_token = "SECRET-wrong-owner-token-0123456789"

    with caplog.at_level(logging.DEBUG):
        bad = client.get("/owner", params={"token": wrong_token})
        assert bad.status_code == 404
        reset_owner_tries(db_path)
        page = login(client)
        cookie = cookie_value(page)
        form_token = form_token_from(page.text)
        raw_cookie = base64.urlsafe_b64decode(
            cookie + "=" * (-len(cookie) % 4)
        ).decode()
        _payload, _, cookie_signature = raw_cookie.rpartition("|")
        client.cookies.clear()
        reset_owner_tries(db_path)
        refused_action = client.post(
            handled_url,
            headers={"Cookie": "vacua_owner=" + cookie},
            data={"owner_form": "0" * 64},
            follow_redirects=False,
        )
        # json and header variants with real secrets in the request
        reset_owner_tries(db_path)
        json_bad = client.post(
            handled_url,
            headers={"Cookie": "vacua_owner=" + cookie, "X-Owner-Token": OWNER_TOKEN},
            json={"owner_form": wrong_token},
            follow_redirects=False,
        )
        access_log = logging.getLogger("uvicorn.access")
        with caplog.at_level(logging.INFO, logger="uvicorn.access"):
            access_log.info(
                '%s - "%s %s HTTP/%s" %d',
                "10.0.0.5:5000",
                "GET",
                "/owner?to%6ben=" + OWNER_TOKEN,
                "1.1",
                404,
            )
            access_log.info(
                '%s - "%s %s HTTP/%s" %d',
                "10.0.0.5:5000",
                "GET",
                "/owner?token=" + wrong_token,
                "1.1",
                404,
            )

    assert refused_action.status_code == 404
    assert json_bad.status_code == 404
    assert_no_secret(
        page.text,
        (OWNER_TOKEN, KEY, str(db_path), cookie, cookie_signature),
    )
    for answer in (bad, refused_action, json_bad):
        assert_no_secret(
            answer.text,
            (OWNER_TOKEN, KEY, str(db_path), cookie, cookie_signature, form_token, wrong_token),
        )
    # The authenticated page needs its session-bound form token, but never the
    # owner token, cookie, signing key or database path.
    assert form_token in page.text
    assert form_token != cookie

    elapsed = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("app.") or record.name.startswith("uvicorn.")
    )
    assert_no_secret(
        elapsed,
        (
            OWNER_TOKEN,
            KEY,
            str(db_path),
            cookie,
            cookie_signature,
            form_token,
            wrong_token,
        ),
    )
    assert "[redacted]" in elapsed


def test_owner_action_refusal_counts_and_no_public_lockout_for_header_variants(
    owner_site, monkeypatch
):
    client, db_path, clock = owner_site
    request_id = seed_request(db_path, clock)
    calls = make_read_write_spies(monkeypatch)
    for index in range(limits.OWNER_TRY_LIMIT):
        answer = client.post(
            "/owner/requests/%d/handled" % request_id,
            headers={"X-Owner-Token": "wrong-%d" % index},
            json={"owner_form": "x"},
            follow_redirects=False,
        )
        assert answer.status_code == 404
    assert calls == []
    waited = client.head("/owner")
    assert waited.status_code == 429
    assert waited.headers["retry-after"] == str(limits.OWNER_TRY_WINDOW_SECONDS)
    assert client.get("/.well-known/security.txt").status_code == 200

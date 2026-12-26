"""Double opt-in: unconfirmed signup, signed links, expiry, one mail.

No network and no database. The store is a small fake that records the calls,
so the test can see exactly what the route asked it to do.
"""
import time

import pytest
from fastapi.testclient import TestClient

from app import main, tokens
from app.content import CONTENT
from form_helpers import form_fields

KEY = "test-key-0123456789abcdef"
EMAIL = "reader@example.com"


def wire(monkeypatch, begin_status="new", confirm_status="ok"):
    calls = {"begin": [], "confirm": [], "forget": [], "mail": []}

    def fake_begin(
        email,
        token_hash="",
        expires_at=None,
        source="landing",
        verified=True,
        address="",
        found_via="",
        age=0,
    ):
        calls["begin"].append(
            {
                "email": email,
                "hash": token_hash,
                "expires": expires_at,
                "source": source,
                "verified": verified,
                "found_via": found_via,
                "age": age,
            }
        )
        return begin_status

    def fake_confirm(email, token_hash):
        calls["confirm"].append((email, token_hash))
        return confirm_status

    def fake_send(to, link):
        calls["mail"].append((to, link))
        return "sent"

    monkeypatch.setattr(main.store, "begin", fake_begin)
    monkeypatch.setattr(main.store, "confirm", fake_confirm)
    monkeypatch.setattr(main.store, "forget_token", lambda email: calls["forget"].append(email))
    monkeypatch.setattr(main.store, "count_confirmed", lambda: 0)
    monkeypatch.setattr(main.emailer, "send_confirmation", fake_send)
    return calls


def test_unconfirmed_signup_says_check_your_email(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    calls = wire(monkeypatch)
    c = TestClient(main.app)

    r = c.post(
        "/join",
        data={"email": "Reader@Example.com ", **form_fields("waitlist")},
        follow_redirects=False,
    )

    assert r.headers["location"] == "/?joined=1&mail=sent"
    assert len(calls["begin"]) == 1
    saved = calls["begin"][0]
    assert saved["email"] == EMAIL
    assert saved["expires"] is not None
    assert len(saved["hash"]) == 64
    assert saved["hash"] != ""
    assert len(calls["mail"]) == 1
    to, link = calls["mail"][0]
    assert to == EMAIL
    assert "/confirm?token=" in link

    page = c.get("/?joined=1&mail=sent")
    assert CONTENT["home"]["states"]["check"]["heading"] in page.text
    assert CONTENT["home"]["states"]["already"]["heading"] not in page.text


def test_the_confirm_link_marks_the_address(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    calls = wire(monkeypatch)
    token = tokens.make(EMAIL)

    r = TestClient(main.app).get("/confirm", params={"token": token}, follow_redirects=False)

    assert r.status_code == 303
    assert r.headers["location"] == "/?confirmed=1"
    assert calls["confirm"] == [(EMAIL, tokens.fingerprint(token))]


def test_an_expired_link_does_not_confirm(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    calls = wire(monkeypatch)
    token = tokens.make(EMAIL, now=time.time() - 3 * 86400)

    r = TestClient(main.app).get("/confirm", params={"token": token}, follow_redirects=False)

    assert r.headers["location"] == "/?error=expired"
    assert calls["confirm"] == []


def test_a_guessed_link_does_not_confirm(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    calls = wire(monkeypatch)
    c = TestClient(main.app)

    for token in ("", "guess", "a" * 40):
        r = c.get("/confirm", params={"token": token}, follow_redirects=False)
        assert r.headers["location"] == "/?error=link"

    monkeypatch.setenv("VACUA_SECRET_KEY", "another-key-0123456789abcdef")
    foreign = tokens.make("someone-else@example.com")
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    r = c.get("/confirm", params={"token": foreign}, follow_redirects=False)
    assert r.headers["location"] == "/?error=link"
    assert calls["confirm"] == []


def test_a_retargeted_link_does_not_confirm(monkeypatch):
    """Change the address inside a real token and the signature fails."""
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    calls = wire(monkeypatch)
    token = tokens.make(EMAIL)
    import base64

    raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
    payload, _, signature = raw.rpartition("|")
    payload = payload.replace(EMAIL, "thief@example.com")
    forged = base64.urlsafe_b64encode((payload + "|" + signature).encode()).decode().rstrip("=")

    r = TestClient(main.app).get("/confirm", params={"token": forged}, follow_redirects=False)

    assert r.headers["location"] == "/?error=link"
    assert calls["confirm"] == []


def test_a_second_signup_sends_no_second_mail(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    calls = wire(monkeypatch, begin_status="pending")
    c = TestClient(main.app)

    r = c.post(
        "/join",
        data={"email": EMAIL, **form_fields("waitlist")},
        follow_redirects=False,
    )

    assert r.headers["location"] == "/?joined=1&mail=pending"
    assert calls["mail"] == []
    page = c.get("/?joined=1&mail=pending")
    assert CONTENT["home"]["states"]["waiting"]["heading"] in page.text
    assert CONTENT["home"]["states"]["waiting"]["body"] in page.text


def test_a_confirmed_address_changes_nothing(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    calls = wire(monkeypatch, begin_status="confirmed")
    c = TestClient(main.app)

    r = c.post(
        "/join",
        data={"email": EMAIL, **form_fields("waitlist")},
        follow_redirects=False,
    )

    assert r.headers["location"] == "/?already=1"
    assert calls["mail"] == []
    page = c.get("/?already=1")
    assert CONTENT["home"]["states"]["already"]["body"] in page.text


def test_missing_database_stops_startup(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError) as stopped:
        with TestClient(main.app):
            pass

    assert str(stopped.value) == "Error: missing required setting: DATABASE_URL"


def test_missing_sender_does_not_claim_a_mail_went_out(monkeypatch):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    calls = wire(monkeypatch)
    c = TestClient(main.app)

    r = c.post(
        "/join",
        data={"email": EMAIL, **form_fields("waitlist")},
        follow_redirects=False,
    )

    assert r.headers["location"] == "/?joined=1&mail=off"
    assert calls["mail"] == []
    assert calls["forget"] == [EMAIL]

    page = c.get("/?joined=1&mail=off")
    assert CONTENT["home"]["states"]["unsent"]["body"] in page.text
    assert CONTENT["home"]["states"]["unsent"]["heading"] in page.text
    assert CONTENT["home"]["states"]["check"]["heading"] not in page.text
    assert CONTENT["home"]["states"]["already"]["heading"] not in page.text


def test_healthz_does_not_show_keys_or_database_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secretpass@example.test/vacua")
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_secret_value")
    monkeypatch.setattr(main.store, "ping", lambda: True)

    answer = TestClient(main.app).get("/healthz")

    assert answer.status_code == 200
    assert "re_secret_value" not in answer.text
    assert "secretpass" not in answer.text
    assert KEY not in answer.text

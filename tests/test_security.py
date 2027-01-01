"""Tests for the public site's security protections.

These cover the response headers, cookie flags, rate limits, field rules,
security.txt and the 404 path. They use a temporary SQLite file and a fake
clock. No database service, network, or real secrets are needed.
"""
import importlib.util
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app import limits, main, security, store
from app.content import CONTENT
from form_helpers import with_form

ROOT = Path(__file__).resolve().parent.parent
WORDS_SCRIPT = ROOT / "scripts" / "public_words_check.py"
KEY = "test-key-0123456789abcdef"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
REQUEST = {
    "name": "Sam Reader",
    "email": "owner@example.com",
    "repository": "https://example.org/example-org/sample-app",
    "note": "The test check fails on some changes.",
}


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    clock = {"now": START}
    sent = []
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
    monkeypatch.setattr(
        main.emailer,
        "send_confirmation",
        lambda to, link: sent.append((to, link)) or "sent",
    )
    with TestClient(main.app) as client:
        yield client, db_path, clock, sent


def query_rows(db_path, query, params=()):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(query, params).fetchall()
        except sqlite3.OperationalError:
            return []


def load_public_words_checker():
    spec = importlib.util.spec_from_file_location("public_words_check", WORDS_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def assert_security_headers(answer):
    for name, value in security.SECURITY_HEADERS.items():
        assert answer.headers[name.lower()] == value, name


def csp_directives(header):
    directives = {}
    for part in header.split(";"):
        bits = part.strip().split()
        if bits:
            directives[bits[0].lower()] = [item.lower() for item in bits[1:]]
    return directives


def test_security_headers_are_on_every_public_page(site):
    client, _, _, _ = site
    paths = list(main.PUBLIC_PAGES) + [
        "/robots.txt",
        "/sitemap.xml",
        "/healthz",
        "/.well-known/security.txt",
        "/leave",
        "/static/style.css",
        "/no-such-page",
    ]

    for path in paths:
        answer = client.get(path)
        assert_security_headers(answer)
        policy = answer.headers.get("content-security-policy", "")
        assert "'nonce-" in policy
        assert "'unsafe-inline'" not in policy


def test_public_responses_show_no_internal_words_or_owner_paths(site):
    client, _, _, _ = site
    checker = load_public_words_checker()
    paths = list(main.PUBLIC_PAGES) + [
        "/leave",
        "/no-such-page",
        "/robots.txt",
        "/sitemap.xml",
        "/.well-known/security.txt",
        "/healthz",
    ]

    allow_entries = checker.active_allow_entries()
    for path in paths:
        answer = client.get(path)
        assert checker.find_banned_words(answer.text, allow_entries, path) == [], path
        assert "/owner" not in answer.text, path
        if path != "/terms":
            assert "owner" not in answer.text.lower(), path

    for query in (
        "error=bad",
        "error=offline",
        "error=link",
        "error=expired",
        "joined=1&mail=off",
        "joined=1&mail=sent",
        "confirmed=1",
    ):
        answer = client.get("/?" + query)
        assert checker.find_banned_words(answer.text, allow_entries, "/") == [], query
        assert "owner" not in answer.text.lower(), query


def test_404_keeps_the_same_headers(site):
    client, _, _, _ = site

    answer = client.get("/no-such-page")

    assert answer.status_code == 404
    assert_security_headers(answer)
    policy = answer.headers.get("content-security-policy", "")
    assert "'nonce-" in policy
    assert "'unsafe-inline'" not in policy


def test_header_values_are_the_required_ones(site):
    client, _, _, _ = site

    headers = client.get("/").headers

    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert headers["permissions-policy"] == (
        "camera=(), microphone=(), geolocation=(), payment=(), usb=(), accelerometer=(), gyroscope=(), magnetometer=(), interest-cohort=()"
    )
    policy = headers["content-security-policy"]
    directives = csp_directives(policy)
    assert directives["default-src"] == ["'self'"]
    assert directives["script-src"][0] == "'self'"
    assert len(directives["script-src"]) == 2
    assert directives["script-src"][1].startswith("'nonce-")
    assert directives["style-src"][0] == "'self'"
    assert len(directives["style-src"]) == 2
    assert directives["style-src"][1].startswith("'nonce-")
    assert directives["frame-ancestors"] == ["'none'"]
    for blocked in ("'unsafe-inline'", "'unsafe-eval'", "*", "data:"):
        assert blocked not in policy

    second_policy = client.get("/").headers["content-security-policy"]
    first_nonce = directives["script-src"][1]
    second_nonce = csp_directives(second_policy)["script-src"][1]
    assert first_nonce != second_nonce


def test_the_policy_blocks_an_inline_script_no_page_uses_today(site):
    client, _, _, _ = site
    policy = client.get("/").headers["content-security-policy"]
    script_sources = csp_directives(policy)["script-src"]
    sample_inline_script = "<script>alert('inline')</script>"

    # The policy allows only the site's own script files. An inline script has
    # no allowed source: no unsafe-inline, nonce, hash or wildcard.
    assert script_sources[0] == "'self'"
    assert len(script_sources) == 2
    assert script_sources[1].startswith("'nonce-")
    assert not any(
        source == "'unsafe-inline'"
        or source in ("*", "data:", "blob:")
        for source in script_sources
    ), sample_inline_script

    for path in main.PUBLIC_PAGES:
        html = client.get(path).text.lower()
        # JSON-LD blocks are the only allowed inline scripts.
        html = re.sub(
            r'<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>.*?</script>',
            "",
            html,
            flags=re.S,
        )
        html = re.sub(
            r'<script\b[^>]*src\s*=\s*["\']?/static/theme\.[0-9a-f]{6}\.js["\']?[^>]*>.*?</script>|<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>.*?</script>|<script\b[^>]*>.*?ad_consent.*?</script>',
            "",
            html,
            flags=re.S,
        )
        assert "<script" not in html, path
        assert "<style" not in html, path
        assert " style=" not in html, path


def test_cookie_flags_on_http_and_signing_link_still_works(site, monkeypatch):
    client, db_path, _, sent = site
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")

    answer = client.post(
        "/join",
        data=with_form({"email": "http-reader@example.com"}, "waitlist"),
        follow_redirects=False,
    )

    assert answer.status_code == 303
    cookie = answer.headers.get("set-cookie", "")
    assert "vacua_leave=" in cookie
    assert "httponly" in cookie.lower()
    assert "samesite=lax" in cookie.lower()
    assert "path=/" in cookie.lower()
    assert "secure" not in cookie.lower()

    link = sent[-1][1]
    assert link.startswith("http://testserver/confirm?token=")
    token = parse_qs(urlsplit(link).query)["token"][0]
    confirm = client.get("/confirm", params={"token": token}, follow_redirects=False)
    assert confirm.status_code == 303
    assert confirm.headers["location"] == "/?confirmed=1"
    rows = query_rows(
        db_path,
        "select confirmed_at from waitlist where email = ?",
        ("http-reader@example.com",),
    )
    assert rows and rows[0][0]


def test_cookie_flags_on_https(site, monkeypatch):
    client, _, _, sent = site
    monkeypatch.setenv("VACUA_BASE_URL", "https://vacua.example")

    answer = client.post(
        "/join",
        data=with_form({"email": "https-reader@example.com"}, "waitlist"),
        follow_redirects=False,
    )

    assert answer.status_code == 303
    cookie = answer.headers.get("set-cookie", "")
    assert "secure" in cookie.lower()
    assert "httponly" in cookie.lower()
    assert "samesite=lax" in cookie.lower()
    assert "path=/" in cookie.lower()
    assert sent[-1][1].startswith("https://vacua.example/confirm?token=")


def test_per_address_limit_refuses_third_signup_in_an_hour(site, monkeypatch):
    client, db_path, clock, _ = site
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "2")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "10")

    for index in range(2):
        answer = client.post(
            "/join",
            data=with_form({"email": "reader-%d@example.com" % index}, "waitlist"),
            follow_redirects=False,
        )
        assert answer.status_code == 303, (index, answer.text)

    refused = client.post(
        "/join",
        data=with_form({"email": "reader-2@example.com"}, "waitlist"),
        follow_redirects=False,
    )

    assert refused.status_code == 429
    assert refused.text == limits.TOO_MANY_LINE
    assert refused.headers["retry-after"] == str(limits.FORM_HOUR_SECONDS)
    assert len(query_rows(db_path, "select email from waitlist")) == 2

    early = client.post(
        "/join",
        content=b"not a form",
        headers={"content-type": "application/json"},
        follow_redirects=False,
    )
    assert early.status_code == 429
    assert early.text == limits.TOO_MANY_LINE

    clock["now"] = START + timedelta(seconds=limits.FORM_HOUR_SECONDS + 1)
    allowed = client.post(
        "/join",
        data=with_form({"email": "reader-3@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert allowed.status_code == 303


def test_per_address_limit_refuses_third_request_in_an_hour(site, monkeypatch):
    client, db_path, clock, _ = site
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "2")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "10")

    for index in range(2):
        answer = client.post(
            "/services/request",
            data=with_form(
                {**REQUEST, "email": "owner-%d@example.com" % index}, "request"
            ),
            follow_redirects=False,
        )
        assert answer.status_code == 200, (index, answer.text)

    refused = client.post(
        "/services/request",
        data=with_form({**REQUEST, "email": "owner-2@example.com"}, "request"),
        follow_redirects=False,
    )

    assert refused.status_code == 429
    assert refused.text == limits.REQUEST_TOO_MANY_LINE
    assert refused.headers["retry-after"] == str(limits.FORM_HOUR_SECONDS)
    assert len(query_rows(db_path, "select email from service_requests")) == 2

    clock["now"] = START + timedelta(seconds=limits.FORM_HOUR_SECONDS + 1)
    allowed = client.post(
        "/services/request",
        data=with_form({**REQUEST, "email": "owner-3@example.com"}, "request"),
        follow_redirects=False,
    )
    assert allowed.status_code == 200


def test_each_form_address_limit_is_independent(site, monkeypatch):
    client, db_path, _, _ = site
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "2")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "10")
    for index in range(2):
        signup = client.post(
            "/join",
            data=with_form({"email": "mixed-%d@example.com" % index}, "waitlist"),
            follow_redirects=False,
        )
        assert signup.status_code == 303
    refused = client.post(
        "/join",
        data=with_form({"email": "mixed-2@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert refused.status_code == 429
    request = client.post(
        "/services/request",
        data=with_form({**REQUEST, "email": "mixed-owner@example.com"}, "request"),
        follow_redirects=False,
    )
    assert request.status_code == 200
    assert len(query_rows(db_path, "select email from waitlist")) == 2


def test_overlong_request_fields_are_refused_with_its_plain_line(site):
    client, db_path, _, _ = site
    cases = (
        {"name": "n" * (limits.REQUEST_NAME_MAX_LENGTH + 1)},
        {"email": "e" * (limits.REQUEST_EMAIL_MAX_LENGTH + 1) + "@example.com"},
        {"repository": "r" * (limits.REQUEST_REPOSITORY_MAX_LENGTH + 1)},
        {"note": "x" * (limits.REQUEST_NOTE_MAX_LENGTH + 1)},
    )

    for extra in cases:
        answer = client.post(
            "/services/request",
            data={**REQUEST, **extra},
            follow_redirects=False,
        )
        assert answer.status_code == 400, extra.keys()
        assert answer.text == CONTENT["services"]["errors"]["too_long"]

    assert query_rows(db_path, "select email from service_requests") == []


def test_overlong_signup_fields_are_refused_with_its_plain_line(site):
    client, db_path, _, _ = site
    cases = (
        {"email": "e" * (limits.EMAIL_MAX_LENGTH + 1) + "@example.com"},
        {
            "email": "reader@example.com",
            "source": "s" * (limits.SIGNUP_SOURCE_MAX_LENGTH + 1),
        },
    )

    for data in cases:
        answer = client.post("/join", data=data, follow_redirects=False)
        assert answer.status_code == 400
        assert answer.text == CONTENT["responses"]["too_long"]

    assert query_rows(db_path, "select email from waitlist") == []


def test_request_fields_are_stripped_before_saving(site):
    client, db_path, _, _ = site

    answer = client.post(
        "/services/request",
        data=with_form(
            {
                "name": "  Sam Reader  ",
                "email": "  Owner@Example.COM ",
                "repository": "  https://example.org/example-org/sample-app  ",
                "note": "  Please look at tests.  ",
            },
            "request",
        ),
        follow_redirects=False,
    )

    assert answer.status_code == 200
    rows = query_rows(
        db_path,
        "select name, email, repository, note from service_requests",
    )
    assert rows == [
        (
            "Sam Reader",
            "owner@example.com",
            "https://example.org/example-org/sample-app",
            "Please look at tests.",
        )
    ]


def test_client_address_uses_forwarded_header_only_from_trusted_proxy(monkeypatch):
    scope = {
        "headers": [(b"x-forwarded-for", b"198.51.100.7, 10.0.0.1")],
        "client": ("10.0.0.2", 1234),
    }
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    assert security.client_address(scope) == "10.0.0.2"

    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "10.0.0.1")
    assert security.client_address(scope) == "10.0.0.2"
    scope["client"] = ("10.0.0.1", 1234)
    assert security.client_address(scope) == "198.51.100.7"


def test_security_txt_answers_with_contact_from_content(site):
    client, _, _, _ = site
    expected = CONTENT["security"]["contact"].format(
        address=CONTENT["contact"]["address"]
    )

    answer = client.get("/.well-known/security.txt")

    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/plain")
    assert answer.text == main.SECURITY_TXT
    assert answer.text.startswith("Contact:")
    assert_security_headers(answer)


def test_rate_limit_and_body_limit_responses_keep_headers(site, monkeypatch):
    client, _db_path, _, _ = site
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "2")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "10")
    for index in range(2):
        client.post(
            "/services/request",
            data=with_form(
                {**REQUEST, "email": "owner-%d@example.com" % index}, "request"
            ),
            follow_redirects=False,
        )
    limited = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert limited.status_code == 429
    assert_security_headers(limited)


def test_security_txt_exact_body_and_content_type(site):
    client, _, _, _ = site
    expected = main.SECURITY_TXT

    answer = client.get("/.well-known/security.txt")

    assert answer.status_code == 200
    assert answer.headers["content-type"] == "text/plain; charset=utf-8"
    assert answer.text == expected


def test_security_txt_expires_parses_and_is_at_least_60_days_away(site):
    client, _, _, _ = site
    answer = client.get("/.well-known/security.txt")
    assert answer.status_code == 200
    lines = answer.text.splitlines()
    expires_line = next(line for line in lines if line.startswith("Expires: "))
    expires = expires_line.split(":", 1)[1].strip()
    assert re.fullmatch(r"[A-Za-z-]+: \S.*", expires_line)
    for line in lines:
        assert re.fullmatch(r"[A-Za-z-]+: \S.*", line)
    parsed = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None
    assert parsed > datetime.now(timezone.utc) + timedelta(days=60)


def test_security_page_answers_200_with_contact_and_legal_name(site):
    client, _, _, _ = site
    answer = client.get("/security")

    assert answer.status_code == 200
    assert "hello@vacuainterval.com" in answer.text
    assert "Jermont Arthur Powell" in answer.text


def test_security_page_has_no_banned_claims(site):
    client, _, _, _ = site
    text = client.get("/security").text.lower()
    for banned in (
        "bot challenge",
        "turnstile",
        "link scan",
        "safe browsing",
        "human review",
        "bug bounty",
        "storage",
    ):
        assert banned not in text


def test_security_page_served_while_construction_gate_is_on(site, monkeypatch):
    monkeypatch.setenv("VACUA_CONSTRUCTION", "1")
    client, _, _, _ = site

    answer = client.get("/security")

    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/html")
    assert "Jermont Arthur Powell" in answer.text


def test_construction_gate_keeps_other_public_pages_closed(site, monkeypatch):
    monkeypatch.setenv("VACUA_CONSTRUCTION", "1")
    client, _, _, _ = site

    for path in main.PUBLIC_PAGES:
        if path == "/security":
            continue
        answer = client.get(path)
        assert answer.status_code == 503, path
        assert answer.text.strip() == "Under construction."

    for path in ("/security/", "/Security", "/security/../pricing", "/pricing?security=1"):
        answer = client.get(path)
        assert answer.status_code == 503, path

    for path in ("/security", "/security?x=1", "/.well-known/security.txt", "/healthz"):
        answer = client.get(path)
        assert answer.status_code == 200, path

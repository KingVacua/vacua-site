"""Adversarial tests for the HTTP layer, static files, origins, errors and tokens."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app import canon, limits, main, owner, security, store, tokens
from form_helpers import with_form

ROOT = Path(__file__).resolve().parent.parent
KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
ROTATED_OWNER_TOKEN = "rotated-owner-token-0123456789abcdef"
REQUEST = {
    "name": "Sam Reader",
    "email": "sam@example.com",
    "repository": "https://example.org/example-org/sample-app",
    "note": "Please check the build.",
}


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setattr(main, "_owner_customers", lambda: ([], False))
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path, tmp_path


def security_headers_present(answer):
    for name, value in security.SECURITY_HEADERS.items():
        if name.lower() == "content-security-policy":
                assert answer.headers.get(name.lower(), "").startswith("default-src 'self'; script-src 'self'")
        else:
            assert answer.headers.get(name.lower()) == value, name
    assert answer.headers.get("content-security-policy", "").startswith("default-src 'self'; script-src 'self'")
    assert answer.headers["cache-control"]
    assert answer.headers["x-content-type-options"] == "nosniff"


def waitlist_emails(db_path):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(
                "select email from waitlist order by id"
            ).fetchall()
        except sqlite3.OperationalError:
            return []


def request_rows(db_path):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(
                "select name, email, repository, note from service_requests order by id"
            ).fetchall()
        except sqlite3.OperationalError:
            return []


def seed_request(db_path):
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, owner_note, handled_at, created_at)"
            " values (?, ?, ?, ?, '', NULL, ?)",
            (
                "Sam Reader",
                "sam@example.com",
                "https://example.org/example-org/sample-app",
                "Visitor note.",
                now,
            ),
        )
        return cur.lastrowid


def row_handled_at(db_path, request_id):
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "select handled_at from service_requests where id = ?", (request_id,)
        ).fetchone()
    return row[0] if row else None


def reset_owner_tries(db_path):
    with sqlite3.connect(db_path) as conn:
        try:
            conn.execute("delete from address_attempts where scope = 'owner'")
        except sqlite3.OperationalError:
            pass


def form_token_from(html):
    match = re.search(r'name="owner_form" value="([0-9a-f]{64})"', html)
    assert match, "owner form token not found"
    return match.group(1)


def assert_plain_plain_text(answer, status, line=None):
    assert answer.status_code == status, (status, answer.status_code, answer.text[:200])
    assert answer.headers["content-type"].startswith("text/plain")
    assert "Traceback" not in answer.text
    assert 'File "' not in answer.text
    if line is not None:
        assert answer.text == line
    security_headers_present(answer)


def asgi_get(app, path, raw_path=None, query=b"", headers=None, method="GET"):
    """Send one raw ASGI request without client-side URL normalization."""

    async def run():
        lower_headers = [
            (name.lower().encode("latin1"), value.encode("latin1"))
            for name, value in (headers or [("host", "testserver")])
        ]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": raw_path if raw_path is not None else path.encode("latin1"),
            "query_string": query,
            "root_path": "",
            "headers": lower_headers,
            "client": ("10.0.0.2", 50000),
            "server": ("testserver", 80),
            "state": {},
        }
        body = b""
        status = None
        response_headers = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            nonlocal body, status, response_headers
            if message["type"] == "http.response.start":
                status = message["status"]
                response_headers = message.get("headers", [])
            elif message["type"] == "http.response.body":
                body += message.get("body", b"")

        await app(scope, receive, send)
        return status, response_headers, body

    return asyncio.run(run())


# Path traversal and static serving


def test_static_traversal_encoded_backslash_absolute_and_null_never_serve_outside(site):
    client, _db_path, _tmp_path = site
    bad_requests = [
        "/static/../app/main.py",
        "/static/%2e%2e/app/main.py",
        "/static/..%2fapp%2fmain.py",
        "/static/%2e%2e%2fapp%2fmain.py",
        "/static/..%5capp%5cmain.py",
        "/static/%5c..%5capp%5cmain.py",
        "/static//etc/passwd",
        "/static/%2fetc%2fpasswd",
        "/static/style.css%00.txt",
        "/static/%00.css",
        "/static/..%252fapp%252fmain.py",
        "/static/app/main.py",
    ]
    outside = [
        str(ROOT / "app" / "main.py"),
        "app.main",
        "FORMAT",
        "root:",
        "Traceback",
    ]
    for path in bad_requests:
        answer = client.get(path)
        assert answer.status_code == 404, (path, answer.status_code, answer.text[:120])
        assert answer.headers["content-type"].startswith("text/html")
        assert "Page not found" in answer.text
        for text in outside:
            assert text not in answer.text, (path, text)
        security_headers_present(answer)

    # Raw ASGI paths bypass client URL cleanup and use literal dot segments.
    raw_cases = [
        "/static/../app/main.py",
        "/static/..\\app\\main.py",
        "/static//etc/passwd",
        "/static/style.css\x00",
        "/static/../app/static/style.css",
    ]
    for path in raw_cases:
        status, headers, body = asgi_get(main.app, path)
        text = body.decode("utf-8", "replace")
        header_map = {key.decode().lower(): value.decode() for key, value in headers}
        assert status == 404, (path, status, text[:120])
        assert "Page not found" in text, (path, text[:120])
        assert "FORMAT" not in text and "root:" not in text
        assert header_map.get("x-content-type-options") == "nosniff"
        assert header_map.get("content-security-policy", "").startswith("default-src 'self'")

    good = client.get("/static/style.css")
    assert good.status_code == 200
    assert "body" in good.text
    security_headers_present(good)
    image = client.get("/static/preview.png")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"


def test_static_symlink_to_outside_and_symlink_directory_are_refused(site):
    client, _db_path, tmp_path = site
    unknown = client.get("/no-such-page")
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("OUTSIDE-SECRET-VALUE", encoding="utf-8")
    link = ROOT / "app" / "static" / "__audit_link.txt"
    directory_link = ROOT / "app" / "static" / "__audit_dir"
    link.symlink_to(outside)
    directory_link.symlink_to(tmp_path, target_is_directory=True)
    try:
        for path in (
            "/static/__audit_link.txt",
            "/static/__audit_dir/outside-secret.txt",
        ):
            answer = client.get(path)
            assert answer.status_code == 404, (path, answer.status_code)
            assert answer.text == unknown.text
            assert "OUTSIDE-SECRET-VALUE" not in answer.text
            security_headers_present(answer)
    finally:
        if link.is_symlink():
            link.unlink()
        if directory_link.is_symlink():
            directory_link.unlink()


def test_missing_static_file_gives_the_plain_404_page_and_headers(site):
    client, _db_path, _tmp_path = site
    unknown = client.get("/no-such-page")
    answer = client.get("/static/not-there.css")
    assert answer.status_code == 404
    assert answer.text == unknown.text
    assert "Page not found" in answer.text
    assert "Traceback" not in answer.text
    security_headers_present(answer)


def test_canon_panel_symlink_to_outside_file_is_hidden(tmp_path, caplog):
    canon_dir = tmp_path / "canon"
    canon_dir.mkdir()
    outside = tmp_path / "outside-canon.json"
    data = {
        "source": {
            "repo": "KingVacua/VacuaInterval-Canon",
            "file": "characters/CHR-001.md",
            "commit": "a" * 40,
        },
        "character": "Outside Name",
        "action": "Outside Name walks to the door.",
        "image": "",
        "image_alt": "",
        "caption": "",
    }
    outside.write_text(json.dumps(data), encoding="utf-8")
    link = canon_dir / "canon_link.json"
    link.symlink_to(outside)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        assert canon.panel(link, root=canon_dir) is None
    lines = [record.getMessage() for record in caplog.records]
    assert lines == [
        "canon panel hidden: canon_link.json: symlink points outside the canon folder"
    ]
    assert str(outside) not in caplog.text
    assert str(tmp_path) not in caplog.text
    assert "Outside Name" not in caplog.text


# Request handling


def test_oversized_body_content_length_and_chunked_refused_without_store_write(
    site, monkeypatch
):
    client, db_path, _tmp_path = site
    calls = []
    for name in ("begin", "add_service_request_with_id"):
        original = getattr(store, name)

        def make_wrapper(label, target):
            def wrapper(*args, **kwargs):
                calls.append(label)
                return target(*args, **kwargs)

            return wrapper

        monkeypatch.setattr(store, name, make_wrapper(name, original))

    too_big_signup = b"email=" + b"a" * (limits.MAX_SIGNUP_BODY_BYTES + 100)
    answer = client.post(
        "/join",
        content=too_big_signup,
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert_plain_plain_text(answer, 413, limits.TOO_BIG_LINE)

    def chunked():
        for _ in range(10):
            yield b"x" * 1000

    chunked_answer = client.post(
        "/join",
        content=chunked(),
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert_plain_plain_text(chunked_answer, 413, limits.TOO_BIG_LINE)

    too_big_request = b"note=" + b"a" * (limits.MAX_REQUEST_BODY_BYTES + 100)
    request_answer = client.post(
        "/services/request",
        content=too_big_request,
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert_plain_plain_text(request_answer, 413, limits.REQUEST_TOO_BIG_LINE)

    assert calls == []
    assert waitlist_emails(db_path) == []
    assert request_rows(db_path) == []


def test_wrong_content_type_missing_and_duplicated_fields_refused_without_write(
    site, monkeypatch
):
    client, db_path, _tmp_path = site
    calls = []
    for name in ("begin", "add_service_request_with_id"):
        original = getattr(store, name)

        def make_wrapper(label, target):
            def wrapper(*args, **kwargs):
                calls.append(label)
                return target(*args, **kwargs)

            return wrapper

        monkeypatch.setattr(store, name, make_wrapper(name, original))

    for body, headers in (
        (b'{"email": "reader@example.com"}', {"content-type": "application/json"}),
        (b"email=reader@example.com", {"content-type": "text/plain"}),
    ):
        answer = client.post(
            "/join", content=body, headers=headers, follow_redirects=False
        )
        assert_plain_plain_text(answer, 400, limits.BAD_FORM_LINE)
    missing_type = client.post(
        "/join", content=b"email=reader@example.com", follow_redirects=False
    )
    assert_plain_plain_text(missing_type, 400, limits.BAD_FORM_LINE)

    for body, headers in (
        (b'{"name": "Sam"}', {"content-type": "application/json"}),
        (b"name=Sam", {"content-type": "text/plain"}),
    ):
        answer = client.post(
            "/services/request", content=body, headers=headers, follow_redirects=False
        )
        assert_plain_plain_text(answer, 400, limits.REQUEST_BAD_FORM_LINE)

    missing_email = client.post(
        "/join",
        content=b"source=landing",
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert missing_email.status_code == 303
    assert missing_email.headers["location"] == "/?error=bad"
    security_headers_present(missing_email)

    missing_request = client.post(
        "/services/request",
        content=b"note=hello",
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert_plain_plain_text(missing_request, 400, main.CONTENT["services"]["errors"]["name"])

    duplicate_join = client.post(
        "/join",
        content=b"email=one@example.com&email=two@example.com",
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert_plain_plain_text(duplicate_join, 400, limits.BAD_FORM_LINE)

    duplicate_join_multipart = client.post(
        "/join",
        files=[
            ("email", (None, "one@example.com")),
            ("email", (None, "two@example.com")),
        ],
        follow_redirects=False,
    )
    assert_plain_plain_text(duplicate_join_multipart, 400, limits.BAD_FORM_LINE)

    duplicate_request = client.post(
        "/services/request",
        content=(
            b"name=One&name=Two&email=two@example.com"
            b"&repository=https://example.org/example-org/sample-app"
        ),
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert_plain_plain_text(
        duplicate_request, 400, limits.REQUEST_BAD_FORM_LINE
    )

    assert calls == []
    assert waitlist_emails(db_path) == []
    assert request_rows(db_path) == []


def test_non_utf8_form_bytes_refused_plain_without_store_write(site, monkeypatch):
    client, db_path, _tmp_path = site
    calls = []
    for name in ("begin", "add_service_request_with_id"):
        original = getattr(store, name)

        def make_wrapper(label, target):
            def wrapper(*args, **kwargs):
                calls.append(label)
                return target(*args, **kwargs)

            return wrapper

        monkeypatch.setattr(store, name, make_wrapper(name, original))

    join_bodies = [
        b"email=\xff\xfe",
        b"email=%ff%fe",
        b"\xff\xfe=x&email=reader@example.com",
        b"email=reader@example.com&source=%ff",
    ]
    for body in join_bodies:
        answer = client.post(
            "/join",
            content=body,
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        )
        assert_plain_plain_text(answer, 400, limits.BAD_FORM_LINE)

    request_bodies = [
        b"name=\xff\xfe&email=reader@example.com&repository=https://example.org/a/b",
        b"name=Sam&email=%ff&repository=https://example.org/a/b",
        b"\xff\xfe=x&name=Sam&email=reader@example.com&repository=https://example.org/a/b",
    ]
    for body in request_bodies:
        answer = client.post(
            "/services/request",
            content=body,
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        )
        assert_plain_plain_text(answer, 400, limits.REQUEST_BAD_FORM_LINE)

    assert calls == []
    assert waitlist_emails(db_path) == []
    assert request_rows(db_path) == []


def test_very_long_url_query_and_many_query_keys_refused_before_route_work(
    site, monkeypatch
):
    client, _db_path, _tmp_path = site
    calls = []
    monkeypatch.setattr(store, "count_confirmed", lambda: calls.append("count") or 0)
    marker = "SECRET-query-marker-0123456789"

    long_path = client.get("/" + "a" * 20000)
    assert_plain_plain_text(long_path, 414)
    assert marker not in long_path.text and marker not in long_path.headers.get(
        "location", ""
    )

    long_query = client.get("/?x=" + "a" * 20000)
    assert_plain_plain_text(long_query, 414)

    long_query_marker = client.get("/?token=" + marker + "&x=" + "a" * 20000)
    assert_plain_plain_text(long_query_marker, 414)
    assert marker not in long_query_marker.text

    many_repeated = client.get("/?" + "&".join("joined=1" for _ in range(200)))
    assert_plain_plain_text(many_repeated, 400)

    many_keys = client.get("/?" + "&".join("k%d=1" % index for index in range(200)))
    assert_plain_plain_text(many_keys, 400)

    assert calls == [], calls


# Origin and cookie rules


def origin_variants():
    return [
        ("wrong host", [("Origin", "https://evil.example")]),
        ("lookalike host", [("Origin", "http://testserver.evil.example")]),
        ("null origin", [("Origin", "null")]),
        ("empty origin", [("Origin", "")]),
        ("wrong scheme", [("Origin", "ftp://testserver")]),
        ("userinfo", [("Origin", "http://evil.example@testserver")]),
        ("wrong referer", [("Referer", "https://evil.example/page")]),
        ("empty referer", [("Referer", "")]),
        (
            "duplicate origin same and evil",
            [("Origin", "http://testserver"), ("Origin", "https://evil.example")],
        ),
        (
            "duplicate origin both same",
            [("Origin", "http://testserver"), ("Origin", "http://testserver")],
        ),
        (
            "duplicate referer",
            [("Referer", "http://testserver/"), ("Referer", "https://evil.example/")],
        ),
        (
            "same origin and duplicate referer",
            [
                ("Origin", "http://testserver"),
                ("Referer", "http://testserver/"),
                ("Referer", "http://testserver/owner"),
            ],
        ),
    ]


def test_cross_site_bad_origin_and_referer_refused_on_public_forms(site, monkeypatch):
    client, db_path, _tmp_path = site
    calls = []
    for name in (
        "allow_form_post",
        "record_form_refusal",
        "begin",
        "add_service_request_with_id",
    ):
        original = getattr(store, name)

        def make_wrapper(label, target):
            def wrapper(*args, **kwargs):
                calls.append(label)
                return target(*args, **kwargs)

            return wrapper

        monkeypatch.setattr(store, name, make_wrapper(name, original))

    join_body = b"email=cross@example.com"
    request_body = (
        b"name=Cross&email=cross@example.com"
        b"&repository=https://example.org/example-org/sample-app"
    )
    for name, variant in origin_variants():
        headers = [("content-type", "application/x-www-form-urlencoded")] + variant
        join = client.post(
            "/join",
            content=join_body,
            headers=headers,
            follow_redirects=False,
        )
        assert_plain_plain_text(join, 403, limits.BAD_FORM_LINE)
        request = client.post(
            "/services/request",
            content=request_body,
            headers=headers,
            follow_redirects=False,
        )
        assert_plain_plain_text(request, 403, limits.REQUEST_BAD_FORM_LINE)

    assert calls == [], calls
    assert waitlist_emails(db_path) == []
    assert request_rows(db_path) == []


def test_same_origin_and_missing_origin_policy_for_public_forms(site):
    client, db_path, _tmp_path = site

    join_same = client.post(
        "/join",
        data=with_form({"email": "same-origin@example.com"}, "waitlist"),
        headers={"Origin": "http://testserver"},
        follow_redirects=False,
    )
    assert join_same.status_code == 303
    assert join_same.headers["location"].startswith("/?joined=1")

    join_referer = client.post(
        "/join",
        data=with_form({"email": "same-referer@example.com"}, "waitlist"),
        headers={"Referer": "http://testserver/"},
        follow_redirects=False,
    )
    assert join_referer.status_code == 303

    join_missing = client.post(
        "/join",
        data=with_form({"email": "missing-origin@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert join_missing.status_code == 303

    request_fields = {**REQUEST, "email": "same-request@example.com"}
    request_same = client.post(
        "/services/request",
        data=with_form(request_fields, "request"),
        headers={"Origin": "http://testserver"},
        follow_redirects=False,
    )
    assert request_same.status_code == 200

    request_missing = client.post(
        "/services/request",
        data=with_form(
            {**REQUEST, "email": "missing-origin-request@example.com"}, "request"
        ),
        follow_redirects=False,
    )
    assert request_missing.status_code == 200

    assert sorted(email for (email,) in waitlist_emails(db_path)) == [
        "missing-origin@example.com",
        "same-origin@example.com",
        "same-referer@example.com",
    ]
    assert len(request_rows(db_path)) == 2


def test_owner_actions_refuse_bad_origins_and_keep_missing_origin_policy(site):
    client, db_path, _tmp_path = site
    request_id = seed_request(db_path)
    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    form_token = form_token_from(page.text)
    handled_url = "/owner/requests/%d/handled" % request_id
    variants = [
        ("empty origin", [("Origin", "")]),
        ("null origin", [("Origin", "null")]),
        (
            "duplicate origin same and evil",
            [("Origin", "http://testserver"), ("Origin", "https://evil.example")],
        ),
        (
            "duplicate origin both same",
            [("Origin", "http://testserver"), ("Origin", "http://testserver")],
        ),
        (
            "duplicate referer",
            [("Referer", "http://testserver/"), ("Referer", "https://evil.example/")],
        ),
        (
            "same origin and duplicate referer",
            [
                ("Origin", "http://testserver"),
                ("Referer", "http://testserver/owner"),
                ("Referer", "http://testserver/owner"),
            ],
        ),
    ]
    for name, headers in variants:
        reset_owner_tries(db_path)
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "update service_requests set handled_at = NULL where id = ?",
                (request_id,),
            )
        answer = client.post(
            handled_url,
            data={"owner_form": form_token},
            headers=headers,
            follow_redirects=False,
        )
        assert answer.status_code == 404, (name, answer.status_code)
        assert row_handled_at(db_path, request_id) is None, name
        security_headers_present(answer)

    reset_owner_tries(db_path)
    missing_origin = client.post(
        handled_url,
        data={"owner_form": form_token},
        follow_redirects=False,
    )
    assert missing_origin.status_code == 303
    assert missing_origin.headers["location"] == "/owner?done=handled"
    assert row_handled_at(db_path, request_id) is not None


def test_owner_action_refuses_duplicate_and_non_utf8_form_fields(site):
    client, db_path, _tmp_path = site
    request_id = seed_request(db_path)
    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    form_token = form_token_from(page.text)
    handled_url = "/owner/requests/%d/handled" % request_id
    cases = [
        (
            "duplicate owner_form",
            [
                ("owner_form", form_token),
                ("owner_form", "0" * 64),
            ],
            "application/x-www-form-urlencoded",
        ),
        (
            "non utf8 field",
            b"owner_form=\xff\xfe",
            "application/x-www-form-urlencoded",
        ),
        (
            "non utf8 key",
            b"\xff\xfe=1&owner_form=" + form_token.encode(),
            "application/x-www-form-urlencoded",
        ),
    ]
    for name, data, content_type in cases:
        reset_owner_tries(db_path)
        answer = client.post(
            handled_url,
            content=data,
            headers={"content-type": content_type},
            follow_redirects=False,
        )
        assert answer.status_code == 404, (name, answer.status_code)
        assert row_handled_at(db_path, request_id) is None, name


def test_cookie_flags_stay_http_only_same_site_and_secure_when_live(site, monkeypatch):
    client, db_path, _tmp_path = site

    http_join = client.post(
        "/join",
        data=with_form({"email": "http-cookie@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert http_join.status_code == 303
    cookie = http_join.headers.get("set-cookie", "").lower()
    assert "vacua_leave=" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie
    assert "secure" not in cookie

    https_join = TestClient(main.app, base_url="https://testserver").post(
        "/join",
        data=with_form({"email": "https-cookie@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert https_join.status_code == 303
    https_cookie = https_join.headers.get("set-cookie", "").lower()
    assert "vacua_leave=" in https_cookie
    assert "httponly" in https_cookie
    assert "samesite=lax" in https_cookie
    assert "secure" in https_cookie

    monkeypatch.setenv("VACUA_BASE_URL", "https://vacua.example")
    base_https_join = client.post(
        "/join",
        data=with_form({"email": "base-https-cookie@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert "secure" in base_https_join.headers.get("set-cookie", "").lower()
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")

    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "10.0.0.1")
    with TestClient(
        main.app, base_url="http://testserver", client=("10.0.0.1", 50000)
    ) as trusted:
        trusted_join = trusted.post(
            "/join",
            data=with_form({"email": "trusted-cookie@example.com"}, "waitlist"),
            headers={"X-Forwarded-Proto": "https"},
            follow_redirects=False,
        )
        assert trusted_join.status_code == 303
        trusted_cookie = trusted_join.headers.get("set-cookie", "").lower()
        assert "vacua_leave=" in trusted_cookie
        assert "httponly" in trusted_cookie
        assert "samesite=lax" in trusted_cookie
        assert "secure" in trusted_cookie

        owner_page = trusted.get(
            "/owner",
            params={"token": OWNER_TOKEN},
            headers={"X-Forwarded-Proto": "https"},
        )
        assert owner_page.status_code == 200
        owner_cookie = owner_page.headers.get("set-cookie", "").lower()
        assert "vacua_owner=" in owner_cookie
        assert "httponly" in owner_cookie
        assert "samesite=lax" in owner_cookie
        assert "path=/owner" in owner_cookie
        assert "secure" in owner_cookie
        assert "domain=" not in owner_cookie

    with TestClient(
        main.app, base_url="http://testserver", client=("10.0.0.2", 50000)
    ) as untrusted:
        untrusted_join = untrusted.post(
            "/join",
            data=with_form({"email": "untrusted-cookie@example.com"}, "waitlist"),
            headers={"X-Forwarded-Proto": "https"},
            follow_redirects=False,
        )
        assert untrusted_join.status_code == 303
        untrusted_cookie = untrusted_join.headers.get("set-cookie", "").lower()
        assert "httponly" in untrusted_cookie
        assert "samesite=lax" in untrusted_cookie
        assert "secure" not in untrusted_cookie

        owner_page = untrusted.get(
            "/owner",
            params={"token": OWNER_TOKEN},
            headers={"X-Forwarded-Proto": "https"},
        )
        assert owner_page.status_code == 200
        assert "secure" not in owner_page.headers.get("set-cookie", "").lower()

    http_owner = client.get("/owner", params={"token": OWNER_TOKEN})
    assert http_owner.status_code == 200
    owner_cookie = http_owner.headers.get("set-cookie", "").lower()
    assert "vacua_owner=" in owner_cookie
    assert "httponly" in owner_cookie
    assert "samesite=lax" in owner_cookie
    assert "path=/owner" in owner_cookie
    assert "max-age=%d" % owner.COOKIE_MAX_AGE in owner_cookie
    assert "secure" not in owner_cookie
    assert "domain=" not in owner_cookie

    https_owner = TestClient(main.app, base_url="https://testserver").get(
        "/owner", params={"token": OWNER_TOKEN}
    )
    assert https_owner.status_code == 200
    https_owner_cookie = https_owner.headers.get("set-cookie", "").lower()
    assert "httponly" in https_owner_cookie
    assert "samesite=lax" in https_owner_cookie
    assert "path=/owner" in https_owner_cookie
    assert "secure" in https_owner_cookie


def test_owner_cookie_and_form_token_are_invalid_after_owner_token_changes(site, monkeypatch):
    client, db_path, _tmp_path = site
    request_id = seed_request(db_path)
    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    form_token = form_token_from(page.text)
    handled_url = "/owner/requests/%d/handled" % request_id

    monkeypatch.setenv("VACUA_OWNER_TOKEN", ROTATED_OWNER_TOKEN)
    reset_owner_tries(db_path)
    old_cookie_page = client.get("/owner")
    assert old_cookie_page.status_code == 404
    reset_owner_tries(db_path)
    old_form_action = client.post(
        handled_url,
        data={"owner_form": form_token},
        follow_redirects=False,
    )
    assert old_form_action.status_code == 404
    assert row_handled_at(db_path, request_id) is None

    reset_owner_tries(db_path)
    client.cookies.clear()
    new_page = client.get("/owner", params={"token": ROTATED_OWNER_TOKEN})
    assert new_page.status_code == 200


# Error pages, headers and logs


def test_error_pages_headers_and_logs_never_expose_internal_details(site, caplog):
    client, db_path, tmp_path = site
    supplied_token = "SECRET-supplied-token-0123456789"
    db_url = "sqlite://" + str(db_path)
    boom_secret = "KingVacua/vacua-site SECRET-boom-value"
    forbidden = [
        "Traceback",
        'File "',
        str(tmp_path),
        str(ROOT),
        KEY,
        OWNER_TOKEN,
        "re_test",
        db_url,
        "sqlite://",
        "postgresql://",
        supplied_token,
        "KingVacua",
        "vacua-site",
        "VACUA_SECRET_KEY",
        "DATABASE_URL",
        "app/main.py",
        boom_secret,
    ]

    with caplog.at_level(logging.DEBUG):
        answers = [
            client.get("/no-such-page?token=" + supplied_token),
            client.get("/static/missing.css"),
            client.get("/owner?token=" + supplied_token),
            client.get("/confirm?token=" + supplied_token, follow_redirects=False),
            client.get("/leave?token=" + supplied_token),
        ]

        before = list(main.app.router.routes)

        def boom():
            raise RuntimeError(
                "boom %s %s %s %s"
                % (boom_secret, supplied_token, KEY, db_url)
            )

        main.app.add_api_route("/__boom_probe", boom, methods=["GET"])
        try:
            answers.append(client.get("/__boom_probe"))
        finally:
            main.app.router.routes[:] = before

        access_log = logging.getLogger("uvicorn.access")
        with caplog.at_level(logging.INFO, logger="uvicorn.access"):
            access_log.info(
                '%s - "%s %s HTTP/%s" %d',
                "10.0.0.5:5000",
                "GET",
                "/owner?token=" + OWNER_TOKEN,
                "1.1",
                404,
            )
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
                "/join?key=" + KEY,
                "1.1",
                200,
            )
            access_log.info(
                '%s - "%s %s HTTP/%s" %d',
                "10.0.0.5:5000",
                "GET",
                "/?dsn=" + db_url,
                "1.1",
                200,
            )
            access_log.info(
                '%s - "%s %s HTTP/%s" %d',
                "10.0.0.5:5000",
                "GET",
                "/KingVacua/vacua-site",
                "1.1",
                404,
            )

    forced = answers[-1]
    assert forced.status_code == 500
    assert forced.text == "Something went wrong. Try again later."
    security_headers_present(forced)
    for answer in answers:
        blob = answer.text + "\n" + "\n".join(
            "%s: %s" % item for item in answer.headers.items()
        )
        for item in forbidden:
            assert item not in blob, (answer.status_code, item, blob[:300])
        security_headers_present(answer)

    logged = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith(("app.", "uvicorn."))
    )
    for item in forbidden:
        assert item not in logged, (item, logged[:500])
    assert "[redacted]" in logged
    assert "[database]" in logged
    assert "[repo]" in logged


# Tokens and security helpers


def test_tokens_and_owner_helpers_compare_in_constant_time_and_refuse_bad_values(
    monkeypatch, caplog
):
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    calls = []
    original = tokens.hmac.compare_digest

    def spy(left, right):
        calls.append((left, right))
        return original(left, right)

    monkeypatch.setattr(tokens.hmac, "compare_digest", spy)

    good = tokens.make("reader@example.com", now=time.time(), ttl=600)
    import base64

    raw = base64.urlsafe_b64decode(good + "=" * (-len(good) % 4)).decode()
    payload, _, signature = raw.rpartition("|")
    changed = ("0" if signature[0] != "0" else "1") + signature[1:]
    forged = (
        base64.urlsafe_b64encode((payload + "|" + changed).encode())
        .decode()
        .rstrip("=")
    )
    with pytest.raises(tokens.BadToken):
        tokens.parse(forged)
    assert any(left == signature and right == changed for left, right in calls)

    calls.clear()
    assert owner.authorized("wrong-owner-token") is False
    assert any(right == "wrong-owner-token" for _left, right in calls)

    calls.clear()
    now = time.time()
    cookie = owner.cookie_value(now=now)
    cookie_raw = base64.urlsafe_b64decode(
        cookie + "=" * (-len(cookie) % 4)
    ).decode()
    cookie_payload, _, cookie_signature = cookie_raw.rpartition("|")
    changed_cookie = ("0" if cookie_signature[0] != "0" else "1") + cookie_signature[1:]
    bad_cookie = (
        base64.urlsafe_b64encode((cookie_payload + "|" + changed_cookie).encode())
        .decode()
        .rstrip("=")
    )
    assert owner.valid_cookie(bad_cookie, now=now) is False
    assert any(left == cookie_signature and right == changed_cookie for left, right in calls)

    calls.clear()
    form_token = owner.form_token(cookie)
    assert owner.valid_form_token(cookie, "0" * 64) is False
    assert any(left == form_token and right == "0" * 64 for left, right in calls)

    for bad in (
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
    ):
        with pytest.raises((tokens.BadToken, tokens.ExpiredToken)) as info:
            tokens.parse(bad)
        message = str(info.value)
        assert "Traceback" not in message
        assert "\n" not in message
        assert good not in message

    monkeypatch.setenv("VACUA_SECRET_KEY", "another-key-0123456789abcdef")
    with pytest.raises(tokens.BadToken):
        tokens.parse(good)
    assert owner.authorized("wrong") is False
    assert owner.valid_cookie("bad") is False

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app"):
        expired = tokens.make("reader@example.com", now=time.time() - 3 * 86400)
        with pytest.raises(tokens.ExpiredToken):
            tokens.parse(expired)
    assert expired not in caplog.text


def test_bad_token_values_on_routes_are_refused_plainly(site, monkeypatch):
    client, _db_path, _tmp_path = site
    supplied = "SECRET-bad-token-value-0123456789"
    confirm = client.get("/confirm", params={"token": supplied}, follow_redirects=False)
    assert confirm.status_code == 303
    assert confirm.headers["location"] == "/?error=link"
    assert supplied not in confirm.text
    assert supplied not in confirm.headers.get("location", "")
    security_headers_present(confirm)

    expired = tokens.make("reader@example.com", now=time.time() - 3 * 86400)
    expired_answer = client.get(
        "/confirm", params={"token": expired}, follow_redirects=False
    )
    assert expired_answer.status_code == 303
    assert expired_answer.headers["location"] == "/?error=expired"
    assert expired not in expired_answer.headers["location"]

    leave = client.get("/leave", params={"token": supplied})
    assert leave.status_code == 200
    assert supplied not in leave.text
    assert "Traceback" not in leave.text
    security_headers_present(leave)

    owner_answer = client.get("/owner", params={"token": supplied})
    assert owner_answer.status_code == 404
    assert supplied not in owner_answer.text
    assert "Traceback" not in owner_answer.text
    security_headers_present(owner_answer)


def test_token_limits_run_before_decode_hash_or_compare(site, monkeypatch):
    _client, _db_path, _tmp_path = site
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    huge = "a" * 10000

    decode_calls = []
    original_decode = tokens.base64.b64decode

    def decode_spy(*args, **kwargs):
        decode_calls.append(args)
        return original_decode(*args, **kwargs)

    monkeypatch.setattr(tokens.base64, "b64decode", decode_spy)
    with pytest.raises(tokens.BadToken):
        tokens.parse(huge)
    assert decode_calls == []

    hash_calls = []
    original_sha = tokens.hashlib.sha256

    def sha_spy(*args, **kwargs):
        hash_calls.append(args)
        return original_sha(*args, **kwargs)

    monkeypatch.setattr(tokens.hashlib, "sha256", sha_spy)
    assert tokens.fingerprint(huge) == ""
    assert tokens.fingerprint("") == ""
    assert hash_calls == []

    compare_calls = []
    original_compare = tokens.hmac.compare_digest

    def compare_spy(left, right):
        compare_calls.append((left, right))
        return original_compare(left, right)

    monkeypatch.setattr(tokens.hmac, "compare_digest", compare_spy)
    assert owner.authorized(huge) is False
    assert compare_calls == []

    owner_decode_calls = []
    monkeypatch.setattr(
        owner.base64,
        "b64decode",
        lambda *args, **kwargs: owner_decode_calls.append(args),
    )
    assert owner.valid_cookie(huge) is False
    assert owner_decode_calls == []


def test_owner_token_is_not_kept_in_urls_after_cookie_is_set(site):
    client, db_path, _tmp_path = site
    request_id = seed_request(db_path)
    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    assert OWNER_TOKEN not in page.text
    assert "?token=" not in page.text
    assert OWNER_TOKEN not in page.headers.get("set-cookie", "")
    assert "vacua_owner=" in page.headers.get("set-cookie", "")
    form_token = form_token_from(page.text)
    assert form_token != OWNER_TOKEN
    actions = re.findall(r'action="([^"]+)"', page.text)
    assert actions
    for action in actions:
        assert "token=" not in action, action
    assert "/owner/requests/%d/handled" % request_id in actions
    assert "/owner/requests/%d/note" % request_id in actions

    followup = client.get("/owner")
    assert followup.status_code == 200
    assert "set-cookie" not in followup.headers
    assert "?token=" not in followup.text

    action = client.post(
        "/owner/requests/%d/handled" % request_id,
        data={"owner_form": form_token},
        follow_redirects=False,
    )
    assert action.status_code == 303
    assert action.headers["location"] == "/owner?done=handled"
    assert "token=" not in action.headers["location"]
    assert OWNER_TOKEN not in action.headers.get("location", "")
    assert row_handled_at(db_path, request_id) is not None


def test_too_many_request_headers_are_refused_before_routing():
    headers = [("host", "testserver")] + [
        ("x-extra-%d" % index, "1") for index in range(main.MAX_REQUEST_HEADERS)
    ]
    status, response_headers, body = asgi_get(main.app, "/", headers=headers)
    assert status == 400
    assert body.decode("utf-8").strip() == main.MANY_REQUEST_HEADERS_LINE
    response_map = {key.decode().lower(): value.decode() for key, value in response_headers}
    assert response_map.get("x-content-type-options") == "nosniff"
    assert response_map.get("cache-control") == security.NO_STORE_CACHE_CONTROL


def test_oversized_request_headers_are_refused_before_routing():
    huge = "x" * (main.MAX_REQUEST_HEADER_BYTES + 1)
    status, response_headers, body = asgi_get(
        main.app, "/", headers=[("host", "testserver"), ("x-big", huge)]
    )
    assert status == 431
    assert body.decode("utf-8").strip() == main.LARGE_REQUEST_HEADERS_LINE
    response_map = {key.decode().lower(): value.decode() for key, value in response_headers}
    assert response_map.get("x-content-type-options") == "nosniff"
    assert response_map.get("cache-control") == security.NO_STORE_CACHE_CONTROL

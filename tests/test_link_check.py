"""Tests for the public link and internal-path checker."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "link_check.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("link_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


link_check = load_checker()


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(tmp_path / "links.db"))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setattr(main, "_owner_customers", lambda: ([], False))
    with TestClient(main.app) as test_client:
        yield test_client


def check_html(client, body, url="/"):
    html = "<!doctype html><html><body>%s</body></html>" % body
    return link_check.check_page(
        link_check.Page("page: test", url, html),
        client,
        app_main=main,
        content=CONTENT,
    )


def test_one_broken_internal_link_fails(client):
    findings, checked = check_html(client, '<a href="/no-such-page">Broken</a>')

    assert checked == 1
    assert findings
    assert any("page=page: test" in item for item in findings)
    assert any("link=/no-such-page" in item for item in findings)
    assert any("HTTP 404" in item for item in findings)


def test_one_missing_static_file_fails(client):
    findings, checked = check_html(
        client, '<img src="/static/not-there.png" alt="missing">'
    )

    assert checked == 1
    assert findings
    assert any("/static/not-there.png" in item for item in findings)
    assert any("static file answered HTTP 404" in item for item in findings)


def test_one_missing_anchor_fails(client):
    findings, checked = check_html(
        client, '<a href="/universe#not-an-anchor">Missing anchor</a>'
    )

    assert checked == 1
    assert findings
    assert any("/universe#not-an-anchor" in item for item in findings)
    assert any("anchor #not-an-anchor was not found on /universe" in item for item in findings)


def test_one_http_external_link_fails(client):
    findings, checked = check_html(
        client, '<a href="http://example.com/outside">Outside</a>'
    )

    assert checked == 1
    assert findings
    assert any("link=http://example.com/outside" in item for item in findings)
    assert any("external link must use https" in item for item in findings)


def test_one_non_public_link_fails(client):
    findings, checked = check_html(client, '<a href="/owner">Owner page</a>')

    assert checked == 1
    assert findings
    assert any("link=/owner" in item for item in findings)
    assert any("links to a non-public path" in item for item in findings)


def test_one_https_external_link_must_be_in_the_allowed_set(client):
    findings, checked = check_html(
        client, '<a href="https://example.com/outside">Outside</a>'
    )

    assert checked == 1
    assert findings
    assert any("external link is not in the allowed set" in item for item in findings)


def test_a_form_must_post_to_an_existing_route(client):
    bad_method, _ = check_html(
        client, '<form method="get" action="/join"><button>Join</button></form>'
    )
    bad_action, _ = check_html(
        client, '<form method="post" action="/no-such-form"><button>Send</button></form>'
    )
    good, _ = check_html(
        client, '<form method="post" action="/join"><button>Join</button></form>'
    )

    assert any("form method must be post" in item for item in bad_method)
    assert any("form action answered HTTP 404" in item for item in bad_action)
    assert good == []


def test_real_site_passes():
    answer = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stdout.startswith("PASS:"), answer.stdout
    assert "pages" in answer.stdout and "links checked" in answer.stdout
    assert "FAIL" not in answer.stdout


def test_openapi_schema_is_not_public(client):
    assert client.get("/openapi.json").status_code == 404


def test_non_public_probe_catches_a_reachable_internal_route(client):
    before = list(main.app.router.routes)
    main.app.add_api_route(
        "/reports/secret", lambda: {"ok": True}, methods=["GET"]
    )
    try:
        findings = link_check.check_non_public(client, main)
    finally:
        main.app.router.routes[:] = before

    assert any("/reports/secret" in item for item in findings), findings
    assert any("HTTP 200" in item for item in findings), findings

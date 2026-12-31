"""Tests for response security headers, HSTS, cache rules and CSP resources."""
import importlib.util
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app import limits, main, security, store
from app.content import CONTENT
from form_helpers import with_form

ROOT = Path(__file__).resolve().parent.parent
STYLE = ROOT / "app" / "static" / "style.css"
CHECKER_SCRIPT = ROOT / "scripts" / "public_words_check.py"
KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
REQUEST = {
    "name": "Sam Reader",
    "email": "owner@example.com",
    "repository": "https://example.org/example-org/sample-app",
    "note": "The test check fails on some changes.",
}


@pytest.fixture
def site(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(tmp_path / "headers.db"))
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
    with TestClient(main.app) as client:
        store.ensure_table()
        yield client, tmp_path


def csp_directives(header):
    directives = {}
    for part in header.split(";"):
        bits = part.strip().split()
        if bits:
            directives[bits[0].lower()] = [item.lower() for item in bits[1:]]
    return directives


def assert_required_headers(answer, hsts=False):
    for name, value in security.SECURITY_HEADERS.items():
        assert answer.headers[name.lower()] == value, (name, answer.headers.get(name.lower()))
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["referrer-policy"] in (
        "no-referrer",
        "same-origin",
        "strict-origin",
        "strict-origin-when-cross-origin",
    )
    assert answer.headers["x-frame-options"] == "DENY"
    permissions = answer.headers["permissions-policy"]
    for feature in (
        "camera=()",
        "microphone=()",
        "geolocation=()",
        "payment=()",
        "usb=()",
        "accelerometer=()",
        "gyroscope=()",
        "magnetometer=()",
        "interest-cohort=()",
    ):
        assert feature in permissions, permissions
    assert answer.headers["cross-origin-opener-policy"] == "same-origin"
    assert answer.headers["cross-origin-resource-policy"] == "same-origin"
    assert answer.headers["x-permitted-cross-domain-policies"] == "none"
    policy = answer.headers["content-security-policy"]
    directives = csp_directives(policy)
    assert directives["default-src"] == ["'self'"]
    assert directives["frame-ancestors"] == ["'none'"]
    for blocked in ("'unsafe-inline'", "'unsafe-eval'", "*", "data:"):
        assert blocked not in policy
    if hsts:
        assert (
            answer.headers["strict-transport-security"]
            == security.STRICT_TRANSPORT_SECURITY
        )
    else:
        assert "strict-transport-security" not in answer.headers


def test_every_required_header_is_on_success_redirect_404_and_form_answers(site):
    client, _tmp_path = site

    success = client.get("/universe")
    assert success.status_code == 200
    assert_required_headers(success)

    redirect = client.get("/confirm?token=not-a-valid-token", follow_redirects=False)
    assert redirect.status_code == 303
    assert_required_headers(redirect)

    not_found = client.get("/no-such-page")
    assert not_found.status_code == 404
    assert_required_headers(not_found)
    assert re.search(
        r'<link rel="stylesheet" href="/static/style\.css\?v=[0-9a-f]{6}">',
        not_found.text,
    )
    assert "Page not found" in not_found.text

    form_success = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert form_success.status_code == 200
    assert_required_headers(form_success)

    form_refusal = client.post(
        "/join",
        content=b"not a form",
        headers={"content-type": "application/json"},
        follow_redirects=False,
    )
    assert form_refusal.status_code == 400
    assert_required_headers(form_refusal)

    form_redirect_refusal = client.post(
        "/join",
        data=with_form({"email": "not-an-email"}, "waitlist"),
        follow_redirects=False,
    )
    assert form_redirect_refusal.status_code == 303
    assert_required_headers(form_redirect_refusal)


def test_cache_rules_for_public_pages_and_private_answers(site):
    client, _tmp_path = site

    public = client.get("/universe")
    static = client.get("/static/style.css")
    assert public.headers["cache-control"] == security.PAGE_CACHE_CONTROL
    assert static.headers["cache-control"] == security.STATIC_CACHE_CONTROL

    for path in ("/", "/services", "/healthz"):
        answer = client.get(path)
        assert answer.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL, path
        assert answer.headers["pragma"] == security.NO_CACHE_PRAGMA, path

    created = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert created.status_code == 200
    assert created.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert created.headers["pragma"] == security.NO_CACHE_PRAGMA

    owner_page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert owner_page.status_code == 200
    assert owner_page.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert owner_page.headers["pragma"] == security.NO_CACHE_PRAGMA
    assert owner_page.headers["x-robots-tag"] == security.OWNER_ROBOTS_HEADER
    token_match = re.search(r'name="owner_form" value="([0-9a-f]{64})"', owner_page.text)
    id_match = re.search(r'action="/owner/requests/(\d+)/handled"', owner_page.text)
    assert token_match and id_match
    owner_action = client.post(
        "/owner/requests/%s/handled" % id_match.group(1),
        data={"owner_form": token_match.group(1)},
        follow_redirects=False,
    )
    assert owner_action.status_code == 303
    assert owner_action.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert owner_action.headers["pragma"] == security.NO_CACHE_PRAGMA
    assert owner_action.headers["x-robots-tag"] == security.OWNER_ROBOTS_HEADER

    owner_refused = client.get("/owner", params={"token": "wrong-token"})
    assert owner_refused.status_code == 404
    assert owner_refused.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert owner_refused.headers["pragma"] == security.NO_CACHE_PRAGMA
    assert owner_refused.headers["x-robots-tag"] == security.OWNER_ROBOTS_HEADER

    waitlist = client.post(
        "/join",
        data=with_form({"email": "header-reader@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert waitlist.status_code == 303
    assert "vacua_leave=" in waitlist.headers.get("set-cookie", "")
    assert waitlist.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert waitlist.headers["pragma"] == security.NO_CACHE_PRAGMA

    signed_in = client.get("/?joined=1&mail=sent")
    assert signed_in.status_code == 200
    assert "/leave?token=" in signed_in.text
    assert signed_in.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert signed_in.headers["pragma"] == security.NO_CACHE_PRAGMA

    leave = client.get("/leave?token=not-a-real-token")
    assert leave.status_code == 200
    assert leave.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert leave.headers["pragma"] == security.NO_CACHE_PRAGMA

    confirm = client.get("/confirm?token=not-a-real-token", follow_redirects=False)
    assert confirm.status_code == 303
    assert confirm.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert confirm.headers["pragma"] == security.NO_CACHE_PRAGMA

    request_success = client.post(
        "/services/request",
        data=with_form({**REQUEST, "email": "second@example.com"}, "request"),
        follow_redirects=False,
    )
    assert request_success.status_code == 200
    assert request_success.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert request_success.headers["pragma"] == security.NO_CACHE_PRAGMA

    request_refusal = client.post(
        "/services/request",
        content=b"not a form",
        headers={"content-type": "application/json"},
        follow_redirects=False,
    )
    assert request_refusal.status_code == 400
    assert request_refusal.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert request_refusal.headers["pragma"] == security.NO_CACHE_PRAGMA


def test_hsts_is_only_sent_for_https_or_trusted_proxy_https(site, monkeypatch):
    _client, _tmp_path = site

    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    with TestClient(
        main.app, base_url="http://testserver", client=("10.0.0.2", 50000)
    ) as plain:
        answer = plain.get("/universe")
        assert "strict-transport-security" not in answer.headers
        forwarded = plain.get("/universe", headers={"X-Forwarded-Proto": "https"})
        assert "strict-transport-security" not in forwarded.headers
        missing = plain.get("/no-such-page")
        assert "strict-transport-security" not in missing.headers

    with TestClient(
        main.app, base_url="https://testserver", client=("10.0.0.2", 50000)
    ) as direct:
        answer = direct.get("/universe")
        assert_required_headers(answer, hsts=True)
        missing = direct.get("/no-such-page")
        assert_required_headers(missing, hsts=True)

    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "10.0.0.1")
    with TestClient(
        main.app, base_url="http://testserver", client=("10.0.0.1", 50000)
    ) as trusted:
        answer = trusted.get("/universe", headers={"X-Forwarded-Proto": "https"})
        assert_required_headers(answer, hsts=True)
        forwarded = trusted.get(
            "/universe", headers={"Forwarded": "for=1.2.3.4;proto=https"}
        )
        assert_required_headers(forwarded, hsts=True)
        redirect = trusted.get(
            "/confirm?token=bad", headers={"X-Forwarded-Proto": "https"}, follow_redirects=False
        )
        assert_required_headers(redirect, hsts=True)
        no_hsts = trusted.get("/universe", headers={"X-Forwarded-Proto": "http"})
        assert_required_headers(no_hsts, hsts=False)

    with TestClient(
        main.app, base_url="http://testserver", client=("10.0.0.2", 50000)
    ) as unnamed:
        answer = unnamed.get("/universe", headers={"X-Forwarded-Proto": "https"})
        assert_required_headers(answer, hsts=False)

    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "yes")
    with TestClient(
        main.app, base_url="http://testserver", client=("10.0.0.2", 50000)
    ) as any_trusted:
        answer = any_trusted.get("/universe", headers={"X-Forwarded-Proto": "https"})
        assert_required_headers(answer, hsts=True)

    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "not a proxy")
    with TestClient(
        main.app, base_url="http://testserver", client=("10.0.0.2", 50000)
    ) as bad_setting:
        answer = bad_setting.get("/universe", headers={"X-Forwarded-Proto": "https"})
        assert_required_headers(answer, hsts=False)


class ResourceParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.resources = []
        self.inline = []
        self.forms = []

    def _add(self, tag, attr, value, directive):
        value = (value or "").strip()
        if value:
            self.resources.append((tag, attr, value, directive))

    def _handle(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        for key in values:
            if key.startswith("on"):
                self.inline.append((tag, key))
        if values.get("style", "").strip():
            self.inline.append((tag, "style attribute"))
        if tag == "script":
            script_type = (
                values.get("type", "").split(";", 1)[0].strip().lower()
            )
            if script_type == "application/ld+json":
                pass  # structured data, not executable script
            elif values.get("nonce", "").strip():
                pass  # nonce-protected inline script
            elif values.get("src", "").strip():
                self._add(tag, "src", values["src"], "script-src")
            else:
                self.inline.append((tag, "inline script"))
        elif tag == "style":
            self.inline.append((tag, "inline style"))
        elif tag == "link":
            rels = set(values.get("rel", "").lower().split())
            href = values.get("href", "").strip()
            if "canonical" in rels or "image_src" in rels:
                pass
            elif "stylesheet" in rels:
                self._add(tag, "href", href, "style-src")
            elif "icon" in rels:
                self._add(tag, "href", href, "img-src")
            elif "preload" in rels and href:
                kind = values.get("as", "").lower()
                directive = {
                    "style": "style-src",
                    "script": "script-src",
                    "image": "img-src",
                    "font": "font-src",
                }.get(kind, "default-src")
                self._add(tag, "href", href, directive)
        elif tag == "img":
            self._add(tag, "src", values.get("src"), "img-src")
            for part in values.get("srcset", "").split(","):
                candidate = part.strip().split(" ")[0] if part.strip() else ""
                self._add(tag, "srcset", candidate, "img-src")
        elif tag in ("iframe", "frame"):
            self._add(tag, "src", values.get("src"), "frame-src")
        elif tag in ("object", "embed"):
            attr = "data" if tag == "object" else "src"
            self._add(tag, attr, values.get(attr), "object-src")
        elif tag in ("video", "audio", "source"):
            self._add(tag, "src", values.get("src"), "media-src")
        elif tag == "form":
            self.forms.append(values.get("action", "").strip() or "/")

    def handle_starttag(self, tag, attrs):
        self._handle(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._handle(tag, attrs)


def parse_resources(html):
    parser = ResourceParser()
    parser.feed(html)
    return parser


def load_checker():
    spec = importlib.util.spec_from_file_location("public_words_check", CHECKER_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def directive_sources(directives, directive):
    return directives.get(directive, directives.get("default-src", []))


def test_csp_allows_every_real_page_resource_and_no_page_loads_third_party(site):
    client, _tmp_path = site
    page_headers = client.get("/").headers
    policy = page_headers["content-security-policy"]
    directives = csp_directives(policy)
    for directive, sources in directives.items():
        for source in sources:
            assert source in ("'self'", "'none'") or source.startswith("'nonce-"), (directive, source)

    pages = []
    for path in main.PUBLIC_PAGES:
        answer = client.get(path)
        assert answer.status_code == 200, path
        pages.append((path, answer.text))
    for path in ("/no-such-page", "/leave", "/?joined=1&mail=sent", "/?error=bad"):
        answer = client.get(path)
        pages.append((path, answer.text))
    owner = client.get("/owner", params={"token": OWNER_TOKEN})
    assert owner.status_code == 200
    pages.append(("/owner", owner.text))
    pages.extend(load_checker().render_public_pages())

    own_host = CONTENT["site"]["domain"].split("://")[-1].split("/")[0].lower()
    css = STYLE.read_text(encoding="utf-8")
    css = css.replace('@import url("/static/css/tokens.css");', "", 1)
    assert "@font-face" not in css.lower()
    assert "@import" not in css.lower()
    assert "url(" not in css.lower()
    assert "http://" not in css and "https://" not in css

    checked_resources = 0
    for label, html in pages:
        parsed = parse_resources(html)
        assert parsed.inline == [], (label, parsed.inline)
        for tag, attr, url, directive in parsed.resources:
            checked_resources += 1
            parts = urlsplit(url)
            scheme = parts.scheme.lower()
            assert scheme != "data", (label, tag, attr, url)
            assert scheme != "blob", (label, tag, attr, url)
            if scheme in ("http", "https") or url.startswith("//"):
                host = (parts.hostname or "").lower()
                assert host == own_host, (label, tag, attr, url)
            sources = directive_sources(directives, directive)
            assert "'self'" in sources, (
                label,
                tag,
                attr,
                url,
                directive,
                sources,
            )
        for action in parsed.forms:
            assert action.startswith("/") and not action.startswith("//"), (label, action)
            sources = directive_sources(directives, "form-action")
            assert "'self'" in sources, (label, action, sources)
            checked_resources += 1
    assert checked_resources > 0


@pytest.mark.parametrize("mode", ["dev", "production"])
def test_wrong_looking_requests_never_leak_internal_details(site, monkeypatch, mode):
    _client, tmp_path = site
    if mode == "production":
        monkeypatch.setenv("VACUA_BASE_URL", "https://vacuainterval.com")
        monkeypatch.setenv("VACUA_TRUSTED_PROXY", "yes")
        monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "resend")
        monkeypatch.setenv("VACUA_INTAKE_TOKEN", "intake-secret-0123456789")
        base_url = "https://testserver"
    else:
        monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
        monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
        monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
        monkeypatch.setenv("VACUA_INTAKE_TOKEN", "")
        base_url = "http://testserver"

    supplied_token = "wrong-looking-token-0123456789"
    forbidden = [
        "Traceback",
        'File "',
        str(tmp_path),
        str(ROOT),
        KEY,
        OWNER_TOKEN,
        "re_test",
        "intake-secret-0123456789",
        supplied_token,
        "VACUA_SECRET_KEY",
        "DATABASE_URL",
        "sqlite://",
        "app/main.py",
    ]

    with TestClient(
        main.app,
        base_url=base_url,
        client=("10.0.0.1", 50000),
        raise_server_exceptions=False,
    ) as client:
        answers = [
            client.get("/no-such-page?token=" + supplied_token),
            client.get("/owner?token=" + supplied_token),
            client.get("/owner/requests/abc/note?token=" + supplied_token),
            client.get("/confirm?token=" + supplied_token, follow_redirects=False),
            client.get("/leave?token=" + supplied_token),
            client.get("/%2e%2e/app/main.py"),
            client.get("/static/../app/main.py"),
            client.get("/?error=" + supplied_token + "&joined=" + supplied_token),
            client.post(
                "/join",
                content=("email=" + supplied_token).encode(),
                headers={"content-type": "application/json"},
                follow_redirects=False,
            ),
            client.post(
                "/join",
                content=b"x" * (limits.MAX_SIGNUP_BODY_BYTES + 100),
                headers={"content-type": "application/x-www-form-urlencoded"},
                follow_redirects=False,
            ),
            client.options("/owner"),
        ]

        before = list(main.app.router.routes)

        def boom():
            raise RuntimeError(
                "boom %s %s %s" % (supplied_token, KEY, str(tmp_path))
            )

        main.app.add_api_route("/__boom_probe", boom, methods=["GET"])
        try:
            answers.append(client.get("/__boom_probe"))
        finally:
            main.app.router.routes[:] = before

    for answer in answers:
        blob = answer.text + "\n" + "\n".join(
            "%s: %s" % item for item in answer.headers.items()
        )
        for item in forbidden:
            assert item not in blob, (mode, answer.status_code, item, blob[:300])
        assert "debug" not in answer.text.lower()
        assert "Something went wrong" not in answer.text or answer.status_code == 500

    forced_error = answers[-1]
    assert forced_error.status_code == 500
    assert_required_headers(forced_error, hsts=(mode == "production"))


def test_every_route_carries_shared_security_headers(site):
    client, _tmp_path = site
    paths = set()
    for route in main.app.routes:
        path = getattr(route, "path", None)
        if not isinstance(path, str) or not path.startswith("/"):
            continue
        paths.add(re.sub(r"\{[^}]+\}", "1", path))
    for path in sorted(paths):
        answer = client.get(path, follow_redirects=False)
        for name, value in security.SECURITY_HEADERS.items():
            assert answer.headers.get(name.lower()) == value, (path, name, answer.status_code)

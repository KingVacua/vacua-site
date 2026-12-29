"""Adversarial tests for the public-page guard scripts."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader, TemplateNotFound

from app import main
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
STYLE = ROOT / "app" / "static" / "style.css"
SCRIPTS = ROOT / "scripts"


def load_script(name: str, filename: str | None = None):
    path = SCRIPTS / (filename or ("%s.py" % name))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


public_words_check = load_script("public_words_check")
link_check = load_script("link_check")
a11y_check = load_script("a11y_check")
check_phone_layout = load_script("check_phone_layout")
access_check = load_script("access_check")
guard_files = load_script("guard_files")
site_check = load_script("site_check")


CLEAN_PAGE = """<!doctype html>
<html lang="en">
<head><title>Test page</title></head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header>
  <nav aria-label="Main"><a href="/">Home</a></nav>
</header>
<main id="main" tabindex="-1">
  <h1>Page title</h1>
  <h2>Section</h2>
  <img src="/static/preview.png" alt="A doorway">
  <form method="post" action="/join">
    <p class="error" id="signup-error" role="alert" aria-live="assertive">That email looks wrong. Check it and try again.</p>
    <label for="email">Your email</label>
    <p class="hint" id="email-hint">I send one mail to confirm your address.</p>
    <input id="email" name="email" type="email" aria-describedby="email-hint signup-error">
    <button type="submit">Join the list</button>
    <p class="form-message" id="signup-message" role="status" aria-live="polite" aria-atomic="true"></p>
  </form>
  <section class="join done" role="status" aria-live="polite">
    <h2>Done</h2>
    <p>Saved.</p>
  </section>
</main>
<footer><p>Site</p></footer>
</body>
</html>
"""

PHONE_HTML = (
    '<html><head><meta name="viewport" content="width=device-width">'
    "</head><body><p>ok</p></body></html>"
)
PHONE_CSS = "body { overflow-wrap: anywhere; box-sizing: border-box; }"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(tmp_path / "guards.db"))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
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


def a11y_findings(html, kind="page"):
    return a11y_check.check_page(
        a11y_check.Page("page: test", "/", html, kind)
    )


# Public words -------------------------------------------------------------


@pytest.mark.parametrize(
    "sample",
    [
        "DATABASE_URL",
        "GH_TOKEN",
        "/admin",
        "api endpoint",
        "/openapi.json",
        "issues/12",
        "/pull/7",
        "a" * 40,
        "feat/secret-branch",
        "refs/heads/main",
        "/home/person/app",
        "base.html",
        "FIXME",
        "&#103;ithub.com",
        "work<span></span>flow",
        '<script type="application/ld+json">{"name": "workflow"}</script>',
        "<!-- internal workflow note -->",
        '<input type="hidden" name="x" value="owner">',
    ],
)
def test_public_words_catches_expanded_terms_and_encoded_text(sample):
    findings = public_words_check.find_banned_words("<p>%s</p>" % sample)

    assert findings, sample


def test_public_words_catches_title_meta_alt_comments_and_jsonld():
    for html in (
        "<title>workflow</title>",
        '<meta name="description" content="KingVacua">',
        '<img src="/static/a.png" alt="owner">',
        "<!-- TODO: remove this note -->",
        '<script type="application/ld+json">{"author": "private"}</script>',
    ):
        assert public_words_check.find_banned_words(html), html


def test_public_words_catches_response_header_leaks():
    headers = {"x-internal-debug": "workflow", "content-type": "text/html"}

    assert "workflow" in public_words_check.find_header_leaks(headers)

    class FakeResponse:
        text = "<p>Clean page.</p>"

    FakeResponse.headers = headers
    states = public_words_check._response_states("http: /", FakeResponse)
    findings = public_words_check.scan(states)
    assert any("headers" in item and "workflow" in item for item in findings)


def test_public_words_allows_long_standard_header_name_but_catches_token_value():
    clean = {
        "content-security-policy-report-only": "default-src 'self'",
        "content-type": "text/html",
    }
    assert "token-shaped" not in public_words_check.find_header_leaks(clean)
    leaked = {"content-type": "Q" * 40}
    assert "token-shaped" in public_words_check.find_header_leaks(leaked)


def test_public_words_reports_a_template_it_cannot_read(monkeypatch, tmp_path):
    templates = tmp_path / "templates"
    templates.mkdir()
    empty_env = Environment(loader=FileSystemLoader(str(templates)))
    monkeypatch.setattr(public_words_check, "template_env", lambda strict=False: empty_env)
    errors: list[str] = []

    pages = public_words_check.render_public_pages(errors=errors)

    assert pages == []
    assert errors
    assert any("index.html" in line for line in errors), errors


def test_public_words_scans_assets_and_reports_bad_files(monkeypatch, tmp_path):
    (tmp_path / "app" / "templates").mkdir(parents=True)
    (tmp_path / "app" / "static").mkdir()
    (tmp_path / "app" / "templates" / "index.html").write_text("<p>ok</p>")
    (tmp_path / "app" / "static" / "style.css").write_text("/* workflow */")
    assets, problems = guard_files.public_text_assets(tmp_path)

    assert problems == []
    assert any(
        public_words_check.scan([asset]) for asset in assets
    ), assets

    (tmp_path / "app" / "static" / "bad.exe").write_bytes(b"x")
    lines: list[str] = []
    monkeypatch.setattr(public_words_check, "ROOT", tmp_path)
    monkeypatch.setattr(
        public_words_check, "render_public_pages", lambda errors=None: []
    )
    monkeypatch.setattr(
        public_words_check, "http_response_states", lambda: []
    )
    status = public_words_check.main(out=lines.append)

    assert status == 1, lines
    assert any("bad.exe" in line for line in lines), lines


def test_public_words_rejects_empty_input_and_sorts_output():
    lines: list[str] = []
    assert public_words_check.main(pages=[], out=lines.append) == 1
    assert lines and "no public pages" in lines[0]

    lines.clear()
    status = public_words_check.main(
        pages=[("page: test", "<p>workflow owner TODO</p>")],
        out=lines.append,
    )
    assert status == 1
    assert lines == sorted(lines)
    assert len(lines) >= 2


# File safety for link and access checks -----------------------------------


def make_project(tmp_path: Path) -> Path:
    (tmp_path / "app" / "templates").mkdir(parents=True)
    (tmp_path / "app" / "static").mkdir()
    (tmp_path / "app" / "templates" / "good.html").write_text("<p>ok</p>")
    (tmp_path / "app" / "static" / "good.css").write_text("body { color: #fff; }")
    return tmp_path


def test_guard_files_reports_each_unsafe_file_plainly(tmp_path):
    project = make_project(tmp_path)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"\x89PNG\r\n\x1a\noutside")
    templates = project / "app" / "templates"
    static = project / "app" / "static"
    (templates / "empty.html").write_text("")
    (templates / "wrong.txt").write_text("text")
    (templates / "huge.html").write_text("x" * (guard_files.MAX_PUBLIC_FILE_BYTES + 1))
    (templates / "link.html").symlink_to(outside)
    (static / "empty.css").write_text("")
    (static / "wrong.exe").write_text("text")
    (static / "huge.css").write_text("x" * (guard_files.MAX_PUBLIC_FILE_BYTES + 1))
    (static / "link.png").symlink_to(outside)
    (static / "wrong.png").write_text("this is not a png")
    unreadable = templates / "unreadable.html"
    unreadable.write_text("<p>secret</p>")
    unreadable.chmod(0)
    try:
        problems = guard_files.public_file_problems(project)
    finally:
        unreadable.chmod(0o644)

    text = "\n".join(problems)
    for name in (
        "empty.html",
        "wrong.txt",
        "huge.html",
        "link.html",
        "empty.css",
        "wrong.exe",
        "huge.css",
        "link.png",
        "wrong.png",
    ):
        assert name in text, (name, problems)
    if os.geteuid() != 0:
        assert "unreadable.html" in text, problems

    for url in (
        "/static/empty.css",
        "/static/wrong.exe",
        "/static/huge.css",
        "/static/link.png",
        "/static/wrong.png",
    ):
        reason = guard_files.static_file_problem(url, project)
        assert reason and url in reason, (url, reason)
    assert guard_files.static_file_problem("/static/missing.css", project) is None


def test_link_and_access_checks_fail_plainly_on_bad_public_files(
    monkeypatch, tmp_path
):
    project = make_project(tmp_path)
    (project / "app" / "templates" / "empty.html").write_text("")
    (project / "app" / "static" / "bad.exe").write_text("x")
    monkeypatch.setattr(link_check, "ROOT", project)
    monkeypatch.setattr(access_check, "ROOT", project)

    link_lines: list[str] = []
    assert link_check.run(out=link_lines.append) == 1
    assert link_lines[:-1] == sorted(link_lines[:-1])
    assert any("empty.html" in line for line in link_lines), link_lines
    assert any("bad.exe" in line for line in link_lines), link_lines

    access_lines: list[str] = []
    assert access_check.run(out=access_lines.append) == 1
    assert any("empty.html" in line for line in access_lines), access_lines
    assert any("bad.exe" in line for line in access_lines), access_lines


def test_link_check_reports_missing_template_with_its_name():
    class FailingClient:
        cookies = SimpleNamespace(clear=lambda: None, set=lambda *a, **k: None)

        def get(self, *args, **kwargs):
            raise TemplateNotFound("privacy.html")

    class Store:
        def ensure_table(self):
            return None

        def add(self, email):
            return "ok"

        def set_leave_token(self, email, token):
            return True

    class Tokens:
        def fingerprint(self, value):
            return value

    errors: list[str] = []
    pages = link_check._public_state_pages(
        FailingClient(),
        SimpleNamespace(PUBLIC_PAGES=("/",)),
        Store(),
        Tokens(),
        errors=errors,
    )

    assert pages == []
    assert errors
    assert any("privacy.html" in line for line in errors), errors


def test_link_check_rejects_empty_links_owner_admin_and_query_secrets(client):
    for body, needle in (
        ('<a href="">Empty</a>', "link is empty"),
        ('<img src="" alt="Empty">', "link is empty"),
        ('<a href="/admin">Admin</a>', "links to a non-public path"),
        ('<a href="/owner">Owner</a>', "links to a non-public path"),
        ('<a href="/?token=abc123">Token</a>', "query token or secret"),
        ('<a href="/universe?api_key=abc">Key</a>', "query token or secret"),
        ('<a href="/universe#access_token=abc">Frag</a>', "token or secret"),
        (
            '<a href="https://user:pass@vacuainterval.com/">Cred</a>',
            "credentials or a secret",
        ),
    ):
        findings, checked = check_html(client, body)
        assert checked == 1, body
        assert findings, body
        assert any(needle in item for item in findings), (body, findings)


def test_link_check_still_allows_the_real_removal_link(client):
    findings, checked = check_html(
        client, '<a href="/leave?token=sample_leave-Token_123">Remove</a>'
    )

    assert checked == 1
    assert findings == []


def test_link_check_static_problem_names_the_file(monkeypatch, tmp_path):
    project = make_project(tmp_path)
    (project / "app" / "static" / "empty.css").write_text("")
    monkeypatch.setattr(link_check, "ROOT", project)

    class NoFetch:
        def get(self, *args, **kwargs):
            raise AssertionError("the fetch must not run for an unsafe file")

    findings, checked = link_check.check_page(
        link_check.Page(
            "page: test",
            "/",
            '<!doctype html><html><body><link rel="stylesheet" href="/static/empty.css"></body></html>',
        ),
        NoFetch(),
        app_main=SimpleNamespace(PUBLIC_PAGES=("/",)),
        content=CONTENT,
    )

    assert checked == 1
    assert findings
    assert any("/static/empty.css" in item and "is empty" in item for item in findings)


def test_access_check_route_crash_is_a_plain_finding(monkeypatch):
    before = list(main.app.router.routes)

    def boom():
        raise RuntimeError("boom")

    main.app.add_api_route("/__guard_boom", boom, methods=["GET"])
    try:
        lines: list[str] = []
        status = access_check.main([], out=lines.append)
    finally:
        main.app.router.routes[:] = before

    assert status == 1, lines
    assert any("/__guard_boom" in line for line in lines), lines
    assert all("Traceback" not in line for line in lines)


# Accessibility ------------------------------------------------------------


def test_a11y_duplicate_and_missing_ids_fail():
    duplicate = CLEAN_PAGE.replace("<h1>Page title</h1>", '<h1 id="email">Page title</h1>')
    missing_target = CLEAN_PAGE.replace('<label for="email">', '<label for="absent">')
    missing_aria = CLEAN_PAGE.replace(
        '<h1>Page title</h1>', '<h1 aria-labelledby="no-such-id">Page title</h1>'
    )
    empty_label = CLEAN_PAGE.replace(
        '<label for="email">Your email</label>', '<label for="email"></label>'
    )

    assert any("duplicate id" in item for item in a11y_findings(duplicate))
    assert any('label for="absent" has no matching id' in item for item in a11y_findings(missing_target))
    assert any('aria-labelledby="no-such-id"' in item for item in a11y_findings(missing_aria))
    assert any("input has no label" in item for item in a11y_findings(empty_label))


def test_a11y_accepts_wrapped_and_labelledby_field_labels():
    field_block = (
        '<label for="email">Your email</label>\n'
        '    <p class="hint" id="email-hint">I send one mail to confirm your address.</p>\n'
        '    <input id="email" name="email" type="email" aria-describedby="email-hint signup-error">'
    )
    wrapped = CLEAN_PAGE.replace(
        field_block,
        '<label>Your email <input id="email" name="email" type="email" '
        'aria-describedby="email-hint signup-error"></label>\n'
        '    <p class="hint" id="email-hint">I send one mail to confirm your address.</p>',
    )
    labelledby = CLEAN_PAGE.replace(
        field_block,
        '<span id="email-label">Your email</span>\n'
        '    <p class="hint" id="email-hint">I send one mail to confirm your address.</p>\n'
        '    <input aria-labelledby="email-label" name="email" type="email" '
        'aria-describedby="email-hint signup-error">',
    )

    assert a11y_findings(wrapped) == []
    assert a11y_findings(labelledby) == []


def test_a11y_rejects_empty_or_missing_stylesheet(monkeypatch, tmp_path):
    assert any("stylesheet is empty" in item for item in a11y_check.check_css(""))

    missing = tmp_path / "missing.css"
    monkeypatch.setattr(a11y_check, "STYLE", missing)
    found = a11y_check.check_css()

    assert found
    assert any("missing.css" in item and "missing" in item for item in found), found


def test_a11y_rejects_empty_page_list(monkeypatch):
    css = STYLE.read_text(encoding="utf-8")
    lines: list[str] = []
    status = a11y_check.run(
        out=lines.append,
        pages=[],
        answers=[],
        css=css,
        client=object(),
        app_main=main,
        store=main.store,
        tokens=main.tokens,
        content=CONTENT,
    )

    assert status == 1, lines
    assert any("no pages were checked" in line for line in lines), lines


# Phone layout -------------------------------------------------------------


@pytest.mark.parametrize(
    "css, expected",
    [
        (".x { font-size: 10px; }", "small font-size 10px"),
        (".x { font: 600 10px/1.2 sans-serif; }", "small font-size 10px"),
        (".x { font-size: 0.8rem; }", "small font-size 0.8rem"),
        (".x { width: 40rem; }", "width 40rem"),
        (".x { min-width: 30em; }", "min-width 30em"),
        (".x { width: 120vw; }", "width 120vw"),
        (".x { width: 130%; }", "width 130%"),
        (".x { overflow-x: hidden; }", "overflow-x hidden"),
    ],
)
def test_phone_layout_catches_small_and_unit_overflow_css(css, expected):
    problems = check_phone_layout.check_page(PHONE_HTML, PHONE_CSS + " " + css)

    assert any(expected in item for item in problems), problems


def test_phone_layout_catches_inline_style_and_style_blocks():
    inline = PHONE_HTML.replace(
        "<p>ok</p>",
        '<p style="min-width: 900px; font-size: 10px">ok</p>',
    )
    inline_problems = check_phone_layout.check_page(inline, PHONE_CSS)
    assert any("inline min-width 900px" in item for item in inline_problems), inline_problems
    assert any("inline small font-size 10px" in item for item in inline_problems), inline_problems

    style_block = PHONE_HTML.replace(
        "</head>", "<style>.x { white-space: nowrap; width: 900px; }</style></head>"
    )
    block_problems = check_phone_layout.check_page(style_block, PHONE_CSS)
    assert any("white-space nowrap" in item for item in block_problems), block_problems
    assert any("width 900px" in item for item in block_problems), block_problems


def test_phone_layout_ignores_commented_rules_for_safety_and_flags_them_missing():
    commented_only = (
        "/* body { overflow-wrap: anywhere; box-sizing: border-box; } */"
    )
    problems = check_phone_layout.check_page(PHONE_HTML, commented_only)

    assert any("overflow-wrap" in item for item in problems), problems
    assert any("box-sizing" in item for item in problems), problems

    commented_width = PHONE_CSS + " /* .x { width: 900px; } */"
    assert "width 900px" not in check_phone_layout.check_page(
        PHONE_HTML, commented_width
    )


def test_phone_layout_rejects_empty_page_list_and_sorts_findings():
    lines: list[str] = []
    status = check_phone_layout._report([], [], PHONE_CSS, lines.append)
    assert status == 1
    assert any("no pages were checked" in line for line in lines)

    lines.clear()
    page = check_phone_layout.Page(
        "page: test",
        "/",
        PHONE_HTML.replace(
            "<p>ok</p>", '<p style="width: 900px; font-size: 10px">ok</p>'
        ),
    )
    status = check_phone_layout._report([page], [], PHONE_CSS, lines.append)
    assert status == 1
    assert lines[:-1] == sorted(lines[:-1])


def test_phone_layout_reports_missing_stylesheet_file(monkeypatch, tmp_path):
    missing = tmp_path / "missing.css"
    monkeypatch.setattr(check_phone_layout, "STYLE", missing)
    lines: list[str] = []
    page = check_phone_layout.Page("page: test", "/", PHONE_HTML)
    status = check_phone_layout.run(
        out=lines.append,
        pages=[page],
        answers=[],
        css=None,
    )

    assert status == 1, lines
    assert lines and "missing.css" in lines[0], lines


# Output behaviour ---------------------------------------------------------


@pytest.mark.parametrize(
    "script",
    [
        "public_words_check.py",
        "link_check.py",
        "a11y_check.py",
        "check_phone_layout.py",
        "access_check.py",
        "site_check.py",
    ],
)
def test_bad_flags_print_one_error_line_and_exit_one(script):
    answer = subprocess.run(
        [sys.executable, str(SCRIPTS / script), "--not-a-real-flag"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert answer.returncode == 1, answer.stdout + answer.stderr
    lines = [line for line in answer.stdout.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:"), lines
    assert "Traceback" not in answer.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["public_words_check.py"],
        ["link_check.py"],
        ["a11y_check.py"],
        ["check_phone_layout.py"],
        ["access_check.py"],
        ["access_check.py", "--list"],
    ],
)
def test_output_is_stable_under_two_hash_seeds(args):
    outputs = []
    for seed in ("1", "777"):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = seed
        answer = subprocess.run(
            [sys.executable, str(SCRIPTS / args[0]), *args[1:]],
            cwd=ROOT,
            capture_output=True,
            text=True,
            env=env,
            timeout=90,
        )
        assert answer.returncode == 0, answer.stdout + answer.stderr
        outputs.append(answer.stdout)
    assert outputs[0] == outputs[1]


def test_site_check_bad_flag_unit():
    lines: list[str] = []
    status = site_check.main(["--bad"], out=lines.append)

    assert status == 1
    assert lines == ["Error: site_check takes no arguments"]


def test_guard_files_reports_missing_expected_template_and_static(tmp_path):
    project = make_project(tmp_path)
    (project / "app" / "main.py").write_text("print('app')\n")

    problems = guard_files.public_file_problems(project)

    assert any("app/templates/index.html" in line and "missing" in line for line in problems)
    assert any("app/static/style.css" in line and "missing" in line for line in problems)


def test_public_words_check_fails_empty_page():
    findings = public_words_check.scan([("page: empty", "  ")])
    assert findings == ["page: empty: page is empty or unreadable"]

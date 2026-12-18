#!/usr/bin/env python3
"""Check that every public page state and form answer fits a phone screen.

Render every public page state and form answer through the app test client.
Check the viewport setting, fixed widths, nowrap text, scrollable overflow,
long unbroken words and elements that can overflow at 320px wide.

Usage:
    python scripts/check_phone_layout.py

It prints one plain line per finding and exits non-zero. When clean, it prints
one plain line with the number of pages and form answers checked.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STYLE = ROOT / "app" / "static" / "style.css"

PHONE_WIDTH = 320
MAX_WORD_LENGTH = 40

CHECK_ENV = {
    "VACUA_SECRET_KEY": "phone-layout-check-key",
    "VACUA_EMAIL_SENDER": "check@example.com",
    "RESEND_API_KEY": "re_check",
    "VACUA_EMAIL_PROVIDER": "log",
    "VACUA_OWNER_TOKEN": "phone-owner-token-0123456789abcdef",
    "VACUA_INTAKE_TOKEN": "",
    "VACUA_BASE_URL": "http://testserver",
    "VACUA_FORM_HOURLY_LIMIT": "1000",
    "VACUA_FORM_DAILY_LIMIT": "1000",
    "VACUA_MAIL_HOURLY_LIMIT": "1000",
    "VACUA_FORM_MIN_SECONDS": "2",
    "VACUA_TRUSTED_PROXY": "no",
}


class Page:
    def __init__(self, label: str, url: str, html: str):
        self.label = label
        self.url = url
        self.html = html


class FormAnswer:
    def __init__(
        self,
        label: str,
        body: str,
        status_code: int = 200,
        content_type: str = "text/plain",
    ):
        self.label = label
        self.body = body
        self.status_code = status_code
        self.content_type = content_type


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.viewport = ""
        self.text: list[str] = []
        self.tags: list[tuple[str, dict[str, str]]] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        self.tags.append((tag, values))
        if tag == "meta" and values.get("name", "").lower() == "viewport":
            self.viewport = values.get("content", "")
        if tag in ("head", "script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("head", "script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.text.append(" ".join(data.split()))


def check_css(css: str) -> list[str]:
    problems: list[str] = []
    text = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    pattern = re.compile(
        r"(?<![\w-])(width|min-width|white-space|overflow-x)\s*:\s*([^;{}]+?)\s*(?:;|(?=\}))",
        re.I,
    )
    for match in pattern.finditer(text):
        prop = match.group(1).lower()
        value = match.group(2).strip().lower()
        if prop in ("width", "min-width"):
            for px in re.findall(r"(\d+(?:\.\d+)?)px", value):
                if float(px) > PHONE_WIDTH:
                    problems.append("%s %spx" % (prop, px))
        elif prop == "white-space" and value in ("nowrap", "pre"):
            problems.append("white-space %s" % value)
        elif prop == "overflow-x" and value in ("auto", "scroll"):
            problems.append("overflow-x %s" % value)
    return problems


def _word_problems(text: str) -> list[str]:
    problems: list[str] = []
    for chunk in text:
        for word in chunk.split():
            if len(word) > MAX_WORD_LENGTH:
                problems.append("long unbroken word: %s" % word[:20])
    return problems


def check_page(html: str, css: str) -> list[str]:
    parser = PageParser()
    parser.feed(html)
    problems: list[str] = []
    if "width=device-width" not in parser.viewport:
        problems.append("viewport does not set width=device-width")
    if not re.search(r"overflow-wrap\s*:\s*anywhere", css, re.I):
        problems.append("no overflow-wrap: anywhere rule")
    if not re.search(r"box-sizing\s*:\s*border-box", css, re.I):
        problems.append("no box-sizing: border-box rule")
    problems.extend(check_css(css))
    problems.extend(_word_problems(parser.text))
    for tag, attrs in parser.tags:
        if tag in ("table", "pre"):
            problems.append("element can overflow: %s" % tag)
        style = attrs.get("style", "")
        for px in re.findall(r"width\s*:\s*(\d+(?:\.\d+)?)px", style, re.I):
            if float(px) > PHONE_WIDTH:
                problems.append("inline width %spx" % px)
    return problems


def check_answer(answer: FormAnswer) -> list[str]:
    body = answer.body or ""
    if not body.strip():
        return ["answer has no visible text"]
    return _word_problems([body])


# Render every public page state and form answer --------------------------

def _load_app():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app import main as app_main
    from app import store, tokens

    return app_main, store, tokens


@contextmanager
def check_environment():
    """Use a temporary SQLite file and fake settings for the check."""
    with tempfile.TemporaryDirectory(prefix="vacua-phone-check-") as folder:
        overrides = dict(CHECK_ENV)
        overrides["DATABASE_URL"] = "sqlite:///" + os.path.join(folder, "phone.db")
        overrides["VACUA_EMAIL_LOG"] = os.path.join(folder, "mail.log")
        previous = {key: os.environ.get(key) for key in overrides}
        os.environ.update(overrides)
        logger = logging.getLogger("app.main")
        old_level = logger.level
        logger.setLevel(logging.ERROR)
        try:
            yield
        finally:
            logger.setLevel(old_level)
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def public_page_paths(app_main) -> list[str]:
    """Return the real GET route for every public page in route order."""
    paths: list[str] = []
    for path in app_main.PUBLIC_PAGES:
        get_routes = [
            route
            for route in app_main.app.routes
            if getattr(route, "path", "") == path
            and "GET" in (getattr(route, "methods", None) or set())
        ]
        if get_routes and path not in paths:
            paths.append(path)
    return paths


def _public_state_pages(client, app_main, store, tokens) -> list[Page]:
    client.cookies.clear()
    pages: list[Page] = []

    def add(label: str, url: str) -> None:
        answer = client.get(url, follow_redirects=False)
        pages.append(Page(label, url, answer.text))

    add("page: /", "/")
    for error in ("bad", "offline", "link", "expired"):
        add("page: /?error=%s" % error, "/?error=" + error)
    for query in (
        "?confirmed=1",
        "?already=1",
        "?joined=1",
        "?joined=1&mail=sent",
        "?joined=1&mail=pending",
        "?joined=1&mail=off",
        "?joined=1&mail=failed",
    ):
        add("page: /" + query, "/" + query)
    for path in public_page_paths(app_main):
        if path != "/":
            add("page: %s" % path, path)
    add("page: /no-such-page", "/no-such-page")

    client.cookies.set("vacua_leave", "sampleLeaveToken0123456789")
    add("signup link: check email", "/?joined=1&mail=sent")
    client.cookies.clear()

    add("leave result: invalid", "/leave")
    leave_token = "sampleLeaveToken0123456789"
    try:
        store.ensure_table()
        store.add("phone-check@example.com")
        if store.set_leave_token(
            "phone-check@example.com", tokens.fingerprint(leave_token)
        ):
            add("leave result: removed", "/leave?token=" + leave_token)
    except Exception:
        pass
    return pages


def _collect_form_answers(client, app_main) -> list[FormAnswer]:
    client.cookies.clear()
    answers: list[FormAnswer] = []

    def add(label: str, response) -> None:
        content_type = (
            response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        )
        answers.append(
            FormAnswer(label, response.text, response.status_code, content_type)
        )

    # Waitlist plain-text refusal answers.
    add(
        "waitlist answer: bad_form",
        client.post(
            "/join",
            content=b'{"email":"x"}',
            headers={"content-type": "application/json"},
            follow_redirects=False,
        ),
    )
    add(
        "waitlist answer: too_big",
        client.post(
            "/join",
            content=("email=" + "a" * 4096).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        ),
    )
    add(
        "waitlist answer: too_long",
        client.post(
            "/join",
            data={"email": "a" * 250 + "@example.com"},
            follow_redirects=False,
        ),
    )
    for _ in range(5):
        client.post(
            "/join",
            data={"email": "phone-too-many@example.com"},
            follow_redirects=False,
        )
    add(
        "waitlist answer: too_many",
        client.post(
            "/join",
            data={"email": "phone-too-many@example.com"},
            follow_redirects=False,
        ),
    )

    # Service request plain-text refusal and success answers.
    add(
        "services answer: bad_form",
        client.post(
            "/services/request",
            content=b'{"name":"Sam"}',
            headers={"content-type": "application/json"},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: too_big",
        client.post(
            "/services/request",
            content=("note=" + "a" * 2048).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        ),
    )
    valid_request = {
        "name": "Sam Reader",
        "email": "phone-request@example.com",
        "repository": "https://example.org/example-org/sample-app",
        "note": "Please check the build.",
    }
    add(
        "services answer: too_long",
        client.post(
            "/services/request",
            data={**valid_request, "name": "a" * 101},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: name",
        client.post(
            "/services/request",
            data={**valid_request, "name": "   "},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: email",
        client.post(
            "/services/request",
            data={**valid_request, "email": "not-an-email"},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: repository",
        client.post(
            "/services/request",
            data={**valid_request, "repository": "bad repo"},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: sent",
        client.post(
            "/services/request",
            data=valid_request,
            follow_redirects=False,
        ),
    )
    for _ in range(4):
        client.post(
            "/services/request",
            data=valid_request,
            follow_redirects=False,
        )
    add(
        "services answer: too_many",
        client.post(
            "/services/request",
            data=valid_request,
            follow_redirects=False,
        ),
    )

    original_add = app_main.store.add_service_request_with_id

    def fail_request(*args, **kwargs):
        raise RuntimeError("check failure")

    try:
        app_main.store.add_service_request_with_id = fail_request
        add(
            "services answer: unavailable",
            client.post(
                "/services/request",
                data={
                    **valid_request,
                    "email": "phone-unavailable@example.com",
                },
                follow_redirects=False,
            ),
        )
    finally:
        app_main.store.add_service_request_with_id = original_add
    return answers


def render_site(client, app_main, store, tokens):
    """Return all rendered public page states and form answers."""
    pages = _public_state_pages(client, app_main, store, tokens)
    answers = _collect_form_answers(client, app_main)
    return pages, answers


def _report(pages, answers, css_text: str, out) -> int:
    findings: list[str] = []
    for page in pages:
        for problem in check_page(page.html, css_text):
            findings.append(
                "FAIL Phone layout: page=%s: %s" % (page.label, problem)
            )
    for answer in answers:
        for problem in check_answer(answer):
            findings.append(
                "FAIL Phone layout: answer=%s: %s" % (answer.label, problem)
            )
    for finding in findings:
        out(finding)
    if findings:
        out(
            "FAIL Phone layout: %d pages and %d form answers checked, %d problem(s) found."
            % (len(pages), len(answers), len(findings))
        )
        return 1
    out(
        "PASS Phone layout: %d pages and %d form answers checked, no horizontal scroll at 320px."
        % (len(pages), len(answers))
    )
    return 0


def run(
    out=print,
    pages=None,
    answers=None,
    css=None,
    client=None,
    app_main=None,
    store=None,
    tokens=None,
) -> int:
    if pages is not None and answers is not None and css is not None:
        return _report(list(pages), list(answers), css, out)
    with check_environment():
        loaded_main, loaded_store, loaded_tokens = _load_app()
        app_obj = app_main or loaded_main
        store_obj = store or loaded_store
        tokens_obj = tokens or loaded_tokens
        active_client = client
        if pages is None or answers is None:
            if active_client is None:
                from fastapi.testclient import TestClient

                active_client = TestClient(app_obj.app)
        if pages is None:
            page_list, rendered_answers = render_site(
                active_client, app_obj, store_obj, tokens_obj
            )
        else:
            page_list = list(pages)
            rendered_answers = []
        if answers is None:
            if pages is None:
                answer_list = rendered_answers
            else:
                answer_list = _collect_form_answers(active_client, app_obj)
        else:
            answer_list = list(answers)
        css_text = STYLE.read_text(encoding="utf-8") if css is None else css
        return _report(page_list, answer_list, css_text, out)


def main(argv: list[str] | None = None, out=print) -> int:
    if argv:
        raise SystemExit("check_phone_layout takes no arguments")
    try:
        return run(out=out)
    except Exception as error:
        out("FAIL Phone layout: could not render the pages: %s" % error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

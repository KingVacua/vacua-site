#!/usr/bin/env python3
"""Drive the whole buyer path in a browser and prove what happened.

Run with:

    python scripts/funnel_check.py

When `DATABASE_URL` is not set, the script starts the app on a free local port
with a temporary SQLite store and the file mailer (the log provider, never
Resend). When `DATABASE_URL` is set to a Postgres address, it uses that
Postgres database instead. It then opens a real browser and:

- opens /, /sample-report and /fix/actions-billing-limit, follows the one
  request call to action to /services#request, fills the form and reads the
  answer;
- proves each request is stored once, shows on /owner with its token, and
  reaches the file mailer with the correct subject and a real body;
- signs up through the home form, checks the confirmation mail, then uses the
  removal link once and proves the address is gone;
- sends two people with the same email at the same moment and proves one
  waitlist row and two of their own requests;
- refuses an empty field, a bad email, missing mail, a relative mail link,
  a failed removal, a missing owner row, a double-submit duplicate, any 500,
  any page slower than 2 seconds, and a Postgres run not proven when
  `DATABASE_URL` is set.

It prints PASS lines for proofs and one FAIL line per fault, then one summary
line. It exits non-zero when any fault is found.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import visual_check  # noqa: E402 - reuse the browser and server helpers

OWNER_TOKEN = "funnel-owner-token-0123456789abcdef"
OWNER_EMAIL = "owner-mailbox@example.com"
SENDER = "check@example.com"
MAIL_KEY = "re_funnel_test_key_1234567890"
OWNED_DOMAIN = "example.com"
PERSON_ANSWER = "blue"
MAX_PAGE_SECONDS = 2.0
SENT_LINE = ""

ENTRY_POINTS = (
    (
        "/services",
        "Funnel Buyer One",
        "funnel-one@" + OWNED_DOMAIN,
        "https://" + OWNED_DOMAIN + "/funnel-one/app",
        "The build check fails on every pull request.",
    ),
    (
        "/sample-report",
        "Funnel Buyer Two",
        "funnel-two@" + OWNED_DOMAIN,
        "https://" + OWNED_DOMAIN + "/funnel-two/app",
        "The deploy step waits forever after a failed test.",
    ),
    (
        "/fix/actions-billing-limit",
        "Funnel Buyer Three",
        "funnel-three@" + OWNED_DOMAIN,
        "https://" + OWNED_DOMAIN + "/funnel-three/app",
        "The scheduled job stopped after the billing limit changed.",
    ),
)
SIGNUP_EMAIL = "funnel-signup@" + OWNED_DOMAIN
SHARED_EMAIL = "funnel-shared@" + OWNED_DOMAIN
CONFIRM_LINK_RE = re.compile(r"https?://[^\s\"'<>]+/confirm\?token=[A-Za-z0-9_-]+")
CONFIRM_PATH_RE = re.compile(r"(?<![:\w])/confirm\?token=[A-Za-z0-9_-]+")
APP_LINK_RE = re.compile(r"https?://[^\s\"'<>]+/(?:confirm|status|leave)\?[^\s\"'<>]*")
RELATIVE_APP_LINK_RE = re.compile(r"(?<![:\w])/(?:confirm|status|leave)\?[^\s\"'<>]*")
HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)


class FunnelFailure(Exception):
    """One plain failure line for the funnel check."""


def _plain(text: str, limit: int = 240) -> str:
    return visual_check._plain(text, limit)


def _content():
    from app.content import CONTENT

    return CONTENT


def _server_env(
    base: str, tmp: Path, postgres_url: str = ""
) -> dict[str, str]:
    env = visual_check._server_env(base, tmp)
    env.update(
        {
            "VACUA_OWNER_TOKEN": OWNER_TOKEN,
            "VACUA_EMAIL_SENDER": SENDER,
            "RESEND_API_KEY": MAIL_KEY,
            "VACUA_EMAIL_PROVIDER": "log",
            "VACUA_REQUEST_EMAIL": OWNER_EMAIL,
            "VACUA_EMAIL_LOG": str(tmp / "mail.log"),
            "VACUA_DATABASE": "",
            "VACUA_FORM_HOURLY_LIMIT": "1000",
            "VACUA_FORM_DAILY_LIMIT": "1000",
            "VACUA_MAIL_HOURLY_LIMIT": "1000",
            "VACUA_FORM_MIN_SECONDS": "2",
            "VACUA_TRUSTED_PROXY": "127.0.0.1",
            "DATABASE_URL": postgres_url or ("sqlite:///" + str(tmp / "funnel.db")),
        }
    )
    env.pop("VACUA_DATABASE", None)
    return env


def _select_database(tmp: Path) -> tuple[str, str, str]:
    """Pick Postgres when DATABASE_URL is set, SQLite on a laptop otherwise."""
    raw = os.environ.get("DATABASE_URL", "").strip()
    if not raw:
        return "sqlite", "", "sqlite:///" + str(tmp / "funnel.db")
    if raw.startswith("postgres://") or raw.startswith("postgresql://"):
        return "postgres", raw, ""
    return "invalid", raw, ""


def _postgres_ready(url: str) -> tuple[bool, str]:
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=10):
            pass
        return True, ""
    except Exception as error:
        return (
            False,
            "the Postgres database named by DATABASE_URL did not answer: %s"
            % _plain(error, 160),
        )


class _Db:
    """Small read/write helper for the temporary SQLite file or Postgres.

    Every failed read or write is kept in ``errors`` as one plain fault line so
    the funnel report shows the database error instead of hiding it.
    """

    def __init__(self, mode: str, sqlite_path: Path | None, postgres_url: str):
        self.mode = mode
        self.sqlite_path = sqlite_path
        self.postgres_url = postgres_url
        self.errors: list[str] = []

    def _record_error(self, action: str, error: Exception) -> None:
        line = "the database %s failed: %s" % (action, _plain(error, 200))
        if line not in self.errors:
            self.errors.append(line)

    def _sql(self, sql: str) -> str:
        if self.mode == "postgres":
            return sql.replace("?", "%s")
        return sql

    def fetchall(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            if self.mode == "postgres":
                import psycopg

                with psycopg.connect(self.postgres_url, connect_timeout=10) as conn:
                    with conn.cursor() as cur:
                        if params:
                            cur.execute(self._sql(sql), params)
                        else:
                            cur.execute(self._sql(sql))
                        rows = cur.fetchall()
                return list(rows)
            if self.sqlite_path is None or not self.sqlite_path.exists():
                return []
            with sqlite3.connect(str(self.sqlite_path)) as conn:
                return list(conn.execute(sql, params).fetchall())
        except Exception as error:
            self._record_error("read", error)
            return []

    def count(self, sql: str, params: tuple = ()) -> int:
        rows = self.fetchall(sql, params)
        try:
            return int(rows[0][0]) if rows else 0
        except (TypeError, ValueError, IndexError):
            return 0

    def execute(self, sql: str, params: tuple = ()) -> None:
        try:
            if self.mode == "postgres":
                import psycopg

                with psycopg.connect(self.postgres_url, connect_timeout=10) as conn:
                    with conn.cursor() as cur:
                        if params:
                            cur.execute(self._sql(sql), params)
                        else:
                            cur.execute(self._sql(sql))
                    conn.commit()
            elif self.sqlite_path is not None and self.sqlite_path.exists():
                with sqlite3.connect(str(self.sqlite_path)) as conn:
                    conn.execute(sql, params)
        except Exception as error:
            self._record_error("write", error)


_ACTIVE_DB: _Db | None = None


def _add_fault(faults: list[str], line: str) -> None:
    if line not in faults:
        faults.append(line)


def _read_mails(path: Path) -> list[dict]:
    if not path.exists():
        return []
    records = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def _row_count(db_path: Path | None, sql: str, params: tuple = ()) -> int:
    if _ACTIVE_DB is not None:
        return _ACTIVE_DB.count(sql, params)
    if db_path is None or not db_path.exists():
        return 0
    try:
        with sqlite3.connect(str(db_path)) as conn:
            row = conn.execute(sql, params).fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return 0


def _rows(db_path: Path | None, sql: str, params: tuple = ()) -> list[tuple]:
    if _ACTIVE_DB is not None:
        return _ACTIVE_DB.fetchall(sql, params)
    if db_path is None or not db_path.exists():
        return []
    try:
        with sqlite3.connect(str(db_path)) as conn:
            return list(conn.execute(sql, params).fetchall())
    except sqlite3.Error:
        return []


def _owner_time(value) -> str:
    try:
        if isinstance(value, datetime):
            stamp = value
        else:
            text = str(value).strip()
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            stamp = datetime.fromisoformat(text)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return str(value)[:16]


def _http(
    method: str,
    url: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
) -> tuple[int, dict[str, str], str, float]:
    request = urllib.request.Request(url, data=body, method=method)
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            status = int(answer.status)
            raw = answer.read(2_000_001)
            response_headers = {
                str(key).lower(): str(value) for key, value in answer.headers.items()
            }
    except urllib.error.HTTPError as error:
        status = int(error.code)
        raw = error.read(2_000_001)
        response_headers = {
            str(key).lower(): str(value) for key, value in error.headers.items()
        }
    elapsed = time.perf_counter() - start
    text = raw[:2_000_000].decode("utf-8", "replace")
    return status, response_headers, text, elapsed


def _record_http(
    faults: list[str],
    method: str,
    url: str,
    base: str,
    status: int,
    seconds: float,
) -> None:
    path = url[len(base) :] if url.startswith(base) else url
    path = path or "/"
    if status >= 500:
        _add_fault(
            faults,
            "any page threw a 500: %s %s answered HTTP %d"
            % (method, path, status),
        )
    if seconds > MAX_PAGE_SECONDS:
        _add_fault(
            faults,
            "any page took over 2 seconds to answer on this machine: "
            "%s %s took %.2f seconds" % (method, path, seconds),
        )


def _post_form(
    faults: list[str],
    base: str,
    path: str,
    fields: dict[str, str],
) -> tuple[int, dict[str, str], str]:
    body = urllib.parse.urlencode(fields).encode("utf-8")
    status, headers, text, seconds = _http(
        "POST",
        base + path,
        body=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": base,
            "Referer": base + "/",
        },
    )
    _record_http(faults, "POST", base + path, base, status, seconds)
    return status, headers, text


def _visible_cta(page, href: str, label: str):
    links = page.locator('a[href="%s"]' % href)
    try:
        count = links.count()
    except Exception:
        return None
    for index in range(count):
        link = links.nth(index)
        try:
            if link.is_visible() and " ".join(link.inner_text().split()) == label:
                return link
        except Exception:
            continue
    return None


def _answer_seconds(response, fallback: float) -> float:
    """Server answer time from the browser resource timing, not page render."""
    if response is not None:
        try:
            timing = response.request.timing
            end = float(timing.get("responseEnd", -1))
            if end >= 0:
                return end / 1000.0
        except Exception:
            pass
    return fallback


def _navigate(page, base: str, path: str, faults: list[str], method: str = "GET"):
    start = time.perf_counter()
    try:
        response = page.goto(base + path, wait_until="load", timeout=20000)
    except Exception as error:
        _add_fault(
            faults,
            "any page did not answer: %s %s failed: %s"
            % (method, path, _plain(error, 120)),
        )
        return None, None, 0.0
    elapsed = _answer_seconds(response, time.perf_counter() - start)
    status = int(response.status) if response is not None else 0
    _record_http(faults, method, base + path, base, status, elapsed)
    return response, page.locator("body").inner_text(), elapsed


def _check_links_in_mail(
    record: dict, base: str, label: str, faults: list[str]
) -> list[str]:
    links: list[str] = []
    text = str(record.get("text", ""))
    html = str(record.get("html", ""))
    for match in APP_LINK_RE.findall(text):
        links.append(match)
    for match in RELATIVE_APP_LINK_RE.findall(text):
        _add_fault(
            faults,
            "a link in the mail is not absolute: %s has relative link '%s'"
            % (label, _plain(match, 100)),
        )
    for match in HREF_RE.findall(html):
        cleaned = str(match).strip()
        if cleaned:
            links.append(cleaned)
    base_parts = urllib.parse.urlsplit(base)
    for link in links:
        parts = urllib.parse.urlsplit(link)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            _add_fault(
                faults,
                "a link in the mail is not absolute: %s has link '%s'"
                % (label, _plain(link, 100)),
            )
            continue
        if parts.netloc != base_parts.netloc:
            _add_fault(
                faults,
                "a link in the mail is not absolute: %s has link '%s' outside %s"
                % (label, _plain(link, 100), base_parts.netloc),
            )
    return links


def _check_mail(
    faults: list[str],
    record: dict | None,
    label: str,
    expected_to: str,
    expected_subject: str,
    required_texts: tuple[str, ...],
    base: str,
) -> bool:
    if record is None:
        _add_fault(
            faults,
            "form sent no mail: %s was not handed to the file mailer" % label,
        )
        return False
    ok = True
    subject = str(record.get("subject", "")).strip()
    body = record.get("text", "")
    if subject != expected_subject:
        _add_fault(
            faults,
            "form sent no mail: %s has the wrong subject: expected '%s', got '%s'"
            % (label, _plain(expected_subject, 80), _plain(subject, 80)),
        )
        ok = False
    if record.get("to") != expected_to:
        _add_fault(
            faults,
            "form sent no mail: %s went to '%s', expected '%s'"
            % (label, _plain(record.get("to", ""), 80), expected_to),
        )
        ok = False
    if not isinstance(body, str) or len(body.strip()) < 20:
        _add_fault(
            faults,
            "form sent no mail: %s has no real body" % label,
        )
        ok = False
    else:
        for text in required_texts:
            if text not in body:
                _add_fault(
                    faults,
                    "form sent no mail: %s body is missing '%s'"
                    % (label, _plain(text, 80)),
                )
                ok = False
    _check_links_in_mail(record, base, label, faults)
    return ok


def _emit_funnel(
    out,
    faults: list[str],
    proofs: list[str],
    entry_count: int,
    mode: str,
    db_errors: list[str] | tuple = (),
) -> int:
    for line in db_errors:
        _add_fault(faults, str(line))
    if faults:
        for fault in faults:
            out("FAIL %s" % fault)
        out("FAIL funnel check: %d fault(s) found." % len(faults))
        return 1
    for line in proofs:
        out(line)
    summary = (
        "PASS funnel check: buyer path proved from %d entry points; "
        "requests stored once; owner page and mail checks passed; "
        "removal link worked; no 500 or slow page."
        % entry_count
    )
    if mode == "postgres":
        summary += " Stored in Postgres."
    out(summary)
    return 0


def _cleanup_database(db: _Db, emails: list[str]) -> None:
    if db.mode != "postgres":
        return
    for email in emails:
        for table in (
            "leave_tokens",
            "confirmation_mails",
            "signup_attempts",
            "request_attempts",
            "waitlist",
            "service_requests",
        ):
            db.execute("delete from %s where email = ?" % table, (email,))


def _hidden_value(html: str, name: str) -> str:
    match = re.search(
        r'name="%s"[^>]*value="([^"]*)"' % re.escape(name), html or ""
    )
    return match.group(1) if match else ""


def _same_email_probe(base: str, faults: list[str], proofs: list[str]) -> None:
    """Two people with one email at the same moment: one waitlist row, two requests."""
    probe_headers = {"X-Forwarded-For": "198.51.100.77"}
    request_fields: list[dict[str, str]] = []
    for index in (1, 2):
        status, _headers, html, seconds = _http(
            "GET", base + "/services", headers=probe_headers, timeout=20
        )
        _record_http(faults, "GET", base + "/services", base, status, seconds)
        token = _hidden_value(html, "form_started")
        nonce = _hidden_value(html, "form_nonce")
        if status != 200 or not token or not nonce:
            _add_fault(
                faults,
                "same email at the same moment could not get a request form: GET /services answered HTTP %d"
                % status,
            )
            return
        request_fields.append(
            {
                "name": "Funnel Shared %d" % index,
                "email": SHARED_EMAIL,
                "repository": "https://" + OWNED_DOMAIN + "/shared-%d/app" % index,
                "note": "Funnel shared moment %d" % index,
                "form_started": token,
                "form_nonce": nonce,
                "person_check": PERSON_ANSWER,
            }
        )
    status, _headers, html, seconds = _http(
        "GET", base + "/", headers=probe_headers, timeout=20
    )
    _record_http(faults, "GET", base + "/", base, status, seconds)
    signup_token = _hidden_value(html, "form_started")
    if status != 200 or not signup_token:
        _add_fault(
            faults,
            "same email at the same moment could not get a signup form: GET / answered HTTP %d"
            % status,
        )
        return
    time.sleep(2.35)
    signup_fields = {
        "email": SHARED_EMAIL,
        "form_started": signup_token,
        "person_check": PERSON_ANSWER,
    }

    def post(path: str, fields: dict[str, str]):
        body = urllib.parse.urlencode(fields).encode("utf-8")
        return _http(
            "POST",
            base + path,
            body=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Origin": base,
                "Referer": base + "/",
                "X-Forwarded-For": "198.51.100.77",
            },
            timeout=20,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        request_answers = [
            pool.submit(post, "/services/request", fields)
            for fields in request_fields
        ]
        request_results = [future.result() for future in request_answers]
    with ThreadPoolExecutor(max_workers=2) as pool:
        join_answers = [
            pool.submit(post, "/join", dict(signup_fields)) for _ in range(2)
        ]
        join_results = [future.result() for future in join_answers]
    for path, result in zip(
        ["/services/request", "/services/request", "/join", "/join"],
        request_results + join_results,
    ):
        result_status, _headers, _text, seconds = result
        _record_http(faults, "POST", base + path, base, result_status, seconds)
    wait_rows = _row_count(
        None, "select count(*) from waitlist where email = ?", (SHARED_EMAIL,)
    )
    request_rows = _rows(
        None,
        "select name, note from service_requests where email = ? order by name",
        (SHARED_EMAIL,),
    )
    names = {str(row[0]) for row in request_rows}
    notes = {str(row[1]) for row in request_rows}
    if (
        wait_rows != 1
        or len(request_rows) != 2
        or names != {"Funnel Shared 1", "Funnel Shared 2"}
        or notes != {"Funnel shared moment 1", "Funnel shared moment 2"}
    ):
        statuses = "%d,%d,%d,%d" % tuple(
            result[0] for result in request_results + join_results
        )
        _add_fault(
            faults,
            "two people with the same email at the same moment did not end with one waitlist row and their own requests: waitlist rows %d, requests %d, HTTP %s"
            % (wait_rows, len(request_rows), statuses),
        )
    else:
        proofs.append(
            "PASS same email together: two people with the same email ended with 1 waitlist row and 2 of their own requests"
        )


def _run_funnel(root: Path, out) -> int:
    global SENT_LINE, _ACTIVE_DB
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        out("FAIL funnel check: the playwright package is not installed")
        return 1

    content = _content()
    SENT_LINE = str(content["services"]["sent"]).strip()
    cta = str(content["pricing"]["cta"])
    cta_href = str(content["pricing"]["cta_href"])
    faults: list[str] = []
    proofs: list[str] = []
    entry_results: list[tuple[str, dict, str]] = []

    with tempfile.TemporaryDirectory(prefix="vacua-funnel-check-") as temp_name:
        tmp = Path(temp_name)
        db_path = tmp / "funnel.db"
        mode, postgres_url, sqlite_url = _select_database(tmp)
        if mode == "invalid":
            _add_fault(
                faults,
                "Postgres run not proven when DATABASE_URL is set: DATABASE_URL is not a Postgres address",
            )
            return _emit_funnel(out, faults, proofs, 0, mode)
        if mode == "postgres":
            ready, reason = _postgres_ready(postgres_url)
            if not ready:
                _add_fault(
                    faults,
                    "Postgres run not proven when DATABASE_URL is set: %s" % reason,
                )
                return _emit_funnel(out, faults, proofs, 0, mode)
        sqlite_path = (
            Path(sqlite_url[len("sqlite:///"):]) if sqlite_url else db_path
        )
        db = _Db(mode, sqlite_path, postgres_url)
        _ACTIVE_DB = db
        mail_log = tmp / "mail.log"
        port = visual_check._free_port()
        base = "http://127.0.0.1:%d" % port
        env = _server_env(base, tmp, postgres_url if mode == "postgres" else "")
        proc = None
        fatal = ""
        try:
            proc = visual_check._start_server(root, base, env, tmp)
            with sync_playwright() as playwright:
                browser = visual_check._launch_browser(playwright)
                context = browser.new_context(viewport={"width": 1280, "height": 800})
                page = context.new_page()

                def on_response(response) -> None:
                    try:
                        if response.status >= 500:
                            request = response.request
                            path = response.url[len(base) :] if response.url.startswith(base) else response.url
                            _add_fault(
                                faults,
                                "any page threw a 500: %s %s answered HTTP %d"
                                % (request.method, path or "/", response.status),
                            )
                    except Exception:
                        pass

                page.on("response", on_response)
                try:
                    for path, name, email, repository, note in ENTRY_POINTS:
                        response, body, _seconds = _navigate(page, base, path, faults)
                        if response is not None and response.status != 200:
                            _add_fault(
                                faults,
                                "any page threw a 500: GET %s answered HTTP %d"
                                % (path, response.status)
                                if response.status >= 500
                                else "entry page did not answer 200: GET %s answered HTTP %d"
                                % (path, response.status),
                            )
                            continue
                        cta_node = _visible_cta(page, cta_href, cta)
                        if cta_node is None:
                            _add_fault(
                                faults,
                                "missing call to action: %s has no visible '%s' link to '%s'"
                                % (path, cta, cta_href),
                            )
                            continue
                        click_start = time.perf_counter()
                        try:
                            with page.expect_navigation(wait_until="load", timeout=20000) as nav:
                                cta_node.click()
                            nav_response = nav.value
                            click_elapsed = _answer_seconds(
                                nav_response, time.perf_counter() - click_start
                            )
                            status = int(nav_response.status) if nav_response is not None else 200
                            _record_http(
                                faults,
                                "GET",
                                page.url,
                                base,
                                status,
                                click_elapsed,
                            )
                            if page.url.split("#", 1)[0] != base + "/services" or not page.url.endswith("#request"):
                                _add_fault(
                                    faults,
                                    "entry %s did not reach /services#request from the call to action (got %s)"
                                    % (path, _plain(page.url, 120)),
                                )
                                continue
                            form = page.locator('form[action="/services/request"]')
                            if form.count() < 1 or not form.first.is_visible():
                                _add_fault(
                                    faults,
                                    "entry %s reached /services but the request form is not visible"
                                    % path,
                                )
                                continue
                            token = page.locator(
                                'form[action="/services/request"] input[name="form_started"]'
                            ).input_value()
                            nonce = page.locator(
                                'form[action="/services/request"] input[name="form_nonce"]'
                            ).input_value()
                            page.fill("#name", name)
                            page.fill("#email", email)
                            page.fill("#repository", repository)
                            page.fill("#note", note)
                            page.fill("#person-check", PERSON_ANSWER)
                            time.sleep(2.3)
                            submit_start = time.perf_counter()
                            with page.expect_navigation(wait_until="load", timeout=20000) as sent_nav:
                                page.locator(
                                    'form[action="/services/request"] button[type="submit"]'
                                ).click()
                            sent_response = sent_nav.value
                            submit_elapsed = _answer_seconds(
                                sent_response, time.perf_counter() - submit_start
                            )
                            sent_status = (
                                int(sent_response.status) if sent_response is not None else 200
                            )
                            _record_http(
                                faults,
                                "POST",
                                base + "/services/request",
                                base,
                                sent_status,
                                submit_elapsed,
                            )
                            answer = " ".join(page.locator("body").inner_text().split())
                            if sent_status != 200 or SENT_LINE not in answer:
                                _add_fault(
                                    faults,
                                    "request form did not show its answer for entry %s: HTTP %d '%s'"
                                    % (path, sent_status, _plain(answer, 100)),
                                )
                            else:
                                proofs.append(
                                    "PASS entry %s: the one call to action led to /services#request and the form answered '%s'"
                                    % (path, SENT_LINE)
                                )
                                entry_results.append(
                                    (
                                        path,
                                        {
                                            "name": name,
                                            "email": email,
                                            "repository": repository,
                                            "note": note,
                                            "form_started": token,
                                            "form_nonce": nonce,
                                            "person_check": PERSON_ANSWER,
                                        },
                                        token,
                                    )
                                )
                        except Exception as error:
                            _add_fault(
                                faults,
                                "entry %s stopped before the request answer: %s"
                                % (path, _plain(error, 140)),
                            )
                            continue

                    # Double submit of the first request with the same form token.
                    if entry_results:
                        first_path, first_fields, first_token = entry_results[0]
                        status, _headers, text = _post_form(
                            faults, base, "/services/request", first_fields
                        )
                        if status >= 500 or status == 0:
                            _add_fault(
                                faults,
                                "any page threw a 500: POST /services/request answered HTTP %d"
                                % status,
                            )
                        row_count = _row_count(
                            db_path,
                            "select count(*) from service_requests"
                            " where name = ? and email = ? and repository = ? and note = ?",
                            (
                                first_fields["name"],
                                first_fields["email"],
                                first_fields["repository"],
                                first_fields["note"],
                            ),
                        )
                        if row_count > 1:
                            _add_fault(
                                faults,
                                "request stored twice on a double submit: %s stored %d rows"
                                % (first_path, row_count),
                            )
                    else:
                        _add_fault(
                            faults,
                            "request stored twice on a double submit: no first request was stored to repeat",
                        )

                    # Refuse empty required fields and a bad email.
                    probe_token = entry_results[0][2] if entry_results else ""
                    probe_fields = {
                        "name": "Funnel Probe",
                        "email": "funnel-probe@" + OWNED_DOMAIN,
                        "repository": "https://" + OWNED_DOMAIN + "/funnel-probe/app",
                        "note": "funnel probe marker",
                        "form_started": probe_token,
                        "person_check": PERSON_ANSWER,
                    }
                    if not probe_token:
                        # Get a fresh form token if no entry completed.
                        _resp, probe_page, _secs = _navigate(page, base, "/services", faults)
                        try:
                            probe_token = page.locator(
                                'form[action="/services/request"] input[name="form_started"]'
                            ).input_value()
                            time.sleep(2.3)
                        except Exception:
                            probe_token = ""
                    for field in ("name", "email", "repository"):
                        fields = dict(probe_fields)
                        fields[field] = ""
                        fields["note"] = "funnel empty " + field
                        status, _headers, text = _post_form(
                            faults, base, "/services/request", fields
                        )
                        stored = _row_count(
                            db_path,
                            "select count(*) from service_requests where note = ?",
                            (fields["note"],),
                        )
                        if status == 200 or SENT_LINE in text or stored:
                            _add_fault(
                                faults,
                                "form accepted an empty field: empty %s answered HTTP %d and stored %d row(s)"
                                % (field, status, stored),
                            )
                    empty_stored = _row_count(
                        db_path,
                        "select count(*) from service_requests where note like 'funnel empty %'",
                    )
                    if empty_stored == 0:
                        proofs.append(
                            "PASS empty fields: empty name, email and repository were refused and stored nothing"
                        )

                    bad_fields = dict(probe_fields)
                    bad_fields["email"] = "not-an-email"
                    bad_fields["note"] = "funnel bad email probe"
                    status, _headers, text = _post_form(
                        faults, base, "/services/request", bad_fields
                    )
                    bad_stored = _row_count(
                        db_path,
                        "select count(*) from service_requests where note = ?",
                        (bad_fields["note"],),
                    )
                    if status == 200 or SENT_LINE in text or bad_stored:
                        _add_fault(
                            faults,
                            "form accepted a bad email: 'not-an-email' answered HTTP %d and stored %d row(s)"
                            % (status, bad_stored),
                        )
                    else:
                        proofs.append(
                            "PASS bad email: a bad email was refused with HTTP %d and stored nothing"
                            % status
                        )

                    # Two people with the same email at the same moment.
                    _same_email_probe(base, faults, proofs)

                    # Signup confirmation mail, confirm link and removal link.
                    _navigate(page, base, "/", faults)
                    removal_href = ""
                    try:
                        page.fill('#signup input[name="email"]', SIGNUP_EMAIL)
                        page.select_option('#signup select[name="found_via"]', "Search engine")
                        page.fill('#signup input[name="age"]', "30")
                        page.check('#signup input[name="person_check"]')
                        time.sleep(2.3)
                        signup_start = time.perf_counter()
                        with page.expect_navigation(wait_until="load", timeout=20000) as signup_nav:
                            page.locator('#signup button[type="submit"]').click()
                        signup_sent_response = signup_nav.value
                        signup_elapsed = _answer_seconds(
                            signup_sent_response, time.perf_counter() - signup_start
                        )
                        _record_http(
                            faults,
                            "POST",
                            base + "/join",
                            base,
                            int(signup_sent_response.status)
                            if signup_sent_response is not None
                            else 200,
                            signup_elapsed,
                        )
                        signup_body = page.locator("body").inner_text()
                        if "Check your email." not in " ".join(signup_body.split()):
                            _add_fault(
                                faults,
                                "form sent no mail: the signup page did not say Check your email.",
                            )
                        removal_link = page.locator('a[href^="/leave?token="]')
                        if removal_link.count() > 0:
                            removal_href = removal_link.first.get_attribute("href") or ""
                    except Exception as error:
                        _add_fault(
                            faults,
                            "signup flow failed before the confirmation page: %s"
                            % _plain(error, 140),
                        )

                    mails = _read_mails(mail_log)
                    # Request owner notices, visitor confirmations and status links.
                    for path, fields, _token in entry_results:
                        owner_subject = str(
                            content["email"]["request_owner"]["subject"]
                        ).format(**fields)
                        owner_record = next(
                            (
                                record
                                for record in mails
                                if record.get("to") == OWNER_EMAIL
                                and record.get("subject") == owner_subject
                                and fields["name"] in str(record.get("text", ""))
                            ),
                            None,
                        )
                        visitor_subject = str(
                            content["email"]["request_visitor"]["subject"]
                        ).format(**fields)
                        visitor_record = next(
                            (
                                record
                                for record in mails
                                if record.get("to") == fields["email"]
                                and record.get("subject") == visitor_subject
                            ),
                            None,
                        )
                        _check_mail(
                            faults,
                            owner_record,
                            "owner request notice for %s" % path,
                            OWNER_EMAIL,
                            owner_subject,
                            (
                                fields["name"],
                                fields["email"],
                                fields["repository"],
                                fields["note"],
                            ),
                            base,
                        )
                        _check_mail(
                            faults,
                            visitor_record,
                            "visitor confirmation for %s" % path,
                            fields["email"],
                            visitor_subject,
                            (fields["name"], fields["repository"]),
                            base,
                        )
                    status_record = next(
                        (
                            record
                            for record in mails
                            if str(record.get("subject", "")).startswith(
                                "Your audit status link for "
                            )
                            and "/status/" in str(record.get("text", ""))
                        ),
                        None,
                    )
                    if status_record is not None:
                        _check_links_in_mail(
                            status_record, base, "status link mail", faults
                        )
                        body = str(status_record.get("text", ""))
                        if len(body.strip()) < 20:
                            _add_fault(
                                faults,
                                "form sent no mail: status link mail has no real body",
                            )
                    if entry_results:
                        proofs.append(
                            "PASS request mail: owner notices and visitor confirmations for %d entry points reached the file mailer with real bodies and correct subjects"
                            % len(entry_results)
                        )

                    # Signup confirmation mail checks.
                    signup_subject = str(content["email"]["subject"])
                    signup_mail = next(
                        (
                            record
                            for record in mails
                            if record.get("to") == SIGNUP_EMAIL
                            and record.get("subject") == signup_subject
                        ),
                        None,
                    )
                    signup_mail_ok = _check_mail(
                        faults,
                        signup_mail,
                        "signup confirmation mail",
                        SIGNUP_EMAIL,
                        signup_subject,
                        ("VacuaInterval list",),
                        base,
                    )
                    confirm_link = ""
                    if signup_mail is not None:
                        text_body = str(signup_mail.get("text", ""))
                        link_match = CONFIRM_LINK_RE.search(text_body) or CONFIRM_PATH_RE.search(
                            text_body
                        )
                        if not link_match:
                            _add_fault(
                                faults,
                                "a link in the mail is not absolute: signup confirmation mail has no confirm link",
                            )
                        else:
                            confirm_link = link_match.group(0)
                            if not confirm_link.startswith(base + "/confirm?token="):
                                _add_fault(
                                    faults,
                                    "a link in the mail is not absolute: signup confirm link is '%s'"
                                    % _plain(confirm_link, 120),
                                )
                    if confirm_link.startswith(base + "/confirm?token="):
                        try:
                            confirm_response = page.goto(
                                confirm_link, wait_until="load", timeout=20000
                            )
                            confirm_status = (
                                int(confirm_response.status) if confirm_response is not None else 200
                            )
                            if confirm_status != 200 or "Your address is confirmed." not in (
                                " ".join(page.locator("body").inner_text().split())
                            ):
                                _add_fault(
                                    faults,
                                    "confirmation mail link did not confirm the address (HTTP %d)"
                                    % confirm_status,
                                )
                            else:
                                proofs.append(
                                    "PASS signup confirmation mail: the file mailer got the right subject, a real body and an absolute confirm link"
                                )
                        except Exception as error:
                            _add_fault(
                                faults,
                                "confirmation mail link did not confirm the address: %s"
                                % _plain(error, 120),
                            )

                    # Use the removal link once and prove the address is gone.
                    if not removal_href:
                        _add_fault(
                            faults,
                            "removal link did not remove: the signup page gave no removal link",
                        )
                    else:
                        try:
                            removal_response = page.goto(
                                base + removal_href, wait_until="load", timeout=20000
                            )
                            removal_status = (
                                int(removal_response.status) if removal_response is not None else 200
                            )
                            removal_body = " ".join(
                                page.locator("body").inner_text().split()
                            )
                            waitlist_rows = _row_count(
                                db_path,
                                "select count(*) from waitlist where email = ?",
                                (SIGNUP_EMAIL,),
                            )
                            token_rows = _row_count(
                                db_path,
                                "select count(*) from leave_tokens where email = ?",
                                (SIGNUP_EMAIL,),
                            )
                            if (
                                removal_status != 200
                                or "You are off the list." not in removal_body
                                or waitlist_rows != 0
                                or token_rows != 0
                            ):
                                _add_fault(
                                    faults,
                                    "removal link did not remove: HTTP %d, waitlist rows %d, removal token rows %d"
                                    % (removal_status, waitlist_rows, token_rows),
                                )
                            else:
                                proofs.append(
                                    "PASS removal link: one use showed 'You are off the list.' and removed the signup address from the waitlist"
                                )
                        except Exception as error:
                            _add_fault(
                                faults,
                                "removal link did not remove: %s" % _plain(error, 120),
                            )

                    # Stored requests and owner page with its token.
                    stored_rows = _rows(
                        db_path,
                        "select id, name, email, repository, note, created_at"
                        " from service_requests order by id",
                    )
                    for path, fields, _token in entry_results:
                        matches = [
                            row
                            for row in stored_rows
                            if row[1] == fields["name"]
                            and row[2] == fields["email"]
                            and row[3] == fields["repository"]
                            and (row[4] or "") == fields["note"]
                        ]
                        if not matches:
                            _add_fault(
                                faults,
                                "owner page did not show the request: request from %s was not stored"
                                % path,
                            )
                        elif len(matches) > 1:
                            _add_fault(
                                faults,
                                "request stored twice on a double submit: request from %s stored %d rows"
                                % (path, len(matches)),
                            )
                    stored_ok = bool(entry_results) and all(
                        any(
                            row[1] == fields["name"]
                            and row[2] == fields["email"]
                            and row[3] == fields["repository"]
                            and (row[4] or "") == fields["note"]
                            for row in stored_rows
                        )
                        for _path, fields, _token in entry_results
                    )
                    if stored_ok:
                        where = (
                            "the Postgres database named by DATABASE_URL"
                            if mode == "postgres"
                            else "the temporary SQLite file"
                        )
                        proofs.append(
                            "PASS request stored: all %d requests are stored once in %s"
                            % (len(entry_results), where)
                        )
                        if mode == "postgres":
                            proofs.append(
                                "PASS postgres run: requests, signup and owner rows were proved in the Postgres database named by DATABASE_URL"
                            )
                    elif mode == "postgres":
                        _add_fault(
                            faults,
                            "Postgres run not proven when DATABASE_URL is set: the requests were not stored in Postgres",
                        )

                    owner_response, owner_body, _secs = _navigate(
                        page, base, "/owner?token=" + urllib.parse.quote(OWNER_TOKEN), faults
                    )
                    owner_text = " ".join(owner_body.split()) if owner_body else ""
                    if owner_response is None or owner_response.status != 200:
                        _add_fault(
                            faults,
                            "owner page did not show the request: /owner with the token answered HTTP %d"
                            % (owner_response.status if owner_response is not None else 0),
                        )
                    else:
                        if OWNER_TOKEN in (owner_body or ""):
                            _add_fault(
                                faults,
                                "owner page showed its token in the page body",
                            )
                        owner_ok = True
                        for path, fields, _token in entry_results:
                            matches = [
                                row
                                for row in stored_rows
                                if row[1] == fields["name"]
                                and row[2] == fields["email"]
                                and row[3] == fields["repository"]
                                and (row[4] or "") == fields["note"]
                            ]
                            if not matches:
                                owner_ok = False
                                continue
                            created_at = matches[0][5]
                            expected_time = _owner_time(created_at)
                            if fields["name"] not in owner_text:
                                _add_fault(
                                    faults,
                                    "owner page did not show the request: name from %s is missing"
                                    % path,
                                )
                                owner_ok = False
                            if fields["note"] not in owner_text:
                                _add_fault(
                                    faults,
                                    "owner page did not show the request: problem text from %s is missing"
                                    % path,
                                )
                                owner_ok = False
                            if expected_time not in owner_text:
                                _add_fault(
                                    faults,
                                    "owner page did not show the request: time '%s' from %s is missing"
                                    % (expected_time, path),
                                )
                                owner_ok = False
                        if owner_ok and entry_results:
                            proofs.append(
                                "PASS owner page: the token opened /owner and showed each name, problem text and time"
                            )
                        if SIGNUP_EMAIL in owner_text:
                            _add_fault(
                                faults,
                                "removal link did not remove: the owner page still showed the signup address",
                            )

                    if not any(f.strip().startswith("any page threw a 500:") for f in faults):
                        proofs.append(
                            "PASS page status: no page threw a 500 on this run"
                        )
                    if not any(
                        f.strip().startswith("any page took over 2 seconds") for f in faults
                    ):
                        proofs.append(
                            "PASS response time: every page and form answer took under 2 seconds on this machine"
                        )
                finally:
                    context.close()
                    browser.close()

        except visual_check.VisualFailure as error:
            if mode == "postgres":
                _add_fault(
                    faults,
                    "Postgres run not proven when DATABASE_URL is set: %s"
                    % _plain(error),
                )
            else:
                fatal = _plain(error)
        finally:
            visual_check._stop_server(proc)
            _cleanup_database(
                db,
                [fields["email"] for _path, fields, _token in entry_results]
                + [SIGNUP_EMAIL, SHARED_EMAIL, "funnel-probe@" + OWNED_DOMAIN],
            )
            _ACTIVE_DB = None
        if fatal:
            out("FAIL funnel check: %s" % fatal)
            for line in db.errors:
                out("FAIL %s" % line)
            return 1
        return _emit_funnel(
            out, faults, proofs, len(entry_results), mode, db.errors
        )


def run(out=print, root: Path | None = None) -> int:
    base_root = ROOT if root is None else Path(root)
    try:
        return _run_funnel(base_root, out)
    except Exception as error:  # noqa: BLE001 - keep one plain line
        out("FAIL funnel check: unexpected error: %s" % _plain(error))
        return 1


def main(argv: list[str] | None = None, out=print) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments:
        out("Error: funnel_check takes no arguments. Run: python scripts/funnel_check.py")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())

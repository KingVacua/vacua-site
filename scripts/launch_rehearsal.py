#!/usr/bin/env python3
"""Run the full owner launch path on one fresh temporary store.

Run with:

    python scripts/launch_rehearsal.py

The rehearsal checks the required settings from render.yaml, starts the app on
a free local port with a temporary SQLite store and the log mail provider, and
walks the public pages, signup, confirm, leave, service request, owner page,
owner export, backup and restore, and the live smoke check in order. It stops
on the first failure with one plain line and never sends real mail or touches a
real database. When DATABASE_URL points at a local Postgres server, the backup,
delete and restore check also runs in a temporary schema that is removed at the
end.

On success it prints what still needs Jermont, read from launch_report.ITEMS so
the two lists cannot drift.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

def _strip_nonce(text: str) -> str:
    import re
    return re.sub(r'nonce="[^"]*"', 'nonce=""', text)


PUBLIC_PATHS = (
    "/",
    "/universe",
    "/novel",
    "/game",
    "/services",
    "/report",
    "/pack",
    "/checks",
    "/checks/github-actions-failures",
    "/services/sample",
    "/sample-report",
    "/sample-work",
    "/faq",
    "/limits",
    "/privacy",
    "/terms",
    "/security",
    "/contact",
    "/fix",
    "/fixes",
    "/music",
    "/fix-log",
    "/sponsor",
    "/pricing",
    "/read",
    "/productions",
    "/productions/submit",
    "/fix/scheduled-workflow-never-runs",
    "/fix/scheduled-workflow-runs-at-wrong-time",
    "/fix/job-works-on-pr-but-fails-on-main",
    "/fix/write-permission-at-top-level",
    "/fix/action-not-pinned-to-full-version",
    "/fix/missing-workflow-permissions",
    "/fix/actions-billing-limit",
    "/fix/duplicate-workflow-runs",
    "/fix/render-deploy-exits",
    "/fix/deploy-health-check-fails",
    "/fix/flaky-timeout",
    "/fix/cache-restore-miss",
    "/fixes/push-to-protected-main",
    "/fixes/concurrency-cancel",
    "/fixes/missing-permission",
    "/fixes/pinned-tool-too-new",
    "/fixes/flaky-network-step",
    "/fixes/cve-strict-audit",
    "/fixes/dead-model-id",
    "/fixes/empty-table-regression",
    "/fixes/one-timeout-in-a-large-suite",
    "/fixes/leftover-node-warning",
    "/guides/scheduled-workflow-fails",
    "/guides/unused-workflow-permissions",
    "/guides/workflow-concurrency",
    "/guides/workflow-queued-billing",
    "/guides",
)

SECRET_KEY = "rehearsal-secret-key-0123456789abcdef"
OWNER_TOKEN = "rehearsal-owner-token-0123456789abcdef"
MAIL_KEY = "re_rehearsal_test_key_1234567890"
EMAIL_SENDER = "hello@example.com"
REQUEST_ADDRESS = "owner-mailbox@example.com"
SIGNUP_EMAIL = "rehearsal-signup@example.com"
OWNER_SIGNUP_EMAIL = "rehearsal-owner-signup@example.com"
REQUEST_EMAIL = "rehearsal-request@example.com"
REQUEST_NAME = "Rehearsal Reader"
REQUEST_REPOSITORY = "https://example.com/rehearsal/repo"
REQUEST_NOTE = "Launch rehearsal request."
OWNER_NOTE = "Launch rehearsal note."
PERSON_CHECK_ANSWER = "blue"
MAX_RESPONSE_BYTES = 2_000_000

FORM_STARTED_RE = re.compile(
    r'name=["\']form_started["\'][^>]*value=["\']([^"\']+)["\']'
)
LEAVE_LINK_RE = re.compile(
    r'href=["\'](/leave\?token=[A-Za-z0-9_-]+)["\']'
)
CONFIRM_LINK_RE = re.compile(
    r"(https?://[^\s\"'<>]+/confirm\?token=[A-Za-z0-9_-]+)"
)
CONFIRM_PATH_RE = re.compile(r"(/confirm\?token=[A-Za-z0-9_-]+)")
OWNER_ACTION_RE = re.compile(r'action="/owner/requests/(\d+)/handled"')
OWNER_FORM_RE = re.compile(r'name="owner_form" value="([0-9a-f]{64})"')

NEEDS_JERMONT = (
    ("domain", "Domain and DNS"),
    ("mail-sender", "Mail sender"),
    ("mail-key", "Mail key"),
    ("paid-database", "Render plan"),
    ("database", "Render database"),
)

SERVER_WRAPPER = (
    "import sys, urllib.request, uvicorn\n"
    "from app import main\n"
    "def _blocked(*args, **kwargs):\n"
    "    raise OSError('network is disabled in the rehearsal')\n"
    "urllib.request.urlopen = _blocked\n"
    "main.customer_feed.fetch_customers = lambda *args, **kwargs: []\n"
    "uvicorn.run(main.app, host='127.0.0.1', port=int(sys.argv[1]), log_level='warning')\n"
)

POSTGRES_SEED = (
    "from app import store\n"
    "store.ensure_table()\n"
    "if store.add('rehearsal-pg-signup@example.com', 'rehearsal') != 'ok':\n"
    "    raise SystemExit(1)\n"
    "if store.add_service_request('Rehearsal Postgres',\n"
    "        'rehearsal-pg-request@example.com',\n"
    "        'https://example.com/rehearsal/postgres',\n"
    "        'Postgres rehearsal') != 'ok':\n"
    "    raise SystemExit(1)\n"
)

BLOCKED_ENV = frozenset(
    {
        "DATABASE_URL",
        "RESEND_API_KEY",
        "TEST_DATABASE_URL",
        "REQUIRE_DATABASE",
        "PYTHONPATH",
        "PGHOST",
        "PGPORT",
        "PGUSER",
        "PGPASSWORD",
        "PGDATABASE",
        "PGOPTIONS",
        "PGSSLMODE",
        "PGPASSFILE",
        "PGSERVICE",
    }
)


class StepFailed(Exception):
    """One plain failure line for the rehearsal."""


def _plain(text: str, limit: int = 240) -> str:
    clean = " ".join(str(text).split())
    if len(clean) > limit:
        clean = clean[: limit - 3] + "..."
    return clean


def _fail(step: str, reason: str):
    raise StepFailed("%s: %s" % (step, _plain(reason)))


def _child_env(source: dict[str, str]) -> dict[str, str]:
    env = {
        key: value
        for key, value in source.items()
        if not key.startswith("VACUA_") and key not in BLOCKED_ENV
    }
    return env


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _request(
    method: str,
    url: str,
    body: str | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], str]:
    try:
        parts = urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        raise StepFailed("the local app address is not valid")
    if parts.scheme != "http" or not host or host not in ("127.0.0.1", "localhost"):
        raise StepFailed("the rehearsal only talks to the local app")
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    request_headers = {
        "User-Agent": "vacua-launch-rehearsal/1",
        "Accept": "text/html,application/json,text/plain,*/*",
        "Connection": "close",
    }
    if headers:
        request_headers.update(headers)
    connection = http.client.HTTPConnection(
        host, port=port, timeout=10
    )
    try:
        connection.request(
            method,
            path,
            body=body.encode("utf-8") if isinstance(body, str) else body,
            headers=request_headers,
        )
        response = connection.getresponse()
        status = int(response.status)
        raw_headers = response.getheaders()
        response_headers: dict[str, str] = {}
        for key, value in raw_headers:
            response_headers[str(key).lower()] = str(value)
        data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            raise StepFailed("the local app gave a response that was too large")
        text = data.decode("utf-8", "replace")
        return status, response_headers, text
    except StepFailed:
        raise
    except Exception:
        raise StepFailed("could not reach the local app")
    finally:
        connection.close()


def _local_link(base: str, link: str) -> str:
    target = urljoin(base + "/", link)
    base_parts = urlsplit(base)
    target_parts = urlsplit(target)
    if (
        target_parts.scheme != "http"
        or target_parts.netloc != base_parts.netloc
    ):
        raise StepFailed("the link did not use the local base address")
    return target


def _read_mails(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        raise StepFailed("could not read the fake mail log")
    records = []
    for line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            raise StepFailed("the fake mail log has a bad line")
        if isinstance(record, dict):
            records.append(record)
    return records


def _form_token(page: str) -> str:
    match = FORM_STARTED_RE.search(page)
    if not match:
        raise StepFailed("the form has no form open field")
    return match.group(1)


def _post_form(
    base: str,
    path: str,
    fields: dict[str, str],
    client_address: str,
) -> tuple[int, dict[str, str], str]:
    return _request(
        "POST",
        base + path,
        body=urlencode(fields),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": base,
            "Referer": base + "/",
            "X-Forwarded-For": client_address,
        },
    )


def _required_from_blueprint(blueprint: dict) -> list[str]:
    required = []
    for service in blueprint.get("services", []):
        for entry in service.get("envVars", []):
            key = entry.get("key")
            if not key:
                continue
            comment = str(entry.get("comment") or "").strip().lower()
            if comment.startswith("required"):
                required.append(key)
    return required


def _with_search_path(url: str, schema: str) -> str:
    parts = urlsplit(url)
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key != "options"
    ]
    query.append(("options", "-c search_path=%s" % schema))
    return urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            parts.path,
            urlencode(query, quote_via=quote),
            parts.fragment,
        )
    )


def _backup_counts(path: Path) -> dict[str, int]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise StepFailed("the backup file could not be read")
    tables = document.get("tables") if isinstance(document, dict) else None
    if not isinstance(tables, dict):
        raise StepFailed("the backup file has no tables")
    counts = {}
    for table, rows in tables.items():
        if not isinstance(rows, list):
            raise StepFailed("the backup file has a bad table")
        counts[str(table)] = len(rows)
    return counts


def _run_script(
    root: Path,
    script_name: str,
    arguments: list[str],
    env: dict[str, str],
    timeout: int = 60,
) -> subprocess.CompletedProcess:
    script = root / "scripts" / script_name
    try:
        return subprocess.run(
            [sys.executable, str(script), *arguments],
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except TimeoutError:
        raise StepFailed("%s timed out" % script_name) from None
    except OSError:
        raise StepFailed("%s could not start" % script_name) from None


def _sqlite_count(db_path: Path, table: str, email: str) -> int:
    query = "select count(*) from %s where email = ?" % table
    try:
        with sqlite3.connect(str(db_path)) as connection:
            row = connection.execute(query, (email,)).fetchone()
    except sqlite3.Error:
        raise StepFailed("could not read the temporary SQLite store")
    return int(row[0]) if row else 0


def _server_reason(server_log: Path) -> str:
    try:
        text = server_log.read_text(encoding="utf-8", errors="replace")[:60000]
    except OSError:
        return "the app stopped before the health path answered"
    for line in reversed(text.splitlines()):
        clean = line.strip()
        if clean.startswith("Error: ") and len(clean) <= 200:
            return clean
    return "the app stopped before the health path answered"


def _step_settings(root: Path, source_env: dict[str, str], base: str, db_path: Path, mail_log: Path):
    try:
        import env_check
        import launch_files
    except Exception:
        _fail("settings", "could not load the launch setting checks")
    try:
        blueprint_text = launch_files.read_config(root / "render.yaml", "render.yaml")
    except launch_files.ConfigFileError as error:
        _fail("settings", str(error))
    failures = env_check.check_environment(
        blueprint_text=blueprint_text, app_dir=root / "app"
    )
    if failures:
        first = failures[0]
        if first.startswith("FAIL: "):
            first = first[len("FAIL: ") :]
        _fail("settings", first)
    blueprint = env_check.parse_blueprint(blueprint_text)
    try:
        settings = env_check.discover_settings(app_dir=root / "app", root=root)
    except launch_files.ConfigFileError as error:
        _fail("settings", str(error))
    required = _required_from_blueprint(blueprint)
    for setting in settings:
        if setting.required and setting.key not in required:
            required.append(setting.key)
    overrides = {
        "DATABASE_URL": "sqlite://" + str(db_path),
        "VACUA_SECRET_KEY": SECRET_KEY,
        "VACUA_OWNER_TOKEN": OWNER_TOKEN,
        "VACUA_EMAIL_SENDER": EMAIL_SENDER,
        "RESEND_API_KEY": MAIL_KEY,
        "VACUA_REQUEST_EMAIL": REQUEST_ADDRESS,
        "VACUA_BASE_URL": base,
        "VACUA_TRUSTED_PROXY": "yes",
        "VACUA_EMAIL_PROVIDER": "log",
        "VACUA_EMAIL_LOG": str(mail_log),
        "VACUA_INTAKE_URL": "",
        "VACUA_INTAKE_TOKEN": "",
    }
    entries: dict[str, dict] = {}
    for service in blueprint.get("services", []):
        for entry in service.get("envVars", []):
            key = entry.get("key")
            if key and key not in entries:
                entries[key] = entry
    env = _child_env(source_env)
    for key, entry in entries.items():
        if key in overrides:
            value = overrides[key]
        elif "value" in entry and entry["value"] is not None:
            raw = entry["value"]
            value = str(raw).lower() if isinstance(raw, bool) else str(raw)
        else:
            value = ""
        env[key] = value
    for key in required:
        if not str(env.get(key, "")).strip():
            _fail("settings", "missing required setting: %s" % key)
    minimum_raw = env.get("VACUA_FORM_MIN_SECONDS", "2").strip()
    try:
        minimum = int(minimum_raw)
    except ValueError:
        minimum = 2
    if minimum <= 0:
        minimum = 2
    env["PORT"] = str(urlsplit(base).port)
    env["PYTHONUNBUFFERED"] = "1"
    return env, minimum


def _step_start(root: Path, base: str, env: dict[str, str], tmp: Path):
    port = urlsplit(base).port
    server_log = tmp / "server.log"
    try:
        with server_log.open("w", encoding="utf-8") as handle:
            proc = subprocess.Popen(
                [sys.executable, "-c", SERVER_WRAPPER, str(port)],
                cwd=str(root),
                env=env,
                stdout=handle,
                stderr=subprocess.STDOUT,
                text=True,
            )
    except OSError:
        _fail("start", "the app could not start")
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            _fail("start", _server_reason(server_log))
        try:
            status, _, body = _request("GET", base + "/healthz")
        except StepFailed:
            status, body = 0, ""
        if status == 200 and body.strip() == "ok":
            return proc, server_log
        time.sleep(0.15)
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    _fail("start", "the app did not answer the health path in time")


def _step_public(base: str):
    status, _, body = _request("GET", base + "/healthz")
    if status != 200 or body.strip() != "ok":
        _fail("public pages", "the health path did not answer 200 with ok")
    for path in PUBLIC_PATHS:
        status, _, _ = _request("GET", base + path)
        if status != 200:
            _fail("public pages", "GET %s answered HTTP %d, expected 200" % (path, status))
    status, _, body = _request("GET", base + "/robots.txt")
    if status != 200:
        _fail("public pages", "robots.txt answered HTTP %d, expected 200" % status)
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    expected = (
        ["User-agent: *"]
        + ["Allow: " + path for path in PUBLIC_PATHS]
        + ["Sitemap: " + base + "/sitemap.xml"]
    )
    if lines != expected:
        _fail("public pages", "robots.txt does not list the public pages and one sitemap")
    status, headers, body = _request("GET", base + "/sitemap.xml")
    if status != 200 or "xml" not in headers.get("content-type", "").lower():
        _fail("public pages", "sitemap.xml did not answer 200 as XML")
    if "<!DOCTYPE" in body.upper() or "<!ENTITY" in body.upper():
        _fail("public pages", "sitemap.xml is not a safe XML file")
    try:
        tree = ET.fromstring(body)
    except (ET.ParseError, ValueError):
        _fail("public pages", "sitemap.xml is not valid XML")
    namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    paths = [urlsplit(location.text or "").path for location in tree.iter(namespace + "loc")]
    if paths != list(PUBLIC_PATHS):
        _fail("public pages", "sitemap.xml lists a different set of pages")
    locations = [location.text or "" for location in tree.iter(namespace + "loc")]
    if any(not location.startswith(base + "/") for location in locations):
        _fail("public pages", "sitemap.xml does not use the base address")
    status, _, unknown_body = _request("GET", base + "/no-such-page")
    if status != 404:
        _fail("public pages", "an unknown path answered HTTP %d, expected 404" % status)
    status, _, owner_body = _request(
        "GET", base + "/owner", headers={"X-Forwarded-For": "198.51.100.99"}
    )
    if status != 404 or _strip_nonce(owner_body) != _strip_nonce(unknown_body):
        _fail("public pages", "/owner without the token does not look like the 404 page")
    if OWNER_TOKEN in owner_body or "owner_form" in owner_body:
        _fail("public pages", "/owner without the token showed owner data")


def _step_signup(base: str, mail_log: Path, db_path: Path, minimum: int, mails: list[dict]):
    client_address = "198.51.100.10"
    status, _, page = _request(
        "GET", base + "/", headers={"X-Forwarded-For": client_address}
    )
    if status != 200:
        _fail("signup", "GET / answered HTTP %d, expected 200" % status)
    token = _form_token(page)
    time.sleep(minimum + 0.35)
    status, headers, text = _post_form(
        base,
        "/join",
        {
            "email": SIGNUP_EMAIL,
            "form_started": token,
            "found_via": "Search engine",
            "age": "30",
            "person_check": "yes",
        },
        client_address,
    )
    location = headers.get("location", "")
    if status != 303 or location != "/?joined=1&mail=sent":
        if "mail=off" in location:
            _fail("signup", "the signup form did not accept the person check answer or wait")
        if "mail=failed" in location:
            _fail("signup", "the signup mail could not be sent")
        _fail("signup", "the signup form answered HTTP %d without the mail sent result" % status)
    if "Check your email." not in text:
        _fail("signup", "the signup page did not say Check your email.")
    leave_match = LEAVE_LINK_RE.search(text)
    if not leave_match:
        _fail("signup", "the signup page gave no removal link")
    leave_path = leave_match.group(1)
    new_mails = _read_mails(mail_log)[len(mails) :]
    confirmation = None
    for record in new_mails:
        if record.get("to") == SIGNUP_EMAIL and "/confirm?token=" in str(record.get("text", "")):
            confirmation = record
            break
    if confirmation is None:
        _fail("signup", "the signup mail was not sent by the fake mail provider")
    text_body = str(confirmation.get("text", ""))
    link_match = CONFIRM_LINK_RE.search(text_body) or CONFIRM_PATH_RE.search(text_body)
    if not link_match:
        _fail("signup", "the signup mail has no confirm link")
    link = link_match.group(1)
    confirm_url = _local_link(base, link)
    status, headers, _ = _request("GET", confirm_url)
    if status != 303 or headers.get("location") != "/?confirmed=1":
        _fail("signup", "the confirm link did not confirm the address")
    status, _, confirmed_page = _request("GET", base + "/?confirmed=1")
    if status != 200 or "Your address is confirmed." not in confirmed_page:
        _fail("signup", "the confirmed page did not say Your address is confirmed.")
    status, _, leave_page = _request("GET", _local_link(base, leave_path))
    if status != 200 or "You are off the list." not in leave_page:
        _fail("signup", "the leave link did not remove the address")
    if _sqlite_count(db_path, "waitlist", SIGNUP_EMAIL) != 0:
        _fail("signup", "the email is still in the waitlist after the leave link")
    if _sqlite_count(db_path, "leave_tokens", SIGNUP_EMAIL) != 0:
        _fail("signup", "the leave link left a removal token in the store")


def _step_request(base: str, mail_log: Path, minimum: int, mails: list[dict]):
    client_address = "198.51.100.11"
    status, _, page = _request(
        "GET", base + "/services", headers={"X-Forwarded-For": client_address}
    )
    if status != 200:
        _fail("service request", "GET /services answered HTTP %d, expected 200" % status)
    token = _form_token(page)
    time.sleep(minimum + 0.35)
    before = len(mails)
    status, _, text = _post_form(
        base,
        "/services/request",
        {
            "name": REQUEST_NAME,
            "email": REQUEST_EMAIL,
            "repository": REQUEST_REPOSITORY,
            "note": REQUEST_NOTE,
            "form_started": token,
            "person_check": PERSON_CHECK_ANSWER,
        },
        client_address,
    )
    if status != 200 or "Thank you" not in text:
        _fail("service request", "the service request form answered HTTP %d" % status)
    new_mails = _read_mails(mail_log)[before:]
    owner_mail = None
    visitor_mail = None
    for record in new_mails:
        recipient = record.get("to")
        text_body = str(record.get("text", ""))
        if recipient == REQUEST_ADDRESS and REQUEST_NAME in text_body:
            owner_mail = record
        if recipient == REQUEST_EMAIL and REQUEST_REPOSITORY in text_body:
            visitor_mail = record
    if owner_mail is None and visitor_mail is None:
        _fail(
            "service request",
            "both service request mails were missing from the fake provider; "
            "the person check answer may have been refused",
        )
    if owner_mail is None:
        _fail("service request", "the owner service request mail was not sent")
    if visitor_mail is None:
        _fail("service request", "the visitor service request mail was not sent")


def _create_owner_signup(base: str, minimum: int):
    client_address = "198.51.100.13"
    status, _, page = _request(
        "GET", base + "/", headers={"X-Forwarded-For": client_address}
    )
    if status != 200:
        _fail("owner page", "GET / for the owner signup answered HTTP %d" % status)
    token = _form_token(page)
    time.sleep(minimum + 0.35)
    status, headers, _ = _post_form(
        base,
        "/join",
        {
            "email": OWNER_SIGNUP_EMAIL,
            "form_started": token,
            "found_via": "Search engine",
            "age": "30",
            "person_check": "yes",
        },
        client_address,
    )
    if status != 303 or headers.get("location") != "/?joined=1&mail=sent":
        _fail("owner page", "the signup for the owner page was refused")


def _step_owner(base: str, minimum: int, mails: list[dict]):
    _create_owner_signup(base, minimum)
    client_address = "198.51.100.12"
    status, headers, page = _request(
        "GET",
        base + "/owner?token=" + quote(OWNER_TOKEN),
        headers={"X-Forwarded-For": client_address},
    )
    if status != 200:
        _fail("owner page", "the owner page answered HTTP %d with the token" % status)
    set_cookie = headers.get("set-cookie", "")
    cookie = set_cookie.split(";", 1)[0].strip()
    if not cookie.startswith("vacua_owner="):
        _fail("owner page", "the owner page did not set the owner cookie")
    if OWNER_TOKEN in page:
        _fail("owner page", "the owner page showed the owner token")
    if OWNER_SIGNUP_EMAIL not in page:
        _fail("owner page", "the owner page did not show the newest signup")
    if REQUEST_EMAIL not in page or REQUEST_NAME not in page:
        _fail("owner page", "the owner page did not show the newest service request")
    action = OWNER_ACTION_RE.search(page)
    form_token = OWNER_FORM_RE.search(page)
    if not action or not form_token:
        _fail("owner page", "the owner page has no handled action form")
    request_id = action.group(1)
    owner_form = form_token.group(1)
    headers_for_action = {
        "Cookie": cookie,
        "Origin": base,
        "Referer": base + "/owner",
        "X-Forwarded-For": client_address,
    }
    status, response_headers, _ = _request(
        "POST",
        base + "/owner/requests/%s/note" % request_id,
        body=urlencode({"owner_form": owner_form, "note": OWNER_NOTE}),
        headers={**headers_for_action, "Content-Type": "application/x-www-form-urlencoded"},
    )
    if status != 303 or response_headers.get("location") != "/owner?done=note":
        _fail("owner page", "the owner note was not saved")
    status, response_headers, _ = _request(
        "POST",
        base + "/owner/requests/%s/handled" % request_id,
        body=urlencode({"owner_form": owner_form}),
        headers={**headers_for_action, "Content-Type": "application/x-www-form-urlencoded"},
    )
    if status != 303 or response_headers.get("location") != "/owner?done=handled":
        _fail("owner page", "the service request was not marked handled")
    status, _, page = _request(
        "GET",
        base + "/owner?done=handled",
        headers={"Cookie": cookie, "X-Forwarded-For": client_address},
    )
    if status != 200 or "Handled" not in page or OWNER_NOTE not in page:
        _fail("owner page", "the owner page did not show the handled request and note")
    return cookie, client_address


def _step_export(base: str, cookie: str, client_address: str, tmp: Path, db_path: Path):
    status, headers, text = _request(
        "GET",
        base + "/owner/export",
        headers={"Cookie": cookie, "X-Forwarded-For": client_address},
    )
    if status != 200 or "json" not in headers.get("content-type", "").lower():
        _fail("owner export", "GET /owner/export answered HTTP %d" % status)
    try:
        document = json.loads(text)
    except ValueError:
        _fail("owner export", "the owner export was not valid JSON")
    tables = document.get("tables") if isinstance(document, dict) else None
    if not isinstance(tables, dict):
        _fail("owner export", "the owner export has no tables")
    requests = tables.get("service_requests")
    waitlist = tables.get("waitlist")
    if not isinstance(requests, list) or not isinstance(waitlist, list):
        _fail("owner export", "the owner export is missing the waitlist or requests")
    if not any(
        row.get("email") == REQUEST_EMAIL and row.get("owner_note") == OWNER_NOTE
        for row in requests
        if isinstance(row, dict)
    ):
        _fail("owner export", "the owner export did not contain the handled request")
    if not any(
        isinstance(row, dict) and row.get("email") == OWNER_SIGNUP_EMAIL
        for row in waitlist
    ):
        _fail("owner export", "the owner export did not contain the owner signup")
    if any(
        isinstance(row, dict) and row.get("email") == SIGNUP_EMAIL for row in waitlist
    ):
        _fail("owner export", "the owner export still contained the removed signup")
    forbidden = (
        OWNER_TOKEN,
        SECRET_KEY,
        MAIL_KEY,
        str(db_path),
        str(tmp),
        "sqlite://",
        "token_hash",
        "token_expires_at",
        "token_sent_at",
        "leave_tokens",
        "vacua_owner=",
    )
    for value in forbidden:
        if value and value in text:
            _fail("owner export", "the owner export response contained a secret")
    return len(requests), len(waitlist)


def _step_sqlite_roundtrip(root: Path, env: dict[str, str], db_path: Path, tmp: Path) -> str:
    db_env = dict(env)
    db_env["DATABASE_URL"] = "sqlite://" + str(db_path)
    before_path = tmp / "sqlite-before.json"
    after_path = tmp / "sqlite-after.json"
    answer = _run_script(root, "backup_store.py", [str(before_path)], db_env)
    if answer.returncode != 0:
        _fail("backup restore", "SQLite backup failed")
    counts_before = _backup_counts(before_path)
    if counts_before.get("waitlist", 0) < 1 or counts_before.get("service_requests", 0) < 1:
        _fail("backup restore", "the SQLite backup did not include the rehearsal rows")
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            Path(str(db_path) + suffix).unlink()
        except FileNotFoundError:
            pass
        except OSError:
            _fail("backup restore", "could not delete the temporary SQLite store")
    if db_path.exists():
        _fail("backup restore", "the temporary SQLite store was not deleted")
    answer = _run_script(root, "restore_store.py", [str(before_path)], db_env)
    if answer.returncode != 0:
        _fail("backup restore", "SQLite restore failed")
    answer = _run_script(root, "backup_store.py", [str(after_path)], db_env)
    if answer.returncode != 0:
        _fail("backup restore", "SQLite restore after restore failed")
    counts_after = _backup_counts(after_path)
    if counts_before != counts_after:
        _fail("backup restore", "SQLite restore row counts do not match")
    total = sum(counts_after.values())
    return "%d rows in %d tables" % (total, len(counts_after))


def _step_postgres_roundtrip(
    root: Path, env: dict[str, str], database_url: str, tmp: Path
) -> str:
    try:
        parts = urlsplit(database_url)
        host = (parts.hostname or "").lower()
    except ValueError:
        _fail("backup restore", "DATABASE_URL is not a valid Postgres address")
    if host not in ("127.0.0.1", "localhost", "::1"):
        _fail(
            "backup restore",
            "DATABASE_URL points at a non-local Postgres address; the rehearsal will not touch it",
        )
    try:
        import psycopg
    except Exception:
        _fail("backup restore", "the Postgres client is not available")
    schema = "rehearsal_" + uuid.uuid4().hex[:12]
    admin = None
    try:
        try:
            admin = psycopg.connect(database_url, autocommit=True, connect_timeout=10)
        except Exception:
            _fail("backup restore", "could not reach the local Postgres test database")
        try:
            with admin.cursor() as cursor:
                cursor.execute('create schema "%s"' % schema)
        except Exception:
            _fail("backup restore", "could not make the temporary Postgres schema")
        schema_url = _with_search_path(database_url, schema)
        pg_env = dict(env)
        pg_env["DATABASE_URL"] = schema_url
        try:
            seeded = subprocess.run(
                [sys.executable, "-c", POSTGRES_SEED],
                cwd=str(root),
                env=pg_env,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired):
            _fail("backup restore", "could not seed the temporary Postgres schema")
        if seeded.returncode != 0:
            _fail("backup restore", "could not seed the temporary Postgres schema")
        before_path = tmp / "postgres-before.json"
        after_path = tmp / "postgres-after.json"
        answer = _run_script(root, "backup_store.py", [str(before_path)], pg_env)
        if answer.returncode != 0:
            _fail("backup restore", "Postgres backup failed")
        counts_before = _backup_counts(before_path)
        if counts_before.get("waitlist", 0) < 1 or counts_before.get("service_requests", 0) < 1:
            _fail("backup restore", "the Postgres backup did not include the sample rows")
        try:
            with admin.cursor() as cursor:
                cursor.execute('drop schema "%s" cascade' % schema)
                cursor.execute('create schema "%s"' % schema)
        except Exception:
            _fail("backup restore", "could not delete the temporary Postgres schema")
        answer = _run_script(root, "restore_store.py", [str(before_path)], pg_env)
        if answer.returncode != 0:
            _fail("backup restore", "Postgres restore failed")
        answer = _run_script(root, "backup_store.py", [str(after_path)], pg_env)
        if answer.returncode != 0:
            _fail("backup restore", "Postgres backup after restore failed")
        counts_after = _backup_counts(after_path)
        if counts_before != counts_after:
            _fail("backup restore", "Postgres restore row counts do not match")
        total = sum(counts_after.values())
        return "%d rows in %d tables" % (total, len(counts_after))
    finally:
        if admin is not None:
            try:
                with admin.cursor() as cursor:
                    cursor.execute('drop schema if exists "%s" cascade' % schema)
            except Exception:
                pass
            try:
                admin.close()
            except Exception:
                pass


def _step_smoke(root: Path, base: str, env: dict[str, str]):
    try:
        answer = subprocess.run(
            [sys.executable, str(root / "scripts" / "smoke_live.py"), base],
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=90,
        )
    except subprocess.TimeoutExpired:
        _fail("smoke_live", "smoke_live.py timed out")
    except OSError:
        _fail("smoke_live", "smoke_live.py could not start")
    output = (answer.stdout or "") + "\n" + (answer.stderr or "")
    if answer.returncode != 0 or "FAIL" in output:
        reason = ""
        for line in output.splitlines():
            clean = line.strip()
            if clean.startswith("FAIL "):
                reason = clean[len("FAIL ") :]
                break
        if not reason:
            reason = "smoke_live.py failed"
        _fail("smoke_live", reason)
    pass_lines = [
        line for line in output.splitlines() if line.strip().startswith("PASS ")
    ]
    if not pass_lines:
        _fail("smoke_live", "smoke_live.py did not report a pass")


def _step_remaining(out):
    try:
        import launch_report
    except Exception:
        _fail("remaining", "could not load the launch report")
    items = {item.key: item for item in launch_report.ITEMS}
    for key, _label in NEEDS_JERMONT:
        if key not in items:
            _fail("remaining", "could not find the launch report item: %s" % key)
    out("Still needs Jermont:")
    for key, label in NEEDS_JERMONT:
        item = items[key]
        out(
            "  %s: %s | %s | %s"
            % (label, item.item, item.owner, item.done_when)
        )


def _run(out, root: Path, source_env: dict[str, str]) -> int:
    with tempfile.TemporaryDirectory(prefix="vacua-launch-rehearsal-") as temp_name:
        tmp = Path(temp_name)
        db_path = tmp / "rehearsal.db"
        mail_log = tmp / "mail.log"
        port = _free_port()
        base = "http://127.0.0.1:%d" % port
        app_env, minimum = _step_settings(
            root, source_env, base, db_path, mail_log
        )
        out("PASS settings: required settings found in render.yaml")
        proc = None
        try:
            proc, _server_log = _step_start(root, base, app_env, tmp)
            out("PASS start: app is running on a local port with a temporary SQLite file")
            _step_public(base)
            out(
                "PASS public pages: health, %d pages, robots.txt, sitemap.xml, 404 and hidden /owner passed"
                % len(PUBLIC_PATHS)
            )
            mails = _read_mails(mail_log)
            _step_signup(base, mail_log, db_path, minimum, mails)
            out(
                "PASS signup: form, confirm link, leave link and fake provider mail passed"
            )
            mails = _read_mails(mail_log)
            _step_request(base, mail_log, minimum, mails)
            out("PASS service request: both owner and visitor mails reached the fake provider")
            mails = _read_mails(mail_log)
            cookie, client_address = _step_owner(base, minimum, mails)
            out("PASS owner page: newest signup and request shown, handled with a note")
            request_count, waitlist_count = _step_export(
                base, cookie, client_address, tmp, db_path
            )
            out(
                "PASS owner export: returned %d request(s) and %d signup(s) with no secret"
                % (request_count, waitlist_count)
            )
            sqlite_detail = _step_sqlite_roundtrip(root, app_env, db_path, tmp)
            original_database_url = str(source_env.get("DATABASE_URL", "")).strip()
            if original_database_url.startswith(("postgres://", "postgresql://")):
                postgres_detail = _step_postgres_roundtrip(
                    root, app_env, original_database_url, tmp
                )
                out(
                    "PASS backup restore: SQLite kept %s and Postgres kept %s"
                    % (sqlite_detail, postgres_detail)
                )
            else:
                out("PASS backup restore: SQLite kept %s" % sqlite_detail)
            _step_smoke(root, base, app_env)
            out("PASS smoke_live: smoke_live.py passed against the running app")
            _step_remaining(out)
            return 0
        finally:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass


def run(out=print, root: Path | None = None, env: dict[str, str] | None = None) -> int:
    base_root = ROOT if root is None else Path(root)
    source_env = os.environ if env is None else env
    try:
        return _run(out, base_root, source_env)
    except StepFailed as error:
        out("FAIL %s" % _plain(str(error)))
        return 1
    except Exception:
        out("FAIL rehearsal: unexpected error")
        return 1


def main(argv: list[str] | None = None, out=print) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments:
        out("Error: launch rehearsal takes no arguments. Run: python scripts/launch_rehearsal.py")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())

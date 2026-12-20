"""Call the audit intake endpoint and read audit status.

Settings come from ``VACUA_INTAKE_URL`` and ``VACUA_INTAKE_TOKEN``. Both must
be set and valid before any network call is made. The token is sent only in
the Authorization header and is never written to a log line, URL or stored
field. Every call has a short timeout and one retry on a network error, a 5xx
response or a bad answer. A 4xx response is never retried.

The endpoint contract is in ``docs/audits/audit-intake.md``.
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urlsplit

from app import intake

TIMEOUT = 3
RETRY_DELAY = 0.2
MAX_URL_LENGTH = 2048
MAX_RESPONSE_BYTES = 64 * 1024
MAX_TEXT_LENGTH = 500
STATUSES = ("not_started", "queued", "running", "ready", "failed")
AUDIT_STATUSES = ("queued", "running", "ready", "failed")

logger = logging.getLogger(__name__)


def _text_problem(value: str, max_length: int) -> bool:
    if not isinstance(value, str) or len(value) > max_length:
        return True
    for char in value:
        code = ord(char)
        if code == 0 or code == 127 or 0xD800 <= code <= 0xDFFF:
            return True
        if code < 32:
            return True
        if code in (0x85, 0x2028, 0x2029):
            return True
    return False


def valid_url(value: str) -> bool:
    """True for one plain http or https endpoint address with no credentials."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or _text_problem(text, MAX_URL_LENGTH):
        return False
    try:
        parts = urlsplit(text)
        parts.port
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    if not parts.hostname or parts.username is not None or parts.password is not None:
        return False
    if parts.query or parts.fragment:
        return False
    return True


def valid_link(value: str) -> bool:
    """True for one plain http or https link with no credentials."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or _text_problem(text, MAX_URL_LENGTH):
        return False
    try:
        parts = urlsplit(text)
        parts.port
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    if not parts.hostname or parts.username is not None or parts.password is not None:
        return False
    return True


def _url_setting() -> tuple[str, str]:
    raw = os.environ.get("VACUA_INTAKE_URL", "")
    if not isinstance(raw, str):
        return "", "bad"
    value = raw.strip()
    if not value:
        return "", "off"
    if not valid_url(value):
        return "", "bad"
    return value, "ok"


def url() -> str:
    value, state = _url_setting()
    return value if state == "ok" else ""


def token() -> str:
    return intake.token()


def configured() -> bool:
    """True only when both the intake URL and token are set and valid."""
    return bool(url() and token())


def missing_settings() -> list[str]:
    """Names of audit runner settings that are missing or not valid."""
    problems: list[str] = []
    _value, url_state = _url_setting()
    if url_state != "ok":
        problems.append("VACUA_INTAKE_URL")
    _token, token_state = intake._token_setting()
    if token_state != "ok":
        problems.append("VACUA_INTAKE_TOKEN")
    return problems


def _clean_text(value, max_length: int = MAX_TEXT_LENGTH) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if len(text) > max_length:
        text = text[:max_length]
    if _text_problem(text, max_length):
        return ""
    return text


def _clean_link(value) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text if valid_link(text) else ""


def _load_json(raw: bytes):
    if len(raw) > MAX_RESPONSE_BYTES:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, TypeError):
        return None


def _response_code(response, default: int = 200) -> int | None:
    value = getattr(response, "status", default)
    if value is None:
        return default
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        return int(value.strip())
    return None


def _http_code(value) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return ""
    return str(number) if 100 <= number <= 999 else ""


def _once(method: str, target: str, secret: str, payload=None):
    data = None
    headers = {
        "Authorization": "Bearer " + secret,
        "Accept": "application/json",
        "User-Agent": "vacua-site-audit",
    }
    if payload is not None:
        try:
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode(
                "utf-8"
            )
        except (TypeError, ValueError, OverflowError):
            return "bad", "", None
        headers["Content-Type"] = "application/json"
    try:
        request = urllib.request.Request(
            target, data=data, method=method, headers=headers
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            status = _response_code(response)
            try:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            except TypeError:
                raw = response.read()
    except urllib.error.HTTPError as error:
        code = _http_code(getattr(error, "code", None))
        try:
            error.close()
        except Exception:
            pass
        if code.startswith("4"):
            return "http4", code, None
        return "retry", code, None
    except TimeoutError:
        return "retry", "", None
    except urllib.error.URLError as error:
        if isinstance(getattr(error, "reason", None), TimeoutError):
            return "retry", "", None
        return "retry", "", None
    except Exception:
        return "retry", "", None
    if status is None:
        return "retry", "", None
    code = _http_code(status)
    if 400 <= status < 500:
        return "http4", code, None
    if status < 200 or status >= 300:
        return "retry", code, None
    if not isinstance(raw, (bytes, bytearray)):
        return "retry", code, None
    data_json = _load_json(bytes(raw))
    if not isinstance(data_json, dict):
        return "retry", code, None
    return "ok", code, data_json


def _reason(kind: str, code: str) -> str:
    if kind == "http4":
        return "intake answered HTTP %s" % (code or "400")
    if code:
        return "intake answered HTTP %s" % code
    return "intake did not answer"


def call(method: str, payload=None, query=None) -> tuple[bool, str, dict, str]:
    """Call the configured endpoint.

    Return (ok, status_code, json_body, plain_reason). The reason is safe for
    logs and mails and never contains the token or request fields.
    """
    target = url()
    secret = token()
    if not target or not secret:
        return False, "", {}, "the audit runner is not set up yet"
    if query:
        joiner = "&" if "?" in target else "?"
        target = target + joiner + urllib.parse.urlencode(query)
    last_kind = "retry"
    last_code = ""
    for attempt in range(2):
        kind, code, data = _once(method, target, secret, payload=payload)
        if kind == "ok":
            return True, code, data, ""
        if kind == "http4":
            return False, code, {}, _reason(kind, code)
        if kind == "bad":
            return False, "", {}, "intake gave a bad answer"
        last_kind, last_code = kind, code
        if attempt == 0:
            try:
                time.sleep(RETRY_DELAY)
            except Exception:
                pass
    return False, last_code, {}, _reason(last_kind, last_code)


def start_audit(
    request_id: int, repository: str, name: str, email: str
) -> tuple[bool, str, str, str]:
    """Send one start request. Return (ok, status, run_url, plain_reason)."""
    payload = {
        "request_id": int(request_id),
        "repository": repository,
        "contact": {"name": name, "email": email},
    }
    ok, _code, data, reason = call("POST", payload=payload)
    if not ok:
        return False, "", "", reason
    status = data.get("status")
    if status not in AUDIT_STATUSES:
        return False, "", "", "intake gave a bad answer"
    run_url = _clean_link(data.get("run_url"))
    if data.get("run_url") and not run_url:
        return False, "", "", "intake gave a bad answer"
    reason = _clean_text(data.get("reason")) if status == "failed" else ""
    return True, status, run_url, reason


def fetch_status(
    request_id: int, repository: str
) -> tuple[bool, str, str, str, str, bool]:
    """Fetch one audit status.

    Return (ok, status, run_url, report_url, plain_reason, transient). A true
    transient flag means the next poll should try again without changing the
    saved row.
    """
    ok, code, data, reason = call(
        "GET", query={"request_id": int(request_id), "repository": repository}
    )
    if not ok:
        transient = not reason.startswith("intake answered HTTP 4")
        return False, "", "", "", reason, transient
    status = data.get("status")
    if status not in AUDIT_STATUSES:
        return False, "", "", "", "intake gave a bad answer", True
    run_url = _clean_link(data.get("run_url"))
    if data.get("run_url") and not run_url:
        return False, "", "", "", "intake gave a bad link", True
    report_url = _clean_link(data.get("report_url"))
    if data.get("report_url") and not report_url:
        return False, "", "", "", "intake gave a bad report link", True
    if status == "ready" and not report_url:
        return False, "", "", "", "intake gave no report link", True
    reason_text = _clean_text(data.get("reason"))
    if status == "failed" and not reason_text:
        reason_text = "The audit failed."
    if status != "failed":
        reason_text = ""
    return True, status, run_url, report_url, reason_text, False

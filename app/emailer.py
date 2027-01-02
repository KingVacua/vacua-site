"""One small adapter for site mail, so the provider can be swapped.

Only one remote provider is wired: Resend, which has a free tier (3,000 mails a
month, 100 a day) and needs no card. To swap it, write one function with the
same shape as ``_send_resend``, add it to ``SENDERS`` and set
``VACUA_EMAIL_PROVIDER``. Nothing else in the app changes.

The sender address comes from ``VACUA_EMAIL_SENDER`` and the key from
``RESEND_API_KEY``. Service request notices go to ``VACUA_REQUEST_EMAIL`` when
set; otherwise they go to the sender address. For local runs set
``VACUA_EMAIL_PROVIDER=log``. The log provider writes one JSON line per mail to
``VACUA_EMAIL_LOG`` when that path is set, or to standard output when it is
empty.

A provider failure never reaches the visitor. The app logs one short line with
the kind of request mail that failed, the provider status code when there is
one, and the reason, with addresses and keys removed. A missing, empty,
placeholder or wrong-format sender or key stops every send before the provider
is called. Recipients, subjects and bodies are checked and capped before use.
"""
from __future__ import annotations

import html as html_lib
import http.client
import json
import logging
import os
import re
import sys
import hashlib
import urllib.error
import urllib.parse
import urllib.request

from app import limits, payments, store
from app.content import CONTENT

TIMEOUT = 10
MAX_PROVIDER_BYTES = 64 * 1024
MAX_MESSAGE_ID_LENGTH = 256
MAX_SENDER_LENGTH = 254
MAX_RECIPIENT_LENGTH = 254
MAX_KEY_LENGTH = 512
MAX_SUBJECT_LENGTH = 200
MAX_TEXT_LENGTH = 50_000
MAX_HTML_LENGTH = 50_000
MAX_RESERVE_COUNT = 10

EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
KEY_RE = re.compile(r"^re_[A-Za-z0-9_-]+$")
PLACEHOLDER_RE = re.compile(
    r"(?i)(replace[_-]?me|replaceme|replace[_-]?with|fill[_-]?me|set[_-]?me|"
    r"change[_-]?me|changeme|placeholder|your[_-]|yourkey|yoursecret|"
    r"yourtoken|yourpassword|yourdomain)"
)
PLACEHOLDER_ADDRESSES = frozenset(
    {
        "you@example.com",
        "your@example.com",
        "name@example.com",
        "email@example.com",
        "user@example.com",
    }
)

SUBJECT = CONTENT["email"]["subject"]
TEXT = CONTENT["email"]["text"]

logger = logging.getLogger(__name__)
LOG: list[dict] = []


class MailSendError(Exception):
    """A provider refusal with its own message and HTTP status code."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def sender() -> str:
    return os.environ.get("VACUA_EMAIL_SENDER", "").strip()


def api_key() -> str:
    return os.environ.get("RESEND_API_KEY", "").strip()


def provider() -> str:
    return os.environ.get("VACUA_EMAIL_PROVIDER", "resend").strip() or "resend"


def request_email() -> str:
    """Address for service request notices. Falls back to the sender address."""
    value = os.environ.get("VACUA_REQUEST_EMAIL", "")
    if not isinstance(value, str):
        value = ""
    return value.strip() or sender()


def mail_log_path() -> str:
    return os.environ.get("VACUA_EMAIL_LOG", "").strip()


def _valid_address(value, max_length: int = MAX_RECIPIENT_LENGTH) -> bool:
    if not isinstance(value, str):
        return False
    if not value or len(value) > max_length:
        return False
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        return False
    if ".." in value or value.startswith(".") or "@." in value:
        return False
    return bool(EMAIL_RE.fullmatch(value))


def _valid_sender(value) -> bool:
    if not _valid_address(value, MAX_SENDER_LENGTH):
        return False
    text = value.strip()
    if text.lower() in PLACEHOLDER_ADDRESSES:
        return False
    if PLACEHOLDER_RE.search(text):
        return False
    return True


def _valid_key(value) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or len(text) > MAX_KEY_LENGTH:
        return False
    if not text.isascii():
        return False
    if any(ch.isspace() or ord(ch) < 33 or ord(ch) == 127 for ch in text):
        return False
    if PLACEHOLDER_RE.search(text):
        return False
    return bool(KEY_RE.fullmatch(text))


def missing_settings() -> list[str]:
    """Names of the mail settings that are missing or not valid."""
    missing: list[str] = []
    name = provider()
    if not isinstance(name, str) or name not in SENDERS:
        missing.append("VACUA_EMAIL_PROVIDER")
    if not _valid_sender(sender()):
        missing.append("VACUA_EMAIL_SENDER")
    key = api_key()
    if name != "log":
        if not _valid_key(key):
            missing.append("RESEND_API_KEY")
    elif key and not _valid_key(key):
        missing.append("RESEND_API_KEY")
    return missing


def configured() -> bool:
    """True only when the provider, sender and key are valid."""
    return not missing_settings()


def _scrub(text, recipient: str = "") -> str:
    """Remove addresses, keys, database URLs and paths from one line."""
    value = str(text).strip() or "unknown mail error"
    if isinstance(recipient, str) and recipient:
        value = value.replace(recipient, "[address]")
    database = os.environ.get("DATABASE_URL", "").strip()
    if database:
        value = value.replace(database, "[path]")
        if database.startswith("sqlite://"):
            target = database[len("sqlite://") :]
            while target.startswith("//"):
                target = target[1:]
            if target and target not in (":memory:", "/:memory:"):
                value = value.replace(target, "[path]")
    value = re.sub(r"(?i)\b(?:postgres(?:ql)?|mysql|redis)://[^\s'\"<>]+", "[path]", value)
    value = re.sub(r"(?i)(/status/)[^\s'\"<>]+", r"\1[redacted]", value)
    value = re.sub(r"(?<![\w:])/(?:[\w.-]+/)+[\w.-]+", "[path]", value)
    value = re.sub(r"[\w.+-]+@[\w.-]+", "[address]", value)
    key = api_key()
    if isinstance(key, str) and len(key) >= 4:
        value = value.replace(key, "[key]")
    value = re.sub(r"\bre_[A-Za-z0-9_-]{4,}\b", "[key]", value)
    value = " ".join(value.split())
    return value[:240] or "unknown mail error"


def _safe_reason(error, recipient: str = "") -> str:
    raw = getattr(error, "message", None) or str(error) or error.__class__.__name__
    return _scrub(raw, recipient)


def log_failure(kind: str, reason, status_code: int | None = None) -> None:
    """Log one safe line for a mail that did not go out."""
    safe = _scrub(reason)
    if status_code is not None:
        safe = "status %s: %s" % (status_code, safe)
    logger.warning("request %s mail failed: %s", kind, safe)


def _clean_recipient(value) -> str | None:
    if not _valid_address(value, MAX_RECIPIENT_LENGTH):
        return None
    return value


def _clean_message(message) -> dict | None:
    """Return one checked, capped message, or None."""
    if not isinstance(message, dict):
        return None
    subject = message.get("subject")
    text = message.get("text")
    html = message.get("html", "")
    if not isinstance(subject, str) or not isinstance(text, str):
        return None
    if not isinstance(html, str):
        return None
    subject = subject.strip()
    if not subject or len(subject) > MAX_SUBJECT_LENGTH:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in subject):
        return None
    if not text.strip() or len(text) > MAX_TEXT_LENGTH:
        return None
    if any(ch == "\x00" or ord(ch) == 127 for ch in text):
        return None
    if len(html) > MAX_HTML_LENGTH:
        return None
    if any(ch == "\x00" or ord(ch) == 127 for ch in html):
        return None
    return {"subject": subject, "text": text, "html": html}


def _reserve(count: int) -> bool:
    """Reserve room under the hourly mail cap. No address in any log line."""
    if (
        isinstance(count, bool)
        or not isinstance(count, int)
        or count < 1
        or count > MAX_RESERVE_COUNT
    ):
        return False
    try:
        return store.claim_mail_slots(
            count, limits.mail_hourly_limit(), limits.MAIL_HOUR_SECONDS
        )
    except Exception:
        logger.warning("mail limit check failed")
        return False


def _sent_result(response, name: str) -> tuple[str, dict]:
    if not isinstance(response, dict):
        return "failed", {
            "error": "mail service gave a bad answer",
            "status_code": None,
        }
    raw_id = response.get("id")
    raw_status = response.get("status_code", 200)
    if (
        not isinstance(raw_id, str)
        or isinstance(raw_status, bool)
        or not isinstance(raw_status, int)
        or raw_status != 200
    ):
        return "failed", {
            "error": "mail service gave a bad answer",
            "status_code": raw_status if isinstance(raw_status, int) and not isinstance(raw_status, bool) else None,
        }
    message_id = raw_id.strip()
    if (
        not message_id
        or len(message_id) > MAX_MESSAGE_ID_LENGTH
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in message_id)
    ):
        return "failed", {
            "error": "mail service gave a bad answer",
            "status_code": raw_status,
        }
    return "sent", {
        "id": message_id,
        "status_code": raw_status,
        "provider": name,
    }


def _deliver(to: str, message: dict, reserved: bool = False) -> tuple[str, dict]:
    """Send one message. Return a status and the provider fields."""
    if not configured():
        return "skipped", {"error": "mail is not configured", "status_code": None}
    recipient = _clean_recipient(to)
    if recipient is None:
        return "failed", {
            "error": "mail recipient is not valid",
            "status_code": None,
        }
    clean_message = _clean_message(message)
    if clean_message is None:
        return "failed", {
            "error": "mail message is not valid",
            "status_code": None,
        }
    if not reserved and not _reserve(1):
        return "limited", {"error": "hourly mail limit reached", "status_code": None}
    name = provider()
    try:
        response = SENDERS[name](recipient, clean_message)
    except Exception as error:
        status_code = None
        if isinstance(error, urllib.error.HTTPError):
            code = getattr(error, "code", None)
            if isinstance(code, bool) or not isinstance(code, int):
                code = None
            status_code = code
            raw_message = ""
            try:
                raw = _read_provider_body(error)
            except MailSendError as limit_error:
                raw = b""
                raw_message = limit_error.message
            except Exception:
                raw = b""
            if not raw_message:
                fallback = (
                    "mail service answered HTTP %s" % code
                    if code is not None
                    else "mail service refused the message"
                )
                raw_message = _provider_message(raw) or fallback
        else:
            raw_message = (
                getattr(error, "message", None)
                or str(error)
                or error.__class__.__name__
            )
            status_code = getattr(error, "status_code", None)
            if isinstance(status_code, bool) or not isinstance(status_code, int):
                status_code = None
            if status_code is None:
                code = getattr(error, "code", None)
                if not isinstance(code, bool) and isinstance(code, int):
                    status_code = code
        return "failed", {
            "error": _scrub(raw_message, recipient),
            "status_code": status_code,
        }
    return _sent_result(response, name)


def send_confirmation(to: str, link: str) -> str:
    """Send one mail with one link. Returns "sent", "skipped" or "failed"."""
    if not isinstance(link, str) or not link.strip():
        return "failed"
    message = {
        "subject": SUBJECT,
        "text": TEXT.format(link=link),
        "html": "",
    }
    status, _info = _deliver(to, message)
    return status


def send_test_mail(to: str) -> dict:
    """Send one short test message and return the provider result."""
    template = CONTENT["email"]["test"]
    message = {
        "subject": str(template["subject"]),
        "text": str(template["text"]),
        "html": "",
    }
    status, info = _deliver(to, message)
    result = {"status": status}
    result.update(info)
    return result


def _clean_request_text(
    value, max_length: int, required: bool, allow_newlines: bool
) -> str:
    if not isinstance(value, str) or len(value) > max_length:
        raise ValueError("request fields are not valid")
    clean = value.strip()
    if required and not clean:
        raise ValueError("request fields are not valid")
    for char in clean:
        code = ord(char)
        if char == "\x00" or code == 127:
            raise ValueError("request fields are not valid")
        if code < 32 and not (allow_newlines and char in "\n\r\t"):
            raise ValueError("request fields are not valid")
    return clean


def _build_message(template: dict, values: dict) -> dict:
    subject = " ".join(str(template["subject"]).format(**values).split())
    text = str(template["text"]).format(**values)
    escaped = {
        key: html_lib.escape(str(value), quote=True) for key, value in values.items()
    }
    html = str(template["html"]).format(**escaped)
    return {"subject": subject, "text": text, "html": html}


def request_messages(
    name: str, email: str, repository: str, note: str = ""
) -> dict[str, dict]:
    """Build both service request mails from the public content file."""
    values = {
        "name": _clean_request_text(
            name, limits.REQUEST_NAME_MAX_LENGTH, True, False
        ),
        "email": _clean_request_text(
            email, limits.REQUEST_EMAIL_MAX_LENGTH, True, False
        ),
        "repository": _clean_request_text(
            repository, limits.REQUEST_REPOSITORY_MAX_LENGTH, True, False
        ),
        "note": _clean_request_text(
            note, limits.REQUEST_NOTE_MAX_LENGTH, False, True
        ),
    }
    if not _valid_address(values["email"], limits.REQUEST_EMAIL_MAX_LENGTH):
        raise ValueError("request fields are not valid")
    email_content = CONTENT["email"]
    return {
        "owner": _build_message(email_content["request_owner"], values),
        "visitor": _build_message(email_content["request_visitor"], values),
    }


def send_request_emails(
    name: str, email: str, repository: str, note: str = ""
) -> dict[str, str]:
    """Send the owner and visitor mails. Return one status for each."""
    try:
        messages = request_messages(name, email, repository, note)
    except Exception as error:
        log_failure("request", error)
        return {"owner": "failed", "visitor": "failed"}
    if not configured():
        log_failure("request", "mail is not configured")
        return {"owner": "skipped", "visitor": "skipped"}

    targets = (
        ("owner", request_email(), messages["owner"]),
        ("visitor", email, messages["visitor"]),
    )
    if not _reserve(len(targets)):
        return {"owner": "limited", "visitor": "limited"}
    statuses: dict[str, str] = {}
    for kind, to, message in targets:
        status, info = _deliver(to, message, reserved=True)
        statuses[kind] = status
        if status != "sent":
            log_failure(kind, info.get("error", ""), info.get("status_code"))
    return statuses


def _audit_link(value) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > 2048:
        return ""
    if any(ord(ch) < 33 or ord(ch) == 127 for ch in text):
        return ""
    parts = urllib.parse.urlsplit(text)
    if parts.scheme.lower() not in ("http", "https"):
        return ""
    if not parts.hostname or parts.username is not None or parts.password is not None:
        return ""
    return text


def send_audit_report(to: str, repository: str, report_url: str) -> str:
    """Send the one customer report mail with the report link."""
    link = _audit_link(report_url)
    try:
        clean_repo = _clean_request_text(
            repository, limits.REQUEST_REPOSITORY_MAX_LENGTH, True, False
        )
    except ValueError:
        log_failure("audit report", "bad repository")
        return "failed"
    if not link:
        log_failure("audit report", "bad report link")
        return "failed"
    safe_repo = html_lib.escape(clean_repo, quote=True)
    safe_link = html_lib.escape(link, quote=True)
    message = _clean_message(
        {
            "subject": "Your audit report is ready for " + clean_repo[:160],
            "text": (
                "The audit report for %s is ready.\n\n"
                "Report link: %s\n" % (clean_repo, link)
            ),
            "html": (
                "<p>The audit report for %s is ready.</p>"
                '<p><a href="%s">Open the report</a></p>'
                % (safe_repo, safe_link)
            ),
        }
    )
    if message is None:
        log_failure("audit report", "bad message")
        return "failed"
    status, info = _deliver(to, message)
    if status != "sent":
        log_failure("audit report", info.get("error", ""), info.get("status_code"))
    return status


def send_status_link(to: str, repository: str, status_url: str) -> str:
    """Send the one customer mail with the private status page link."""
    link = _audit_link(status_url)
    link_path = urllib.parse.urlsplit(link).path if link else ""
    link_key = link_path[len("/status/") :] if link_path.startswith("/status/") else ""
    if not link_key or "/" in link_key:
        log_failure("status link", "bad status link")
        return "failed"
    try:
        clean_repo = _clean_request_text(
            repository, limits.REQUEST_REPOSITORY_MAX_LENGTH, True, False
        )
    except ValueError:
        log_failure("status link", "bad repository")
        return "failed"
    safe_repo = html_lib.escape(clean_repo, quote=True)
    safe_link = html_lib.escape(link, quote=True)
    message = _clean_message(
        {
            "subject": "Your audit status link for " + clean_repo[:160],
            "text": (
                "Your audit request for %s was accepted.\n\n"
                "Use this private link to see where your audit stands:\n%s\n\n"
                "Keep this link private. Do not share it.\n" % (clean_repo, link)
            ),
            "html": (
                "<p>Your audit request for %s was accepted.</p>"
                "<p>Use this private link to see where your audit stands:</p>"
                '<p><a href="%s">Open your audit status</a></p>'
                "<p>Keep this link private. Do not share it.</p>"
                % (safe_repo, safe_link)
            ),
        }
    )
    if message is None:
        log_failure("status link", "bad message")
        return "failed"
    status, info = _deliver(to, message)
    if status != "sent":
        log_failure("status link", info.get("error", ""), info.get("status_code"))
    return status


def send_audit_failure(repository: str, reason: str, run_url: str = "") -> str:
    """Send one plain failure mail to Jermont with the reason and run link."""
    try:
        clean_repo = _clean_request_text(
            repository, limits.REQUEST_REPOSITORY_MAX_LENGTH, True, False
        )
    except ValueError:
        clean_repo = "a service request"
    clean_reason = " ".join(str(reason or "").split())[:500]
    if not clean_reason:
        clean_reason = "The audit failed."
    link = _audit_link(run_url)
    lines = [
        "The audit for %s failed." % clean_repo,
        "Reason: %s" % clean_reason,
    ]
    lines.append("Run link: %s" % (link or "not available"))
    html_parts = [
        "<p>The audit for %s failed.</p>" % html_lib.escape(clean_repo, quote=True),
        "<p>Reason: %s</p>" % html_lib.escape(clean_reason, quote=True),
    ]
    if link:
        html_parts.append(
            '<p><a href="%s">Open the run</a></p>'
            % html_lib.escape(link, quote=True)
        )
    else:
        html_parts.append("<p>Run link: not available</p>")
    message = _clean_message(
        {
            "subject": "Audit failed for " + clean_repo[:160],
            "text": "\n".join(lines) + "\n",
            "html": "".join(html_parts),
        }
    )
    if message is None:
        log_failure("audit failure", "bad message")
        return "failed"
    status, info = _deliver(request_email(), message)
    if status != "sent":
        log_failure("audit failure", info.get("error", ""), info.get("status_code"))
    return status


def _audit_text(value, fallback: str, limit: int = 500) -> str:
    text = " ".join(str(value or "").split())[:limit]
    if not text or any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return fallback
    return text


def _audit_repository(value) -> str:
    try:
        return _clean_request_text(
            value, limits.REQUEST_REPOSITORY_MAX_LENGTH, True, False
        )
    except ValueError:
        return "a service request"


def send_audit_stuck(
    repository: str, status: str, duration: str, run_url: str = ""
) -> str:
    """Mail Jermont once when one queued or running request is stuck."""
    clean_repo = _audit_repository(repository)
    clean_status = _audit_text(status, "queued", 32).lower()
    clean_duration = _audit_text(duration, "more than 24 hours", 100)
    link = _audit_link(run_url)
    lines = [
        "The audit for %s looks stuck." % clean_repo,
        "Status: %s" % clean_status,
        "No change for: %s" % clean_duration,
        "Run link: %s" % (link or "not available"),
    ]
    html_parts = [
        "<p>The audit for %s looks stuck.</p>"
        % html_lib.escape(clean_repo, quote=True),
        "<p>Status: %s</p>" % html_lib.escape(clean_status, quote=True),
        "<p>No change for: %s</p>" % html_lib.escape(clean_duration, quote=True),
    ]
    if link:
        html_parts.append(
            '<p><a href="%s">Open the run</a></p>'
            % html_lib.escape(link, quote=True)
        )
    else:
        html_parts.append("<p>Run link: not available</p>")
    message = _clean_message(
        {
            "subject": "Audit looks stuck for " + clean_repo[:160],
            "text": "\n".join(lines) + "\n",
            "html": "".join(html_parts),
        }
    )
    if message is None:
        log_failure("audit stuck", "bad message")
        return "failed"
    status_value, info = _deliver(request_email(), message)
    if status_value != "sent":
        log_failure("audit stuck", info.get("error", ""), info.get("status_code"))
    return status_value


def send_audit_stuck_changed(
    repository: str, status: str, run_url: str = ""
) -> str:
    """Mail Jermont one follow-up when a stuck request changes again."""
    clean_repo = _audit_repository(repository)
    clean_status = _audit_text(status, "changed", 32).lower()
    link = _audit_link(run_url)
    lines = [
        "The audit for %s changed after it was stuck." % clean_repo,
        "New status: %s" % clean_status,
        "Run link: %s" % (link or "not available"),
    ]
    html_parts = [
        "<p>The audit for %s changed after it was stuck.</p>"
        % html_lib.escape(clean_repo, quote=True),
        "<p>New status: %s</p>" % html_lib.escape(clean_status, quote=True),
    ]
    if link:
        html_parts.append(
            '<p><a href="%s">Open the run</a></p>'
            % html_lib.escape(link, quote=True)
        )
    else:
        html_parts.append("<p>Run link: not available</p>")
    message = _clean_message(
        {
            "subject": "Audit changed after a stall for " + clean_repo[:160],
            "text": "\n".join(lines) + "\n",
            "html": "".join(html_parts),
        }
    )
    if message is None:
        log_failure("audit changed", "bad message")
        return "failed"
    status_value, info = _deliver(request_email(), message)
    if status_value != "sent":
        log_failure("audit changed", info.get("error", ""), info.get("status_code"))
    return status_value


def send_audit_runner_down(last_error: str, settings: list[str] | None = None) -> str:
    """Mail Jermont one plain outage notice after repeated failed calls."""
    clean_error = _audit_text(last_error, "intake did not answer", 500)
    names = [name for name in (settings or []) if isinstance(name, str) and name]
    setting_text = ", ".join(names) if names else "none"
    lines = [
        "The audit runner looks down.",
        "Last error: %s" % clean_error,
        "Settings that are wrong or missing: %s" % setting_text,
    ]
    html_parts = [
        "<p>The audit runner looks down.</p>",
        "<p>Last error: %s</p>" % html_lib.escape(clean_error, quote=True),
        "<p>Settings that are wrong or missing: %s</p>"
        % html_lib.escape(setting_text, quote=True),
    ]
    message = _clean_message(
        {
            "subject": "The audit runner looks down",
            "text": "\n".join(lines) + "\n",
            "html": "".join(html_parts),
        }
    )
    if message is None:
        log_failure("audit runner down", "bad message")
        return "failed"
    status_value, info = _deliver(request_email(), message)
    if status_value != "sent":
        log_failure(
            "audit runner down", info.get("error", ""), info.get("status_code")
        )
    return status_value


def send_audit_runner_recovered() -> str:
    """Mail Jermont one recovery notice after a poll succeeds again."""
    message = _clean_message(
        {
            "subject": "The audit runner is answering again",
            "text": (
                "The audit runner is answering again.\n\n"
                "The last poll succeeded.\n"
            ),
            "html": "<p>The audit runner is answering again.</p><p>The last poll succeeded.</p>",
        }
    )
    if message is None:
        log_failure("audit runner recovery", "bad message")
        return "failed"
    status_value, info = _deliver(request_email(), message)
    if status_value != "sent":
        log_failure(
            "audit runner recovery", info.get("error", ""), info.get("status_code")
        )
    return status_value


def _provider_message(raw) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", "replace")
    elif isinstance(raw, str):
        text = raw
    else:
        return ""
    text = text.strip()
    if not text:
        return ""
    try:
        data = json.loads(text)
    except Exception:
        return ""
    if isinstance(data, dict):
        for key in ("message", "error", "detail"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return " ".join(value.split())[:240]
            if isinstance(value, dict):
                for sub in ("message", "detail"):
                    sub_value = value.get(sub)
                    if isinstance(sub_value, str) and sub_value.strip():
                        return " ".join(sub_value.split())[:240]
    return ""


def _read_provider_body(handle) -> bytes:
    """Read one provider body with a hard size limit."""
    try:
        raw = handle.read(MAX_PROVIDER_BYTES + 1)
    except TypeError:
        raw = handle.read()
    if not isinstance(raw, (bytes, bytearray)):
        raise MailSendError("mail service gave a bad answer")
    data = bytes(raw)
    if len(data) > MAX_PROVIDER_BYTES:
        raise MailSendError("mail service answer was too large")
    return data


def _send_resend(to: str, message: dict) -> dict:
    payload = {
        "from": sender(),
        "to": [to],
        "subject": message["subject"],
        "text": message["text"],
    }
    if message.get("html"):
        payload["html"] = message["html"]
    body = json.dumps(payload).encode()
    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=body,
        method="POST",
        headers={
            "Authorization": "Bearer " + api_key(),
            "Content-Type": "application/json",
            "User-Agent": "vacua-site-waitlist",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw_status = getattr(response, "status", 200)
            if isinstance(raw_status, bool) or not isinstance(raw_status, int):
                raise MailSendError("mail service gave a bad status", None)
            status = raw_status
            if status != 200:
                raise MailSendError(
                    "mail service answered %s, expected 200" % status, status
                )
            raw = _read_provider_body(response)
    except urllib.error.HTTPError as error:
        code = getattr(error, "code", None)
        if isinstance(code, bool) or not isinstance(code, int):
            code = None
        try:
            raw = _read_provider_body(error)
        except MailSendError as limit_error:
            raise MailSendError(limit_error.message, code) from None
        except Exception:
            raw = b""
        fallback = (
            "mail service answered HTTP %s" % code
            if code is not None
            else "mail service refused the message"
        )
        message_text = _provider_message(raw) or fallback
        raise MailSendError(message_text, code) from None
    except urllib.error.URLError as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, TimeoutError):
            raise MailSendError("mail service timed out", None) from None
        raise MailSendError("mail service did not answer", None) from None
    except MailSendError:
        raise
    except TimeoutError:
        raise MailSendError("mail service timed out", None) from None
    except (OSError, http.client.HTTPException):
        raise MailSendError("mail service did not answer", None) from None
    except Exception:
        raise MailSendError("mail service gave a bad answer", None) from None
    if not raw.strip():
        raise MailSendError("mail service gave an empty answer", status)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise MailSendError("mail service gave a bad answer", status) from None
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        raise MailSendError("mail service gave a bad answer", status) from None
    if not isinstance(data, dict):
        raise MailSendError("mail service gave a bad answer", status)
    raw_id = data.get("id")
    if not isinstance(raw_id, str):
        raise MailSendError("mail service gave a bad answer", status)
    message_id = raw_id.strip()
    if (
        not message_id
        or len(message_id) > MAX_MESSAGE_ID_LENGTH
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in message_id)
    ):
        raise MailSendError("mail service gave a bad answer", status)
    return {"id": message_id, "status_code": status}


def _send_log(to: str, message: dict) -> dict:
    record = {
        "from": sender(),
        "to": to,
        "subject": message["subject"],
        "text": message["text"],
        "html": message.get("html", ""),
    }
    LOG.append(record)
    line = json.dumps(record, ensure_ascii=False)
    path = mail_log_path()
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    else:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
        logger.info("mail: %s", line)
    return {"id": "log-%d" % len(LOG), "status_code": 200}


def _record_value(record, *names, default=None):
    if isinstance(record, dict):
        for name in names:
            if name in record and record.get(name) is not None:
                return record.get(name)
    return default


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if "T" in text:
        return text.split("T", 1)[0]
    return text


from datetime import datetime


def _invoice_number_from(record, kwargs) -> str:
    value = kwargs.get("invoice_number")
    if value is None:
        value = kwargs.get("number")
    if value is None:
        value = kwargs.get("invoice")
    if value is None:
        value = _record_value(record, "invoice_number", "number", "invoice")
    return str(value or "").strip()


def _invoice_email_from(to, record, kwargs) -> str:
    value = to
    if value is None:
        value = kwargs.get("to")
    if value is None:
        value = kwargs.get("email")
    if value is None:
        value = _record_value(record, "email", "customer_email")
    if isinstance(value, str):
        return value.strip()
    return ""


def _invoice_request_id(record, kwargs, number) -> int | None:
    value = kwargs.get("request_id")
    if value is None:
        value = kwargs.get("id")
    if value is None:
        value = _record_value(record, "id", "request_id")
    if value is None and number:
        try:
            found = store.service_request_by_invoice_number(number)
            if isinstance(found, dict):
                value = found.get("id")
        except Exception:
            value = None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _payment_text_lines():
    """Return plain-text payment link lines from the host settings."""
    links = payments.links()
    lines = []
    if links.get("paypal"):
        lines.append("PayPal: %s" % payments.display_link(links["paypal"]))
    if links.get("cashapp"):
        lines.append("Cash App: %s" % payments.display_link(links["cashapp"]))
    if not lines:
        lines.append("Payment links are on your invoice page.")
    return lines


def _due_date_text(date_text, explicit=""):
    """Return one plain due date. Default is seven days after the invoice date."""
    if explicit:
        return str(explicit).strip()
    raw = str(date_text or "").strip()[:10]
    try:
        from datetime import datetime as _dt, timedelta as _td

        due = _dt.strptime(raw, "%Y-%m-%d").date() + _td(days=7)
        return due.isoformat()
    except ValueError:
        return "On receipt"


def send_renewal_reminder(to=None, record=None, **kwargs):
    """Send one renewal reminder mail. Return 'sent', 'skipped' or 'failed'."""
    if isinstance(to, dict) and record is None:
        record = to
        to = None
    email = _invoice_email_from(to, record, kwargs)
    if not email:
        return "skipped"
    number = _invoice_number_from(record, kwargs) or ""
    service = str(kwargs.get("service") or _record_value(record, "service") or "monthly watch").strip()
    amount = str(kwargs.get("amount") or kwargs.get("price") or _record_value(record, "price") or CONTENT["pricing"]["price"].split()[0]).strip()
    date_value = kwargs.get("date") or _record_value(record, "date", "invoiced_at", "created_at")
    due = _due_date_text(_as_text(date_value), kwargs.get("due_date") or _record_value(record, "due_date") or "")
    next_line = str(kwargs.get("next_line") or "Pay before the due date to keep the watch running; the watch stops at the end of the paid month.").strip()
    payment_lines = _payment_text_lines()
    text = (
        "Renewal reminder\n\n"
        "Invoice number: %s\n"
        "Service: %s\n"
        "Amount: %s\n"
        "Due date: %s\n\n"
        "%s\n\n"
        "What happens next: %s\n"
    ) % (number, service, amount, due, "\n".join(payment_lines), next_line)
    html = (
        "<!doctype html>\n<html lang='en'>\n<body>\n"
        "<p>Renewal reminder</p>\n"
        "<p>Invoice number: %s<br>Service: %s<br>Amount: %s<br>Due date: %s</p>\n"
        "<p>%s</p>\n"
        "<p>What happens next: %s</p>\n"
        "</body>\n</html>\n"
    ) % tuple(html_lib.escape(str(v), quote=True) for v in (number, service, amount, due, "<br>".join(payment_lines), next_line))
    message = {"subject": "Renewal reminder %s" % number if number else "Renewal reminder", "text": text, "html": html}
    status, _info = _deliver(email, message)
    return status


def send_invoice(to=None, record=None, **kwargs):
    """Send one invoice mail. Return 'sent', 'skipped' or 'failed'."""
    if isinstance(to, dict) and record is None:
        record = to
        to = None
    if isinstance(record, dict) and to is None:
        to = None
    number = _invoice_number_from(record, kwargs)
    email = _invoice_email_from(to, record, kwargs)
    request_id = _invoice_request_id(record, kwargs, number)
    if number:
        try:
            existing = store.service_request_by_invoice_number(number)
            if isinstance(existing, dict) and request_id is None:
                request_id = existing.get("id")
        except Exception:
            pass
    if request_id is not None:
        try:
            if store.service_request_invoice_mailed_at(request_id) is not None:
                return "skipped"
        except Exception:
            pass
    if not email:
        if request_id is not None:
            try:
                store.set_service_request_invoice_mail_status(
                    request_id, "skipped: no email address"
                )
                store.set_service_request_mail_status(
                    request_id, "skipped: no email address"
                )
            except Exception:
                pass
        return "skipped"
    date_value = kwargs.get("date")
    if date_value is None:
        date_value = _record_value(record, "date", "date_only", "invoiced_at", "created_at")
    date_text = _as_text(date_value)
    service = str(
        kwargs.get("service")
        or _record_value(record, "service")
        or "audit and repair"
    ).strip()
    price = str(
        kwargs.get("price") or _record_value(record, "price") or CONTENT["pricing"]["price"].split()[0]
    ).strip()
    period = str(
        kwargs.get("period") or _record_value(record, "period") or "one month per repository"
    ).strip()
    link = str(
        kwargs.get("link") or _record_value(record, "link") or ""
    ).strip()
    if not link:
        link = "https://vacuainterval.com/invoice/%s" % number
    values = {
        "number": number,
        "invoice_number": number,
        "date": date_text,
        "due_date": _due_date_text(
            date_text, kwargs.get("due_date") or _record_value(record, "due_date") or ""
        ),
        "service": service,
        "price": price,
        "period": period,
        "link": link,
        "next_line": str(
            kwargs.get("next_line")
            or "Reply to this email when paid and the watch starts within one business day."
        ).strip(),
    }
    payment_lines = _payment_text_lines()
    text = (
        "Invoice {number}\n\n"
        "Invoice number: {number}\n"
        "Date: {date}\n"
        "Due date: {due_date}\n"
        "Service: {service}\n"
        "Amount: {price}\n"
        "Period: {period}\n\n"
        "View your invoice: {link}\n\n"
        "{payments}\n\n"
        "What happens next: {next_line}\n"
    ).format(payments="\n".join(payment_lines), **values)
    html = (
        "<!doctype html>\n<html lang='en'>\n<body>\n"
        "<p>Invoice {number}</p>\n"
        "<p>Invoice number: {number}<br>Date: {date}<br>Due date: {due_date}<br>"
        "Service: {service}<br>Amount: {price}<br>Period: {period}</p>\n"
        '<p><a href="{link}">View your invoice</a></p>\n'
        "<p>{payments}</p>\n"
        "<p>What happens next: {next_line}</p>\n"
        "</body>\n</html>\n"
    ).format(
        payments="<br>".join(html_lib.escape(item, quote=True) for item in payment_lines),
        **{k: html_lib.escape(str(v), quote=True) for k, v in values.items()},
    )
    message = {
        "subject": "Invoice %s" % number,
        "text": text,
        "html": html,
    }
    status, info = _deliver(email, message)
    if status == "sent":
        if request_id is not None:
            try:
                store.mark_service_request_invoice_mailed(request_id)
            except Exception:
                pass
    elif status == "failed":
        if request_id is not None:
            try:
                store.set_service_request_invoice_mail_status(request_id, "mail failed")
                store.set_service_request_mail_status(request_id, "mail failed")
            except Exception:
                pass
    return status


send_invoice_mail = send_invoice
send_invoice_email = send_invoice
invoice_mail = send_invoice
invoice_email = send_invoice
send_customer_invoice = send_invoice



def send_fix_log(to: str, number: str, log_text: str, customer_email: str = "", page_url: str = "") -> str:
    """Mail one pasted failing log to the owner with its invoice number."""
    if not isinstance(log_text, str) or not log_text.strip():
        return "failed"
    text = (
        "New broken build log.\n"
        "Invoice: %s\n"
        "Service: One broken build log, $5 one time\n"
        "Customer email: %s\n"
        "Page: %s\n"
        "\n--- pasted log ---\n%s\n"
    ) % (
        str(number or ""),
        customer_email or "not given",
        page_url or "",
        log_text[:18000],
    )
    if len(text) > MAX_TEXT_LENGTH:
        text = text[: MAX_TEXT_LENGTH - 1]
    message = {"subject": "Broken build log %s" % (str(number or "")[:60]), "text": text, "html": ""}
    status, _info = _deliver(to, message)
    return status


def _parse_time(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


from datetime import timezone


def _digest_age_days(record, now) -> int:
    status = str(_record_value(record, "customer_status", "status") or "").strip().lower()
    if status in ("invoiced",):
        base = _record_value(record, "invoiced_at", "created_at")
    else:
        base = _record_value(record, "created_at", "invoiced_at")
    parsed = _parse_time(base)
    if parsed is None:
        return 0
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    delta = now - parsed
    return int(delta.total_seconds() // 86400)


def _is_unpaid_status(status) -> bool:
    return str(status or "").strip().lower() in ("new", "scanned", "invoiced")


def send_owner_digest(records=None, to="powellmonty13@gmail.com", force=False, **kwargs):
    """Send one owner digest email."""
    force = bool(force or kwargs.pop("force_send", False) or kwargs.pop("forced", False))
    if records is None:
        try:
            records = store.service_requests_for_invoice_digest()
        except Exception:
            records = []
    if not isinstance(records, (list, tuple)):
        records = []
    now = store._now()
    if not isinstance(now, datetime):
        now = datetime.now(timezone.utc)
    statuses = ("new", "scanned", "invoiced", "paid", "active", "cancelled")
    groups = {status: [] for status in statuses}
    for record in records:
        status = str(
            _record_value(record, "customer_status", "status") or "new"
        ).strip().lower()
        if status not in groups:
            status = "new"
        groups[status].append(record)
    waiting = sum(len(groups[status]) for status in ("new", "scanned", "invoiced"))
    paid_count = len(groups["paid"])
    lines = ["Owner digest", "", "%d waiting, %d paid" % (waiting, paid_count), ""]
    for status in statuses:
        count = len(groups[status])
        if count == 0:
            lines.append("%s: 0, nothing waiting" % status.capitalize())
        else:
            lines.append("%s: %d" % (status.capitalize(), count))
        for record in groups[status]:
            name = str(_record_value(record, "name", "customer_name", "customer") or "").strip()
            email = str(_record_value(record, "email") or "").strip()
            repository = str(_record_value(record, "repository") or "").strip()
            row = "- %s %s %s" % (name, email, repository)
            if status == "invoiced":
                number = str(_record_value(record, "invoice_number", "number", "invoice") or "").strip()
                amount = str(_record_value(record, "price", "amount") or CONTENT["pricing"]["price"].split()[0]).strip()
                date_text = _as_text(
                    _record_value(record, "date", "date_only", "invoiced_at", "created_at")
                )
                row += " | %s | %s | %s" % (number, amount, date_text)
                mail_status = str(
                    _record_value(record, "invoice_mail_status", "mail_status") or ""
                ).strip().lower()
                if mail_status == "mail failed" or _record_value(record, "invoice_mailed_at") is None and mail_status:
                    row += " | mail failed"
            if _is_unpaid_status(status):
                age = _digest_age_days(record, now)
                if age >= 3:
                    row += " | needs a reminder"
            lines.append(row)
            if str(_record_value(record, "plan") or "").strip().lower() == "hard_problem":
                lines.append(
                    "Hard problem solving request: price to be agreed in writing, numbered invoice before any work starts"
                )
        lines.append("")
    text = "\n".join(lines)
    html = "<pre>" + html_lib.escape(text, quote=True) + "</pre>"
    message = {
        "subject": "Owner digest",
        "text": text,
        "html": html,
    }
    recipient = str(kwargs.get("to") or to or "powellmonty13@gmail.com").strip()
    if not recipient:
        recipient = "powellmonty13@gmail.com"
    digest_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if not force and store.owner_digest_sent_today(digest_hash, now):
        return "skipped"
    status, info = _deliver(recipient, message)
    if status == "sent":
        store.record_owner_digest_sent(digest_hash, now)
    return status


send_digest = send_owner_digest
owner_digest = send_owner_digest
daily_digest = send_owner_digest
send_owner_email_digest = send_owner_digest

SENDERS = {
    "resend": _send_resend,
    "log": _send_log,
}

# S54b aliases.
send_invoice_message = send_invoice
invoice_message = send_invoice
invoice_messages = send_invoice
build_invoice_message = send_invoice
send_invoice_email_to_customer = send_invoice
owner_digest = send_owner_digest
digest = send_owner_digest
daily_digest = send_owner_digest
send_digest = send_owner_digest

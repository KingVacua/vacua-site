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
one, and the reason, with addresses and keys removed.
"""
from __future__ import annotations

import html as html_lib
import json
import logging
import os
import re
import sys
import urllib.error
import urllib.request

from app import limits, store
from app.content import CONTENT

TIMEOUT = 10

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
    return os.environ.get("VACUA_REQUEST_EMAIL", "").strip() or sender()


def mail_log_path() -> str:
    return os.environ.get("VACUA_EMAIL_LOG", "").strip()


def missing_settings() -> list[str]:
    """Names of the mail settings that are missing for the active provider."""
    missing: list[str] = []
    if provider() not in SENDERS:
        missing.append("VACUA_EMAIL_PROVIDER")
    if not sender():
        missing.append("VACUA_EMAIL_SENDER")
    if provider() != "log" and not api_key():
        missing.append("RESEND_API_KEY")
    return missing


def configured() -> bool:
    """True only when a provider, a sender address and its needs are set."""
    return not missing_settings()


def _scrub(text, recipient: str = "") -> str:
    """Remove addresses and keys from one log or error line."""
    value = str(text).strip() or "unknown mail error"
    if recipient:
        value = value.replace(recipient, "[address]")
    value = re.sub(r"[\w.+-]+@[\w.-]+", "[address]", value)
    key = api_key()
    if key:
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


def _reserve(count: int) -> bool:
    """Reserve room under the hourly mail cap. No address in any log line."""
    try:
        return store.claim_mail_slots(
            count, limits.mail_hourly_limit(), limits.MAIL_HOUR_SECONDS
        )
    except Exception:
        logger.warning("mail limit check failed")
        return False


def _deliver(to: str, message: dict, reserved: bool = False) -> tuple[str, dict]:
    """Send one message. Return a status and the provider fields."""
    if not configured():
        return "skipped", {"error": "mail is not configured", "status_code": None}
    if not reserved and not _reserve(1):
        return "limited", {"error": "hourly mail limit reached", "status_code": None}
    name = provider()
    try:
        response = SENDERS[name](to, message)
    except Exception as error:
        if isinstance(error, urllib.error.HTTPError):
            try:
                raw = error.read()
            except Exception:
                raw = b""
            raw_message = _provider_message(raw) or str(error)
            status_code = getattr(error, "code", None)
        else:
            raw_message = (
                getattr(error, "message", None)
                or str(error)
                or error.__class__.__name__
            )
            status_code = getattr(error, "status_code", None)
            if status_code is None:
                status_code = getattr(error, "code", None)
        return "failed", {
            "error": _scrub(raw_message, to),
            "status_code": status_code,
        }
    if not isinstance(response, dict):
        response = {}
    return "sent", {
        "id": str(response.get("id", "") or ""),
        "status_code": response.get("status_code", 200),
        "provider": name,
    }


def send_confirmation(to: str, link: str) -> str:
    """Send one mail with one link. Returns "sent", "skipped" or "failed"."""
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
        "name": name,
        "email": email,
        "repository": repository,
        "note": note,
    }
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

    targets = (
        ("owner", request_email(), messages["owner"]),
        ("visitor", email, messages["visitor"]),
    )
    if configured() and not _reserve(len(targets)):
        return {"owner": "limited", "visitor": "limited"}
    statuses: dict[str, str] = {}
    for kind, to, message in targets:
        status, info = _deliver(to, message, reserved=True)
        statuses[kind] = status
        if status != "sent":
            log_failure(kind, info.get("error", ""), info.get("status_code"))
    return statuses


def _provider_message(raw) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", "replace")
    else:
        text = str(raw)
    text = text.strip()
    if not text:
        return ""
    try:
        data = json.loads(text)
    except Exception:
        return " ".join(text.split())[:240]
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
    return " ".join(text.split())[:240]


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
            status = int(getattr(response, "status", 200) or 200)
            raw = response.read()
    except urllib.error.HTTPError as error:
        try:
            raw = error.read()
        except Exception:
            raw = b""
        message_text = _provider_message(raw) or str(error)
        raise MailSendError(message_text, getattr(error, "code", None)) from None
    except urllib.error.URLError as error:
        raise MailSendError(str(getattr(error, "reason", error)), None) from None
    except TimeoutError:
        raise MailSendError("mail service timed out", None) from None
    if status >= 300:
        message_text = _provider_message(raw) or "mail service answered %s" % status
        raise MailSendError(message_text, status)
    try:
        data = json.loads(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw))
    except Exception:
        data = {}
    message_id = str(data.get("id", "") or "") if isinstance(data, dict) else ""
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


SENDERS = {
    "resend": _send_resend,
    "log": _send_log,
}

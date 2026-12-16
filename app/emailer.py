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
the kind of request mail that failed and the reason, with addresses removed.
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

from app.content import CONTENT

TIMEOUT = 10

SUBJECT = CONTENT["email"]["subject"]
TEXT = CONTENT["email"]["text"]

logger = logging.getLogger(__name__)
LOG: list[dict] = []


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


def configured() -> bool:
    """True only when a provider, a sender address and its needs are set."""
    name = provider()
    if name not in SENDERS or not sender():
        return False
    if name == "log":
        return True
    return bool(api_key())


def _safe_reason(error) -> str:
    text = str(error).strip() or error.__class__.__name__
    text = re.sub(r"[\w.+-]+@[\w.-]+", "[address]", text)
    text = " ".join(text.split())
    return text[:160] or error.__class__.__name__


def log_failure(kind: str, reason) -> None:
    """Log one safe line for a mail that did not go out."""
    logger.warning("request %s mail failed: %s", kind, _safe_reason(reason))


def _deliver(to: str, message: dict) -> tuple[str, str]:
    """Send one message. Return status and a safe reason."""
    if not configured():
        return "skipped", "mail is not configured"
    try:
        SENDERS[provider()](to, message)
    except Exception as error:
        return "failed", _safe_reason(error)
    return "sent", ""


def send_confirmation(to: str, link: str) -> str:
    """Send one mail with one link. Returns "sent", "skipped" or "failed"."""
    message = {
        "subject": SUBJECT,
        "text": TEXT.format(link=link),
        "html": "",
    }
    status, _reason = _deliver(to, message)
    return status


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
    statuses: dict[str, str] = {}
    for kind, to, message in targets:
        status, reason = _deliver(to, message)
        statuses[kind] = status
        if status != "sent":
            log_failure(kind, reason)
    return statuses


def _send_resend(to: str, message: dict) -> None:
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
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        if response.status >= 300:
            raise OSError("the mail service answered %s" % response.status)


def _send_log(to: str, message: dict) -> None:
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


SENDERS = {
    "resend": _send_resend,
    "log": _send_log,
}

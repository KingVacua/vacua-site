"""One small adapter for the confirmation mail, so the provider can be swapped.

Only one provider is wired: Resend, which has a free tier (3,000 mails a month,
100 a day) and needs no card. To swap it, write one function with the same
shape as ``_send_resend``, add it to ``SENDERS`` and set
``VACUA_EMAIL_PROVIDER``. Nothing else in the app changes.

The sender address comes from ``VACUA_EMAIL_SENDER`` and the key from
``RESEND_API_KEY``. When either is missing, ``configured()`` is False and
``send_confirmation`` returns "skipped". Nothing here claims a mail went out:
the caller gets "sent", "skipped" or "failed" and the page says exactly that.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

TIMEOUT = 10

SUBJECT = "Confirm your address for the VacuaInterval list"
TEXT = (
    "Hello,\n\n"
    "Open this link to confirm your address for the VacuaInterval list:\n\n"
    "{link}\n\n"
    "The link works for 48 hours and confirms one address.\n"
    "If you did not ask for it, ignore this mail. Nothing happens.\n"
)


def sender() -> str:
    return os.environ.get("VACUA_EMAIL_SENDER", "").strip()


def api_key() -> str:
    return os.environ.get("RESEND_API_KEY", "").strip()


def provider() -> str:
    return os.environ.get("VACUA_EMAIL_PROVIDER", "resend").strip() or "resend"


def configured() -> bool:
    """True only when a provider, a sender address and a key are all set."""
    return bool(sender()) and bool(api_key()) and provider() in SENDERS


def send_confirmation(to: str, link: str) -> str:
    """Send one mail with one link. Returns "sent", "skipped" or "failed"."""
    if not configured():
        return "skipped"
    try:
        SENDERS[provider()](to, link)
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return "failed"
    return "sent"


def _send_resend(to: str, link: str) -> None:
    body = json.dumps(
        {
            "from": sender(),
            "to": [to],
            "subject": SUBJECT,
            "text": TEXT.format(link=link),
        }
    ).encode()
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


SENDERS = {
    "resend": _send_resend,
}

#!/usr/bin/env python3
"""Send one short test mail through the site mailer.

Usage:
  python scripts/send_test_mail.py your-address@example.com

The command uses the same code path as the site. It prints plain lines with
whether the provider accepted the message, the message id and the status code.
It never prints or logs the address, a key or a database path. It does not
retry.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from app import emailer
from launch_files import BadArguments, PlainArgumentParser

EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
KEY_RE = re.compile(r"^re_[A-Za-z0-9_-]+$")
PLACEHOLDER_RE = re.compile(
    r"(?i)(replace[_-]?me|change[_-]?me|placeholder|your[_-])"
)
MAX_EMAIL_LENGTH = 254
MAX_KEY_LENGTH = 512


def _valid_email(value) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if (
        not text
        or len(text) > MAX_EMAIL_LENGTH
        or any(ord(ch) <= 32 or ord(ch) == 127 for ch in text)
        or ".." in text
        or text.startswith(".")
        or "@." in text
    ):
        return False
    return bool(EMAIL_RE.fullmatch(text))


def _valid_key(value) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or len(text) > MAX_KEY_LENGTH:
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return False
    if PLACEHOLDER_RE.search(text):
        return False
    return bool(KEY_RE.fullmatch(text))


def _valid_message_id(value) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or len(text) > emailer.MAX_MESSAGE_ID_LENGTH:
        return False
    return not any(ord(ch) < 32 or ord(ch) == 127 for ch in text)


def format_result(result: dict, recipient: str = "") -> list[str]:
    if not isinstance(result, dict):
        return [
            "Accepted: no",
            "Message: mail test gave a bad result",
            "Status code: none",
        ]
    raw_code = result.get("status_code")
    status_code = (
        str(raw_code)
        if isinstance(raw_code, int) and not isinstance(raw_code, bool)
        else "none"
    )
    if result.get("status") == "sent":
        message_id = result.get("id")
        if not _valid_message_id(message_id):
            return [
                "Accepted: no",
                "Message: mail test gave a bad result",
                "Status code: " + status_code,
            ]
        safe_id = emailer._scrub(message_id, recipient)
        return [
            "Accepted: yes",
            "Message id: " + safe_id,
            "Status code: " + status_code,
        ]
    raw_reason = result.get("error")
    if not isinstance(raw_reason, str) or not raw_reason.strip():
        raw_reason = "mail was not accepted"
    reason = emailer._scrub(raw_reason, recipient)
    return [
        "Accepted: no",
        "Message: " + reason,
        "Status code: " + status_code,
    ]


def _missing_line(missing: list[str]) -> str:
    names = [name for name in missing if isinstance(name, str) and name.strip()]
    if len(names) == 1:
        return "Error: missing setting: " + names[0]
    return "Error: missing settings: " + ", ".join(names)


def main(argv: list[str] | None = None, out=print) -> int:
    parser = PlainArgumentParser(
        description="Send one short test mail through the site mailer."
    )
    parser.add_argument(
        "address",
        help="address to send the test mail to",
    )
    try:
        args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except BadArguments:
        out("Error: bad arguments.")
        return 1

    address = args.address.strip() if isinstance(args.address, str) else ""
    if not _valid_email(address):
        out("Error: recipient address is not valid.")
        return 1

    try:
        provider = emailer.provider()
        raw_provider = os.environ.get("VACUA_EMAIL_PROVIDER", "")
        missing = emailer.missing_settings()
        sender = emailer.sender()
        key = emailer.api_key()
    except Exception:
        out("Error: mail settings could not be read.")
        return 1

    if not isinstance(raw_provider, str) or raw_provider not in ("", "resend"):
        out("Error: VACUA_EMAIL_PROVIDER is not valid for a test mail.")
        return 1
    if not isinstance(provider, str) or provider != "resend":
        out("Error: VACUA_EMAIL_PROVIDER is not valid for a test mail.")
        return 1
    if missing:
        out(_missing_line(missing))
        return 1
    if not _valid_email(sender):
        out("Error: VACUA_EMAIL_SENDER is not valid.")
        return 1
    if not _valid_key(key):
        out("Error: RESEND_API_KEY is not valid.")
        return 1

    try:
        result = emailer.send_test_mail(address)
    except Exception:
        out("Error: mail test failed.")
        return 1
    if not isinstance(result, dict):
        out("Error: mail test gave a bad result.")
        return 1
    status = result.get("status")
    if status not in ("sent", "failed", "skipped", "limited"):
        out("Error: mail test gave a bad result.")
        return 1
    if status == "sent" and not _valid_message_id(result.get("id")):
        out("Error: mail test gave a bad result.")
        return 1

    for line in format_result(result, recipient=address):
        out(line)
    return 0 if status == "sent" else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Send one short test mail through the site mailer.

Usage:
  python scripts/send_test_mail.py your-address@example.com

The command uses the same code path as the site. It prints plain lines with
whether the provider accepted the message, the message id and the status code.
It never prints or logs the address or the key. It does not retry.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import emailer


def format_result(result: dict) -> list[str]:
    if result.get("status") == "sent":
        message_id = result.get("id") or "none"
        status_code = result.get("status_code")
        return [
            "Accepted: yes",
            "Message id: " + str(message_id),
            "Status code: " + str(status_code if status_code is not None else "none"),
        ]
    reason = result.get("error") or "mail was not accepted"
    status_code = result.get("status_code")
    return [
        "Accepted: no",
        "Message: " + str(reason),
        "Status code: " + str(status_code if status_code is not None else "none"),
    ]


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or not args[0].strip():
        print("Usage: python scripts/send_test_mail.py ADDRESS")
        return 2
    address = args[0].strip()
    missing = emailer.missing_settings()
    if missing:
        print("Missing setting: " + missing[0])
        return 1
    result = emailer.send_test_mail(address)
    for line in format_result(result):
        print(line)
    return 0 if result.get("status") == "sent" else 1


if __name__ == "__main__":
    raise SystemExit(main())

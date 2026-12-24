#!/usr/bin/env python3
"""Send the daily owner digest by hand or from a scheduler."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from app import emailer, store


def run(out=print) -> int:
    if not store.enabled():
        out("Owner digest is not set up yet.")
        return 0
    missing = emailer.missing_settings()
    if missing:
        out("Owner digest is not set up yet.")
        return 0
    try:
        records = store.service_requests_for_invoice_digest()
    except Exception as error:
        reason = getattr(error, "message", None) or str(error) or error.__class__.__name__
        out(emailer._scrub(reason))
        return 0
    try:
        status = emailer.send_owner_digest(records=records)
    except Exception:
        out("Owner digest was not sent.")
        return 1
    out("Owner digest: %s." % status)
    return 0 if status in ("sent", "skipped") else 1


def main(argv=None, out=print) -> int:
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())

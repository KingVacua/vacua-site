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


def _record_value(record, *keys):
    for key in keys:
        if isinstance(record, dict):
            if key in record and record.get(key) is not None:
                return record.get(key)
        else:
            value = getattr(record, key, None)
            if value is not None:
                return value
    return None


def run(out=print, force=False) -> int:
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
    one_time_records = [
        record for record in records
        if str(_record_value(record, "plan")).strip().lower() == "one_time"
    ]
    one_time_unpaid = [
        record for record in one_time_records
        if str(_record_value(record, "customer_status", "status") or "").strip().lower()
        in ("new", "scanned", "invoiced")
    ]
    out(
        "One-time reports: %d request(s), %d unpaid invoice(s)."
        % (len(one_time_records), len(one_time_unpaid))
    )
    pack_records = [
        record for record in records
        if str(_record_value(record, "plan")).strip().lower() == "pack"
    ]
    pack_unpaid = [
        record for record in pack_records
        if str(_record_value(record, "customer_status", "status") or "").strip().lower()
        in ("new", "scanned", "invoiced")
    ]
    out(
        "Pack requests: %d request(s), %d unpaid invoice(s)."
        % (len(pack_records), len(pack_unpaid))
    )
    hard_problem_records = [
        record for record in records
        if str(_record_value(record, "plan")).strip().lower() == "hard_problem"
    ]
    hard_problem_unpaid = [
        record for record in hard_problem_records
        if str(_record_value(record, "customer_status", "status") or "").strip().lower()
        in ("new", "scanned", "invoiced")
    ]
    out(
        "Hard problem requests: %d request(s), %d unpaid invoice(s)."
        % (len(hard_problem_records), len(hard_problem_unpaid))
    )
    try:
        status = emailer.send_owner_digest(records=records, force=force)
    except Exception:
        out("Owner digest was not sent.")
        return 1
    out("Owner digest: %s." % status)
    return 0 if status in ("sent", "skipped") else 1


def main(argv=None, out=print) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    force = False
    for arg in args:
        if arg == "--force":
            force = True
        else:
            out("Usage: owner_digest.py [--force]")
            return 2
    return run(out=out, force=force)


if __name__ == "__main__":
    raise SystemExit(main())

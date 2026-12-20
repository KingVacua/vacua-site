#!/usr/bin/env python3
"""Poll saved audit runs every 15 minutes.

Reads queued and running request rows, asks the configured audit intake for
the current status, saves changes and sends each customer report mail or owner
failure mail at most once. Every network call has a short timeout and one
retry, with no retry on a 4xx response.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import audit, emailer, store


def _finish_ready(row: dict, report_url: str, sent: list[int], out) -> None:
    if not report_url or row.get("audit_report_mailed_at"):
        return
    status = emailer.send_audit_report(
        row["email"], row["repository"], report_url
    )
    if status == "sent":
        try:
            if store.mark_service_request_audit_report_mailed(row["id"]):
                sent.append(row["id"])
        except Exception:
            pass
    else:
        out("Audit report mail was not sent for request %s." % row["id"])


def _finish_failed(row: dict, sent: list[int], out) -> None:
    if row.get("audit_failure_notified_at"):
        return
    status = emailer.send_audit_failure(
        row["repository"], row.get("audit_reason", ""), row.get("audit_run_url", "")
    )
    if status == "sent":
        try:
            if store.mark_service_request_audit_failure_notified(row["id"]):
                sent.append(row["id"])
        except Exception:
            pass
    else:
        out("Audit failure mail was not sent for request %s." % row["id"])


def run(out=print) -> int:
    if not audit.configured():
        out("Audit polling is off: the audit runner is not set up yet.")
        return 0
    try:
        rows = store.service_requests_needing_audit_poll()
    except Exception:
        out("Error: the audit queue could not be read.")
        return 1
    checked = 0
    report_mails: list[int] = []
    failure_mails: list[int] = []
    for row in rows:
        current = row.get("audit_status", "")
        if current in ("queued", "running"):
            checked += 1
            ok, status, run_url, report_url, reason, transient = audit.fetch_status(
                row["id"], row["repository"]
            )
            if not ok:
                if transient:
                    continue
                status, reason = "failed", reason
                report_url = ""
            try:
                store.set_service_request_audit_outcome(
                    row["id"],
                    status,
                    run_url=run_url,
                    report_url=report_url,
                    reason=reason,
                )
            except Exception:
                out("Audit status could not be saved for request %s." % row["id"])
                continue
            row = dict(row)
            row["audit_status"] = status
            if run_url:
                row["audit_run_url"] = run_url
            if report_url:
                row["audit_report_url"] = report_url
            if reason:
                row["audit_reason"] = reason
        if row.get("audit_status") == "ready":
            _finish_ready(
                row, row.get("audit_report_url", ""), report_mails, out
            )
        elif row.get("audit_status") == "failed":
            _finish_failed(row, failure_mails, out)
    out(
        "Audit poll finished: %d checked, %d report mails sent, %d failures mailed."
        % (checked, len(report_mails), len(failure_mails))
    )
    return 0


def main() -> int:
    return run()


if __name__ == "__main__":
    raise SystemExit(main())

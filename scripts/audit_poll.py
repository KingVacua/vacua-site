#!/usr/bin/env python3
"""Poll saved audit runs every 15 minutes.

Reads queued and running request rows, asks the configured audit intake for
the current status, saves changes and sends each customer report mail or owner
notice at most once. It also watches stalls after 24 hours and repeated calls
that fail three times in a row. Every network call has a short timeout and one
retry, with no retry on a 4xx response.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import audit, audit_health, emailer, store

STUCK_AFTER = timedelta(hours=24)


def _parse_time(value) -> datetime | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        if not isinstance(parsed, datetime):
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _duration_text(delta: timedelta) -> str:
    total_hours = max(1, int(delta.total_seconds() // 3600))
    days, hours = divmod(total_hours, 24)
    parts = []
    if days:
        parts.append("%d day%s" % (days, "" if days == 1 else "s"))
    if hours or not parts:
        parts.append("%d hour%s" % (hours, "" if hours == 1 else "s"))
    human = " ".join(parts)
    if days:
        return "%d hours (%s)" % (total_hours, human)
    return human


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


def _finish_stuck(
    row: dict, duration: str, sent: list[int], out
) -> None:
    if row.get("audit_stuck_notified_at"):
        return
    status = emailer.send_audit_stuck(
        row["repository"],
        row.get("audit_status", ""),
        duration,
        row.get("audit_run_url", ""),
    )
    if status == "sent":
        try:
            if store.mark_service_request_audit_stuck_notified(row["id"]):
                row["audit_stuck_notified_at"] = True
                sent.append(row["id"])
        except Exception:
            pass
    else:
        out("Audit stuck mail was not sent for request %s." % row["id"])


def _finish_stuck_changed(row: dict, sent: list[int], out) -> None:
    status = emailer.send_audit_stuck_changed(
        row["repository"],
        row.get("audit_status", ""),
        row.get("audit_run_url", ""),
    )
    if status == "sent":
        try:
            if store.clear_service_request_audit_stuck_change(row["id"]):
                row["audit_stuck_notified_at"] = None
                sent.append(row["id"])
        except Exception:
            pass
    else:
        out("Audit changed mail was not sent for request %s." % row["id"])


def run(out=print) -> int:
    configured = audit.configured()
    if not configured:
        out("Audit polling is off: the audit runner is not set up yet.")
    try:
        rows = store.service_requests_needing_audit_poll()
    except Exception:
        out("Error: the audit queue could not be read.")
        return 1
    if not rows and not configured:
        return 0
    checked = 0
    failed_calls = 0
    last_error = ""
    report_mails: list[int] = []
    failure_mails: list[int] = []
    stuck_mails: list[int] = []
    changed_mails: list[int] = []
    now = store._now()
    for original in rows:
        row = dict(original)
        if row.get("audit_status") in ("queued", "running"):
            checked += 1
            ok, status, run_url, report_url, reason, transient = audit.fetch_status(
                row["id"], row["repository"]
            )
            if not ok:
                failed_calls += 1
                last_error = reason or "intake did not answer"
                if transient:
                    pass
                else:
                    try:
                        changed = store.set_service_request_audit_outcome(
                            row["id"],
                            "failed",
                            run_url=run_url,
                            report_url="",
                            reason=reason,
                        )
                    except Exception:
                        out(
                            "Audit status could not be saved for request %s."
                            % row["id"]
                        )
                        continue
                    if changed:
                        row["audit_status"] = "failed"
                        if run_url:
                            row["audit_run_url"] = run_url
                        row["audit_report_url"] = ""
                        row["audit_reason"] = reason
                        row["audit_updated_at"] = now
                        row["audit_stuck_at"] = None
            else:
                try:
                    changed = store.set_service_request_audit_outcome(
                        row["id"],
                        status,
                        run_url=run_url,
                        report_url=report_url,
                        reason=reason,
                    )
                except Exception:
                    out(
                        "Audit status could not be saved for request %s."
                        % row["id"]
                    )
                    continue
                if changed:
                    row["audit_status"] = status
                    if run_url:
                        row["audit_run_url"] = run_url
                    if report_url:
                        row["audit_report_url"] = report_url
                    row["audit_reason"] = reason if status == "failed" else ""
                    row["audit_updated_at"] = now
                    row["audit_stuck_at"] = None

        if row.get("audit_status") in ("queued", "running"):
            changed_time = _parse_time(row.get("audit_updated_at")) or _parse_time(
                row.get("created_at")
            )
            if not row.get("audit_stuck_at") and changed_time is not None:
                if now - changed_time > STUCK_AFTER:
                    try:
                        marked = store.mark_service_request_audit_stuck(row["id"])
                    except Exception:
                        marked = False
                        out(
                            "Audit stuck state could not be saved for request %s."
                            % row["id"]
                        )
                    if marked:
                        row["audit_stuck_at"] = now
            if row.get("audit_stuck_at"):
                if changed_time is None:
                    changed_time = now - STUCK_AFTER
                duration = _duration_text(now - changed_time)
                _finish_stuck(row, duration, stuck_mails, out)

        if not row.get("audit_stuck_at") and row.get("audit_stuck_notified_at"):
            _finish_stuck_changed(row, changed_mails, out)

        if row.get("audit_status") == "ready":
            _finish_ready(
                row, row.get("audit_report_url", ""), report_mails, out
            )
        elif row.get("audit_status") == "failed":
            _finish_failed(row, failure_mails, out)

    if checked:
        if failed_calls:
            health = audit_health.record_failure(last_error)
        else:
            health = audit_health.record_success()
        if health == "outage_not_sent":
            out("Audit runner outage mail was not sent.")
        elif health == "recovery_not_sent":
            out("Audit runner recovery mail was not sent.")

    out(
        "Audit poll finished: %d checked, %d report mails sent, %d failures mailed."
        % (checked, len(report_mails), len(failure_mails))
    )
    return 0


def main() -> int:
    return run()


if __name__ == "__main__":
    raise SystemExit(main())

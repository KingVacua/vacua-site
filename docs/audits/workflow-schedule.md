# Workflow schedule clash

The canonical workflow checker in `KingVacua/pre-push-audit` failed rule P17
on this repository. P17 says no two scheduled workflows in one repo may start
at the same minute. The failed run is
<https://github.com/KingVacua/pre-push-audit/actions/runs/50629485390>.

## Cause

`.github/workflows/audit-poll.yml` and `.github/workflows/live-watch.yml` both
used `*/15 * * * *`. Both started at the same four minutes of every hour. The
checker was right, and the site schedule was the thing to change.

## Fix

`audit-poll.yml` now uses `8,23,38,53 * * * *` (it started on `7,22,37,52`,
then moved one minute when the daily `launch-readiness.yml` took 15:37 UTC). It
still runs every 15 minutes, and none of its start minutes matches
`live-watch.yml` (`*/15 * * * *`) or `launch-readiness.yml` (`37 15 * * *`).

## Guard test

`tests/test_live_watch.py::test_scheduled_workflows_do_not_share_a_start_minute`
reads every file in `.github/workflows`, expands each cron minute and hour,
and fails when two scheduled workflows share a minute/hour pair. The test
failed on the old schedule and passed after the poll schedule moved.

## Prevention rule

A new scheduled workflow must land on a minute no other workflow in this
repository uses. Read every workflow file in `.github/workflows` before you
pick a cron minute. Do not weaken P17 or change the checker in
`KingVacua/pre-push-audit`; change the site schedule when a clash appears.

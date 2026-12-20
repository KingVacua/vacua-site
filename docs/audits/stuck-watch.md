# Stuck watch and runner health

This document fixes the stuck watch, runner outage mail, owner summary line and
failed-start retry rules. The tests are in `tests/test_stuck_watch.py`. They use
a local fake intake server only. No real intake endpoint is called and no real
token is set.

## Stuck watch

`.github/workflows/audit-poll.yml` runs `scripts/audit_poll.py` every 15 minutes
and by hand. A request in `queued` or `running` is marked stuck when its
`audit_updated_at` (or `created_at` when there is no update time) is more than
24 hours old. The row keeps its status and gets `audit_stuck_at`.

- Jermont gets one stuck mail per stuck period at `VACUA_REQUEST_EMAIL`
  (falling back to `VACUA_EMAIL_SENDER`). It names the repository, the status,
  how long the row has not changed, and the run link when one exists.
- Later polls while the row is still stuck do not send the mail again.
  `audit_stuck_notified_at` records the one mail for that period.
- When the row changes again, Jermont gets one follow-up mail with the new
  status and run link. The follow-up clears `audit_stuck_at` and
  `audit_stuck_notified_at`, so the watch is re-armed for a later quiet period.
- If the row changes before the stuck mail went out, no follow-up mail is sent.
- A mail that the mail service refuses is not recorded as sent. The next poll
  tries that same mail again. No mail is ever sent per poll once it succeeds.

## Runner health

The audit runner health state is one row in `audit_runner_state`. A poll with
at least one failed start or status call adds one failure, using the last plain
error. A poll where every call succeeds resets the count.

- Three failed calls in a row mark one outage. Jermont gets one mail that says
  the audit runner looks down, with the last plain error and the names of the
  audit settings that are wrong or missing (`VACUA_INTAKE_URL`,
  `VACUA_INTAKE_TOKEN`). When all settings are valid the mail says `none`.
- More failed polls during that outage do not send another mail. One mail is
  sent per outage.
- The first poll that succeeds after a mailed outage sends one recovery mail
  and clears the outage mark. Later good polls stay quiet.
- A later three-failure streak is a new outage and can mail once again.
- If mail is down, the outage or recovery mark stays pending and the next
  poll tries the same mail again.

## Owner summary line

The private `/owner` page shows one line at the top of the service requests
list:

`Requests summary: N not started, N queued or running, N stuck, N reports ready.`

The counts cover every stored request, not only the newest 100 shown in the
list. `queued or running` counts both statuses. `stuck` counts rows with an
active `audit_stuck_at` mark, including rows that are also queued or running.
`reports ready` counts rows in `ready`.

## Failed start retry

The owner form `POST /owner/requests/{id}/start-audit` accepts a row in
`not_started` or a row in `failed` that has no `audit_started_at` and no run
link. A failed
start keeps its plain reason in `audit_reason`, and the owner page shows
**Try again** in place of **Start audit**. The claim is atomic, so only one
click can queue the retry.

A row that already had a successful start call has `audit_started_at` set.
Its retry button is not shown, and a direct retry post returns 404. A started
request never starts twice. A failed retry clears the old reason and failure
mail mark before the new start call.

## Stored fields

`service_requests` gains:

| Column | Meaning |
| --- | --- |
| `audit_started_at` | Time the start call first succeeded; null until then. |
| `audit_stuck_at` | Time the current quiet period was marked stuck; cleared on a change. |
| `audit_stuck_notified_at` | Time the stuck mail went out; cleared with the follow-up mail. |

`audit_runner_state` has `id`, `failure_count`, `outage_mailed_at`,
`last_error` and `updated_at`. It is included in the normal JSON backup and
restore.

## Limits and public pages

No public page, public copy, canon text, price or workflow changes. All mail
goes to Jermont only. The runner token never appears in the state row, logs or
mail. Every mail path handles a down mail service with a plain failure and no
traceback.

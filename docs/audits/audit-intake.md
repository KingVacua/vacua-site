# Audit intake

This document fixes the contract between `KingVacua/vacua-site` and the audit
intake in `KingVacua/pre-push-audit`. Both repositories must follow these
names, fields and answers so the chain cannot drift.

The tests are in `tests/test_audit_intake.py`. They use a local fake intake
server only. No real intake endpoint is called and no real token is set.

## Settings Jermont sets

Set both values in Render for the live web service, and in GitHub Actions
repository secrets for the every-15-minute polling workflow.

| Setting | Where | What it is |
| --- | --- | --- |
| `VACUA_INTAKE_URL` | Render environment and GitHub Actions secret | Full http or https address of the audit intake endpoint, for example `https://intake.example.com/audit`. It must have a host, no user name, no password, no query and no fragment. |
| `VACUA_INTAKE_TOKEN` | Render environment and GitHub Actions secret | Bearer token the audit intake expects. Keep it secret. The same setting also turns on the existing service request GitHub dispatch. |

The polling workflow `.github/workflows/audit-poll.yml` also needs these
GitHub Actions secrets: `DATABASE_URL`, `VACUA_EMAIL_SENDER`,
`RESEND_API_KEY`, and `VACUA_REQUEST_EMAIL`.

Both settings are optional in `render.yaml`. The app starts and public pages
work when they are empty. The owner page action then says plainly
`The audit runner is not set up yet` and changes nothing. No request is sent
anywhere unless both values are set and valid.

## Authentication and safety

Every request uses the same endpoint address in `VACUA_INTAKE_URL`:

- `Authorization: Bearer <VACUA_INTAKE_TOKEN>`
- `Accept: application/json`
- `User-Agent: vacua-site-audit`
- `Content-Type: application/json` on `POST` only.

The token never appears in the URL, request body, log line, stored row or
mail. Every call has a 3 second timeout and at most one retry. Network errors,
5xx answers and bad answers are retried once. A 4xx answer is never retried.
Request bodies are read up to 64 KiB. Stored links and reasons are validated
and capped before they are saved or mailed.

## Start call: `POST VACUA_INTAKE_URL`

The owner page form `POST /owner/requests/{id}/start-audit` first marks the
row `queued` at the time of the click, then calls the intake in a background
thread. The owner page and redirect never wait for the intake. If the request
was already started, the action returns 404 and makes no second call.

The JSON request body is:

```json
{
  "request_id": 12,
  "repository": "https://github.com/example-org/sample-app",
  "contact": {
    "name": "Sam Reader",
    "email": "sam@example.com"
  }
}
```

`request_id` is the stored site request number as a positive integer. The
intake must use it as the idempotency key: a repeated start for the same
`request_id` must return the same run and must not start a second audit.

The intake returns HTTP 2xx with JSON:

```json
{
  "status": "queued",
  "run_url": "https://github.com/KingVacua/pre-push-audit/actions/runs/123"
}
```

Allowed start statuses are `queued`, `running`, `ready` and `failed`.
`run_url` may be empty when no run page exists yet. When present it must be a
plain http or https link. If the start call fails, the row is saved as
`failed` with a plain reason and the polling job mails Jermont once.

## Status call: `GET VACUA_INTAKE_URL`

The polling job adds these query parameters to the same endpoint address:

```text
GET VACUA_INTAKE_URL?request_id=12&repository=https%3A%2F%2Fgithub.com%2Fexample-org%2Fsample-app
```

The answer is HTTP 2xx with JSON:

```json
{
  "status": "ready",
  "run_url": "https://github.com/KingVacua/pre-push-audit/actions/runs/123",
  "report_url": "https://example.com/reports/12",
  "reason": ""
}
```

Fields:

| Field | Rule |
| --- | --- |
| `status` | Required. One of `queued`, `running`, `ready`, `failed`. |
| `run_url` | Optional plain http or https link. An invalid value is treated as a bad answer. |
| `report_url` | Required when `status` is `ready`, plain http or https link. Empty otherwise. |
| `reason` | Required when `status` is `failed` so Jermont gets a plain reason. Ignored for other statuses. Capped at 500 characters. |

A 4xx status answer marks the row `failed` with `intake answered HTTP <code>`
and is not retried. A 5xx or network failure is retried once; after the second
failure the row stays in its current status for the next 15 minute poll, so a
short outage does not fail a healthy audit.

## Stored request row

`service_requests` has these audit fields:

| Column | Meaning |
| --- | --- |
| `audit_status` | `not_started`, `queued`, `running`, `ready` or `failed`. |
| `audit_updated_at` | Time of the last status or link change. |
| `audit_run_url` | Run link when the intake supplied one. |
| `audit_report_url` | Report link saved from the ready answer. |
| `audit_reason` | Plain failure reason when the audit failed. |
| `audit_report_mailed_at` | Time the customer report mail went out; null until then. |
| `audit_failure_notified_at` | Time the owner failure mail went out; null until then. |
| `audit_started_at` | Time the start call first succeeded; null until then. |
| `audit_stuck_at` | Time the current quiet period was marked stuck; cleared on a change. |
| `audit_stuck_notified_at` | Time the stuck mail went out; cleared with the follow-up mail. |

The owner page shows one short status word: `Not started`, `Queued`,
`Running`, `Ready` or `Failed`. It also shows the time of the last change and
the run link when present. The `Start audit` form is shown for rows in
`not_started`. A failed start keeps its reason and shows **Try again**; a row
that already had a successful start never starts twice. The stuck watch,
runner health and retry rules are in
[docs/audits/stuck-watch.md](stuck-watch.md).

## Polling and one-mail rules

`.github/workflows/audit-poll.yml` runs every 15 minutes at minutes 8, 23, 38
and 53 and by hand. That keeps it off the `live-watch.yml` start minutes; see
[docs/audits/workflow-schedule.md](workflow-schedule.md). It pulls queued and
running rows, updates them, and handles mail:

- A `ready` row mails the customer `report_url` once. `audit_report_mailed_at`
  is saved only after the mail goes out, and later polls skip rows that have
  that time, so a second run never sends a second copy.
- A `failed` row mails Jermont at `VACUA_REQUEST_EMAIL` (falling back to
  `VACUA_EMAIL_SENDER`) with the repository, plain reason and run link.
  `audit_failure_notified_at` stops repeat failure mails.
- If mail is not configured or the hourly mail cap is reached, the time stays
  empty and the next poll tries again.

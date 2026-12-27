# Retention and erasure

`scripts/retention.py` ages out old store rows and erases one customer on
request. The age-out numbers are in `spec/retention_rules.json`, so Jermont can
change a number without changing code.

The script has two store modes and one erase mode:

- `python scripts/retention.py --rehearsal` works on a temporary copy of the
  store, or on sample rows when no SQLite store is set, and prints what it
  would do. It never changes the real store and needs no backup or secret.
- `python scripts/retention.py --live` acts on the real store named by
  `DATABASE_URL`. It changes the store only when a valid backup exists for
  today. The backup can be a local JSON file or the encrypted `store-backup-...`
  artifact; the artifact is unlocked in memory with `VACUA_BACKUP_KEY` and the
  key is never printed.
- `python scripts/retention.py --erase <email or request id>` removes one
  customer's rows from every table that holds them and keeps one anonymous
  tombstone row. It also needs a valid backup for today.

Both store modes print one short summary line with the rows examined, rows
removed or cleared per table, rows kept and the oldest row still kept. No
secret, token, password, connection string or customer email is printed, so
the summary and the issue text are safe to paste into an issue.

## Rules

`spec/retention_rules.json` names every rule and the one table it touches.
Each rule has `name`, `table`, `age_days`, `time_column` and `action`. A row
fires at its boundary when its age is exactly `age_days` days or more, and not
one day earlier.

| Rule | Table | Age | Action |
| --- | --- | --- | --- |
| old requests are closed and stripped | `service_requests` | 400 days | Set `handled_at` when empty, and replace email, name, repository, notes, address, audit links and reason with empty or placeholder values. Revoke the status key hash. |
| old signup attempt rows are removed | `signup_attempts` | 200 days | Delete the row. |
| old request attempt rows are removed | `request_attempts` | 200 days | Delete the row. |
| old address attempt rows are removed | `address_attempts` | 200 days | Delete the row. |
| old confirmation mail rows are removed | `confirmation_mails` | 200 days | Delete the row. |
| old request mail rows are removed | `request_mails` | 200 days | Delete the row. |
| old form refusal rows are removed | `form_refusals` | 200 days | Delete the row. |
| old mail send rows are removed | `mail_sends` | 200 days | Delete the row. |
| old audit runner state is removed | `audit_runner_state` | 200 days | Delete the row. |
| removed signups keep only a count | `waitlist` | marked removed | Delete rows whose `mail_status` is `removed` and add their number to one anonymous count in `retention_counts`. |

The audit and status bookkeeping rows are the signup attempts, request
attempts, address attempts, confirmation mails, request mails, form refusals,
mail sends and audit runner state rows. All of them are removed after 200 days.
The anonymous removed-signup count table has only the rule name, a whole count
and a time, with no email or other customer field.

Example summary line:

`Summary: examined 19 rows; service_requests 1 cleared; signup_attempts 1 removed; request_attempts 1 removed; address_attempts 1 removed; confirmation_mails 1 removed; request_mails 1 removed; form_refusals 1 removed; mail_sends 1 removed; audit_runner_state 1 removed; waitlist 1 removed; kept 10 rows; oldest kept 2025-08-07T19:59:27Z.`

## Backup gate

Before `--live` or `--erase` changes the real store, it checks for a valid
backup whose UTC date is today. It looks in `RETENTION_BACKUP_DIR`,
`STORE_INTEGRITY_BACKUP_DIR` or `BACKUP_DIR`, or in a folder passed with
`--backup-dir`. When no folder is set, it checks the newest GitHub
`store-backup-*` artifact with the built-in token. The backup must pass the
normal backup format and checksum checks. Backups are read only and are never
edited. If no backup is found or the backup is not valid, the script refuses
with `Refused: no backup exists for today.` and changes nothing.

## Erase

`--erase <email or request id>` finds the customer by normalized email, or by
one `service_requests.id`, and deletes matching rows from `waitlist`,
`leave_tokens`, `service_requests`, `confirmation_mails`, `request_mails`,
`signup_attempts` and `request_attempts`. It prints each table it touched:

```text
Erased 1 customer: 8 rows removed from 7 tables; tombstone kept.
waitlist: 1 removed
leave_tokens: 1 removed
service_requests: 2 removed
confirmation_mails: 1 removed
request_mails: 1 removed
signup_attempts: 1 removed
request_attempts: 1 removed
retention_tombstones: 1 kept
```

It keeps one anonymous tombstone row in `retention_tombstones` with a SHA-256
target hash, the erase time, the total row count and per-table counts. A
repeat request for the same target finds the tombstone and prints the same
answer without changing rows. The tombstone has no customer email or free
text.

The script refuses with one plain line and changes nothing when:

- the target is ambiguous (matches more than one customer name):
  `Refused: the target matches more than one customer.`
- no customer matches: `Refused: no customer matches that target.`
- the store is missing: `Refused: the store is missing.`
- the store file is a symlink: `Refused: the store file is a symlink.`
- today's backup is missing: `Refused: no backup exists for today.`
- a backup path is a symlink or outside its folder:
  `Refused: backup file is a symlink or sits outside the folder.`

## Workflow and settings

`.github/workflows/retention.yml` runs daily at 11:42 UTC (a quiet hour after
the daily store backup) and by hand. It runs `--live` when
`VACUA_OWNER_TOKEN` and `VACUA_BASE_URL` are set, and `--rehearsal` otherwise.
It updates one GitHub issue titled `Retention` in place, assigned to
KingVacua, with the summary or refusal line.

The workflow has workflow-level `contents: read` only. The one job that writes
the issue gets `contents: read`, `issues: write` and `actions: read` (to read
today's backup artifact). It uses the built-in `${{ github.token }}` for the
issue and artifact calls, with no new workflow-level permissions. The live
mode reads the existing `VACUA_OWNER_TOKEN` and `VACUA_BASE_URL` settings and
the `DATABASE_URL` repository secret when Jermont adds it. Until the live
settings are set, the schedule runs the rehearsal, updates the issue with the
rehearsal summary and stays green.

No public page or owner page text changed: the owner page does not need a new
line for this work.

## Tests

`tests/test_retention.py` uses temporary SQLite stores only and never touches
real customer data. It covers every rule firing exactly at its boundary and
not one day earlier, the anonymous removed-signup count, the exact summary
line, erase touching only one customer, erase by request id, the anonymous
tombstone kept across a repeat request, the missing-backup refusal, the store
symlink and missing-store refusals, the ambiguous-target refusal, rehearsal
making no change to the real store, one in-place issue update, no secret or
customer email in output or issue text, the workflow schedule and permissions,
and these docs.

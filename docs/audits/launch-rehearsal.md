# Launch rehearsal audit

Date: 2026-12-20.

Audit of `scripts/launch_rehearsal.py` and its tests in
`tests/test_launch_rehearsal.py`. The rehearsal proves the whole owner launch
path in one run from a fresh clone, using a temporary SQLite file and the fake
log mail provider. Public pages, public copy, canon text, the price, the
workflow files other than `.github/workflows/ci.yml`, and Jermont's queued
settings (`contact.address`, `site.domain`, the owner token and the mail
settings) did not change. The site was not deployed.

## Command Jermont runs

From a fresh clone of `KingVacua/vacua-site`, on `main`:

```sh
python -m pip install -r requirements-dev.txt
python scripts/launch_rehearsal.py
```

The one rehearsal command is `python scripts/launch_rehearsal.py`. It takes no
arguments. It creates a fresh temporary folder for each run, so it leaves no
store, mail log or backup file in the repo. It uses only local sockets, exits
0 only when every step passes, and exits non-zero with one plain `FAIL <step>:`
line on the first failure. It never prints a setting value, a token, a
database URL, a temporary path or a traceback.

## What it covers

1. **Settings.** Reads `render.yaml` with `launch_files`, runs
   `env_check.check_environment`, reads the required settings marked in the
   blueprint and checks each one is present before start. It refuses to start
   when a required setting is missing or the blueprint and app disagree.
2. **Start.** Picks a free local port, starts the app with a fresh temporary
   SQLite file and `VACUA_BASE_URL` set to that local address. It replaces the
   owner page customer feed with an empty list and disables outbound
   `urllib` calls in the app process, so no outside network is needed.
3. **Public surface.** Checks health and all 10 public pages answer 200,
   `robots.txt` lists the public pages and one sitemap, `sitemap.xml` is valid
   XML with the same pages on the local base address, an unknown path answers
   404, and `/owner` without the token answers the same 404 page with no owner
   data.
4. **Signup path.** Opens `/` and reads the form token, waits the configured
   minimum time, posts a real signup with the correct person check answer,
   checks the signup redirect and page, reads the confirmation mail from the
   fake provider, opens the confirm link, opens the leave link, and checks the
   email and removal token are gone from the temporary SQLite store.
5. **Service request path.** Opens `/services`, waits the minimum time, posts
   a real request with the correct person check answer, and checks both the
   owner mail and visitor mail appear in the fake provider with the request
   fields. Intake stays off, so no GitHub dispatch is sent.
6. **Owner page.** Creates one more signup so the owner list is not empty,
   opens `/owner?token=...`, checks the newest signup and request are shown,
   saves a note and marks the request handled with the owner form token, then
   checks the page shows the handled state and the note.
7. **Owner export.** Calls `GET /owner/export` with the owner session and
   checks the JSON has the handled request and owner signup and none of the
   removed signup, and checks the response has no owner token, secret key,
   mail key, database path, token columns or removal table.
8. **Backup, delete and restore.** Runs `backup_store.py` on the temporary
   SQLite store, deletes the store file, runs `restore_store.py`, backs it up
   again and requires the row counts for every table to match. When
   `DATABASE_URL` points at a local Postgres server, it repeats the same
   backup, delete, restore and count check in a temporary schema with sample
   rows, then drops that schema. A non-local Postgres address is refused before
   any connection, so the rehearsal never touches a real database.
9. **Live smoke check.** Runs `scripts/smoke_live.py` against the running local
   app and requires it to exit 0 with `PASS` lines and no `FAIL` line.
10. **Remaining items.** Reads `launch_report.ITEMS` at run time and prints
    the list still needed from Jermont: his domain and DNS, mail sender, mail
    key, Render plan and Render database. The text comes from the existing
    launch report, so the two lists cannot drift.

## What it rejects

Every failure path stops at the first failing step and prints one plain line in
the shape `FAIL <step>: <reason>`.

| Break | What the rehearsal catches | Test |
| --- | --- | --- |
| A required setting is missing from `render.yaml` | Step 1 refuses to start; the line names the setting and no app process starts. | `test_break_missing_setting_refuses_to_start` |
| The signup mail is not written by the fake provider | Step 4 fails with `signup mail was not sent by the fake mail provider`. | `test_break_signup_mail_not_sent_fails_signup` |
| The service request person check answer is refused | Step 5 fails because both service request mails are missing and names the person check. | `test_break_wrong_person_check_answer_fails_request` |
| Restore drops rows so the count changes | Step 8 fails with `row counts do not match`. | `test_break_restore_count_mismatch_fails_backup_restore` |
| The smoke script fails | Step 9 fails with the plain smoke failure line and no traceback. | `test_break_smoke_failure_fails_smoke_step` |

## What it cannot prove

- The real Render service, HTTPS, trusted proxy headers, custom domain and DNS.
- Resend sender verification, the real API key, real inbox delivery or spam
  placement. The rehearsal uses only the fake log provider.
- Real customer rows from the owner page customer feed. The feed is replaced
  with an empty list in the rehearsal process, so no external request is made.
- A remote or production Postgres database. The Postgres check runs only in a
  temporary schema on a local test server when `DATABASE_URL` points there; it
  refuses non-local addresses.
- Real service request intake to GitHub (`VACUA_INTAKE_TOKEN` is blank), real
  visitor traffic, real rate-limit bursts and browser layout or accessibility.
- Jermont's own choices: his domain, DNS, mail sender and key, Render plan and
  database, owner token, contact address and site domain. Step 10 lists them
  from the launch report but does not set or verify them.
- A deployment of the site. The rehearsal never deploys or changes a live
  service.

## How it was tested

New tests are in `tests/test_launch_rehearsal.py`: one clean-tree pass and five
break tests (missing setting, signup mail not sent, wrong person check answer,
restore count mismatch, smoke failure). The CI job `Launch rehearsal` in
`.github/workflows/ci.yml` runs both `python scripts/launch_rehearsal.py` and
the test file against its own local Postgres service, so the SQLite and
Postgres backup/restore paths are both used.

Local results:

- `python -m pytest tests/test_launch_rehearsal.py -q` — 6 passed.

## Risk left

- The rehearsal replaces the owner page customer feed with an empty list and
  disables outbound `urllib` calls in the app process. If the real feed breaks
  on Render, this rehearsal will not see it; the owner page still handles that
  feed failure and shows a plain message.
- The Postgres path uses a temporary schema on a local server. A remote
  Postgres URL is refused rather than touched, so a Postgres-only permission or
  connection problem on Render stays unproved until the real host check.
- The rehearsal uses fixed fake mail values and a fixed local port chosen at
  run time. A real host with a broken DNS record, sender domain or mail key
  can still fail after this passes; those stay on Jermont's list.
- The smoke step runs the real `smoke_live.py` and adds one test signup and
  leave. If a future form limit counts rehearsal traffic differently, the
  rehearsal will fail loudly on that step rather than pass around it.

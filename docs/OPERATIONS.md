# Operations

Live values are in the Render dashboard: **vacua-site** service, then
**Environment**. Keep secret values out of the repo, commits and chat.

## Service request intake

The token is not set yet. Jermont will set `VACUA_INTAKE_TOKEN` in Render.
Until then, intake is off: the app makes no network call and logs one plain
line that intake is off. It never crashes and never retries in a loop.

When the token is set, after a valid service request is stored and the mail
path runs, the app sends one POST to
`https://api.github.com/repos/<VACUA_INTAKE_REPO>/dispatches`. The event type
is `service-request`. The payload carries only the validated `name`, `email`,
`repository` and `note` fields, plus the stored request id as
`site_reference_id`. `VACUA_INTAKE_REPO` defaults to
`KingVacua/pre-push-audit`.

The token is sent only in the Authorization header. It is never written to a
log line, an error message or a URL. A GitHub failure or timeout logs one plain
warning with the status code only. The request stays saved, the mail path still
runs, and the visitor sees the same saved answer. No request content goes to
any other address. The store keeps only the plain intake outcome, the HTTP
status code for a failure, and the time of the last try.

Before a dispatch, the intake code checks and caps the name, email,
repository, note and site reference with the same limits as the public form.
Bad fields, bad token settings and bad repository settings log one plain line
and make no network call. Response bodies are never read, logged or stored.
The audit is in
[docs/audits/intake-customers-hardening.md](audits/intake-customers-hardening.md).

The private `/owner` page shows one plain line at the top that says whether
intake is on or off, based on the intake settings, with no values. Each service
request shows its last intake outcome: sent, failed with the HTTP status code
only, or off because the token is not set. It also shows the time of the last
try. Older rows without an outcome show "not recorded".

## Audit chain

After a paid request is saved, the owner page shows **Start audit** for rows
that have not started. The form needs the owner session token. With
`VACUA_INTAKE_URL` and `VACUA_INTAKE_TOKEN` both set, it marks the row queued
and calls the audit intake after the response; without both it says
`The audit runner is not set up yet` and changes nothing. The polling
workflow `.github/workflows/audit-poll.yml` runs every 15 minutes, saves the
status, mails the customer report link once, and mails Jermont one plain
failure with the reason and run link. The owner digest workflow
`.github/workflows/owner-digest.yml` runs daily at 13:17 UTC and can still be
run by hand. The exact contract and settings are in
[docs/audits/audit-intake.md](audits/audit-intake.md).

The private customer status page is at `GET /status/<key>`. Each accepted
request stores a 32-byte random key hashed in `status_key_hash` and mails its
private link once, marked by `status_link_mailed_at`. The page shows only the
repository name, one short status word, the last changed day and a report link
when ready. Wrong, missing, old or revoked keys and store errors all show the
same plain 404 page; the poll never creates a key for an old row. The key is
redacted from access logs and excluded from backups. See
[docs/audits/status-page.md](audits/status-page.md).

The audit poll runs a stuck watch. A queued or running request with no change
for more than 24 hours is marked stuck and mails Jermont one plain notice with
the repository, status, how long and the run link. A later change sends one
follow-up and re-arms the watch. Three failed start or status calls in a row
mail one outage notice with the last plain error and the names of wrong or
missing settings, and the first good poll mails one recovery. The owner page
shows a one-line count of not started, queued or running, stuck and ready
reports requests. A failed start keeps its reason and shows **Try again**;
a started request is never claimed twice. See
[docs/audits/stuck-watch.md](audits/stuck-watch.md).

## Export service requests

`scripts/export_requests.py` writes saved service requests to one private CSV
file. It reads `DATABASE_URL` the same way `scripts/export_waitlist.py` does.
Set `DATABASE_URL` to the same value the app uses, then run:

```sh
python scripts/export_requests.py requests-2026-12-18.csv
python scripts/export_requests.py --out requests-2026-12-18.csv
```

The CSV has a header row and these columns in order: `created_at`, `name`,
`email`, `repository`, `note`, `status`, `intake_state`, `intake_code`,
`intake_attempted_at`. It uses UTF-8 CSV quoting, so commas and newlines in a
note stay in one field. Rows are sorted by created time. Long fields are
written intact, never cut in silence.

Both CSV exports pass every cell through `scripts/csv_safe.py`. A cell that
starts with `=`, `+`, `-`, `@`, tab or carriage return gets one leading single
quote, so a spreadsheet does not run it as a formula. Other control characters
are removed, except newlines; the CR in a CRLF newline stays with it.

`scripts/export_requests.py` refuses an output path inside `app/` or
`app/static/`, including through a symlink, and refuses a directory or an
existing file unless `--force` is passed. If the store cannot be read, has no
service request table, is missing a required column, or has an invalid time
value, it prints one plain line naming the file and problem and writes no file.
It prints only the row count and the output path, never a token, password or
database address. The file holds private request details, so keep it private
and off the public repo.

## Export waitlist

`scripts/export_waitlist.py EXPORT_FOLDER OUTPUT_PATH` writes confirmed
waitlist rows. It accepts `--out OUTPUT_PATH` in place of the positional path,
and `--overwrite` to replace an existing file. The output must stay inside the
export folder and outside `app/` and `app/static/`. A directory is refused, and
a failed write leaves no partial file or temporary file. It uses the same
safe-cell helper as the request export. A missing or unreadable waitlist table
gives one plain line and writes no file. An unparseable waitlist time value is
written as safe plain text.

See `docs/audits/export-hardening.md` for the export safety audit.

## Environment values

| Key | Required | Default | What it does |
| --- | --- | --- | --- |
| `DATABASE_URL` | yes | none | the Postgres address. A `sqlite://` address also works for local tests. |
| `VACUA_SECRET_KEY` | yes | none | 16+ characters, signs the confirm links. Keep it secret. |
| `VACUA_EMAIL_SENDER` | yes | none | the address site mail comes from. |
| `RESEND_API_KEY` | yes | none | the key for the mail provider. |
| `VACUA_REQUEST_EMAIL` | no | sender | the inbox for service request notices. If empty, notices go to `VACUA_EMAIL_SENDER`. |
| `VACUA_BASE_URL` | no | empty | the public address used in links. If empty, links use the request address. |
| `VACUA_TRUSTED_PROXY` | no | `no` | trust forwarded https headers only from this proxy. |
| `VACUA_FORM_HOURLY_LIMIT` | no | `2` | posts one address may make per hour on each public form. |
| `VACUA_FORM_DAILY_LIMIT` | no | `10` | posts one address may make per day on each public form. |
| `VACUA_MAIL_HOURLY_LIMIT` | no | `20` | mails the app may send in one hour across all forms. |
| `VACUA_FORM_MIN_SECONDS` | no | `2` | minimum seconds between opening a form and sending it. |
| `VACUA_EMAIL_PROVIDER` | no | `resend` | the mail provider name. Use `log` for local runs. |
| `VACUA_EMAIL_LOG` | no | empty | file path for the log mailer. If empty, log lines go to standard output. |
| `VACUA_OWNER_TOKEN` | no | empty | 32+ characters, opens the private `/owner` page. The blueprint generates it. |
| `VACUA_INTAKE_URL` | no | empty | audit intake endpoint address. Empty keeps request intake, Start audit and audit polling off. Jermont sets it; see `docs/audits/audit-intake.md`. |
| `VACUA_INTAKE_TOKEN` | no | empty | GitHub token for service request intake and bearer token for the audit intake. Empty keeps intake and Start audit off. Jermont sets it in Render and GitHub Actions secrets. Keep it secret. |
| `VACUA_INTAKE_REPO` | no | `KingVacua/pre-push-audit` | repository that receives one dispatch for each valid saved service request. |
| `VACUA_PAYPAL_LINK` | no | empty | PayPal Business payment link address shown in the PayPal button. Empty hides the button. |
| `VACUA_SQUARE_LINK` | no | empty | Square payment link address with Cash App Pay shown in the Cash App button. Empty hides the button. |

Run `python scripts/env_check.py` to check that `render.yaml` and the app agree.
The code for service request intake is in `app/intake.py`.

`env_check.py`, `launch_check.py`, `launch_doc_check.py` and
`launch_report.py` read their config files safely. A missing, empty,
unreadable, wrong-type, symlink or too-large config file prints one `Error:`
line and exits 1. `env_check.py --list` hides non-empty secret defaults.
`preflight.py` names missing or placeholder settings without printing values,
and its database ping does not create a SQLite file. Bad arguments on these
launch scripts print one `Error:` line and exit 1. See
`docs/audits/launch-checks-hardening.md` for the launch check audit.

The live check scripts `live_watch.py`, `smoke_live.py` and `send_test_mail.py`
refuse missing, bad or too-large settings and response bodies with plain lines,
never echo secrets or database paths, and cap redirects and provider answers.
When `VACUA_BASE_URL` is empty, `live_watch.py` prints
`Waiting: no site address yet.` and exits 0 without a network or issue call.
With an address set, it exits 1 when the site or a public page check fails. See
`docs/audits/live-checks-hardening.md` for the live check audit.

A second monitor checks the closed site. `.github/workflows/site-health.yml`
runs every 15 minutes and calls `scripts/site_health.py`. It requires `/healthz`
to answer HTTP 200, every route in its closed set to answer HTTP 503 with the
construction body, and each answer to stay under the 3 second response time
budget. A closed 503 with the construction body is the closed design and not a
break. The closed set is public routes only; the private `/owner` page is not
in it because a request without an owner token answers 404. A network error is retried once and logged. A real failure opens one
issue titled `site health: <what broke>` with the route, the code it got, the
code it wanted and the time. It does not open a second issue while one is open,
and it closes that issue on the next green run. It needs the same
`VACUA_BASE_URL` repository variable as `live watch`, and it uses the shared
launch gate so it skips in plain words before the variable is set.

A small work loop also runs every 30 minutes. `.github/workflows/loop-calls.yml`
runs at minute 7 and 37 UTC, on `workflow_dispatch`, and on a
`repository_dispatch` of type `work-calls`. It has one job on a small runner
with a 5 minute timeout, `contents: read`, and only `github.token`. It reads
`data/work-calls.json`: each named call has `"on": true` or `false`, and the
workflow runs only the calls that are on. `scripts/work_calls.py` has three
read-only calls. `site_code` checks `/` and one fix page answer HTTP 503 with
the construction body while the site is closed, or HTTP 200 after cutover; it
reads the repository variable `VACUA_READ_ONLY` so both states work. `links`
checks every public link on the public pages opens and prints the date checked
on every run. `demand` runs `scripts/demand_board.py` when that file exists and
otherwise prints one plain no-op line. Each call prints exactly one plain line.
A disabled call does not run and prints one line that says it is off. A failed
call exits 1 and makes the run red. It reuses the shared launch gate with
`VACUA_BASE_URL`, never edits a public page, closed page or content file, and
needs no secret. Enable or disable one call by changing its `on` value in
`data/work-calls.json`.

When the live site does not answer, the issue it opens says the domain may not
be pointed yet and points to `docs/DNS.md`. The phone steps are in
[docs/DNS.md](DNS.md). `python scripts/dns_check.py` asks public DNS for
`vacuainterval.com` and `www.vacuainterval.com`, prints one plain line per
name, exits non-zero until both records are right, and reads the Render target
from `DEPLOY.md`. Add `--json` for a machine copy. See
[docs/audits/dns-guide.md](audits/dns-guide.md) for the DNS guide audit.

## Fix library sync

The public `/fixes` library copies the knowledge notes and must not fall behind
by hand. `.github/workflows/fix-library-sync.yml` runs daily at 06:43 UTC and
reads `plans/knowledge/ci-causes.md` from `KingVacua/pre-push-audit` `main` as
a public read-only file. When the notes differ it updates
`app/data/ci-causes.md`, rebuilds `app/data/ci_fixes.json` with
`python scripts/build_ci_fixes.py`, updates `app/data/ci_fixes_state.json`
with the copy date and rule ids, pushes the branch `fix-library-sync` without
force, and opens or updates one pull request with the built-in token. If the
built-in token cannot open pull requests here, the workflow uses the issue
route the other site workflows use: it updates the issue
`Fix library behind the notes` with the branch and a compare link.
`.github/workflows/fix-library-stale.yml` runs daily at 06:47 UTC, fails when
the copy is more than one day behind, opens or updates that same issue while
the sync pull request waits, and closes it when the sync lands.
`scripts/ci_fixes_check.py` still guards the page build and now also fails
when the state file rule ids do not match the notes. See the README section
`Fix library sync` and `docs/audits/site-fix-library.md`.

## Launch-gated workflows

Cause and prevention: a scheduled workflow that needs a launch value must not
show red just because launch is not done. A red run must always mean a real
break. Each launch-gated workflow starts with the shared
`scripts/launch_gate.py` step. It prints one `SKIP <workflow>: needs <names>.`
line, puts the missing names in the step summary, exits 0, and guards every
later step with its `ready` output. Keep the catalog and exact values in
[docs/audits/launch-gated-workflows.md](audits/launch-gated-workflows.md), and
keep `scripts/launch_gate_check.py` plus its five break tests in
`tests/test_launch_gate.py` green. Never add a launch-gated workflow without
the same gate.

## Public words check

Run `python scripts/public_words_check.py` before deploy. It starts the app
with the test client, requests every public route and result page, and fails
when public text, headers or assets show an internal word, marker, host, env
name, token shape, file name or issue number. The current run checks 123
public items as the first of the 11 checks in `scripts/site_check.py`.

Allowances live in `scripts/public_words_allow.json`. Each entry needs the
exact word, route and one-line reason. The check fails when a reason is missing
or when an allowance no longer matches anything. See
`docs/audits/public-words.md` for the routes, banned groups and rules.

## Public link check

Run `python scripts/link_check.py` after a route, template or static file
change and before deploy. It renders every public page state through the app
test client and checks every `href`, `src`, form action and form method. Each
internal path must answer with a success status, each static file must answer
200 with the right content type, each anchor must exist, each form must post to
an existing route, and outside links must use https and stay on the allowed
set. It also checks that non-public paths such as owner, reports, scripts,
repository names and token paths answer 404 or a safe redirect without auth,
and that no public page links to them.

It also refuses empty links, links to owner or admin paths, links with
credentials, and links with query tokens or secret values other than the
visitor removal link. Before the HTTP checks it validates every public template
and static file. Missing, empty, unreadable, wrong-type, too-large or
symlink-outside files and templates give one plain line naming the file.

It prints one plain line per finding, sorted, and exits non-zero on a finding.
When clean, it prints one plain line with the number of pages and links checked,
and exits 0. The test suite covers it in `tests/test_link_check.py` and
`tests/test_guard_hardening.py`. The check runs next to
`scripts/public_words_check.py` in CI.

## Public accessibility check

Run `python scripts/a11y_check.py` after a template, form or stylesheet change
and before deploy. It renders every public page state, form answer and owner
page state through the app test client. It checks language, one main heading,
heading order, duplicate and missing ids, image alt text, field labels and
label targets, link and button names, focus order, keyboard reach for click
handlers, skip links, one main landmark, plain form error text, live regions
and WCAG AA colour contrast for every stylesheet text, link, button and error
colour pair. An empty or unsafe stylesheet fails with one plain line naming the
file. It reports only real findings in rendered HTML and CSS, not guesses from
style classes.

It prints one plain line per finding, sorted, and exits non-zero on a finding.
When clean, it prints one plain line with the number of pages, form answers and
colour pairs checked, and exits 0. The test suite covers it in
`tests/test_a11y_check.py` and `tests/test_guard_hardening.py`, including one
break case for each rule. The check runs next to
`scripts/public_words_check.py` and `scripts/link_check.py` in CI.

Cause and prevention: a template change can remove a label, heading, error line
or live setting without breaking links or tests. Keep one break test for each
a11y rule in `tests/test_a11y_check.py`, and keep the CI step next to the words
and links checks so the same break fails before merge.

## HTTP layer causes and prevention

The HTTP layer audit is in
[docs/audits/http-layer-hardening.md](audits/http-layer-hardening.md).

Cause and prevention: cross-site form posts were accepted because the
same-origin check guarded only owner actions and trusted the first header
value; public forms now check every raw `Origin` and `Referer` value before
rate-limit work or parsing. Duplicate form keys and invalid UTF-8 bytes were
parsed into stored values; both public forms and owner actions now refuse them
before saving. Very long request targets, many query keys, too many headers
or too many header bytes had no app cap; a guard before routing now refuses
them before route work. The canon panel
followed symlinks and the leave cookie missed trusted-proxy https; both are
fixed. Access log scrubbing missed secret query names, database URLs and repo
names; it now redacts all of them. Keep one break test for each rule in
`tests/test_http_layer_hardening.py` and keep that file in the full pytest
step in CI, so the same break fails before merge.

## Store layer causes and prevention

The store layer audit is in
[docs/audits/store-hardening.md](audits/store-hardening.md).

Cause and prevention: `begin()` and `confirm()` read a row and then wrote it
without a conflict guard, so concurrent requests could crash on the unique
email or double-confirm the same row; they now use conflict-safe inserts and
conditional updates and return the existing plain statuses. Owner handled
updates overwrote the first time; they now update only unhandled rows. Write
helpers leaked raw driver errors on read-only, full-disk, closed-connection and
schema-mismatch failures; they now return their existing plain statuses (or one
plain `RuntimeError` for the intake record) and roll back cleanly. Store writes
accepted NUL, control characters and oversized text that broke SQLite or
Postgres parity and the owner page; one text check at the store boundary now
refuses them plainly, using the same caps as `app/limits.py`. SQLite and
Postgres now validate the exact schema before writes. Owner page queries use a
bounded limit and ordering indexes, and limit-window queries filter by time and
cap rows instead of reading history into memory. Keep one break test for each
rule in `tests/test_store_hardening.py`, keep that file in the full pytest step,
and keep the shared parity test in `tests/test_postgres.py` so the Real Postgres
job runs the same checks. Any new store write field needs the boundary text
check and an engine-parity test; any new page query needs an explicit bound and
a scale test.

## Start-up and environment causes and prevention

The start-up and environment audit is in
[docs/audits/startup-hardening.md](audits/startup-hardening.md).

Cause and prevention: required settings were checked, but bad values such as a
malformed Postgres URL, an unwritable SQLite folder, a bad base URL, a short
owner token or hostile text were not checked before uvicorn served requests.
The app now validates all known settings at import, prints one plain `Error:`
line naming the setting with no value and exits non-zero, and ignores unknown
`VACUA_*` variables. New settings need a rule and a length cap in
`app/startup.py` and one break test in `tests/test_startup_hardening.py`.

Start-up now waits a bounded time for the database, logs one plain warning if
it is not ready, and still serves pages that need no database while DB-backed
answers stay plain 503 or offline lines. `store._connect()` retries only the
connection open, twice with a 0.2 second delay, so a database that wakes later
recovers without a restart and a second failure stays plain. New database
code must keep open retries in `_connect()` only and keep driver error text out
of logs and answers.

The audit found that `SafeAccessLogFilter` replaced uvicorn's five access-log
arguments with an empty tuple after scrubbing, so uvicorn printed a logging
traceback on cleaned lines. The filter now scrubs the string arguments in
place and keeps the five-part shape. Keep the real-server secret test in
`tests/test_startup_hardening.py`; a fake logger does not exercise uvicorn's
access formatter. The existing `Container start` job also checks that bad
settings stop the image with one plain line and no echoed value. Cause and
prevention: the `Container start` check grepped the exact sentence `Error:
missing required setting: DATABASE_URL`, so a wording change could silently
stop the check from meaning anything; it now checks the exit code and the
stable marker `STARTUP SETTING ERROR` printed by the plain start-up error path,
and a CI check must match a marker the program prints on purpose, never a
sentence.

Templates, static files and the canon file already resolve from `__file__`.
Keep resource paths built from `Path(__file__).resolve().parent`; the
wrong-working-directory test starts the app from a temporary folder.

## Back up and restore the store

`scripts/backup_store.py` writes all stored rows to one JSON file. The file
has `schema_version` 1, a UTC `created_at` timestamp, one list of rows for each
stored table and a SHA-256 `checksum`. It leaves out token fields and the
token-only `leave_tokens` table, so the file has no secrets, tokens or cookies.
It refuses plainly when the store is missing, empty, corrupt, wrong-type, too
large or cannot be read. It writes through a private temp file and keeps an old
output file intact if the write fails.

```sh
python scripts/backup_store.py store-backup.json
```

`scripts/restore_store.py` loads the file into a fresh or empty store. It
refuses if the store already has rows, unless `--replace` is given. It also
refuses a missing, empty, corrupt, truncated, wrong-type or too-large backup
file, a symlink or escaping path, malformed JSON, a wrong schema version,
missing or unknown tables, unknown or missing fields, a missing or bad
checksum, and a store that is missing in an unsafe way, empty, corrupt,
wrong-type, too large or unreadable. It checks the whole file and checksum
before it changes the store, and rolls back a failed write. Bad arguments on
the backup and restore commands print one `Error:` line and exit 1.

```sh
python scripts/restore_store.py store-backup.json
python scripts/restore_store.py store-backup.json --replace
```

The backup file holds email addresses and request details, so keep it private
and delete copies you no longer need. Any backup copy that leaves your machine
must be encrypted first:

```sh
python scripts/backup_crypto.py encrypt store-backup.json store-backup.json.enc
python scripts/backup_crypto.py decrypt store-backup.json.enc store-backup.json --key-file backup-key.txt
```

Set `VACUA_BACKUP_KEY` before encrypting. Encrypting never changes the original
file. Run `python scripts/store_roundtrip_check.py` to fill a temporary store,
back it up, restore it into a second empty store and compare every row and
field.

## Scheduled live backup

`.github/workflows/store-backup.yml` runs daily at `10:17 UTC` and by hand.
It reads the private `/owner` page and `/owner/export` from the site over HTTPS
only, checks the page counts and backup checksum with the existing library,
writes one dated encrypted file (`vacua-store-backup-YYYY-MM-DD.json.enc`) in
the runner temp folder and uploads it as a workflow artifact kept for 14 days.
The plain export is never written to disk. It is encrypted with AES-256-GCM
before the temp file exists. No data goes into the repository. Set the
repository variable `VACUA_BASE_URL` and repository secrets `VACUA_OWNER_TOKEN`
and `VACUA_BACKUP_KEY` before the first real run. Make the key once with
`python scripts/backup_crypto.py keygen --out backup-key.txt`, put the same text
in the `VACUA_BACKUP_KEY` secret and keep a copy in your password manager. Keep
the key file private: anyone with the key can read every backup. The artifact,
its file name, logs and issue text never contain the key or the plain rows. On
a failed backup it opens or updates one issue titled
`Scheduled store backup failed`; the next good run closes it. The repository's
existing issue pattern already uses `issues: write`, so no new permission kind
is needed.

Restore rehearsal: download the newest `store-backup-...` artifact from the
GitHub Actions run, unzip it, then decrypt it with the key file and restore:

```sh
python scripts/backup_crypto.py decrypt vacua-store-backup-YYYY-MM-DD.json.enc decrypted.json --key-file backup-key.txt
python scripts/restore_store.py decrypted.json
```

Add `--replace` only when you mean to replace rows in an existing store, and
check the restored row count. Delete the decrypted JSON file after the restore.
`store-integrity.yml` and `retention.yml` read the encrypted artifact and unlock
it in memory with the same `VACUA_BACKUP_KEY` secret; they never write a plain
copy. A wrong key or a changed byte is refused before any data is used.

Cause and prevention: the backup and restore scripts were audited, but nothing
ran them on a schedule against the deployed site, so a lost live store or a bad
write had no recent copy. The live site also had no complete owner export
route, and owner access only used a URL token or cookie; the owner page shows
only the newest 100 rows. Added the private `/owner/export` route using the
existing backup format and a bearer token header path, plus the daily
workflow and script. The script uses the documented one-time `/owner?token=`
login only for the page counts; the existing access filter scrubs that token
from logs, and the export path carries no token. Keep the export layout equal to the backup library tables,
keep the token out of URLs and logs, check the checksum and page counts before
writing, and keep the fake HTTPS tests in `tests/test_scheduled_backup.py` in
the full pytest step. Do not add a scheduled backup that writes into the repo
or prints stored rows.

The `Container start` job found that the image copied only `app/`, so the new
`/owner/export` import of `scripts/store_backup_lib.py` stopped the container.
The Dockerfile now copies that one runtime backup module, and
`tests/test_container.py` fails if it is removed. Keep any app runtime import
from `scripts/` copied into the image with a matching container test.

## Run every check

Run one command from the repo:

```sh
python scripts/site_check.py
```

It runs the existing checks in order: public words, links, accessibility,
phone layout, private route access, store roundtrip, settings, launch check,
launch report, launch document check, the Godot static check and the full test
suite. It calls the existing scripts
and does not copy their rules. It prints one plain line per check and a last
line of `All checks passed.` or `Failed: names.`. It exits non-zero on any
failure. One failed or crashed check does not stop the rest, so one run shows
every problem. A crash counts as a fail with the check name and no traceback.
Each guard prints sorted findings and exits 1 with one plain `Error:` line on a
bad flag. See `docs/audits/public-guard-hardening.md` for the public guard
audit.

The workflow `.github/workflows/site-self-check.yml` runs the same command
every Monday at 09:26 UTC and by hand. On success it prints one quiet line and
opens no issue. On failure it opens one issue titled `Site self check failed`,
with marker `site-self-check`, assigned to KingVacua, with the failing check
names and the plain output tail. Later failures add a comment to the same open
issue. When a later run passes, it closes the issue. Run the command locally,
read the named check, fix it, and push the fix.

## Godot 3D game and web export slot

The first 3D slice lives in `game/` and is documented in `docs/GAME.md`. The
site owns one ignored build output slot at `app/game_web/`; only its README is
committed. `app/game_web.py` serves a complete export at `/game/play/`. Until
`index.html`, `index.js`, `index.wasm` and `index.pck` all exist, `/game/play/`
shows the browser loading page and every export asset path answers the normal
404 page. `/game` stays under construction and is not changed by an export.

The export path gets a scoped CSP (`script-src 'self' 'wasm-unsafe-eval'`, no
inline scripts or styles, no eval) and the normal frame, nosniff and
same-origin headers. `scripts/game_build.py` exports the Web preset, moves the
Godot shell's inline style and bootstrap script into external `index.css` and
godot_boot.js files, checks that policy and enforces the size budget in
`game/config/performance_budget.json`. It needs the Godot 4.5.1 export
templates; see `docs/GAME.md` for the install steps. A deploy step that should
serve the game must run the build and include `app/game_web/` in the deployed
files; do not commit built files.

The CI job `Godot 3D checks` in `.github/workflows/ci.yml` installs the pinned
Godot 4.5.1 binary after checking its SHA256, runs
`scripts/godot_check.py --require-godot` and smoke runs
`scripts/game_bench.py --headless`. Headless frames are not a GPU
measurement; run `scripts/game_bench.py` on a machine with a display and GPU
for a real frame rate and report only that result. Tests for the slot and
tools are `tests/test_game_web.py`, `tests/test_godot_check.py` and
`tests/test_game_build.py`.

## Site logs

The app prints one log line per event to standard error (the Render service
logs show it with the uvicorn lines). Each line starts with a UTC time, a
level and the logger name, then plain `name=value` fields:

```
2026-12-25T20:10:00Z INFO app.main boot settings=ok database=ready owner=enabled base_url=set email=resend intake=off trusted_proxy=off
2026-12-25T20:10:01Z INFO site.request request id=ab12cd-34ef56 method=GET path=/ status=200 duration_ms=4.2
```

- The boot line is written when start-up finishes its setting and database
  checks. It shows only words: `ready` or `not_ready`, `enabled` or `disabled`,
  `set` or `default`, the mail provider name, `on` or `off` and the proxy mode.
  It never shows a setting value. A bad required setting still stops start-up
  before the port opens, with the `STARTUP SETTING ERROR` marker and one plain
  `Error:` line.
- Each request line has a 12-character request id in two groups (for example
  `ab12cd-34ef56`), the method, the path, the
  HTTP status and the time in milliseconds. The same id is in the response
  header `X-Request-ID`, so one log line can be matched to one answer.
- A 5xx answer or a request over 1000 ms is logged at `WARNING`. An unexpected
  error logs one `ERROR` line with the error class name only, never the message.
- Query strings are not logged. Paths are scrubbed: a `/status/<key>` path
  shows `/status/[redacted]`, an email shows `[address]`, a database address
  shows `[database]`, and a repo name shows `[repo]`. The same filter scrubs
  uvicorn access lines.

The log tests are in `tests/test_site_logs.py`; the real-server secret scan is
in `tests/test_startup_hardening.py`. Keep every new log line free of tokens,
email addresses, repository names and setting values.


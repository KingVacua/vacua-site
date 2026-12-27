# Store integrity

`scripts/store_integrity.py` proves the store is sound and can be restored,
before and after launch. It has two modes and prints no secret, token,
password, connection string or customer email. The output and the issue table
are safe to paste into an issue.

The tests are in `tests/test_store_integrity.py`. They use temporary SQLite
databases, fake HTTP answers and a fake GitHub issue client only. No live site
or real GitHub call is made.

## `--rehearsal`

`python scripts/store_integrity.py --rehearsal` needs no live site and no
secrets. It:

1. Makes a temporary folder and checks that it can be written.
2. Builds the real schema in a temporary SQLite database with
   `app.store.ensure_table()`.
3. Writes a full set of sample rows in every backed-up table.
4. Runs the real `scripts/backup_store.py`.
5. Validates the backup schema, document checksum and table checksums.
6. Runs the real `scripts/restore_store.py` into a second temporary database.
7. Compares every table, every row, every table digest and the restored
   checksum with the backup.

A clean run prints one plain line:

`PASS: rehearsal clean round trip kept 10 rows in 10 tables; every table, row and checksum matched.`

Any difference prints one plain refusal line and exits 1.

## `--live`

`python scripts/store_integrity.py --live` reads `GET <base>/owner/export`
with the owner token in the `Authorization: Bearer` header only. It checks:

- every table and column against the store schema and value types;
- every row against the value bounds and value domains (`app/limits.py` and
  `app/store.py`), with no row values printed;
- the newest encrypted `store-backup-*.json.enc` artifact from
  `store-backup.yml`, unlocked in memory with `VACUA_BACKUP_KEY` (or the newest
  local JSON backup in `STORE_INTEGRITY_BACKUP_DIR` / `BACKUP_DIR` for local
  runs), against the live rows;
- backup freshness: the newest backup has a valid checksum, is no older than
  26 hours, and matches the live rows;
- restore round trip: the newest backup is restored into a temporary SQLite
  database with the real `scripts/restore_store.py`, and the restored row
  count, rows and checksum match the backup.

When `VACUA_OWNER_TOKEN` or `VACUA_BASE_URL` is missing or not valid, the
script prints exactly `unknown: owner key is not set`, updates the issue with
`unknown` live rows, and exits 0. A timeout or API error never becomes `done`.

## Issue table

The script opens or updates one GitHub issue titled `Store integrity`,
assigned to KingVacua, in place. It starts with `<!-- store-integrity -->` and
an `Updated:` UTC time. The short table has these five rows, each with state
`done`, `not done` or `unknown`:

| Check | Done when | Checked from |
| --- | --- | --- |
| schema | The export tables, columns and types match the store schema. | page GET /owner/export |
| row invariants | Every row is inside the schema value bounds. | page GET /owner/export |
| backup freshness | The newest backup matches the live rows and is no older than 26 hours. | newest store backup file |
| restore round trip | The newest backup restores every row, table and checksum into a temporary database. | temp SQLite restore of newest backup |
| rehearsal result | The clean temporary backup and restore round trip passed. | temp SQLite backup and restore |

Running the script twice updates the same issue number instead of opening a
second issue.

## Refusals

The script refuses with one plain line and no partial report or issue update
on:

- `Refused: schema does not match the store schema.` — wrong table, column,
  field or value type, or wrong schema version.
- `Refused: backup checksum does not match.` — a bad document or restored
  checksum.
- `Refused: restore wrote fewer rows than it read.` — the restored database
  has fewer rows than the backup.
- `Refused: temp folder cannot be written.` — the temporary folder cannot be
  made or written.
- `Refused: backup file is a symlink or sits outside the folder.` — a backup
  path is a symlink, escapes its folder, or a zip entry tries to escape.
- `Refused: restored rows differ from the backup.` — the rehearsal restore
  changes any row, field or table digest.

No secret, token, password, connection string or customer email is ever
printed in a refusal line, the success line or the issue body.

## Workflow and settings

`.github/workflows/store-integrity.yml` runs daily at 16:11 UTC and by hand
with `workflow_dispatch`. On `pull_request` it runs only the `Rehearsal` job
and no live checks or issue update. On the schedule and by hand it runs
`Rehearsal`, then `Live checks` with job permissions `contents: read`,
`issues: write` and `actions: read`.

It uses the built-in `${{ github.token }}` to update the issue and read backup
artifacts. It adds no new secrets. It reads the existing repository variable
`VACUA_BASE_URL` and existing repository secret `VACUA_OWNER_TOKEN`. The
schedule minute 11 at 16:00 UTC does not clash with any other workflow
schedule.

`site_check.py` stays at 11 checks: the rehearsal is in this workflow and in
its own test file. Run `python scripts/store_integrity.py --rehearsal`,
`python scripts/store_integrity.py --live`, and
`python -m pytest tests/test_store_integrity.py -q`.

## Tests

`tests/test_store_integrity.py` covers the clean round trip, schema mismatch,
checksum mismatch, a restore that writes fewer rows, a restored row
difference, an unwritable temp folder, a symlink backup, a backup outside its
folder, `--live` with no owner key, a missing base URL, all `done` rows, a
`not done` row invariant, timeouts as `unknown`, one issue updated in place,
the never-print-secrets rule, workflow triggers and permissions, and the docs.

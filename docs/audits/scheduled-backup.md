# Scheduled store backup audit

Audit of the automatic live-store backup path:
`.github/workflows/store-backup.yml`, `scripts/scheduled_backup.py`, the
private `/owner/export` route and bearer owner access in `app/main.py`.

The tests are in `tests/test_scheduled_backup.py`. They use a local fake HTTPS
site with a fake export and a local fake GitHub issue API. No real server or
real network is used.

| Risk | File | Fix | Test | Result |
| --- | --- | --- | --- | --- |
| No recent copy of the live store exists if a bad write or loss happens | `.github/workflows/store-backup.yml` | A new daily workflow runs at `10:17 UTC` and by hand. It has a concurrency group that never runs two backups at once, a 10 minute timeout, read-only contents permission and the existing pinned action style. The backup stays in the runner temp folder and is uploaded as a workflow artifact with 14 day retention. Nothing is committed to the repository. | `test_workflow_lint`; `test_good_run_writes_verified_backup_and_prints_one_row_count_line` | fixed |
| The backup artifact held plain customer rows that anyone who could download it could open | `.github/workflows/store-backup.yml`, `scripts/scheduled_backup.py`, `scripts/backup_crypto.py` | Every backup is encrypted with AES-256-GCM under `VACUA_BACKUP_KEY` before it touches disk. Only `vacua-store-backup-YYYY-MM-DD.json.enc` is uploaded. The plain export is never written as a file. The key is a repository secret and is never printed, logged or stored with the backup. The script unlocks the written temp file and checks the checksum again before the rename. `store-integrity.yml` and `retention.yml` unlock the artifact in memory with the same secret. | `test_good_run_writes_verified_backup_and_prints_one_row_count_line`; `test_backup_artifact_zip_unlocks_with_the_backup_key_only`; `test_backup_crypto.py` | fixed |
| The live site has no complete export route, so a schedule cannot get every stored row | `app/main.py`, `scripts/store_backup_lib.py` | Added private `GET /owner/export` behind the existing owner guard. It returns one complete backup document built with the existing backup library format and checksum. It leaves out token columns and the token-only table. The owner page still shows only the newest 100 rows, so the export keeps all rows and the page counts prove it is complete. | `test_owner_export_needs_auth_and_returns_full_verified_backup`; `test_owner_export_failure_is_plain_and_keeps_secrets_out` | fixed |
| A scheduled job puts the owner token in a URL or log, or sends it over plain HTTP | `scripts/scheduled_backup.py`, `app/main.py` | The script refuses any base URL that does not start with `https://` before any network call. It uses the documented one-time `/owner?token=` login only for the page counts (the existing access filter scrubs the query token from logs) and sends the owner token to `/owner/export` only in the `Authorization: Bearer` header. The export path never carries the token. Logs, output and issue text contain only fixed reasons, counts and the dated file name. Tests check the token and fake customer data do not appear in output or issue bodies, and that the export request carries the token only in its header. | `test_http_base_url_is_refused_before_any_network_call`; `test_good_run_writes_verified_backup_and_prints_one_row_count_line`; `test_unreachable_site_fails_plainly_writes_nothing_and_opens_one_issue` | fixed |
| Site down, login refusal, incomplete export or a bad checksum writes a partial or bad backup | `scripts/scheduled_backup.py` | The script fetches `/owner` and `/owner/export`, checks both page counts against the export, checks the format and existing backup checksum, and only then writes a private temp file. It reads the written temp file and checks the checksum again before the atomic rename. All four failure cases print one plain `FAIL:` line, write no file and open or update one issue. | `test_unreachable_site_fails_plainly_writes_nothing_and_opens_one_issue`; `test_login_or_permission_error_fails_plainly_and_writes_nothing`; `test_incomplete_export_fails_plainly_and_writes_nothing`; `test_checksum_mismatch_fails_plainly_and_writes_nothing` | fixed |
| A failed backup is silent, or a later good run leaves the failure issue open | `.github/workflows/store-backup.yml`, `scripts/scheduled_backup.py` | The workflow uses the repository's existing issue pattern with the built-in GitHub token and `issues: write` at job level. A failure opens one issue titled `Scheduled store backup failed`, assigned to KingVacua. Later failures add one comment to the same open issue. The next good run closes it with a one-line note. | `test_second_failure_comments_then_good_run_closes_the_issue` | fixed |
| A missing or bad setting echoes a secret or starts a network call | `scripts/scheduled_backup.py` | Missing or invalid `VACUA_BASE_URL`, `VACUA_OWNER_TOKEN` or backup folder prints one plain `Error:` line naming the setting or field and makes no network call and no file. Bad command line arguments print one `Error: bad arguments.` line. | `test_missing_settings_name_the_setting_without_echo`; `test_bad_arguments_print_one_plain_error_line` | fixed |

## Workflow settings

The workflow uses the repository's existing Actions pattern:

- Repository variable `VACUA_BASE_URL` (same name as `live-watch.yml`).
- Repository secret `VACUA_OWNER_TOKEN` (the site owner token, kept secret).
- Repository secret `VACUA_BACKUP_KEY` (43 URL-safe characters, 32 random
  bytes; make one with `python scripts/backup_crypto.py keygen --out backup-key.txt`).
  The same key unlocks the artifact for restore, store integrity and retention.
  Keep the key file private and in a safe place off GitHub.

Set these values before the first real run. The workflow opens one issue titled
`Scheduled store backup failed` on a failure and closes it on the next good run.

## Restore rehearsal

Download the newest `store-backup-...` artifact from the Actions run, unzip it,
then decrypt and restore it:

```sh
python scripts/backup_crypto.py decrypt vacua-store-backup-YYYY-MM-DD.json.enc decrypted.json --key-file backup-key.txt
python scripts/restore_store.py decrypted.json
```

Add `--replace` only when you mean to clear the old rows in an existing store.
Check the restored row count and delete `decrypted.json` after the restore.

## Residual notes

- The live workflow was not run against a real server in this audit because
  the site is not deployed. The first real run will be after launch and after
  Jermont sets the repository variable and secret.
- The artifact holds encrypted customer rows. Keep `VACUA_BACKUP_KEY` private
  and rely on the 14 day artifact retention. A wrong key or a changed byte is
  refused before any data is used.
- Like the existing backup format, the export leaves out waitlist token columns
  and the token-only `leave_tokens` table.
- The schedule runs in UTC. `workflow_dispatch` also allows a manual run.

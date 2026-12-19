# Store backup hardening audit

Audit of `scripts/backup_store.py`, `scripts/restore_store.py`,
`scripts/store_backup_lib.py` and `scripts/store_roundtrip_check.py` against
hostile and broken input. Break tests are in
`tests/test_store_backup_hardening.py`; the existing tests stay in
`tests/test_store_backup_restore.py`.

| Risk | Status | Check and fix |
| --- | --- | --- |
| Missing, empty, corrupt, truncated, wrong-type or very large backup files | fixed | Restore checks the path is a regular file, refuses empty files, checks the 10 MiB limit before reading, reads a bounded payload and decodes UTF-8 strictly. Bad JSON, truncated JSON, unknown top-level fields, missing tables and missing checksums give one plain refusal line with no traceback and no store change. |
| Missing, empty, corrupt, truncated, wrong-type or very large store files | fixed | SQLite stores are checked before use: regular file, not empty, under the 10 MiB limit, SQLite header and `pragma quick_check`. Backup no longer creates a missing store or schema. A bad backup store leaves the output untouched. A bad restore store is refused before any write. |
| Symlink or path that escapes the allowed folder | fixed | Shared path checks refuse `..` segments and any symlink in the path, including parent folders. Store paths also refuse symlink components. Restore and backup command paths and SQLite store paths use the same rule. Tests cover backup path, output path, store file and store folder symlinks plus escaping paths. |
| Backup from a different schema | pass | Restore checks `schema_version` before any store change. A backup missing any stored table is now refused. Tests cover wrong schema version and missing tables. |
| Backup with a bad or missing checksum | fixed | Backup writes a SHA-256 checksum over the canonical schema version, UTC timestamp and tables. Restore checks the checksum format and value before changing the store. Tests cover a changed row, a missing checksum and a bad checksum; the roundtrip check also verifies the checksum. |
| Failed backup leaves an old file damaged or leaves temp files | fixed | Backup writes to a private temp file, flushes and replaces atomically. All write failures now give one plain failure line and remove the temp file; an old output file stays intact. Tests cover failed replace, failed JSON write and failed store read. |
| Failed restore leaves old rows damaged or leaves a new store file | fixed | Restore validates the backup, row fields and checksum before rows change. Insert failures roll back the transaction. A newly created SQLite store file is removed when the first restore into it fails. Tests cover duplicate-row failure on an existing store and on a fresh store, with no new files left. |
| Secrets, tokens or DB paths printed in errors | fixed | Store and backup errors use plain messages without paths. Unknown table, field and top-level field names are not echoed. Bad arguments use a parser that prints one generic error and does not echo argument values. Tests cover secret values in arguments, backup fields and a database folder path. |
| Bad arguments exit 2 with usage text | fixed | Backup, restore and roundtrip scripts print one `Error:` line to their output and exit 1 on bad arguments. Tests cover missing path, unknown flags and extra arguments. |
| Output is not deterministic | pass | Success and refusal lines are single plain lines. Unknown tables are checked as a set without order effects. The roundtrip check prints the same exact pass line on repeated runs. Errors repeat the same line for the same input. |
| Roundtrip check touches a real store | pass | The check sets `DATABASE_URL` to temporary SQLite files only and restores the old value in `finally`. Tests keep a real store file unchanged and confirm the temporary folder is removed. |
| Restore works on tampered backup values with unchanged fields | fixed | Checked by the checksum test: changing a stored value without updating the checksum is refused even when all table and field names still match. |

# CSV export hardening audit

Audit of `scripts/export_requests.py` and `scripts/export_waitlist.py` for
files that may be opened in a spreadsheet. Tests are in
`tests/test_export_safety.py`, `tests/test_export_requests.py` and
`tests/test_export_waitlist.py`.

| Risk | Status | Check and fix |
| --- | --- | --- |
| Formula injection from a cell that starts with `=`, `+`, `-`, `@`, tab or carriage return | fixed | Both scripts call one shared `safe_cell` helper in `scripts/csv_safe.py`. It adds one leading single quote. Tests check parsed cells, raw CSV bytes, and safe leading text left unchanged for request fields and waitlist emails. |
| Control characters such as NUL, vertical tab, bell or ESC | fixed | `safe_cell` removes control characters except newlines and the CR in a CRLF newline. Tests check raw bytes have no controls while notes with commas, quotes and LF or CRLF newlines round-trip through `csv.reader`. |
| Long fields and maximum saved field lengths | pass | A 100000-character request note and a 100000-character waitlist email export intact. A request row with every saved field at its maximum length and a waitlist email at 254 characters round-trip unchanged. No silent cutting. |
| Output path is a symlink into `app/` or `app/static/` | fixed | Request export checks the path before and after resolving symlinks, and supports `--out`. Waitlist export checks its base folder and resolved target against the same public paths. Tests cover symlinks pointing into `app/`, into `app/static/`, and symlinks located inside both. |
| Output path is an existing directory | fixed | Both scripts refuse a directory with one plain line and exit 1, with and without replacement flags. Tests keep the directory in place. |
| Failed write leaves a partial or temporary file | pass | Both scripts write a temporary file for forced replacement and remove it on failure; a new file is removed on a failed write. Read-only folder tests for both scripts leave no new file, no temporary file, and keep an older file intact. |
| Missing required request column | fixed | Request export requires `name`, `email`, `repository`, `note` and `created_at`. A missing one gives one plain line naming the column and exits 1 with no file. Waitlist read or schema failure gives one plain line and writes no file, as documented. |
| Invalid time value | fixed | Request export refuses an invalid `created_at` or `intake_attempted_at` with one plain line naming the column and writes no file. Waitlist export writes an unparseable time as safe plain text, as documented. |
| Secret, token or database URL in CSV or output | fixed | Request error lines name only the SQLite file basename, never its folder or a database address; Postgres uses a generic label. Waitlist messages are generic. Tests cover success CSVs and refusal paths with token, key and database URL values in the environment. |

# Launch readiness hardening audit

Audit of `scripts/preflight.py`, `scripts/env_check.py`,
`scripts/launch_check.py`, `scripts/launch_doc_check.py` and
`scripts/launch_report.py` against hostile and broken input. Shared safe file
reads and plain argument handling live in `scripts/launch_files.py`. Break
tests are in `tests/test_launch_checks_hardening.py`; the existing launch tests
stay in their current files.

| Risk | Status | Check and fix |
| --- | --- | --- |
| Missing, empty, unreadable, wrong-type or very large config files | fixed | `scripts/launch_files.py` reads `render.yaml`, `app/content.py`, `app/*.py` and `LAUNCH.md` with a 1,000,000 byte limit, strict UTF-8, regular-file check, symlink refusal and empty-file refusal. Each failure gives one plain `Error:` line naming the file and no traceback. Tests cover each file kind for every script that reads config. |
| Unreadable or invalid app source files pass silently | fixed | `env_check.py` now fails on unreadable files, syntax errors and an empty app source folder instead of skipping them. `launch_check.py` and `launch_report.py` fail on syntax errors and a missing `CONTENT` value. Tests cover empty, syntax-broken and symlinked app files. |
| Missing or placeholder env vars are unclear or echo values | fixed | `preflight.py` names each missing or placeholder setting plainly. Placeholder checks cover common placeholder words, angle-bracket values, placeholder databases and repeated placeholder letters. Error lines never include the value. Tests cover missing stays, four placeholder settings, database ping skipping and deterministic output. |
| Secrets, tokens, DB URLs or passwords printed or written to the report | fixed | Preflight and launch report print only pass/fail lines and fixed item text. `env_check.py --list` hides non-empty defaults for secret-named settings. Unknown or plain secret blueprint values are never echoed. Tests check secret defaults, plain blueprint values, preflight placeholders and launch report text and JSON. |
| Symlinked paths or paths outside the input | fixed | Shared file reads refuse a symlink in the target path or any parent folder. `env_check.py` also refuses a symlinked app folder. Tests cover symlinked blueprint, app file, content file and launch document paths. |
| Bad arguments print usage or exit 2 | fixed | All five scripts print one `Error:` line and exit 1 on bad arguments. The parser refuses to echo raw argument values. Tests run all five scripts by command line with a secret-looking argument. |
| A real fault passes silently | fixed | Config read errors return 1 with one `Error:` line in every script. `launch_report.py` also fails on a malformed blueprint or missing `CONTENT` instead of reporting a quietly open item. `launch_check.py` refuses empty or malformed source. Tests cover a real fault through each path. |
| Output order and content change between runs | pass | Setting order, report item order and JSON key order are fixed. Tests compare repeated preflight, launch report text and JSON output. Hardened checks add no unordered set output. |
| Scripts write files or change their inputs | fixed | All five scripts use read-only config opens. The preflight SQLite ping no longer creates a missing database file and reads an existing SQLite file in read-only mode. Tests confirm a missing SQLite path leaves no file and bad store files fail. Input files stay byte-for-byte unchanged in the file tests. |
| SQLite preflight ping accepts bad store files | fixed | Preflight now checks regular file, nonempty size, no symlink and a read-only SQLite query. Empty, corrupt and symlinked store paths fail with `Database connection: failed` and no path printed. |
| Placeholder database URL starts a network check | fixed | Preflight refuses a placeholder `DATABASE_URL` before ping and reports `Database connection: not checked, DATABASE_URL is a placeholder`. Tests confirm the ping is not called and the value is not printed. |

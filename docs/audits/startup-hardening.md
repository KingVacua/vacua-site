# Startup and environment hardening audit

Adversarial audit of start-up and the environment path: `app/startup.py`,
the import-time and lifespan checks in `app/main.py`, connection open and
start-up probe in `app/store.py`, and the existing `Container start` job.
Break tests are in `tests/test_startup_hardening.py`. Public page copy, data
rules, secrets, workflows other than one extended `Container start` step and
Render settings did not change.

| Risk | File | Fix | Test | Result |
| --- | --- | --- | --- | --- |
| Missing or empty environment leaves a half-ready site or prints a traceback without the setting name | `app/main.py`, `app/startup.py` | Import and lifespan checks now stop with one plain `Error:` line naming each missing required setting. Required names stay the same. A missing `VACUA_BASE_URL` or `VACUA_OWNER_TOKEN` keeps the documented reduced mode: links use the request address and `/owner` stays plain 404 while public pages and form actions work. | `tests/test_startup_hardening.py::test_missing_or_empty_required_setting_stops_with_one_error_line`; `::test_no_environment_stops_with_one_error_line_naming_all_required`; `::test_missing_base_url_and_owner_token_serve_reduced_public_site` | fixed |
| A bad database URL, read-only SQLite folder, bad base URL, short owner token or bad sender is accepted until a request fails | `app/startup.py` | Start-up now validates the listed values before serving: Postgres URLs must parse with `psycopg.conninfo` and `urlsplit`, SQLite folders and files must exist and be writable without creating the database, base URLs must be `http://` or `https://` with a host and no path/query/userinfo, and a set owner token must be 32 to 4,096 ASCII characters. Bad values exit non-zero with one `Error: invalid setting: NAME` line and no value. Bad sender keeps the existing required-setting line, now prefixed `Error:`. | `::test_bad_setting_stops_with_one_error_line_and_no_value`; `::test_sqlite_path_in_read_only_folder_stops_plainly` | fixed |
| An asleep or very slow database hangs start-up or makes every route answer 500 with no clue | `app/main.py`, `app/store.py` | The lifespan now probes the database once with the bounded connection open. The default bound is 5 seconds per open, 2 opens and a 0.2 second delay (10.2 seconds total). If it is not ready, start-up logs one plain warning and continues. Pages that need no database answer 200, `/healthz` answers the existing plain 503 line, and form actions keep their plain offline answers. A missing SQLite file is not created by the start-up probe. | `::test_cold_database_start_is_bounded_and_public_pages_still_work`; `::test_default_database_wait_constants_are_bounded` | fixed |
| Starting from another working directory breaks templates or static files | `app/main.py`, `app/canon.py` | Code already resolves templates, static files and the canon file from `__file__`, not the shell working directory. Added a real process test that starts uvicorn from a temporary folder and fetches pages, static CSS and the sample report. | `::test_app_started_from_temp_folder_finds_templates_and_static` | pass |
| Newline, NUL, huge values or an unexpected `VACUA_*` variable echo into logs, crash start-up or pass through | `app/startup.py` | Known settings reject NUL, controls, line separators and values over each field cap with one plain `Error: invalid setting: NAME` line and no value. Overlong values are refused before scanning their text. Unknown `VACUA_*` variables are ignored and never read or logged. NUL and 200,000-character values are injected as environment mappings in tests because the operating system cannot pass NUL or a single 128 KiB+ string in a real environment. | `::test_newline_in_known_setting_stops_plain_without_echo`; `::test_huge_known_setting_stops_plain_without_echo`; `::test_nul_in_known_setting_fails_plain_without_echo`; `::test_unexpected_extra_vacua_setting_is_ignored_and_not_echoed`; `::test_unknown_vacua_setting_with_nul_does_not_crash_startup` | fixed |
| A database that is not ready for the first request never recovers without a restart, or retries forever | `app/store.py` | `_connect()` now retries the connection open once with a 0.2 second delay. Only open errors are retried; a query failure is not retried. The first `/healthz` request while the database is down answers the existing plain 503 line, the next request answers 200 after the database is ready on the same process, and a second failed open still fails plainly after the bounded attempts. | `::test_connection_open_retries_once_then_succeeds`; `::test_second_connection_open_failure_still_fails_plainly`; `::test_query_failure_does_not_retry_the_connection_open`; `::test_first_request_fails_then_second_succeeds_without_restart` | fixed |
| Environment values, database URLs or tokens appear in logs, error pages or start-up output | `app/main.py`, `app/startup.py` | Start-up errors name only settings and never include values. The start-up database warning has no exception text. A real server test requests public pages, `/owner` with a good and bad token, 404s, confirm and leave links and scans logs, headers and bodies for every fake environment secret. It found that `SafeAccessLogFilter` replaced uvicorn's 5-part access-log arguments with an empty tuple; scrubbed requests then printed `Logging error` and a traceback. The filter now scrubs the string arguments in place and keeps the 5-part shape. | `::test_secrets_never_appear_in_logs_error_pages_or_startup_output`; `::test_bad_environment_output_never_echoes_any_setting_value`; existing `tests/test_http_layer_hardening.py::test_error_pages_headers_and_logs_never_expose_internal_details` | fixed |

## CI coverage

The existing `Container start` job now checks that the built image stops with
the stable `STARTUP SETTING ERROR` marker, non-zero exit code, no traceback and
no echoed value for a missing database URL, a bad base URL, a short owner token
and a malformed Postgres URL. The human `Error:` sentence is unchanged and is
checked by the startup tests, not by the workflow. No workflow was added and the
job names and pinned actions are unchanged.

## Residual notes

- A missing owner token keeps the existing reduced mode instead of stopping
  start-up: public pages work and `/owner` answers the plain 404 page. A set
  token that is too short, too long or non-ASCII stops start-up plainly.
- A missing base URL keeps the existing reduced mode: mail links and the
  sitemap use the request address. A set but malformed base URL stops start-up.
- `VACUA_TRUSTED_PROXY` and the numeric form and mail limits keep their
  existing fallback rules; the audit only added the shared hostile-text and
  length check for those keys. Changing their rules would change existing
  data and request behavior.
- The database wait is bounded at about 10.2 seconds at start-up. A
  database-backed page request while the database is still down can wait the
  same bounded open time again before it answers its plain offline or 503
  line. There is no unavailable-database cache, so recovery needs no restart.
- Start-up validates the storage path and syntax. Existing database schema
  checks still run at write time, as in the store audit.
- No new environment settings were added, so `render.yaml` and the Render
  environment values are unchanged.

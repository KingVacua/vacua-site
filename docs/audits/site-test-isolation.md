# Site test isolation

This audit covers exact-count tests and shared test state after the S34 merge.
The main Unit tests run on `6a59d6b` failed once in
`tests/test_audit_intake.py::test_ready_twice_does_not_mail_twice_even_before_sent_time_is_saved`
because `server.count("GET")` was 2 instead of 1. A rerun passed.

## Flake classes found

### 1. Background worker raced a poll on the same intake server

`post_start` starts a daemon thread that calls the intake `POST` and then saves
`audit_status = "queued"`, `audit_run_url` and `audit_started_at`. The claim
step already sets the row to `queued`. Tests that waited only for
`audit_status == "queued"` could start `poll.run()` while the worker was still
in flight.

In `test_ready_twice_does_not_mail_twice_even_before_sent_time_is_saved` this
made the first poll fetch `ready`, and then the worker saved `queued` over it.
The second poll fetched `ready` again. The mail was still sent once, but the
intake server correctly recorded two `GET` calls. The count was in that test's
own server; the race was the real cause, not another test.

The same latent race existed in the other tests that started a poll right
after `post_start`:

- `tests/test_audit_intake.py`
  - `test_start_audit_posts_once_and_cannot_start_twice`
  - `test_poll_moves_queued_to_running_to_ready_and_mails_once`
  - `test_ready_twice_does_not_mail_twice_even_before_sent_time_is_saved`
  - `test_failed_audit_mails_jermont_once_with_reason_and_run_link`
  - `test_poll_5xx_leaves_queued_row_for_the_next_poll`

Fix: a new `wait_started(db_path, request_id)` helper waits until the worker has
saved `queued`, the run link and the start time. The `GET`/`POST` counts stay
exact; no assertion was loosened.

### 2. Shared module-level mail log and schema cache

`app/emailer.py` has one module-level `LOG` list. Several tests cleared it and a
few asserted `emailer.LOG == []`. Another test or a late thread could add to
that list. `app/store.py` also has one module-level `_SCHEMA_READY` set shared by
every database path in the process.

Fix: `conftest.py` has an autouse `isolate_module_state` fixture that gives each
test a new `emailer.LOG` list through `monkeypatch.setattr` and clears
`store._SCHEMA_READY` before and after the test. Tests that assert on
`emailer.LOG` now check their own list.

### 3. Shared real folder used as a symlink target

`tests/test_export_safety.py::test_waitlist_symlink_into_app_or_static_is_refused`
used the fixed path `app/static/export-safety-waitlist.csv`. Another test
scanning `app/static` could see that temporary file, or a second run could
collide on the same name.

Fix: the target name now includes the test's private `tmp_path.name`. The test
still proves that an export path that resolves into `app/static` is refused and
is cleaned up in `finally`.

### 4. Ephemeral ports reused across subprocess tests

Fake HTTP servers in the suite bind port 0 and keep the socket open, so each
server has its own kernel-chosen port and its own request list. Subprocess
tests cannot pass a bound socket to uvicorn, so they ask the kernel for a free
port, close the probe socket and start the process. The same port could be
handed out again later in the same run.

Fix: new `tests/port_helpers.py::free_port` keeps a process-wide lock and a set
of ports already handed out in this run, so two tests never receive the same
port. The four files with their own `free_port` probes now use this helper:

- `tests/test_load.py` (also used by `tests/test_postgres.py`)
- `tests/test_host_ready.py`
- `tests/test_startup_hardening.py`
- `tests/test_smoke_live.py`

In-process fake servers (`FakeIntake`, `FakeServer`, `FakeSite`, `FakeGitHub`,
`FakeIssues`, `SilentServer`) keep binding port 0 with one fresh instance per
test.

## Isolation guard test

`tests/test_audit_intake.py::test_two_intake_servers_keep_separate_request_counts`
starts two `FakeIntake` servers in one process. It sends one `GET` to the first
and one `POST` to the second, then checks that each server counts only its own
request and the other server's request list is untouched.

## Other shared-state checks

- **Exact request or call counts:** the fake HTTP servers in
  `test_audit_intake.py`, `test_stuck_watch.py`, `test_live_watch.py`,
  `test_self_check.py` and `test_scheduled_backup.py` are fresh per test via a
  function-scoped fixture. The count assertions remain exact.
- **Exact file lists in temp folders:** `test_store_backup_hardening.py`,
  `test_store_integrity.py`, `test_export_safety.py`, `test_export_waitlist.py`,
  `test_export_requests.py` and the intake, owner and form tests use their own
  `tmp_path` or a private folder inside it. No test shares those folders.
- **Module caches:** `app/emailer.py` and `app/store.py` were the only
  module-level mutable lists or sets in `app/` and `scripts/`. Scripts loaded by
  tests with `sys.modules` entries (`audit_poll`, `public_words_check`,
  `live_watch`, backup and integrity scripts) hold constants and functions only.
- **`build/` folder:** no script or test writes to `build/`. Referenced build
  output appears only in the Render ignore list and its config test.
- **Read-only module-scoped TLS files:** `test_scheduled_backup.py` shares one
  TLS certificate folder per module. No test writes to it or counts its files;
  each test starts its own HTTPS `FakeSite` server.

## Random order runner

`scripts/random_order.py` sets `PYTEST_RANDOM_SEED`; the
`pytest_collection_modifyitems` hook in `conftest.py` shuffles the collected
tests with `random.Random(seed)`. The whole suite stays in one process and no
package is added. Normal runs are unaffected when the variable is unset.

Use:

    python scripts/random_order.py 20261222
    python scripts/random_order.py 20261222 tests/test_audit_intake.py

Three full-suite seed runs with the same local test environment:

| Seed | Result | Time |
| --- | --- | --- |
| `20261222` | 1709 passed, 20 skipped | 261.49 s |
| `20261223` | 1709 passed, 20 skipped | 231.47 s |
| `424242` | 1709 passed, 20 skipped | 244.05 s |

The suite count rose from 1708 to 1709 because of the new isolation guard test.
No test was skipped, deleted or loosened. No workflow or dependency changed.

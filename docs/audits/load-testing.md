# Load testing

This audit adds `tests/test_load.py`, a real-HTTP load check for a small host.
It starts `uvicorn app.main:app` with a temporary SQLite database, the log mail
provider, the default form and mail limits, and a trusted local proxy so each
simulated visitor has its own address. It sends real HTTP requests through a
thread pool of 50 and 200 workers and prints one measured line per case.

The test is run by the `Load test` step in the existing `Unit tests` job.
`tests/test_container.py::test_ci_unit_job_runs_load_test` fails if that step
or the test file is removed from the workflow. The whole test run must finish
inside 180 seconds.

## Limits checked

- Every request finishes in 5 seconds or less.
- Fewer than 1 percent of requests fail in each case.
- No route returns HTTP 500.
- Form flood refusals return HTTP 429 with the plain too-many line.
- The 16,384-byte target guard returns HTTP 414 with `Request is too long.`.
- The 64-parameter guard returns HTTP 400 with `Bad request.`.
- A normal visitor sent at the same time is not locked out by a guard or flood.
- 50 simultaneous signups either land or refuse plainly; rows equal accepted
  answers, with no duplicate or partial row and no unique-constraint traceback.
- Server memory peak and after the run stay at or below twice the starting
  resident memory. File handles return to the starting count plus at most 16.

## Baseline before the offload change

Measured on merged main commit `9f43879` (PR #78), on 2026-12-19, before this
change, with the same `tests/test_load.py` command and limits. The baseline
`join_200` result was:

- Slowest request: **2.556 s**.
- p95: **2.428 s**.
- All 200 requests returned `303` to a joined page.

The earlier audit run on the same code measured 3.418 s slowest and 3.201 s
p95, so local runs vary. The comparison below uses the 2.556 s / 2.428 s
baseline taken immediately before this change.

## Cases measured locally after the change

Measured on 2026-12-19 on this Linux workspace with Python 3.12.3 and uvicorn
0.58.0. Times are seconds. `p95` is the nearest-rank 95th percentile.

| Case | Workers | Requests | Failures | Baseline slowest | New slowest | Baseline p95 | New p95 | Statuses / notes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `home_50` | 50 | 50 | 0 | 0.134 | 0.080 | 0.127 | 0.074 | 200:50 |
| `join_50` | 50 | 50 | 0 | 0.743 | 0.373 | 0.724 | 0.363 | 303:50 |
| `health_50` | 50 | 50 | 0 | 0.046 | 0.033 | 0.041 | 0.030 | 200:50 |
| `owner_no_token_50` | 50 | 50 | 0 | 0.277 | 0.217 | 0.273 | 0.215 | 404:50 |
| `home_200` | 200 | 200 | 0 | 0.316 | 0.260 | 0.289 | 0.243 | 200:200 |
| `join_200` | 200 | 200 | 0 | **2.556** | **1.242** | **2.428** | **1.178** | 303:200 |
| `health_200` | 200 | 200 | 0 | 0.190 | 0.127 | 0.158 | 0.117 | 200:200 |
| `owner_no_token_200` | 200 | 200 | 0 | 1.037 | 0.886 | 0.986 | 0.851 | 404:200 |
| `form_flood_50+normal` | 51 | 51 | 0 | 0.163 | 0.165 | 0.162 | 0.153 | 303:3, 429:48; flood accepted 2, refused 48; normal visitor got 303 |
| `long_target_50+normal` | 51 | 51 | 0 | 0.037 | 0.020 | 0.036 | 0.019 | 414:50, 200:1; normal visitor got 200 |
| `many_params_50+normal` | 51 | 51 | 0 | 0.020 | 0.015 | 0.018 | 0.014 | 400:50, 200:1; normal visitor got 200 |
| `db_signups_50` | 50 | 50 | 0 | 0.590 | 0.348 | 0.570 | 0.336 | 303:50; rows 50, accepted 50, refused 0, duplicate rows 0, partial rows 0 |

Resource line from the new run:

- Memory: 69 MB before, 80 MB peak, 80 MB after. Peak and after are 116 percent
  of the start, below the 200 percent limit (baseline: 69/80/80 MB).
- File handles: 14 before, 216 peak (active request sockets), 14 after. The
  after count equals the start count (baseline: 14/216/14).
- Total load test time: 8.09 seconds, below the 180 second guard (baseline:
  10.96 seconds).

Local runs vary with machine load. On the same code the GitHub Actions
`Unit tests` job measured `join_200` slowest 0.758 s and p95 0.730 s in the
same run whose full suite also passed.

## What changed

The `/join` handler still parses the form asynchronously, then hands all of
its synchronous validation, store work, mail work and response work to one
`asyncio.to_thread` call per request. The form guard middleware also runs its
blocking store call and refusal writes in worker threads. Refusal lines, status
codes and write order are unchanged. There is no new thread pool, no database
driver change and no job queue; `asyncio.to_thread` uses the default executor.
A small process lock keeps SQLite request database work and limit checks in one
queue, so moving work to threads does not let the form flood race past its
hourly limit. Inside a SQLite `/join` request, the store calls share one
connection and one transaction, committed once at the end in the same order
and with the same durability as before. The load test still accepts exactly 2
flood posts and refuses 48.

On Postgres, limit checks use a transaction advisory lock keyed by the limit
and its email or address instead of one process-wide lock, so different
visitors do not wait for each other while the same key stays serialized. Each
`/join` request also shares one Postgres connection for its store calls. Every
store call still commits or rolls back on exit as before, but a 200-request
burst opens one connection per request instead of many connections per
request.

The full schema setup and validation now runs once per process for each store
target, validated at startup and when a target is first used. Store calls no
longer run `ensure_table()` each time. Explicit `ensure_table()` still runs the
full check, so schema mismatch tests and repair paths still catch missing,
extra or wrong-typed columns. For SQLite, the file header's schema cookie is
checked so an outside DDL change still triggers setup and repair without
opening a database connection on every call. For Postgres, a dropped table on
`add` invalidates the cached check once and retries after setup.

## What the site can take today

On the local SQLite run, 50 concurrent requests finish in about 0.4 seconds or
less. At 200 concurrent requests, the home page and `/healthz` finish in about
0.3 seconds or less and an unauthenticated `/owner` request in about 0.9
seconds or less. The slowest 200-signup request is 1.242 seconds, 1.31 seconds
faster than the 2.556 second baseline and below the 5 second limit. Form flood,
target and parameter guards refuse plainly without 500s and without locking out
a normal visitor. Fifty simultaneous signups all land, with rows matching
accepted answers and no duplicates or partial rows. Memory and file handles
return to their starting levels after the run.

## Real Postgres

The existing `Real Postgres` CI job runs the same 200-concurrent `/join` case
against its real Postgres 16 service container. On commit `d795fe9` the job
reported:

- `postgres_join_200`: 200 requests, 0 failures, slowest **1.748 s**, p95
  **1.711 s**, statuses `303:200`.
- In the same CI run, the SQLite `join_200` case measured slowest **0.758 s**,
  p95 **0.730 s**, statuses `303:200`.
- The Real Postgres tests finished with `20 passed`, and the job now runs
  pytest under `set -o pipefail` so a failing test fails the job instead of
  hiding behind `tee`.

Before sharing one Postgres connection per request, the same CI case measured
4.573 s slowest and 4.422 s p95, and one run timed out at the 8 second client
limit. Sharing the connection keeps Postgres well under the same 5 second
limit without adding a database or changing the plan.

## Where pressure remains

The signup form post under high concurrency is still the slowest path because
one uvicorn worker, one SQLite file and SQLite commits still serialize writes.
Offloading the blocking work stops it from stalling the event loop, removing
the repeated schema check and sharing one request transaction reduced the
slowest 200-signup request from 2.556 seconds to 1.242 seconds locally and to
0.758 seconds in CI. On real Postgres the 200-signup case is 1.748 seconds in
CI, also under the 5 second limit. A slow disk or a much larger burst can
still push form posts past 5 seconds. The form limits protect the store from
abuse, and the global mail cap turns mail off after 20 sends per hour without
dropping signup rows.

No host setting was changed. Render plan, region, worker count and database
settings remain Jermont's decision.

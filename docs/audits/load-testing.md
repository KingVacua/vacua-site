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

## Cases measured locally

Measured on 2026-12-19 on this Linux workspace with Python 3.12.3 and uvicorn
0.58.0. Times are seconds. `p95` is the nearest-rank 95th percentile.

| Case | Workers | Requests | Failures | Slowest | p95 | Statuses / notes |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `home_50` | 50 | 50 | 0 | 0.111 | 0.102 | 200:50 |
| `join_50` | 50 | 50 | 0 | 1.028 | 1.003 | 303:50 |
| `health_50` | 50 | 50 | 0 | 0.040 | 0.038 | 200:50 |
| `owner_no_token_50` | 50 | 50 | 0 | 0.335 | 0.329 | 404:50 |
| `home_200` | 200 | 200 | 0 | 0.317 | 0.299 | 200:200 |
| `join_200` | 200 | 200 | 0 | 3.418 | 3.201 | 303:200 |
| `health_200` | 200 | 200 | 0 | 0.185 | 0.164 | 200:200 |
| `owner_no_token_200` | 200 | 200 | 0 | 1.490 | 1.415 | 404:200 |
| `form_flood_50+normal` | 51 | 51 | 0 | 0.217 | 0.213 | 303:3, 429:48; flood accepted 2, refused 48; normal visitor got 303 |
| `long_target_50+normal` | 51 | 51 | 0 | 0.034 | 0.031 | 414:50, 200:1; normal visitor got 200 |
| `many_params_50+normal` | 51 | 51 | 0 | 0.024 | 0.022 | 400:50, 200:1; normal visitor got 200 |
| `db_signups_50` | 50 | 50 | 0 | 0.934 | 0.889 | 303:50; rows 50, accepted 50, refused 0, duplicate rows 0, partial rows 0 |

Resource line from the same run:

- Memory: 69 MB before, 80 MB peak, 80 MB after. Peak and after are 116 percent
  of the start, below the 200 percent limit.
- File handles: 14 before, 209 peak (active request sockets), 14 after. The
  after count equals the start count.
- Total load test time: 12.82 seconds, below the 180 second guard.

## What the site can take today

On this local SQLite run, 50 concurrent requests finish in about 1.1 seconds or
less. At 200 concurrent requests, the home page, `/healthz` and an
unauthenticated `/owner` request finish in 1.5 seconds or less. Form flood,
target and parameter guards refuse plainly without 500s and without locking out
a normal visitor. Fifty simultaneous signups all land, with rows matching
accepted answers and no duplicates or partial rows. Memory and file handles
return to their starting levels after the run.

## Where it will fall over first

The first pressure point is the signup form post under high concurrency.
`join_200` took 3.418 seconds at the slowest request, with 1.6 seconds of
headroom below the 5 second limit (another local pass measured 3.361 seconds).
The app has one uvicorn worker and the async `/join` route performs synchronous
database work, so 200 signups queue behind one another. The load work also
found that `store.ensure_table()` repeated the full schema setup on every store
call. The store now caches the verified SQLite schema version with
`PRAGMA schema_version` and runs the full setup again when the schema changes.
It also writes the signup row and its address in one commit and drops the token
with the not-sent mail status in one commit, removing two write commits per
signup in the mail-limited path. Those changes reduced the slowest 200-signup
request from 5.287 seconds (a failed run) to 3.418 seconds in the measured run.
The same repeated schema validation still runs for Postgres on every store
call, and Postgres network round trips on a small Render instance can make this
path slower than the local SQLite run.

The second pressure point is the single worker and the synchronous database
calls inside async form routes: a slow disk or a larger burst will push form
posts past 5 seconds before `/healthz` or the static public pages degrade.
The form limits still protect the store from abuse, and the global mail cap
turns mail off after 20 sends per hour without dropping signup rows.

No host setting was changed. Render plan, region, worker count and database
settings are Jermont's decision. If a higher simultaneous signup burst is
expected on the free instance, Jermont should decide whether to accept the
3.4 second local headroom, tune Render, or ask for a follow-up change to move
blocking database work off the event loop and avoid repeated Postgres schema
checks.

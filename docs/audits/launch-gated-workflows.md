# Launch-gated workflows

A red run must always mean a real break. Before launch, a scheduled workflow
that needs a launch value cannot do its work. It must not run, fail, or show
red because a value is absent. It must skip in plain words and say what is
missing.

## Workflows that need a launch value

The shared catalog in `scripts/launch_gate.py` is the one place to change the
list. Every gated job calls this helper as its first step after checkout.

| Workflow | File | Job | Needs exactly | Also needs |
| --- | --- | --- | --- | --- |
| `audit poll` | `.github/workflows/audit-poll.yml` | `poll` | `DATABASE_URL`, `VACUA_EMAIL_SENDER`, `RESEND_API_KEY`, `VACUA_INTAKE_URL`, `VACUA_INTAKE_TOKEN` | The audit intake endpoint to answer. `VACUA_REQUEST_EMAIL` is optional: when empty, owner notices use `VACUA_EMAIL_SENDER`. |
| `domain cutover` | `.github/workflows/cutover.yml` | `cutover` | `VACUA_BASE_URL`, `VACUA_EMAIL_SENDER` | The live site and DNS apex pointing at Render. The `freshness` job in the same file needs no launch value and is not gated. |
| `launch readiness` | `.github/workflows/launch-readiness.yml` | `readiness` | `VACUA_BASE_URL`, `VACUA_OWNER_TOKEN`, `VACUA_EMAIL_SENDER` | The live site. Before all three are set, the gate summary names what is missing and the existing issue is left unchanged. |
| `live watch` | `.github/workflows/live-watch.yml` | `watch` | `VACUA_BASE_URL`, `VACUA_OWNER_TOKEN`, `VACUA_BYPASS_TOKEN` | The live site at `VACUA_BASE_URL`. |
| `live site check` | `.github/workflows/live-site-check.yml` | `check` | `VACUA_BASE_URL`, `VACUA_BYPASS_TOKEN` | The live site at `VACUA_BASE_URL`. |
| `site health` | `.github/workflows/site-health.yml` | `health` | `VACUA_BASE_URL` | The closed site at `VACUA_BASE_URL`. |
| `work calls` | `.github/workflows/loop-calls.yml` | `calls` | `VACUA_BASE_URL` | The site at `VACUA_BASE_URL`. The gate skips until the address is set. |
| `performance budget` | `.github/workflows/perf-budget.yml` | `budget` | `VACUA_BASE_URL` | The live site at `VACUA_BASE_URL`. |
| `owner digest` | `.github/workflows/owner-digest.yml` | `digest` | `DATABASE_URL`, `VACUA_EMAIL_SENDER`, `RESEND_API_KEY` | The owner digest recipient is fixed in the digest code. |
| `retention` | `.github/workflows/retention.yml` | `retention` | `VACUA_BASE_URL`, `VACUA_OWNER_TOKEN`, `DATABASE_URL`, `VACUA_BACKUP_KEY` | The live store, today's encrypted backup artifact and the key that unlocks it. |
| `store backup` | `.github/workflows/store-backup.yml` | `backup` | `VACUA_BASE_URL`, `VACUA_OWNER_TOKEN`, `VACUA_BACKUP_KEY` | The live site at `VACUA_BASE_URL` and the key that encrypts each backup. |
| `store integrity` | `.github/workflows/store-integrity.yml` | `live` | `VACUA_BASE_URL`, `VACUA_OWNER_TOKEN`, `VACUA_BACKUP_KEY` | The live site and the key that unlocks the encrypted backup artifact. The `rehearsal` job in the same file uses a temporary database and is not gated. |

`VACUA_SECRET_KEY` is required by the Render app at start, but no scheduled
workflow reads it, so no gate lists it. `VACUA_BACKUP_KEY` is the one added
secret name; it encrypts and unlocks the store backups. The existing
repository variable `VACUA_BASE_URL` and existing repository secrets are reused
by the gate step.

These workflows are not launch-gated because they need no launch value:
`site self check` and `freshness` run local checks; `signup e2e`,
`site tests` and `pre-push audit` run local tests or checks. Their red runs are
real breaks already.

## The shared front step

```yaml
      - name: Check launch values
        id: launch_gate
        env:
          VACUA_BASE_URL: ${{ vars.VACUA_BASE_URL }}
          VACUA_OWNER_TOKEN: ${{ secrets.VACUA_OWNER_TOKEN }}
        run: python3 scripts/launch_gate.py "store backup"
```

If any needed value is empty or absent, the helper:

- prints one plain line: `SKIP <workflow>: needs <missing names>.`;
- writes the missing names to the step summary (`GITHUB_STEP_SUMMARY`);
- writes `ready=false` to `GITHUB_OUTPUT`;
- makes no network call, writes no store or issue, and exits 0.

Every step after the gate has `if: steps.launch_gate.outputs.ready == 'true'`.
When the gate skips, those steps do not run. The job stays visible and green,
with the skip line and the step summary on its run page. When every value is
set, the helper prints `READY <workflow>: all launch values are set.`, writes
`ready=true`, and the normal work runs. If that work then fails, the run is red
with its own reason.

## What the check refuses

`scripts/launch_gate_check.py` reads every workflow, runs the helper in a child
process with temporary step files, and prints one plain `FAIL` line per fault:

- `FAIL a missing value that is not named in the skip line: ...` — every needed
  value must be named in the skip line and the step summary.
- `FAIL a job that reaches the network with a missing value: ...` — the gate
  must come directly after checkout, before any other step.
- `FAIL a skip line written while every value is set: ...` — with all needed
  values present, the helper must print READY, not SKIP.
- `FAIL a skip that returns a pass to a dependent step: ...` — every later
  step and every dependent job must check the gate's ready output.
- `FAIL any workflow that needs a value but has no skip step at all: ...` —
  every workflow job that reads a launch value must have the shared gate step.

`tests/test_launch_gate.py` has one clean check and one break test for each of
the five refusals. Each break test copies the repo, breaks one thing in the
copy, and requires `scripts/launch_gate_check.py` to print the matching FAIL
line and exit non-zero. No network call is made.

## Launch-day steps for Jermont

No workflow edit is needed on launch day. Set these existing repository values
under **Settings → Secrets and variables → Actions**:

1. Variable `VACUA_BASE_URL` = the live site address, for example
   `https://vacua-site.onrender.com` or `https://vacuainterval.com`.
2. Secret `VACUA_OWNER_TOKEN` = the owner token from Render.
3. Secret `VACUA_EMAIL_SENDER` = the verified sender address from Render.
4. Secret `RESEND_API_KEY` = the Resend key from Render.
5. Secret `DATABASE_URL` = the live Postgres address from Render.
6. Secret `VACUA_INTAKE_URL` = the audit intake endpoint.
7. Secret `VACUA_INTAKE_TOKEN` = the bearer token the audit intake expects.
8. Optional: secret `VACUA_REQUEST_EMAIL` for owner request notices. If empty,
   notices go to the sender address.
9. Secret `VACUA_BACKUP_KEY` = the key that encrypts the daily store backup.
   Make one with `python scripts/backup_crypto.py keygen --out backup-key.txt`
   and keep the key file safe in a safe place off GitHub.

The live site and its domain must also be up and pointed at Render. Then the
next scheduled run of each workflow runs its normal work. To prove one at once,
open **Actions → the workflow → Run workflow** and check the run page. The
step summary lists every missing value until all are set.

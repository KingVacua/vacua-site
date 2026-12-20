# Launch readiness

`scripts/launch_readiness.py` gives Jermont one issue to read on a phone. It
checks seven launch steps from outside the app and updates one GitHub issue
titled `Launch readiness` in place. It never prints a secret value.

The tests are in `tests/test_launch_readiness.py`. They use fake HTTP, DNS and
GitHub answers only. No real site, API or mail is called.

## Steps and where they are checked from

| Step | Checked from | Done when |
| --- | --- | --- |
| Site answers on the base URL | `GET <base>/healthz` | The answer is HTTP 200 with `ok`. |
| URL resolves in DNS | DNS lookup for the base URL host | The host resolves to at least one address. |
| Owner key on the site is long enough | setting `VACUA_OWNER_TOKEN` | The setting has 32 to 4096 plain characters. The issue says only `set` or `not set`. |
| Store answers a read | `GET <base>/owner/export` with the owner key in the `Authorization: Bearer` header | The export is HTTP 200 JSON with a `tables` object. |
| Mail sender is set | setting `VACUA_EMAIL_SENDER` | The setting is set. The issue says only `set` or `not set`. |
| Database is reachable | `GET <base>/healthz` database ping | The health check answers HTTP 200 `ok`. HTTP 503 is not done. |
| Newest store backup run passed | GitHub Actions run `store-backup.yml` | The newest run is completed with conclusion `success`. |

Each step state is `done`, `not done` or `unknown`. A timeout is always
`unknown`, never `done`. A queued or running backup run is `unknown`. A
missing owner key makes the store read `unknown`, because the export needs
that key. A wrong or missing value never prints the value.

## Issue lines

The issue body starts with `<!-- launch-readiness -->` and an `Updated:` UTC
time. It has one table line per step with columns `Step`, `State`, `Detail`
and `Checked from`. Under the table, each `not done` step has one `Next step:`
line for a phone. Each line names what to click, the site to open and the
exact setting name. There are seven steps and no other issue is opened.

The script finds an existing issue with the exact title `Launch readiness` in
any state and updates that issue body in place. It opens one issue only when
none exists. Running the script twice updates the same issue number.

## Refusals and errors

The script refuses before any network call and prints one plain `Error:` line
when:

- `VACUA_BASE_URL` is empty or not a plain http or https address with a host.
- The GitHub issue settings are missing or not valid.
- The GitHub API fails while reading the newest `store-backup.yml` run, finding
  the issue, updating it or creating it.
- The issue cannot be found or created.

An API error does not leave a half-written issue. The script prints one plain
line and exits 1. It exits 0 after it updates the issue, even when steps are
`not done` or `unknown`.

## Workflow and settings

`.github/workflows/launch-readiness.yml` runs daily at 15:37 UTC and by hand
with `workflow_dispatch`. It uses the built-in `${{ github.token }}` to write
the issue, with job permissions `contents: read`, `issues: write` and
`actions: read`. It adds no new secrets. It reads existing repository
variable `VACUA_BASE_URL` (using the default Render address
`https://vacua-site.onrender.com` until the variable is set) and existing
repository secrets `VACUA_OWNER_TOKEN` and `VACUA_EMAIL_SENDER`. The script
itself still refuses when its `VACUA_BASE_URL` is empty.

The schedule keeps the repository workflow guard rule: the audit poll workflow
moves one minute to minutes 8, 23, 38 and 53 so no two scheduled workflows
start at the same hour and minute.

## Run and tests

Run `python scripts/launch_readiness.py` with the same settings as the
workflow. `tests/test_launch_readiness.py` covers every step state (`done`,
`not done`, `unknown`), the empty base URL refusal, the issue-not-found
refusal, API errors, the never-print-a-secret rule, one issue updated on a
second run, Bearer header use, workflow timing and permissions, and the docs.

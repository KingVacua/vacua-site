# Domain cutover and content freshness

Two checks keep the site ready for the day `vacuainterval.com` is approved and
keep the public words honest after that.

## Check the domain cutover

Run from the repo:

```sh
python scripts/cutover_check.py
```

The script asks one question: has `vacuainterval.com` reached this site yet.
It checks DNS for `vacuainterval.com` first, then asks
`https://vacuainterval.com/healthz` for HTTP 200 `ok`.

While the domain does not answer, the script prints one line and exits 0:

```text
Waiting: vacuainterval.com has not reached this site yet.
```

The GitHub issue titled `Domain cutover` stays open in place. Before cutover
its body is one short line:

```text
Waiting for vacuainterval.com.
```

When the domain answers, the script runs the existing checks against
`https://vacuainterval.com` instead of the old `onrender` address and prints
one line per check as ready or not ready:

- `smoke_live.py` — the live smoke check with one reserved test signup and
  removal link.
- `dns_check.py` — both `vacuainterval.com` and `www.vacuainterval.com` point
  at the Render site.
- `signup e2e (read-only)` — the refused-input tests from
  `tests/test_signup_e2e.py`, which store no row.
- `launch_check.py` — the launch content checks, with marked launch lines
  reported as open but not failed.

When all checks are ready, the lines are:

```text
smoke_live.py: ready - all smoke steps passed
dns_check.py: ready - vacuainterval.com and www.vacuainterval.com are correct
signup e2e (read-only): ready - read-only signup checks passed
launch_check.py: ready - content check ok
Stale settings: none.
```

A not ready line looks like
`smoke_live.py: not ready - <plain reason>`. A not ready check makes the script
exit 1 after it updates the issue. The issue body holds the check table with
one row per check.

## Stale settings

When the domain is live, the script also reads three settings and reports any
that still point at the old address. It only reads them. It never writes a
setting or a secret. It never prints a setting value or a customer email.

Each stale setting has one plain line:

```text
Stale setting: repository variable VACUA_BASE_URL still points at the old address; set it to https://vacuainterval.com.
Stale setting: VACUA_EMAIL_SENDER still points at the old address; set it to an address at vacuainterval.com.
Stale setting: contact.address still points at the old address; set it to an address at vacuainterval.com.
```

`VACUA_BASE_URL` is the GitHub repository variable. `VACUA_EMAIL_SENDER` is
the mail sender setting. `contact.address` is the public contact line in
`app/content.py`.

## Check content freshness

Run from the repo:

```sh
python scripts/freshness.py
```

The script reads the public content sources: `app/content.py`,
`app/sample_report.py` and the templates in `app/templates/`. It checks these
items and prints one line per item into one GitHub issue titled `Freshness` in
place:

- `price` — every price and billing period agrees with `services.price`.
- `service name` — the public brand and the service name agree across the
  public sources.
- `promises` — no other mail, cancel any time, one mail and the status line
  agree across the pages.
- `dated text` — the newest date in the templates or public content is under
  90 days old. With no dated text the item is fresh.

The script prints one summary line, for example:

```text
Freshness: price ok; service name ok; promises ok; dated text fresh.
```

The issue body has one line per item. A disagreement or dated text 90 days old
or more makes the script exit 1. The script only reports. It never changes what
the page says.

## Workflow

`.github/workflows/cutover.yml` runs every 6 hours at minute 7 and by hand.
The `cutover` job runs `scripts/cutover_check.py`. A second schedule at 07:29
UTC runs the `freshness` job daily, and the `freshness` job can also be run by
hand. Both jobs keep their own issue in place with the built-in token.

Workflow-level permissions are `contents: read` only. Each job grants
`issues: write` on the job itself. No other workflow file or `site_check.py`
changed.

## Tests

`tests/test_cutover_check.py` uses fake DNS, health, checks and GitHub answers
only. It covers the domain not pointing yet, DNS pointing but health not
answering, the domain pointing with all checks ready, one check not ready,
each stale setting named, no secret printed, one in-place issue and the
workflow schedule and permissions.

`tests/test_freshness.py` uses local content and template fixtures only. It
covers fresh content, no dated text, price disagreement, service name
disagreement, promise disagreement, dated text over 90 days, the 90 day
boundary, issue update in place and the docs. No test calls the real network.

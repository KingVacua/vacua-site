# Site funnel check (S37)

A real-browser proof of the whole buyer path: from a public page, through the
one request call to action, to a saved request that shows on `/owner`, to the
mail the visitor gets. The same run also proves the signup confirmation mail
and its removal link.

## What a buyer does

1. Open `/`.
2. Find the one call to action, "Request a scan", and follow it to
   `/services#request`.
3. Fill the request form with a name, an email address at the fixture domain
   `example.com`, the repository address and one plain problem line.
4. Answer the person check and send the form.
5. Read the page answer: "Thank you. Your request is saved. I reply by email
   with the next step."
6. The owner opens `/owner?token=...` and sees the name, problem text and time.
7. The visitor gets a confirmation mail and a private status link mail.

The same request call to action is also followed from `/sample-report` and
`/fix/actions-billing-limit`, so every entry point is proven. The signup form
on `/` is used once to prove the confirmation mail, the confirm link and the
removal link.

## What it proves

- `PASS entry /:` the one call to action led to `/services#request` and the form answered with its sent line.
- `PASS entry /sample-report:` the one call to action led to `/services#request` and the form answered with its sent line.
- `PASS entry /fix/actions-billing-limit:` the one call to action led to `/services#request` and the form answered with its sent line.
- `PASS empty fields:` empty name, email and repository were refused and stored nothing.
- `PASS bad email:` a bad email was refused with HTTP 400 and stored nothing.
- `PASS request mail:` owner notices and visitor confirmations for 3 entry points reached the file mailer with real bodies and correct subjects.
- `PASS signup confirmation mail:` the file mailer got the right subject, a real body and an absolute confirm link.
- `PASS removal link:` one use showed "You are off the list." and removed the signup address from the waitlist.
- `PASS request stored:` all 3 requests are stored once in the temporary SQLite file.
- `PASS owner page:` the token opened `/owner` and showed each name, problem text and time.
- `PASS page status:` no page threw a 500 on this run.
- `PASS response time:` every page and form answer took under 2 seconds on this machine.

The run uses a free local port, a temporary SQLite file and the file mailer
(the log provider, never Resend). It sends no real mail and touches no real
store.

## What the check refuses

The check prints one plain `FAIL` line per fault and exits non-zero when any
fault is found:

- `form accepted an empty field`
- `form accepted a bad email`
- `form sent no mail`
- `a link in the mail is not absolute`
- `removal link did not remove`
- `owner page did not show the request`
- `request stored twice on a double submit`
- `any page threw a 500`
- `any page took over 2 seconds to answer on this machine`

It also fails on a wrong mail subject, a missing real body, a wrong recipient,
a confirm link that does not confirm, an owner token shown in the page body,
and a signup address still on the owner page after the removal link.

## What the pass found and fixed

- Real browser form posts failed with HTTP 403. With `Referrer-Policy:
  no-referrer`, Chromium sends `Origin: null` for a same-origin form post, and
  the same-origin guard refused it. The guard now accepts `Origin: null` only
  when the browser-set `Sec-Fetch-Site` header is `same-origin`. A crafted
  request with `Origin: null` and no fetch metadata header is still refused.
- A double submit stored the request twice. The request form now carries one
  hidden per-render `form_nonce`, and the server accepts that nonce only once.
  Existing repeat posts without the nonce stay under the existing limits.
- The owner request list showed only the date. It now shows the time too, for
  example `2026-12-22 15:30 UTC`.
- No empty-field, bad-email, mail, link, removal, owner-visibility, 500 or slow
  page fault was found.

The change adds a hidden field to the request form, no asset and no JavaScript.
The public page, stylesheet and image byte budgets stay as they are.

## Break tests

`tests/test_funnel_check.py` copies the repo to a temporary folder for each
break, like the other rehearsal breaks:

- break the file mailer so no mail is handed over, then require
  `FAIL form sent no mail:` and a non-zero exit;
- disable the one-time form nonce so a double submit stores two rows, then
  require `FAIL request stored twice on a double submit:` and a non-zero exit.

The clean-tree test runs the real command and requires every `PASS` proof line
and the summary line.

## Run it again

From the repo root, on a laptop with a temporary SQLite store:

```sh
python scripts/funnel_check.py
```

Against a Postgres database, set `DATABASE_URL` to the Postgres address:

```sh
DATABASE_URL=postgresql://vacua:vacua@localhost:5432/vacua_test python scripts/funnel_check.py
```

The same browser steps and proofs run in both cases. On Postgres the check
reads the saved request, waitlist and removal rows from Postgres through
`DATABASE_URL`, prints `PASS postgres run:`, and cleans up its own fixture
rows. The Real Postgres CI job runs this command on a real Postgres service;
the Unit tests job still uses SQLite and stays fast.

The check needs Playwright Chromium or a local Chrome or Chromium, the same as
`scripts/visual_check.py`. It prints one PASS line per proof, or one FAIL line
per fault, and one summary line. It exits 0 only when every proof passes.

## Postgres proofs (S38)

- `PASS same email together:` two people with the same email at the same moment end with 1 waitlist row and 2 of their own service requests.
- `PASS request stored:` all 3 entry-point requests are stored once in the Postgres database named by `DATABASE_URL`.
- `PASS postgres run:` the signup, confirm, removal and owner rows were proved in Postgres, not in a temporary file.
- `PASS owner page:` the owner token opened `/owner` and showed each name, problem text and time from the Postgres rows.
- `PASS request mail:` owner notices and visitor confirmations reached the file mailer with real bodies and correct subjects.
- `PASS signup confirmation mail:` the confirm link is absolute and confirms the address in Postgres.
- `PASS removal link:` one use removes the signup from Postgres and `/owner` no longer shows it.

What the Postgres run refuses, with one plain `FAIL` line per fault:

- `Postgres run not proven when DATABASE_URL is set` — `DATABASE_URL` is not a Postgres address, Postgres did not answer, the app failed to start on Postgres, or the saved rows were not found in Postgres.
- `two people with the same email at the same moment did not end with one waitlist row and their own requests`
- all the earlier refusals still apply: empty field, bad email, no mail, relative mail link, failed removal, missing owner row, double-submit duplicate, a 500, and a page over 2 seconds.

The break test for the Postgres refusal lives in `tests/test_postgres.py` and
runs in the Real Postgres job. It forces the copied app to use SQLite while
`DATABASE_URL` names Postgres and requires the `FAIL Postgres run not proven`
line.

## Live funnel check (S38)

`scripts/funnel_live.py` is one real-browser pass against the deployed site.
It reads `VACUA_BASE_URL` and `VACUA_OWNER_TOKEN` from the environment.

Run it by hand after launch, from the repo root:

```sh
VACUA_BASE_URL=https://your-site VACUA_OWNER_TOKEN=the-owner-token python scripts/funnel_live.py
```

When either value is missing, it prints one plain line and exits 0 without a
browser call or network call:

```text
SKIP funnel live: VACUA_BASE_URL or VACUA_OWNER_TOKEN is not set.
```

On a live site it:

1. opens `/` in a browser;
2. finds the one request call to action and follows it to `/services#request`;
3. signs up with a fresh test address at the fixture domain `example.com`;
4. proves the test address appears on `/owner` with the owner token;
5. uses the removal link once and proves `/owner` no longer shows the address.

The test address uses the fixture domain `example.com`, the same domain the
local check owns. No test address is left on the owner page after a pass.

What the live run refuses, with one plain `FAIL` line per fault:

- `a SKIP with a value missing but reported as pass` — a run cannot pass with a missing setting.
- `live run reported pass without setting up a request` — the signup was not submitted or the test address never appeared on `/owner` before removal.
- `a test address left on the owner page` — the test address is still shown on `/owner` after the removal link.
- `any page took over 2 seconds to answer on this machine`
- `any page threw a 500`
- `removal link did not remove`, `form sent no mail`, `missing call to action` and a missing `/owner` row.

`tests/test_funnel_live.py` runs the live script against a local site with the
file mailer, and has break tests for each new refusal: skipping a value but
reporting pass, passing without setup, leaving the test address on the owner
page, and a page over 2 seconds. It never touches the real deployed site.

### Launch-day step for the live check

No workflow edit is needed on launch day.

1. Set the repository variable `VACUA_BASE_URL` to the live site address
   (`https://your-site`). `live-watch.yml` already reads it.
2. Set the repository secret `VACUA_OWNER_TOKEN` to the same owner token used
   in Render. The live-watch workflow uses the existing secret; no new secret
   name is needed.
3. The existing `live watch` workflow runs every 15 minutes. Its new step
   `Check the live buyer funnel` prints the one `SKIP` line until both values
   are present, then runs the real-browser pass on the next scheduled run.
4. To prove it at once, open GitHub **Actions → live watch → Run workflow**.
   A green run shows the `PASS funnel live:` summary; a red run shows one plain
   `FAIL` line per fault.

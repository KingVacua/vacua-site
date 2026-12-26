# VacuaInterval site

The public site for VacuaInterval. The main page is under construction and shows
the official logo, a short notice, a link to the live service pages and the
waitlist form. The service pages sell the GitHub Actions audit and repair
service. The browser social world, avatars, areas and the boundary between cash
and game currency are described in [docs/WORLD.md](docs/WORLD.md).

A local Godot 3D prototype, "VacuaInterval - First Light", lives in `game/`
with its tools and web export slot. It is not live to the public. See
[docs/GAME.md](docs/GAME.md) for the project layout, commands, budgets and
boundaries. No public game accounts, online play or game purchases exist yet.
The service pages are live.

## Edit the words

The working method is in [docs/METHOD.md](docs/METHOD.md). The shared map of every layer, its one source and its guard is in [docs/FOUNDATION.md](docs/FOUNDATION.md); prove it with `python scripts/foundation_check.py`. Where every public word lives and how to change it is in [docs/CONTENT.md](docs/CONTENT.md).

To edit public words, change the text in `app/content.py`, grouped by page.
Run `python scripts/launch_check.py` to find lines marked TODO before launch.
Run `python scripts/public_words_check.py` to check public words. Any
allowance needs an exact word, route and one-line reason in
`scripts/public_words_allow.json`; a missing reason or a stale entry fails the
check. Read `docs/audits/public-words.md` for the route list and banned groups.
The visitor audit of every public page and the home page changes are in
[docs/audits/site-attraction-1.md](docs/audits/site-attraction-1.md).
The shared page layout, one pricing block and page parts are in
[docs/audits/site-templates.md](docs/audits/site-templates.md).
The guided first-visit track and the Start here strip are in
[docs/audits/site-first-visit.md](docs/audits/site-first-visit.md).
Page weight, compression, print style and cache checks are in
[docs/audits/site-speed.md](docs/audits/site-speed.md).
The claim-by-claim truth check, sample report pass/fail lines, FAQ, limits page
and one `Last updated` date source are in
[docs/audits/site-freshness.md](docs/audits/site-freshness.md).
The one price and cancel source, claim-to-code drift guard, date staleness
guard, sitemap and robots base address, and canonical and share meta checks are
in [docs/audits/site-truth-guard.md](docs/audits/site-truth-guard.md).
The 12-page `/fix/` library, its shared template and data file, index, internal
links and guard coverage are in
[docs/audits/site-fix-library.md](docs/audits/site-fix-library.md).
The browser visual pass, screenshots and tap-target fix are in
[docs/audits/site-visual-pass.md](docs/audits/site-visual-pass.md).
The real-browser buyer funnel check, its proofs, faults and refusals are in
[docs/audits/site-funnel.md](docs/audits/site-funnel.md).
The machine-readable JSON-LD, llms.txt and Atom feed are in
[docs/audits/site-machine-readable.md](docs/audits/site-machine-readable.md).
The launch-gated workflows, their exact needed values, skip line and launch-day
steps are in
[docs/audits/launch-gated-workflows.md](docs/audits/launch-gated-workflows.md).
Run `python scripts/truth_guard.py` to check public claims and page dates.
The Godot 3D prototype has its own tools: `python3 scripts/godot_check.py`
(static checks, plus headless import and tests when Godot is installed),
`python3 scripts/game_bench.py` (frame-time report on a GPU machine) and
`python3 scripts/game_build.py` (Web export into the ignored `app/game_web/`
slot). See [docs/GAME.md](docs/GAME.md).
Run `python scripts/link_check.py` to check every public link, static file, anchor,
form and closed internal path, and `python scripts/a11y_check.py` to check
keyboard and screen-reader access, labels, headings, live regions, form error
text and colour contrast.

## Run every check

Run one command from the repo:

```sh
python scripts/site_check.py
```

It runs the foundation check, public words check, link check, accessibility check,
phone layout check, private route access check, store roundtrip check, settings
check, launch checks, the Godot static check and the full test suite. It prints one plain line
per check. A failed or crashed check does not stop the rest. The last line is
`All checks passed.` or `Failed: names.`.
It exits non-zero on any failure.

The workflow [.github/workflows/site-self-check.yml](.github/workflows/site-self-check.yml)
runs the same command every Monday at 09:26 UTC and by hand. On a failure it
opens one issue titled `Site self check failed`, assigned to KingVacua, with
the failing check names and the plain output tail. Later failures add a comment
to that issue. When a later run passes, it closes the issue.

## Fix library sync

The `/fixes` library shows a copy of the knowledge notes. The copy stays
current by machine:

- `.github/workflows/fix-library-sync.yml` runs once a day at 06:43 UTC and by
  hand. It reads `plans/knowledge/ci-causes.md` from `KingVacua/pre-push-audit`
  `main` as a public read-only file, so no write token is needed. When the
  notes differ from `app/data/ci-causes.md`, it copies them, runs
  `python scripts/build_ci_fixes.py`, updates `app/data/ci_fixes_state.json`
  with the copy date and rule ids, bumps `app/dates.py` when the copy date is
  newer, and pushes the branch `fix-library-sync` without force. It then opens one pull request or updates the open one. The
  pull request uses this repository's own built-in token (`contents: write`,
  `pull-requests: write`). If this repository blocks the built-in token from
  opening pull requests, the workflow uses the route the other site workflows
  use: it opens or updates the issue `Fix library behind the notes` with the
  branch name and a one-click compare link, using the built-in token's
  `issues: write` scope.
- `.github/workflows/fix-library-stale.yml` runs once a day at 06:47 UTC and by
  hand. It reads the same notes and fails when the site copy is more than one
  day behind. It opens or updates one issue titled
  `Fix library behind the notes` while the copy is behind and the sync pull
  request waits, and closes that issue by itself when the sync lands.
- The `/fixes` hub shows a `Last checked` line with the rule count and the copy
  date from `app/data/ci_fixes_state.json`.

When a sync pull request waits, a person sees one open pull request named
`Update the fix library copy` with the new notes copy, fix JSON and state
file, and all normal checks running on it. The live `/fixes` page keeps the
old `Last checked` date until the change lands. If the pull request stays open
past one day, the stale check turns red and the issue opens; both clear by
themselves after the sync lands. No data is deleted and no branch is
force-pushed.

## Launch readiness

`scripts/launch_readiness.py` checks seven launch steps from outside the app
and updates one GitHub issue titled `Launch readiness` in place. Open that
issue on your phone to see what is done, what is left and the next click. It
runs daily at 15:37 UTC and by hand from
`.github/workflows/launch-readiness.yml` with the built-in token and no new
secrets. See [docs/audits/launch-readiness.md](docs/audits/launch-readiness.md).

## Store integrity

`scripts/store_integrity.py --rehearsal` proves the real backup and restore
round trip in two temporary SQLite databases with sample rows, with no live
site and no secrets. `scripts/store_integrity.py --live` checks the owner
export against the schema and value bounds, compares the newest backup with
the live rows, and restores it into a temporary database. It updates one
GitHub issue titled `Store integrity` in place with the rows `schema`, `row
invariants`, `backup freshness`, `restore round trip` and `rehearsal result`.
Both modes print no secret or customer email, so the output is safe to paste
into an issue. The workflow `.github/workflows/store-integrity.yml` runs daily
at 16:11 UTC, by hand, and on pull requests for the rehearsal only. See
[docs/audits/store-integrity.md](docs/audits/store-integrity.md).

## Retention

`scripts/retention.py --rehearsal` works on a temporary copy of the store and
prints what it would do. `scripts/retention.py --live` ages out old store rows
on the real store, and `scripts/retention.py --erase <email or request id>`
removes one customer's rows and keeps one anonymous tombstone row. The age-out
rules and numbers are in `spec/retention_rules.json`: old requests are closed
and stripped after 400 days, audit and status rows are removed after 200 days,
and removed signups keep only an anonymous count. A store is changed only when
a valid backup exists for today, and backups are never edited. The workflow
`.github/workflows/retention.yml` runs daily at 11:42 UTC and updates one
GitHub issue titled `Retention` in place. See
[docs/audits/retention.md](docs/audits/retention.md).

## Domain cutover and freshness

Run `python scripts/cutover_check.py` to check whether `vacuainterval.com` has
reached this site yet. While it has not, the script prints one waiting line.
Once it answers, the script runs the live checks against the domain and names
any setting that still points at the old address, without writing settings.
Run `python scripts/freshness.py` to check that the price, service name,
promises and dated text in the public content agree and that the newest dated
text is under 90 days old. The workflow `.github/workflows/cutover.yml` checks
the domain every 6 hours and freshness daily, and updates one `Domain cutover`
issue and one `Freshness` issue in place. See
[docs/audits/domain-cutover.md](docs/audits/domain-cutover.md).

## Keyboard and screen-reader visitors

Every page has a skip link to the main content, one main heading and one main
landmark. Every field has a label. Links and buttons have names that make sense
on their own. Errors and status messages are shown in plain words and announced
by a live region. Keyboard focus is always visible. `scripts/a11y_check.py`
checks these rules on every public page state, form answer and the owner page.

## What it does

- `GET /` — the page, with three cards, the canon panel, and the signup form.
- `GET /services` — the repair and watch service, the price, and the request form.
- `GET /services/sample` — a short sample monthly report for a made-up repository.
- `GET /sample-report` — a real sanitized sample report.
- `GET /sample-work` — what a customer gets: checked, found, fixed and the cost.
- `POST /services/request` — validates one request, saves it in `service_requests`,
  sends one notice to the owner and one receipt to the visitor, and answers
  with one plain line. When `VACUA_INTAKE_TOKEN` is set, it then sends one
  intake dispatch; a failure or timeout is logged and the visitor answer stays
  the same. Over 5 requests per email or per client address in 10 minutes, a
  body over 2048 bytes, more than 10 stored requests per address or email, or
  100 stored requests in total is refused with a plain line.
- `POST /join` — checks the email, the "how did you find the site" choice, the
  age from 1 to 120, and the human check; saves one **unconfirmed** row with
  those answers; and sends one mail with one signed link.
- `GET /confirm?token=…` — checks the link and marks the address confirmed.
- `GET /leave?token=…` — removes that address and shows "You are off the list." A bad or used link shows "That link is not valid." and changes nothing.
- `GET /healthz` — answers 200 with `ok` when the app is up and the database
  answers, or 503 with `not available` when it does not. It never shows
  a connection string, database detail or a secret.
- `GET /robots.txt` — allows crawlers.
- `GET /.well-known/security.txt` — gives the security contact from `app/content.py`.

Security protections and where to change each limit are in
[docs/SECURITY.md](docs/SECURITY.md).

One waitlist table: `waitlist(id, email unique, source, found_via, age, created_at,
confirmed_at, token_hash, token_expires_at, token_sent_at)`. The join form asks
how the visitor found the site, their age, and a click-to-confirm "I am human"
check. The app makes the table on first use, adds missing columns to an older
table, and gives older rows an id. It also
makes small tables for signup attempts, removal tokens, service requests,
request attempts, address attempts, form refusals, mail sends and confirmation
mail sends. Waitlist and service request rows store the client address used for
stored-count caps.

Each public form keeps its own hourly and daily post count for each client
address in the database. A person check and a signed form-open time
mark doubtful posts unverified and send no mail. The app also caps mails per
hour. The owner page shows plain counts of refused posts and unverified
entries, and notes `mail not sent` when the cap stops a mail.

## How the list works

1. A signup saves the address as unconfirmed and mails one link.
2. The link is signed and expires after 48 hours. A guessed or edited link
   confirms nothing.
3. Only a confirmed address is on the list. The page count counts confirmed
   rows only.
4. A second signup of the same address changes nothing:
   - already confirmed: no mail, the page says so;
   - unconfirmed and the link is still in date: no second mail, the page says
     to open the earlier mail;
   - unconfirmed and the link expired: one new mail.

The app needs its settings before it starts. If a required setting is missing,
it stops at start and prints one line that names the missing setting.

One email address may try to sign up 5 times in 10 minutes. Over that, the form answers "Too many tries. Wait a few minutes and try again." with HTTP 429.
The window is 10 minutes and old attempts are cleared, so the same address can sign up again after the window.

Each address may hold 10 unconfirmed waitlist rows, and each email may hold one waitlist row. One email address may get one confirmation mail in 10 minutes; a resend inside that window gets the same plain wait line and no mail. Waitlist and service request rows store the client address for these caps. A limited signup is refused with HTTP 429 and never shown as a saved signup.

After a normal signup, the page shows a removal link for that address, and only a hash of its token is stored. Email sending for the removal link comes later.

## What the page says

| After | The page says |
| --- | --- |
| a signup that sent the mail | Check your email. (never "you are on the list") |
| a second signup, link still in date | Check your email. Open the link in the mail I sent earlier. |
| a signup where the mail service failed | Saved, not confirmed. I could not reach the mail service, so no email went out. |
| a good confirm link | Your address is confirmed. |
| a second signup of a confirmed address | You are on the list. That address was already confirmed. Nothing changed. |
| an expired link | That link has expired. Sign up again to get a new one. |
| a guessed or edited link | That link is not valid. |

## Canon panel

The page can show one character, one action and one image slot. The text comes
from `app/data/canon_panel.json`, a copy of one file in
[VacuaInterval-Canon](https://github.com/KingVacua/VacuaInterval-Canon), with
the source file and commit named in the data. Story facts are never written in
this repo. When the file is missing, the panel does not show and the page still
loads. See `app/data/README.md`.

## Environment variables

The app needs these settings. If `DATABASE_URL`, `VACUA_EMAIL_SENDER`,
`RESEND_API_KEY` or `VACUA_SECRET_KEY` is missing, it stops at start and names
the missing setting.

| Key | Required | Default | What it does |
| --- | --- | --- | --- |
| `DATABASE_URL` | yes | none | the Postgres address. A `sqlite://` address also works for local tests. |
| `VACUA_SECRET_KEY` | yes | none | 16+ characters, signs the confirm links. Keep it secret. |
| `VACUA_EMAIL_SENDER` | yes | none | the address site mail comes from. |
| `RESEND_API_KEY` | yes | none | the key for the mail provider. |
| `VACUA_REQUEST_EMAIL` | no | sender | the inbox for service request notices. If empty, notices go to `VACUA_EMAIL_SENDER`. |
| `VACUA_BASE_URL` | no | empty | the public address used in links, for example `https://vacua-site.onrender.com`. If empty, links use the request address. |
| `VACUA_TRUSTED_PROXY` | no | `no` | trust forwarded https headers only from this proxy. Use `yes`, an IP address, or a CIDR range; `no` ignores all forwarded headers. |
| `VACUA_FORM_HOURLY_LIMIT` | no | `2` | posts one address may make per hour on each public form. |
| `VACUA_FORM_DAILY_LIMIT` | no | `10` | posts one address may make per day on each public form. |
| `VACUA_MAIL_HOURLY_LIMIT` | no | `20` | mails the app may send in one hour across all forms. |
| `VACUA_FORM_MIN_SECONDS` | no | `2` | minimum seconds between opening a form and sending it. |
| `VACUA_EMAIL_PROVIDER` | no | `resend` | the mail provider name. Use `log` for local runs. |
| `VACUA_EMAIL_LOG` | no | empty | file path for the log mailer. If empty, log mailer lines go to standard output. |
| `VACUA_OWNER_TOKEN` | no | empty | 32 to 4096 characters, opens the private `/owner` page. The blueprint generates it. |
| `VACUA_INTAKE_TOKEN` | no | empty | GitHub token for service request intake. Empty keeps intake off. The token is not set yet; Jermont sets it in Render. Keep it secret. |
| `VACUA_INTAKE_REPO` | no | `KingVacua/pre-push-audit` | repository that receives one dispatch for each valid saved service request. |

Run `python scripts/env_check.py` to check that `render.yaml` and the app
agree. `python scripts/env_check.py --list` prints every setting with its
default, whether it is required, and what breaks without it. It hides
non-empty secret defaults.

The mail provider sits behind `app/emailer.py`. To swap Resend for another
provider, write one function there and set `VACUA_EMAIL_PROVIDER`.

### Open the owner page

Set `VACUA_OWNER_TOKEN` to 32 to 4096 characters. The Render blueprint makes a
random value for you. Open `/owner?token=THE_TOKEN` once. The page lists the
newest 100 signups and service requests and sets a short-lived signed cookie
for `/owner`, so later open `/owner` without the token. The cookie is `HttpOnly`
and `SameSite=Lax`; it is `Secure` on a direct https request, or behind a proxy
when `VACUA_TRUSTED_PROXY` names the proxy address (or is `yes`). The default
`no` ignores forwarded headers. It can mark a request handled and save a short
owner note. A wrong or missing token or cookie shows the normal 404 page,
including on HEAD, POST, JSON and header-only requests. Changing the token
invalidates every old cookie. The
page is not indexed and is not in the sitemap or the robots allow list.

### Set the service request inbox

Set `VACUA_REQUEST_EMAIL` to the address that should get service request
notices. For example, `VACUA_REQUEST_EMAIL="you@your-domain.com"`. Leave it
empty and notices go to `VACUA_EMAIL_SENDER`. The app sends one notice to this
address and one short receipt to the visitor. To use the local log mailer, set
`VACUA_EMAIL_PROVIDER=log`. Set `VACUA_EMAIL_LOG` to a file path to append one
JSON line per mail, or leave it empty to print each line.

### Turn on service request intake

Set `VACUA_INTAKE_TOKEN` to a GitHub token that can dispatch to the checker
repository. The token is not set yet. Jermont will set it in Render. Until
then, intake is off: the app makes no network call and logs one plain line
that intake is off.

When the token is set, after a valid request is stored and the mail path runs,
the app sends one POST to
`https://api.github.com/repos/<VACUA_INTAKE_REPO>/dispatches` with event type
`service-request`. The payload carries only the validated `name`, `email`,
`repository` and `note` fields, plus the stored request id as
`site_reference_id`. `VACUA_INTAKE_REPO` defaults to
`KingVacua/pre-push-audit`.

The token is sent only in the Authorization header. It is never written to a
log line, an error message or a URL. A failure or timeout from GitHub logs one
plain warning with the status code only. The request stays saved, the mail path
still runs, and the visitor sees the same saved answer. The app does not retry.

### Trust https behind a proxy

When a proxy ends https and sends plain http to the app, set
`VACUA_TRUSTED_PROXY` to the proxy address (for example `127.0.0.1` or a CIDR
range), or to `yes` when only the proxy can reach the app. Leave it as `no` or
empty to ignore all forwarded headers. Only a request from a trusted proxy can
make the owner cookie `Secure` with `X-Forwarded-Proto: https` or a `Forwarded`
header.

## Start on a host

The host uses the same start command as `render.yaml`:

```sh
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

The health path is `/healthz`. It answers 200 with `ok` when the app is up and
the database answers. It answers 503 with `not available` when the database
does not answer.

## Run it here

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

To start it locally, set the required settings and use the start command above
with a local port. For example:

```sh
export DATABASE_URL="sqlite:///$(pwd)/waitlist-local.db"
export VACUA_SECRET_KEY="local-key-0123456789abcdef"
export VACUA_EMAIL_SENDER="hello@example.com"
export RESEND_API_KEY="re_local_test"
export VACUA_EMAIL_PROVIDER="log"
export VACUA_REQUEST_EMAIL="hello@example.com"
export VACUA_EMAIL_LOG="mail-local.log"
export PORT=8099
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port "$PORT"
```

Open http://localhost:8099/healthz to check the app. The signup end-to-end
tests use a temporary SQLite file and need no database service or secrets:
`.venv/bin/python -m pytest tests/test_signup_e2e.py -q`.

## Deploy

`render.yaml` is a Render blueprint. It makes one web service and one Postgres
database, and it gives the service the database address as `DATABASE_URL`.

The full go-live runbook is in [DEPLOY.md](DEPLOY.md): what to click, which
variables to set, how to read the health check, and how to sign up once for
real. The short launch-day list is in [LAUNCH.md](LAUNCH.md). Run
`python scripts/launch_report.py` to see what is still open and who does it.

Free Render Postgres expires. Move to a paid plan before you tell people about
the list.

## Check a live site

After deploy, run one command from the repo:

```sh
python scripts/smoke_live.py https://vacua-site.onrender.com
```

It checks the live site in order and prints one line per step:

- `PASS Address answers` — the live address answers.
- `PASS Health path` — `/healthz` answers 200 with `ok`.
- `PASS Signup page` — the signup page loads with its form.
- `PASS Health path` — `/healthz` answers 200 with `ok`.
- `PASS Signup page` — the signup page loads with its form.
- `PASS Test signup` — a reserved test signup is accepted and gives a removal link.
- `PASS Leave link` — the removal link removes the test row.
- `PASS Confirm page` — a bad confirm token goes to the error page.
- `PASS 404 page` — a missing page answers 404 with a link home.
- `PASS Robots file` — robots allows the public pages and names the sitemap.
- `PASS Sitemap file` — the sitemap lists exactly the six public pages.
- `PASS Public words` — public pages show no internal word.

The default test address is a random `smoke+...@example.com` address.
Use `--email smoke+test@example.com` to choose one.
The script refuses any address that is not clearly a test address.
If you control a test domain later, add it to `RESERVED_DOMAINS` in the script.
Use `--dry-run` to check the steps without posting a signup.
When a line starts with `FAIL`, it names the step and the reason.
A bad address or health path is refused with one plain line. Response bodies
are limited to 2 MB. See [DEPLOY.md](DEPLOY.md) for what to do when a step
fails.

## Export the list

To write a CSV copy of confirmed rows, run `python scripts/export_waitlist.py EXPORT_FOLDER OUTPUT_PATH`.
The CSV has a header row and these columns in order: `email`, `created_at`, `id`.
The file holds personal data because it lists people's email addresses, so keep it private and delete copies you no longer need.

## Next steps, in order

1. Add a payment page. Stripe Checkout with one plan is enough for the first
   paying customer.
2. Copy a canon entry into `app/data/canon_panel.json` once the Canon repo has
   an approved character.

## Status snapshots

`main` is protected. The heal workflow writes its cooldown status snapshot to
the unprotected `status` branch, never to `main`:

- [status/heal.json](https://raw.githubusercontent.com/KingVacua/vacua-site/status/status/heal.json)

See also [status/README.md](status/README.md).


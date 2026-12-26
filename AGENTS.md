# AGENTS.md - KingVacua/vacua-site

## What this repo is

VacuaInterval's public website and browser game work. The site is a FastAPI and
Jinja application: the service pages sell the GitHub Actions audit and repair
service, and the site holds the waitlist, service request, invitation, invoice,
sponsor and pricing pages. The local Godot prototype, "VacuaInterval - First
Light", lives in `game/` and exports its web build into `app/game_web/`.

The site runs on Render from `main`. The database is Postgres in production and
SQLite in tests. The shared layer map is in `docs/FOUNDATION.md`, the working
method is in `docs/METHOD.md`, the public words guide is in `docs/CONTENT.md`,
and the operations guide is in `docs/OPERATIONS.md`.

## Who writes in it

Jermont Powell owns this repository. Jermont and AI coding agents (Freebuff)
write changes here. Every writer works on a branch and opens a pull request.
A change must follow this file, `docs/METHOD.md` and the owning guide for the
area it changes.

## Process rules

- Follow `docs/METHOD.md`: define the promise, assign one owner, set limits,
  make the smallest change, prove it and close the loop.
- Start from `docs/FOUNDATION.md` and `app/foundation.py`: change the one shared
  source for a layer, and keep the layer map and its check true.
- Work on a branch; never commit to `main`.
- Open a pull request; merge only when every job passed (green). Never merge red.
- Never weaken, skip or remove a check, a rule, a guard or a required job.
- Keep public pages listed in the page lists, route table, checks and tests.
- Keep public words in `app/content.py` and use `docs/CONTENT.md` to find them.
  Change a shared block once; do not copy a price, link or action into pages.
- Keep prices in `app/content.py` and sponsor rates and slots in
  `app/data/site_sponsor.json`. Do not hardcode a second copy of a price.
- Keep secrets out of logs, answers, commits and chat. Never write a setting value.
- Keep cash and game currency separate: follow `docs/WORLD.md`. Cash must never
  become game currency, game currency must never become cash, and areas unlock
  through play, not payment.
- Update `docs/OPERATIONS.md` when a site job or setting changes.
- Reassign or retire a temporary tool or branch when its job is done.
- Leave other workflows, branch protection and deploy workflows alone unless
  the task names them.
- `KingVacua/pre-push-audit` is read-only from this repo. Never change it here.
- Add a new CI cause to `plans/knowledge/ci-causes.md` when one is found.

## Local checks before push

- All site checks: `python scripts/site_check.py` (foundation, public words,
  links, accessibility, phone layout, private routes, store, settings, launch,
  Godot static check and the full test suite; the last line names every failure).
- Unit tests only: `python3 -m pytest -q`.
- Audit gates: `bash hooks/pre-push-audit.sh --check`.
- Foundation only: `python scripts/foundation_check.py`.
- Public words only: `python scripts/public_words_check.py`.
- Truth and dates only: `python scripts/truth_guard.py`.
- Freshness only: `python scripts/freshness.py`.

## When a job fails

- Read the failing job log (Actions -> the red job), then check
  `plans/knowledge/ci-causes.md` for the same cause.
- Reproduce the failure locally with `python scripts/site_check.py` or the exact
  failing test, fix the cause, never silence the job, then push and wait for
  every job to pass.
- `Unit tests`, `Real Postgres`, `Launch rehearsal` and `Container start` run
  `site tests`; `Rehearsal` and `audit` run `pre-push audit`; `Signup end to end`
  runs `signup e2e`; `CodeQL` runs the security analysis.

## Required checks on main

- `Unit tests`
- `Real Postgres`
- `Launch rehearsal`
- `Container start`
- `Signup end to end`
- `Rehearsal`
- `audit`

## What must not change

- Do not weaken, skip or remove a check, a rule, a guard or a required job.
- Do not commit to `main` or merge a pull request while any job is red.
- Do not add a third-party ad script, tracking pixel, iframe or outside request.
  Sponsor links must keep plain visible "Sponsored" text and
  `rel="sponsored noopener"`.
- Do not hardcode a second copy of the audit, report, pack, broken-build-mail or
  sponsor prices. Edit the one source in `app/content.py` or
  `app/data/site_sponsor.json`.
- Leave the `/music`, `/fix-log` and `/services` copy as it is unless a price is
  wrong.
- Do not edit other workflows, branch protection or `KingVacua/pre-push-audit`.
- Do not turn cash into game currency, or game currency into cash. Areas unlock
  through play, not payment.

# AI workforce (internal)

The AI workers are personal site tools. They are not shown on vacuainterval.com.
This page assigns each worker a job that keeps the site in order and reduces
the work a person must repeat. The working method is in `docs/METHOD.md`.

## Workers and jobs

| Worker | Job | Owns |
|---|---|---|
| Site Specification Keeper | Keep the site specifications true: pages, routes, limits, store rules and public words. Check a change against the spec before and after it lands. Also keep the content map and shared blocks easy to edit. | `spec/`, page and route lists, `docs/CONTENT.md`, `docs/OPERATIONS.md` |
| Organization Keeper | Keep the repository and its work in order: process rules, branch lifecycle, schedules, reports and open work. Retire merged temporary branches. This is the one role that keeps and maintains organization. | `AGENTS.md`, `docs/METHOD.md`, branch and schedule order, reports to the owner |
| Seed Keeper | Make sure every seed can be made and checked: store seeds, test seeds and seed self-checks. Run the seed checks and fix a seed that cannot start. | Seed helpers in `scripts/`, `tests/`, seed checks |
| Boot Guard | Keep start-up safe: setting checks, missing-setting stop, database wake, container start. A bad setting must stop the boot with one plain line and no value. | `app/startup.py`, `Dockerfile`, start-up tests |
| Log Keeper | Keep site logs detailed and safe: one line for each request and boot, a request id, status, time and no secret. Review new log lines for leaked values. | Request log, boot log, log filter, log section of `docs/OPERATIONS.md` |
| Offer Keeper | Make the offer clear: value proposition, calls to action, price, payment path and plain next steps. Keep one price and one action on every selling page. | `app/content.py` offer sections, `partials/pricing.html`, `partials/payment.html`, proof pages |
| Signal Keeper | Keep the site fast and easy to find: page speed, byte budgets, analytics, search and AI discovery. Watch the scorecard numbers. | HTML and CSS budgets, request log measures, discovery routes, feed and sitemap |
| Trust Keeper | Keep trust earned: accessibility, fresh content, plain limits, credible proof and security signals. Check that every claim matches code. | Accessibility and freshness checks, `app/dates.py`, limits and proof pages |
| World Keeper | Build and guard the browser social world: avatars, shared areas, play-earned unlocks, safety rules, and the boundary between cash and game currency. Keep the public page true about what is live. Cash prices, payment providers and refunds stay with the owner and Offer Keeper. | `docs/WORLD.md`, future game interface, economy rules and catalog data |

## Rules for each worker

- One owner for each file or job. Do not edit another worker's file without
  handing the work over in writing.
- Follow the six-step loop in `docs/METHOD.md`: define, assign, set limits,
  make the smallest change, prove it and close the loop.
- A temporary tool, branch or job is retired when its task ends. Reassign the
  work to one of the workers above. Nothing stays idle, stale or stalled.
- A worker reports what it changed and what it checked. It says what it could
  not check.
- A worker never writes a secret value, never weakens a check and never pushes
  to `main`.

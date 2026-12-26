# Site fix library

The site has a library of 12 short fix pages under `/fix/`, plus a `/fix` index.
They are written for a person who searches for a GitHub Actions problem, gives
one clear symptom, the usual causes, the smallest fix in steps, how to prove it
is fixed, and one short scan request block.

## One data file and one template

`app/fix_pages.py` holds `INDEX`, `GROUPS` and `PAGES`. Every page is one record:

- `slug`, `kind`, `symptom`, `title`, `description`, `eyebrow`, `heading`, `lead`
- `see` (what you see)
- `causes` (what usually causes it)
- `steps` (the smallest fix in steps)
- `proof` (how to prove it is fixed)
- `related` (two other fix page slugs)

`app/fix_pages.py` also holds the shared scan block text and the related link
label. `app/templates/fix_page.html` renders every record with the same shape.
Adding a page is one new record in `PAGES`.

The templates use the existing shared layout and style classes. No new asset,
dependency or JavaScript was added.

## Pages and kinds

Schedule:

- `/fix/scheduled-workflow-never-runs` — A scheduled job never runs
- `/fix/scheduled-workflow-runs-at-wrong-time` — A scheduled job starts at the wrong time

Tests and checks:

- `/fix/job-works-on-pr-but-fails-on-main` — A job passes on a PR but fails on main
- `/fix/write-permission-at-top-level` — A check flags write access at the top level
- `/fix/action-not-pinned-to-full-version` — A check flags an action that is not pinned to a full version
- `/fix/missing-workflow-permissions` — A job fails after write access is removed

Cost:

- `/fix/actions-billing-limit` — Actions jobs stop starting at the billing limit
- `/fix/duplicate-workflow-runs` — One change starts the same job twice

Deploy:

- `/fix/render-deploy-exits` — The deploy exits before the site answers
- `/fix/deploy-health-check-fails` — The deploy stays up but the health check fails

Timing:

- `/fix/flaky-timeout` — A job times out only some of the time
- `/fix/cache-restore-miss` — The cache misses on every run

## Index, internal links and search files

- `/fix` lists all 12 pages with the symptom as link text, grouped under the five
  kind headings.
- The home page and `/faq` both link to `/fix`.
- Every fix page links to two different related fix pages. All related links
  point to real records and return 200.
- `/fix` and all 12 fix routes come from the same `PAGE_ROUTES` list in
  `app/main.py`, so they appear in the sitemap, robots file, canonical and share
  meta checks, public-words checks, link check, phone layout check,
  accessibility check, access check, smoke check and live watch list.

## Truth guard

`scripts/truth_guard.py` has `check_fix_pages`. It checks that:

- every record has all required fields and block lines;
- each record renders a page with the block headings, every block line, the
  shared scan block, the pricing call-to-action link and both related links;
- the index has the group headings and every symptom link in its kind group;
- the two related links point to other real records;
- every number in a record has backing in the repo. The only number is
  `60 days` on the schedule page, backed by `.github/keepalive.md`;
- no record makes a fix-time or guarantee promise;
- existing staleness checks cover every fix page because the route list feeds
  the rendered pages checked by `check_staleness`.

Drift break tests show that a wrong new page fails the build:

- removing a fix block prints `FAIL: /fix/flaky-timeout: block "How to prove it is fixed": is missing from the page`;
- a related record that points to no page prints `FAIL: /fix/scheduled-workflow-never-runs: related link "/fix/no-such-fix": points to no fix record`;
- an unbacked number or a fast-fix promise prints a `FAIL:` line for the page;
- a newer date in a fix page prints the normal staleness failure;
- public-words checks cover the rendered fix pages and the live routes, with
  exact allow-list entries in `scripts/public_words_allow.json` for route slugs
  that contain the banned terms `workflow` and `Render`, for the `/fix/` path
  matching the branch-name pattern, and for long `/fix/` paths matching the
  token-shaped pattern. Each entry names one word, one route and one reason.

## Machine sync

The `/fixes` library copies `plans/knowledge/ci-causes.md` from
`KingVacua/pre-push-audit` `main`. `.github/workflows/fix-library-sync.yml`
runs daily at 06:43 UTC, updates `app/data/ci-causes.md`,
`app/data/ci_fixes.json` and `app/data/ci_fixes_state.json` when the notes
differ, pushes the branch `fix-library-sync` without force, and opens or
updates one pull request with the built-in token. `.github/workflows/fix-library-stale.yml`
runs daily at 06:47 UTC, fails when the copy is more than one day behind, and
opens or updates the issue `Fix library behind the notes` until the sync lands.
The `/fixes` hub shows a `Last checked` line with the rule count and copy date.
See the README section `Fix library sync` and `docs/OPERATIONS.md`.

## Tests

`tests/test_site_fix_library.py` checks:

- there are 12 records across the five kinds;
- every record builds a page with every required block, scan block and call to
  action, with no JavaScript;
- the index lists all 12 symptoms with link text in the correct kind group;
- home and `/faq` link to `/fix`;
- every related link points to a real fix page;
- the sitemap and public-words specs include all new pages;
- the public-words, phone-layout and accessibility scripts still pass, and the
  rendered fix pages have no banned words with the active allow list.

`tests/test_site_truth_guard.py` extends the canonical and share meta check to
all fix pages, renders fix pages with their record data, and adds the drift and
staleness break tests above.

Existing page, CSS and image budgets are unchanged. The new pages stay inside
the S31 page byte budgets (raw 7000 bytes, gzip 2500 bytes), checked by the
existing public-page speed tests.

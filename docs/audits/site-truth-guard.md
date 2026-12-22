# Site truth guard

The public site must not ship an untrue or out-of-date claim. The guards below
run in `scripts/site_check.py` through `scripts/truth_guard.py`, the existing
tap tests, and the full test suite. Each failure is one plain line that names
the page and the claim.

## One price and cancel source

`app/content.py` keeps the two promises in one place:

- `CONTENT["pricing"]["price"]` — `"$19.77 a month for each repository"`
- `CONTENT["pricing"]["note"]` — `"Cancel any time."`

Every price display uses `app/templates/partials/pricing.html`. Every other
promise that repeats the cancel wording uses the `{cancel}` fact token:
`home.description`, `services.description`, `services.stop`, the billing FAQ
answer and the matching `limits.SERVICE_PROMISES` line. The `facts` Jinja filter
in `app/main.py` replaces `{cancel}` and `{price}` at render time from the
current `CONTENT["pricing"]` values. No template or public page holds a second
copy of the wording.

The in-memory test changes both values in `CONTENT["pricing"]` and checks every
public page: no old `19.77` and no old `Cancel any time` remains, and every page
with the pricing block shows the new values. A source scan proves each phrase
has exactly one line in `app/`.

Line printed when a rendered page still has a raw token:

```
FAIL: /faq: fact token "{cancel}": was not resolved
```

Drift proof: `test_one_price_and_cancel_edit_changes_every_public_page`,
`test_price_and_cancel_each_have_one_source_in_app_code` and the source scan in
`test_every_price_appearance_uses_the_one_pricing_block`.

## Claim-to-code guard

`scripts/truth_guard.py` checks the public claims against the code and page
text:

- **Sample report sections.** Every section heading the content claims
  (`What was checked`, `Counts by severity`, `The three worst findings`,
  `What to fix first and why`, `When no problems are found`, `What you get each
  month`, `What it cost`) must appear on `/sample-report` and have its backing
  check, count, finding, fix, clean, monthly or price data on the page.
- **FAQ against limits and report code.** Every question has a backing claim
  from `app/limits.py`, `app/sample_report.py` or the report check list. The
  answer must contain the claim and the code must contain the backing line.
- **Unbacked feature claims.** A first-person claim using a service verb the
  code does not support (`deploy`, `host`, `build`, `create`, `design`,
  `develop`, `maintain`, `manage`, `offer`, `provide`, `support`, `integrate`,
  `write`, `sell`, `train`, `teach`) fails. Negative lines such as "I do not
  build new automation" stay allowed.
- **Sample label.** `/sample-report` must keep the `not a customer` label from
  `sample_report.sample_note`; `/sample-work` must keep it in its lead.
- **Limits page.** Every `SERVICE_LIMITS` line must appear on `/limits`.
- **Fix pages.** Every record in `app/fix_pages.py` must render all blocks, the
  scan block, its two related links and its group link in the index. A number
  needs backing in the repo (`60 days` is backed by `.github/keepalive.md`), and
  a fix-time or guarantee promise fails. Drift tests cover a missing block, a
  broken related record, an unbacked number and a newer date on a fix page. See
  [site-fix-library.md](site-fix-library.md).

Each drift test changes the data or page text and asserts one clear failure
line:

| Drift | Line printed | Test |
| --- | --- | --- |
| Remove a report section the site claims | `FAIL: /sample-report: report section "Counts by severity": is missing from the page` | `test_drift_removing_a_claimed_report_section_fails_with_one_line` |
| Change a FAQ answer so it contradicts limits | `FAIL: /faq: FAQ answer "What do the 30 days of watching cover?": does not match the limits page or report code: missing "A month of watching is 30 days for one repository."` | `test_drift_faq_answer_contradicting_limits_fails_with_one_line` |
| Add a public page claiming a feature the code does not have | `FAIL: /extra: feature claim "I also deploy your app.": is not supported by the code` | `test_drift_unbacked_feature_claim_on_a_public_page_fails_with_one_line` |
| Drop the sample `not a customer` label | `FAIL: /sample-report: sample label "not a customer": is missing` | `test_drift_dropping_the_not_a_customer_label_fails_with_one_line` |

The existing S32 claim and FAQ backing checks in
`tests/test_site_freshness.py` stay in place and strict.

## Staleness guard

`app/dates.py` still holds the one `LAST_UPDATED` value that the sample report,
FAQ and limits pages show.

`scripts/truth_guard.py` reads the dates from each rendered page's plain text,
never from version history, so a plain copy behaves the same. It ignores the
shown `Last updated` date itself. If any page text has a date newer than that
shown date, the check fails:

```
FAIL: /faq: content date 2026-12-30 is newer than Last updated 2026-12-22
```

Proof: `test_staleness_fails_when_page_text_has_a_newer_date_than_last_updated`.

If the shown date is more than 45 days old, the check only warns and exits 0:

```
WARN: /faq: Last updated 2026-12-22 is 50 days old (limit 45 days)
```

Proof: `test_staleness_warns_without_failing_when_date_is_over_45_days_old`.

## Search and share basics

Routes come from `main.PUBLIC_PAGES`, and `sitemap.xml` lists every page in
that route list. `robots.txt` allows the same pages and names the sitemap.

`app/site_address.py` holds the one base-address rule used by both files.
`CONTENT["site"]["domain"]` is the configured address. While it is the marked
pre-launch placeholder (`vacuainterval.com` with the TODO marker in
`app/content.py`), the sitemap and robots files use the address the site is
actually served from (`VACUA_BASE_URL` when set, otherwise the request
address). They still build and all checks pass, but no placeholder host appears
in the sitemap or robots file. Once a real domain is set in
`CONTENT["site"]["domain"]`, both files use that address.

Proof: `test_sitemap_and_robots_use_one_base_address_and_hide_placeholder` checks
the default placeholder case, asserts no `vacuainterval.com` host, then changes
the domain in memory and checks `https://preview.example.test` in both files.
The existing route-list sitemap and robots tests remain strict.

## Canonical link and share meta

`app/templates/base.html` builds the canonical link, `og:title`,
`og:description`, `og:image` and Twitter share tags from the same page title and
description data as the page `<title>` and meta description. Every public page
is checked against its content key:

`test_every_public_page_has_canonical_and_share_meta_from_its_page_data`.

## Size limits

The sitemap stays inside the S31 byte limits: raw at most 7000 bytes and gzip at
most 2500 bytes, checked by `test_sitemap_fits_the_s31_byte_budgets`. Existing
page, CSS and image budgets stay unchanged, and no new asset was added.

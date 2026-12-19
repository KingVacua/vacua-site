# Public copy hardening audit

Adversarial audit of `app/canon.py`, `app/human.py`, `app/sample_report.py`
and the public templates they fill (`app/templates/index.html` and
`app/templates/sample_report.html`). Break tests are in
`tests/test_public_copy_hardening.py`; existing canon, sample report, form
guard and public words tests stay in their own files. No canon or story text
and no public page content were edited.

| Risk | Status | Check and fix |
| --- | --- | --- |
| Missing, empty, corrupt, wrong-type, oversized or invalid UTF-8 canon data | fixed | `canon.panel()` now opens the file in binary mode with a 65,536-byte read cap and catches a bad path argument, missing file, directory, unreadable file, oversized file, empty file, invalid UTF-8, invalid JSON, deep JSON and wrong top-level type. Every case hides the panel, logs one fixed plain line with no path or data value, and returns `None` without a traceback. Tests cover each case, including a route request with a corrupt file. |
| Canon fields, source and image are validated | fixed | `character` (120 characters), `action` (500) and optional `image`, `image_alt`, `caption` (300) must be text, non-empty where required, control-free and within cap. Optional keys may be absent but wrong-type values are refused. `source` must have text `repo` in `owner/name` form, a safe relative `file` path with no `..`, slash tricks or URL parts, and a 40-character hex `commit`. `image` must be one safe `/static/` image path with an allowed image suffix, and needs `image_alt` when set. Story text is kept byte-for-byte apart from outer whitespace and key order is fixed. Tests cover each field and case. |
| Canon and sample free text is HTML-escaped before output | pass | Both templates use normal autoescaped Jinja placeholders, including attributes. Tests put scripts, tags, quotes and event handlers in every displayed canon and sample field and confirm the raw markup is absent and escaped text is shown. |
| Missing, empty, corrupt, wrong-type, oversized or invalid UTF-8 human form data | fixed | `human.form_token()` accepts only a short ASCII form scope and a finite timestamp from 0 to year 9999, and logs one plain line with no value when arguments are bad. `human._opened_at()` caps tokens at 4096 base64url characters, decodes strictly, checks the HMAC, purpose, scope, stamp digits and timestamp range, and logs one fixed line on any refusal. `human.is_human()` accepts only mapping-like forms with a short text answer of `blue` and a valid signed token, catches bad form objects, bad clocks and bad limits, and returns `False` without a traceback. Tests cover each bad argument, token, stamp, form type and tampered value, plus valid, too-soon, wrong-answer and future-token cases. |
| Missing, empty, corrupt, wrong-type, oversized or invalid UTF-8 sample report data | fixed | `sample_report.validate()` accepts only the current report object or UTF-8 JSON text/bytes under 100,000 bytes with the eight known keys, checks every key and text type, rejects empty values, controls, dates and oversized text, and raises one plain `ValueError` line. `sample_report.report()` catches bad data, logs one plain line and returns an empty safe report copy so the page never shows a traceback. The sample page route rebuilds report data from the module on each request. Tests cover every bad shape, field, count, finding, date, size and encoding case, the route with corrupt data, and the source data staying unchanged. |
| Sample report ids and counts are validated and output is sorted | fixed | File ids must be short positive digit strings, line numbers must be positive integers up to 1,000,000, finding levels must be High, Medium or Low, count values must be non-negative integers, levels must be unique and Total must equal the sum of severity counts. Output copies sort checks, counts in High/Medium/Low/Total order and findings by severity, file id, line and title, so repeated calls give the same result. Tests cover bools, negatives, huge values, duplicate levels, missing or wrong totals and non-digit file ids. |
| Public text leak of a repo URL, file path, commit sha, internal id or internal word fails the build and names the page | fixed | `scripts/public_words_check.py` now catches GitLab, Bitbucket, Codeberg and SSH repo URLs, short and full commit shas, internal ids such as `CHR-001`, `REQ_12345`, `PR #12` and `ticket 42`, staff names, repo names and extra internal words. The sample report page check now also runs for numbered route labels such as `http: /sample-report` and bans ISO-style dates, `key`, `note` and `Fixed`. It scans a rendered state for a real canon panel file when one exists, and fails with a page-labelled line when canon or sample data exists but fails validation. Tests cover each leak type on canon and sample pages, real canon panel rendering, corrupt data and the command output. |
| Bad arguments are refused plainly | fixed | Canon bad path arguments log one plain line and return `None`. Human bad scope, time, form and token arguments log one plain line and return empty or `False`. Sample bad data raises one plain line from `validate()` and logs one plain line from `report()`. Tests confirm no traceback and no newline in any message. |

## Residual notes

- The optional canon panel file is still allowed to be absent; the page hides
  the panel and logs `canon panel hidden: file is missing` on the request. If a
  file is present but invalid, the panel stays hidden and the public words
  check also fails with a page line.
- Sample report data that fails validation still renders the page with empty
  sections and no internal detail, and logs one plain line. A visible plain
  "sample report not available" line would be a page change and was not added.
- `image` allows any safe image under `/static/`, not only `/static/canon/`,
  so a later canon image can live in another static folder without a code
  change.
- The internal-word and staff-name list lives in `scripts/public_words_check.py`.
  Add new names there when they should not appear on public pages.

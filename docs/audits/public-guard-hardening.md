# Public guard hardening audit

Audit of `scripts/public_words_check.py`, `scripts/link_check.py`,
`scripts/a11y_check.py`, `scripts/access_check.py`,
`scripts/check_phone_layout.py` and `scripts/site_check.py` against hostile and
broken input. Shared read-only file checks live in `scripts/guard_files.py`.
Tests are in `tests/test_guard_hardening.py` and the existing guard test files.

Current public pages were checked with the stricter rules. No public page needed
a content fix; the gaps were in the guards.

| Risk | Status | Check and fix |
| --- | --- | --- |
| Internal terms, repo names, file paths, branch or commit names, issue or PR links, env var names, owner routes, admin or API hints, TODO or internal notes in page text, titles, meta tags, alt text, hidden fields, comments or JSON-LD | fixed | `scripts/public_words_check.py` now bans the missing terms and patterns, checks HTML entity and split-tag text, decodes JSON-LD strings, and scans both rendered HTML and real HTTP bodies. Tests cover each category and each hiding place. |
| Internal text in public response headers or error responses | fixed | The public words check now fetches real public page states, 404 and refusal responses with the app test client and scans body and headers. Header tests cover a leaked header value. |
| Public template or asset that is skipped or unreadable | fixed | `scripts/guard_files.py` validates every public template and static file, and `public_words_check.py` scans static text assets. A failed template render or unreadable file gives one plain FAIL line naming the file or template. Empty pages fail instead of passing. |
| Public words allowed without a reason or after the reason is gone | fixed | `scripts/public_words_allow.json` allows one exact word on one exact route only with a one-line reason. `scripts/public_words_check.py` fails an entry with no word, route or reason, a multi-line reason, or an entry that matches nothing. Tests cover a valid route-scoped allowance, a missing reason and a stale allowance in `tests/test_public_words.py`. |
| Missing, empty, unreadable, wrong-type, huge or symlink-outside public files and templates | fixed | `scripts/guard_files.py` checks public templates and static files for each case, with a 1,000,000 byte limit, UTF-8 text, image magic bytes, type allow lists and symlink containment. `link_check.py` and `access_check.py` run the check and print one plain line naming the file. Static links are checked again at the URL before the request. |
| Broken internal links, links to owner or admin routes, empty links, links with secrets or query tokens | fixed | `scripts/link_check.py` now reads empty `href` and `src` values, rejects credentials, query tokens, secret values and non-allowed tokens, and keeps the visitor removal link as the only allowed token query. Tests cover empty links, `/owner`, `/admin`, query tokens, fragment tokens and URL credentials. |
| Link or access check crashes or silently skips a failing page or route | fixed | Page state setup errors and HTTP 500 answers become plain findings, route request errors become plain findings, and bad templates fail with the template file name. |
| Duplicate ids, orphan label targets, missing id references, unlabeled fields and empty labels | fixed | `scripts/a11y_check.py` counts duplicate ids, checks `label for` and `aria-labelledby`/`aria-describedby` targets, requires label text, and accepts wrapped and `aria-labelledby` labels only when the label text or target exists. Tests cover each break and the valid wrapped cases. |
| Empty or missing accessibility stylesheet silently passing | fixed | The stylesheet is read through the safe file reader. Empty CSS and CSS with no colour pairs fail with one plain line naming the stylesheet when it is missing or unsafe. |
| Small text or overflowing layout at phone width | fixed | `scripts/check_phone_layout.py` now checks font sizes below 16px, `rem`/`em`/`vw`/percent widths, hidden horizontal overflow, inline style overflow and small text, and `<style>` blocks. Commented-out safety rules no longer count. |
| Bad flags, crashes, unstable order or hash-dependent output | fixed | Every guard and `site_check.py` prints one `Error:` line and exits 1 on bad flags. Findings are sorted and deduplicated. Subprocess tests compare output under two `PYTHONHASHSEED` values. |
| Guard scripts stay read-only and need no network | pass | The new file helper uses read-only opens and `TestClient` in-process requests only. No guard writes a file or makes an outbound request. |

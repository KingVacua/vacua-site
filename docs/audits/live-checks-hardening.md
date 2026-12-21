# Live check hardening audit

Audit of `scripts/live_watch.py`, `scripts/smoke_live.py` and
`scripts/send_test_mail.py` against hostile and broken input. Break tests are in
`tests/test_live_checks_hardening.py`; they use fake transports only and make
no real network call. The existing live tests stay in their current files.

| Risk | Status | Check and fix |
| --- | --- | --- |
| Missing, empty, wrong-type or very large settings | fixed | `live_watch.py` reads only `VACUA_BASE_URL`. An empty value prints `Waiting: no site address yet.` and exits 0 with no network call and no GitHub issue call. It refuses a non-text, invalid or too-long site address, repository, token, API address, interval or timeout before network use. `smoke_live.py` refuses a non-text, empty, user-info, query, fragment, path or too-long site address; a bad or too-long test address; and a bad health path. `send_test_mail.py` refuses missing, empty or bad provider, sender, key and recipient values with one `Error:` line. Tests cover each setting and confirm no network or mail call runs. |
| Very large, empty or wrong-type response bodies | fixed | `live_watch.py` limits GitHub answers to 1,000,000 bytes and refuses empty, non-JSON, wrong-type issue lists, wrong-type status values and missing issue numbers. `smoke_live.py` limits site answers to 2,000,000 bytes and refuses empty non-redirect bodies, non-byte bodies, wrong-type status codes, bad headers and unsafe XML sitemaps. `app/emailer.py` limits provider answers to 65,536 bytes and refuses empty, invalid JSON, wrong-type JSON, non-200 status and missing or unsafe message ids. Tests fake every response path. |
| Bad or missing values echoed to output | fixed | Refusals name the setting or step only. Bad addresses, keys, senders, recipients, tokens, location headers, health bodies, sitemap paths, content types and header values are not printed. Sitemap XML with a DOCTYPE or ENTITY is refused. Tests put a secret token in each value and assert it never appears. |
| Secrets, tokens, API keys or full database paths printed, logged or stored | fixed | `live_watch.py` never prints its GitHub token or error body. `smoke_live.py` prints only step reasons and fixed details. `send_test_mail.py` blocks the log provider, validates the key and sender, and scrubs every failure line. `app/emailer.py` now masks database URLs, SQLite and absolute file paths, addresses and keys in logs and errors. Tests check output, logs and that the log provider writes no file or stored mail. |
| Network timeouts, non-200 or odd responses show a traceback | fixed | Site and GitHub transports map timeout, DNS, refused, TLS, bad-status and odd read errors to one plain line. `smoke_live.py` catches unexpected step errors as one line and `send_test_mail.py` catches send errors as one `Error:` line. Tests use fake transports that raise timeouts, refused connections, bad status lines and arbitrary exceptions. |
| Retry or polling loops run forever | pass | Site redirects are capped at 6 requests and issue listing reads one page of 100. `send_test_mail.py` sends once and does not retry. A test confirms redirects stop after 6 calls and a failed send calls the provider once. |
| Bad arguments print usage or exit 2 | fixed | All three scripts use the shared plain argument parser. Bad or missing arguments print one `Error: bad arguments.` line and exit 1 with empty stderr. Tests run each script by command line with a secret-looking argument. |
| Output order and content vary between runs | pass | Watch paths, issue status order, page issue order, smoke steps and mail result lines are fixed order. Watched issue lists are sorted by number. Tests compare repeated watch failure output and check issue order. |
| A failed check passes silently | fixed | `live_watch.py` now exits 1 when the site or a public page fails even after it opens or finds the issue, and when GitHub settings are missing. Malformed GitHub answers now fail instead of acting like an empty issue list. `smoke_live.py` fails on any bad step or body. `send_test_mail.py` fails on a missing id, bad result, non-200 answer or failed provider call. Tests cover each path. |
| Tests use the real network | pass | New tests in `tests/test_live_checks_hardening.py` use fake connections, fake `urlopen` and fake mail senders only. The existing local smoke test still talks only to a temporary app on `127.0.0.1`. |

## Empty site address

When `VACUA_BASE_URL` is empty, `scripts/live_watch.py` prints exactly
`Waiting: no site address yet.` and exits 0. It makes no network call and does
not open, close or comment on any issue, including issue #44. It does not fall
back to an address in `LAUNCH.md`.

When an address is set and the site does not answer, the watch keeps the red
path and prints the existing issue line, for example
`Site did not answer twice. Issue already open: #44.`

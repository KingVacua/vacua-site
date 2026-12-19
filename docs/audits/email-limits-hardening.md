# Email and limits hardening audit

Adversarial audit of `app/emailer.py`, `app/limits.py`, the limit store paths
in `app/store.py`, the owner startup checks in `app/main.py` and
`security.client_address` in `app/security.py`. Break tests are in
`tests/test_email_limits_hardening.py`; existing mail, flood-limit, owner and
security tests stay in their own files. Public page content and public
workflows did not change.

| Risk | Status | Check and fix |
| --- | --- | --- |
| Missing, empty, placeholder or wrong-format key or sender | fixed | `emailer.missing_settings()` now checks the sender as one exact ASCII address up to 254 characters and the key as `re_...` up to 512 characters with no spaces, controls or placeholder text. Placeholder addresses such as `user@example.com` and `you@example.com` are refused. Missing, empty, placeholder, wrong-type or bad values make `configured()` false, stop every send before the provider call, and make `main.missing_settings()` name the exact bad setting on one plain startup line. Tests cover each sender and key case, the script line and the startup line. |
| Key or sender logged, shown or stored | fixed | Errors keep only one scrubbed line. `_scrub` handles wrong-type key or sender settings without a crash, replaces the configured key and `re_...` keys, addresses, database URLs and file paths. Not-configured request mail logs one fixed line with no settings. Tests check script output, app logs, result fields and the log mailer for the key, sender and recipient. |
| Recipient, subject and body are checked and capped | fixed | `_deliver` checks the recipient as one exact address up to 254 characters before reserving a slot or calling a sender. Subjects are text, non-empty, control-free and at most 200 characters. Text bodies are non-empty and at most 50,000 characters. HTML bodies are text and at most 50,000 characters. Bad messages fail plainly and never call a sender. `request_messages` checks and caps name, email, repository and note with the existing `limits` values. Tests cover each bad type, control and over-cap value. |
| Header injection through names, emails or subjects | fixed | Names, emails and repositories in request mail refuse CR, LF and other controls before formatting, and the request form refuses the same control characters with one plain line before saving. Subjects refuse all controls and line breaks in `_deliver`. Tests cover newline names, newline emails, newline repositories and hostile subjects, with no sender call and no stored request row. |
| HTML in a user note is escaped in the email | pass | `_build_message` uses `html.escape(..., quote=True)` for every value in HTML mail. Tests send a script, image tag and markup in the note and name, and confirm the HTML has no raw tags and contains escaped text. The plain text body stays plain text. |
| Resend timeout, non-2xx, rate limit or bad JSON | fixed | Timeouts, URL errors, HTTP errors, non-200 statuses including 429 and 201/204, invalid or non-UTF-8 JSON, empty answers, wrong JSON shapes and bad message ids all return `failed` with one plain reason and the three-digit status when known. Only status 200 with a safe message id is `sent`. A custom sender that returns a dict with a missing or bad id or status is also `failed`. Tests cover each answer class and confirm one provider call. |
| Response body stored or leaked | fixed | Provider answers are read with the 65,536-byte cap on every path, including `HTTPError` raised by a custom sender. Only the safe structured `message`, `error` or `detail` string is used; non-JSON bodies become a fixed fallback. Extra body fields, raw bodies and the full response object are not stored in the result, log mailer or logs. Tests put a canary in extra fields and non-JSON bodies and in a huge answer. |
| One send never loops or retries without a limit | fixed | One mail send calls the provider once. Request mail calls each of the two targets once even after a failure. `_reserve` refuses bad types and counts over the ten-slot batch cap before touching the store, and `claim_mail_slots` caps its insert loop at ten. Tests count provider calls and spy on the reserve call. |
| Limit settings are missing, corrupt, wrong-type or very large | fixed | `limits._positive` now accepts only whole positive ASCII numbers up to 100,000 (form open time up to 86,400 seconds). Empty, negative, decimal, non-ASCII, plus-signed, over-long or wrong-type values use the safe default. Tests cover every setting with each bad value. |
| Limit store files are missing, corrupt, empty, wrong-type, symlinked or very large | fixed | Every limit gate and capacity gate checks the SQLite file first: missing parent, symlink in the path, non-regular file, empty file, file over 10 MiB and a bad SQLite header are refused before use, and query errors are caught. Missing files with a valid parent are still created as before. On a bad file form limits fail closed with the existing 429 plain line, signup and request limits refuse, and mail is not sent. Tests cover corrupt, empty, truncated, folder, symlink, huge and missing-parent files, plus a route post with a corrupt store. |
| Limit windows reset correctly | pass | Existing window math is kept and now counts validated stored timestamps. Tests confirm signup, request, address, confirmation, form hourly/daily and mail windows reset at the exact boundary and stay blocked before it. |
| Bad limit rows pass or crash | fixed | Stored timestamps in every limit table are parsed and type-checked before counts are used. A blob, null, wrong type or bad timestamp in a relevant row makes the gate fail closed or refuse as limited, with no traceback. Wrong-type or out-of-range limit, window, address, email or count arguments fail closed too. Tests insert bad rows and call each limit function. |
| Limits are shared per client and per form and cannot be bypassed by spoofed headers | fixed | Form limits stay shared per client address and separate for waitlist and request; email limits stay per email. `security.client_address` uses `X-Forwarded-For` only from the configured trusted proxy and only when the first entry is one valid IP address; invalid entries fall back to the socket peer. Tests post with changing spoofed headers from an untrusted peer, invalid forwarded values from a trusted proxy, distinct real clients through the proxy, and with the proxy off. |
| Limit store errors leak addresses or crash the app | fixed | Limit failures use existing plain lines and never include addresses, keys or paths. Store helpers catch and return their fail-closed result. Tests check responses, logs and that bad store files stay unchanged. |

## Residual notes

- The owner token-try check still fails open when the store file itself is bad,
  as documented in the owner access audit, so the owner page stays reachable.
  A bad stored owner row fails closed. Making a corrupt store also block the
  owner page is a separate policy choice.
- `VACUA_TRUSTED_PROXY=yes` trusts any direct peer as a proxy, so a client that
  can reach the app directly can set its own forwarded address. Use `no` or a
  specific proxy address in production. A spoofed header cannot bypass limits
  when the setting names the real proxy.
- The sender format is one exact address, with no display name, and the key
  format is the Resend `re_...` shape. Change these rules in one place if the
  provider or sender style changes.

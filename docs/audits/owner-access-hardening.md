# Owner access hardening audit

Adversarial audit of `app/owner.py`, `app/security.py`, `app/tokens.py` and
the owner guards in `app/main.py`. Break tests are in
`tests/test_owner_access_hardening.py`; existing owner, security, opt-in and
public guard tests stay in their own files. The public site words and public
workflows did not change.

| Risk | Status | Check and fix |
| --- | --- | --- |
| Missing, empty, wrong, replayed, expired, tampered or truncated owner token or cookie | fixed | `owner.token()` accepts only a stripped 32 to 4096 character setting. `owner.authorized` and `owner.valid_cookie` refuse wrong types, non-ASCII text, over-long values, bad base64, bad signatures, wrong purpose, changed owner tokens and expired cookies. Every refusal uses the same unknown-page 404 and never sets a cookie. Tests cover each case and confirm the page reads and action writes do not run. |
| Comparisons are constant-time | fixed | The owner token, cookie signature, session-bound form token and confirm/leave token signatures use `hmac.compare_digest`. Spies in tests confirm each comparison goes through it. Length, type and ASCII checks run before the compare. |
| Tokens are bound to purpose and owner | fixed | The owner cookie payload is `owner\|<expiry>` signed with `VACUA_OWNER_TOKEN`. The form token is an HMAC over `owner-form\|<cookie>` keyed with the same owner token. Confirm tokens use `VACUA_SECRET_KEY` with purpose `confirm`; form-open tokens use purpose `form`; a raw owner token is not a valid cookie or confirm token. Tests cross-use each token and cookie in the other checks. `tokens.parse` also keeps an email that contains `\|` intact. |
| Cookie flags and lifetime | pass | `_set_owner_cookie` sets `HttpOnly`, `SameSite=Lax`, `Path=/owner`, `Max-Age=43200`, and `Secure` only over direct https or trusted-proxy https from `app/security.py`. No `Domain` is set. Tests cover plain http, direct https and confirm refusals send no cookie. |
| Owner pages and actions refuse bad tokens before any read or write, including HEAD, POST, JSON, query, duplicate query and header variants | fixed | The page guard rejects duplicate or empty query `token` values, header-only tokens, raw owner tokens used as cookies, tampered or expired cookies, JSON bodies and POST bodies before owner reads. The action guard rejects a bad or duplicate query token even with a valid session and form token, requires a valid session cookie and the matching form token, and refuses JSON bodies. HEAD and GET action requests run the guard and never write; the page accepts HEAD, treats POST as 405 only after a valid guard, and all refused requests get the same 404 page. Tests spy on every owner read and write helper and confirm no call happens. |
| No token, secret, hash, key or database path in HTML, errors or logs | fixed | Owner HTML shows only the session-bound form token for a valid session, never the owner token, cookie value, cookie signature, signing key or database path. Refusals and 429 responses show one plain line and no form token. Server logs use fixed lines; `scrub_access_line` now decodes query names before lookup, so `token`, percent-encoded `to%6ben`, `email` and `owner_form` query values are `[redacted]` or `[address]`. Tests scan responses, headers and app/access logs for marked secrets. |
| Repeated failed owner attempts hit the rate limit and do not lock out regular visitors | fixed | Every refused page or action attempt, including HEAD, POST, JSON and header variants, records one try in the existing `owner` address scope. At `OWNER_TRY_LIMIT` the next owner page or action returns 429 with `OWNER_WAIT_LINE` and `Retry-After`, before any read or write. Tests confirm public pages and `/join` still work for the same address, another address is unaffected, and the address can return after `OWNER_TRY_WINDOW_SECONDS`. |
| Owner links in public pages still fail the guard | pass | No public template or page links to `/owner`. The existing `link_check.py`, `access_check.py`, `public_words_check.py` and guard hardening tests still pass unchanged. |
| Very large, malformed or wrong-type settings and inputs | fixed | Owner token, cookie and form token inputs have upper length caps and catch base64 and type errors without tracebacks. `tokens.parse` refuses missing, empty, non-text, over-long, truncated, tampered, expired and foreign-key values with `BadToken` or `ExpiredToken`. `owner.valid_cookie`, `owner.form_token` and `owner.cookie_value` refuse bad time or input types. Tests cover each path. |
| Security headers and proxy trust on owner paths | pass | `SecurityHeadersMiddleware` marks every path under `/owner` with `no-store`, `no-cache`, `noindex, nofollow` and the standard security headers. HSTS and the cookie `Secure` flag follow direct https or the configured trusted proxy only; untrusted forwarded headers are ignored. Existing header and proxy tests pass. |

## Residual notes

- The authenticated owner page still contains one session-bound form token in
  its hidden `owner_form` field so the action forms work. It is tied to one
  owner cookie and cannot open the page, read data or run without that cookie.
- Owner actions still accept requests with no `Origin` or `Referer` header, as
  before, for command-line checks. They still need the owner cookie and its
  matching form token. Requiring a same-site header on every action would be a
  separate policy change.
- If the database rate-limit check fails, it fails open so the owner page stays
  reachable. The existing database protections apply.

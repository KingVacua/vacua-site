# Security

This site is the public front door. These protections are in place now. They do not make the site perfect.

## What is protected

- **Response headers.** Every response carries these headers from one place: `app/security.py`.
  - `Content-Security-Policy` starts with `default-src 'self'` and allows only same-site styles, images, fonts and connections, same-site forms, no objects, `base-uri 'self'` and `frame-ancestors 'none'`. It blocks inline scripts and inline styles. No page uses inline script, inline style, inline handlers, data images or outside fonts.
  - `X-Content-Type-Options: nosniff` stops browsers from guessing a content type.
  - `X-Frame-Options: DENY` stops another site from framing these pages.
  - `Referrer-Policy: no-referrer` sends no referrer to other sites.
  - `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=()` turns off camera, microphone, location and payment.
  - `Strict-Transport-Security: max-age=31536000` is sent only when the request arrived over https or a trusted proxy reports https through `VACUA_TRUSTED_PROXY`. Plain http answers never get it.
  - `Cache-Control: no-store` and `Pragma: no-cache` are sent on every `/owner` answer, on pages with forms or form tokens, on `/leave` and `/confirm`, on waitlist and request responses, and on any answer that sets a cookie. Static files get `public, max-age=31536000, immutable`; other public information pages get `public, max-age=60`.
- **Cookies.** The signup removal cookie is sent with `HttpOnly` and `SameSite=Lax`. It also gets `Secure` when the base address is `https`, on a direct https request, or when a trusted proxy reports https. The base address is the `VACUA_BASE_URL` setting. If that setting is empty, the request address decides. Local tests can use an `http` base address, so confirm links and removal links still work there.
- **Owner cookie.** The `/owner` token cookie is signed, expires after 12 hours, and is limited to `Path=/owner`. It is `HttpOnly` and `SameSite=Lax`. It gets `Secure` when the base address is `https`, on a direct https request, or when a trusted proxy sends `X-Forwarded-Proto: https` or `Forwarded: proto=https`. Forwarded headers are ignored unless the direct peer matches `VACUA_TRUSTED_PROXY` (an address or range), or that setting is `yes`. The default is `no`. Changing `VACUA_OWNER_TOKEN` invalidates old cookies and form tokens.
- **Cross-site form posts.** Public form posts and owner actions refuse an `Origin` or `Referer` that is wrong-host, empty, duplicated or `null`. A request with neither header is still allowed for command-line checks; owner actions also need the session cookie and matching form token. The check runs before body parsing, rate-limit work or any store write.
- **Request and form parsing.** Request targets over 16,384 bytes get a plain 414 line and over 64 query parameters get a plain 400 line before route work. Requests with more than 80 headers get a plain 400 line and headers over 32,768 bytes get a plain 431 line before routing. Duplicate form keys and non-UTF-8 form bytes get a plain 400 line on public forms and the plain 404 refusal on owner actions. Tests are in `tests/test_http_layer_hardening.py`.
- **Owner token tries.** One client address may make `OWNER_TRY_LIMIT` bad owner token tries in `OWNER_TRY_WINDOW_SECONDS` (10 tries in 15 minutes). Counts are kept in the database. A missing, short or wrong token gets the same 404 page as an unknown path while under the limit. Over the limit, the response is one plain wait line with HTTP 429 and `Retry-After`. The line is the same for a missing, short or wrong token. No email address or token is written to logs; the server access log also replaces token, email and percent-encoded query names with `[redacted]` or `[address]`. Missing, empty, wrong, replayed, expired, tampered, truncated or wrong-type owner tokens and cookies all get the same refusal. The audit is in [docs/audits/owner-access-hardening.md](audits/owner-access-hardening.md).
- **Owner form actions.** The mark-handled and note forms carry a token tied to the owner session cookie. The action routes need a valid owner session cookie, the matching form token and a same-origin `Origin` or `Referer` when the browser sends one. A missing session, another session's token, a wrong token, a bad or repeated query token or another site is refused with a 404 page. A posted query token alone does not work. HEAD, GET, POST and JSON variants are refused before any read or write; a valid HEAD or GET gets 405 and changes nothing.
- **Owner response headers.** Every response under `/owner` sends `Cache-Control: no-store`, `Pragma: no-cache` and `X-Robots-Tag: noindex, nofollow`. The owner page also has a `noindex` meta tag and is absent from the sitemap and the robots allow list.
- **Form body size.** A signup body over 4096 bytes and a request body over 2048 bytes are refused before the form is parsed. Each gets one plain line. The limit counts declared `Content-Length` and streamed chunks.
- **Email limits.** One email address may try the signup 5 times in 10 minutes and the request form 5 times in 10 minutes. One email address may get one confirmation mail in 10 minutes; a resend inside that window gets one plain wait line and no mail.
- **Address limits.** Each form has its own limits for one client address: `VACUA_FORM_HOURLY_LIMIT` posts per hour (default 2) and `VACUA_FORM_DAILY_LIMIT` posts per day (default 10). The request form also has its own `REQUEST_ADDRESS_LIMIT` of 5 tries per 10 minutes for one client address. Counts are kept in the database, so a restart keeps them. The check runs before the body is parsed or read. Over a limit, the post gets one plain line and HTTP 429, and the owner page counts it as refused.
- **Stored caps.** One client address may hold 10 unconfirmed waitlist rows, and one email may hold one waitlist row. One client address or one email may hold 10 stored service requests. The service request table is capped at 100 stored rows. Over a stored cap, a new entry is refused with one plain line and HTTP 429; nothing is saved and no success is claimed. Waitlist and service request rows store the client address for these counts.
- **Person check.** Each form carries a signed open time and one simple question that needs a person answer in the same request. A post sent before `VACUA_FORM_MIN_SECONDS` (default 2) or with a missing or wrong answer is kept as unverified. An unverified entry sends no mail and is counted on the owner page.
- **Mail cap.** The app sends no more than `VACUA_MAIL_HOURLY_LIMIT` mails per hour (default 20) across both forms. The count is kept in the database. When the cap is reached, the entry stays saved, no mail goes out, and the owner page notes `mail not sent`.
- **Field lengths.** Every field is stripped, then checked before it reaches the database.
  - Signup: email 254 characters, source 100 characters.
  - Request: name 100, email 254, repository address 300, note 500.
  - An over-long field is refused with one plain line. It is never cut in silence.
- **Plain errors.** Form errors and limit refusals show one plain line. They never show stack traces or database details.
- **Security contact.** `/.well-known/security.txt` returns one `Contact` line. The line comes from `app/content.py`.
- **Removal links.** A signup stores only a hash of the removal token. A bad or reused link changes nothing.

## What is not protected

- There is no login, account system or payment system yet.
- There is no cross-site request forgery (CSRF) token on the two public forms. `SameSite=Lax` limits cookie use from other sites, but it is not a full CSRF fix. The owner action forms do carry a session-bound form token.
- The app does not stop very large traffic floods by itself beyond the body size and address limits. Use the host proxy or a firewall for that.
- GET pages, `/healthz`, `/robots.txt`, `/sitemap.xml` and `/.well-known/security.txt` have no rate limit.
- `X-Forwarded-For` is trusted for the client address only when the direct peer matches `VACUA_TRUSTED_PROXY` (or that setting is `yes`). Leave it as `no` when there is no trusted proxy, and do not expose the app directly to the internet without a proxy that sets this header.
- The app adds `Strict-Transport-Security` only on https or trusted-proxy https answers. The host should still redirect http to https.
- The database is protected by its connection and host settings, not by this app's code. Keep the connection string and keys secret.
- The request form and waitlist can still receive false or abusive content that passes the field checks.

## Where to change each limit

All numbers are in `app/limits.py`.

| What | Names in `app/limits.py` |
| --- | --- |
| Signup tries per email and window | `SIGNUP_LIMIT`, `SIGNUP_WINDOW_SECONDS` |
| Request tries per email and window | `REQUEST_LIMIT`, `REQUEST_WINDOW_SECONDS` |
| Request tries per client address and window | `REQUEST_ADDRESS_LIMIT`, `REQUEST_ADDRESS_WINDOW_SECONDS` |
| Unconfirmed waitlist rows per address or email | `MAX_UNCONFIRMED_WAITLIST_PER_ADDRESS`, `MAX_UNCONFIRMED_WAITLIST_PER_EMAIL` |
| Stored service requests per address, email or total | `MAX_REQUESTS_PER_ADDRESS`, `MAX_REQUESTS_PER_EMAIL`, `MAX_STORED_REQUESTS` |
| Confirmation mails per email and window | `CONFIRM_MAIL_LIMIT`, `CONFIRM_MAIL_WINDOW_SECONDS` |
| Form posts per client address | `VACUA_FORM_HOURLY_LIMIT`, `VACUA_FORM_DAILY_LIMIT` |
| Mails per hour across the app | `VACUA_MAIL_HOURLY_LIMIT` |
| Minimum form open time | `VACUA_FORM_MIN_SECONDS` |
| Bad owner token tries per client address | `OWNER_TRY_LIMIT`, `OWNER_TRY_WINDOW_SECONDS` |
| Signup body size | `MAX_SIGNUP_BODY_BYTES` |
| Request body size | `MAX_REQUEST_BODY_BYTES` |
| Signup email length | `EMAIL_MAX_LENGTH` |
| Signup source length | `SIGNUP_SOURCE_MAX_LENGTH` |
| Request name length | `REQUEST_NAME_MAX_LENGTH` |
| Request email length | `REQUEST_EMAIL_MAX_LENGTH` |
| Request repository length | `REQUEST_REPOSITORY_MAX_LENGTH` |
| Request note length | `REQUEST_NOTE_MAX_LENGTH` |

Other places to change:

- Response headers: `app/security.py`, in `SECURITY_HEADERS`, `CONTENT_SECURITY_POLICY`, `STRICT_TRANSPORT_SECURITY` and the cache constants.
- Refusal lines and the security contact line: `app/content.py`.
- Body and address checks, form handling and the cookie `Secure` rule: `app/main.py`, in `FormBodyLimitMiddleware`, `_cookie_secure`, `/join`, `/services/request` and `security_txt`. The owner cookie lifetime, path and signing are in `app/owner.py`; the proxy setting is parsed in `app/security.py`.
- Attempt storage and limits checks: `app/store.py`, in `allow_signup_attempt`, `allow_request_attempt`, `allow_request_address_attempt`, `allow_form_post`, `allow_confirmation_mail`, `waitlist_capacity_allows`, `request_capacity_allows` and `claim_mail_slots`.
- Person check: `app/human.py` and the `person_check` line in `app/content.py`.

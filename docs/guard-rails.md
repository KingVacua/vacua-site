# Guard rails

These are the browser-side guard headers for the site. They are set in one
place: `app/security.py`, in `SECURITY_HEADERS` and the middleware that
applies them. Every route gets the same set.

## Headers

- `Content-Security-Policy`: only same-site scripts, styles, images, fonts
  and connections; no objects; `frame-ancestors 'none'`. Inline scripts and
  styles are blocked by the nonce rule. Keep it as it is.
- `Strict-Transport-Security: max-age=31536000; includeSubDomains`: sent only
  on https or trusted-proxy https answers.
- `X-Content-Type-Options: nosniff`: stops content-type sniffing.
- `X-Frame-Options: DENY`: stops framing.
- `Referrer-Policy: strict-origin-when-cross-origin`: keeps the referrer
  limited to the origin for cross-site requests.
- `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=(), accelerometer=(), gyroscope=(), magnetometer=(), interest-cohort=()`:
  turns off camera, microphone, location, payment, USB, the motion and
  orientation sensors, and interest-cohort tracking. `sensors` here means
  `accelerometer`, `gyroscope` and `magnetometer`. A page that truly needs
  one of these gets a narrower policy for that page and the reason is noted
  below.
- `Cross-Origin-Opener-Policy: same-origin`: keeps the browsing context
  group isolated.
- `Cross-Origin-Resource-Policy: same-origin`: stops other sites from
  reading these responses.
- `X-Permitted-Cross-Domain-Policies: none`: stops Flash and PDF cross-domain
  policy files from granting access.

## Cache rules

- `Cache-Control: no-store` and `Pragma: no-cache` are sent on every
  signed-in, admin, token, owner, waitlist and payment page. This includes
  `/`, `/join`, `/services`, `/services/request`, `/leave`, `/confirm`,
  `/owner` and everything under it, `/status`, `/job*`, `/api/job*`,
  `/invoice*` and any answer that sets a cookie.
- Static files get `public, max-age=31536000, immutable`.
- Other public information pages get `public, max-age=60`.

## Per-page exceptions

No page currently needs camera, microphone, geolocation, payment, USB or
sensors. If a future page needs one, allow it in that page's own
Permissions-Policy and note the reason here. interest-cohort stays off
everywhere.

## Checks

- `scripts/live_site_check.py` checks every header on the live site over
  https and fails loudly when one is missing or wrong. It also checks that
  a private page returns `no-store`.
- `tests/test_response_headers.py` checks the shared header set on responses
  and on every route.
- `scripts/smoke_live.py` checks the same header set during smoke tests.
"""
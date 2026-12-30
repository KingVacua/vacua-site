# Content Security Policy

The site sends an enforced `Content-Security-Policy` header on every HTML
page as of 2026-12-30. Report-only watching is kept on a separate,
opt-in basis (see below).

## Enforced policy

`default-src 'self'; script-src 'self' 'nonce-<per-response>'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; report-uri /csp-report`

## Allowances

- `default-src 'self'`: only first-party resources load by default.
- `script-src 'self' 'nonce-...'`: `app/static/theme.js` is the only script. A per-response nonce covers the few inline scripts that must stay. JSON-LD blocks use `application/ld+json` and are not executable scripts.
- `style-src 'self'`: `app/static/style.css` is the only stylesheet.
- `img-src 'self'`: images come from `app/static`, such as `uo-logo.jpg`.
- `font-src 'self'`: no external fonts are used.
- `connect-src 'self'`: forms and API calls stay on the same origin.
- `object-src 'none'`: browser plugins are not allowed.
- `base-uri 'self'`: the base URL cannot be changed by injection.
- `form-action 'self'`: forms post only to the same origin.
- `frame-ancestors 'none'`: pages cannot be framed. This matches `X-Frame-Options: DENY`.

No third-party origin is required by the site. If one is added later, name it
here with why it is needed.

## Report-only watching

Browser reports go to `/csp-report`. Set `VACUA_CSP_REPORT_ONLY=1` to also
send `Content-Security-Policy-Report-Only` for watching without enforcing.

The game page under `/game/play/` uses a separate policy because it needs
WebAssembly. That policy is enforced too.

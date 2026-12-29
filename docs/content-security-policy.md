# Content Security Policy

The site sends `Content-Security-Policy-Report-Only`. It does not enforce the policy yet.

## Report-only policy

`default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`

## Allowances

- `default-src 'self'`: only first-party resources load by default.
- `script-src 'self'`: `app/static/theme.js` is the only script. JSON-LD blocks use `application/ld+json` and are not executable scripts.
- `style-src 'self'`: `app/static/style.css` is the only stylesheet.
- `img-src 'self'`: images come from `app/static`, such as `uo-logo.jpg`.
- `font-src 'self'`: no external fonts are used.
- `connect-src 'self'`: forms and API calls stay on the same origin.
- `object-src 'none'`: browser plugins are not allowed.
- `base-uri 'self'`: the base URL cannot be changed by injection.
- `form-action 'self'`: forms post only to the same origin.
- `frame-ancestors 'none'`: pages cannot be framed. This matches `X-Frame-Options: DENY`.

The game page under `/game/play/` uses a separate policy because it needs WebAssembly. That policy is also report-only where this document applies.
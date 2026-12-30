# Content Security Policy

The policy is enforced on every HTML response as of 2026-12-30.
A report-only copy of the same policy stays in place for watching.

## Enforced policy

`default-src 'self'; script-src 'self' 'nonce-<per-response>'; style-src 'self' 'nonce-<per-response>'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`

## Nonce

Each response gets a fresh nonce. It goes in `script-src` and `style-src`.
Inline scripts and inline styles must carry the same nonce attribute.
`'unsafe-inline'` is not allowed in either directive.

## Allowed origins

- `default-src 'self'`: first-party resources only.
- `script-src 'self'`: `/static/theme.js` plus nonced inline scripts.
- `style-src 'self'`: `/static/style.css` plus nonced inline styles.
- `img-src 'self'`: images from `/static`.
- `font-src 'self'`: no external fonts.
- `connect-src 'self'`: same-origin forms and API calls.
- `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`, `frame-ancestors 'none'`.

No third-party origin is required.

## Reports

Violation reports POST to `/csp-report`. The body is capped and rate limited.
Each accepted report writes one log line.

## Tests

The header tests compare the enforced policy, including the per-response nonce, and check that the nonce changes between requests.

# Guard rails

## Request limiting
- Setting: `VACUA_GUARD_IP_LIMIT` (default 30 per route per window), global ceiling 600 per window, window 60s.
- Raise: set the env var or edit `REQUESTS_PER_IP_PER_WINDOW` / `REQUESTS_GLOBAL_PER_WINDOW` / `GUARD_WINDOW_SECONDS` in `app/guard.py`.

## Body size cap
- Setting: per-route caps in `app/limits.py` and `DEFAULT_BODY_LIMIT_BYTES` (65536) / `HARD_BODY_LIMIT_BYTES` (1048576) in `app/guard.py`.
- Raise: increase the relevant constant or env.

## Waitlist bot trap
- Hidden field `website` plus minimum time-to-fill (`VACUA_FORM_MIN_SECONDS`, default 2s).
- Dropped submissions are logged as "dropped submission" with no address or content.

## Input validation
- One helper per field in `app/guard.py` (`validate_email`, `validate_name`, etc.) with explicit allow lists and length limits.

## Output escaping
- Template autoescaping stays on; visitor text is escaped for JSON-LD, meta tags, titles, sitemap and email bodies via `app/guard.py` helpers.

## Content Security Policy
- Enforced `Content-Security-Policy` on every HTML page; report-only available via `VACUA_CSP_REPORT_ONLY=1`.

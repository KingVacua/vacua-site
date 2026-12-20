# Public words check

`scripts/public_words_check.py` keeps internal work off the public site. It
fails when a public page, response, header or static text asset shows an
internal word. The tests are in `tests/test_public_words.py`. The script is the
first of the 11 checks in `scripts/site_check.py`, runs in the `ci.yml` check
job and has its own step in `ci.yml`, and its tests run in the `pre-push audit`
job through pytest.

## Routes and states checked

The checker starts the app with the FastAPI test client against a temporary
SQLite file and requests every public route and result state. It also renders
every public template state and checks plain response lines, emails and public
text assets. The HTTP pass covers:

- home `/` and every signup form error state
- signup result pages: confirmed, already, check, waiting, unsent, unreachable
- the signup link page with the removal link
- `/leave` invalid and removed result pages
- `/confirm` refusal and redirect result
- `/privacy`, `/services`, `/contact` and every other public page in
  `app.main.PUBLIC_PAGES`
- `/terms` (currently not served, so its 404 page is checked)
- the private status page `/status/<key>` for a seeded request, plus `/status`
  and `/status/<key>` not found states
- `/no-such-page`, `/robots.txt`, `/sitemap.xml`,
  `/.well-known/security.txt` and `/healthz`
- `POST /join` and `POST /services/request` refusal answers

The full run checks 123 public items and prints
`PASS: 123 public pages checked, no banned words.` when clean.

## Words and patterns banned

The checker fails on these groups in page text, titles, meta tags, alt text,
hidden inputs, comments, JSON-LD, response headers and text assets:

- markers: `TODO`, `FIXME`, `XXX`
- hosts: `example.com`, `localhost`, `127.0.0.1`
- environment names: any `VACUA_` or `RESEND_` setting name
- token shapes: long hex or base64 strings, plus provider token prefixes
- debug and backend words: `Traceback`, `sqlite`, `Postgres`
- repository and host names: `KingVacua`, `github.com`, `render.com`
- source file names: any `.py` or `.yml` file name
- issue or pull request numbers: `#<number>` and existing `PR #` patterns

The checker leaves the required hidden `form_started` form value and the
visitor removal link `href` out of the token-shape scan, because the browser
needs those to submit the form and leave the list. The visible removal path is
still banned.

## Allow list

`scripts/public_words_allow.json` is the only way to allow a banned word. Each
entry needs all three fields:

```json
{
  "word": "example.com",
  "route": "/contact",
  "reason": "Current contact address is the marked placeholder in app/content.py until launch."
}
```

The word must match exactly, the route must be the exact public route, and the
reason must be one line. The check fails when an entry has no word, route or
reason, when a reason is not one line, or when a valid entry no longer matches
anything. Stale allowances cannot pile up.

The current entries allow `example.com` only on `/contact` and
`/.well-known/security.txt`, for the marked placeholder contact address. The
first real run flagged `example.com` in the contact template, the contact HTTP
body, the rendered security contact line and the security.txt HTTP body. Remove
those entries when Jermont replaces the placeholder address.

## Tests and prevention

`tests/test_public_words.py` covers a clean page, one injected word for each
group above, a valid route-scoped allowance, an allowance with no reason, an
allowance that matches nothing, the real allow list shape and the HTTP route
coverage. `tests/test_guard_hardening.py` keeps the older adversarial tests for
headers, encoded text, split tags and JSON-LD.

When a new internal word or route appears, add it to the checker and add a
break test beside the others. Never add a broad allowance; use one exact word
on one route with one plain reason. Never weaken the check.

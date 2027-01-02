# Read-only opening cutover

Short opening of the public read-only pages while payments and the rest of the
site stay closed.

## Public read-only routes

Exactly these GET and HEAD routes are open when `VACUA_READ_ONLY=1`:

- `/` (home)
- `/fix` (fix library) and `/fix/<slug>` for each fix page
- `/guides` and `/guides/<slug>` for each guide
- `/security`
- `/terms`
- `/privacy`
- `/static/*` for the assets those pages load

Every other path stays closed with HTTP 503 (`Under construction.`,
`Retry-After: 3600`, `X-Robots-Tag: noindex, nofollow`). That includes every
form POST (`/join`, `/services/request`, `/csp-report`, `/leave*`, `/confirm*`),
`/invoice/*`, `/status*`, `/owner*`, `/owner/bot/run`, `/fixes*`, `/pricing`,
`/services`, `/robots.txt` and `/sitemap.xml`. `/healthz` and
`/.well-known/*` keep answering as before for Render and the security contact.

## What Buffy sets

Render service `srv-dcl1q640916s73cfltn0`:

- Set `VACUA_READ_ONLY=1`. Leave `VACUA_CONSTRUCTION` and all other values as
  they are. The app serves only the read-only routes above.

Cloudflare Worker (zone `vacuainterval.com`):

- Pass these path patterns through to Render instead of the construction hold:
  `vacuainterval.com/`, `vacuainterval.com/fix`, `vacuainterval.com/fix/*`,
  `vacuainterval.com/guides`, `vacuainterval.com/guides/*`,
  `vacuainterval.com/security`, `vacuainterval.com/terms`,
  `vacuainterval.com/privacy`, `vacuainterval.com/static/*`.
- Keep the hold on all other paths, especially `/services*`, `/report*`,
  `/pack*`, `/read*`, `/pricing*`, `/join*`, `/invoice*`, `/status*`,
  `/owner*`, `/fixes*`, `/robots.txt`, `/sitemap.xml`.

The Render gate is the backstop: even if a Worker path leaks through, form
posts, invoice, status, owner and bot routes still answer 503.

## Reverse

- Cloudflare Worker: remove the pass-through paths above and restore the hold
  on every path.
- Render: clear `VACUA_READ_ONLY` (set it to empty or `0`). The site returns to
  the closed construction screen (or the normal open site if
  `VACUA_CONSTRUCTION` is also cleared).

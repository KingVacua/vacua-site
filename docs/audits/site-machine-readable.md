# Site machine-readable audit

## What was added

- `app/discovery.py` builds JSON-LD from public content: `service_offer()`, `faq_page()`,
  `breadcrumb(items)`, `organization()`, `jsonld_bundle()`.
- `GET /structured-data.json` returns the bundle as JSON with `application/ld+json`.
- `GET /llms.txt` returns a short plain-text list of public pages and the price line.
- `GET /feed.xml` returns an Atom feed with one entry per page that carries a real date.
- `<link rel="alternate" type="application/ld+json" href="/structured-data.json">` in the
  base template head. Inline scripts are forbidden on public pages, so a link tag is
  used instead of a script tag.
- `scripts/machine_readable_check.py` validates the three endpoints.

## Values

- Service name from `CONTENT["site"]["service_name"]`.
- Price from `CONTENT["pricing"]["price"]`: `$19.77 a month for each repository`.
- Offer priceCurrency: USD.
- FAQ questions from `CONTENT["faq"]["questions"]`.
- Organization name from `CONTENT["site"]["name"]`.
- Contact address from `CONTENT["contact"]["address"]` (placeholder until launch).
- Feed dates from `app/dates.py` `LAST_UPDATED`.

## Checks

- Valid JSON on `/structured-data.json`.
- Price in JSON-LD equals the price source.
- FAQ JSON-LD question count equals rendered questions.
- Every breadcrumb URL is a route.
- `/feed.xml` parses as XML with at least one entry and a date matching `LAST_UPDATED`.
- `/llms.txt` lists every public route.
- Break tests prove each check fails when the value is wrong.

## Placeholder values to replace at launch

- `CONTENT["site"]["domain"]` (currently `vacuainterval.com`).
- `CONTENT["contact"]["address"]` (currently `contact@example.com`).

## Byte counts

- Home page HTML raw/gzip: within budget after the link tag (about 100 bytes added).
- No new JavaScript, asset or dependency.

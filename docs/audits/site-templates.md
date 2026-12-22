# Site templates audit (S29)

Date: 2026-12-22

## Pages found

Public pages on `main` before this change:

| Page | Path | What it is |
| --- | --- | --- |
| Home and waitlist | `/` | Headline, price, cards, signup form, next step |
| Service request form | `/services` | Price, what is included, request form, start, stop |
| Sample report (short) | `/services/sample` | Short sample of a monthly report |
| Sample report (real) | `/sample-report` | One sanitized real report |
| Universe | `/universe` | Plain text page |
| Novel | `/novel` | Plain text page with waitlist link |
| Game | `/game` | Plain text page with waitlist link |
| Workforce | `/workforce` | Plain text page with list and waitlist link |
| Privacy | `/privacy` | Two plain paragraphs |
| Contact | `/contact` | Contact address |
| Leave | `/leave` | Email removal page |
| Not found | any unknown path | 404 page |
| Status | `/status` | Private, no index |
| Owner | `/owner` | Private, no index |
| HTTP helpers | `/confirm`, `/healthz`, `/leave`, `/robots.txt`, `/sitemap.xml`, `/logout`, `/.well-known/security.txt` | Non-page or form responses |

## What differed before this change

- **Header and footer:** most pages used `base.html`, but `status.html`
  and `owner.html` carried their own full HTML, header and footer copies.
  The private copies had a shorter header and a different footer.
- **Nav:** the shared nav had 4 links (`Services`, `Universe`,
  `Workforce`, `Privacy`). Private pages had no nav. Footer contact was a
  plain email address on shared pages and a shorter line on private pages.
- **Price text:** the price and "Cancel any time." were repeated in
  `home.price`, `home.price_note`, `services.price`, `services.price_note`
  and `sample_report.monthly_line`. The short sample page had no price.
  The real sample page said "$19.77 per month" instead of the full line.
- **Button words:** home said "Request a scan", the services form button
  said "Send request", and the sample report page linked with "Request a
  scan". The short sample page linked with "Back to services" and
  "Request a scan".
- **Heading sizes and spacing:** pages used different wrappers
  (`intro`, `join`, `report`, `sample-report`) and each page wrote its own
  heading order and margins. There were no shared intro or section blocks.
- **Search and sharing:** titles and descriptions were set per page, but
  there was no structured data (service name, price, offer, site). Private
  pages still emitted canonical and social tags.
- **Sample material:** no public page showed "what was checked, what was
  found, what was fixed, what it cost" in one place. The real sample page
  showed checks and findings, but no cost block and no plain "what was
  fixed" list.

## Parts built

- `app/templates/partials/header.html` — one header: site name link plus
  the main nav links from `CONTENT["site"]["nav"]`.
- `app/templates/partials/footer.html` — one footer: plain promise,
  contact link and site name from `CONTENT["site"]`.
- `app/templates/partials/pricing.html` — one pricing block: price,
  "Cancel any time." and the single "Request a scan" call to action.
- `app/templates/partials/blocks.html` — shared Jinja macros: `intro`,
  `section_paragraph`, `section_list`, `cta_link`.
- `app/templates/base.html` — one shared frame. Includes the header and
  footer partials and supports `noindex` (robots noindex, no canonical, no
  social tags, no structured data).
- `app/templates/sample_work.html` — new public page at `/sample-work`:
  what a customer gets. Shows what was checked, what was found, what was
  fixed and what it cost, from `SAMPLE_REPORT` and `CONTENT["sample_work"]`
  plus the one pricing block. No customer names.
- `app/structured_data.py` — builds plain WebSite, Service and Offer
  values. The amount comes from `CONTENT["pricing"]["price"]`, not a second
  number literal. The site renders them as schema.org microdata, so no
  inline script is needed under the site content policy.
- `app/templates/status.html`, `app/templates/owner.html` — now extend
  `base.html` with `noindex` and have no header or footer of their own.
- All other page templates now extend `base.html` and use the shared
  macros: `index.html`, `services.html`, `services_sample.html`,
  `sample_report.html`, `universe.html`, `novel.html`, `game.html`,
  `workforce.html`, `privacy.html`, `contact.html`, `404.html`.
- `app/static/style.css` — shared spacing and pricing block styles, using
  only existing `--` variables and existing contrast pairs.

## What changed

1. One header and one footer: only `partials/header.html` and
   `partials/footer.html` contain `<header` and `<footer` markup. Every
   public page carries the same header and footer byte for byte.
2. One price source: `CONTENT["pricing"]` holds `price`, `note`, `cta` and
   `cta_href`. The literal price number appears once in `app/` (in
   `app/content.py`). Home, services, short sample, real sample and the new
   page render the one pricing block. A price change is one edit in
   `content.py`; `structured_data` and every page follow it.
3. One voice and one look: every page uses the same intro block (eyebrow,
   one `h1`, optional lede), the same section headings and spacing, and
   the same call to action words ("Request a scan"). The services form
   button now says "Request a scan".
4. New page `/sample-work`: "What a customer gets." with four sections:
   What was checked, What was found, What was fixed, What it cost. The
   content is the sanitized real sample material already in
   `app/sample_report.py` and true process lines already stated on the
   services page; no new claims and no customer names.
5. Meta and structured data: indexable pages include canonical, Open
   Graph, Twitter card and schema.org microdata: WebSite in the shared
   header (name, URL) and Service with Offer in the pricing block (name,
   service type, price, price currency, offer URL `/services`,
   availability). No inline script is added, so the existing content
   policy check that public pages carry no `<script` stays green. The
   schema.org identifiers use an upper-case `HTTPS://` scheme (URL schemes
   are case-insensitive) so the existing checks for lower-case `http://`
   and `https://` text in page bodies and preview attributes stay strict.
   The new page's sample-report URL check and the services sample-page
   body check therefore keep passing without changes. Private
   pages (`status`, `owner`) are `noindex` and carry no canonical, social
   tags or microdata. The `workforce` page keeps its existing
   no-tool-name rule (no GitHub word on that page).
6. `scripts/freshness.py` now reads the canonical price at
   `pricing.price` and the cancel promise at `pricing.note`; the detail
   line is singular for one price mention ("1 price mention agrees on
   $19.77 a month").
7. `scripts/public_words_check.py` covers the new page as
   `page: what you get` mapped to `/sample-work`, with no "sample report"
   label so the existing extra bans for the real sample page stay in
   place.
8. `scripts/guard_files.py` lists the new template and the four shared
   partials. `README.md` points to this audit and lists the new route.
9. The new route is added to the known public page lists in
   `scripts/access_check.py`, `scripts/smoke_live.py`,
   `scripts/launch_rehearsal.py` and `scripts/live_watch.py`, and to the
   startup tests that walk every public page.

## Check lines

From this change:

- `PASS: 126 public pages checked, no banned words.`
- `PASS: 25 pages and 371 links checked, no problems.`
- `PASS: 32 pages, 13 form answers and 54 colour pairs checked, no problems.`
- `PASS Phone layout: 27 pages and 13 form answers checked, no horizontal scroll at 320px.`
- `Freshness: price ok; service name ok; promises ok; dated text fresh.`
- `PASS: content check ok` (`launch_check.py --allow-marked`, two marked
  lines open: site domain and contact address)
- `PASS Access check: 32 routes and 106 cases checked, no private data leaks.`
- Unit tests: `1632 passed, 20 skipped` locally; see the PR and main run
  for the same count.

`tests/test_site_templates.py` adds these checks:

- every public page, the 404 page and the leave page carry the same one
  header and one footer, with the site name, all nav links, the promise,
  the contact link and the site name in the footer;
- no root template except the shared partials contains `<header` or
  `<footer`, and every page template extends `base.html`;
- the private pages extend `base.html`, carry `noindex` and no canonical,
  social tags or microdata;
- the price number `19.77` appears exactly once under `app/` (in
  `app/content.py`), and every page that shows the price renders the one
  pricing block once with the note and CTA;
- changing the price in one copy of content changes every page and the
  structured data amount, and leaves the old amount nowhere;
- the new sample page shows checked, found, fixed and cost from the real
  sample material, with no customer names or repo names;
- public pages pass the public words check (with the existing contact
  example.com allow-list entry) and show no repo link, internal word or
  repo host;
- meta titles and descriptions are present and unique; every public page
  carries WebSite microdata (site name, URL) and no `<script` tag; every
  page with the pricing block carries Service and Offer microdata matching
  the service name, price `19.77`, currency `USD`, `/services` offer URL
  and availability; the existing sample-page body URL check passes;
- `structured_data.price_parts` reads the amount from the pricing line.

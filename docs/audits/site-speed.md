# Site speed and print/mobile polish (S31)

Measured with the FastAPI app via Starlette's `TestClient` over a temporary
SQLite database. "Raw" is the uncompressed response body. "Sent" is the
`Content-Length` the server actually puts on the wire. Page routes are the 11
public pages in `app.main.PUBLIC_PAGES`; the 404 answer and `/leave` are listed
separately as other public answers.

## Before

Before this pass the app did not send `Content-Encoding` for HTML, CSS or any
other text response, so the bytes sent equalled the raw bytes. The gzip column
is an offline `gzip -9` reference only, not what the server sent.

### Routes

| Route | Raw / sent before | gzip -9 reference (not served) |
| --- | ---: | ---: |
| `/` | 6,739 | 2,239 |
| `/universe` | 3,032 | 988 |
| `/novel` | 2,941 | 923 |
| `/game` | 3,095 | 947 |
| `/workforce` | 3,587 | 1,163 |
| `/services` | 5,518 | 1,818 |
| `/services/sample` | 5,118 | 1,478 |
| `/sample-report` | 6,309 | 1,823 |
| `/sample-work` | 5,650 | 1,656 |
| `/privacy` | 3,430 | 1,185 |
| `/contact` | 2,664 | 878 |
| **Public pages total (11)** | **48,083** | 15,098 |
| `/no-such-page` (404) | 2,735 | — |
| `/leave` | 2,787 | — |
| **All listed routes total** | **53,605** | 16,940 |

### Static files and biggest files

| File | Size before | Notes |
| --- | ---: | --- |
| `app/static/style.css` | 10,226 | Biggest file; served uncompressed. Offline gzip -9: 2,238. |
| `app/static/preview.png` | 7,289 | 1200x630 share image; not loaded by the page itself. Offline gzip -9: 3,896. |
| `/` HTML | 6,739 | Biggest HTML route. |
| `/sample-report` HTML | 6,309 | Second biggest HTML route. |
| `/sample-work` HTML | 5,650 | Third biggest HTML route. |

Cache headers already existed before this pass: static files used
`Cache-Control: public, max-age=31536000, immutable`; cacheable pages used
`public, max-age=60`; `/`, `/services`, `/leave` and private routes used
`no-store`. They are kept and now covered by extra plain HTTP checks.

Mobile and print state before this pass: no `@media print` rules existed, so
printed pages included the site header/navigation, footer, skip link and
buttons. Existing share meta in `base.html` already carried `og:title`,
`og:description`, `og:type`, `og:url`, `og:image` and the Twitter card tags
from each page's title and description; it is kept and now tested.

## After

### What changed

- Added Starlette `GZipMiddleware` as the outermost middleware in
  `app/main.py` (`minimum_size=500`, `compresslevel=6`). HTML and CSS (and other
  text responses over 500 bytes) are compressed when the client sends
  `Accept-Encoding: gzip`; PNG is not compressed; responses add
  `Vary: Accept-Encoding`; clients that do not accept gzip get plain bytes.
- CSS: combined the three duplicated card blocks (`.join`, `.first-visit`,
  `.pricing`) into one shared rule, then removed comments and redundant
  whitespace. `style.css` went from 10,226 to 9,071 bytes raw. Every remaining
  class is used in templates or content; accessibility-required focus and
  reduced-motion rules are kept.
- Added `@media print` rules: header/navigation, footer, skip link, start strip,
  CTA containers, `.button` links and `<button>` elements are hidden; body text
  is 16px; main padding is removed; links are underlined; cards, report
  sections, findings and visit/pricing/join blocks avoid page breaks inside.
- Added `body { overflow-wrap: break-word; }` so long words cannot widen a
  phone page.
- Re-encoded `app/static/preview.png` (1200x630) as a 2-bit palette PNG with no
  pixel changes: 7,289 to 3,756 bytes. The only below-fold page image (canon
  panel) already has `loading="lazy"`, `decoding="async"`, `width="1200"` and
  `height="675"`; this is now covered by a test for every rendered image.
- Verified share card meta on every public page comes from the page title and
  description; tests now fail if it is lost.

### Routes

"Sent after" is the compressed `Content-Length` with
`Accept-Encoding: gzip`; raw HTML is unchanged.

| Route | Raw before | Sent before | Raw after | Sent after (gzip) |
| --- | ---: | ---: | ---: | ---: |
| `/` | 6,739 | 6,739 | 6,739 | 2,236 |
| `/universe` | 3,032 | 3,032 | 3,032 | 991 |
| `/novel` | 2,941 | 2,941 | 2,941 | 926 |
| `/game` | 3,095 | 3,095 | 3,095 | 949 |
| `/workforce` | 3,587 | 3,587 | 3,587 | 1,165 |
| `/services` | 5,518 | 5,518 | 5,518 | 1,820 |
| `/services/sample` | 5,118 | 5,118 | 5,118 | 1,479 |
| `/sample-report` | 6,309 | 6,309 | 6,309 | 1,825 |
| `/sample-work` | 5,650 | 5,650 | 5,650 | 1,655 |
| `/privacy` | 3,430 | 3,430 | 3,430 | 1,188 |
| `/contact` | 2,664 | 2,664 | 2,664 | 880 |
| **Public pages total (11)** | **48,083** | **48,083** | **48,083** | **15,114** |
| `/no-such-page` (404) | 2,735 | 2,735 | 2,735 | 903 |
| `/leave` | 2,787 | 2,787 | 2,787 | 948 |
| **All listed routes total** | **53,605** | **53,605** | **53,605** | **16,965** |

### Static files and biggest files

| File | Size before | Size after | Served after |
| --- | ---: | ---: | ---: |
| `app/static/style.css` | 10,226 | 9,071 | 2,153 (gzip) |
| `app/static/preview.png` | 7,289 | 3,756 | 3,756 (not compressed) |
| `/` HTML | 6,739 | 6,739 | 2,236 (gzip) |
| `/sample-report` HTML | 6,309 | 6,309 | 1,825 (gzip) |
| `/sample-work` HTML | 5,650 | 5,650 | 1,655 (gzip) |

Home page text transfer (HTML + CSS) went from 16,965 bytes raw to 4,389 bytes
(gzip 2,236 + 2,153). All 13 listed routes went from 53,605 bytes raw to 16,965
bytes served. `style.css` raw size is 11.3% smaller; `preview.png` is 48.5%
smaller.

### Phone, desktop and print checks

Checked every public page in a real browser at 320px and 1280px:

- 320px: document scroll width equals viewport width (320px) on all 11 pages;
  no visible element overflows; no text below 16px; main spans 0..320px.
- 1280px: document scroll width equals viewport width (1280px) on all 11 pages;
  main is 760px wide and centred (260..1020px); no visible overflow; no text
  below 16px.
- Print (emulated on `/sample-report`): site header (including navigation),
  footer, CTA/button elements and skip link are hidden; main content remains
  visible at 16px.

### Check lines

Existing checks (all pass; no existing check was weakened):

- `PASS: 126 public pages checked, no banned words.`
- `PASS: 25 pages and 385 links checked, no problems.`
- `PASS: 32 pages, 13 form answers and 54 colour pairs checked, no problems.`
- `PASS Phone layout: 27 pages and 13 form answers checked, no horizontal scroll at 320px.`
- `PASS: content check ok`
- `Freshness: price ok; service name ok; promises ok; dated text fresh.`
- `PASS Access check: 32 routes and 106 cases checked, no private data leaks.`

New tests in `tests/test_site_speed.py` (7 tests):

- Every public page keeps share meta (`og:title`, `og:description`, `og:type`,
  `twitter:card`) matching its title and description.
- Every public page fits the HTML budget: raw <= 7,000 bytes and gzip
  `Content-Length` <= 2,500 bytes (After maximums: 6,739 raw, 2,236 gzip).
- CSS fits raw <= 9,500 bytes and gzip <= 2,400 bytes; hashed static URLs and
  plain static URLs return `public, max-age=31536000, immutable` on plain HTTP
  without HSTS; PNG is not text-compressed and is <= 5,000 bytes.
- Text is gzip-compressed only when the client accepts gzip and adds
  `Vary: Accept-Encoding`.
- Every rendered image has `src`, non-empty `alt`, positive `width` and
  `height`, `loading="lazy"` and `decoding="async"`.
- Print CSS hides header/navigation, footer, skip link, start strip, `.button`
  and `button`, and keeps break-inside avoidance and 16px text.
- The share image keeps 1200x630 PNG dimensions and stays within 5,000 bytes.

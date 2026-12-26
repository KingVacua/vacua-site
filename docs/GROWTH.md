# Site growth and hardening pass

Date: 2026-12-26. This pass keeps the current services, prices, payment links and
protected page copy. It makes the existing offers easier to find and compare,
adds a low-effort registration checklist, and removes repeated file reads from
the static asset hash path.

## What changed

- Pricing now shows every service with its live price, a short summary, plain
  features and a next step. All words and price keys live in
  `app/content.py` (`service_catalog`), and prices still come from
  `app/content.py` `pricing` only.
- The footer links to `/pricing` and the "Guides" link now points to `/guides`
  instead of `/checks`.
- Free guides and fix pages now end with the shared "Request a scan" button and
  a link to `/pricing`. The `/checks` and `/fix` pages also link to `/pricing`.
- `app/assets.py` caches short content hashes by file path, size, inode and
  nanosecond change times. A render no longer reads and hashes the same file on
  every request. A changed file gets a new hash on the next call.
- No new service, price, discount, payment method, outside script, tracker,
  workflow or account was added. The `/services`, `/fix-log` and `/music` copy
  is unchanged.

## Measured results

Measured with `/tmp/sitevenv/bin/python` on 2026-12-26 in this checkout.
`asset_url` was run 200 times per sample, alternating the old function from
`5e5583e` and the new function, with 7 samples per file and the median shown.

| Asset | Before, 200 calls | After, 200 calls | Change |
| --- | ---: | ---: | ---: |
| `uo-logo.jpg`, 358,926 bytes | 164.1 ms | 58.1 ms | 2.8x faster |
| `style.css`, 9,472 bytes | 146.3 ms | 53.5 ms | 2.7x faster |
| `theme.js`, 939 bytes | 45.5 ms | 42.9 ms | 1.1x faster |
| `preview.png`, 3,756 bytes | 43.7 ms | 40.0 ms | 1.1x faster |

A `TestClient` `GET /` with gzip, alternating the old and new `asset_url` for
7 rounds of 100 requests, had a median of 12.78 ms before and 11.53 ms after per
request. The rounds varied from 7.34 to 23.44 ms, so treat that page number as
noisy. The direct `asset_url` numbers above are the reliable result.

Page budgets still pass. The largest public pages after this pass are
`/faq` at 7,167 raw / 2,397 gzip bytes, `/sample-report` at 7,082 / 2,150, and
`/services` at 6,980 / 2,315. `/pricing` is 5,977 raw / 1,806 gzip bytes. Limits
remain 7,400 raw and 2,500 gzip bytes.

## Low-effort website registration checklist

The site already has the technical pieces crawlers need: `/sitemap.xml`,
`/robots.txt`, `/llms.txt`, canonical URLs, Open Graph and Twitter meta,
JSON-LD, `/feed.xml`, `/structured-data.json` and `/.well-known/security.txt`.
The remaining step is account ownership verification, which only the owner can
do. These are free, low-effort and add no script or tracker to the site.

1. **Google Search Console** (about 5 minutes): open
   <https://search.google.com/search-console/welcome>, add a Domain property for
   `vacuainterval.com`, verify with the DNS TXT record at the domain host, then
   submit `https://vacuainterval.com/sitemap.xml` in the Sitemaps report.
   Search Console shows queries, clicks and indexing without a site script.
   References: <https://support.google.com/webmasters/answer/34592> and
   <https://support.google.com/webmasters/answer/7451001>.
2. **Bing Webmaster Tools** (about 2 minutes after Google): open
   <https://www.bing.com/webmasters>, sign in, and import the verified property
   from Google Search Console. Importing brings its sitemap and usually verifies
   the site automatically. A manual add and verify is also available. Microsoft
   Bing also feeds many other search tools and assistants.
   References: <https://www.bing.com/webmasters/help/add-and-verify-site-12184f8b>
   and <https://www.bing.com/webmasters/help/sitemaps-3b5cf6ed>.
3. **Yandex Webmaster** (optional, about 5 minutes): open
   <https://webmaster.yandex.com/sites/>, add `https://vacuainterval.com`, verify,
   and add the sitemap. Useful only if visitors from Yandex matter.
   Reference: <https://yandex.com/support/webmaster/en/service/quick-start.html>.
4. **IndexNow** (optional, later): Bing, Yandex, Seznam, Naver, Yep, the Internet
   Archive and Amazonbot use it. Google does not. It needs a key file at the site
   root and a request sent when pages change. That is an outside service and a
   new automated step, so it needs an owner decision first. Do not add it until
   then. References: <https://www.bing.com/indexnow/getstarted> and
   <https://indexnow.com/faq>.
5. **Skip paid and generic web directories.** Most charge a fee or add tracking
   and send little real traffic. Do not add ad scripts, pixels or iframes; that
   breaks the site's no-tracking rule.

**Best immediate follow-up:** verify Google Search Console, submit the sitemap,
then import the property into Bing Webmaster Tools. This costs no code, no money
and no new site requests, and it gives real search queries to guide the next
content or offer change.

## Next profit follow-ups, ranked

1. **Done in this pass:** pricing in the footer, every service and its features
   on one page, and one clear scan button on the free guides and fix pages.
2. **Next, owner only:** Google Search Console and Bing registration above.
3. **After 2 to 4 weeks of search data:** use Search Console queries to choose
   one new guide or fix page for the most common real question. Keep the page
   plain and free, with the same pricing link and scan button.
4. **Needs an owner decision, not built:** a second paid tier, annual pre-pay
   discount, sponsor spot activation after traffic is measured, follow-up email
   after a report, or an IndexNow submitter. Each changes money, promises,
   outside services or automation, so each needs a clear owner decision and a
   written exit plan first. Keep cash and game currency separate.

## Local checks run

- `pytest` on pricing, templates, speed budgets, attract, fix library, fixes,
  checks, public words, truth guard, services, fix log and content tests.
- `scripts/public_words_check.py`: 221 public pages, no banned words.
- `scripts/link_check.py`: 62 pages and 1,562 links, no problems.
- `scripts/a11y_check.py`: 69 pages, 13 form answers and 56 colour pairs, no
  problems.
- `scripts/truth_guard.py`: site truth and dates ok.
- `scripts/foundation_check.py`: 186 checks passed.

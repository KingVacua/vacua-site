# Content map and edit guide

All public words live in `app/content.py`. This is the site's simple content system (CMS). One source feeds every page, so a price or promise change reaches every place that uses it.

## Find the words

| Page or block | Content key | Template |
| --- | --- | --- |
| Home (under construction, logo and waitlist) | `home` | `index.html` |
| Universe, novel and game notices | `universe`, `novel`, `game` | `universe.html`, `novel.html`, `game.html` |
| Start strip | `first_visit.strip` | `partials/blocks.html` |
| Services and request form | `services` | `services.html` |
| Pricing block | `pricing` | `partials/pricing.html` |
| Service features on the pricing page | `service_catalog` | `pricing.html` |
| Sample report | `sample_report` | `sample_report.html` |
| What a customer gets | `sample_work` | `sample_work.html` |
| Sample monthly report | `services_sample` | `services_sample.html` |
| FAQ | `faq` | `faq.html` |
| Limits | `limits` | `limits.html` |
| Contact | `contact` | `contact.html` |
| Privacy | `privacy` | `privacy.html` |
| 404 page | `not_found` | `404.html` |
| One-time report | `report` | `report.html` |
| Field guide pack | `pack` | `pack.html` |
| Fixes and guides | `fix_pages.py`, `fixes_data.py`, `ci_fixes.py`, `guides.py` | `fix_*.html`, `guide*.html` |
| Payment text and notes | `payments` | `partials/payment.html` |

Shared blocks live in `app/templates/partials/`. Change a shared block once instead of copying the change into each page. The home logo image is `app/static/uo-logo.jpg`; its alt text is `home.logo_alt`.
The shared scope, payment and refund terms are in `payments`; pricing, terms, FAQ and limits show the same refund rule. Fix detail pages use `/fix/<slug>`, while `/fixes/<slug>` redirects there and family filters on `/fixes` are not indexed.

## Edit loop

1. Change one string in `app/content.py`. Keep one price in `pricing.price` and one cancel line in `pricing.note`.
2. Run `python scripts/site_check.py` to check words, links, accessibility, phone layout, private access, the store round trip, settings, launch checks and tests.
3. Run `python scripts/freshness.py` and `python scripts/truth_guard.py` when the change touches claims, dates or money.
4. Open a pull request. Merge only when every job passes.

## Guardrails

- Do not add a new public promise in a template. Add it to `app/content.py` and back it in `app/limits.py`, `app/sample_report.py` or the service code.
- Do not copy a price, payment link or button label into a second place. The payment link addresses come from Render settings, not from content or templates.
- Never need a setting value in public words. Keep secrets out of content, templates and commits.
- Update `app/dates.py` when a dated page changes in a real way.
- Keep cash and game currency separate. The rules and build order are in `docs/WORLD.md`. Do not add a game price, wallet or purchase link without an owner decision and an update to that file.

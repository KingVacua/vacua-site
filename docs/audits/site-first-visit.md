# Site first-visit path audit (S30)

Date: 2026-12-22

## What changed

1. **Home first-visit track.** The home page now has a short section
   directly under the headline and lead, before the price block:
   **Start here.** Four numbered steps, in order, each one short plain
   sentence:
   1. What this is.
   2. Who it is for.
   3. What you get.
   4. Price and how to start.
   The words live in `CONTENT["first_visit"]` in `app/content.py`. The
   section is rendered by a new `first_visit` macro in the existing shared
   block partial `app/templates/partials/blocks.html`, so it uses the
   shared layout and section styles. The section has `id="start-here"` so
   other pages can link to it.
2. **Start here strip.** Every public page except the home page now shows
   one small strip at the top of `<main>`, before the page heading:
   "New to VacuaInterval? Start here", with one plain link to the home
   track (`/#start-here`). The words, label and link live in one place,
   `CONTENT["first_visit"]["strip"]`, and one macro `start_strip` in
   `app/templates/partials/blocks.html`. `base.html` renders the strip for
   every public page unless `home_page` is true or the page is `noindex`
   (so `/status` and `/owner` stay clean and private). The 404 page, the
   signup link page and the leave result page also show the strip because
   they are public pages that are not the home page.
3. **No script.** Both parts are plain HTML. Links are normal `<a href>`
   links. The track is an ordered list (`<ol>`) in document order, so it
   reads in order with styles off. No inline script, no `onclick`, no
   `javascript:` link.
4. **One price and one call to action.** The track says the price is one
   flat monthly fee for each repository but does not repeat the number or
   the price line. The only price text and the only "Request a scan"
   button come from `partials/pricing.html` and `CONTENT["pricing"]`. The
   price literal `19.77` still appears once in `app/` (in
   `app/content.py`). No new button label was added; the strip is a
   normal link, not a button.
5. **Words stay clean.** The track and strip use no internal words, chat
   names, tool names, repo names or repo links. The existing public words
   check and new tests scan every rendered page state.
6. **Look.** `app/static/style.css` adds shared spacing and border styles
   for `.first-visit`, `.first-visit-steps` and `.start-strip`, using only
   existing colour and spacing variables. Heading order stays valid: the
   strip has no heading, the track uses one `h2` after the home `h1`.
7. **Docs and tests.** New `tests/test_site_first_visit.py`; this audit;
   `README.md` points here. No workflow, Render, env, secret, database or
   launch setting changed (`site.domain` and `contact.address` marked
   lines are untouched).

## Check lines

From this change:

- `PASS: 126 public pages checked, no banned words.`
- `PASS: 25 pages and 385 links checked, no problems.`
- `PASS: 32 pages, 13 form answers and 54 colour pairs checked, no problems.`
- `PASS Phone layout: 27 pages and 13 form answers checked, no horizontal scroll at 320px.`
- `PASS Access check: 32 routes and 106 cases checked, no private data leaks.`
- `Freshness: price ok; service name ok; promises ok; dated text fresh.`
- `PASS: content check ok` (`launch_check.py --allow-marked`; two marked
  lines open: site domain and contact address)
- Unit tests: `1640 passed, 20 skipped` locally; see the PR and main run
  for the same count.

`tests/test_site_first_visit.py` checks:

- the track has four steps with the exact labels "What this is", "Who it
  is for", "What you get" and "Price and how to start"; each step is one
  short sentence with no price, number, URL or email;
- the home page renders the track under the `h1` and before the cards,
  with an ordered list of four items and `id="start-here"`;
- the track labels appear in order in the HTML, no script or inline
  handler is present, and dropping a step makes the track check fail;
- every public page except home carries one identical "Start here" strip
  at the top of main, with exactly one normal link to `/#start-here`;
  home has no strip; every rendered public page state is checked, plus
  the 404 and leave pages;
- `19.77` appears once under `app/` (in `app/content.py`), the first-visit
  words contain no `$` or price number, every pricing page has one pricing
  block and one button label ("Request a scan"), and the track and strip
  have no button;
- public pages pass the public words check and show no repo link, internal
  word, chat name or tool name.

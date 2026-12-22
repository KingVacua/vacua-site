# Site visual pass (S36)

A real browser pass of every public page at three widths: 320, 768 and
1280 pixels. The site was opened with Playwright Chromium (or a local Chrome
or Chromium when the runner has one), and each view was saved as a full-page
screenshot under `build/visual/<width>/<route>.png`.

## What was checked

The route list comes from `app.main.PUBLIC_PAGES` (26 pages: `/`, `/universe`,
`/novel`, `/game`, `/workforce`, `/services`, `/services/sample`,
`/sample-report`, `/sample-work`, `/faq`, `/limits`, `/privacy`, `/contact`,
`/fix` and the 12 `/fix/` pages). Each page is checked at 320, 768 and 1280
pixels wide for:

- horizontal scroll;
- an element wider than the viewport or outside its edge;
- text that overlaps other text;
- a clipped or cut-off heading;
- an image with no alt text;
- a tap target under 44 by 44 pixels at 320 pixels wide;
- a visible headline, the one call to action where expected, and the $19.77
  price where expected.

The script prints one PASS or FAIL line per page per width and one summary
line. It starts the app on a free local port with a temporary SQLite file and
the log mail provider, then stops it and removes the temporary folder.

## Before

The first browser pass opened all 26 pages at all 3 widths (78 views) on the
site at `78775b6d`. The screenshots showed the shared layout rendering
correctly at 768 and 1280 pixels: one column, the headline, price block,
cards, forms, footer and `/fix/` pages all fit, with no overlap, no overflow
and no clipped heading.

At 320 pixels the screenshots showed the small tap areas of inline links.
The check reported 11 to 13 tap targets under 44 pixels on every page:

- the header site name was about 134 by 27 pixels;
- header links such as "Universe" and "Services" were about 26 pixels tall,
  and "Game" was 48 by 26 pixels;
- footer links such as "FAQ" were about 32 by 19 pixels;
- inline content links such as "Read the FAQ" and "See a sample report" were
  about 19 to 20 pixels tall.

No page had horizontal scroll at any width. No element was wider than the
viewport. No heading was clipped or cut off. No image had missing alt text.
No text overlapped another element. Every page showed its headline, the 6
price pages and the 12 `/fix/` pages showed the "Request a scan" call to
action, and the 6 price pages showed "$19.77 a month for each repository".

The heading check was also tightened after the first draft: a heading's glyph
box can spill a few pixels below its line box when `overflow` is visible, and
that is not clipped. The check now fails only when a heading is cut by
`overflow: hidden` or `clip`, by a clipping ancestor, or by a viewport edge.

## After

### Fixes

- One CSS rule in the mobile block (`@media (max-width: 480px)`) gives
  `.site-name`, header nav links, footer links and main links a 44 by 44
  pixel minimum tap area with flex centring. The stylesheet is 9,311 bytes
  raw and 2,209 bytes gzip, inside the 9,500 / 2,400 budget.
- The header nav gap at 320 pixels now uses the smaller space step, so the
  same links wrap in two lines instead of three.
- The footer link row keeps its single top margin at 320 pixels, so the
  larger tap areas do not add extra vertical gaps.
- `scripts/visual_check.py` adds the browser pass and screenshots; it makes
  no site change, adds no asset and adds no JavaScript.
- `requirements-dev.txt` adds `playwright>=1.40,<2` as a test-only package.
  The script uses the bundled Playwright Chromium when installed, otherwise
  a local Chrome or Chromium such as the one on GitHub Ubuntu runners.
- The site test workflow (`ci.yml` Unit tests job) now runs
  `python scripts/visual_check.py` after the phone layout check.

### After screenshots and results

Every one of the 26 pages passes at all 3 widths (78 views):

```
PASS visual check: 26 pages at 3 widths (78 views), screenshots in build/visual.
```

At 320 pixels the links now report at least 44 by 44 pixels, the header wraps
in two lines, and the footer links keep one clean row. The 768 and 1280
pixel views are unchanged. All 78 screenshots are saved under
`build/visual/320/`, `build/visual/768/` and `build/visual/1280/`; the
`build/` folder is ignored by git.

## Break test

`tests/test_visual_check.py::test_break_wide_block_fails_overflow_then_removing_it_passes`
copies the repo to a temporary folder, adds a wide block to the home page copy
(`<div class="break-block">Wide break</div>`) and a matching
`.break-block{width:2000px}` rule to the copied stylesheet. It then runs
`scripts/visual_check.py` in the copy and requires a FAIL line for `/ at
320px` with "horizontal scroll" and "element wider than viewport", then
removes the block and rule and requires the same run to pass.

The other tests in that file run the real check on the clean tree (78 PASS
lines, summary line and screenshots at all three widths) and check that an
unknown flag prints one plain `Error:` line.

## Run it again

From the repo root:

```sh
python scripts/visual_check.py
```

Screenshots are written to `build/visual/320/`, `build/visual/768/` and
`build/visual/1280/`. The check exits 0 and prints one summary line when
every view passes, and exits 1 with one FAIL line per failing view when any
check fails.

# Public page accessibility audit

Date: 2026-12-19.

## What failed

The first run of the stronger checks reported 25 findings on the current site:

- The signup form had no visible hint tied to its fields by `aria-describedby`.
- The signup form had no live message area inside the form for result changes.
- Each signup error line had no `id`, and no field was tied to it by
  `aria-describedby`.
- The stylesheet had no light colour theme.
- The stylesheet had no reduced-motion rule.
- No public page failed the one-`h1` or ordered-heading check.
- No field failed the label check.
- No public page lost its `lang` value, title, skip link or landmarks.
- No dark colour pair failed contrast. The dark colours were kept as they were.

## What changed

- `app/templates/index.html` gives each signup field a visible label and a
  visible hint. Both fields use `aria-describedby` for their hints. The error
  line has `id="signup-error"`, the email field points at it, and the
  bad-email state sets `aria-invalid="true"`. The signup form has a
  `role="status"` message area with `aria-live="polite"` and
  `aria-atomic="true"`.
- `app/content.py` adds the two short signup hint lines. Existing public
  wording did not change.
- `app/static/style.css` adds a light colour scheme under
  `@media (prefers-color-scheme: light)`, keeps the existing dark values,
  styles the hints and message area, and adds a
  `@media (prefers-reduced-motion: reduce)` rule that turns off motion for all
  elements. The existing focus rings and skip link rules were kept.
- `scripts/a11y_check.py` now checks titles, valid `lang` values, all four real
  landmarks (`header`, `nav`, `main`, `footer`), visible signup labels, hints,
  linked errors and live message areas, meaningful link text, negative
  `tabindex` on keyboard controls, light and dark contrast pairs, skip-link
  focus visibility, focus rings for every control, and the reduced-motion rule.
- Tests for the new checks live in `tests/test_a11y_check.py`,
  `tests/test_accessibility.py` and `tests/test_look.py`. They run in the
  existing `site tests` job through the existing `a11y_check` step and test
  steps.
- `docs/ACCESSIBILITY.md` and `docs/LOOK.md` describe the new rules and light
  values.

## Measured contrast

Values use the WCAG 2 relative luminance formula. Body text needs at least
4.5 to 1. Large text needs at least 3 to 1.

Dark scheme:

| Text | Background | Ratio |
| --- | --- | ---: |
| `#f2efe6` (`--text`) | `#0c0d10` (`--ground`) | 16.9:1 |
| `#9aa0ad` (`--muted`) | `#0c0d10` (`--ground`) | 7.4:1 |
| `#e8563f` (`--accent`) | `#0c0d10` (`--ground`) | 5.4:1 |
| `#0c0d10` (`--ground`) | `#e8563f` (`--accent`) | 5.4:1 |
| `#0c0d10` (`--ground`) | `#f2efe6` (`--text`) | 16.9:1 |

Light scheme:

| Text | Background | Ratio |
| --- | --- | ---: |
| `#15171c` (`--text`) | `#f7f4ec` (`--ground`) | 16.3:1 |
| `#4a4f5c` (`--muted`) | `#f7f4ec` (`--ground`) | 7.5:1 |
| `#a32612` (`--accent`) | `#f7f4ec` (`--ground`) | 6.7:1 |
| `#f7f4ec` (`--ground`) | `#a32612` (`--accent`) | 6.7:1 |
| `#f7f4ec` (`--ground`) | `#15171c` (`--text`) | 16.3:1 |

`--line` is used only for borders and dividers. Meaning is never carried by
colour alone: errors use plain words plus a live alert, result areas use plain
words plus a live status, and focus uses a visible outline.

## Checks run

- `python scripts/a11y_check.py` checks rendered public page states, form
  answers, owner page states and stylesheet pairs in both schemes.
- `python -m pytest tests/test_a11y_check.py -v` holds the break cases for
  missing headings, labels, skip links, landmarks, language, titles, hints,
  linked errors, live areas, light and dark contrast, focus rules and reduced
  motion.
- `python -m pytest tests/test_accessibility.py -v` checks every rendered
  public page state.
- `python -m pytest tests/test_look.py -v` checks the colour values in both
  schemes and the look document.

## Rule for the next page

Use a real `header`, `nav`, `main` and `footer`, one `h1` with ordered headings
below it, one descriptive title, a correct `lang`, and the shared skip link.
Give every form field a visible label and a hint, tie any error to its field,
add a live message area, use only the `:root` colour values in both schemes,
keep a visible focus ring, and honour `prefers-reduced-motion: reduce`.

# Accessibility check

This check makes sure every public page can be used with a keyboard and a
screen reader. It runs in CI on every push and pull request.

## What is checked

The script renders every public page and form answer, then checks:

1. `<html>` has a `lang` attribute with a valid language tag.
2. Every `<img>` has an `alt` attribute. A decorative image may use
   `alt=""` together with `role="presentation"` or `aria-hidden="true"`.
3. Every form input, select and textarea has a label. The label can be a
   `<label for="...">`, a wrapping `<label>`, an `aria-label`, an
   `aria-labelledby`, or a `placeholder` that names the field.
4. Headings use one `<h1>` per page and do not skip a level, for example
   from `<h1>` straight to `<h3>`.
5. Every link has readable text, from its own text, an `aria-label`, or an
   image alt inside it.

Each page line names the page, how many checks ran, and what failed.

## Why

Keyboard and screen reader users need the language of the page, image
descriptions, field names, a clear heading outline, and link names. A
missing one of these turns a page into a dead end for those users.

## How to fix a failure

- No `lang`: add `lang="en"` to the `<html>` tag in `app/templates/base.html`.
- Image with no alt: add `alt="..."` to the `<img>`. Use `alt=""` only for
  decoration and mark it with `role="presentation"`.
- Field with no label: add a visible `<label for="field-id">` or an
  `aria-label` on the control.
- More than one `<h1>` or a skipped level: keep one `<h1>` per page and move
  the next section to the next level.
- Link with no text: add text to the link or an `aria-label`.

Run the check locally with:

    python scripts/a11y_check.py

The command prints one plain line per page and exits non-zero on a failure.

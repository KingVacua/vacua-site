# Accessibility and speed

This site is built to work with a keyboard, a screen reader and a slow phone.

## What to expect

Every page has a skip link to the main content, one main heading and one main
landmark. Element ids are unique, and every label points to a real field id.
Every image has alt text. Every field has a label tied to it, either by id, a
wrapping label or `aria-labelledby`. Every link and button has a name that makes
sense when read alone. Errors show in plain words at the top of the form or
beside the field. Status messages and the owner page use live regions, so a
screen reader announces them when they change. Keyboard focus is always
visible. Text, links, buttons and error lines meet the WCAG AA colour contrast
ratio for their text size.

Run `python scripts/a11y_check.py` to check every public page state, form
answer, owner page state and stylesheet colour pair. The command prints one
plain line per problem and exits non-zero on a problem. The check runs next to
the public words and link checks in CI, and its break cases live in
`tests/test_a11y_check.py`.

## What was checked

- Every link, button and field has a visible focus ring. No rule removes an outline.
- The skip link is the first tab stop on every page. Each page has one `main` landmark, one `header` landmark and one `footer` landmark.
- Every form field has a label tied to its field.
- Error and result areas have a role and a live setting, so a screen reader can announce them.
- Every page sets its language. Every heading starts at level one and does not skip a level. Lists use real list markup.
- All body copy is at least 16 pixels. No text sits inside an image.
- Links say where they go when read alone.
- The first screen asks for one stylesheet and no other file. The canon panel image is the only image, has a fixed size, and loads only when it comes into view.
- Static files get a long cache header. Public information pages get a short cache header. Pages with forms, owner pages, token responses and form responses are never stored. All come from `app/security.py`.

## What a keyboard user can do

1. Press Tab from the browser address bar. The skip link is the first stop.
2. Press Enter on the skip link. Focus moves past the header to the main content.
3. Press Tab to move through every link, button and form field. The focus ring shows where you are.
4. Use Enter or Space to open a link or press a button. No action needs a mouse.
5. Read the error line or result line after a form action. A screen reader announces it because the area has a role and a live setting.

## Where to change the focus style

Open `app/static/style.css`.

- The focus ring is in the rule for `a:focus-visible`, `button:focus-visible`, `input:focus-visible`, `select:focus-visible` and `textarea:focus-visible`, with matching `:focus` selectors as a fallback.
- Change the outline colour by editing `--accent` in `:root`.
- Change the ring thickness or space with `outline` and `outline-offset` in that focus rule.
- The skip link position is in `.skip:focus`.

Do not add `outline: none` or `outline: 0`.

## Where to change the cache and asset rules

- Cache headers: `app/security.py`, in `STATIC_CACHE_CONTROL`, `PAGE_CACHE_CONTROL` and `NO_STORE_PATHS`.
- Shared page frame and stylesheet link: `app/templates/base.html`.
- Canon panel image size and lazy load: `app/templates/index.html`, on the canon `<img>` tag.
- Text size and focus styles: `app/static/style.css`.

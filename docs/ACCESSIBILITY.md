# Accessibility and speed

This site is built to work with a keyboard, a screen reader and a slow phone.

## What to expect

Every public page has a skip link to the main content, one heading level one
with ordered headings below it, and real `header`, `nav`, `main` and `footer`
landmarks. The skip link is the first tab stop and moves into view on focus.
Element ids are unique, and every label points to a real field id. Every image
has alt text. Every form field has a visible label tied to it, either by id, a
wrapping label or `aria-labelledby`. The signup form adds a visible hint to
each field, ties its error line to the field, and has a live message area for
result changes. Every link and button has a name that makes sense when read
alone. Errors show in plain words at the top of the form or beside the field.
Status messages and the owner page use live regions, so a screen reader
announces them when they change. Keyboard focus is always visible. Text, links,
buttons and error lines meet the WCAG AA colour contrast ratio in light and
dark colour schemes. Motion is reduced when the browser asks for less motion.
Each page has a correct `lang` value and a title that says what the page is.

Run `python scripts/a11y_check.py` to check every public page state, form
answer, owner page state and stylesheet colour pair. The command prints one
plain line per problem and exits non-zero on a problem. The check runs next to
the public words and link checks in CI, and its break cases live in
`tests/test_a11y_check.py`.

## What was checked

- Every link, button and field has a visible focus ring. No rule removes an outline. No control has a positive or negative `tabindex`, so the natural tab order is kept and there is no keyboard trap.
- The skip link is the first tab stop on every page. Each public page has one `header` landmark, one `nav` landmark, one `main` landmark and one `footer` landmark.
- Every form field has a visible label tied to its field. The signup form has a hint for each field, an error line tied to its field, and a `role="status"` message area with `aria-live="polite"`.
- Error and result areas have a role and a live setting, so a screen reader can announce them. The bad-email state also sets `aria-invalid="true"` on the email field.
- Every page sets its language and a descriptive title. Every heading starts at level one and does not skip a level. Lists use real list markup.
- All body copy is at least 16 pixels. No text sits inside an image. Text and colour meet WCAG AA contrast in dark and light colour schemes, and no meaning is carried by colour alone.
- The stylesheet honours `prefers-reduced-motion: reduce`.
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

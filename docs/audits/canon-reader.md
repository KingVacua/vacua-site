# Canon reader audit

Date: 2026-12-19.

## Scope

`app/canon.py` reads the approved canon data in the canon folder
(`app/data/`). It supports the existing panel copy shape and the Canon
shared-source shape: JSON or Markdown with the `VACUA-CANON-SOURCE` marker,
version 1 and validated records. No story, name or canon text changed. Public
pages are unchanged. No new setting was added, so `docs/OPERATIONS.md` needs no
change. No workflow changed.

## Refusals

Each refusal hides the panel, returns `None`, and logs one plain line:
`canon panel hidden: <safe file name>: <fixed reason>` for the panel, or
`canon source hidden: <safe file name>: <fixed reason>` for `read_source()`.
The line never contains file contents or an absolute path. The public page
still loads without the panel.

| Refusal | Why |
| --- | --- |
| File is missing, not a regular file, not readable, empty or whitespace only | Nothing safe to show; a missing or empty source must not look like settled canon. |
| File is over 1 MiB, or an old panel copy is over 64 KiB | The whole read stops at the cap (`MAX_SOURCE_BYTES + 1` bytes), so a large or growing file cannot exhaust memory or the page render. |
| File is not valid UTF-8, starts with a byte order mark, has a lone carriage return or mixed line endings | Decoding and line handling must be one fixed rule; a BOM can hide the first marker or field. |
| Path is outside the canon folder, the path resolves outside it, or a symlink points outside it; any symlink, broken or looping symlink is refused | The site must not read another repo, the filesystem or a file swapped in from outside the canon folder. |
| File is not valid JSON or Markdown front matter, has the wrong type/shape, duplicate fields, an unknown field, a missing or invalid marker, a bad version, missing or too many sections, an invalid id, a duplicate id, a blank or overlong title, a missing or invalid status, a missing/overlong `owner_note`, a `LOCKED` section with no `owner_note`, or an overlong body | The source must match the Canon contract before any part of it can reach a page. |
| A source has no `LOCKED` section, or an old panel copy carries `status: OPEN`, `status: PATCH` or a `patch` field | Only a `LOCKED` section with a non-empty `owner_note` is settled canon. An `OPEN` note or a patch is not settled canon and is never shown. |
| Text contains NUL, a control or invisible character (including a lone surrogate), a newline in a one-line field, or a line longer than 4096 characters | Hostile text must not crash a render, hide markup, carry invisible instructions or create an unbounded line. The reason line is fixed and echoes nothing from the file. |

## Write guard and determinism

- `app/canon.py` has no write path. It opens the source only in `"rb"` mode.
  A guard test parses the module and fails if any write method or non-read
  `open()` call is added. A runtime test reads a `LOCKED` source, renders the
  page and verifies the source bytes are unchanged.
- The same source gives the same panel and page bytes on every read: output
  keys have a fixed order, shared-source sections are sorted by id before one
  `LOCKED` section is chosen for the panel, and the page render test compares
  two reads byte for byte.

## Tests

New tests are in `tests/test_canon_reader_hardening.py`. They run in the
existing `pytest` step in the existing `site tests` job, with no workflow
change. They were written first and failed on the old reader: 32 failed. After
the fix they pass: 32 passed.

They cover every refusal above, the `LOCKED` write guard, the outside path, the
outside symlink, hostile text on a rendered page, and the two-read
determinism check. Existing canon tests were updated to point at their
temporary canon folder without weakening any check.

Local checks run:

- `python -m pytest tests/test_canon_reader_hardening.py -q` — 32 passed.
- `python scripts/site_check.py` — all 11 checks passed.

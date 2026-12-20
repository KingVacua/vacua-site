# Canon reader hardening audit

Date: 2026-12-19.

Adversarial audit of the canon reader in `app/canon.py` and its tests in
`tests/test_canon_reader_hardening.py`. The reader handles the approved canon
data in the canon folder (`app/data/`). Public page wording, story facts, names,
canon text, workflows, secrets and Render settings did not change. The site
was not deployed.

## What it accepts

- The existing panel copy JSON shape: `character`, `action`, `source` with
  `repo`, `file` and `commit`, and optional `image`, `image_alt` and `caption`.
- The Canon shared-source shape: JSON or Markdown with the
  `VACUA-CANON-SOURCE` marker, version 1, and section records with `id`,
  `title`, `status`, `owner_note` and `body` (JSON) or the matching front
  matter, section marker, title line and `owner_note` line (Markdown).
- Only a `LOCKED` section with a non-empty `owner_note` is settled canon for
  the panel. `read_source()` reports every validated record with its status;
  `panel()` never shows an `OPEN` note or a patch as settled canon.

## What it rejects

Each refusal hides the panel, returns `None`, and logs one plain line:
`canon panel hidden: <safe file name>: <fixed reason>` for the panel or
`canon source hidden: <safe file name>: <fixed reason>` for `read_source()`.
The line never contains file contents or an absolute path. The public page
still loads without the panel.

| Refusal | Why | Test |
| --- | --- | --- |
| File is missing, not a regular file, not readable, empty or whitespace only | Nothing safe to show; a missing or empty source must not look like settled canon. | `test_strict_read_refuses_bad_source_file_plainly` |
| File is over 1 MiB, or an old panel copy is over 64 KiB | The whole read stops at the cap (`MAX_SOURCE_BYTES + 1` bytes), so a large or growing file cannot exhaust memory or the page render. | `test_over_one_mib_source_is_refused_without_reading_or_echoing`; `test_whole_read_stops_at_size_cap`; `test_bad_canon_files_hide_panel_with_one_plain_line` |
| File is not valid UTF-8, starts with a byte order mark, has a lone carriage return or mixed line endings | Decoding and line handling must follow one rule; a BOM can hide the first marker or field. | `test_strict_read_refuses_bad_source_file_plainly` |
| Path is outside the canon folder, the path resolves outside it, a symlink points outside it, or any symlink is broken or loops | The site must not read another repo, the filesystem or a file swapped in from outside the canon folder. Any symlink is refused, including one inside the folder, to match the existing rule. | `test_path_outside_canon_folder_is_refused`; `test_symlink_pointing_outside_canon_folder_is_refused`; `test_canon_panel_symlink_to_outside_file_is_hidden` |
| File is not valid JSON or Markdown front matter, has the wrong type or shape, duplicate fields, an unknown field, a missing or invalid marker, a bad version, missing or too many sections, an invalid id, a duplicate id, a blank or overlong title, a missing or invalid status, a missing or overlong `owner_note`, a `LOCKED` section with no `owner_note`, or an overlong body | The source must match the Canon contract before any part of it can reach a page. | `test_shared_source_shape_and_status_are_checked`; `test_bad_canon_values_hide_panel_with_one_plain_line` |
| A source has no `LOCKED` section, or an old panel copy carries `status: OPEN`, `status: PATCH` or a `patch` field | Only a `LOCKED` section with a non-empty `owner_note` is settled canon. An `OPEN` note or a patch is not settled canon and is never shown. | `test_only_locked_sections_are_settled_and_open_patch_is_not_shown`; `test_open_only_source_is_not_treated_as_settled`; `test_patch_and_open_markers_in_panel_copy_are_refused` |
| Text contains NUL, a control or invisible character (including a lone surrogate), a newline in a one-line field, or a line longer than 4096 characters | Hostile text must not crash a render, hide markup, carry invisible instructions or create an unbounded line. The reason line is fixed and echoes nothing from the file. | `test_hostile_panel_text_is_refused_plainly_and_never_crashes_page`; `test_hostile_shared_source_text_is_refused_and_never_crashes_page` |

The log lines are checked to contain the safe base file name and problem, and
not the temporary absolute path, the file contents or a traceback.

## Limits

- Whole-source read cap: 1,048,576 bytes (`MAX_SOURCE_BYTES`); the reader reads
  at most cap + 1 bytes to detect an oversized file.
- Existing panel copy cap: 65,536 bytes (`MAX_PANEL_BYTES`).
- Shared-source limits: 1,000 sections, 200-character title, 200-character
  `owner_note`, 100,000-character body, 4,096-character line, 64-character id.
- Existing panel field limits: 120-character character, 500-character action,
  300-character optional text, 200-character source field or image path.
- Blocked text categories: `Cc`, `Cf`, `Cs`, `Co`, `Cn`, `Zl`, `Zp`; a newline
  is allowed only in a shared-source body.
- No setting was added, so `docs/OPERATIONS.md` needs no setting line. No docs
  index file exists in this repo; the audit sits at
  `docs/audits/canon-reader.md` with the other audit files.

## Write guard and determinism

- `app/canon.py` has no write path. It opens the source only in `"rb"` mode.
  A guard test parses the module and fails if any write method or non-read
  `open()` call is added. A runtime test reads a `LOCKED` source, renders the
  page and verifies the source bytes are unchanged.
- The same source gives the same panel and page bytes on every read: output
  keys have a fixed order, shared-source `LOCKED` sections are sorted by id
  before one is chosen for the panel, and the page render test compares two
  reads byte for byte.

## How it was tested

New tests are in `tests/test_canon_reader_hardening.py`. They run in the
existing `pytest` step in the existing `site tests` job, with no workflow
change. They were written first and failed on the old reader: 32 failed. After
the fix they pass: 32 passed.

They cover every refusal above, the `LOCKED` write guard, the outside path, the
outside symlink, hostile text on a rendered page, and the two-read determinism
check. Existing canon tests were updated to point at their temporary canon
folder without weakening any check.

Local checks run:

- `python -m pytest tests/test_canon_reader_hardening.py -q` — 32 passed.
- `python scripts/site_check.py` — all 11 checks passed.
- `hooks/pre-push-audit.sh --check` — 5 passed, 0 warnings.

## Risk left

- A shared-source panel shows one `LOCKED` section chosen by sorted id. If a
  future source has more than one `LOCKED` section and the page should show a
  specific one, add an explicit panel selector in the source contract rather
  than changing the default choice in silence.
- An old panel copy has no status field; it is treated as approved copy when
  its `source.commit` and required fields are valid. Moving the panel to the
  shared-source shape removes that legacy exception.
- The reader reads a local copy in `app/data/`; it does not fetch from the
  Canon repo. Copying an approved source into the folder is a manual step, so
  the site stays up when the source is missing or bad.
- Only a symlink-free path inside the canon folder is accepted. If a future
  deployment needs a symlinked canon mount, resolve the mount at deploy time,
  not by relaxing the reader.

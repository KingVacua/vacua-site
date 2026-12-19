# Canon panel data

`canon_panel.json` is a **copy** of one file from
[KingVacua/VacuaInterval-Canon](https://github.com/KingVacua/VacuaInterval-Canon).
Story facts live there. Do not write a fact here that is not in that repo.

The panel on the page shows only when this file exists and is complete. When
the file is missing or a field is empty, the panel does not show and the page
still loads.

`app/canon.py` also reads the Canon shared-source shape (JSON or Markdown with
the `VACUA-CANON-SOURCE` marker) from this canon folder. Only a `LOCKED`
section with an `owner_note` is settled canon for the panel; `OPEN` notes and
patches are never shown. Reads are strict and bounded; see
`docs/audits/canon-reader.md`.

## Shape

```json
{
  "source": {
    "repo": "KingVacua/VacuaInterval-Canon",
    "file": "characters/CHR-001-name.md",
    "commit": "40-character commit SHA the copy came from"
  },
  "character": "Name, as the canon file writes it",
  "action": "One sentence, taken from the canon file",
  "image": "/static/canon/name.png",
  "image_alt": "What the picture shows",
  "caption": "Optional line"
}
```

- `character` and `action` are required.
- `source.file` and `source.commit` are required, so a reader can check the
  copy against the canon.
- `image` is optional. Leave it empty and the page shows an empty image slot.

## How to add it

The Canon repo has no character files yet, so this repo ships no
`canon_panel.json`. When a character file is approved there:

1. Read the approved file in the Canon repo. Note its path and the commit SHA.
2. Copy one character name and one action sentence. Do not add a fact.
3. Save them here as `canon_panel.json` with the `source` block above.
4. Commit, deploy, and check the page.

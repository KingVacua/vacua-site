# Name cleanup audit

All user-facing "RiftWardens"/"Rift Wardens" references were renamed to
"Unacceptable Online" in `KingVacua/vacua-site` (see PR for this branch).
GitHub repository identifiers and URLs that still point at
`KingVacua/VacuaInterval-RiftWardens` keep their name, because that
repository keeps its name. Historical audit reports are left as written.

## vacua-site (this repo)

- `scripts/public_words_check.py:56` — internal allow list entry for the
  `VacuaInterval-RiftWardens` repository identifier. Kept (not user-facing).
- Guard added: `scripts/name_check.py`, wired into `scripts/site_check.py`,
  tests in `tests/test_name_check.py` (includes one break test).

## Other repos (searched via GitHub API; not edited)

Most visible first.

| Repo | File | Line | User-facing? | Notes |
|---|---|---|---|---|
| KingVacua/VacuaInterval-RiftWardens | game/chapters/PLAYTEST.md | 83, 86 | Yes (playtest doc) | Save path and folder keep `RiftWardens` for backward compat with existing saves. No change needed. |
| KingVacua/VacuaInterval-RiftWardens | game/project.godot | 6, 9 | No (engine config) | `config/name` is already "Unacceptable Online"; save dir keeps `RiftWardens` so existing saves load. Identifier, keep. |
| KingVacua/VacuaInterval-Canon | CANON-CHANGELOG.md | 14 | Yes (changelog) | Documents the rename; historical record. Keep as written. |
| KingVacua/VacuaInterval-Canon | docs/audits/canon-source-adversarial.md | 80, 82 | No (audit doc) | Repo id in reader-refusal list. Keep. |
| KingVacua/VacuaInterval | plans/knowledge/ci-causes.md | 99 | No (internal plan) | Test-class rename story. Keep. |
| KingVacua/pre-push-audit | many reports/tracking files | various | No (internal) | Internal tracking only; not user-facing. |

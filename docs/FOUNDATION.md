# System foundation

This is the map under every part of VacuaInterval. It gives each layer one
source of truth, one guide and one proof. It also states the limits that must
not drift as the site, game and world grow.

Run the foundation check:

```sh
python scripts/foundation_check.py
```

It reads the live project files, not a copy. It checks the layers in the table
below, the public route contract, the game budget caps, the cash and game
currency boundary, security settings, theme tokens, pinned workflows and this
guide. It prints one plain line and exits non-zero on the first problem.
`python scripts/site_check.py` runs it as the first step before the other
checks.

## Layers and single sources

| Key | Layer | One source | Guide | Proof | Rule |
| --- | --- | --- | --- | --- | --- |
| `content` | Public words | `app/content.py` | `docs/CONTENT.md` | `scripts/public_words_check.py` | Every public word comes from one content map. |
| `design` | Look and theme | `app/static/css/tokens.css` | `docs/LOOK.md` | `tests/test_theme_tokens.py` | Colours, space, type and radius use named tokens only. |
| `site` | Pages and routes | `app/_main_base.py` | `README.md` | `tests/test_site.py` | One shared layout and one page route list serve the public site. |
| `game` | Game runtime | `game/project.godot` | `docs/GAME.md` | `scripts/godot_check.py` | The Godot project stays inside its pinned toolchain and budget. |
| `world` | World and economy | `game/scripts/world_state.gd` | `docs/WORLD.md` | `game/tests/test_runner.gd` | Cash and game currency stay in separate loops. |
| `safety` | Safety and settings | `app/security.py` | `docs/SECURITY.md` | `tests/test_security.py` | Headers, limits and settings protect every response and safe start. |
| `foundation` | Foundation contract | `app/foundation.py` | `docs/FOUNDATION.md` | `scripts/foundation_check.py` | This map and its check keep every layer aligned. |

The machine-readable copy of this table and the required file list live in
`app/foundation.py`. Change both together when you add a layer. The check fails
if a layer path is missing or if this guide stops mapping it.

## Public surface

| Path | State | Owner |
| --- | --- | --- |
| `/`, `/universe`, `/novel`, `/game` | Under construction pages | `app/content.py` and page templates |
| `/game/play` | Permanent redirect to `/game/play/` | `app/game_web.py` |
| `/game/play/` | Browser loading page until a complete export exists, then the game | `app/game_web.py` and `app/game_web/` build slot |
| Service pages | Live and separate from the game | `app/_main_base.py`, `app/content.py` |

The public game export needs all four files in `game_web.REQUIRED_FILES`. A
partial export is never served. `/game` stays under construction.

## Rules that keep the system strong

1. **One source per layer.** Change the shared source, not a copy. A new public
   word goes in `app/content.py`. A new theme value goes in `tokens.css`.
2. **One route list.** Public pages live in `PAGE_ROUTES` in
   `app/_main_base.py`. The game routes live in `app/game_web.py`. Do not copy
   either list into a second place.
3. **Game progress is generated and guarded.** The world scene is built from
   `game/tools/build_world_scene.gd`. Rebuild `game/scenes/world.tscn` after a
   builder change. Runtime motion and the day/night cycle live in
   `game/scripts/world.gd`. Economy rules live in `game/scripts/world_state.gd`.
4. **Budgets only get stricter inside a feature.** The caps in `app/foundation.py`
   may not be raised without an owner decision. Keep the game inside the one
   directional light, one shadow caster and the web size limits.
5. **Cash and game currency never cross.** Cash cannot fund a game item, buy
   area access or unlock play progress. Game currency cannot become cash. See
   `docs/WORLD.md` for the full rules.
6. **Checks are part of the product.** Never weaken, skip or remove a check to
   make a change pass. Add a test when a new rule matters.
7. **Actions are pinned.** Every GitHub Action in `.github/workflows/` uses a
   full 40-character commit hash. No workflow uses `write-all`.
8. **Secrets stay out.** Settings values never appear in content, templates,
   logs, commits, docs or chat. `.env` and build output stay ignored.

## Add or change a layer safely

1. Edit the one shared source for that layer.
2. Update its guide when behaviour, limits or public state changes.
3. Run `python scripts/foundation_check.py` and then
   `python scripts/site_check.py` before opening a pull request.
4. For a new layer, add one `Pillar` to `app/foundation.py`, add its required
   paths, add one row to the table above and add a focused test in
   `tests/test_foundation.py`.
5. For a game change, also run `python3 scripts/godot_check.py --godot-bin
   /path/to/Godot_v4.5.1-stable_linux.x86_64 --require-godot`.

This keeps the foundation small, usable and flexible: one place to see how the
system fits together, one command to prove it still does, and one clear path to
add the next part.

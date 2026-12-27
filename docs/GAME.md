# Godot 3D game: First Light

This note covers the first 3D slice of the VacuaInterval world, the tools that
build and check it, and the web slot that will serve it. It is an internal
working note. The public `/game` page stays under construction and the game is
not live to the public.

## Where it lives

- `game/` — the Godot 4.5.1 project. Renderer: `gl_compatibility` (the web
  renderer). Frame cap: 60 FPS.
- `game/scenes/world.tscn` — the generated world scene. `game/tools/build_world_scene.gd`
  builds it from code; regenerate it with the command below after geometry
  changes.
- `game/scenes/main.tscn` — main scene. It wires the world, player, HUD,
  character menu and quality governor.
- `game/config/toolchain.json` — pinned Godot version, download URL and
  SHA256.
- `game/config/performance_budget.json` — static and web export limits.
- `app/game_web/` — ignored build output slot for the Godot web export. Only
  `app/game_web/README.md` is committed.
- `app/game_web.py` — serves a complete export at `/game/play/` and returns
  the normal 404 page when no complete export is present.

## First slice

"VacuaInterval - First Light" is a local single-player 3D prototype:

- Character selection opens at game start with one character slot. There is
  no real login yet; when login is added, call `CharacterMenu.open_for_state()`
  after login succeeds. A new save opens the creator. A save with a character
  opens its saved slot and offers Enter World or Change Appearance. A second
  character cannot be created while the one slot is in use.
- Character generation uses six presets and bounded option lists, not sliders.
  Head options cover eyes, eye color, brows, mouth, cheeks, jaw line, head
  width and head height. Body options cover sex, torso build/shape, leg length
  and shape, and arm width and shape. Style options cover skin tone, hair style
  and hair color. A live 3D preview shows the chosen look. The rules live in
  `CharacterProfile` (`game/scripts/character_profile.gd`).
- All body choices stay inside natural human ranges. Combat growth adds only
  muscle width (arms, chest, shoulders and legs) and never changes the face,
  height or limb length. Men reach their growth cap at 300 combat hours. Women
  reach the same hour cap at about half the growth: no waist or hip width and
  smaller shoulder, chest, arm and leg growth. Growth stops at the cap. The
  game state keeps combat seconds and derives the look, so a save cannot grant
  extra growth beyond the cap. `GameState.record_combat_hours()` is ready for
  the combat system; no combat action exists in this slice yet.
- Arrival Plaza with a beacon, lanterns, a colonnade and three signal pylons.
- Lumen Bazaar sits east of Arrival Plaza and Starfall Grove sits west. Both are
  open, walkable districts reached through marked entry arches, and each has its
  own HUD area name. Lumen Bazaar has four canvas stalls, a fountain, benches,
  crates and lanterns built as merged low-poly models. Starfall Grove has seven
  glowing star trees, a pond with a bridge, four stone pillars, a ringed
  observatory platform and an armillary model.
- A repeating 100-second day and night cycle: 50 seconds of day, 6 seconds of
  dusk, 38 seconds of night and 6 seconds of dawn. One directional light orbits
  as the sun by day and as cool moonlight at night, while sky, ambient and fog
  colours blend through dusk and dawn.
- Waking a pylon earns 10 Sparks (`Dawn`, `Noon`, `Dusk`). Waking all three
  swings the north gate to Glass Gardens open and earns 25 Sparks more.
- Three operable doors stay in the one world scene and never open a loading
  screen. The north gate has two hinged leaves; after the pylons wake it, the
  player can open or close it again. Dawn House and Dusk House sit on the east
  and west sides of Arrival Plaza. Each has a hinged front door into a real
  room you can walk into. Press E or Interact near a door to open or close it.
  A closed door waits to re-enable its collider while the player stands in the
  doorway. Door state saves with the game, and each door lamp brightens at
  night with the day and night cycle.
- Movement has idle, active and winded states. Idle shows a gentle breathing and arm sway; active movement swings the legs and arms with a step bob and a small lean that follow speed and load. Hold Shift while moving to run. Moving spends stamina, standing still recovers it, and empty stamina drops the character to a slow winded walk until some stamina returns. `CharacterMovement` (`game/scripts/character_movement.gd`) estimates body weight from the character's resolved body measures, adds the listed weight of equipped gear, and uses both to set effort, stamina drain, speed and rest recovery. Heavier builds and gear raise effort and slow the character; the HUD shows state, stamina, effort and load (body plus gear). Stamina is live session state and starts full on load.
- Lumen Tailor sells one cosmetic, the Gilded Halo, for 20 Sparks. The same
  kiosk equips or removes it after purchase.
- Keyboard and mouse controls, touch joystick and touch look, an Interact
  button and a Help panel. `H` opens help. Hold `Shift` while moving to run.
- Solid walls, outer limits, scenery and residents block movement. Only the
  three signal pylons, two residents, the gate, the two house doors and Lumen
  Tailor can be interacted with.
- Automatic local save at `user://save.json` (the browser build stores it in
  the browser's local storage for its origin). Progress changes save at once.
  The last character position, facing, camera angle, area, play time and save
  sequence autosave every 3 seconds while moving and at once on focus loss,
  pause, tab hide and close. Each save is checksummed and written through a
  temp file, with the previous good save kept as `save.json.bak`. Loading picks
  the newest intact save, falls back to the backup or temp file if the main
  file is damaged, and repairs the main file. Saved Sparks, items and unlocked
  areas are checked against earned progress, and a save cannot place the
  character behind a locked gate. The one character's look and combat seconds
  also save and are checked on load; older saves without character data keep
  the default existing character.

Sparks are game currency only. They are earned by play, cannot be bought and
have no cash value. One cosmetic price lives in `WorldState.ITEMS`. There are
no accounts, online play, chat, moderation tools, cash purchases, payment
provider or cash refunds in this slice. See `docs/WORLD.md` for the rules.

## Run it and check it

Install Godot 4.5.1 (the Linux editor binary is enough for headless checks) and
set `GODOT_BIN`, or pass `--godot-bin`.

```sh
# Import project classes and assets once (also done by godot_check.py)
godot --headless --path game --import

# Run the game scene in a window (desktop)
godot --path game res://scenes/main.tscn

# Run the headless test suite
godot --headless --path game res://tests/test_runner.tscn

# Rebuild the generated world scene after editing build_world_scene.gd
godot --headless --path game res://tools/build_world_scene.tscn

# Static checks, headless import and tests using the pinned version
python3 scripts/godot_check.py --godot-bin /path/to/Godot_v4.5.1-stable_linux.x86_64 --require-godot

# Benchmark the real game scene (add --headless only for a smoke run)
python3 scripts/game_bench.py --godot-bin /path/to/Godot_v4.5.1-stable_linux.x86_64

# Run checks, export the Web preset, check CSP and size budget, write manifest
python3 scripts/game_build.py --godot-bin /path/to/Godot_v4.5.1-stable_linux.x86_64
```

`python3 scripts/site_check.py` also runs the static part of
`scripts/godot_check.py`. The CI job `Godot 3D checks` in
`.github/workflows/ci.yml` downloads the pinned Godot binary, checks its
SHA256, runs `scripts/godot_check.py --require-godot` and smoke runs
`scripts/game_bench.py --headless`.

## Tools

| Tool | What it proves |
| --- | --- |
| `game/tools/build_world_scene.gd` | Builds the committed world scene from code. |
| `game/tests/test_runner.gd` | Economy and idempotence, cash boundary, character presets and natural proportions, one character slot, male/female combat growth caps, 3D avatar parts, movement states, body and gear weight, effort, stamina drain and recovery, idle and active animation, save shapes, save integrity, backup and temp recovery, autosave, pause/focus/close saves, session restore, walls, outer limits, solid scenery, noninteractive parts, scene interaction, gate, operable house doors, doorway safety, door lamps, tailor, day and night cycle, HUD, quality levels, hitch guard and static budgets. |
| `scripts/godot_check.py` | Config, file, preset, scene and budget checks, version pin, headless import and test run. Without a Godot binary it runs static checks and skips runtime unless `--require-godot` is set. |
| `scripts/game_build.py` | Runs checks, exports the Web preset, extracts the Godot shell's inline style and script into external `index.css` and `godot_boot.js` files, checks CSP cleanliness, checks size limits and writes `build_manifest.json`. Fails clearly if export templates are missing. |
| `scripts/game_bench.py` | Runs the benchmark mode in `main.gd` and writes a JSON report. It only applies FPS thresholds when `gpu_measured` is true (default minimum average 55 FPS, maximum p95 20 ms). Headless runs print SKIP unless `--require-gpu` is set. |
| `app/game_web.py` | Serves `/game/play/` only when all required export files exist; otherwise shows the browser loading page; safe path checks; export asset paths return 404. |

## Performance and quality rules

`game/config/performance_budget.json` sets the current limits:

- Target 60 FPS; adaptive quality checks 0.5-second windows and steps down on
  one long hitch (90 ms or more), frame debt or a slow-frame trend before a
  sustained drop. It returns up after four clean windows (about 2 seconds).
- One directional light, two omni lights, no spot lights, one shadow caster.
- 180 mesh instances, 12 multimeshes, 30,000 triangles, 400 world nodes.
- One particle emitter, 48 particles.
- Web export: wasm 45 MB, pck 12 MB, total 60 MB, other asset files 8 MB,
  texture 1024 px maximum.

The quality governor has three levels: High (render scale 1.0, shadows on,
shadow distance 45, motes on), Balanced (render scale 0.85, shadows on, shadow
distance 30) and Low (render scale 0.7, shadows off, shadow distance 20, motes
off). It ignores the first 0.75 seconds after start and focus return, starts on
Balanced on web, mobile and low-core devices, and returns up only after four
clean windows.

To prevent small costs from becoming hitches, interaction scans run every
0.08 seconds instead of every physics frame, avatar animation avoids per-frame
list allocations, and the live character position passes to the save state
every 0.25 seconds. Autosave writes at most every 3 seconds while moving, with
a 12-second idle heartbeat; progress changes save at once. Benchmark mode
turns autosave off so disk writes do not affect measurements.

The headless test run on 2026-12-27 reported 744 passing checks, 24,358
triangles, 164 mesh instances, 10 multimeshes, 344 world nodes, 1 directional
light, 2 omni lights, 1 particle emitter and 36 particles. The Godot checks
passed 43 checks with 744 tests. A local web export built on the same day
produced a 36.27 MB wasm, a 0.10 MB pck and 36.72 MB total, all inside budget.
The export loaded through the site app at `/game/play/` in headless Chromium
with software WebGL and showed the plaza and HUD; that software run showed
1 FPS and is not a real GPU measurement. Run `scripts/game_bench.py` on a
machine with a display and GPU before making any smoothness or load-time
claim.

## Web export slot and headers

- `app/game_web/` is ignored by git except its README. A build produces
  `index.html`, `index.js`, `index.css`, `godot_boot.js`, `index.wasm`,
  `index.pck`, audio worklets, icons and `build_manifest.json`.
- `/game/play/` shows the browser loading page until `index.html`, `index.js`,
  `index.wasm` and `index.pck` all exist as non-empty regular files. Every
  export asset path under `/game/play/` answers 404 until then. A partial
  export is never served.
- `/game` stays the under-construction page and keeps the strict site CSP.
  `/game/play/` is not added to `PUBLIC_PAGES` or the sitemap. The site header
  has an `Unacceptable Online` button that opens `/game/play/`.
- The export path gets a scoped CSP with `script-src 'self' 'wasm-unsafe-eval'`
  and no inline scripts, inline styles, `unsafe-inline`, `unsafe-eval`, remote
  sources or `data:`. `img-src` alone also allows `blob:` because the Godot
  engine loads some runtime images that way; scripts, styles, connections and
  objects never allow `blob:`. `scripts/game_build.py` enforces this on the
  exported HTML by moving the default Godot shell's inline style and bootstrap
  script into external files.
- The site's normal security headers (frame deny, nosniff, no-referrer,
  same-origin resource policy, permissions policy) apply to the game path too.
- Game assets (wasm, pck, js, css, images and audio) are cached for one hour
  (`public, max-age=3600`) so returning players do not download the engine
  again. The HTML shell stays at 60 seconds so a new build is picked up.
- `app/game_web/` is build output. Do not commit it. A deploy that should
  serve the game must run `scripts/game_build.py` and include the built slot in
  the deployed image or filesystem.

## Export templates

`scripts/game_build.py` needs Godot 4.5.1 export templates. It looks in
`$XDG_DATA_HOME/godot/export_templates/4.5.1.stable/` and
`~/.local/share/godot/export_templates/4.5.1.stable/` by default, or use
`--templates-dir`. Install the two files it needs once:

```sh
mkdir -p ~/.local/share/godot/export_templates/4.5.1.stable
curl -L --fail -o /tmp/godot_templates.tpz \
  https://github.com/godotengine/godot/releases/download/4.5.1-stable/Godot_v4.5.1-stable_export_templates.tpz
unzip -j /tmp/godot_templates.tpz 'templates/version.txt' \
  'templates/web_nothreads_release.zip' \
  -d ~/.local/share/godot/export_templates/4.5.1.stable
```

## Not built yet

- No real GPU benchmark result has been recorded yet; frame rate and load
  time are not proven on target phones or computers.
- No accounts, cloud saves, shared areas, presence, chat, moderation, payment
  provider or cash items.
- No deploy step puts the web export into `app/game_web/`; `/game/play/` shows
  the loading page by default.

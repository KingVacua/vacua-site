"""One structured foundation for VacuaInterval.

This module is the machine-readable map of the whole project. It names the
single source of truth for each layer, the guide that explains the layer, the
proof that guards it, and the limits that must not drift.

Use ``foundation_problems()`` to check a project folder. Use
``scripts/foundation_check.py`` for the plain one-line command. The guide is
``docs/FOUNDATION.md``.
"""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Pillar:
    key: str
    title: str
    source: str
    guide: str
    proof: str
    rule: str


PILLARS = (
    Pillar(
        "content",
        "Public words",
        "app/content.py",
        "docs/CONTENT.md",
        "scripts/public_words_check.py",
        "Every public word comes from one content map.",
    ),
    Pillar(
        "design",
        "Look and theme",
        "app/static/css/tokens.css",
        "docs/LOOK.md",
        "tests/test_theme_tokens.py",
        "Colours, space, type and radius use named tokens only.",
    ),
    Pillar(
        "site",
        "Pages and routes",
        "app/_main_base.py",
        "README.md",
        "tests/test_site.py",
        "One shared layout and one page route list serve the public site.",
    ),
    Pillar(
        "game",
        "Game runtime",
        "game/project.godot",
        "docs/GAME.md",
        "scripts/godot_check.py",
        "The Godot project stays inside its pinned toolchain and budget.",
    ),
    Pillar(
        "world",
        "World and economy",
        "game/scripts/world_state.gd",
        "docs/WORLD.md",
        "game/tests/test_runner.gd",
        "Cash and game currency stay in separate loops.",
    ),
    Pillar(
        "safety",
        "Safety and settings",
        "app/security.py",
        "docs/SECURITY.md",
        "tests/test_security.py",
        "Headers, limits and settings protect every response and safe start.",
    ),
    Pillar(
        "foundation",
        "Foundation contract",
        "app/foundation.py",
        "docs/FOUNDATION.md",
        "scripts/foundation_check.py",
        "This map and its check keep every layer aligned.",
    ),
)

REQUIRED_PATHS = (
    ".gitignore",
    "AGENTS.md",
    "README.md",
    "docs/FOUNDATION.md",
    "docs/METHOD.md",
    "docs/CONTENT.md",
    "docs/LOOK.md",
    "docs/GAME.md",
    "docs/WORLD.md",
    "docs/SECURITY.md",
    "docs/OPERATIONS.md",
    "app/content.py",
    "app/foundation.py",
    "app/main.py",
    "app/_main_base.py",
    "app/game_web.py",
    "app/security.py",
    "app/startup.py",
    "app/store.py",
    "app/static/css/tokens.css",
    "app/static/style.css",
    "app/templates/game_loader.html",
    "game/project.godot",
    "game/config/performance_budget.json",
    "game/config/toolchain.json",
    "game/scenes/main.tscn",
    "game/scenes/world.tscn",
    "game/scripts/world.gd",
    "game/scripts/world_state.gd",
    "game/tests/test_runner.gd",
    "game/tools/build_world_scene.gd",
    "scripts/site_check.py",
    "scripts/foundation_check.py",
    "scripts/godot_check.py",
    "scripts/guard_files.py",
    "scripts/public_words_check.py",
    "scripts/truth_guard.py",
    ".github/workflows/ci.yml",
    ".github/workflows/pre-push-audit.yml",
    ".github/workflows/signup-e2e.yml",
    ".github/workflows/site-self-check.yml",
)

# Foundation caps. A lower number is allowed; a higher number is a drift.
BUDGET_CAPS = {
    "target_fps": 60,
    "adaptive_low_fps": 49,
    "adaptive_high_fps": 58,
    "max_directional_lights": 1,
    "max_omni_lights": 2,
    "max_spot_lights": 0,
    "max_shadow_casters": 1,
    "max_mesh_instances": 180,
    "max_multimesh_instances": 12,
    "max_particles_emitters": 1,
    "max_particles_total": 48,
    "max_triangles": 30000,
    "max_world_nodes": 400,
    "web_wasm_max_mb": 45,
    "web_pck_max_mb": 12,
    "web_total_max_mb": 60,
    "asset_file_max_mb": 8,
    "texture_max_px": 1024,
}

REQUIRED_TOKENS = (
    "ground",
    "text",
    "muted",
    "accent",
    "line",
    "space-1",
    "space-2",
    "space-3",
    "space-4",
    "space-5",
    "space-6",
    "font-small",
    "font-base",
    "font-medium",
    "page",
    "measure",
    "radius",
)

UNDER_CONSTRUCTION_PAGES = (
    ("home", "/", "index.html"),
    ("universe", "/universe", "universe.html"),
    ("novel", "/novel", "novel.html"),
    ("game", "/game", "game.html"),
)

GAME_EXPORT_FILES = frozenset({"index.html", "index.js", "index.wasm", "index.pck"})


def _read_text(path: Path) -> str | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    return text if text.strip() else None


def _load_json(text: str | None):
    if text is None:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _load_content(text: str | None):
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        names = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if "CONTENT" in names:
            try:
                value = ast.literal_eval(node.value)
            except (TypeError, ValueError):
                return None
            return value if isinstance(value, dict) else None
    return None


def foundation_problems(root: Path = ROOT) -> tuple[list[str], int]:
    """Return ``(problems, checks)`` for the project at ``root``."""
    root = Path(root)
    problems: list[str] = []
    checks = 0

    def check(ok: bool, message: str) -> None:
        nonlocal checks
        checks += 1
        if not ok:
            problems.append(message)

    texts: dict[str, str | None] = {}
    for rel in REQUIRED_PATHS:
        texts[rel] = _read_text(root / rel)
        check(texts[rel] is not None, "%s: required foundation file is missing or empty" % rel)

    for pillar in PILLARS:
        for label, rel in (
            ("source", pillar.source),
            ("guide", pillar.guide),
            ("proof", pillar.proof),
        ):
            text = texts.get(rel)
            if text is None:
                text = _read_text(root / rel)
            check(text is not None, "pillar %s %s is missing: %s" % (pillar.key, label, rel))

    doc = texts.get("docs/FOUNDATION.md") or ""
    for pillar in PILLARS:
        check(
            all(value in doc for value in (pillar.key, pillar.source, pillar.guide, pillar.proof)),
            "docs/FOUNDATION.md does not map pillar %s (%s)" % (pillar.key, pillar.source),
        )
    readme = texts.get("README.md") or ""
    check(
        "docs/FOUNDATION.md" in readme and "scripts/foundation_check.py" in readme,
        "README.md must point to docs/FOUNDATION.md and scripts/foundation_check.py",
    )

    content = _load_content(texts.get("app/content.py"))
    check(content is not None, "app/content.py: content map cannot be read")
    if content is not None:
        site = content.get("site") if isinstance(content.get("site"), dict) else {}
        game_link = site.get("game_link") if isinstance(site.get("game_link"), dict) else {}
        check(
            game_link.get("href") == "/game/play/"
            and game_link.get("label") == "Unacceptable Online",
            "app/content.py: game link must target /game/play/ with the Unacceptable Online label",
        )
        for key, _path, _template in UNDER_CONSTRUCTION_PAGES:
            block = content.get(key)
            if not isinstance(block, dict):
                check(False, "app/content.py: missing page content %s" % key)
                continue
            words = " ".join(
                str(block.get(field, ""))
                for field in ("eyebrow", "heading", "description", "status", "title")
            ).lower()
            check("under construction" in words, "app/content.py: %s must state under construction" % key)
        loader = content.get("game_loader")
        check(
            isinstance(loader, dict)
            and "Unacceptable Online" in str(loader.get("title", ""))
            and "Loading" in str(loader.get("title", "")),
            "app/content.py: game loader title must include Unacceptable Online and Loading",
        )
        pricing = content.get("pricing") if isinstance(content.get("pricing"), dict) else {}
        check(bool(str(pricing.get("price", "")).strip()), "app/content.py: pricing price must exist")
        check(bool(str(pricing.get("note", "")).strip()), "app/content.py: pricing cancel note must exist")

    base = texts.get("app/_main_base.py") or ""
    for _key, path, template in UNDER_CONSTRUCTION_PAGES:
        check(
            '("%s", "%s")' % (path, template) in base,
            "app/_main_base.py: missing page route %s" % path,
        )
    check('"/game/play"' not in base, "app/_main_base.py: /game/play belongs to app/game_web.py")

    game_web = texts.get("app/game_web.py") or ""
    match = re.search(r"REQUIRED_FILES\s*=\s*\(([^)]*)\)", game_web, re.S)
    export_files = set(re.findall(r'"([^"]+)"', match.group(1))) if match else set()
    check(
        export_files == GAME_EXPORT_FILES,
        "app/game_web.py: export file contract changed",
    )
    check(
        '"/game/play"' in game_web
        and '"/game/play/"' in game_web
        and "status_code=308" in game_web,
        "app/game_web.py: keep /game/play redirect and /game/play/ loader route",
    )
    loader_template = texts.get("app/templates/game_loader.html") or ""
    check(
        '{% extends "base.html" %}' in loader_template,
        "app/templates/game_loader.html: must share the base layout",
    )

    world_state = texts.get("game/scripts/world_state.gd") or ""
    check(
        'WALLET_GAME := "game"' in world_state
        and "wallet_name == WALLET_GAME" in world_state,
        "game/scripts/world_state.gd: only the game wallet may fund game items",
    )
    check(
        "WALLET_CASH" not in world_state
        and not re.search(r'"wallet"\s*:\s*"cash"', world_state, re.I)
        and not re.search(r"func\s+(?:buy_area|unlock_area)\b", world_state),
        "game/scripts/world_state.gd: cash or paid area access leaked into the game wallet",
    )

    budget = _load_json(texts.get("game/config/performance_budget.json"))
    check(isinstance(budget, dict), "game/config/performance_budget.json: budget cannot be read")
    if isinstance(budget, dict):
        for key, cap in BUDGET_CAPS.items():
            value = budget.get(key)
            valid = isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= cap
            if key == "target_fps":
                valid = valid and value == 60
            check(
                valid,
                "game/config/performance_budget.json: %s must stay inside foundation cap %s" % (key, cap),
            )
    toolchain = _load_json(texts.get("game/config/toolchain.json"))
    check(isinstance(toolchain, dict), "game/config/toolchain.json: toolchain cannot be read")
    if isinstance(toolchain, dict):
        check(
            toolchain.get("godot_version") == "4.5.1-stable"
            and bool(re.fullmatch(r"[0-9a-f]{64}", str(toolchain.get("download_sha256", "")))),
            "game/config/toolchain.json: Godot version and checksum must stay pinned",
        )

    style = texts.get("app/static/style.css") or ""
    check(
        not re.search(r"#[0-9a-fA-F]{3,8}\b", style),
        "app/static/style.css: colours must use theme tokens only",
    )
    tokens = texts.get("app/static/css/tokens.css") or ""
    missing_tokens = [name for name in REQUIRED_TOKENS if ("--%s:" % name) not in tokens]
    check(
        not missing_tokens,
        "app/static/css/tokens.css: missing token(s) %s" % ", ".join(missing_tokens),
    )
    check(
        'html[data-theme="dark"]' in tokens and "prefers-color-scheme: light" in tokens,
        "app/static/css/tokens.css: keep dark and light theme blocks",
    )

    security = texts.get("app/security.py") or ""
    check(
        "CONTENT_SECURITY_POLICY" in security
        and "frame-ancestors 'none'" in security
        and "GAME_WEB_CONTENT_SECURITY_POLICY" in security,
        "app/security.py: strict site and game content security policies must stay",
    )
    startup = texts.get("app/startup.py") or ""
    check(
        "REQUIRED_SETTINGS" in startup and "STARTUP SETTING ERROR" in startup,
        "app/startup.py: required settings must stop a bad boot with one plain marker",
    )
    gitignore = texts.get(".gitignore") or ""
    check(
        ".env" in gitignore
        and "app/game_web/*" in gitignore
        and "!app/game_web/README.md" in gitignore,
        ".gitignore: keep env files and game build output out of git",
    )

    workflows = root / ".github" / "workflows"
    for name in ("ci.yml", "pre-push-audit.yml", "signup-e2e.yml", "site-self-check.yml"):
        check((workflows / name).is_file(), ".github/workflows/%s: required workflow is missing" % name)
    if workflows.is_dir():
        for path in sorted(workflows.glob("*.yml")):
            text = _read_text(path)
            rel = path.relative_to(root).as_posix()
            check(text is not None, "%s: workflow is empty or unreadable" % rel)
            if text is None:
                continue
            check("write-all" not in text, "%s: write-all permissions are not allowed" % rel)
            for match in re.finditer(r"uses:\s*([^\s#]+)", text):
                ref = match.group(1).strip("\"'")
                if ref.startswith("./"):
                    continue
                check(
                    bool(re.search(r"@[0-9a-f]{40}$", ref)),
                    "%s: action %s is not pinned to a full commit" % (rel, ref),
                )

    return problems, checks

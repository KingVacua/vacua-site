#!/usr/bin/env python3
"""Check that the app settings and the Render blueprint agree.

Reads app/*.py to find every environment setting the app reads, then reads
render.yaml and fails when they disagree:

- a setting the app reads and the blueprint does not ask for
- a blueprint setting the app never reads
- a required setting with no default and no note in the blueprint
- a secret marked as a plain value instead of a secret

Run with --list to print every setting with its default, whether it is
required, and what breaks when it is missing.
"""
from __future__ import annotations

import argparse
import ast
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
APP_DIR = ROOT / "app"
BLUEPRINT_PATH = ROOT / "render.yaml"
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from app.security import parse_trusted_proxy

import launch_files

EFFECTS = {
    "DATABASE_URL": (
        "The app stops at start with 'missing required setting: DATABASE_URL'. "
        "Without a working database, signup and health fail."
    ),
    "VACUA_SECRET_KEY": (
        "The app stops at start. It needs 16 or more characters. "
        "Confirm links cannot be signed or checked."
    ),
    "VACUA_OWNER_TOKEN": (
        "/owner answers not found and the owner page cannot be opened."
    ),
    "VACUA_EMAIL_SENDER": (
        "The app stops at start. Confirmation mail cannot be sent."
    ),
    "RESEND_API_KEY": (
        "The app stops at start. Confirmation mail cannot be sent."
    ),
    "VACUA_BASE_URL": (
        "Links in mail and the sitemap use the request address instead of a "
        "fixed public address."
    ),
    "VACUA_TRUSTED_PROXY": (
        "Forwarded https headers are ignored, so the owner cookie is not "
        "marked Secure behind a https proxy. Use yes or the proxy address."
    ),
    "VACUA_REQUEST_EMAIL": (
        "Service request notices go to VACUA_EMAIL_SENDER instead of a "
        "separate inbox."
    ),
    "VACUA_EMAIL_PROVIDER": (
        "The app uses resend by default. An unknown provider makes mail not "
        "configured, and the app stops with missing VACUA_EMAIL_PROVIDER."
    ),
    "VACUA_EMAIL_LOG": (
        "The log mailer prints one JSON line per mail instead of writing to "
        "this file."
    ),
    "VACUA_FORM_HOURLY_LIMIT": (
        "The app uses 2 posts per hour for each form from one address."
    ),
    "VACUA_FORM_DAILY_LIMIT": (
        "The app uses 10 posts per day for each form from one address."
    ),
    "VACUA_MAIL_HOURLY_LIMIT": (
        "The app uses 20 mails per hour across all forms."
    ),
    "VACUA_FORM_MIN_SECONDS": (
        "The app uses 2 seconds as the minimum time from form open to send."
    ),
    "VACUA_INTAKE_URL": (
        "The owner page Start audit action says the audit runner is not set "
        "up yet. Request intake and audit polling stay off."
    ),
    "VACUA_INTAKE_TOKEN": (
        "Service request intake and the owner audit action stay off. The "
        "audit polling job does not poll or send audit mail."
    ),
    "VACUA_INTAKE_REPO": (
        "Service request intake sends dispatches to KingVacua/pre-push-audit."
    ),
}

SECRET_PARTS = ("SECRET", "KEY", "TOKEN", "PASSWORD", "PASS", "DATABASE_URL", "DSN")


@dataclass
class Setting:
    key: str
    default: object | None
    required: bool
    source: str
    effect: str

    def has_default(self) -> bool:
        return self.default is not None and str(self.default).strip() != ""


def _literal(node):
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def _is_environ(node) -> bool:
    if isinstance(node, ast.Attribute):
        return (
            node.attr == "environ"
            and isinstance(node.value, ast.Name)
            and node.value.id == "os"
        )
    return isinstance(node, ast.Name) and node.id == "environ"


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


def discover_settings(app_dir: Path | None = None, root: Path | None = None) -> list[Setting]:
    """Read app source and return every environment setting it uses."""
    base_dir = APP_DIR if app_dir is None else Path(app_dir)
    base_root = ROOT if root is None else Path(root)
    reads: dict[str, tuple[object | None, str]] = {}
    required: list[str] = []
    required_source = ""

    try:
        app_info = base_dir.lstat()
    except FileNotFoundError:
        raise launch_files.ConfigFileError("app: folder is missing") from None
    except OSError:
        raise launch_files.ConfigFileError("app: could not be read") from None
    if base_dir.is_symlink():
        raise launch_files.ConfigFileError("app: path is a symlink")
    if not base_dir.is_dir():
        raise launch_files.ConfigFileError("app: not a folder")
    source_files = sorted(base_dir.glob("*.py"))
    if not source_files:
        raise launch_files.ConfigFileError("app: no Python files found")

    for path in source_files:
        label = "app/%s" % path.name
        text = launch_files.read_config(
            path,
            label,
            allow_empty=path.name == "__init__.py",
        )
        try:
            tree = ast.parse(text)
        except SyntaxError:
            raise launch_files.ConfigFileError(
                "%s: could not be parsed" % label
            ) from None
        rel_path = label
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets = node.targets
                value_node = node.value
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
                value_node = node.value
            else:
                targets = []
                value_node = None
            for target in targets:
                if isinstance(target, ast.Name) and target.id == "REQUIRED_SETTINGS":
                    value = _literal(value_node)
                    if isinstance(value, (list, tuple)):
                        required = [str(item) for item in value]
                        required_source = "%s:%d" % (rel_path, node.lineno)

    for path in source_files:
        label = "app/%s" % path.name
        text = launch_files.read_config(
            path,
            label,
            allow_empty=path.name == "__init__.py",
        )
        try:
            tree = ast.parse(text)
        except SyntaxError:
            raise launch_files.ConfigFileError(
                "%s: could not be parsed" % label
            ) from None
        rel_path = label
        for node in ast.walk(tree):
            key_node = None
            default_node = None
            implicit_default = None
            if isinstance(node, ast.Call):
                func = node.func
                if (
                    isinstance(func, ast.Attribute)
                    and func.attr == "get"
                    and _is_environ(func.value)
                ):
                    if node.args:
                        key_node = node.args[0]
                        default_node = node.args[1] if len(node.args) > 1 else None
                elif (
                    isinstance(func, ast.Attribute)
                    and func.attr == "getenv"
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "os"
                ) or (isinstance(func, ast.Name) and func.id == "getenv"):
                    if node.args:
                        key_node = node.args[0]
                        default_node = node.args[1] if len(node.args) > 1 else None
            elif isinstance(node, ast.Subscript) and _is_environ(node.value):
                key_node = node.slice
                implicit_default = None
            if not (
                isinstance(key_node, ast.Constant)
                and isinstance(key_node.value, str)
            ):
                continue
            key = key_node.value
            if default_node is not None:
                default = _literal(default_node)
            elif isinstance(node, ast.Subscript):
                default = implicit_default
            else:
                default = None
            if key not in reads:
                reads[key] = (default, "%s:%d" % (rel_path, node.lineno))

    for key in required:
        if key not in reads:
            reads[key] = (None, required_source or "REQUIRED_SETTINGS")

    required_set = set(required)
    settings = []
    for key in sorted(reads):
        default, source = reads[key]
        settings.append(
            Setting(
                key=key,
                default=default,
                required=key in required_set,
                source=source,
                effect=EFFECTS.get(key, "The app reads this setting."),
            )
        )
    return settings


def _scalar(value: str):
    text = value.strip()
    if len(text) >= 2 and text[0] in ("'", '"') and text[-1] == text[0]:
        return text[1:-1]
    lower = text.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in ("null", "~", ""):
        return None
    return text


def parse_blueprint(text: str) -> dict:
    """Parse the small Render blueprint shape used by render.yaml."""
    services: list[dict] = []
    databases: list[dict] = []
    pending: list[str] = []
    current_service = None
    current_db = None
    current_env = None
    in_services = False
    in_databases = False
    in_envvars = False
    env_indent = 0
    nested_field = None

    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped:
            pending = []
            continue
        if stripped.startswith("#"):
            comment = stripped.lstrip("#").strip()
            if comment:
                pending.append(comment)
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0:
            in_services = stripped.startswith("services:")
            in_databases = stripped.startswith("databases:")
            current_service = None
            current_db = None
            current_env = None
            in_envvars = False
            nested_field = None
            pending = []
            continue

        if in_services:
            if indent == 2 and stripped.startswith("- "):
                current_service = {"envVars": []}
                body = stripped[2:].strip()
                if ":" in body:
                    name, _, value = body.partition(":")
                    current_service[name.strip()] = _scalar(value)
                services.append(current_service)
                current_env = None
                in_envvars = False
                nested_field = None
                pending = []
                continue
            if current_service is None:
                pending = []
                continue
            if indent == 4:
                if stripped.startswith("envVars:"):
                    in_envvars = True
                    env_indent = indent
                    current_env = None
                    nested_field = None
                else:
                    in_envvars = False
                    if ":" in stripped:
                        name, _, value = stripped.partition(":")
                        current_service[name.strip()] = _scalar(value)
                pending = []
                continue
            if in_envvars:
                if indent > env_indent and stripped.startswith("- "):
                    body = stripped[2:].strip()
                    if ":" in body:
                        name, _, value = body.partition(":")
                        if name.strip() == "key":
                            current_env = {
                                "key": _scalar(value),
                                "comment": " ".join(pending).strip(),
                            }
                            current_service["envVars"].append(current_env)
                            nested_field = None
                    pending = []
                    continue
                if current_env is not None and indent > env_indent:
                    if ":" in stripped:
                        name, _, value = stripped.partition(":")
                        name = name.strip()
                        if indent == env_indent + 4 and name in (
                            "fromDatabase",
                            "fromService",
                        ):
                            current_env[name] = {}
                            nested_field = name
                        elif nested_field and indent > env_indent + 4:
                            current_env[nested_field][name] = _scalar(value)
                        elif indent == env_indent + 4:
                            current_env[name] = _scalar(value)
                            nested_field = None
                    pending = []
                    continue
            pending = []
            continue

        if in_databases:
            if indent == 2 and stripped.startswith("- "):
                current_db = {}
                body = stripped[2:].strip()
                if ":" in body:
                    name, _, value = body.partition(":")
                    current_db[name.strip()] = _scalar(value)
                databases.append(current_db)
                pending = []
                continue
            if current_db is not None and ":" in stripped:
                name, _, value = stripped.partition(":")
                current_db[name.strip()] = _scalar(value)
            pending = []
            continue

        pending = []

    return {"services": services, "databases": databases}


def is_secret_name(key: str) -> bool:
    upper = key.upper()
    return any(part in upper for part in SECRET_PARTS)


def _is_secret_marked(entry: dict) -> bool:
    return (
        entry.get("sync") is False
        or entry.get("generateValue") is True
        or isinstance(entry.get("fromDatabase"), dict)
        or isinstance(entry.get("fromService"), dict)
    )


def check_environment(
    blueprint_text: str | None = None, app_dir: Path | None = None
) -> list[str]:
    """Return one plain failure line per mismatch between app and blueprint."""
    try:
        if blueprint_text is None:
            text = launch_files.read_config(BLUEPRINT_PATH, "render.yaml")
        else:
            if not isinstance(blueprint_text, str) or not blueprint_text.strip():
                raise launch_files.ConfigFileError("render.yaml: file is empty")
            text = blueprint_text
        settings = discover_settings(app_dir=app_dir)
    except launch_files.ConfigFileError as error:
        return ["Error: %s" % error]
    app_by_key = {setting.key: setting for setting in settings}
    blueprint = parse_blueprint(text)
    entries: list[dict] = []
    for service in blueprint["services"]:
        entries.extend(service.get("envVars", []))

    failures: list[str] = []
    entries_by_key: dict[str, dict] = {}
    for entry in entries:
        key = entry.get("key")
        if not key:
            continue
        if key in entries_by_key:
            failures.append("FAIL: %s: listed more than once in render.yaml" % key)
            continue
        entries_by_key[key] = entry

    for setting in settings:
        if setting.key not in entries_by_key:
            failures.append(
                "FAIL: %s: read by the app but missing from render.yaml"
                % setting.key
            )

    for entry in entries:
        key = entry.get("key")
        if key and key not in app_by_key:
            line = "FAIL: %s: in render.yaml but the app never reads it" % key
            if line not in failures:
                failures.append(line)

    for key, entry in entries_by_key.items():
        setting = app_by_key.get(key)
        if (
            setting is not None
            and setting.required
            and not setting.has_default()
            and not entry.get("comment", "").strip()
        ):
            failures.append(
                "FAIL: %s: required setting has no default and no note in render.yaml"
                % key
            )
        if key == "VACUA_TRUSTED_PROXY" and "value" in entry:
            try:
                parse_trusted_proxy(str(entry.get("value")))
            except ValueError:
                failures.append(
                    "FAIL: VACUA_TRUSTED_PROXY: blueprint value cannot be read"
                )
        if is_secret_name(key):
            if "value" in entry:
                failures.append(
                    "FAIL: %s: secret is marked as plain in render.yaml" % key
                )
            elif not _is_secret_marked(entry):
                failures.append(
                    "FAIL: %s: secret is not marked as secret in render.yaml" % key
                )

    return failures


def format_setting(setting: Setting) -> str:
    if setting.default is None or (setting.required and not setting.has_default()):
        default = "(none)"
    else:
        default = repr(setting.default)
    if is_secret_name(setting.key) and default not in ("(none)", "''"):
        default = "(hidden)"
    return "%s: %s; default: %s; read at %s; if missing: %s" % (
        setting.key,
        "required" if setting.required else "optional",
        default,
        setting.source,
        setting.effect,
    )


def run(
    blueprint_text: str | None = None,
    app_dir: Path | None = None,
    out=print,
) -> int:
    failures = check_environment(blueprint_text=blueprint_text, app_dir=app_dir)
    for failure in failures:
        out(failure)
    if failures:
        return 1
    out(
        "PASS: %d app settings match render.yaml."
        % len(discover_settings(app_dir=app_dir))
    )
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = launch_files.PlainArgumentParser(
        description="Check that app settings and render.yaml agree."
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="print every app setting with default, required flag and missing effect",
    )
    arguments = sys.argv[1:] if argv is None else list(argv)
    try:
        args = parser.parse_args(arguments)
    except launch_files.BadArguments as error:
        out("Error: %s" % error)
        return 1
    if args.list:
        try:
            settings = discover_settings()
        except launch_files.ConfigFileError as error:
            out("Error: %s" % error)
            return 1
        for setting in settings:
            out(format_setting(setting))
        return 0
    return run(out=out)


if __name__ == "__main__":
    sys.exit(main())

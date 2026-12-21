#!/usr/bin/env python3
"""Check that render.yaml keeps the site service safe to apply.

Reads render.yaml and refuses a file that:

- drops a required key for the site service
- drops or changes plan, which must stay free
- drops or changes region, which must stay oregon
- sets autoDeploy or autoDeployTrigger away from the current setting
- uses a build filter that would skip a commit touching app/, scripts/,
  spec/, templates/ or requirements.txt

Prints one plain refusal line per problem and exits 1. On success it prints
one plain pass line and exits 0.
"""
from __future__ import annotations

import fnmatch
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import launch_files

BLUEPRINT_PATH = ROOT / "render.yaml"
SERVICE_NAME = "vacua-site"
REQUIRED_KEYS = (
    "type",
    "name",
    "runtime",
    "buildCommand",
    "startCommand",
    "healthCheckPath",
    "envVars",
    "buildFilter",
)
PROTECTED_PATHS = ("app/", "scripts/", "spec/", "templates/", "requirements.txt")
PROTECTED_SAMPLES = {
    "app/": (
        "app/main.py",
        "app/content.py",
        "app/templates/base.html",
        "app/static/style.css",
        "app/sub/deep.txt",
    ),
    "scripts/": (
        "scripts/site_check.py",
        "scripts/sub/deep.txt",
    ),
    "spec/": (
        "spec/retention_rules.json",
        "spec/sub/deep.txt",
    ),
    "templates/": (
        "templates/base.html",
        "templates/sub/deep.html",
    ),
    "requirements.txt": ("requirements.txt",),
}

MISSING_KEY = (
    "FAIL: render.yaml: service %s is missing required key: %%s." % SERVICE_NAME
)
MISSING_PLAN = (
    "FAIL: render.yaml: service %s must set plan: free; a missing plan lets "
    "Render make a paid service." % SERVICE_NAME
)
MISSING_REGION = (
    "FAIL: render.yaml: service %s must set region: oregon; a missing region "
    "lets Render pick another place." % SERVICE_NAME
)
PLAN_OTHER = (
    "FAIL: render.yaml: service %s must keep plan: free; a paid plan costs "
    "Jermont money." % SERVICE_NAME
)
REGION_OTHER = (
    "FAIL: render.yaml: service %s must keep region: oregon; another region "
    "moves the service out of oregon." % SERVICE_NAME
)
AUTO_DEPLOY_SET = (
    "FAIL: render.yaml: service %s must keep autoDeploy as it is; remove it or "
    "set it to true." % SERVICE_NAME
)
AUTO_DEPLOY_TRIGGER_SET = (
    "FAIL: render.yaml: service %s must keep autoDeployTrigger as it is; remove "
    "it or set it to commit." % SERVICE_NAME
)
FILTER_SKIPS = (
    "FAIL: render.yaml: build filter would skip a commit touching %s."
)
PASS_LINE = "PASS: render.yaml site service is safe."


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
    if text == "{}":
        return {}
    if text == "[]":
        return []
    return text


def _clean_lines(text: str) -> list[tuple[int, str]]:
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if " #" in stripped:
            stripped = stripped.split(" #", 1)[0].rstrip()
        if not stripped:
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        lines.append((indent, stripped))
    return lines


def _parse_env(lines: list[tuple[int, str]], index: int, base_indent: int):
    entries: list[dict] = []
    current = None
    while index < len(lines) and lines[index][0] > base_indent:
        _indent, body = lines[index]
        if body.startswith("- "):
            item = body[2:].strip()
            current = {}
            if ":" in item:
                key, _, value = item.partition(":")
                current[key.strip()] = _scalar(value)
            entries.append(current)
        elif current is not None and ":" in body:
            key, _, value = body.partition(":")
            current[key.strip()] = _scalar(value)
        index += 1
    return entries, index


def _parse_filter_list(value: str) -> list[str]:
    text = value.strip()
    if not (text.startswith("[") and text.endswith("]")):
        return []
    inner = text[1:-1].strip()
    if not inner:
        return []
    return [str(_scalar(part.strip())) for part in inner.split(",") if part.strip()]


def _parse_build_filter(lines: list[tuple[int, str]], index: int, base_indent: int):
    result: dict = {"paths": [], "ignoredPaths": []}
    current = None
    while index < len(lines) and lines[index][0] > base_indent:
        _indent, body = lines[index]
        if body.endswith(":"):
            key = body[:-1].strip()
            if key in ("paths", "ignoredPaths"):
                result.setdefault(key, [])
                current = key
            else:
                current = None
        elif body.startswith("- "):
            item = body[2:].strip()
            if current is not None:
                result.setdefault(current, []).append(str(_scalar(item)))
        elif ":" in body:
            key, _, value = body.partition(":")
            key = key.strip()
            if key in ("paths", "ignoredPaths"):
                stripped = value.strip()
                if stripped:
                    result[key] = _parse_filter_list(stripped)
                    current = None
                else:
                    result.setdefault(key, [])
                    current = key
            else:
                current = None
        index += 1
    return result, index


def parse_blueprint(text: str) -> dict:
    """Parse the render.yaml shape used by this repository."""
    services: list[dict] = []
    databases: list[dict] = []
    lines = _clean_lines(text)
    index = 0
    while index < len(lines):
        indent, content = lines[index]
        if indent == 0 and content == "services:":
            index += 1
            while index < len(lines) and lines[index][0] > 0:
                current_indent, body = lines[index]
                if current_indent == 2 and body.startswith("- "):
                    service: dict = {}
                    first = body[2:].strip()
                    if ":" in first:
                        key, _, value = first.partition(":")
                        service[key.strip()] = _scalar(value)
                    services.append(service)
                    index += 1
                    while index < len(lines) and lines[index][0] > 2:
                        field_indent, field = lines[index]
                        if field_indent == 4:
                            if field.endswith(":"):
                                key = field[:-1].strip()
                                if key == "envVars":
                                    entries, index = _parse_env(lines, index + 1, 4)
                                    service["envVars"] = entries
                                    continue
                                if key == "buildFilter":
                                    filter_value, index = _parse_build_filter(
                                        lines, index + 1, 4
                                    )
                                    service["buildFilter"] = filter_value
                                    continue
                                index += 1
                                while index < len(lines) and lines[index][0] > 4:
                                    index += 1
                                continue
                            key, _, value = field.partition(":")
                            service[key.strip()] = _scalar(value)
                            index += 1
                            continue
                        index += 1
                    continue
                index += 1
            continue
        if indent == 0 and content == "databases:":
            index += 1
            while index < len(lines) and lines[index][0] > 0:
                current_indent, body = lines[index]
                if current_indent == 2 and body.startswith("- "):
                    database: dict = {}
                    first = body[2:].strip()
                    if ":" in first:
                        key, _, value = first.partition(":")
                        database[key.strip()] = _scalar(value)
                    databases.append(database)
                    index += 1
                    while index < len(lines) and lines[index][0] > 2:
                        field_indent, field = lines[index]
                        if field_indent == 4 and ":" in field and not field.startswith("- "):
                            key, _, value = field.partition(":")
                            database[key.strip()] = _scalar(value)
                        index += 1
                    continue
                index += 1
            continue
        index += 1
    return {"services": services, "databases": databases}


def glob_match(pattern: str, path: str) -> bool:
    """Match a Render build filter glob against one repository path."""
    pattern = str(pattern).strip().replace("\\", "/")
    path = str(path).strip().replace("\\", "/")
    if pattern.startswith("./"):
        pattern = pattern[2:]
    if path.startswith("./"):
        path = path[2:]
    pattern = pattern.lstrip("/")
    path = path.lstrip("/")
    pattern_parts = tuple(part for part in pattern.split("/") if part)
    path_parts = tuple(part for part in path.split("/") if part)
    memo: dict[tuple[int, int], bool] = {}

    def match(pattern_index: int, path_index: int) -> bool:
        key = (pattern_index, path_index)
        if key in memo:
            return memo[key]
        if pattern_index == len(pattern_parts):
            answer = path_index == len(path_parts)
        else:
            part = pattern_parts[pattern_index]
            if part == "**":
                answer = match(pattern_index + 1, path_index) or (
                    path_index < len(path_parts)
                    and match(pattern_index, path_index + 1)
                )
            elif path_index >= len(path_parts):
                answer = False
            else:
                answer = fnmatch.fnmatchcase(
                    path_parts[path_index], part
                ) and match(pattern_index + 1, path_index + 1)
        memo[key] = answer
        return answer

    return match(0, 0)


def commit_triggers(build_filter: dict, changed_files: list[str]) -> bool:
    """Return True when a commit with these files starts a build."""
    paths = build_filter.get("paths") or []
    ignored = build_filter.get("ignoredPaths") or []
    if paths and not any(
        glob_match(pattern, changed) for pattern in paths for changed in changed_files
    ):
        return False
    if any(
        glob_match(pattern, changed) for pattern in ignored for changed in changed_files
    ):
        return False
    return True


def _same_auto_deploy(value) -> bool:
    if value is True:
        return True
    return isinstance(value, str) and value.strip().lower() in ("true", "commit")


def check_blueprint(text: str) -> list[str]:
    """Return one plain refusal line for each render.yaml problem."""
    try:
        blueprint = parse_blueprint(text)
    except Exception:
        return ["Error: render.yaml: could not be parsed"]
    service = None
    for item in blueprint["services"]:
        if item.get("name") == SERVICE_NAME:
            service = item
            break
    if service is None and len(blueprint["services"]) == 1:
        only = blueprint["services"][0]
        if "name" not in only:
            service = only
    if service is None:
        return [
            "FAIL: render.yaml: service %s is missing." % SERVICE_NAME
        ]
    failures: list[str] = []
    for key in REQUIRED_KEYS:
        if key not in service:
            failures.append(MISSING_KEY % key)
    plan = service.get("plan")
    if "plan" not in service or plan in (None, ""):
        failures.append(MISSING_PLAN)
    elif not isinstance(plan, str) or plan.strip().lower() != "free":
        failures.append(PLAN_OTHER)
    region = service.get("region")
    if "region" not in service or region in (None, ""):
        failures.append(MISSING_REGION)
    elif not isinstance(region, str) or region.strip().lower() != "oregon":
        failures.append(REGION_OTHER)
    if "autoDeploy" in service and not _same_auto_deploy(service.get("autoDeploy")):
        failures.append(AUTO_DEPLOY_SET)
    if "autoDeployTrigger" in service:
        value = service.get("autoDeployTrigger")
        if not isinstance(value, str) or value.strip().lower() != "commit":
            failures.append(AUTO_DEPLOY_TRIGGER_SET)
    if "buildFilter" in service:
        build_filter = service.get("buildFilter")
        if not isinstance(build_filter, dict):
            build_filter = {}
        for protected in PROTECTED_PATHS:
            skipped = any(
                not commit_triggers(build_filter, [sample])
                for sample in PROTECTED_SAMPLES[protected]
            )
            if skipped:
                failures.append(FILTER_SKIPS % protected)
    return failures


def run(blueprint_text: str | None = None, out=print) -> int:
    if blueprint_text is None:
        try:
            text = launch_files.read_config(BLUEPRINT_PATH, "render.yaml")
        except launch_files.ConfigFileError as error:
            out("Error: %s" % error)
            return 1
    else:
        if not isinstance(blueprint_text, str) or not blueprint_text.strip():
            out("Error: render.yaml: file is empty")
            return 1
        text = blueprint_text
    failures = check_blueprint(text)
    for failure in failures:
        out(failure)
    if failures:
        return 1
    out(PASS_LINE)
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments:
        out("Error: render_config_check takes no arguments")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())

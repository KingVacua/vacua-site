#!/usr/bin/env python3
"""Report what is still left before the VacuaInterval site can be shared.

Reads the repo state (app/content.py, render.yaml and the local environment)
and prints one line per open item: the item, who does it, and how to tell it
is done. Use --json for a machine copy. --strict exits 1 when any item owned
by Jermont is still open.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import env_check
import launch_check
import launch_files
from app.security import parse_trusted_proxy

OWNER_JERMONT = "Jermont"
OWNER_HOST = "the host"
OWNER_REPO = "the repo"
OWNERS = (OWNER_JERMONT, OWNER_HOST, OWNER_REPO)


@dataclass(frozen=True)
class Item:
    key: str
    item: str
    owner: str
    done_when: str


ITEMS = (
    Item(
        "content-contact",
        "Contact address content line",
        OWNER_REPO,
        "Done when contact.address in app/content.py has no TODO marker and "
        "launch_check.py passes.",
    ),
    Item(
        "content-domain",
        "Site domain content line",
        OWNER_REPO,
        "Done when site.domain in app/content.py has no TODO marker and "
        "launch_check.py passes.",
    ),
    Item(
        "privacy-page",
        "Privacy page matches the app",
        OWNER_REPO,
        "Done when the privacy page says what the site keeps, how to remove "
        "it, and that there are no accounts, no sign-in, no payments and no "
        "card or bank details.",
    ),
    Item(
        "secret-key",
        "Secret key",
        OWNER_HOST,
        "Done when VACUA_SECRET_KEY is set and hidden in Render with 16 or "
        "more characters.",
    ),
    Item(
        "database",
        "Postgres database",
        OWNER_HOST,
        "Done when Render shows vacua-waitlist and DATABASE_URL is filled "
        "from it.",
    ),
    Item(
        "base-address",
        "Base address",
        OWNER_JERMONT,
        "Done when VACUA_BASE_URL is set in Render to the live https address.",
    ),
    Item(
        "mail-sender",
        "Mail sender",
        OWNER_JERMONT,
        "Done when Resend shows the sender as verified and "
        "VACUA_EMAIL_SENDER is set in Render.",
    ),
    Item(
        "mail-key",
        "Mail key",
        OWNER_JERMONT,
        "Done when a Resend API key is saved as RESEND_API_KEY in Render.",
    ),
    Item(
        "owner-token",
        "Owner page token",
        OWNER_JERMONT,
        "Done when VACUA_OWNER_TOKEN is set in Render with 32 or more "
        "characters and the owner page opens.",
    ),
    Item(
        "trusted-proxy",
        "Trusted proxy",
        OWNER_JERMONT,
        "Done when VACUA_TRUSTED_PROXY is set in Render to yes or the "
        "proxy address and /owner opens without the token after one visit.",
    ),
    Item(
        "request-email",
        "Service request email",
        OWNER_JERMONT,
        "Done when VACUA_REQUEST_EMAIL is set in Render to the inbox for "
        "service request notices.",
    ),
    Item(
        "mail-log",
        "Mail log path",
        OWNER_JERMONT,
        "Done when VACUA_EMAIL_LOG is set in Render to the path for logged "
        "mail.",
    ),
    Item(
        "audit-intake-url",
        "Audit intake address",
        OWNER_JERMONT,
        "Done when VACUA_INTAKE_URL is set in Render and in GitHub "
        "Actions secrets to the intake address in docs/audits/audit-intake.md "
        "and the owner page Start audit action starts one audit.",
    ),
    Item(
        "audit-intake-token",
        "Audit intake token",
        OWNER_JERMONT,
        "Done when VACUA_INTAKE_TOKEN is set in Render and in GitHub "
        "Actions secrets to the token the audit intake expects.",
    ),
    Item(
        "domain",
        "Domain",
        OWNER_JERMONT,
        "Done when the site domain matches the host in VACUA_BASE_URL and "
        "that domain serves the site.",
    ),
    Item(
        "paid-database",
        "Paid database plan",
        OWNER_JERMONT,
        "Done when render.yaml and Render both show a paid plan for "
        "vacua-waitlist, not free.",
    ),
    Item(
        "real-signup",
        "One real signup",
        OWNER_JERMONT,
        "Done when your own address makes the page say Check your email.",
    ),
    Item(
        "confirm-email",
        "Confirmed email",
        OWNER_JERMONT,
        "Done when the mail link makes the page say Your address is confirmed.",
    ),
    Item(
        "removal-link",
        "Removal with the link",
        OWNER_JERMONT,
        "Done when the removal link makes the page say You are off the list.",
    ),
)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _content_from_source(source: str) -> dict:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    node_value = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "CONTENT":
                    node_value = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "CONTENT"
        ):
            node_value = node.value
    if node_value is None:
        return {}
    try:
        value = ast.literal_eval(node_value)
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def _privacy_matches(content: dict) -> bool:
    privacy = content.get("privacy") if isinstance(content, dict) else None
    if not isinstance(privacy, dict):
        return False
    text = " ".join(
        value for value in privacy.values() if isinstance(value, str)
    ).lower()
    return (
        "email" in text
        and "confirm" in text
        and "remov" in text
        and re.search(r"\bno account", text) is not None
        and re.search(r"\bno payment", text) is not None
        and re.search(r"\bno sign[-\s]?in\b", text) is not None
        and "card" in text
        and "bank" in text
        and "waitlist" in text
        and "service request" in text
    )


def _database_plan(root: Path, blueprint_text: str | None = None) -> str:
    text = (
        launch_files.read_config(root / "render.yaml", "render.yaml")
        if blueprint_text is None
        else blueprint_text
    )
    blueprint = env_check.parse_blueprint(text)
    databases = blueprint.get("databases", [])
    if not databases:
        return ""
    plan = databases[0].get("plan")
    return str(plan or "").strip().lower()


def _valid_base_url(value: str) -> bool:
    parts = urlsplit((value or "").strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    return not parts.query and not parts.fragment


def _valid_audit_url(value: str) -> bool:
    parts = urlsplit((value or "").strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    return not parts.query and not parts.fragment


def _valid_trusted_proxy(value: str) -> bool:
    try:
        return parse_trusted_proxy(value) != "no"
    except ValueError:
        return False


def _host(value: str) -> str:
    host = (urlsplit((value or "").strip()).hostname or "").lower().strip(".")
    return host[4:] if host.startswith("www.") else host


def _domain_matches(content: dict, env: dict, marked: set[tuple[str, str]]) -> bool:
    if ("site", "domain") in marked:
        return False
    site = content.get("site") if isinstance(content, dict) else None
    domain = ""
    if isinstance(site, dict):
        domain = str(site.get("domain") or "").strip().lower().strip(".")
        if domain.startswith("www."):
            domain = domain[4:]
    base_host = _host(env.get("VACUA_BASE_URL", ""))
    return bool(base_host and domain and base_host == domain)


def detect_statuses(root: Path | None = None, env: dict | None = None) -> dict[str, bool]:
    """Read repo files and environment variables and return done flags."""
    base_root = ROOT if root is None else Path(root)
    values = os.environ if env is None else env
    source = launch_files.read_config(
        base_root / "app" / "content.py", "app/content.py"
    )
    blueprint_text = launch_files.read_config(
        base_root / "render.yaml", "render.yaml"
    )
    try:
        ast.parse(source)
    except SyntaxError:
        raise launch_files.ConfigFileError(
            "app/content.py: could not be parsed"
        ) from None
    content = _content_from_source(source)
    if not content:
        raise launch_files.ConfigFileError("app/content.py: no CONTENT found")
    blueprint = env_check.parse_blueprint(blueprint_text)
    if not blueprint.get("services") and not blueprint.get("databases"):
        raise launch_files.ConfigFileError("render.yaml: could not be read")
    marked = set(launch_check.marked_keys(source))
    plan = _database_plan(base_root, blueprint_text)
    return {
        "content-contact": ("contact", "address") not in marked,
        "content-domain": ("site", "domain") not in marked,
        "privacy-page": _privacy_matches(content),
        "secret-key": len(values.get("VACUA_SECRET_KEY", "").strip()) >= 16,
        "database": bool(values.get("DATABASE_URL", "").strip()),
        "base-address": _valid_base_url(values.get("VACUA_BASE_URL", "")),
        "trusted-proxy": _valid_trusted_proxy(
            values.get("VACUA_TRUSTED_PROXY", "")
        ),
        "mail-sender": bool(values.get("VACUA_EMAIL_SENDER", "").strip()),
        "mail-key": bool(values.get("RESEND_API_KEY", "").strip()),
        "owner-token": len(values.get("VACUA_OWNER_TOKEN", "").strip()) >= 32,
        "request-email": bool(values.get("VACUA_REQUEST_EMAIL", "").strip()),
        "mail-log": bool(values.get("VACUA_EMAIL_LOG", "").strip()),
        "audit-intake-url": _valid_audit_url(values.get("VACUA_INTAKE_URL", "")),
        "audit-intake-token": bool(
            values.get("VACUA_INTAKE_TOKEN", "").strip()
        ),
        "domain": _domain_matches(content, values, marked),
        "paid-database": bool(plan and plan not in ("free", "none")),
        "real-signup": False,
        "confirm-email": False,
        "removal-link": False,
    }


def build_report(
    root: Path | None = None,
    env: dict | None = None,
    statuses: dict[str, bool] | None = None,
) -> dict:
    """Return the full report: counts, owner totals and every item."""
    done_flags = (
        detect_statuses(root=root, env=env) if statuses is None else statuses
    )
    entries = []
    for item in ITEMS:
        entries.append(
            {
                "key": item.key,
                "item": item.item,
                "owner": item.owner,
                "done_when": item.done_when,
                "open": not bool(done_flags.get(item.key, False)),
            }
        )
    open_entries = [entry for entry in entries if entry["open"]]
    return {
        "open_count": len(open_entries),
        "open_by_owner": {
            owner: sum(1 for entry in open_entries if entry["owner"] == owner)
            for owner in OWNERS
        },
        "items": entries,
    }


def open_line(entry: dict) -> str:
    return "%s | %s | %s" % (entry["item"], entry["owner"], entry["done_when"])


def run(
    json_mode: bool = False,
    strict: bool = False,
    out=print,
    root: Path | None = None,
    env: dict | None = None,
    statuses: dict[str, bool] | None = None,
) -> int:
    try:
        report = build_report(root=root, env=env, statuses=statuses)
    except launch_files.ConfigFileError as error:
        out("Error: %s" % error)
        return 1
    except Exception:
        out("Error: could not read the launch config files.")
        return 1
    open_entries = [entry for entry in report["items"] if entry["open"]]
    if json_mode:
        out(json.dumps(report, indent=2))
    else:
        for entry in open_entries:
            out(open_line(entry))
        if not open_entries:
            out("PASS: no open launch items.")
    jermont_open = sum(
        1 for entry in open_entries if entry["owner"] == OWNER_JERMONT
    )
    if strict and jermont_open:
        if not json_mode:
            out("FAIL: %d open item(s) owned by Jermont." % jermont_open)
        return 1
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = launch_files.PlainArgumentParser(
        description="Report what is still left before the site can be shared."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print a machine-readable JSON copy",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when any item owned by Jermont is still open",
    )
    arguments = sys.argv[1:] if argv is None else list(argv)
    try:
        args = parser.parse_args(arguments)
    except launch_files.BadArguments as error:
        out("Error: %s" % error)
        return 1
    return run(json_mode=args.json, strict=args.strict, out=out)


if __name__ == "__main__":
    raise SystemExit(main())

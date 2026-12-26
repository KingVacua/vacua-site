#!/usr/bin/env python3
"""Build the public CI fix library from the knowledge notes.

Reads ``app/data/ci-causes.md`` and writes ``app/data/ci_fixes.json``. The
JSON holds one public entry for each K rule: a searchable title, a family,
the symptom, the cause and the fix. Run with ``--check`` to fail when the
JSON and the Markdown disagree.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARKDOWN = ROOT / "app" / "data" / "ci-causes.md"
OUTPUT = ROOT / "app" / "data" / "ci_fixes.json"
STATE = ROOT / "app" / "data" / "ci_fixes_state.json"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FAMILIES = (
    ("checkout", "Checkout"),
    ("caching", "Caching"),
    ("permissions", "Permissions"),
    ("scheduled-runs", "Scheduled runs"),
    ("hooks", "Hooks"),
    ("godot", "Godot"),
    ("pytest", "pytest"),
    ("deploy", "Deploy"),
)
FAMILY_KEYS = tuple(key for key, _label in FAMILIES)

FIELD_RE = re.compile(
    r"^(Symptom|Cause|Evidence|Fixed by|Did not work|Guard|Prevention|Seen|Status)"
    r"(?: \([^)]*\))?:\s*(.*)$"
)
HEAD_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}) - (.*) \((K-(\d+))\) - (.*)$"
)

REPLACEMENTS = (
    (r"(?i)\bkingvacua/[\w.-]+\b", "the repository"),
    (r"(?i)\bkingvacua\b", "the repository"),
    (r"(?i)\bvacuainterval-[\w.-]+\b", "the project"),
    (r"(?i)\bvacuainterval\b", "the project"),
    (r"(?i)\bvacua-[\w.-]+\b", "another repository"),
    (r"(?i)\bstocks-financial\b", "another repository"),
    (r"(?i)\bapollyon(?:core)?\b", "another repository"),
    (r"(?i)\borca\b", "another repository"),
    (r"(?i)\bhelios\b", "another repository"),
    (r"(?i)\bstepone\b", "another repository"),
    (r"(?i)\bmy-device\b", "another repository"),
    (r"(?i)\bdb-hygiene-audit\b", "another repository"),
    (r"(?i)\bpre-push-audit\b", "the base repository"),
    (r"(?i)\bbook-vacua\b", "the records"),
    (r"(?i)\bgraphicnovel canon\b", "the records"),
    (r"(?i)\bgraphicnovel\b", "the novel project"),
    (r"(?i)\briftwardens\b", "the game project"),
    (r"(?i)\bautomations\b", "the automation source"),
    (r"(?i)\bcanonical\b", "shared"),
    (r"(?i)\bcanon\b", "the records"),
)
ENV_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,}_[A-Z0-9_]+\b")
SHA_RE = re.compile(r"(?i)(?<![0-9a-f])[0-9a-f]{7,40}(?![0-9a-f])")
PATH_RE = re.compile(
    r"(?<![\w-])(?:~?/[\w./-]+|"
    r"(?:scripts|tests|plans|docs|hooks|customers|reports|status|contract|"
    r"app|config|\.github|workflows)/[\w./-]+|\.github/[\w./-]+)"
    r"(?::\d+)?(?![\w-])"
)
FILE_RE = re.compile(
    r"(?i)\b[A-Za-z0-9_.-]+\.(?:ya?ml|py|md|sh|json|txt|log|db|sqlite|env|"
    r"toml|ini|cfg|lock|html|gd)\b"
)


def parse_markdown(text: str) -> list[dict]:
    """Return one raw record for every K entry in the notes."""
    blocks = re.split(r"(?=^## )", text, flags=re.M)[1:]
    records: list[dict] = []
    for block in blocks:
        lines = block.splitlines()
        match = HEAD_RE.match(lines[0][3:])
        if not match:
            continue
        date, name, rule_id, number, repositories = match.groups()
        fields: dict[str, str] = {}
        current = None
        for line in lines[1:]:
            field_match = FIELD_RE.match(line)
            if field_match:
                current = field_match.group(1)
                fields[current] = field_match.group(2)
            elif current and line.strip():
                fields[current] += " " + line.strip()
            elif not line.strip():
                current = None
        records.append(
            {
                "number": int(number),
                "id": rule_id,
                "anchor": "k-%d" % int(number),
                "date": date,
                "name": name,
                "repositories": repositories,
                "symptom": fields.get("Symptom", ""),
                "cause": fields.get("Cause", ""),
                "fix": fields.get("Prevention", "") or fields.get("Fixed by", ""),
            }
        )
    records.sort(key=lambda item: item["number"])
    return records


def _file_phrase(inner: str) -> str | None:
    low = inner.strip().lower()
    if "requirements" in low:
        return "the requirements file"
    if ".github/workflows" in low or low.endswith((".yml", ".yaml")):
        return "the job file"
    if low.startswith(("scripts/", "tools/")) or low.endswith(".py"):
        return "the helper script"
    if low.startswith(("tests/", "test_")):
        return "the test"
    if low.startswith("plans/") or low.endswith(".md"):
        return "the notes"
    if low.startswith("hooks/") or ("hook" in low and low.endswith(".sh")):
        return "the hook"
    if low.startswith("customers/"):
        return "the customer folder"
    if low.startswith("reports/"):
        return "the report"
    if low.startswith("status/"):
        return "the status folder"
    if low.startswith("docs/"):
        return "the guide"
    if low.startswith("/tmp/") or low.startswith("~"):
        return "the temporary file"
    if low.endswith(".gd"):
        return "the game script"
    if low.endswith((".log", ".txt")):
        return "the log"
    if low.endswith((".json", ".toml", ".ini", ".cfg", ".lock", ".env")) or low.startswith("config/"):
        return "the settings"
    if low.endswith(".sh"):
        return "the script"
    if low.endswith(".html"):
        return "the page"
    if "/" in low or ".py" in low or ".md" in low:
        return "the file"
    return None


def _clean_code_spans(text: str) -> str:
    def replace(match: re.Match) -> str:
        inner = match.group(1)
        if "${{" in inner or "}}" in inner:
            low = inner.lower()
            if "github.sha" in low:
                return "the commit id"
            if "github.ref" in low and "github.workflow" in low:
                return "the workflow and ref"
            if "github.ref" in low:
                return "the ref"
            if "github.workflow" in low:
                return "the workflow name"
            return "event text"
        low = inner.strip().lower()
        if "github.sha" in low:
            return "the commit id"
        if low.startswith(("kingvacua/", "vacua", "orca", "apollyon")):
            return "the repository"
        phrase = _file_phrase(inner)
        if phrase:
            return phrase
        if inner.startswith("$?"):
            return "the exit code"
        if inner in ("/usr/bin/bash -e", "-e", "set +e", "set -uo pipefail"):
            return "the shell exit mode"
        if inner in ("GITHUB_TOKEN", "GH_TOKEN"):
            return "the built-in setting"
        if inner in ("github-actions[bot]",):
            return "the action user"
        if re.search(r"[A-Za-z]+_[A-Za-z]+=?|\w+=", inner):
            return "a protected setting"
        if "_" in inner and re.search(r"\b[A-Z][A-Z0-9_]{2,}\b", inner):
            return "a setting"
        return inner

    return re.sub(r"`([^`]*)`", replace, text)


def clean_text(text: str) -> str:
    """Turn one raw internal field into plain public words."""
    text = _clean_code_spans(text)
    text = text.replace("—", "-").replace("–", "-").replace("→", " to ").replace("←", " from ")
    text = re.sub(r"\s*Possible causes checked:.*$", "", text)
    text = re.sub(r"\s*Evidence picks.*$", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = text.replace("**", "").replace("~~", "").replace("`", "")
    text = re.sub(r"\b20\d{2}-\d{2}-\d{2}\b", "", text)
    text = re.sub(r"\b\d{2}:\d{2}Z\b", "", text)
    text = re.sub(r"(?i)\bK-\d+\b", "an earlier cause", text)
    text = re.sub(r"(?i)\bP\d+\s+fix\b", "an earlier fix", text)
    text = re.sub(r"(?i)\bP\d+(?:\s+and\s+P\d+)?\s+(?=pytest|godot|git|shellcheck|ruff)", "", text)
    text = re.sub(r"(?i)\bP\d+(?:\s+and\s+P\d+)?\s+flagged\b", "checks flagged", text)
    text = re.sub(r"(?i)\bP\d+(?:\s+and\s+P\d+)?\b", "a check", text)
    text = re.sub(r"(?i)\bR\d+\b", "a rule", text)
    for pattern, replacement in REPLACEMENTS:
        text = re.sub(pattern, replacement, text)
    text = re.sub(r"(?i)\b(?:api[_ ]?key|secret key|private key|ssh key)\b", "a setting", text)
    text = ENV_RE.sub("a setting", text)
    text = re.sub(r"(?i)\bruns?\s*#?\d{3,}\b", "a run", text)
    text = re.sub(r"(?i)\bjob\s*#?\d{3,}\b", "a job", text)
    text = re.sub(r"(?i)\b(?:issue|task|case)\s*#?\d+\b", "the issue", text)
    text = re.sub(r"(?i)\b(?:pr|pull request)\s*#?\d+\b", "a change", text)
    text = re.sub(r"(?i)\b#\s?\d+\b", "", text)
    text = re.sub(r"(?i)\bcommit\s+`?[0-9a-f]{7,40}`?", "a commit", text)
    text = SHA_RE.sub("a commit", text)
    text = re.sub(r"(?i)\bPR\b", "change", text)
    text = re.sub(r"(?i)\bpull\s+requests?\b", "proposed change", text)
    text = re.sub(r"(?i)github\.com", "GitHub", text)
    text = re.sub(r"(?i)pre-push hook", "before-push hook", text)
    text = re.sub(r"(?i)pre-push audit", "before-push check", text)
    text = re.sub(r"(?i)pre-push", "before-push", text)
    text = re.sub(r"(?i)self-check", "scheduled check", text)
    text = re.sub(r"(?i)pull[- ]request", "proposed change", text)
    text = re.sub(r"(?i)\bmerging\b", "landing", text)
    text = re.sub(r"(?i)\bmerged\b", "landed", text)
    text = re.sub(r"(?i)\bmerges\b", "lands", text)
    text = re.sub(r"(?i)\bmerge\b", "landing", text)
    text = re.sub(r"(?i)\brendering\b", "producing", text)
    text = re.sub(r"(?i)\brendered\b", "produced", text)
    text = re.sub(r"(?i)\brenders\b", "produces", text)
    text = re.sub(r"(?i)\brender\b", "produce", text)
    text = re.sub(r"(?i)\bdatabase\b", "data store", text)
    text = re.sub(r"(?i)\bpostgres\b", "data store", text)
    text = re.sub(r"(?i)\bsqlite\b", "data store", text)
    text = re.sub(r"(?i)admin", "maintainer", text)
    text = re.sub(r"(?i)\binternal\b", "inside", text)
    text = re.sub(r"(?i)\bprivate\b", "hidden", text)
    text = re.sub(r"(?i)\bplaceholder\b", "sample", text)
    text = re.sub(r"(?i)\bowner\w*\b", "maintainer", text)
    text = re.sub(r"(?i)\bstaff\b", "team", text)
    text = re.sub(r"(?i)\bemployee\w*\b", "worker", text)
    text = re.sub(r"(?i)\btickets?\b", "case", text)
    text = re.sub(r"(?i)\brepos\b", "repositories", text)
    text = re.sub(r"(?i)\brepo\b", "repository", text)
    text = re.sub(r"\bCI\b", "automation", text)
    text = re.sub(r"(?i)\bci\b", "automation", text)
    text = re.sub(r"(?i)\btraceback\b", "error output", text)
    text = re.sub(r"(?i)\breason\b", "cause", text)
    text = re.sub(r"(?i)\bdecision\b", "choice", text)
    text = re.sub(r"(?i)\baccepted\b", "agreed", text)
    text = re.sub(r"(?i)\bapi\b", "service", text)
    text = re.sub(r"requirements(?:-dev)?\.txt", "the requirements file", text)
    text = FILE_RE.sub("the file", text)
    text = PATH_RE.sub("the file", text)
    text = re.sub(r"\bEXAMPLE-[A-Za-z0-9-]*\b", "the sample", text)
    text = text.replace("_", " ")
    text = re.sub(r"(?i)\bpull\s+requests?\b", "proposed change", text)
    text = re.sub(r"(?i)\bdocs/", "", text)
    text = re.sub(r"(?i)\benv\b", "environment", text)
    text = text.replace("*", "")
    text = re.sub(r"(?i)\bthe\s+filethe\s+file\b", "the file", text)
    text = re.sub(r"(?i)\bfiledocs/", "the file ", text)
    text = re.sub(r"(?i)\bthe\s+filethe\b", "the file", text)
    text = re.sub(r"(?i)\bfolder\s+folder\b", "folder", text)
    text = re.sub(r"(?i)\bthe\s+temporary\s+the\s+job\s+file\b", "the temporary job file", text)
    text = re.sub(r"(?i)\btemporary\s+the\s+job\s+file\b", "the temporary job file", text)
    text = re.sub(r"(?i)\bthe\s+job\s+file\s+workflow\b", "the job file", text)
    text = re.sub(r"(?i)\bthe\s+job\s+file\s+run\b", "the job run", text)
    text = re.sub(r"(?i)\btemporary\s+apply-\s*workflows?\b", "temporary patch workflows", text)
    text = re.sub(r"(?i)\bhelper\s+script\s+/\s+the\s+helper\s+script\b", "helper script", text)
    text = re.sub(r"(?i)\ba\s+setting\s+environment\b", "a setting", text)
    text = re.sub(r"(?i)\bthe\s+novel\s+project\s+the\s+records\b", "the records", text)
    text = re.sub(r"(?i)\bthe\s+customer\s+folder\s+folder\b", "the customer folder", text)
    text = re.sub(r"(?i)\bthe\s+repository\s+(?=(?:the\s+)?[a-z ]*(?:file|folder)\b)", "the repository ", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([.,;:])", r"\1", text)
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"(?i)\bthe\s+(?:a|an)\b", "the", text)
    text = re.sub(r"(?i)\bthe file's the\b", "the", text)
    text = re.sub(r"(?i)\bthe\s+the\b", "the", text)
    text = re.sub(r"(?i)\b(the|a|an)\s+\1\b", r"\1", text)
    text = re.sub(r"(?i)\bworkflow checker a run\b", "workflow checker run", text)
    text = re.sub(r"(?i)\bchecker a run\b", "checker run", text)
    text = re.sub(r"\s+", " ", text).strip(" -;:")
    return text


def first_sentence(text: str, limit: int) -> str:
    """Keep the first sentence and cut cleanly at the limit."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    out = parts[0] if parts else ""
    if len(out) > limit:
        out = out[:limit].rsplit(" ", 1)[0].rstrip(".,;:") + "."
    if out and out[-1] not in ".!?":
        out += "."
    return out.strip()


def family_for(record: dict) -> str:
    """Pick one public family for an entry from its words."""
    name = record["name"].lower()
    both = (name + " " + record["symptom"][:400] + " " + record["cause"][:400]).lower()
    if "hook" in name or re.search(r"\bpre-push(?!-audit)\b", name):
        return "hooks"
    if re.search(r"godot|gdscript|gdlint|gdformat|\bgd\b", name):
        return "godot"
    if re.search(r"\bgodot\b|gdscript|gdlint", both):
        return "godot"
    if re.search(r"permission|\btoken\b|\bsecret\b|\bwrite\b|\bscope\b|protected main|branch protection|\bactor\b|\brole\b|credential|\bauth", name):
        return "permissions"
    if re.search(r"cache|cached|stale|drift|template cop|pins|fixture", name):
        return "caching"
    if re.search(r"schedul|cron|heartbeat|self-check|missed dispatch|weekly|monthly|nightly|calendar", name):
        return "scheduled-runs"
    if re.search(r"deploy|health|hosting|host\b|site fetch|launch|publish|live pilot|\bsite\b", name):
        return "deploy"
    if re.search(r"pytest|unittest|requirements|coverage|linter|ruff|shellcheck|fixture|rehearsal|smoke|test suite|\btests?\b|\bguard\b|\bcheck\b|\baudit\b|rule stayed manual|triage|recycle|billing", name):
        return "pytest"
    if re.search(r"git\b|bundle|fetch|push|patch|commit|branch|action pin|\bpr\b|checkout|merge|rebase", both):
        return "checkout"
    if re.search(r"godot|gdscript|gdlint", both):
        return "godot"
    if re.search(r"permission|\btoken\b|\bsecret\b|write scope|protected", both):
        return "permissions"
    if re.search(r"schedul|cron|heartbeat|missed", both):
        return "scheduled-runs"
    if re.search(r"cache", both):
        return "caching"
    if re.search(r"deploy|health check|hosting", both):
        return "deploy"
    if re.search(r"test|\bcheck\b|pytest|unittest|lint", both):
        return "pytest"
    return "checkout"


def make_title(name: str) -> str:
    title = clean_text(name)
    title = re.sub(r"(?i)\bchecks and checks flagged\b", "checks flagged", title)
    title = re.sub(r"(?i)^temporary apply workflow\b", "Workflow", title)
    title = re.sub(r"(?i)^temporary apply or import workflow\b", "Patch workflow", title)
    if "ignores the workflow folder" in title.lower():
        title = "A project that ignores job files misses broken jobs"
    title = re.sub(r"(?i)because an earlier cause was only classified", "because no check covered the fix", title)
    title = re.sub(r"(?i)^range-step crons\b", "Cron range steps", title)
    title = re.sub(r"(?i)\bP\d+(?:\s+and\s+P\d+)?\s+skips\b", "temporary skips", title)
    title = re.sub(r"(?i)\btemporary skips\b", "temporary skips", title)
    title = re.sub(r"(?i)\bcontract a check reported\b", "Contract check reported", title)
    title = re.sub(r"\s*\((?:a check|an earlier cause|necessary)\)", "", title)
    title = re.sub(r"(?i)\bthe\s+(?:repository|project)\s+the\s+requirements\s+file\b", "The requirements file", title)
    title = re.sub(r"(?i)\bsh step used\b", "Shell step used", title)
    title = re.sub(r"(?i)\ba setting\* env\b", "a setting", title)
    title = re.sub(r"(?i)\ba setting\b", "a setting", title)
    title = title.strip(" -;:")
    if title:
        title = title[0].upper() + title[1:]
    if not title.lower().startswith("github actions"):
        title = "GitHub Actions: " + title
    return title


def build_entries(markdown: str) -> list[dict]:
    entries: list[dict] = []
    for record in parse_markdown(markdown):
        family = family_for(record)
        entries.append(
            {
                "number": record["number"],
                "id": record["id"],
                "anchor": record["anchor"],
                "family": family,
                "title": make_title(record["name"]),
                "symptom": first_sentence(clean_text(record["symptom"]), 200),
                "cause": first_sentence(clean_text(record["cause"]), 230),
                "fix": first_sentence(clean_text(record["fix"]), 230),
            }
        )
    return entries


def build_document(markdown: str) -> dict:
    return {
        "source": "app/data/ci-causes.md",
        "source_sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
        "families": [{"key": key, "label": label} for key, label in FAMILIES],
        "entries": build_entries(markdown),
    }


def dump_document(document: dict) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def build(markdown_path: Path = MARKDOWN, output_path: Path = OUTPUT) -> str:
    markdown = markdown_path.read_text(encoding="utf-8")
    text = dump_document(build_document(markdown))
    output_path.write_text(text, encoding="utf-8")
    return text


def rule_ids(markdown: str) -> list[str]:
    """Return the rule ids in the notes, in number order."""
    return [record["id"] for record in parse_markdown(markdown)]


def state_document(markdown: str, copy_date: str) -> dict:
    """Return the small state record with the copy date and rule ids."""
    return {"copy_date": copy_date, "rule_ids": rule_ids(markdown)}


def dump_state(document: dict) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def check(markdown_path: Path = MARKDOWN, output_path: Path = OUTPUT) -> list[str]:
    """Return plain problem lines when the JSON and Markdown disagree."""
    if not markdown_path.is_file():
        return ["the knowledge notes are missing: %s" % markdown_path.name]
    if not output_path.is_file():
        return ["the fix JSON is missing: %s" % output_path.name]
    markdown = markdown_path.read_text(encoding="utf-8")
    expected = dump_document(build_document(markdown))
    actual = output_path.read_text(encoding="utf-8")
    if actual != expected:
        return [
            "%s does not match %s; run python scripts/build_ci_fixes.py"
            % (output_path.name, markdown_path.name)
        ]
    return []


def check_state(markdown_path: Path = MARKDOWN, state_path: Path = STATE) -> list[str]:
    """Return plain problem lines when the copy state record is missing or old."""
    if not markdown_path.is_file():
        return []
    if not state_path.is_file():
        return ["the fix state file is missing: %s" % state_path.name]
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ["%s is not valid JSON" % state_path.name]
    if not isinstance(state, dict):
        return ["%s is not a state record" % state_path.name]
    copy_date = state.get("copy_date")
    if not isinstance(copy_date, str) or not DATE_RE.fullmatch(copy_date):
        return ["%s: copy_date is missing or not a date" % state_path.name]
    try:
        from datetime import date as _date

        _date.fromisoformat(copy_date)
    except ValueError:
        return ["%s: copy_date is not a real date" % state_path.name]
    expected_ids = rule_ids(markdown_path.read_text(encoding="utf-8"))
    actual_ids = state.get("rule_ids")
    if actual_ids != expected_ids:
        return [
            "%s rule ids do not match %s; run python scripts/build_ci_fixes.py or the sync script"
            % (state_path.name, markdown_path.name)
        ]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail when the JSON and Markdown disagree")
    parser.add_argument("--markdown", type=Path, default=MARKDOWN)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)
    if args.check:
        problems = check(args.markdown, args.output)
        if problems:
            for problem in problems:
                print("FAIL: " + problem)
            return 1
        print("PASS: fix library JSON matches the knowledge notes")
        return 0
    text = build(args.markdown, args.output)
    print("Wrote %s (%d bytes)." % (args.output.relative_to(ROOT) if args.output.is_relative_to(ROOT) else args.output, len(text.encode("utf-8"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

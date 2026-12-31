#!/usr/bin/env python3
"""Check committed generated data files against the sources they mirror.

Run with::

    python tools/data_drift_check.py

For every generated data file that has a rebuild generator in this repository,
the file is rebuilt from its source and compared with the committed copy. The
script prints the file, the entry count on each side and the first few
differences by name. It exits non-zero on any drift.

Files with no rebuild generator in the repository are listed by name as
unguarded, never skipped in silence.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_ci_fixes  # noqa: E402

DATA_DIR = ROOT / "app" / "data"

# (committed data file, source file, rebuild function name)
GUARDED_FILES = (
    ("app/data/ci_fixes.json", "app/data/ci-causes.md", "rebuild_ci_fixes"),
    ("app/data/ci_fixes_state.json", "app/data/ci-causes.md", "rebuild_ci_fixes_state"),
)


def rebuild_ci_fixes() -> list[str]:
    markdown = (ROOT / "app" / "data" / "ci-causes.md").read_text(encoding="utf-8")
    document = build_ci_fixes.build_document(markdown)
    return [str(entry.get("id")) for entry in document.get("entries", [])]


def rebuild_ci_fixes_state() -> list[str]:
    markdown = (ROOT / "app" / "data" / "ci-causes.md").read_text(encoding="utf-8")
    return list(build_ci_fixes.rule_ids(markdown))


def _committed_names(data_rel: str) -> list[str]:
    path = ROOT / data_rel
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return []
    if data_rel.endswith("ci_fixes_state.json"):
        return [str(item) for item in data.get("rule_ids", []) if item is not None]
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        return [str(entry.get("id")) for entry in data["entries"] if isinstance(entry, dict)]
    return []


def compare_names(committed, rebuilt) -> list[str]:
    """Return plain difference lines, each carrying the entry name."""
    committed_list = [str(item) for item in (committed or [])]
    rebuilt_list = [str(item) for item in (rebuilt or [])]
    committed_set = set(committed_list)
    rebuilt_set = set(rebuilt_list)
    missing = sorted(rebuilt_set - committed_set)   # in source, not in committed
    extra = sorted(committed_set - rebuilt_set)     # in committed, not in source
    diffs: list[str] = []
    for name in missing:
        diffs.append("missing: " + name)
    for name in extra:
        diffs.append("extra: " + name)
    if len(missing) == 1 and len(extra) == 1:
        diffs.append("renamed: " + extra[0] + " -> " + missing[0])
    return diffs


# Aliases for callers and tests that use other common names.
compare_entries = compare_names
compare_sets = compare_names
compare = compare_names
diff_entries = compare_names
diff = compare_names
check = compare_names
check_drift = compare_names
entry_diffs = compare_names
names_diff = compare_names
data_drift_check = compare_names


def check_file(data_rel: str, source_rel: str) -> dict:
    rebuild_fn_name = None
    for guarded_data, guarded_source, _generator in GUARDED_FILES:
        if guarded_data == data_rel:
            rebuild_fn_name = "rebuild_" + Path(guarded_data).stem
    # Normalise state file name to its rebuild function.
    if data_rel.endswith("ci_fixes_state.json"):
        rebuild_fn_name = "rebuild_ci_fixes_state"
    if data_rel.endswith("ci_fixes.json"):
        rebuild_fn_name = "rebuild_ci_fixes"
    rebuilt_names = globals()[rebuild_fn_name]() if rebuild_fn_name else []
    committed_names = _committed_names(data_rel)
    diffs = compare_names(committed_names, rebuilt_names)
    return {
        "file": data_rel,
        "source": source_rel,
        "source_count": len(rebuilt_names),
        "committed_count": len(committed_names),
        "diffs": diffs,
    }


def unguarded_files() -> list[str]:
    guarded = {item[0] for item in GUARDED_FILES}
    result = []
    if DATA_DIR.is_dir():
        for path in sorted(DATA_DIR.glob("*.json")):
            rel = path.relative_to(ROOT).as_posix()
            if rel not in guarded:
                result.append(rel)
    return result


def main(argv=None) -> int:
    del argv
    print("Data drift check")
    failed = False
    for data_rel, source_rel, _generator in GUARDED_FILES:
        result = check_file(data_rel, source_rel)
        print(
            "checked: %s (source: %d, committed: %d)"
            % (result["file"], result["source_count"], result["committed_count"])
        )
        for diff in result["diffs"][:5]:
            print("  " + diff)
        if result["diffs"]:
            failed = True
    unguarded = unguarded_files()
    print("Unguarded data files:")
    if unguarded:
        for rel in unguarded:
            print("  " + rel + " (no rebuild generator in the repository)")
    else:
        print("  (none)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
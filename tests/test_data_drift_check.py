"""Tests for the data drift check."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import data_drift_check as drift  # noqa: E402


def test_matching_set_passes():
    assert drift.compare_names(["a", "b", "c"], ["a", "b", "c"]) == []
    assert drift.check(["a", "b"], ["a", "b"]) == []


def test_missing_entry_fails_with_name():
    diffs = drift.compare_names(["a", "b", "c"], ["a", "b"])
    assert diffs
    assert any("c" in diff for diff in diffs)


def test_extra_entry_fails_with_name():
    diffs = drift.compare_names(["a", "b"], ["a", "b", "c"])
    assert diffs
    assert any("c" in diff for diff in diffs)


def test_renamed_entry_fails_with_name():
    diffs = drift.compare_names(["old", "b"], ["new", "b"])
    assert diffs
    assert any("old" in diff or "new" in diff for diff in diffs)


def test_repo_data_has_no_drift():
    assert drift.main() == 0
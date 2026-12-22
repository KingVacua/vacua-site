"""Tests for the old-name guard."""

import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "name_check.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("name_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


def test_clean_file_passes():
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "README.md"
        path.write_text("Unacceptable Online is the game.\n", encoding="utf-8")
        lines = []
        status = checker.main(paths=[path], out=lines.append)
        assert status == 0
        assert lines == ["PASS: no old name in user-facing text"]


def test_old_name_fails_and_names_file_and_line():
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "README.md"
        path.write_text("Line one\nRift Wardens here\n", encoding="utf-8")
        lines = []
        status = checker.main(paths=[path], out=lines.append)
        assert status == 1
        assert lines == ["FAIL: %s:2: old name 'Rift Wardens'" % path]


def test_github_identifier_is_allowed():
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "README.md"
        path.write_text("See https://github.com/KingVacua/VacuaInterval-RiftWardens\n", encoding="utf-8")
        lines = []
        status = checker.main(paths=[path], out=lines.append)
        assert status == 0

"""Adversarial tests for the strict canon reader in app/canon.py."""
from __future__ import annotations

import ast
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import canon, main

MARKER = "VACUA-CANON-SOURCE"


@pytest.fixture
def canon_dir(tmp_path, monkeypatch):
    folder = tmp_path / "canon"
    folder.mkdir()
    monkeypatch.setattr(canon, "CANON_DIR", folder, raising=False)
    monkeypatch.setattr(canon, "PANEL", folder / "canon_panel.json", raising=False)
    return folder


def panel_data(**overrides):
    data = {
        "source": {
            "repo": "KingVacua/VacuaInterval-Canon",
            "file": "characters/CHR-001.md",
            "commit": "a" * 40,
        },
        "character": "Test Name",
        "action": "Test Name walks to the door.",
        "image": "",
        "image_alt": "",
        "caption": "",
    }
    data.update(overrides)
    return data


def section(
    ident="BOOK-VACUA-0001",
    title="Locked Name",
    status="LOCKED",
    owner_note="Locked by owner",
    body="Locked action.",
):
    return {
        "id": ident,
        "title": title,
        "status": status,
        "owner_note": owner_note,
        "body": body,
    }


def source_object(sections, marker=MARKER, version=1):
    return {"marker": marker, "version": version, "sections": sections}


def source_json(sections, marker=MARKER, version=1):
    return json.dumps(source_object(sections, marker, version), indent=2) + "\n"


def markdown_source(sections):
    lines = [
        "---",
        json.dumps({"marker": MARKER, "version": 1}),
        "---",
    ]
    for item in sections:
        lines.extend(
            [
                "<!-- canon-section id=%s status=%s -->"
                % (item["id"], item["status"]),
                "# " + item["title"],
                "owner_note: " + item["owner_note"],
                item["body"],
            ]
        )
    return "\n".join(lines) + "\n"


def write_panel(folder, name="canon_panel.json", **overrides):
    path = folder / name
    path.write_text(json.dumps(panel_data(**overrides)), encoding="utf-8")
    return path


def canon_lines(caplog):
    return [record.getMessage() for record in caplog.records if record.name == "app.canon"]


def page_client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.human, "form_token", lambda *args, **kwargs: "fixed-token")
    return TestClient(main.app)


@pytest.mark.parametrize(
    "raw, problem",
    [
        (None, "missing"),
        (b"", "empty"),
        (b"   \n", "empty"),
        (b"\xff\xfe bad", "UTF-8"),
        (b"\xef\xbb\xbf" + json.dumps(panel_data()).encode("utf-8"), "byte order mark"),
    ],
)
def test_strict_read_refuses_bad_source_file_plainly(
    canon_dir, caplog, raw, problem
):
    path = canon_dir / "canon_panel.json"
    if raw is not None:
        path.write_bytes(raw)

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        assert canon.panel(path) is None

    lines = canon_lines(caplog)
    assert len(lines) == 1
    assert "\n" not in lines[0]
    assert "canon_panel.json" in lines[0]
    assert problem.lower() in lines[0].lower()
    assert str(canon_dir) not in lines[0]
    assert "Test Name" not in lines[0]


def test_over_one_mib_source_is_refused_without_reading_or_echoing(canon_dir, caplog):
    path = canon_dir / "huge_source.json"
    marker = "SECRET-CONTENT-MARKER"
    data = json.dumps(panel_data(character=marker)).encode("utf-8")
    path.write_bytes(data + b" " * (1_048_576 - len(data) + 100))

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        assert canon.panel(path) is None

    lines = canon_lines(caplog)
    assert len(lines) == 1
    assert "huge_source.json" in lines[0]
    assert "large" in lines[0].lower()
    assert marker not in lines[0]
    assert str(canon_dir) not in lines[0]


def test_whole_read_stops_at_size_cap(canon_dir, monkeypatch):
    path = canon_dir / "too_big.json"
    path.write_bytes(b"{" + b" " * (canon.MAX_SOURCE_BYTES + 100))
    reads = []
    real_open = Path.open

    class Probe:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.handle.close()

        def read(self, size=-1):
            reads.append(size)
            assert size == canon.MAX_SOURCE_BYTES + 1
            return self.handle.read(size)

    def fake_open(self, mode="r", *args, **kwargs):
        handle = real_open(self, mode, *args, **kwargs)
        if self == path and mode == "rb":
            return Probe(handle)
        return handle

    monkeypatch.setattr(Path, "open", fake_open)
    assert canon.panel(path) is None
    assert reads == [canon.MAX_SOURCE_BYTES + 1]


def test_refusal_never_echoes_file_contents_or_absolute_path(canon_dir, caplog):
    path = canon_dir / "bad_panel.json"
    marker = "SECRET-CONTENT-MARKER"
    path.write_text('{"character": "' + marker + '", bad', encoding="utf-8")

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        assert canon.panel(path) is None

    lines = canon_lines(caplog)
    assert len(lines) == 1
    assert "bad_panel.json" in lines[0]
    assert marker not in lines[0]
    assert str(canon_dir) not in lines[0]
    assert str(canon_dir.parent) not in lines[0]


def test_path_outside_canon_folder_is_refused(canon_dir, caplog):
    outside = canon_dir.parent / "outside.json"
    outside.write_text(
        json.dumps(panel_data(character="OUTSIDE-SECRET-NAME")), encoding="utf-8"
    )

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        assert canon.panel(outside) is None

    lines = canon_lines(caplog)
    assert len(lines) == 1
    assert "outside.json" in lines[0]
    assert "outside" in lines[0].lower()
    assert "OUTSIDE-SECRET-NAME" not in lines[0]
    assert str(canon_dir.parent) not in lines[0]


def test_symlink_pointing_outside_canon_folder_is_refused(canon_dir, caplog):
    outside = canon_dir.parent / "outside.json"
    outside.write_text(
        json.dumps(panel_data(character="OUTSIDE-SYMLINK-NAME")), encoding="utf-8"
    )
    link = canon_dir / "canon_link.json"
    link.symlink_to(outside)

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        assert canon.panel(link) is None

    lines = canon_lines(caplog)
    assert len(lines) == 1
    assert "canon_link.json" in lines[0]
    assert "symlink" in lines[0].lower()
    assert "outside" in lines[0].lower()
    assert "OUTSIDE-SYMLINK-NAME" not in lines[0]
    assert str(canon_dir.parent) not in lines[0]


def test_reader_has_no_write_path_and_locked_source_is_unchanged(
    canon_dir, monkeypatch, caplog
):
    module_path = Path(canon.__file__)
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    forbid = {
        "write_text",
        "write_bytes",
        "write",
        "writelines",
        "unlink",
        "rename",
        "replace",
        "touch",
        "mkdir",
        "truncate",
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            assert func.attr not in forbid, func.attr
            if func.attr == "open":
                mode = node.args[0].value if node.args else "r"
                assert mode in ("r", "rb"), mode
        elif isinstance(func, ast.Name) and func.id == "open":
            mode = node.args[1].value if len(node.args) > 1 else "r"
            assert isinstance(mode, str) and set(mode) <= {"r", "b"}, mode

    path = canon_dir / "canon_panel.json"
    path.write_text(source_json([section()]), encoding="utf-8")
    monkeypatch.setattr(canon, "PANEL", path)
    before = path.read_bytes()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        source = canon.read_source(path)
        panel = canon.panel(path)
        answer = page_client(monkeypatch).get("/")

    assert answer.status_code == 200
    assert "canon-panel" not in answer.text
    assert "Locked Name" not in answer.text
    assert source is not None
    assert source["sections"][0]["status"] == "LOCKED"
    assert panel is not None
    assert panel["character"] == "Locked Name"
    assert path.read_bytes() == before


def test_only_locked_sections_are_settled_and_open_patch_is_not_shown(
    canon_dir, monkeypatch, caplog
):
    locked = section()
    open_patch = section(
        ident="BOOK-VACUA-0002",
        title="Open Patch Name",
        status="OPEN",
        owner_note="",
        body="Open patch action.",
    )
    path = canon_dir / "canon_panel.json"
    path.write_text(source_json([open_patch, locked]), encoding="utf-8")
    monkeypatch.setattr(canon, "PANEL", path)

    with caplog.at_level(logging.WARNING, logger="app.canon"):
        panel = canon.panel(path)
        answer = page_client(monkeypatch).get("/")

    assert panel is not None
    assert panel["character"] == "Locked Name"
    assert panel["action"] == "Locked action."
    assert answer.status_code == 200
    assert "canon-panel" not in answer.text
    assert "Locked Name" not in answer.text
    assert "Open Patch Name" not in answer.text
    assert "Open patch action." not in answer.text


def test_open_only_source_is_not_treated_as_settled(canon_dir, monkeypatch, caplog):
    open_note = section(title="Open Note Name", status="OPEN", owner_note="", body="Open note body.")
    path = canon_dir / "canon_panel.json"
    path.write_text(source_json([open_note]), encoding="utf-8")
    monkeypatch.setattr(canon, "PANEL", path)

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        panel = canon.panel(path)
        answer = page_client(monkeypatch).get("/")

    assert panel is None
    lines = canon_lines(caplog)
    assert len(lines) == 2
    assert all("canon_panel.json" in line for line in lines)
    assert all("LOCKED" in line for line in lines)
    assert all("Open Note Name" not in line for line in lines)
    assert answer.status_code == 200
    assert "canon-panel" not in answer.text
    assert "Open Note Name" not in answer.text


def test_patch_and_open_markers_in_panel_copy_are_refused(canon_dir, caplog):
    cases = [
        panel_data(status="OPEN"),
        panel_data(status="PATCH"),
        panel_data(patch="pending change"),
    ]
    for index, data in enumerate(cases):
        path = canon_dir / ("case_%d.json" % index)
        path.write_text(json.dumps(data), encoding="utf-8")
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="app.canon"):
            assert canon.panel(path) is None
        lines = canon_lines(caplog)
        assert len(lines) == 1
        assert path.name in lines[0]
        assert "OPEN" in lines[0] or "patch" in lines[0].lower()


def _missing_body():
    data = section()
    data.pop("body")
    return source_object([data])


@pytest.mark.parametrize(
    "data, problem",
    [
        (source_object([section(status="PATCH")]), "status"),
        (source_object([section(owner_note="")]), "owner_note"),
        (_missing_body(), "body"),
        (source_object([section(), section()]), "duplicate"),
        (source_object([section()], marker="WRONG-MARKER"), "marker"),
        (source_object([section()], version=True), "version"),
        (source_object([]), "LOCKED"),
    ],
)
def test_shared_source_shape_and_status_are_checked(
    canon_dir, caplog, data, problem
):
    path = canon_dir / "canon_source.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        assert canon.panel(path) is None
    lines = canon_lines(caplog)
    assert len(lines) == 1
    assert "canon_source.json" in lines[0]
    assert problem.lower() in lines[0].lower()


def test_markdown_shared_source_is_read_and_only_locked_is_settled(
    canon_dir, monkeypatch, caplog
):
    locked = section()
    open_note = section(
        ident="BOOK-VACUA-0002",
        title="Open Markdown Name",
        status="OPEN",
        owner_note="",
        body="Open markdown body.",
    )
    path = canon_dir / "canon_panel.md"
    path.write_text(markdown_source([open_note, locked]), encoding="utf-8")
    monkeypatch.setattr(canon, "PANEL", path)

    with caplog.at_level(logging.WARNING, logger="app.canon"):
        source = canon.read_source(path)
        panel = canon.panel(path)
        answer = page_client(monkeypatch).get("/")

    assert source is not None
    assert source["format"] == "markdown"
    assert [item["status"] for item in source["sections"]] == ["OPEN", "LOCKED"]
    assert panel is not None
    assert panel["character"] == "Locked Name"
    assert panel["action"] == "Locked action."
    assert answer.status_code == 200
    assert "canon-panel" not in answer.text
    assert "Locked Name" not in answer.text
    assert "Open Markdown Name" not in answer.text


@pytest.mark.parametrize(
    "payload",
    [
        {"character": "Bad\x07Name"},
        {"character": "Bad\u0000Name"},
        {"character": "Bad\ud800Name"},
        {"character": "Bad\u200bName"},
        {"action": "x" * 6000},
    ],
)
def test_hostile_panel_text_is_refused_plainly_and_never_crashes_page(
    canon_dir, monkeypatch, caplog, payload
):
    path = canon_dir / "canon_panel.json"
    path.write_text(json.dumps(panel_data(**payload)), encoding="utf-8")
    monkeypatch.setattr(canon, "PANEL", path)

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        panel = canon.panel(path)
        answer = page_client(monkeypatch).get("/")

    assert panel is None
    lines = canon_lines(caplog)
    assert len(lines) == 2
    assert all("canon_panel.json" in line for line in lines)
    assert all("Bad" not in line for line in lines)
    assert all("Traceback" not in line for line in lines)
    assert answer.status_code == 200
    assert "canon-panel" not in answer.text
    assert "Bad" not in answer.text
    assert "Traceback" not in answer.text
    assert str(canon_dir) not in lines[0]


@pytest.mark.parametrize(
    "body",
    [
        {"title": "Bad\x07Name"},
        {"title": "Bad\u0000Name"},
        {"title": "Bad\ud800Name"},
        {"body": "x" * 6000},
    ],
)
def test_hostile_shared_source_text_is_refused_and_never_crashes_page(
    canon_dir, monkeypatch, caplog, body
):
    data = section()
    data.update(body)
    path = canon_dir / "canon_panel.json"
    path.write_text(source_json([data]), encoding="utf-8")
    monkeypatch.setattr(canon, "PANEL", path)

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        source = canon.read_source(path)
        panel = canon.panel(path)
        answer = page_client(monkeypatch).get("/")

    assert source is None
    assert panel is None
    lines = canon_lines(caplog)
    assert len(lines) == 3
    assert all("canon_panel.json" in line for line in lines)
    assert all("Bad" not in line for line in lines)
    assert all("Traceback" not in line for line in lines)
    assert all(str(canon_dir) not in line for line in lines)
    assert answer.status_code == 200
    assert "canon-panel" not in answer.text
    assert "Bad" not in answer.text


def test_same_source_gives_same_page_bytes_on_every_read(
    canon_dir, monkeypatch, caplog
):
    first_locked = section(
        ident="BOOK-VACUA-0001", title="Locked Alpha", body="Alpha action."
    )
    second_locked = section(
        ident="BOOK-VACUA-0002", title="Locked Beta", body="Beta action."
    )
    path = canon_dir / "canon_panel.json"
    path.write_text(source_json([second_locked, first_locked]), encoding="utf-8")
    monkeypatch.setattr(canon, "PANEL", path)
    client = page_client(monkeypatch)

    with caplog.at_level(logging.WARNING, logger="app.canon"):
        first_bytes = client.get("/").content
        second_bytes = client.get("/").content
        first_panel = canon.panel(path)
        second_panel = canon.panel(path)

    import re
    assert re.sub(rb'nonce="[^"]*"', b'nonce=""', first_bytes) == re.sub(rb'nonce="[^"]*"', b'nonce=""', second_bytes)
    assert first_panel == second_panel
    assert first_panel is not None
    assert first_panel["character"] == "Locked Alpha"
    assert b"Locked Alpha" not in first_bytes
    assert b"Locked Beta" not in first_bytes

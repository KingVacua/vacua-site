"""The canon panel shows only when its data file is complete."""

import json

from fastapi.testclient import TestClient

from app import canon, main
from app.content import CONTENT


def write_panel(tmp_path, **overrides):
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
    path = tmp_path / "canon_panel.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def page(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    return TestClient(main.app).get("/")


def test_the_panel_is_hidden_without_a_file(monkeypatch, tmp_path):
    monkeypatch.setattr(canon, "CANON_DIR", tmp_path)
    monkeypatch.setattr(canon, "PANEL", tmp_path / "missing.json")
    answer = page(monkeypatch)
    assert answer.status_code == 200
    assert "canon-panel" not in answer.text
    assert 'action="/join"' in answer.text


def test_the_panel_shows_when_the_file_is_complete(monkeypatch, tmp_path):
    monkeypatch.setattr(canon, "CANON_DIR", tmp_path)
    monkeypatch.setattr(canon, "PANEL", write_panel(tmp_path))
    answer = page(monkeypatch)
    assert "canon-panel" in answer.text
    assert "Test Name" in answer.text
    assert "walks to the door" in answer.text
    assert CONTENT["home"]["canon"]["source_line"] in answer.text
    assert CONTENT["home"]["canon"]["image_slot"] in answer.text
    assert "characters/CHR-001.md" not in answer.text
    assert "KingVacua" not in answer.text
    assert "aaaaaaa" not in answer.text
    assert "github.com" not in answer.text


def test_the_panel_shows_an_image_when_given(monkeypatch, tmp_path):
    path = write_panel(tmp_path, image="/static/canon/name.png", image_alt="A doorway")
    monkeypatch.setattr(canon, "CANON_DIR", tmp_path)
    monkeypatch.setattr(canon, "PANEL", path)
    answer = page(monkeypatch)
    assert 'src="/static/canon/name.png"' in answer.text
    assert 'alt="A doorway"' in answer.text
    assert CONTENT["home"]["canon"]["image_slot"] not in answer.text


def test_an_incomplete_file_is_hidden(monkeypatch, tmp_path):
    path = write_panel(tmp_path, source={"repo": "KingVacua/VacuaInterval-Canon", "file": "x.md"})
    monkeypatch.setattr(canon, "CANON_DIR", tmp_path)
    monkeypatch.setattr(canon, "PANEL", path)
    assert "canon-panel" not in page(monkeypatch).text


def test_bad_json_is_hidden(monkeypatch, tmp_path):
    path = tmp_path / "canon_panel.json"
    path.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(canon, "CANON_DIR", tmp_path)
    monkeypatch.setattr(canon, "PANEL", path)
    assert "canon-panel" not in page(monkeypatch).text


def test_a_panel_needs_a_character_and_an_action(tmp_path):
    assert canon.panel(write_panel(tmp_path, character="   "), root=tmp_path) is None
    assert canon.panel(write_panel(tmp_path, action=""), root=tmp_path) is None


def test_a_panel_needs_the_source_commit(tmp_path):
    source = {"repo": "KingVacua/VacuaInterval-Canon", "file": "characters/CHR-001.md"}
    assert canon.panel(write_panel(tmp_path, source=source), root=tmp_path) is None

"""Tests for editable site content and the launch check."""
import copy
import importlib.util
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app import content as content_module, main

ROOT = Path(__file__).resolve().parent.parent
CONTENT_PATH = ROOT / "app" / "content.py"
SCRIPT = ROOT / "scripts" / "launch_check.py"


def load_launcher():
    spec = importlib.util.spec_from_file_location("launch_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


launcher = load_launcher()
CLEAN_SOURCE = re.sub(
    r"#\s*TODO[^\n]*",
    "# done",
    CONTENT_PATH.read_text(encoding="utf-8"),
)


def clean_content():
    return copy.deepcopy(content_module.CONTENT)


def test_a_page_renders_from_content(monkeypatch):
    changed = clean_content()
    changed["universe"]["heading"] = "A heading from the content file."
    monkeypatch.setitem(main.templates.env.globals, "content", changed)
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)

    answer = TestClient(main.app).get("/universe")

    assert answer.status_code == 200
    assert "A heading from the content file." in answer.text


def test_a_clean_content_set_passes():
    lines = []

    status = launcher.run(
        content=clean_content(), source_text=CLEAN_SOURCE, out=lines.append
    )

    assert status == 0, lines
    assert lines == ["PASS: content check ok"]


def test_current_content_has_no_marked_lines():
    lines = []

    status = launcher.run(out=lines.append)

    assert status == 0, lines
    assert lines == ["PASS: content check ok"]


def test_marked_line_fails():
    source = (
        "CONTENT = {\n"
        "    \"contact\": {\n"
        "        \"address\": \"contact@example.com\",  # TODO: replace before launch\n"
        "    },\n"
        "}\n"
    )
    lines = []

    status = launcher.run(
        content=clean_content(), source_text=source, out=lines.append
    )

    assert status == 1
    assert lines == ["FAIL: contact: address: marked line still present"]


def marked_source():
    text = CONTENT_PATH.read_text(encoding="utf-8")
    return text.replace(
        '        "address": "powellmonty13@gmail.com",',
        '        "address": "contact@example.com",  # TODO: replace before launch\n',
    )


def marked_content():
    content = clean_content()
    content["contact"]["address"] = "contact@example.com"
    return content


def test_a_marked_placeholder_address_is_a_banned_word():
    lines = []

    status = launcher.run(
        content=marked_content(),
        source_text=marked_source(),
        out=lines.append,
        allow_marked=True,
    )

    assert status == 1, lines
    assert "FAIL: contact: address: banned word: example.com" in lines
    assert "OPEN: contact: address: marked line still present" in lines


def test_a_missing_key_fails():
    content = clean_content()
    del content["universe"]["title"]
    lines = []

    status = launcher.run(
        content=content, source_text=CLEAN_SOURCE, out=lines.append
    )

    assert status == 1
    assert any(
        line.startswith("FAIL: universe: title:") and "missing" in line
        for line in lines
    ), lines


def test_an_empty_key_fails():
    content = clean_content()
    content["novel"]["heading"] = "   "
    lines = []

    status = launcher.run(
        content=content, source_text=CLEAN_SOURCE, out=lines.append
    )

    assert status == 1
    assert any(
        "FAIL: novel: heading: empty content key" in line for line in lines
    ), lines


def test_a_page_without_title_or_description_fails():
    content = clean_content()
    content["home"]["title"] = ""
    content["home"]["description"] = ""
    lines = []

    status = launcher.run(
        content=content, source_text=CLEAN_SOURCE, out=lines.append
    )

    assert status == 1
    assert any(
        line.startswith("FAIL: home: title:") and "page has no title" in line
        for line in lines
    ), lines
    assert any(
        line.startswith("FAIL: home: description:")
        and "page has no description" in line
        for line in lines
    ), lines


def test_a_banned_word_fails_with_page_and_key():
    content = clean_content()
    content["game"]["heading"] = "A workflow word."
    lines = []

    status = launcher.run(
        content=content, source_text=CLEAN_SOURCE, out=lines.append
    )

    assert status == 1
    assert any(
        line.startswith("FAIL: game: heading:") and "workflow" in line
        for line in lines
    ), lines


def test_launch_check_refuses_unreadable_trusted_proxy(monkeypatch):
    lines = []

    status = launcher.run(
        content=clean_content(),
        source_text=CLEAN_SOURCE,
        out=lines.append,
        trusted_proxy="perhaps",
    )

    assert status == 1
    assert (
        "FAIL: settings: VACUA_TRUSTED_PROXY: value must be yes, no, or a proxy address"
        in lines
    ), lines
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "10.0.0.1")
    lines.clear()
    assert launcher.run(
        content=clean_content(), source_text=CLEAN_SOURCE, out=lines.append
    ) == 0
    assert lines == ["PASS: content check ok"]


def test_allow_marked_still_fails_on_another_problem():
    content = marked_content()
    content["game"]["heading"] = "A workflow word."
    lines = []

    status = launcher.run(
        content=content,
        source_text=marked_source(),
        out=lines.append,
        allow_marked=True,
    )

    assert status == 1, lines
    assert any("banned word: workflow" in line for line in lines), lines
    assert any(line.startswith("OPEN: ") for line in lines), lines


def test_a_banned_word_in_a_plain_response_fails():
    content = clean_content()
    content["responses"]["health_down"] = "database unavailable"
    lines = []

    status = launcher.run(
        content=content, source_text=CLEAN_SOURCE, out=lines.append
    )

    assert status == 1, lines
    assert any(
        line.startswith("FAIL: services:") and "banned word: database" in line
        for line in lines
    ), lines

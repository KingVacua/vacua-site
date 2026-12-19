"""Adversarial tests for canon, human, sample report and public copy checks."""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import canon, human, main, sample_report, store

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "public_words_check.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("public_words_check_copy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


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


def write_panel(tmp_path, **overrides):
    path = tmp_path / "canon_panel.json"
    path.write_text(json.dumps(panel_data(**overrides)), encoding="utf-8")
    return path


def canon_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "app.canon"]


def human_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "app.human"]


# Canon input handling


def test_missing_canon_file_hides_panel_with_one_plain_line(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="app.canon"):
        result = canon.panel(tmp_path / "missing.json", root=tmp_path)

    assert result is None
    lines = canon_lines(caplog)
    assert len(lines) == 1
    assert "\n" not in lines[0]
    assert str(tmp_path) not in lines[0]


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"   ",
        b"{not json",
        b"\xff\xfe\x00bad",
        b"[]",
        b'"text"',
        b"123",
        b"null",
        (json.dumps(panel_data()) + " " * 70000).encode(),
    ],
)
def test_bad_canon_files_hide_panel_with_one_plain_line(tmp_path, caplog, raw):
    path = tmp_path / "canon_panel.json"
    path.write_bytes(raw)

    with caplog.at_level(logging.WARNING, logger="app.canon"):
        result = canon.panel(path, root=tmp_path)

    assert result is None
    lines = canon_lines(caplog)
    assert len(lines) == 1


def test_canon_bad_path_arguments_are_refused_plainly(tmp_path, caplog):
    directory = tmp_path / "folder"
    directory.mkdir()
    for bad in (123, [], {}, b"bytes", True, directory):
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="app.canon"):
            assert canon.panel(bad, root=tmp_path) is None
        assert len(canon_lines(caplog)) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"character": "   "},
        {"action": ""},
        {"character": 7},
        {"action": ["x"]},
        {"caption": 12},
        {"image": ["/static/x.png"]},
        {"character": "x" * 121},
        {"action": "x" * 501},
        {"caption": "x" * 301},
        {"character": "Name\nwith newline"},
        {"action": "Line\x00break"},
        {"image": "javascript:alert(1)"},
        {"image": "https://example.org/pic.png"},
        {"image": "/static/../secret.png"},
        {"image": "/static/canon/name.png"},
        {"image": "/static/canon/name.png", "image_alt": ""},
        {"source": "bad"},
        {"source": []},
        {
            "source": {
                "repo": "not a repo",
                "file": "characters/CHR-001.md",
                "commit": "a" * 40,
            }
        },
        {
            "source": {
                "repo": "KingVacua/VacuaInterval-Canon",
                "file": "../secret.md",
                "commit": "a" * 40,
            }
        },
        {
            "source": {
                "repo": "KingVacua/VacuaInterval-Canon",
                "file": "characters/CHR-001.md",
                "commit": "abc123",
            }
        },
        {
            "source": {
                "repo": "KingVacua/VacuaInterval-Canon",
                "file": "characters/CHR-001.md",
                "commit": "g" * 40,
            }
        },
    ],
)
def test_bad_canon_values_hide_panel_with_one_plain_line(
    tmp_path, caplog, overrides
):
    path = write_panel(tmp_path, **overrides)

    with caplog.at_level(logging.WARNING, logger="app.canon"):
        result = canon.panel(path, root=tmp_path)

    assert result is None
    lines = canon_lines(caplog)
    assert len(lines) == 1
    assert "Traceback" not in lines[0]


def test_canon_keeps_story_text_unchanged_and_returns_clean_order(tmp_path):
    path = write_panel(
        tmp_path,
        character="  Test Name  ",
        action="Test Name walks—quietly—to the door.",
        image="/static/canon/name.png",
        image_alt="A doorway",
        caption="First look",
    )

    result = canon.panel(path, root=tmp_path)

    assert result is not None
    assert result["character"] == "Test Name"
    assert result["action"] == "Test Name walks—quietly—to the door."
    assert result["caption"] == "First look"
    assert list(result) == [
        "character",
        "action",
        "image",
        "image_alt",
        "caption",
        "source",
    ]
    assert list(result["source"]) == ["repo", "file", "commit"]


def test_canon_free_text_is_html_escaped_on_the_public_page(
    monkeypatch, tmp_path, caplog
):
    path = write_panel(
        tmp_path,
        character="<script>alert(1)</script>",
        action='<img src=x onerror="alert(2)">',
        image="/static/canon/name.png",
        image_alt='quote " onerror="alert(3)',
        caption="<b>caption</b>",
    )
    monkeypatch.setattr(canon, "CANON_DIR", tmp_path)
    monkeypatch.setattr(canon, "PANEL", path)
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)

    answer = TestClient(main.app).get("/")

    assert answer.status_code == 200
    assert "<script>alert(1)</script>" not in answer.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in answer.text
    assert '<img src=x onerror="alert(2)">' not in answer.text
    assert "&lt;img src=x onerror=" in answer.text
    assert "<b>caption</b>" not in answer.text
    assert "&lt;b&gt;caption&lt;/b&gt;" in answer.text
    assert 'onerror="alert(3)' not in answer.text


def test_canon_page_with_bad_file_still_loads_with_plain_log(
    monkeypatch, tmp_path, caplog
):
    bad = tmp_path / "canon_panel.json"
    bad.write_bytes(b"\xff\xfe bad")
    monkeypatch.setattr(canon, "CANON_DIR", tmp_path)
    monkeypatch.setattr(canon, "PANEL", bad)
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)

    with caplog.at_level(logging.WARNING, logger="app.canon"):
        answer = TestClient(main.app).get("/")

    assert answer.status_code == 200
    assert "canon-panel" not in answer.text
    assert "Traceback" not in answer.text
    assert len(canon_lines(caplog)) == 1


# Human form check input handling


@pytest.fixture
def human_env(monkeypatch):
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_FORM_MIN_SECONDS", "2")
    monkeypatch.setattr(store, "_now", lambda: now)
    return now


@pytest.mark.parametrize(
    "scope",
    ["", "BAD", "has space", "waitlist\n", 123, None, [], "a" * 100, "é"],
)
def test_human_form_token_bad_scope_is_refused_plainly(human_env, caplog, scope):
    with caplog.at_level(logging.WARNING, logger="app.human"):
        token = human.form_token(scope)

    assert token == ""
    lines = human_lines(caplog)
    assert len(lines) == 1
    assert "\n" not in lines[0]


@pytest.mark.parametrize(
    "now",
    [True, False, "now", [], {}, object(), float("nan"), float("inf"), -1, 10**20],
)
def test_human_form_token_bad_time_is_refused_plainly(human_env, caplog, now):
    with caplog.at_level(logging.WARNING, logger="app.human"):
        token = human.form_token("waitlist", now=now)

    assert token == ""
    lines = human_lines(caplog)
    assert len(lines) == 1


@pytest.mark.parametrize(
    "token",
    [
        None,
        123,
        True,
        b"bytes",
        [],
        {},
        "",
        "!!!",
        "not a token",
        "é" * 20,
        "a" * 10000,
        "A" * 1000 + "|" + "B" * 1000,
    ],
)
def test_human_opened_at_bad_tokens_return_none_without_crash(
    human_env, caplog, token
):
    with caplog.at_level(logging.WARNING, logger="app.human"):
        assert human._opened_at(token, "waitlist") is None
    lines = human_lines(caplog)
    assert len(lines) == 1
    assert "\n" not in lines[0]


def test_human_tampered_wrong_scope_and_bad_stamps_fail(human_env):
    token = human.form_token("waitlist", now=1767268800)
    assert token
    assert human._opened_at(token + "x", "waitlist") is None
    assert human._opened_at(token, "request") is None
    assert human._opened_at(token, 123) is None
    assert human._opened_at(token, "") is None
    payloads = [
        "form|waitlist|-5",
        "form|waitlist|not-a-date",
        "form|waitlist|999999999999999999999",
        "wrong|waitlist|1767268800",
        "form|waitlist|1767268800|extra",
    ]
    for payload in payloads:
        raw = payload + "|" + human._sign(payload)
        bad = human.base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")
        assert human._opened_at(bad, "waitlist") is None, payload


@pytest.mark.parametrize(
    "form",
    [
        None,
        123,
        "text",
        [],
        [("person_check", "blue")],
        {},
        {"person_check": "red"},
        {"person_check": 123},
        {"person_check": b"blue"},
        {"person_check": "blue"},
        {"person_check": "blue", "form_started": None},
        {"person_check": "blue", "form_started": 123},
        {"person_check": "blue", "form_started": b"x"},
        {"person_check": "blue", "form_started": "x" * 10000},
        {"person_check": "x" * 10000, "form_started": "x"},
    ],
)
def test_human_check_bad_forms_return_false_without_traceback(
    human_env, caplog, form
):
    with caplog.at_level(logging.WARNING, logger="app.human"):
        assert human.is_human("waitlist", form) is False
    assert len(human_lines(caplog)) <= 1


def test_human_check_bad_scope_returns_false_without_traceback(human_env, caplog):
    token = human.form_token("waitlist", now=1767268700)
    with caplog.at_level(logging.WARNING, logger="app.human"):
        for scope in (None, 123, "", "BAD", "a" * 100, "waitlist\n"):
            assert human.is_human(scope, {"person_check": "blue", "form_started": token}) is False
    assert len(human_lines(caplog)) >= 1


def test_human_check_valid_too_soon_wrong_answer_and_future_token(
    human_env, caplog
):
    now = human_env.timestamp()
    good = human.form_token("waitlist", now=now - 10)
    soon = human.form_token("waitlist", now=now)
    future = human.form_token("waitlist", now=now + 60)
    form = {"person_check": " Blue ", "form_started": good}

    assert human.is_human("waitlist", form) is True
    assert human.is_human(
        "waitlist", {"person_check": "blue", "form_started": soon}
    ) is False
    assert human.is_human(
        "waitlist", {"person_check": "red", "form_started": good}
    ) is False
    assert human.is_human(
        "waitlist", {"person_check": "blue", "form_started": future}
    ) is False
    assert human.is_human(
        "request", {"person_check": "blue", "form_started": good}
    ) is False
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.human"):
        human.is_human("waitlist", None)
    lines = human_lines(caplog)
    assert len(lines) == 1
    assert "\n" not in lines[0]


def test_human_form_token_accepts_plain_ascii_scope_and_numeric_time(human_env):
    token = human.form_token("request", now=1767268800.9)
    assert isinstance(token, str) and token
    assert human._opened_at(token, "request") == 1767268800
    assert human.is_human(
        "request", {"person_check": "blue", "form_started": token}
    ) is False  # token is older than the fixed test clock


# Sample report data validation and escaping


def report_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "app.sample_report"]


def test_sample_report_validates_and_returns_sorted_copy_without_editing_source():
    before = copy.deepcopy(sample_report.SAMPLE_REPORT)

    first = sample_report.validate()
    second = sample_report.validate()

    assert first == second
    assert sample_report.SAMPLE_REPORT == before
    assert list(first["checks"]) == sorted(before["checks"])
    assert [item["level"] for item in first["counts"]] == [
        "High",
        "Medium",
        "Low",
        "Total",
    ]
    assert [item["level"] for item in first["findings"]] == [
        "High",
        "Medium",
        "Low",
    ]
    assert first["checked"] == before["checked"]
    assert first["fix_first"] == before["fix_first"]


def _bad_sample_report(overrides):
    data = copy.deepcopy(sample_report.SAMPLE_REPORT)
    data.update(overrides)
    return data


@pytest.mark.parametrize(
    "raw",
    [
        {},
        [],
        "text",
        123,
        True,
        b"\xff\xfe",
        b"",
        b"{bad json",
        b"[]",
        json.dumps(sample_report.SAMPLE_REPORT).encode() + b" " * 100000,
        _bad_sample_report({"checks": "not a list"}),
        _bad_sample_report({"checks": []}),
        _bad_sample_report({"checks": ["ok", 12]}),
        _bad_sample_report({"checks": ["x" * 600]}),
        _bad_sample_report({"checks": ["bad\nline"]}),
        _bad_sample_report({"checked": ""}),
        _bad_sample_report({"checked": 12}),
        _bad_sample_report({"checked": "x" * 400}),
        _bad_sample_report({"checked": "Scan date: 2026-12-16."}),
        _bad_sample_report({"fix_first": "Fix first on 2026/12/16."}),
        _bad_sample_report({"counts": "bad"}),
        _bad_sample_report({"counts": []}),
        _bad_sample_report({"counts": ({"level": "High", "count": True},)}),
        _bad_sample_report(
            {"counts": ({"level": "High", "count": -1}, {"level": "Total", "count": -1})}
        ),
        _bad_sample_report(
            {"counts": ({"level": "High", "count": 1}, {"level": "Total", "count": 2})}
        ),
        _bad_sample_report(
            {
                "counts": (
                    {"level": "High", "count": 1},
                    {"level": "High", "count": 1},
                    {"level": "Total", "count": 2},
                )
            }
        ),
        _bad_sample_report(
            {"counts": ({"level": "Urgent", "count": 1}, {"level": "Total", "count": 1})}
        ),
        _bad_sample_report({"counts": ({"level": "Total", "count": 1},)}),
        _bad_sample_report({"findings": "bad"}),
        _bad_sample_report({"findings": []}),
        _bad_sample_report({"findings": ({"level": "High"},)}),
        _bad_sample_report(
            {
                "findings": (
                    {
                        "level": "Urgent",
                        "file": "1",
                        "line": 1,
                        "title": "Bad level",
                    },
                )
            }
        ),
        _bad_sample_report(
            {
                "findings": (
                    {
                        "level": "High",
                        "file": "app/sample.py",
                        "line": 1,
                        "title": "Bad file",
                    },
                )
            }
        ),
        _bad_sample_report(
            {
                "findings": (
                    {"level": "High", "file": "1", "line": True, "title": "Bad line"},
                )
            }
        ),
        _bad_sample_report(
            {
                "findings": (
                    {"level": "High", "file": "1", "line": 0, "title": "Bad line"},
                )
            }
        ),
        _bad_sample_report(
            {
                "findings": (
                    {"level": "High", "file": "1", "line": 10**20, "title": "Big line"},
                )
            }
        ),
        _bad_sample_report(
            {
                "findings": (
                    {"level": "High", "file": "1", "line": 1, "title": ""},
                )
            }
        ),
        _bad_sample_report(
            {
                "findings": (
                    {"level": "High", "file": "1", "line": 1, "title": "x" * 400},
                )
            }
        ),
        _bad_sample_report({"fix_first": ""}),
        _bad_sample_report({"fix_first": 12}),
        _bad_sample_report({"clean_findings": ""}),
        _bad_sample_report({"clean_fix": ""}),
        _bad_sample_report({"monthly_line": ""}),
        _bad_sample_report({"monthly_line": "x" * 1200}),
        _bad_sample_report({"extra": "x" * 1000, "checked": "Automation files read: 6."}),
    ],
)
def test_bad_sample_report_data_gives_one_plain_value_error(raw):
    with pytest.raises(ValueError) as caught:
        sample_report.validate(raw)

    message = str(caught.value)
    assert message
    assert "\n" not in message
    assert len(message) <= 160
    assert "Traceback" not in message


def test_bad_sample_report_report_returns_safe_copy_and_one_plain_line(caplog):
    bad = _bad_sample_report({"counts": "bad"})

    with caplog.at_level(logging.WARNING, logger="app.sample_report"):
        result = sample_report.report(bad)

    assert isinstance(result, dict)
    assert result["checks"] == ()
    assert result["counts"] == ()
    assert result["findings"] == ()
    assert result["checked"] == ""
    lines = report_lines(caplog)
    assert len(lines) == 1
    assert "\n" not in lines[0]
    assert "bad" not in lines[0]


def test_sample_report_page_handles_corrupt_data_with_plain_log(
    monkeypatch, caplog
):
    monkeypatch.setattr(sample_report, "SAMPLE_REPORT", _bad_sample_report({"counts": "bad"}))
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)

    with caplog.at_level(logging.WARNING, logger="app.sample_report"):
        answer = TestClient(main.app).get("/sample-report")

    assert answer.status_code == 200
    assert "Traceback" not in answer.text
    assert "bad" not in answer.text
    assert len(report_lines(caplog)) == 1


def test_sample_report_free_text_is_html_escaped_on_the_public_page(
    monkeypatch, caplog
):
    data = copy.deepcopy(sample_report.SAMPLE_REPORT)
    data["checks"] = ("<script>alert(1)</script>",)
    data["checked"] = "<img src=x onerror=alert(2)>"
    data["counts"] = (
        {"level": "High", "count": 1},
        {"level": "Medium", "count": 0},
        {"level": "Low", "count": 0},
        {"level": "Total", "count": 1},
    )
    data["findings"] = (
        {
            "level": "High",
            "file": "1",
            "line": 1,
            "title": "<b>bad title</b>",
        },
    )
    data["fix_first"] = "<i>fix</i>"
    data["clean_findings"] = "<u>clean</u>"
    data["clean_fix"] = "<em>clean fix</em>"
    data["monthly_line"] = "<strong>monthly</strong>"
    monkeypatch.setattr(sample_report, "SAMPLE_REPORT", data)
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)

    answer = TestClient(main.app).get("/sample-report")

    assert answer.status_code == 200
    for raw in (
        "<script>alert(1)</script>",
        "<img src=x onerror=alert(2)>",
        "<b>bad title</b>",
        "<i>fix</i>",
        "<u>clean</u>",
        "<em>clean fix</em>",
        "<strong>monthly</strong>",
    ):
        assert raw not in answer.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in answer.text
    assert "&lt;b&gt;bad title&lt;/b&gt;" in answer.text
    assert "&lt;i&gt;fix&lt;/i&gt;" in answer.text


# Public copy leak checks


@pytest.mark.parametrize(
    "leak",
    [
        "https://gitlab.com/org/private-repo",
        "git@github.com:KingVacua/private-repo.git",
        "app/canon.py",
        "characters/CHR-001.md",
        "/home/owner/secret.txt",
        "abcdef1234567",
        "a" * 40,
        "CHR-001",
        "REQ_12345",
        "PR #12",
        "ticket 42",
        "Jermont",
        "Buffy",
        "Freebuff",
        "Apollyon",
        "acme/widgets",
        "Stocks-Financial",
        "KingVacua",
        "internal note",
    ],
)
def test_leaks_fail_on_canon_and_sample_report_pages_and_name_page(leak):
    html = "<!doctype html><html><body><p>%s</p></body></html>" % leak
    for page_name in ("page: canon panel", "page: sample report"):
        findings = checker.scan([(page_name, html)])
        assert findings, leak
        assert all(item.startswith(page_name + ": ") for item in findings), findings


def test_sample_report_leaks_on_real_route_label_are_checked():
    findings = checker.scan(
        [("http: /sample-report", "<p>2026-12-16 and a short note</p>")]
    )
    assert any("http: /sample-report:" in item and "key" not in item for item in findings), findings
    assert any(item.endswith(": note") for item in findings), findings
    assert any("date" in item for item in findings), findings


def test_public_words_command_names_page_and_leak():
    lines = []
    status = checker.main(
        pages=[("page: sample report", "<p>https://gitlab.com/org/private-repo</p>")],
        out=lines.append,
    )

    assert status == 1
    assert lines and all(line.startswith("FAIL: page: sample report:") for line in lines), lines


def test_public_words_render_includes_real_canon_panel_when_present(
    monkeypatch, tmp_path
):
    path = write_panel(
        tmp_path,
        character="Leak github.com/KingVacua/private",
    )
    monkeypatch.setattr(canon, "CANON_DIR", tmp_path)
    monkeypatch.setattr(canon, "PANEL", path)

    pages = dict(checker.render_public_pages(strict=True))

    leaking = [
        name
        for name, html in pages.items()
        if "canon panel" in name and "Leak" in html
    ]
    assert leaking, list(pages)
    for name in leaking:
        assert any(
            item.startswith(name + ": ") and "github.com" in item.lower()
            for item in checker.scan([(name, pages[name])])
        )


def test_corrupt_canon_file_fails_public_words_check_and_names_page(
    monkeypatch, tmp_path
):
    bad = tmp_path / "canon_panel.json"
    bad.write_bytes(b"\xff\xfe bad")
    monkeypatch.setattr(canon, "CANON_DIR", tmp_path)
    monkeypatch.setattr(canon, "PANEL", bad)
    lines = []

    status = checker.main(out=lines.append)

    assert status == 1
    assert any("page: canon panel" in line for line in lines), lines
    assert any("canon data is not valid" in line for line in lines), lines


def test_corrupt_sample_report_fails_public_words_check_and_names_page(
    monkeypatch
):
    monkeypatch.setattr(
        sample_report, "SAMPLE_REPORT", _bad_sample_report({"counts": "bad"})
    )
    lines = []

    status = checker.main(out=lines.append)

    assert status == 1
    assert any("page: sample report" in line for line in lines), lines
    assert any("sample report data is not valid" in line for line in lines), lines

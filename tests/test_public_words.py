"""Tests for the public words checker."""
import copy
import html
import importlib.util
import subprocess
import sys
from pathlib import Path

from app.content import CONTENT
from app.sample_report import SAMPLE_REPORT

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "public_words_check.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("public_words_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()

CLEAN_PAGE = """<!doctype html>
<html>
<body>
  <p>VacuaInterval</p>
  <p>From the canon of VacuaInterval.</p>
  <p>I could not send the email. Try again later.</p>
  <p>The list opens soon. Try again later.</p>
  <form method="post" action="/join">
    <label for="email">Your email</label>
    <input id="email" name="email" type="email" required>
  </form>
  <a href="/leave?token=abcDEF012345_-xyz">Remove my email</a>
</body>
</html>
"""


def test_a_clean_page_passes():
    assert checker.find_banned_words(CLEAN_PAGE) == []
    assert checker.scan([("Clean page", CLEAN_PAGE)]) == []


def test_each_banned_word_fails_and_names_its_page():
    page_name = "Page under test"
    for word in checker.BANNED_WORDS:
        damaged = "<!doctype html><html><body><p>%s</p></body></html>" % html.escape(word)
        findings = checker.scan([(page_name, damaged)])
        assert findings, word
        assert all(item.startswith(page_name + ": ") for item in findings), findings
        assert any(word.lower() in item.lower() for item in findings), (word, findings)


def test_raw_leave_path_as_text_fails():
    damaged = '<a href="/leave?token=abc">/leave?token=abc</a>'

    findings = checker.scan([("Signup link", damaged)])

    assert any("Signup link" in item and "token=" in item for item in findings), findings


def test_the_command_names_a_failing_page_and_word():
    lines = []

    status = checker.main(
        pages=[("Page under test", "<p>github.com</p>")],
        out=lines.append,
    )

    assert status == 1
    assert lines == ["FAIL: Page under test: github.com"]


def test_the_checker_covers_every_public_page_and_state():
    names = [name for name, _ in checker.render_public_pages()]
    for expected in (
        "page: form",
        "page: confirmed",
        "page: universe",
        "page: novel",
        "page: game",
        "page: workforce",
        "page: services",
        "page: services sample",
        "page: sample report",
        "page: privacy",
        "page: contact",
        "page: 404",
        "signup link: check email",
        "leave result: removed",
        "leave result: invalid",
    ):
        assert expected in names


def test_the_checker_covers_every_request_response_state():
    names = [name for name, _ in checker.response_text_states()]
    assert names[0] == "services response: sent"
    for key in (
        "name",
        "email",
        "repository",
        "too_long",
        "bad_form",
        "too_many",
        "too_big",
        "unavailable",
    ):
        assert "services response: %s" % key in names
    assert "signup response: too_long" in names
    for key in (
        "too_many",
        "too_big",
        "bad_form",
        "owner_wait",
        "health_ok",
        "health_down",
    ):
        assert "response: %s" % key in names
    assert "security contact" in names


def test_a_banned_word_in_a_plain_response_fails():
    content = copy.deepcopy(CONTENT)
    content["responses"]["health_down"] = "database unavailable"

    findings = checker.scan(checker.response_text_states(content))

    assert any(
        item.startswith("response: health_down:") and "database" in item.lower()
        for item in findings
    ), findings


def test_a_banned_word_on_a_new_page_names_the_page_and_word():
    findings = checker.scan([("page: contact", "<p>workflow</p>")])

    assert findings == ["page: contact: workflow"]


def test_sample_report_check_fails_on_repository_name():
    findings = checker.scan([("page: sample report", "<p>Stocks-Financial</p>")])

    assert any("Stocks-Financial" in item for item in findings), findings


def test_sample_report_check_fails_on_workflow_file_name():
    findings = checker.scan([("page: sample report", "<p>ci.yml</p>")])

    assert any(".yml" in item or "ci.yml" in item for item in findings), findings


def test_sample_report_check_fails_on_token_key_path_and_owner_note():
    for word in (
        "ghp_abcdefghijklmnop",
        "api key",
        "app/sample_report.py",
        "Decision",
        "key",
        "Fixed",
    ):
        findings = checker.scan(
            [("page: sample report", "<p>%s</p>" % html.escape(word))]
        )
        assert findings, word


def test_sample_report_leak_in_data_is_caught():
    env = checker.template_env()
    html = env.get_template("sample_report.html").render(
        sample_report={**SAMPLE_REPORT, "checked": "The scan read Stocks-Financial."}
    )

    findings = checker.scan([("page: sample report", html)])

    assert any("Stocks-Financial" in item for item in findings), findings


def test_every_public_template_state_is_clean():
    answer = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stdout.startswith("PASS:"), answer.stdout
    assert "FAIL" not in answer.stdout


def test_banned_token_and_key_header_patterns_fail():
    for sample in (
        "ghp_abcdefghijklmnop",
        "github_pat_abcdefghijklmnop",
        "re_abcdefghijklmnop",
        "sk-abcdefghijklmnop",
        "Bearer abcdefghijklmnop",
    ):
        findings = checker.find_banned_words("<p>%s</p>" % html.escape(sample))
        assert "token" in findings, (sample, findings)
    key_findings = checker.find_banned_words(
        "<p>-----BEGIN RSA BLOCK-----</p>"
    )
    assert "key" in key_findings, key_findings


def test_sample_report_extra_note_word_fails():
    findings = checker.scan([("page: sample report", "<p>a short note</p>")])
    assert any(item.endswith(": note") for item in findings), findings

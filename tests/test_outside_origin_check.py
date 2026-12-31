"""Tests for the outside-origin resource check."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "outside_origin_check.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("outside_origin_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


def test_one_outside_script_fails_and_names_page_and_url():
    page = (
        "page: test",
        "<!doctype html><html><body>"
        '<script src="https://evil.example/x.js"></script>'
        "</body></html>",
    )
    findings = checker.scan([page])

    assert findings
    assert any("page=page: test" in item for item in findings)
    assert any("url=https://evil.example/x.js" in item for item in findings)


def test_one_outside_style_font_and_image_fail():
    html = (
        "<!doctype html><html><body>"
        '<link rel="stylesheet" href="https://evil.example/x.css">'
        '<link rel="preload" as="font" href="https://evil.example/x.woff2">'
        '<img src="https://evil.example/x.png" alt="x">'
        "</body></html>"
    )
    findings = checker.scan([("page: test", html)])

    assert len(findings) == 3
    assert any("x.css" in item for item in findings)
    assert any("x.woff2" in item for item in findings)
    assert any("x.png" in item for item in findings)


def test_same_origin_resources_pass():
    html = (
        "<!doctype html><html><body>"
        '<script src="/static/theme.js?v=abc"></script>'
        '<link rel="stylesheet" href="/static/style.css?v=abc">'
        '<img src="/static/uo-logo.jpg" alt="x">'
        "</body></html>"
    )
    findings = checker.scan([("page: test", html)])

    assert findings == []


def test_data_and_protocol_relative_urls_fail():
    html = (
        "<!doctype html><html><body>"
        '<img src="data:image/png;base64,AAAA">'
        '<script src="//evil.example/x.js"></script>'
        "</body></html>"
    )
    findings = checker.scan([("page: test", html)])

    assert len(findings) == 2


def test_the_command_passes_on_the_real_site():
    answer = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stdout.strip().splitlines()[0].startswith("PASS:")
    assert "FAIL" not in answer.stdout

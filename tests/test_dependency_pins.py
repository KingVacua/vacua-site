"""Tests for bounded dependency ranges in the requirements files."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _requirements(name: str) -> list[tuple[int, str]]:
    lines = []
    for number, raw in enumerate(
        (ROOT / name).read_text(encoding="utf-8").splitlines(), 1
    ):
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        lines.append((number, line))
    return lines


def test_every_requirement_is_exact_or_has_an_upper_bound():
    for name in ("requirements.txt", "requirements-dev.txt"):
        lines = _requirements(name)
        assert lines, name
        for number, line in lines:
            assert "==" in line or "<" in line, (name, number, line)


def test_runtime_and_dev_dependency_names_are_unchanged():
    expected_runtime = [
        "cryptography",
        "fastapi",
        "uvicorn[standard]",
        "jinja2",
        "psycopg[binary]",
        "python-multipart",
    ]
    expected_dev = ["pytest", "httpx", "playwright"]

    runtime = [line for _number, line in _requirements("requirements.txt")]
    dev = [line for _number, line in _requirements("requirements-dev.txt")]

    assert [line.split(">=", 1)[0].split("==", 1)[0] for line in runtime] == expected_runtime
    assert [line.split(">=", 1)[0].split("==", 1)[0] for line in dev] == expected_dev
    assert any(
        line.startswith("python-multipart>=0.0.9,<") for line in runtime
    )
    assert any(line.startswith("cryptography>=43,<") for line in runtime)

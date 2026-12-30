"""Tests for pinned dependency versions with hashes in the requirements files."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _top_level_requirements(name: str) -> list[str]:
    lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
    result: list[str] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].split("#", 1)[0].strip()
        if not stripped or stripped.startswith("-"):
            i += 1
            continue
        # Collect the stanza until the via comment.
        stanza = [stripped]
        i += 1
        while i < len(lines) and "# via" not in lines[i]:
            part = lines[i].split("#", 1)[0].strip()
            if part:
                stanza.append(part)
            i += 1
        via = lines[i].strip() if i < len(lines) else ""
        i += 1
        package_line = stanza[0]
        if "-r requirements" in via:
            result.append(package_line)
    return result


def test_every_requirement_is_pinned_exactly_with_hashes():
    for name in ("requirements.txt", "requirements-dev.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "--hash=sha256:" in text, name
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            assert "==" in line, (name, line)
            assert ">=" not in line and "<=" not in line, (name, line)
            assert "<" not in line and ">" not in line, (name, line)


def test_runtime_and_dev_dependency_names_are_unchanged():
    expected_runtime = [
        "cryptography",
        "fastapi",
        "uvicorn[standard]",
        "jinja2",
        "psycopg[binary]",
        "python-multipart",
    ]
    expected_dev_extras = ["pytest", "httpx", "playwright"]

    runtime = [line.split(">=", 1)[0].split("==", 1)[0] for line in _top_level_requirements("requirements.txt")]
    dev_extras = [
        line.split(">=", 1)[0].split("==", 1)[0]
        for line in _top_level_requirements("requirements-dev.txt")
        if any(line.startswith(f"{name}==") for name in expected_dev_extras)
    ]

    assert sorted(runtime) == sorted(expected_runtime)
    assert sorted(dev_extras) == sorted(expected_dev_extras)
    assert all(line.startswith("cryptography==50.") for line in _top_level_requirements("requirements.txt") if line.startswith("cryptography=="))
    assert any(line.startswith("python-multipart==") for line in _top_level_requirements("requirements.txt"))

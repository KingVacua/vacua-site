import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main


def test_release_check_catches_planted_leak(tmp_path):
    secret = "planted secret phrase"
    digest = hashlib.sha256(secret.lower().encode("utf-8")).hexdigest()
    allowlist = tmp_path / "allowlist.json"
    allowlist.write_text(
        json.dumps({"version": 1, "terms": [{"hash": digest, "length": len(secret)}]}),
        encoding="utf-8",
    )
    leak_file = tmp_path / "leak.txt"
    leak_file.write_text("this file has a planted secret phrase inside\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "scripts/trade_secret_check.py", "--root", str(tmp_path), "--allowlist", str(allowlist)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert str(leak_file) in result.stdout or str(leak_file) in result.stderr
    assert secret not in result.stdout
    assert secret not in result.stderr


def test_release_check_passes_on_clean_tree():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/trade_secret_check.py"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_no_public_route_serves_private_folder():
    client = TestClient(main.app)
    for path in ("/private/trade_secrets.json", "/.private/trade_secrets.json", "/private/", "/private"):
        response = client.get(path)
        assert response.status_code in (404, 405), (path, response.status_code)

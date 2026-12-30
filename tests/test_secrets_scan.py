import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_secrets_scan_catches_planted_secret(tmp_path):
    secret = "planted-env-secret-value-123456"
    (tmp_path / "leak.txt").write_text(f"token = \"{secret}\"\n", encoding="utf-8")
    env = dict(os.environ, VACUA_SECRET_KEY=secret)
    result = subprocess.run(
        [sys.executable, "scripts/secrets_scan.py", "--root", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode != 0
    assert "leak.txt" in (result.stdout + result.stderr)
    assert secret not in (result.stdout + result.stderr)


def test_secrets_scan_passes_on_clean_tree():
    result = subprocess.run(
        [sys.executable, "scripts/secrets_scan.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr

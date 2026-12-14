import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

APP_ENV = (
    "VACUA_SECRET_KEY",
    "VACUA_EMAIL_SENDER",
    "VACUA_EMAIL_PROVIDER",
    "RESEND_API_KEY",
    "VACUA_BASE_URL",
)


@pytest.fixture(autouse=True)
def clean_app_env(monkeypatch):
    """No test inherits a real key or sender. Each test sets what it needs."""
    for name in APP_ENV:
        monkeypatch.delenv(name, raising=False)

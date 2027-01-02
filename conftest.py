import os
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

# Let modules that import app.main load during collection. The autouse fixture
# removes these before each test, so each test still sets what it needs.
for _name, _value in {
    "DATABASE_URL": "sqlite:///:memory:",
    "VACUA_SECRET_KEY": "test-key-0123456789abcdef",
    "VACUA_EMAIL_SENDER": "hello@example.com",
    "RESEND_API_KEY": "re_test",
}.items():
    os.environ.setdefault(_name, _value)

APP_ENV = (
    "DATABASE_URL",
    "VACUA_SECRET_KEY",
    "VACUA_EMAIL_SENDER",
    "VACUA_EMAIL_PROVIDER",
    "VACUA_REQUEST_EMAIL",
    "VACUA_EMAIL_LOG",
    "VACUA_OWNER_TOKEN",
    "RESEND_API_KEY",
    "VACUA_BASE_URL",
    "VACUA_TRUSTED_PROXY",
    "VACUA_FORM_HOURLY_LIMIT",
    "VACUA_FORM_DAILY_LIMIT",
    "VACUA_MAIL_HOURLY_LIMIT",
    "VACUA_FORM_MIN_SECONDS",
    "VACUA_INTAKE_URL",
    "VACUA_INTAKE_TOKEN",
    "VACUA_INTAKE_REPO",
    "VACUA_PAYPAL_LINK",
    "VACUA_SQUARE_LINK",
)


def pytest_collection_modifyitems(config, items):
    """Shuffle test order when PYTEST_RANDOM_SEED is set by the runner."""
    seed = os.environ.get("PYTEST_RANDOM_SEED", "").strip()
    if not seed:
        return
    random.Random(int(seed)).shuffle(items)


@pytest.fixture(autouse=True)
def clean_app_env(monkeypatch):
    """No test inherits a real key or sender. Each test sets what it needs."""
    for name in APP_ENV:
        monkeypatch.delenv(name, raising=False)
    app_main = sys.modules.get("app.main")
    if app_main is not None:
        monkeypatch.setattr(app_main, "_owner_customers", lambda: ([], False))


@pytest.fixture(autouse=True)
def isolate_module_state(monkeypatch):
    """Give each test its own mail log list and an empty schema cache."""
    from app import emailer, store

    monkeypatch.setattr(emailer, "LOG", [])
    store._SCHEMA_READY.clear()
    try:
        from app import gate as _gate
        _gate.reset()
    except Exception:
        pass
    yield
    store._SCHEMA_READY.clear()
    try:
        from app import gate as _gate
        _gate.reset()
    except Exception:
        pass

"""Tests for the app-setting and blueprint agreement check."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "env_check.py"
BLUEPRINT = ROOT / "render.yaml"

EXPECTED_KEYS = {
    "DATABASE_URL",
    "VACUA_SECRET_KEY",
    "VACUA_OWNER_TOKEN",
    "VACUA_EMAIL_SENDER",
    "RESEND_API_KEY",
    "VACUA_REQUEST_EMAIL",
    "VACUA_BASE_URL",
    "VACUA_TRUSTED_PROXY",
    "VACUA_FORM_HOURLY_LIMIT",
    "VACUA_FORM_DAILY_LIMIT",
    "VACUA_MAIL_HOURLY_LIMIT",
    "VACUA_FORM_MIN_SECONDS",
    "VACUA_EMAIL_PROVIDER",
    "VACUA_EMAIL_LOG",
    "VACUA_INTAKE_URL",
    "VACUA_INTAKE_TOKEN",
    "VACUA_INTAKE_REPO",
    "HARD_PROBLEM_PRICE",
    "VACUA_PAYPAL_LINK",
    "VACUA_SQUARE_LINK",
    "VACUA_PRODUCTIONS_FILE",
    "VACUA_CONSTRUCTION",
    "VACUA_READ_ONLY",
    "VACUA_BYPASS_TOKEN",
    "VACUA_PREVIEW",
    "VACUA_ADDRESS_GUARD",
}


def load_env_check():
    spec = importlib.util.spec_from_file_location("env_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


env_check = load_env_check()


def blueprint_text() -> str:
    return BLUEPRINT.read_text(encoding="utf-8")


def test_matching_blueprint_passes():
    lines = []

    status = env_check.run(blueprint_text=blueprint_text(), out=lines.append)

    assert status == 0, lines
    assert lines == ["PASS: 26 app settings match render.yaml."]


def test_missing_required_setting_fails():
    text = blueprint_text()
    missing_block = (
        "      # Required. Paste the address mail comes from. "
        "Use a verified Resend sender.\n"
        "      - key: VACUA_EMAIL_SENDER\n"
        "        sync: false\n"
    )
    assert missing_block in text
    lines = []

    status = env_check.run(
        blueprint_text=text.replace(missing_block, ""), out=lines.append
    )

    assert status == 1
    assert (
        "FAIL: VACUA_EMAIL_SENDER: read by the app but missing from render.yaml"
        in lines
    ), lines


def test_extra_blueprint_setting_fails():
    text = blueprint_text()
    extra = "      - key: UNUSED_SETTING\n        value: hello\n"
    text = text.replace("databases:\n", extra + "\ndatabases:\n")
    lines = []

    status = env_check.run(blueprint_text=text, out=lines.append)

    assert status == 1
    assert (
        "FAIL: UNUSED_SETTING: in render.yaml but the app never reads it" in lines
    ), lines


def test_secret_marked_plain_fails():
    text = blueprint_text()
    plain = (
        "      # Required and secret. Paste the Resend API key. "
        "Do not commit it.\n"
        "      - key: RESEND_API_KEY\n"
        "        value: re_plain_key\n"
    )
    secret_block = (
        "      # Required and secret. Paste the Resend API key. "
        "Do not commit it.\n"
        "      - key: RESEND_API_KEY\n"
        "        sync: false\n"
    )
    assert secret_block in text
    lines = []

    status = env_check.run(
        blueprint_text=text.replace(secret_block, plain), out=lines.append
    )

    assert status == 1
    assert "FAIL: RESEND_API_KEY: secret is marked as plain in render.yaml" in lines


def test_required_setting_without_a_note_fails():
    text = blueprint_text()
    comment = (
        "      # Required. Signs confirm links. "
        "Render generates a random value of 16+ characters.\n"
    )
    assert comment in text
    lines = []

    status = env_check.run(
        blueprint_text=text.replace(comment, ""), out=lines.append
    )

    assert status == 1
    assert (
        "FAIL: VACUA_SECRET_KEY: required setting has no default and no note in "
        "render.yaml" in lines
    ), lines


def test_blueprint_matches_the_app_start_and_health_path():
    blueprint = env_check.parse_blueprint(blueprint_text())

    assert len(blueprint["services"]) == 1
    service = blueprint["services"][0]
    assert service["startCommand"] == "uvicorn app.main:app --host 0.0.0.0 --port $PORT"
    assert service["healthCheckPath"] == "/healthz"
    assert len(blueprint["databases"]) == 1
    database = blueprint["databases"][0]
    assert database["name"] == "vacua-waitlist"
    assert database["plan"] == "free"

    keys = [entry["key"] for entry in service["envVars"]]
    assert set(keys) == EXPECTED_KEYS
    for entry in service["envVars"]:
        assert entry.get("comment", "").strip(), entry["key"]
    by_key = {entry["key"]: entry for entry in service["envVars"]}
    assert by_key["VACUA_EMAIL_PROVIDER"]["value"] == "resend"
    assert by_key["VACUA_TRUSTED_PROXY"]["value"] == "no"
    assert by_key["VACUA_SECRET_KEY"]["generateValue"] is True
    assert by_key["VACUA_OWNER_TOKEN"]["generateValue"] is True
    assert by_key["VACUA_INTAKE_URL"]["sync"] is False
    assert by_key["VACUA_INTAKE_TOKEN"]["sync"] is False
    assert by_key["VACUA_INTAKE_REPO"]["value"] == "KingVacua/pre-push-audit"
    assert by_key["VACUA_PAYPAL_LINK"]["sync"] is False
    assert by_key["VACUA_SQUARE_LINK"]["sync"] is False


def test_blueprint_with_unreadable_trusted_proxy_fails():
    text = blueprint_text()
    block = (
        "      # Optional. Trust forwarded https headers only from this proxy: "
        "yes, an address, or no.\n"
        "      - key: VACUA_TRUSTED_PROXY\n"
        "        value: no\n"
    )
    assert block in text
    lines = []

    status = env_check.run(
        blueprint_text=text.replace(block, block.replace("value: no", "value: perhaps")),
        out=lines.append,
    )

    assert status == 1
    assert "FAIL: VACUA_TRUSTED_PROXY: blueprint value cannot be read" in lines


def test_duplicate_setting_in_blueprint_fails():
    text = blueprint_text()
    extra = "      - key: VACUA_EMAIL_SENDER\n        sync: false\n"
    text = text.replace("databases:\n", extra + "\ndatabases:\n")
    lines = []

    status = env_check.run(blueprint_text=text, out=lines.append)

    assert status == 1
    assert "FAIL: VACUA_EMAIL_SENDER: listed more than once in render.yaml" in lines


def test_secret_not_marked_secret_fails():
    text = blueprint_text()
    block = "      - key: RESEND_API_KEY\n        sync: false\n"
    assert block in text
    lines = []

    status = env_check.run(
        blueprint_text=text.replace(block, block.replace("sync: false", "sync: true")),
        out=lines.append,
    )

    assert status == 1
    assert (
        "FAIL: RESEND_API_KEY: secret is not marked as secret in render.yaml"
        in lines
    ), lines
def test_list_names_every_setting_with_default_and_required_flag():
    lines = []

    status = env_check.main(["--list"], out=lines.append)

    assert status == 0
    assert len(lines) == 26
    by_key = {line.split(":", 1)[0]: line for line in lines}
    assert set(by_key) == EXPECTED_KEYS
    assert "VACUA_SECRET_KEY: required; default: (none)" in by_key["VACUA_SECRET_KEY"]
    assert "VACUA_OWNER_TOKEN: optional; default: ''" in by_key["VACUA_OWNER_TOKEN"]
    assert "VACUA_EMAIL_SENDER: required; default: (none)" in by_key["VACUA_EMAIL_SENDER"]
    assert "RESEND_API_KEY: required; default: (none)" in by_key["RESEND_API_KEY"]
    assert "DATABASE_URL: required; default: (none)" in by_key["DATABASE_URL"]
    assert "VACUA_REQUEST_EMAIL: optional; default: ''" in by_key["VACUA_REQUEST_EMAIL"]
    assert "VACUA_BASE_URL: optional; default: ''" in by_key["VACUA_BASE_URL"]
    assert "VACUA_TRUSTED_PROXY: optional; default: 'no'" in by_key["VACUA_TRUSTED_PROXY"]
    assert (
        "VACUA_EMAIL_PROVIDER: optional; default: 'resend'"
        in by_key["VACUA_EMAIL_PROVIDER"]
    )
    assert "VACUA_EMAIL_LOG: optional; default: ''" in by_key["VACUA_EMAIL_LOG"]
    assert "VACUA_FORM_HOURLY_LIMIT: optional; default: '2'" in by_key["VACUA_FORM_HOURLY_LIMIT"]
    assert "VACUA_FORM_DAILY_LIMIT: optional; default: '10'" in by_key["VACUA_FORM_DAILY_LIMIT"]
    assert "VACUA_MAIL_HOURLY_LIMIT: optional; default: '20'" in by_key["VACUA_MAIL_HOURLY_LIMIT"]
    assert "VACUA_FORM_MIN_SECONDS: optional; default: '2'" in by_key["VACUA_FORM_MIN_SECONDS"]
    assert "VACUA_INTAKE_URL: optional; default: ''" in by_key["VACUA_INTAKE_URL"]
    assert "VACUA_INTAKE_TOKEN: optional; default: ''" in by_key["VACUA_INTAKE_TOKEN"]
    assert (
        "VACUA_INTAKE_REPO: optional; default: 'KingVacua/pre-push-audit'"
        in by_key["VACUA_INTAKE_REPO"]
    )
    assert "VACUA_PAYPAL_LINK: optional; default: ''" in by_key["VACUA_PAYPAL_LINK"]
    assert "VACUA_SQUARE_LINK: optional; default: ''" in by_key["VACUA_SQUARE_LINK"]
    assert all("if missing:" in line for line in lines)

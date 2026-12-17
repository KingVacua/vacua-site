"""Tests for the launch report, strict mode and LAUNCH.md drift check."""
import copy
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent


def load_script(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


report = load_script("launch_report", "launch_report.py")
doc_check = load_script("launch_doc_check", "launch_doc_check.py")

ALL_KEYS = [item.key for item in report.ITEMS]
REQUIRED_KEYS = {
    "content-contact",
    "content-domain",
    "privacy-page",
    "mail-sender",
    "mail-key",
    "request-email",
    "mail-log",
    "secret-key",
    "owner-token",
    "trusted-proxy",
    "database",
    "base-address",
    "domain",
    "paid-database",
    "real-signup",
    "confirm-email",
    "removal-link",
}


def flags(open_keys=()):
    open_set = set(open_keys)
    return {key: key not in open_set for key in ALL_KEYS}


def test_report_covers_every_required_item_and_owner_kind():
    assert REQUIRED_KEYS <= set(ALL_KEYS)
    owners = {item.owner for item in report.ITEMS}
    assert owners == {"Jermont", "the host", "the repo"}


def test_all_open_reports_one_line_per_item_and_exits_zero():
    lines = []

    status = report.run(statuses=flags(ALL_KEYS), out=lines.append)

    assert status == 0
    assert len(lines) == len(ALL_KEYS)
    for line in lines:
        parts = line.split(" | ")
        assert len(parts) == 3, line
        assert parts[0] and parts[1] and parts[2], line
    data = report.build_report(statuses=flags(ALL_KEYS))
    assert data["open_count"] == len(ALL_KEYS)
    assert sum(data["open_by_owner"].values()) == len(ALL_KEYS)


def test_all_done_reports_nothing_open():
    lines = []

    status = report.run(statuses=flags(), out=lines.append)

    assert status == 0
    assert lines == ["PASS: no open launch items."]
    data = report.build_report(statuses=flags())
    assert data["open_count"] == 0
    assert data["open_by_owner"] == {"Jermont": 0, "the host": 0, "the repo": 0}
    assert all(entry["open"] is False for entry in data["items"])


def test_mixed_ownership_reports_only_open_items_with_their_owner():
    statuses = flags({"content-contact", "database", "mail-sender"})
    lines = []

    status = report.run(statuses=statuses, out=lines.append)

    assert status == 0
    assert len(lines) == 3
    assert any(line.startswith("Contact address content line | the repo |") for line in lines)
    assert any(line.startswith("Postgres database | the host |") for line in lines)
    assert any(line.startswith("Mail sender | Jermont |") for line in lines)
    data = report.build_report(statuses=statuses)
    assert data["open_by_owner"] == {"Jermont": 1, "the host": 1, "the repo": 1}


def test_strict_fails_on_jermont_item_and_report_mode_passes():
    statuses = flags({"mail-sender"})
    lines = []

    assert report.run(statuses=statuses, out=lines.append) == 0
    strict_status = report.run(statuses=statuses, strict=True, out=print)

    assert strict_status == 1
    assert any("Mail sender | Jermont |" in line for line in lines)


def test_strict_passes_when_only_repo_items_are_open():
    statuses = flags({"content-contact", "content-domain", "privacy-page"})

    status = report.run(statuses=statuses, strict=True, out=lambda line: None)

    assert status == 0


def test_strict_ignores_open_host_item():
    statuses = flags({"secret-key", "database"})

    status = report.run(statuses=statuses, strict=True, out=lambda line: None)

    assert status == 0


def test_json_copy_has_the_expected_shape():
    statuses = flags({"content-domain", "database"})
    lines = []

    status = report.run(json_mode=True, statuses=statuses, out=lines.append)

    assert status == 0
    data = json.loads("\n".join(lines))
    assert set(data) == {"open_count", "open_by_owner", "items"}
    assert data["open_count"] == 2
    assert data["open_by_owner"] == {"Jermont": 0, "the host": 1, "the repo": 1}
    assert len(data["items"]) == len(ALL_KEYS)
    for entry in data["items"]:
        assert set(entry) == {"key", "item", "owner", "done_when", "open"}
        assert isinstance(entry["open"], bool)
        assert entry["owner"] in {"Jermont", "the host", "the repo"}


def test_repo_detection_reads_content_env_and_blueprint(tmp_path):
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / "content.py").write_text(
        'CONTENT = {\n'
        '    "site": {"domain": "vacuainterval.com"},\n'
        '    "contact": {"address": "hello@vacuainterval.com"},\n'
        '    "privacy": {\n'
        '        "what_happens": "The site keeps your email address, sends one '
        'confirmation mail, and keeps only what you send through the waitlist '
        'or service request form.",\n'
        '        "how_to_remove": "Use the removal link. No accounts, no sign-in, '
        'no payments and no card or bank details.",\n'
        '    },\n'
        '}\n',
        encoding="utf-8",
    )
    (tmp_path / "render.yaml").write_text(
        "databases:\n  - name: vacua-waitlist\n    plan: starter\n",
        encoding="utf-8",
    )
    env = {
        "DATABASE_URL": "postgresql://user:pass@host/db",
        "VACUA_SECRET_KEY": "0123456789abcdef",
        "VACUA_EMAIL_SENDER": "hello@vacuainterval.com",
        "RESEND_API_KEY": "re_test",
        "VACUA_OWNER_TOKEN": "owner-token-0123456789abcdefghijkl",
        "VACUA_REQUEST_EMAIL": "requests@vacuainterval.com",
        "VACUA_EMAIL_LOG": "mail.log",
        "VACUA_BASE_URL": "https://vacuainterval.com",
        "VACUA_TRUSTED_PROXY": "yes",
    }

    statuses = report.detect_statuses(root=tmp_path, env=env)

    for key in (
        "content-contact",
        "content-domain",
        "privacy-page",
        "secret-key",
        "database",
        "base-address",
        "mail-sender",
        "mail-key",
        "owner-token",
        "trusted-proxy",
        "request-email",
        "mail-log",
        "domain",
        "paid-database",
    ):
        assert statuses[key] is True, key
    assert statuses["real-signup"] is False
    assert statuses["confirm-email"] is False
    assert statuses["removal-link"] is False


def test_privacy_text_names_no_accounts_and_no_payments():
    privacy = CONTENT["privacy"]
    text = " ".join(
        value for value in privacy.values() if isinstance(value, str)
    ).lower()

    assert "no accounts" in text
    assert "no sign-in" in text
    assert "no payments" in text
    assert "card or bank details" in text
    assert "waitlist" in text
    assert "service request" in text
    assert "remove my email" in text
    assert report._privacy_matches(CONTENT) is True


@pytest.mark.parametrize(
    "old, new",
    (
        ("no accounts to create", "some words here"),
        ("takes no payments", "takes card details later"),
    ),
)
def test_privacy_check_fails_when_no_accounts_or_no_payments_is_deleted(old, new):
    changed = copy.deepcopy(CONTENT)
    privacy = changed["privacy"]
    changed_one = False
    for key, value in list(privacy.items()):
        if isinstance(value, str) and old in value.lower():
            privacy[key] = re.sub(re.escape(old), new, value, flags=re.I)
            changed_one = True

    assert changed_one, old
    assert report._privacy_matches(changed) is False


def test_trusted_proxy_done_only_for_readable_enabled_values():
    for value in ("yes", "YES", "10.0.0.1", "10.0.0.0/24", "::1"):
        assert report._valid_trusted_proxy(value) is True, value
    for value in ("", "no", "perhaps", "yes or no", "not a proxy"):
        assert report._valid_trusted_proxy(value) is False, value


def test_current_launch_doc_matches_report():
    lines = []

    status = doc_check.run(out=lines.append)

    assert status == 0, lines
    assert lines == ["PASS: LAUNCH.md matches all %d launch report items." % len(report.ITEMS)]


def test_drift_check_catches_a_report_item_missing_from_doc():
    doc_text = (ROOT / "LAUNCH.md").read_text(encoding="utf-8").replace(
        "<!-- item: mail-sender -->", ""
    )

    failures = doc_check.check_launch_doc(doc_text)

    assert failures
    assert any("mail-sender" in failure for failure in failures), failures


def test_drift_check_catches_an_extra_item_in_doc():
    doc_text = (ROOT / "LAUNCH.md").read_text(encoding="utf-8")
    doc_text += "\n14. **Extra step.** <!-- item: extra-item -->\n"

    failures = doc_check.check_launch_doc(doc_text)

    assert failures
    assert any("extra-item" in failure for failure in failures), failures


def test_drift_check_catches_a_duplicate_item_in_doc():
    doc_text = (ROOT / "LAUNCH.md").read_text(encoding="utf-8")
    doc_text += "\n<!-- item: mail-sender -->\n"

    failures = doc_check.check_launch_doc(doc_text)

    assert any(
        "mail-sender" in failure and "listed more than once" in failure
        for failure in failures
    ), failures


@pytest.mark.parametrize(
    "step",
    [
        "18. **A step with no item marker.**\n",
        "18. **A step with two markers.** <!-- item: mail-sender --> "
        "<!-- item: domain -->\n",
    ],
)
def test_drift_check_catches_a_numbered_step_without_one_marker(step):
    doc_text = (ROOT / "LAUNCH.md").read_text(encoding="utf-8") + "\n" + step

    failures = doc_check.check_launch_doc(doc_text)

    assert any(
        "numbered step must name exactly one launch item" in failure
        for failure in failures
    ), failures


def test_document_check_command_fails_and_prints_reason():
    doc_text = (ROOT / "LAUNCH.md").read_text(encoding="utf-8").replace(
        "<!-- item: mail-sender -->", ""
    )
    lines = []

    status = doc_check.run(doc_text=doc_text, out=lines.append)

    assert status == 1
    assert any(line.startswith("FAIL: mail-sender") for line in lines), lines


def test_detection_marks_broken_repo_state_open(tmp_path):
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / "content.py").write_text(
        'CONTENT = {\n'
        '    "site": {"domain": "wrong.example"},  # TODO: set domain\n'
        '    "contact": {"address": "old@example.com"},  # TODO: set address\n'
        '    "privacy": {"what_happens": "We keep your email address."},\n'
        '}\n',
        encoding="utf-8",
    )
    (tmp_path / "render.yaml").write_text(
        "databases:\n  - name: vacua-waitlist\n    plan: free\n",
        encoding="utf-8",
    )
    env = {
        "DATABASE_URL": "postgresql://user:pass@host/db",
        "VACUA_SECRET_KEY": "0123456789abcdef",
        "VACUA_BASE_URL": "https://vacuainterval.com",
        "VACUA_TRUSTED_PROXY": "perhaps",
    }

    statuses = report.detect_statuses(root=tmp_path, env=env)

    for key in (
        "content-contact",
        "content-domain",
        "privacy-page",
        "domain",
        "paid-database",
        "trusted-proxy",
    ):
        assert statuses[key] is False, key
    assert statuses["base-address"] is True
    assert statuses["database"] is True
    assert statuses["secret-key"] is True

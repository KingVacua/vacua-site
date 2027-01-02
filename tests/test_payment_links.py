"""Tests for the payment link insurance: buttons, text, QR, mail, weekly check."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import _main_base, emailer, main, payments, store

ROOT = Path(__file__).resolve().parent.parent
PAYPAL = "https://paypal.me/VacuaInterval"
SQUARE = "https://cash.app/$JermontPowell6"
OWNER_TOKEN = "owner-secret-token-1234567890abcdef"
KEY = "test-key-0123456789abcdef"
START = datetime(2026, 1, 1, 12, 0)


def _site(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def _decode_qr_svg(svg: str) -> str:
    """Decode the version 3-L byte-mode QR SVG written by the local generator."""
    size, border = 29, 2
    full = size + border * 2
    matrix = [[0] * full for _ in range(full)]
    for x, y in re.findall(r'<rect x="(\d+)" y="(\d+)" width="1" height="1"/>', svg):
        matrix[int(y)][int(x)] = 1
    m = [row[border:border + size] for row in matrix[border:border + size]]

    def is_function(x, y):
        if x < 9 and y < 9:
            return True
        if x >= size - 8 and y < 9:
            return True
        if x < 9 and y >= size - 8:
            return True
        if x == 6 or y == 6:
            return True
        return 20 <= x <= 24 and 20 <= y <= 24

    def mask_bit(mask, x, y):
        return (
            (x + y) % 2 == 0,
            y % 2 == 0,
            x % 3 == 0,
            (x + y) % 3 == 0,
            (y // 2 + x // 3) % 2 == 0,
            (x * y) % 2 + (x * y) % 3 == 0,
            ((x * y) % 2 + (x * y) % 3) % 2 == 0,
            ((x + y) % 2 + (x * y) % 3) % 2 == 0,
        )[mask]

    for mask in range(8):
        bits = []
        right, up = size - 1, True
        while right > 0:
            if right == 6:
                right -= 1
            for index in range(size):
                y = size - 1 - index if up else index
                for dx in (0, -1):
                    x = right + dx
                    if not is_function(x, y):
                        bits.append(m[y][x] ^ (1 if mask_bit(mask, x, y) else 0))
            right -= 2
            up = not up
        stream = []
        for index in range(55):
            word = int("".join(str(bit) for bit in bits[index * 8:(index + 1) * 8]), 2)
            stream.extend((word >> shift) & 1 for shift in range(7, -1, -1))

        def take(count):
            value = 0
            for _ in range(count):
                value = (value << 1) | stream.pop(0)
            return value

        if take(4) != 4:
            continue
        length = take(8)
        if length > 60:
            continue
        return bytes(take(8) for _ in range(length)).decode("utf-8")
    raise AssertionError("QR SVG did not decode")


def test_payment_qr_files_decode_to_env_values():
    assert _decode_qr_svg((ROOT / "app/static/payment-paypal-qr.svg").read_text()) == PAYPAL
    assert _decode_qr_svg((ROOT / "app/static/payment-cashapp-qr.svg").read_text()) == SQUARE


def test_payment_buttons_hide_when_setting_empty_or_bad(monkeypatch):
    monkeypatch.setenv("VACUA_PAYPAL_LINK", PAYPAL)
    monkeypatch.setenv("VACUA_SQUARE_LINK", SQUARE)
    page = _site(monkeypatch).get("/sponsor").text
    assert "Pay with PayPal" in page and "Pay with Cash App" in page
    assert "paypal.me/VacuaInterval" in page and "cash.app/$JermontPowell6" in page
    assert re.search(r"payment-paypal-qr\.[0-9a-f]+\.svg", page)
    assert re.search(r"payment-cashapp-qr\.[0-9a-f]+\.svg", page)
    assert 'data-copy="https://paypal.me/VacuaInterval"' in page
    assert 'data-copy="https://cash.app/$JermontPowell6"' in page

    for bad in ("", "http://paypal.me/VacuaInterval", "javascript:alert(1)", "not a link"):
        monkeypatch.setenv("VACUA_PAYPAL_LINK", bad)
        monkeypatch.setenv("VACUA_SQUARE_LINK", bad)
        hidden = _site(monkeypatch).get("/sponsor").text
        assert "Pay with PayPal" not in hidden
        assert "Pay with Cash App" not in hidden
        assert "payment-qr" not in hidden
        assert "data-copy=" not in hidden


def test_invoice_and_reminder_mail_links_amount_due_and_next_step(monkeypatch, tmp_path):
    monkeypatch.setenv("VACUA_PAYPAL_LINK", PAYPAL)
    monkeypatch.setenv("VACUA_SQUARE_LINK", SQUARE)
    monkeypatch.setenv("EMAIL_LOG", "")
    monkeypatch.setattr(emailer, "_deliver", lambda to, message: ("sent", {}) if emailer.LOG.append(message) is None else ("failed", {}))
    emailer.LOG.clear()
    record = {
        "email": "sam@example.com",
        "invoice_number": "INV-1001",
        "date": "2026-01-01",
        "service": "monthly watch",
        "price": "$7",
        "period": "January 2026",
    }
    assert emailer.send_invoice(record["email"], record) == "sent"
    assert emailer.send_renewal_reminder(record["email"], record) == "sent"
    assert len(emailer.LOG) == 2
    for mail in emailer.LOG:
        for body in (mail["text"], mail["html"]):
            assert "paypal.me/VacuaInterval" in body
            assert "cash.app/$JermontPowell6" in body
            assert "$7" in body
            assert "2026-01-08" in body
            assert "What happens next:" in body
            assert "paypal.me/Jermontpowell" not in body
            assert "cash.app/$Jermontpowell6" not in body
    emailer.LOG.clear()


def test_weekly_payment_link_check_requires_payee_name():
    from scripts import payment_links_check as check

    dead_paypal = '<html><body>We can\'t find this profile on PayPal.</body></html>'
    ok, line = check.check_link("VACUA_PAYPAL_LINK", PAYPAL, "Jermont Powell", fetcher=lambda url: (200, dead_paypal))
    assert not ok and "FAIL" in line
    ok, line = check.check_link("VACUA_PAYPAL_LINK", PAYPAL, "Jermont Powell", fetcher=lambda url: (200, "<p>Welcome</p>"))
    assert not ok
    ok, line = check.check_link("VACUA_SQUARE_LINK", SQUARE, "@VacuaInterval", fetcher=lambda url: (200, "<p>Verify you are human</p>"))
    assert not ok
    good = {"paypal": PAYPAL, "cashapp": SQUARE}

    def fake_fetch(url):
        if "paypal" in url:
            return 200, "<html><body><h1>Jermont Powell</h1></body></html>"
        return 200, "<html><body><h1>@VacuaInterval</h1></body></html>"

    status = check.run(good, fetcher=fake_fetch)
    assert status["ok"] is True
    assert len(status["lines"]) == 2

    bad = check.run({"paypal": PAYPAL, "cashapp": SQUARE}, fetcher=lambda url: (200, dead_paypal))
    assert bad["ok"] is False
    assert bad["failures"]
    path = ROOT.parent / "does-not-exist"
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "status.json"
        check.write_status(bad, target)
        assert json.loads(target.read_text())["ok"] is False


def test_owner_dashboard_shows_payment_link_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    data = tmp_path / "data"
    data.mkdir()
    (data / "payment_links_status.json").write_text(
        json.dumps({"ok": False, "checked": "2026-01-02", "failures": ["PayPal FAIL: name missing"], "lines": []})
    )
    monkeypatch.setattr(_main_base, "BASE", tmp_path)
    client = TestClient(main.app)
    page = client.get("/owner", params={"token": OWNER_TOKEN}).text
    assert "Payment links check FAILED" in page
    assert "PayPal FAIL: name missing" in page
    assert 'role="alert"' in page

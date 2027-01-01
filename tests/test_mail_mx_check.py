"""Tests for the mail MX check, using a fake resolver and fake pages only."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "mail_mx_check.py"

spec = importlib.util.spec_from_file_location("mail_mx_check", SCRIPT)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


def fake_resolver(records):
    def resolve(name, record_type="MX"):
        return module.Answer(0, records)

    return resolve


def test_pass_when_mx_exists_even_with_published_email():
    pages = [("contact", "Contact hello@vacuainterval.com")]
    resolver = fake_resolver((("MX", "route1.mx.cloudflare.net"),))
    lines = []
    status = module.run(resolver=resolver, pages=pages, out=lines.append)
    assert status == 0, lines


def test_break_when_email_published_and_no_mx():
    pages = [("contact", "Contact hello@vacuainterval.com")]
    resolver = fake_resolver(())
    lines = []
    status = module.run(resolver=resolver, pages=pages, out=lines.append)
    assert status == 1, lines
    assert "no MX record" in " ".join(lines)


def test_pass_when_no_email_published_even_without_mx():
    pages = [("home", "No email here")]
    resolver = fake_resolver(())
    lines = []
    status = module.run(resolver=resolver, pages=pages, out=lines.append)
    assert status == 0, lines

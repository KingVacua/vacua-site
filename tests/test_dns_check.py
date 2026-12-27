"""Tests for the public DNS checker, using a fake resolver only."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "dns_check.py"


def load_dns():
    spec = importlib.util.spec_from_file_location("dns_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


dns = load_dns()


def fake_resolver(answers):
    def resolve(name, record_type="A"):
        return answers.get(name, dns.Answer(0, ()))

    return resolve


def correct_answers():
    return {
        "vacuainterval.com": dns.Answer(0, (("A", "216.24.57.1"),)),
        "www.vacuainterval.com": dns.Answer(
            0,
            (
                ("CNAME", "vacua-site.onrender.com."),
                ("A", "216.24.57.1"),
            ),
        ),
    }


def test_correct_a_and_cname_pass_with_one_line_per_name():
    lines = []
    status = dns.run(resolver=fake_resolver(correct_answers()), out=lines.append)
    assert status == 0, lines
    assert len(lines) == 2, lines
    assert lines[0] == (
        "vacuainterval.com: found A 216.24.57.1; should be A 216.24.57.1 "
        "(or CNAME/ALIAS to vacua-site.onrender.com); correct."
    )
    assert lines[1] == (
        "www.vacuainterval.com: found CNAME to vacua-site.onrender.com; "
        "A 216.24.57.1; should be CNAME to vacua-site.onrender.com; correct."
    )


def test_flattened_apex_matching_the_render_target_passes():
    answers = correct_answers()
    render_addresses = (("A", "216.24.57.16"), ("A", "216.24.57.18"))
    answers["vacuainterval.com"] = dns.Answer(0, render_addresses)
    answers["vacua-site.onrender.com"] = dns.Answer(0, render_addresses)
    lines = []

    status = dns.run(resolver=fake_resolver(answers), out=lines.append)

    assert status == 0, lines
    assert lines[0].endswith("correct."), lines
    assert "A 216.24.57.16, 216.24.57.18" in lines[0], lines


def test_apex_that_differs_from_the_render_target_fails():
    answers = correct_answers()
    answers["vacuainterval.com"] = dns.Answer(0, (("A", "203.0.113.10"),))
    answers["vacua-site.onrender.com"] = dns.Answer(
        0, (("A", "216.24.57.16"), ("A", "216.24.57.18"))
    )
    lines = []

    status = dns.run(resolver=fake_resolver(answers), out=lines.append)

    assert status == 1, lines
    assert "wrong address" in lines[0], lines


def test_apex_matching_target_does_not_mask_a_wrong_www():
    answers = correct_answers()
    render_addresses = (("A", "216.24.57.16"), ("A", "216.24.57.18"))
    answers["vacuainterval.com"] = dns.Answer(0, render_addresses)
    answers["vacua-site.onrender.com"] = dns.Answer(0, render_addresses)
    answers["www.vacuainterval.com"] = dns.Answer(0, (("A", "203.0.113.10"),))
    lines = []

    status = dns.run(resolver=fake_resolver(answers), out=lines.append)

    assert status == 1, lines
    assert lines[0].endswith("correct."), lines
    assert "wrong address" in lines[1], lines


def test_parking_page_is_named_plainly():
    answers = correct_answers()
    answers["vacuainterval.com"] = dns.Answer(
        0,
        (
            ("CNAME", "parkingpage.namecheap.com."),
            ("A", "3.33.130.190"),
        ),
    )
    lines = []
    status = dns.run(resolver=fake_resolver(answers), out=lines.append)
    assert status == 1, lines
    assert "registrar parking page" in lines[0], lines
    assert "correct" not in lines[0], lines
    assert lines[1].endswith("correct."), lines


def test_parking_a_record_is_named_plainly():
    answers = correct_answers()
    answers["vacuainterval.com"] = dns.Answer(
        0, (("A", "103.191.209.31"),)
    )
    lines = []
    status = dns.run(resolver=fake_resolver(answers), out=lines.append)
    assert status == 1, lines
    assert "registrar parking page" in lines[0]


def test_no_record_yet_is_named_plainly():
    answers = correct_answers()
    answers["vacuainterval.com"] = dns.Answer(3, ())
    answers["www.vacuainterval.com"] = dns.Answer(0, ())
    lines = []
    status = dns.run(resolver=fake_resolver(answers), out=lines.append)
    assert status == 1, lines
    assert lines[0] == (
        "vacuainterval.com: found no record yet; should be A 216.24.57.1 "
        "(or CNAME/ALIAS to vacua-site.onrender.com); no record yet."
    )
    assert lines[1] == (
        "www.vacuainterval.com: found no record yet; should be CNAME to "
        "vacua-site.onrender.com; no record yet."
    )


def test_wrong_address_fails_and_names_what_is_expected():
    answers = correct_answers()
    answers["vacuainterval.com"] = dns.Answer(
        0, (("A", "203.0.113.10"),)
    )
    lines = []
    status = dns.run(resolver=fake_resolver(answers), out=lines.append)
    assert status == 1, lines
    assert "A 203.0.113.10" in lines[0], lines
    assert "A 216.24.57.1" in lines[0], lines
    assert "wrong address" in lines[0], lines


def test_one_name_right_and_one_wrong_exits_nonzero():
    answers = correct_answers()
    answers["www.vacuainterval.com"] = dns.Answer(
        0, (("A", "203.0.113.10"),)
    )
    lines = []
    status = dns.run(resolver=fake_resolver(answers), out=lines.append)
    assert status == 1, lines
    assert lines[0].endswith("correct."), lines
    assert "wrong address" in lines[1], lines
    assert "CNAME to vacua-site.onrender.com" in lines[1], lines


def test_json_output_reports_both_names_and_failure():
    answers = correct_answers()
    answers["vacuainterval.com"] = dns.Answer(3, ())
    lines = []
    status = dns.run(
        resolver=fake_resolver(answers), out=lines.append, as_json=True
    )
    assert status == 1, lines
    data = json.loads("\n".join(lines))
    assert data["ok"] is False
    assert data["expected"]["cname_target"] == "vacua-site.onrender.com"
    assert data["expected"]["apex_ip"] == "216.24.57.1"
    assert [item["name"] for item in data["names"]] == [
        "vacuainterval.com",
        "www.vacuainterval.com",
    ]
    assert data["names"][0]["status"] == "no record yet"
    assert data["names"][1]["ok"] is True


def test_expected_target_is_read_from_deploy_md(tmp_path):
    path = tmp_path / "DEPLOY.md"
    path.write_text(
        "Paste `https://other-service.onrender.com` into `VACUA_BASE_URL`.\n",
        encoding="utf-8",
    )
    assert dns.expected_render_host(path) == "other-service.onrender.com"
    assert dns.expected_render_host() == "vacua-site.onrender.com"
    assert "https://vacua-site.onrender.com" in (
        ROOT / "DEPLOY.md"
    ).read_text(encoding="utf-8")


def test_resolver_error_is_plain_and_does_not_crash():
    def broken(name, record_type="A"):
        raise RuntimeError("SECRET-token")

    lines = []
    status = dns.run(resolver=broken, out=lines.append)
    assert status == 1, lines
    assert len(lines) == 2, lines
    assert all("Traceback" not in line for line in lines)
    assert all("SECRET-token" not in line for line in lines)
    assert "could not check" in lines[0], lines

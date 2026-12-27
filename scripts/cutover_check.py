#!/usr/bin/env python3
"""Check whether vacuainterval.com has reached this site yet.

Run with:

    python scripts/cutover_check.py

While the domain does not answer, the script prints one waiting line and exits
0. When the domain answers, it runs the live checks against the domain and
prints one ready or not ready line for each check. It also names the settings
that still point at the old address. It only reads settings and secrets; it
never writes one.

One issue titled ``Domain cutover`` is kept in place. Before cutover its body
is one short line. After cutover it holds the check table and stale settings.
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import dns_check
import launch_check
import launch_readiness
import smoke_live
from launch_files import ConfigFileError, read_config

DOMAIN = "vacuainterval.com"
DOMAIN_HOSTS = ("vacuainterval.com", "www.vacuainterval.com")
DOMAIN_URL = "https://vacuainterval.com"
ISSUE_TITLE = "Domain cutover"
ASSIGNEE = "KingVacua"
CONTENT_PATH = ROOT / "app" / "content.py"
SIGNUP_E2E_PATH = ROOT / "tests" / "test_signup_e2e.py"
SIGNUP_E2E_TIMEOUT_SECONDS = 120
MAX_SETTING_LENGTH = 4096

WAITING_LINE = "Waiting: vacuainterval.com has not reached this site yet."
WAITING_BODY = "Waiting for vacuainterval.com."

CHECK_SMOKE = "smoke_live.py"
CHECK_DNS = "dns_check.py"
CHECK_SIGNUP = "signup e2e (read-only)"
CHECK_LAUNCH = "launch_check.py"
CHECK_NAMES = (CHECK_SMOKE, CHECK_DNS, CHECK_SIGNUP, CHECK_LAUNCH)

READY_SMOKE = "all smoke steps passed"
READY_DNS = "vacuainterval.com and www.vacuainterval.com are correct"
READY_SIGNUP = "read-only signup checks passed"
READY_LAUNCH = "content check ok"

STALE_BASE = (
    "Stale setting: repository variable VACUA_BASE_URL still points at the old "
    "address; set it to https://vacuainterval.com."
)
STALE_SENDER = (
    "Stale setting: VACUA_EMAIL_SENDER still points at the old address; set it "
    "to an address at vacuainterval.com."
)
STALE_CONTACT = (
    "Stale setting: contact.address still points at the old address; set it to "
    "an address at vacuainterval.com."
)
NO_STALE = "Stale settings: none."

EMAIL_LIKE_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~+-]+@[A-Za-z0-9.-]+")


class CutoverError(RuntimeError):
    """A plain cutover error that never contains a secret."""


@dataclass(frozen=True)
class CheckResult:
    name: str
    ready: bool
    detail: str = ""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _time_text(now=None) -> str:
    if now is None:
        return utc_now()
    if callable(now):
        return str(now())
    if isinstance(now, datetime):
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(now)


def _read_setting(source, name: str) -> str:
    try:
        value = source.get(name, "")
    except Exception:
        return ""
    if value is None or not isinstance(value, str):
        return ""
    value = value.strip()
    if len(value) > MAX_SETTING_LENGTH:
        return ""
    return value


def _single_line(value) -> str:
    text = " ".join(str(value or "").split())
    return EMAIL_LIKE_RE.sub("[address]", text)


def _clean_cell(value) -> str:
    return _single_line(value).replace("|", "/")


def _host(value: str) -> str:
    text = (value or "").strip().lower()
    if "://" in text:
        text = text.split("://", 1)[1]
    text = text.split("/", 1)[0]
    if "@" in text:
        text = text.rsplit("@", 1)[1]
    if text.startswith("["):
        return ""
    if ":" in text:
        text = text.split(":", 1)[0]
    return text.rstrip(".")


def _email_domain(value: str) -> str:
    text = (value or "").strip().lower()
    if not text or text.count("@") != 1 or any(ch.isspace() for ch in text):
        return ""
    return text.rpartition("@")[2].rstrip(".")


def read_contact_address(path: Path | str = CONTENT_PATH) -> str | None:
    """Read contact.address from app/content.py without importing the app."""
    try:
        text = read_config(Path(path), "app/content.py")
        tree = ast.parse(text)
    except (ConfigFileError, SyntaxError):
        return None
    value = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "CONTENT":
                    value = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "CONTENT"
        ):
            value = node.value
    if value is None:
        return None
    try:
        content = ast.literal_eval(value)
    except Exception:
        return None
    if not isinstance(content, dict):
        return None
    contact = content.get("contact")
    if not isinstance(contact, dict):
        return None
    address = contact.get("address")
    return address.strip() if isinstance(address, str) else None


def stale_setting_lines(
    env=None,
    content_path: Path | str = CONTENT_PATH,
) -> list[str]:
    """Return one plain line for each setting that is not on the new domain."""
    source = os.environ if env is None else env
    lines: list[str] = []
    base_host = _host(_read_setting(source, "VACUA_BASE_URL"))
    if base_host not in DOMAIN_HOSTS:
        lines.append(STALE_BASE)
    sender_domain = _email_domain(_read_setting(source, "VACUA_EMAIL_SENDER"))
    if sender_domain != DOMAIN and not sender_domain.endswith("." + DOMAIN):
        lines.append(STALE_SENDER)
    contact = read_contact_address(content_path)
    contact_domain = _email_domain(contact or "")
    if contact_domain != DOMAIN and not contact_domain.endswith("." + DOMAIN):
        lines.append(STALE_CONTACT)
    return lines


def default_domain_health(base_url: str = DOMAIN_URL) -> tuple[bool, str]:
    try:
        detail = smoke_live.check_health(base_url)
    except smoke_live.StepFailed as error:
        return False, str(error)
    except Exception:
        return False, "health check failed"
    return True, _single_line(detail)


def apex_ready(domain: str, dns_lookup=None) -> tuple[bool, str]:
    lookup = dns_check.dns_query if dns_lookup is None else dns_lookup
    try:
        answer = lookup(domain, "A")
        target = dns_check.expected_render_host()
        target_ips = dns_check._target_addresses(lookup, target)
        result = dns_check.evaluate_name(domain, answer, target, target_ips)
    except Exception:
        return False, "DNS check failed"
    if not isinstance(result, dict):
        return False, "DNS check gave a bad answer"
    return bool(result.get("ok")), _single_line(result.get("status", ""))


def domain_reached(
    domain: str = DOMAIN,
    base_url: str = DOMAIN_URL,
    dns_lookup=None,
    health_check=None,
) -> tuple[bool, str]:
    """Return (reached, detail): DNS must point here, then health must answer ok."""
    dns_ok, dns_detail = apex_ready(domain, dns_lookup=dns_lookup)
    if not dns_ok:
        return False, dns_detail
    checker = default_domain_health if health_check is None else health_check
    try:
        answer = checker(base_url)
    except Exception:
        return False, "health check failed"
    if isinstance(answer, tuple) and len(answer) == 2:
        return bool(answer[0]), _single_line(answer[1])
    if answer is True:
        return True, "ok"
    return False, "health check failed"


def run_smoke_live(base_url: str = DOMAIN_URL) -> CheckResult:
    lines: list[str] = []
    try:
        status = smoke_live.run(base_url, None, False, out=lines.append)
    except Exception:
        return CheckResult(CHECK_SMOKE, False, "check crashed")
    if status == 0:
        return CheckResult(CHECK_SMOKE, True, READY_SMOKE)
    fail = next(
        (line for line in lines if line.startswith("FAIL ")),
        "",
    )
    detail = fail[len("FAIL ") :] if fail else "check failed"
    return CheckResult(CHECK_SMOKE, False, _single_line(detail))


def run_dns_check() -> CheckResult:
    lines: list[str] = []
    try:
        status = dns_check.run(out=lines.append)
    except Exception:
        return CheckResult(CHECK_DNS, False, "check crashed")
    if status == 0:
        return CheckResult(CHECK_DNS, True, READY_DNS)
    detail = "; ".join(line for line in lines if line.strip())
    return CheckResult(CHECK_DNS, False, _single_line(detail or "check failed"))


def run_signup_e2e_readonly() -> CheckResult:
    """Run only the refused-input tests from signup e2e; they write no row."""
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        str(SIGNUP_E2E_PATH),
        "-k",
        "is_refused",
    ]
    try:
        answer = subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=SIGNUP_E2E_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return CheckResult(CHECK_SIGNUP, False, "check timed out")
    except OSError:
        return CheckResult(CHECK_SIGNUP, False, "check crashed")
    if answer.returncode == 0:
        return CheckResult(CHECK_SIGNUP, True, READY_SIGNUP)
    output = ((answer.stdout or "") + "\n" + (answer.stderr or "")).splitlines()
    failed = next(
        (line.strip() for line in output if line.strip().startswith("FAILED ")),
        "",
    )
    if not failed:
        nonempty = [line.strip() for line in output if line.strip()]
        failed = nonempty[-1] if nonempty else "check failed"
    return CheckResult(CHECK_SIGNUP, False, _single_line(failed))


def run_launch_check() -> CheckResult:
    lines: list[str] = []
    try:
        status = launch_check.run(out=lines.append, allow_marked=True)
    except Exception:
        return CheckResult(CHECK_LAUNCH, False, "check crashed")
    if status == 0:
        return CheckResult(CHECK_LAUNCH, True, READY_LAUNCH)
    problem = next(
        (
            line
            for line in lines
            if line.startswith("FAIL:") or line.startswith("OPEN:")
        ),
        "",
    )
    if not problem:
        nonempty = [line for line in lines if line.strip()]
        problem = nonempty[-1] if nonempty else "check failed"
    return CheckResult(CHECK_LAUNCH, False, _single_line(problem))


def default_checks(base_url: str = DOMAIN_URL) -> list[tuple[str, object]]:
    return [
        (CHECK_SMOKE, lambda: run_smoke_live(base_url)),
        (CHECK_DNS, run_dns_check),
        (CHECK_SIGNUP, run_signup_e2e_readonly),
        (CHECK_LAUNCH, run_launch_check),
    ]


def _as_result(name: str, answer) -> CheckResult:
    if isinstance(answer, CheckResult):
        return CheckResult(name, answer.ready, _single_line(answer.detail))
    if isinstance(answer, tuple) and len(answer) == 2:
        return CheckResult(name, bool(answer[0]), _single_line(answer[1]))
    if isinstance(answer, bool):
        return CheckResult(name, answer, "" if answer else "check failed")
    return CheckResult(name, False, "check gave a bad answer")


def check_line(result: CheckResult) -> str:
    detail = _single_line(result.detail)
    if result.ready:
        if detail:
            return "%s: ready - %s" % (result.name, detail)
        return "%s: ready" % result.name
    if detail:
        return "%s: not ready - %s" % (result.name, detail)
    return "%s: not ready" % result.name


def live_body(
    results: list[CheckResult],
    stale_lines: list[str],
    time_text: str,
) -> str:
    lines = [
        "Updated: %s" % time_text,
        "",
        "| Check | State | Detail |",
        "| --- | --- | --- |",
    ]
    for result in results:
        lines.append(
            "| %s | %s | %s |"
            % (
                _clean_cell(result.name),
                "ready" if result.ready else "not ready",
                _clean_cell(result.detail or ("ok" if result.ready else "failed")),
            )
        )
    lines.append("")
    if stale_lines:
        lines.extend(_single_line(line) for line in stale_lines)
    else:
        lines.append(NO_STALE)
    return "\n".join(lines) + "\n"


def _github_client(source):
    repository = _read_setting(source, "GITHUB_REPOSITORY")
    token = _read_setting(source, "GH_TOKEN") or _read_setting(source, "GITHUB_TOKEN")
    if not repository and not token:
        return None
    try:
        return launch_readiness._github_from_env(source)
    except Exception:
        raise CutoverError("GitHub issue settings are not valid") from None


def _issue_number(item, action: str) -> int:
    if not isinstance(item, dict):
        raise CutoverError("GitHub issue could not be %s" % action)
    number = item.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        raise CutoverError("GitHub issue could not be %s" % action)
    return number


def update_issue(client, body: str) -> int | None:
    """Create one issue or update the existing one in place."""
    if client is None:
        return None
    try:
        existing = client.find_issue(ISSUE_TITLE)
        if existing is None:
            created = client.create_issue(ISSUE_TITLE, body)
            return _issue_number(created, "created")
        number = _issue_number(existing, "found")
        updated = client.update_issue(number, body)
        _issue_number(updated, "updated")
        return number
    except CutoverError:
        raise
    except Exception:
        raise CutoverError("GitHub issue call failed") from None


def run(
    env=None,
    out=print,
    github=None,
    now=None,
    content_path: Path | str = CONTENT_PATH,
    dns_lookup=None,
    health_check=None,
    checks=None,
    base_url: str = DOMAIN_URL,
    issue: bool = True,
) -> int:
    source = os.environ if env is None else env
    client = github
    try:
        if client is None and issue:
            client = _github_client(source)
        reached, _detail = domain_reached(
            DOMAIN,
            base_url,
            dns_lookup=dns_lookup,
            health_check=health_check,
        )
        if not reached:
            out(WAITING_LINE)
            if issue:
                update_issue(client, WAITING_BODY)
            return 0
        items = default_checks(base_url) if checks is None else checks
        if isinstance(items, dict):
            items = list(items.items())
        results: list[CheckResult] = []
        for name, runner in items:
            try:
                answer = runner() if callable(runner) else runner
            except Exception:
                answer = False
            result = _as_result(name, answer)
            results.append(result)
            out(check_line(result))
        stale = stale_setting_lines(source, content_path=content_path)
        if stale:
            for line in stale:
                out(line)
        else:
            out(NO_STALE)
        if issue:
            update_issue(client, live_body(results, stale, _time_text(now)))
    except CutoverError as error:
        out("Error: %s." % error)
        return 1
    except Exception:
        out("Error: cutover check failed.")
        return 1
    return 0 if all(result.ready for result in results) else 1


def main(argv: list[str] | None = None, out=print) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv:
        out("Error: bad arguments.")
        return 1
    try:
        return run(out=out)
    except Exception:
        out("Error: cutover check failed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

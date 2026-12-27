#!/usr/bin/env python3
"""Check that vacuainterval.com and www point at the Render site.

Run with:

    python scripts/dns_check.py
    python scripts/dns_check.py --json

The script asks a public DNS resolver (Cloudflare DNS over HTTPS), so it needs
no local DNS setup. It prints one plain line for each name: what public DNS
found and what the record should be. It exits 0 only when both names are
correct, and exits 1 until then.

The expected Render target is read from DEPLOY.md, so the script and the
deploy guide cannot drift apart.
"""
from __future__ import annotations

import http.client
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from launch_files import (
    BadArguments,
    ConfigFileError,
    PlainArgumentParser,
    read_config,
)

DEPLOY_PATH = ROOT / "DEPLOY.md"
DOMAIN = "vacuainterval.com"
WWW_NAME = "www." + DOMAIN
EXPECTED_APEX_IP = "216.24.57.1"
DOH_URL = "https://cloudflare-dns.com/dns-query"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 1_000_000
URL_RE = re.compile(r"https?://[^\s`'\"<>)]+")
HOST_RE = re.compile(r"^[A-Za-z0-9.-]+$")

TYPE_NAMES = {
    1: "A",
    2: "NS",
    5: "CNAME",
    6: "SOA",
    16: "TXT",
    28: "AAAA",
}

PARKING_MARKERS = (
    "parking",
    "sedoparking",
    "bodis",
    "afternic",
    "dan.com",
    "hugedomains",
    "above.com",
    "parkingcrew",
    "domainsponsor",
    "ztomy",
    "fastpark",
    "voodoo.com",
    "cashparking",
    "internettraffic",
    "solidhosting.pro",
    "ifreedomains",
    "domaincontrol",
)

PARKING_IPS = frozenset(
    {
        # iFreeDomains / SolidHosting addresses.
        "75.98.175.121",
        "103.191.209.31",
        "103.191.208.222",
        "103.86.176.162",
        # Common registrar and parking-page addresses.
        "3.33.130.190",
        "15.197.148.33",
        "34.102.136.180",
        "62.116.181.25",
        "64.190.63.136",
        "64.190.63.222",
        "91.195.240.8",
        "198.202.142.246",
        "198.202.143.246",
        "217.160.95.94",
        "217.160.141.142",
    }
)


class TargetError(RuntimeError):
    """The expected Render target could not be read from DEPLOY.md."""


@dataclass(frozen=True)
class Answer:
    """One public DNS answer. status is the DNS RCODE (0 ok, 3 not found)."""

    status: int
    records: tuple[tuple[str, str], ...]
    error: str = ""


def normalize_host(value: str) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower().rstrip(".")


def expected_render_host(deploy_path: Path | str = DEPLOY_PATH) -> str:
    """Read the Render service host from DEPLOY.md, the one source of truth."""
    try:
        text = read_config(Path(deploy_path), "DEPLOY.md")
    except ConfigFileError as error:
        raise TargetError(str(error)) from None
    lines = text.splitlines()
    candidates: list[str] = []
    for line in lines:
        if "VACUA_BASE_URL" in line:
            candidates.extend(URL_RE.findall(line))
    candidates.extend(URL_RE.findall(text))
    for raw in candidates:
        try:
            host = urlsplit(raw.rstrip(".,;:")).hostname
        except ValueError:
            continue
        host = normalize_host(host or "")
        if host.endswith(".onrender.com") and HOST_RE.fullmatch(host):
            return host
    raise TargetError("DEPLOY.md: Render target was not found")


def dns_query(
    name: str, record_type: str = "A", timeout: float = TIMEOUT_SECONDS
) -> Answer:
    """Ask Cloudflare's public DNS over HTTPS for one name."""
    url = DOH_URL + "?" + urlencode({"name": name, "type": record_type})
    try:
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/dns-json",
                "User-Agent": "vacua-dns-check/1",
            },
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if isinstance(status, bool) or not isinstance(status, int) or status != 200:
                return Answer(0, (), "DNS check answered HTTP %s" % (status,))
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.URLError as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, TimeoutError):
            return Answer(0, (), "DNS check timed out")
        return Answer(0, (), "DNS check did not answer")
    except TimeoutError:
        return Answer(0, (), "DNS check timed out")
    except (OSError, http.client.HTTPException, ValueError, TypeError):
        return Answer(0, (), "DNS check did not answer")
    if not isinstance(raw, (bytes, bytearray)):
        return Answer(0, (), "DNS check gave a bad answer")
    if len(raw) > MAX_RESPONSE_BYTES:
        return Answer(0, (), "DNS check answer was too large")
    try:
        data = json.loads(bytes(raw).decode("utf-8"))
    except (UnicodeDecodeError, TypeError, ValueError):
        return Answer(0, (), "DNS check gave a bad answer")
    if not isinstance(data, dict):
        return Answer(0, (), "DNS check gave a bad answer")
    code = data.get("Status")
    if isinstance(code, bool) or not isinstance(code, int):
        return Answer(0, (), "DNS check gave a bad answer")
    answers = data.get("Answer") or []
    if not isinstance(answers, list):
        return Answer(0, (), "DNS check gave a bad answer")
    records: list[tuple[str, str]] = []
    for item in answers:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if isinstance(kind, bool):
            continue
        if isinstance(kind, int):
            kind_name = TYPE_NAMES.get(kind, "")
        elif isinstance(kind, str):
            kind_name = kind.upper()
        else:
            kind_name = ""
        value = item.get("data")
        if kind_name in ("A", "CNAME", "AAAA") and isinstance(value, str) and value.strip():
            records.append((kind_name, value.strip()))
    return Answer(code, tuple(records))


def _record_list(records: tuple[tuple[str, str], ...]) -> tuple[list[str], list[str]]:
    cnames = [normalize_host(value) for kind, value in records if kind == "CNAME"]
    ips = [value for kind, value in records if kind == "A"]
    return cnames, ips


def _is_parking(records: tuple[tuple[str, str], ...]) -> bool:
    cnames, ips = _record_list(records)
    for target in cnames:
        if any(marker in target for marker in PARKING_MARKERS):
            return True
    return any(ip in PARKING_IPS for ip in ips)


def _found_summary(records: tuple[tuple[str, str], ...]) -> str:
    cnames, ips = _record_list(records)
    parts: list[str] = []
    if cnames:
        parts.append("CNAME to " + ", ".join(cnames))
    if ips:
        parts.append("A " + ", ".join(ips))
    return "; ".join(parts)


def _expected_text(name: str, target: str) -> str:
    if name == DOMAIN:
        return "A %s (or CNAME/ALIAS to %s)" % (EXPECTED_APEX_IP, target)
    return "CNAME to %s" % target


def _target_addresses(resolver, target: str) -> set[str]:
    """Ask what addresses the Render target answers with now."""
    try:
        answer = resolver(target, "A")
    except Exception:
        return set()
    if not isinstance(answer, Answer):
        return set()
    _cnames, ips = _record_list(answer.records)
    return set(ips)


def evaluate_name(
    name: str,
    answer: Answer,
    target: str,
    target_ips=(),
) -> dict:
    """Build the plain result for one name from one DNS answer.

    A root CNAME may be flattened by the DNS host into A records. The checker
    accepts those records when they match what the Render target resolves to
    at the same moment.
    """
    expected = _expected_text(name, target)
    base = {
        "name": name,
        "should_be": expected,
        "ok": False,
        "status": "wrong address",
        "found": "",
        "records": [{"type": kind, "value": value} for kind, value in answer.records],
    }
    if answer.error:
        base["found"] = "could not check: " + answer.error
        base["status"] = "error"
        return base
    if answer.status == 3:
        base["found"] = "no record yet"
        base["status"] = "no record yet"
        return base
    if not answer.records:
        base["found"] = "no record yet"
        base["status"] = "no record yet"
        return base
    if _is_parking(answer.records):
        base["found"] = "registrar parking page (" + _found_summary(answer.records) + ")"
        base["status"] = "registrar parking page"
        return base

    cnames, ips = _record_list(answer.records)
    base["found"] = _found_summary(answer.records)
    if name == DOMAIN:
        if target in cnames:
            base["ok"] = True
            base["status"] = "correct"
            return base
        a_only = not cnames
        if a_only and set(ips) == {EXPECTED_APEX_IP}:
            base["ok"] = True
            base["status"] = "correct"
            return base
        target_set = set(target_ips or ())
        if a_only and target_set and set(ips) == target_set:
            base["ok"] = True
            base["status"] = "correct"
            return base
        base["status"] = "wrong address"
        return base

    if target in cnames and not ips:
        base["ok"] = True
        base["status"] = "correct"
        return base
    if target in cnames:
        # A CNAME answer may include the resolved A record. That is still good.
        base["ok"] = True
        base["status"] = "correct"
        return base
    base["status"] = "wrong address"
    return base


def _line(result: dict) -> str:
    suffix = "correct" if result["ok"] else result["status"]
    return "%s: found %s; should be %s; %s." % (
        result["name"],
        result["found"],
        result["should_be"],
        suffix,
    )


def run(
    resolver=dns_query,
    out=print,
    as_json: bool = False,
    deploy_path: Path | str = DEPLOY_PATH,
) -> int:
    try:
        target = expected_render_host(deploy_path)
    except TargetError as error:
        if as_json:
            out(json.dumps({"ok": False, "error": str(error)}))
        else:
            out("Error: %s" % error)
        return 1

    target_ips = _target_addresses(resolver, target)
    results: list[dict] = []
    for name in (DOMAIN, WWW_NAME):
        try:
            answer = resolver(name, "A")
        except Exception:
            answer = Answer(0, (), "DNS query failed")
        if not isinstance(answer, Answer):
            answer = Answer(0, (), "DNS check gave a bad answer")
        results.append(evaluate_name(name, answer, target, target_ips))

    ok = all(result["ok"] for result in results)
    if as_json:
        out(
            json.dumps(
                {
                    "ok": ok,
                    "domain": DOMAIN,
                    "expected": {
                        "cname_target": target,
                        "apex_ip": EXPECTED_APEX_IP,
                    },
                    "names": results,
                },
                indent=2,
            )
        )
    else:
        for result in results:
            out(_line(result))
    return 0 if ok else 1


def main(argv: list[str] | None = None, out=print) -> int:
    parser = PlainArgumentParser(
        description="Check that vacuainterval.com and www point at the Render site."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print a JSON copy of the result",
    )
    try:
        args = parser.parse_args(argv)
    except BadArguments:
        out("Error: bad arguments.")
        return 1
    try:
        return run(out=out, as_json=args.json)
    except Exception:
        out("Error: DNS check failed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

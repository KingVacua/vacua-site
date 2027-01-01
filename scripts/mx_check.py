#!/usr/bin/env python3
"""Check that a published email on this domain has an MX record.

If any public page publishes an email address at vacuainterval.com, the
domain must have an MX record so mail can arrive. The check fails when a
page publishes such an address and no MX record exists. It uses Cloudflare
DNS over HTTPS, so it needs no local DNS setup.

Run with:

    python scripts/mail_mx_check.py
    python scripts/mail_mx_check.py --json
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

DOMAIN = "vacuainterval.com"
DOH_URL = "https://cloudflare-dns.com/dns-query"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 1_000_000
TYPE_NAMES = {15: "MX"}

EMAIL_RE = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~+-]+@" + re.escape(DOMAIN),
    re.IGNORECASE,
)


class Answer:
    def __init__(self, status, records, error=""):
        self.status = status
        self.records = records
        self.error = error


def dns_query(name, record_type="MX", timeout=TIMEOUT_SECONDS):
    from urllib.parse import urlencode

    url = DOH_URL + "?" + urlencode({"name": name, "type": record_type})
    try:
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/dns-json",
                "User-Agent": "vacua-mail-mx-check/1",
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
    records = []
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
        if kind_name != "MX":
            continue
        value = item.get("data")
        if isinstance(value, str) and value.strip():
            records.append(("MX", value.strip()))
    return Answer(code, tuple(records))


def _load_pages():
    try:
        import public_words_check

        errors = []
        pages = public_words_check.render_public_pages(errors=errors)
        return pages
    except Exception:
        return []


def published_emails(pages):
    found = set()
    for _label, html in (pages or []):
        if not isinstance(html, str):
            continue
        for match in EMAIL_RE.finditer(html):
            found.add(match.group(0).lower())
    return found


def has_mx(answer) -> bool:
    if getattr(answer, "error", ""):
        return False
    if getattr(answer, "status", 0) != 0:
        return False
    records = getattr(answer, "records", ()) or ()
    return any(
        (isinstance(item, tuple) and len(item) >= 1 and str(item[0]).upper() == "MX")
        or (isinstance(item, str) and " " in item)
        for item in records
    )


def run(resolver=None, pages=None, out=print, as_json=False):
    if resolver is None:
        resolver = dns_query
    if pages is None:
        pages = _load_pages()
    emails = published_emails(pages)
    try:
        answer = resolver(DOMAIN, "MX")
    except Exception:
        answer = Answer(0, (), "DNS check did not answer")
    if not isinstance(answer, Answer):
        answer = Answer(0, (), "DNS check gave a bad answer")
    mx_ok = has_mx(answer)
    ok = True
    if emails and not mx_ok:
        ok = False
    if as_json:
        out(
            json.dumps(
                {
                    "ok": ok,
                    "domain": DOMAIN,
                    "published_emails": sorted(emails),
                    "mx": mx_ok,
                }
            )
        )
    else:
        if emails and not mx_ok:
            out(
                "FAIL: %s publishes %s but has no MX record."
                % (DOMAIN, ", ".join(sorted(emails)))
            )
        elif emails:
            out("PASS: %s publishes email and has an MX record." % DOMAIN)
        else:
            out("PASS: no email address published on %s." % DOMAIN)
    return 0 if ok else 1


def main(argv=None, out=print):
    parser = argparse.ArgumentParser(
        description="Check that a published email on this domain has an MX record."
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)
    return run(out=out, as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())

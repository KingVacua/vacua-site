#!/usr/bin/env python3
"""Weekly check of both payment links.

Opens each configured payment link and requires the payee name on the page:
"Jermont Powell" for PayPal and "@VacuaInterval" for Cash App. HTTP 200 alone
is not a pass: a dead PayPal.Me profile answers 200 with "We can't find this
profile". A safety or fraud check page is a failure and is never worked around.

Exit 0 only when both links are set and both pages show the payee name.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import payments

STATUS_FILE = ROOT / "app" / "data" / "payment_links_status.json"
REQUIRED = (
    ("paypal", "Jermont Powell", "VACUA_PAYPAL_LINK"),
    ("cashapp", "@VacuaInterval", "VACUA_SQUARE_LINK"),
)
BLOCK_MARKERS = (
    "we can't find this profile",
    "we cannot find this profile",
    "profile not found",
    "captcha",
    "verify you are human",
    "are you a robot",
    "unusual activity",
    "security check",
)
MAX_BYTES = 2 * 1024 * 1024


def _plain_text(body: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", body)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fetch(url: str, timeout: int = 20) -> tuple[int, str]:
    """Fetch one public link with a plain GET. Return status and body."""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "VacuaInterval-PaymentLinkCheck/1.0 (+https://vacuainterval.com)",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_BYTES + 1)
            return int(response.status), raw[:MAX_BYTES].decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        raw = error.read(MAX_BYTES) if hasattr(error, "read") else b""
        return int(error.code), raw.decode("utf-8", "replace")


def check_link(name: str, url: str, required: str, fetcher=fetch) -> tuple[bool, str]:
    """Return (ok, line) for one link. A 200 without the payee name fails."""
    if not url:
        return False, "%s FAIL: setting is empty or not a valid https link" % name
    try:
        status, body = fetcher(url)
    except Exception as error:
        return False, "%s FAIL: could not open the link (%s)" % (name, type(error).__name__)
    text = _plain_text(body)
    lowered = text.lower()
    if status != 200:
        return False, "%s FAIL: HTTP %s" % (name, status)
    for marker in BLOCK_MARKERS:
        if marker in lowered:
            return False, "%s FAIL: HTTP 200 but the page is a missing profile or safety check (%s)" % (name, marker)
    if required.lower() not in lowered:
        return False, "%s FAIL: HTTP 200 but the payee name %r is not on the page" % (name, required)
    return True, "%s OK: HTTP 200 and payee name %r found" % (name, required)


def run(links: dict | None = None, fetcher=fetch) -> dict:
    """Check both links and return one status dict."""
    configured = links if links is not None else payments.links()
    results = []
    ok = True
    for key, required, setting in REQUIRED:
        passed, line = check_link(setting, configured.get(key, ""), required, fetcher=fetcher)
        ok = ok and passed
        results.append({"key": key, "ok": passed, "line": line})
    failures = [item["line"] for item in results if not item["ok"]]
    return {
        "ok": ok,
        "checked": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "lines": [item["line"] for item in results],
        "failures": failures,
    }


def write_status(status: dict, path: Path = STATUS_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(status, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", default=str(STATUS_FILE))
    args = parser.parse_args(argv)
    status = run()
    write_status(status, Path(args.status))
    for line in status["lines"]:
        print(line)
    if not status["ok"]:
        print("FAIL: payment link check failed; the owner dashboard shows this failure.")
        return 1
    print("PASS: both payment links show the payee name.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

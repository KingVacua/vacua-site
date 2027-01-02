#!/usr/bin/env python3
"""Open or update one loud GitHub issue when the payment link check fails."""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUS = ROOT / "app" / "data" / "payment_links_status.json"
MARKER = "<!-- payment-links-check -->"
TITLE = "Payment link check failed"


def main() -> int:
    token = os.environ.get("GH_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not token or not repo:
        print("FAIL: GH_TOKEN and GITHUB_REPOSITORY are needed to open the failure issue.")
        return 1
    status = json.loads(STATUS.read_text(encoding="utf-8"))
    if status.get("ok"):
        print("Payment link check passed; no issue to open.")
        return 0
    failures = status.get("failures") or ["The check failed."]
    body = (
        MARKER
        + "\n\n"
        + "\n".join("- " + str(item) for item in failures)
        + "\n\nFix the link or the payee page. Never work around a safety or fraud check."
    )
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "VacuaInterval-PaymentLinkCheck/1.0",
    }
    url = "https://api.github.com/repos/%s/issues?state=open&per_page=100" % repo
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as response:
        issues = json.load(response)
    found = [item for item in issues if isinstance(item, dict) and MARKER in str(item.get("body") or "")]
    payload = json.dumps({"title": TITLE, "body": body}).encode("utf-8")
    if found:
        target = "https://api.github.com/repos/%s/issues/%s" % (repo, found[0].get("number"))
        method = "PATCH"
    else:
        target = "https://api.github.com/repos/%s/issues" % repo
        method = "POST"
    request = urllib.request.Request(target, data=payload, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        issue = json.load(response)
    print("Failure issue: %s" % issue.get("html_url", "opened"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

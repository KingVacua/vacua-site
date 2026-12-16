"""Read the newest customers and their state for the private owner page."""
from __future__ import annotations

import json
import urllib.request

RAW_INDEX_URL = (
    "https://raw.githubusercontent.com/KingVacua/pre-push-audit/main/customers/index.json"
)
USER_AGENT = "kingvacua-vacua-site"
MAX_CUSTOMERS = 100


def parse_index(raw):
    """Return the customer rows from the onboarding index JSON."""
    data = json.loads(raw)
    rows = data.get("customers") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("the customer index has no customers list")
    customers = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        repository = str(row.get("repository") or "").strip()
        state = str(row.get("state") or "").strip()
        if not repository or not state:
            continue
        customers.append(
            {
                "repository": repository,
                "state": state,
                "updated": str(row.get("updated") or ""),
            }
        )
    return customers


def fetch_customers(
    url=RAW_INDEX_URL, opener=urllib.request.urlopen, timeout=3.0, limit=MAX_CUSTOMERS
):
    """Fetch the index and return the newest customers first."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=timeout) as response:
        raw = response.read()
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    customers = parse_index(raw)
    customers.sort(
        key=lambda item: (item.get("updated") or "", item.get("repository") or ""),
        reverse=True,
    )
    return customers[: int(limit)]

#!/usr/bin/env python3
"""Generate the public hashed allowlist from the private register."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTER_CANDIDATES = (
    Path(os.environ.get("TRADE_SECRET_REGISTER", "")),
    Path("/workspace/chats/c944dae9807a670c1abd1286/private/trade_secrets.json"),
    ROOT / "private" / "trade_secrets.json",
    ROOT / ".private" / "trade_secrets.json",
)
DEFAULT_OUTPUT = Path(__file__).resolve().parent / "trade_secret_allowlist.json"


def find_register() -> Path:
    for candidate in DEFAULT_REGISTER_CANDIDATES:
        if candidate and str(candidate).strip() and candidate.is_file():
            return candidate
    raise SystemExit("FAIL: private register not found")


def main() -> int:
    register_path = find_register()
    data = json.loads(register_path.read_text(encoding="utf-8"))
    terms = set()
    capabilities = []
    for entry in data if isinstance(data, list) else []:
        if not isinstance(entry, dict):
            continue
        name = entry.get("capability")
        if isinstance(name, str) and name:
            capabilities.append(name)
        for term in entry.get("keep_out", []) if isinstance(entry.get("keep_out"), list) else []:
            if isinstance(term, str) and term.strip():
                terms.add(term.strip())
    allowlist = {
        "version": 1,
        "capabilities": capabilities,
        "terms": [{"hash": hashlib.sha256(term.lower().encode("utf-8")).hexdigest(), "length": len(term)} for term in sorted(terms)],
    }
    output = Path(os.environ.get("TRADE_SECRET_ALLOWLIST", str(DEFAULT_OUTPUT)))
    output.write_text(json.dumps(allowlist, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("PASS: wrote %d hashed keep-out terms" % len(terms))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

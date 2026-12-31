#!/usr/bin/env python3
"""Guard data files that cannot be checked by a byte-for-byte rebuild.

This module covers three kinds of data:
* version_history.json is append-only history, checked as a chain.
* feed JSON files are checked for maximum age.
* site_sponsor.json is checked for shape only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "app" / "data"
VERSION_HISTORY_PATH = DATA_DIR / "version_history.json"
VERSION_CHAIN_PATH = DATA_DIR / "version_history.chain.json"
SPONSOR_PATH = DATA_DIR / "site_sponsor.json"

FEED_FILES = (
    "industry_problems.json",
    "live_problems.json",
    "problem_cards.json",
    "services_live.json",
    "services_problems.json",
    "tech_industry_problems.json",
    "tech_problems.json",
)

# One place that declares the maximum age of each feed file.
FEED_MAX_AGE_DAYS = {name: 14 for name in FEED_FILES}

_CHAIN_METADATA_KEYS = {"chain_hash", "entry_hash", "previous_hash", "chain"}


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _entry_version(entry, index):
    if not isinstance(entry, dict):
        return "entry %d" % index
    for key in ("version", "version_string", "content_hash"):
        value = entry.get(key)
        if value not in (None, ""):
            return str(value)
    page = entry.get("page")
    date = entry.get("date")
    if page not in (None, "") or date not in (None, ""):
        return "%s %s" % (page if page not in (None, "") else "entry", date if date not in (None, "") else "").strip()
    return "entry %d" % index


def _canonical_entry(entry):
    if not isinstance(entry, dict):
        return json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    clean = {
        key: value
        for key, value in entry.items()
        if key not in _CHAIN_METADATA_KEYS
    }
    return json.dumps(clean, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_version_chain(entries):
    previous = ""
    result = []
    for entry in entries:
        payload = previous + "\n" + _canonical_entry(entry)
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        result.append(digest)
        previous = digest
    return result


def _normalize_chain_expected(expected):
    if expected is None:
        return []
    if isinstance(expected, dict):
        expected = (
            expected.get("entries")
            or expected.get("chain")
            or expected.get("hashes")
            or []
        )
    records = []
    for item in expected:
        if isinstance(item, str):
            records.append({"hash": item, "version": None})
        elif isinstance(item, dict):
            digest = (
                item.get("hash")
                or item.get("chain_hash")
                or item.get("entry_hash")
            )
            version = item.get("version") or item.get("version_string")
            records.append({"hash": digest, "version": version})
    return records


def _stored_chain_hashes(entries):
    result = []
    for entry in entries:
        if not isinstance(entry, dict):
            result.append(None)
            continue
        value = None
        for key in ("chain_hash", "entry_hash"):
            if key in entry:
                value = entry.get(key)
                break
        result.append(value)
    return result


def write_version_chain(entries, path=VERSION_CHAIN_PATH):
    hashes = compute_version_chain(entries)
    records = [
        {
            "index": index + 1,
            "version": _entry_version(entries[index], index + 1),
            "hash": hashes[index],
        }
        for index in range(len(entries))
    ]
    _write_json(path, {"entries": records})
    return Path(path)


def check_version_history_chain(
    entries=None,
    path=None,
    chain_path=None,
    expected=None,
    now=None,
):
    """Return a list of failure messages. An empty list means the chain is intact."""
    if entries is None:
        target = Path(path) if path is not None else VERSION_HISTORY_PATH
        try:
            entries = _read_json(target)
        except Exception as exc:
            return ["FAIL: version history could not be read: %s" % exc]
    if not isinstance(entries, list):
        return ["FAIL: version history must be a list"]

    computed = compute_version_chain(entries)

    # If entries carry their own chain hashes, verify them too.
    failures = []
    stored = _stored_chain_hashes(entries)
    if any(value not in (None, "") for value in stored):
        for index, value in enumerate(stored):
            if value not in (None, "") and value != computed[index]:
                version = _entry_version(entries[index], index + 1)
                failures.append(
                    "FAIL: version history chain broken at entry %d (%s): "
                    "stored hash does not match recomputed hash"
                    % (index + 1, version)
                )
        if failures:
            return failures

    if expected is None:
        if chain_path is None:
            chain_path = VERSION_CHAIN_PATH
        chain_path = Path(chain_path)
        if chain_path.is_file():
            try:
                expected = _read_json(chain_path)
            except Exception as exc:
                return ["FAIL: version history chain baseline could not be read: %s" % exc]
        else:
            expected = []

    expected_records = _normalize_chain_expected(expected)
    if not expected_records:
        # No baseline is available yet. Report nothing rather than guessing.
        return []

    if len(entries) < len(expected_records):
        index = len(entries)
        version = expected_records[index].get("version")
        if not version:
            version = "entry %d" % (index + 1)
        return [
            "FAIL: version history chain broken at entry %d (%s): entry removed"
            % (index + 1, version)
        ]

    for index in range(min(len(entries), len(expected_records))):
        expected_hash = expected_records[index].get("hash")
        if expected_hash and computed[index] != expected_hash:
            version = _entry_version(entries[index], index + 1)
            return [
                "FAIL: version history chain broken at entry %d (%s): "
                "expected %s, got %s"
                % (index + 1, version, str(expected_hash)[:12], computed[index][:12])
            ]

    return []


def _feed_timestamp(data):
    if not isinstance(data, dict):
        return ""
    for key in ("last_checked_at", "refreshed_at", "updated_at", "last_refreshed_at"):
        value = data.get(key)
        if value not in (None, ""):
            return str(value)
    return ""


def _parse_timestamp(value):
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def check_feed_age(path, max_age_days=None, now=None, max_ages=None):
    """Return failure messages for a feed file that is too old."""
    path = Path(path)
    if max_age_days is None:
        if max_ages and path.name in max_ages:
            max_age_days = max_ages[path.name]
        elif path.name in FEED_MAX_AGE_DAYS:
            max_age_days = FEED_MAX_AGE_DAYS[path.name]
        else:
            max_age_days = 14

    try:
        data = _read_json(path)
    except Exception as exc:
        return ["FAIL: %s could not be read: %s" % (path, exc)]

    timestamp = _feed_timestamp(data)
    if not timestamp:
        # Unknown age is reported by the caller, not treated as a failure.
        return []

    checked_at = _parse_timestamp(timestamp)
    if checked_at is None:
        return ["FAIL: %s has an invalid refresh timestamp %r" % (path, timestamp)]

    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    age_days = (now - checked_at).days
    if age_days > max_age_days:
        return [
            "FAIL: %s is %d days old (max %d)"
            % (path, age_days, max_age_days)
        ]
    return []


def describe_feed_age(path, now=None):
    path = Path(path)
    try:
        data = _read_json(path)
    except Exception:
        return "unreadable"
    timestamp = _feed_timestamp(data)
    if not timestamp:
        return "unknown age"
    checked_at = _parse_timestamp(timestamp)
    if checked_at is None:
        return "invalid timestamp"
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=timezone.utc)
    return "%d days old" % (now - checked_at).days


def _is_well_formed_url(value):
    if not isinstance(value, str) or not value.strip():
        return False
    parsed = urlparse(value.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def check_sponsor_shape(data):
    """Return failure messages for a malformed sponsor file."""
    errors = []
    if not isinstance(data, dict):
        return ["FAIL: site_sponsor.json must be an object"]

    for key in ("rates", "slots"):
        if key not in data:
            errors.append("FAIL: site_sponsor.json missing required key %r" % key)

    rates = data.get("rates")
    slots = data.get("slots")

    if not isinstance(rates, dict):
        if "rates" in data:
            errors.append("FAIL: site_sponsor.json key 'rates' must be an object")
    else:
        for rate_key in ("header", "footer"):
            if rate_key not in rates:
                errors.append(
                    "FAIL: site_sponsor.json rates missing required key %r" % rate_key
                )
            elif not isinstance(rates.get(rate_key), str):
                errors.append(
                    "FAIL: site_sponsor.json rates.%s must be text" % rate_key
                )

    if not isinstance(slots, dict):
        if "slots" in data:
            errors.append("FAIL: site_sponsor.json key 'slots' must be an object")
        slots = {}
    else:
        for slot_key in ("header", "footer"):
            if slot_key not in slots:
                errors.append(
                    "FAIL: site_sponsor.json slots missing required key %r" % slot_key
                )

    slot_required = ("enabled", "name", "url", "line", "start", "end")
    enabled_names = []
    for slot_key in ("header", "footer"):
        slot = slots.get(slot_key)
        if not isinstance(slot, dict):
            if slot_key in slots:
                errors.append(
                    "FAIL: site_sponsor.json slots.%s must be an object" % slot_key
                )
            continue
        for field in slot_required:
            if field not in slot:
                errors.append(
                    "FAIL: site_sponsor.json slots.%s missing required key %r"
                    % (slot_key, field)
                )
        enabled = slot.get("enabled")
        name = slot.get("name", "")
        url = slot.get("url", "")

        if enabled is True:
            if not isinstance(name, str) or not name.strip():
                errors.append(
                    "FAIL: site_sponsor.json slots.%s.name must not be empty" % slot_key
                )
            else:
                enabled_names.append(name.strip())
            if url not in (None, "") and not _is_well_formed_url(url):
                errors.append(
                    "FAIL: site_sponsor.json slots.%s.url is not a well-formed link"
                    % slot_key
                )
            if url in (None, ""):
                errors.append(
                    "FAIL: site_sponsor.json slots.%s.url is not a well-formed link"
                    % slot_key
                )
        else:
            if name not in (None, "") and (not isinstance(name, str) or not name.strip()):
                errors.append(
                    "FAIL: site_sponsor.json slots.%s.name must not be empty" % slot_key
                )
            if url not in (None, "") and not _is_well_formed_url(url):
                errors.append(
                    "FAIL: site_sponsor.json slots.%s.url is not a well-formed link"
                    % slot_key
                )

    seen = set()
    for name in enabled_names:
        lowered = name.lower()
        if lowered in seen:
            errors.append(
                "FAIL: site_sponsor.json has a duplicate sponsor name %r" % name
            )
        seen.add(lowered)

    return errors


def check_sponsor(path=None):
    target = Path(path) if path is not None else SPONSOR_PATH
    try:
        data = _read_json(target)
    except Exception as exc:
        return ["FAIL: site_sponsor.json could not be read: %s" % exc]
    return check_sponsor_shape(data)


def main(argv=None):
    if argv is None:
        argv = []
    parser = argparse.ArgumentParser(description="Guard data files that have no rebuild generator.")
    parser.add_argument("--now", help="ISO timestamp to use as 'now' for age checks.")
    args = parser.parse_args(argv)

    if args.now:
        now = _parse_timestamp(args.now)
        if now is None:
            print("FAIL: invalid --now timestamp %r" % args.now, file=sys.stderr)
            return 2
    else:
        now = datetime.now(timezone.utc)

    failures = 0

    # Version history chain.
    try:
        entries = _read_json(VERSION_HISTORY_PATH)
    except Exception as exc:
        entries = None
        version_errors = ["FAIL: version history could not be read: %s" % exc]
    else:
        version_errors = check_version_history_chain(entries=entries, now=now)
    count = len(entries) if isinstance(entries, list) else 0
    status = "PASS" if not version_errors else "FAIL"
    print("chain: %s (entries: %d) %s" % (VERSION_HISTORY_PATH.relative_to(ROOT), count, status))
    for error in version_errors:
        print(error)
        failures += 1

    # Feed freshness.
    for name in FEED_FILES:
        path = DATA_DIR / name
        max_age = FEED_MAX_AGE_DAYS[name]
        errors = check_feed_age(path, max_age_days=max_age, now=now)
        age = describe_feed_age(path, now=now)
        status = "FAIL" if errors else "PASS"
        print("age: %s (max %d days, %s) %s" % (path.relative_to(ROOT), max_age, age, status))
        for error in errors:
            print(error)
            failures += 1

    # Sponsor shape.
    sponsor_errors = check_sponsor()
    status = "PASS" if not sponsor_errors else "FAIL"
    print("shape: %s %s" % (SPONSOR_PATH.relative_to(ROOT), status))
    for error in sponsor_errors:
        print(error)
        failures += 1

    if failures:
        print("Data guard check failed: %d issue(s)." % failures)
        return 1
    print("All data guards passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


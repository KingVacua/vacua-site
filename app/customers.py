"""Read the newest customers and their state for the private owner page."""
from __future__ import annotations

import json
import math
import urllib.request
from urllib.parse import urlsplit

RAW_INDEX_URL = (
    "https://raw.githubusercontent.com/KingVacua/pre-push-audit/main/customers/index.json"
)
USER_AGENT = "kingvacua-vacua-site"
MAX_CUSTOMERS = 100
MAX_INDEX_BYTES = 1_000_000
MAX_INDEX_ROWS = 1000
MAX_REPOSITORY_LENGTH = 300
MAX_STATE_LENGTH = 100
MAX_UPDATED_LENGTH = 64
MAX_URL_LENGTH = 2048
MAX_TIMEOUT = 30.0


class _FeedError(Exception):
    """One plain index fetch problem for the owner page."""


def _has_bad_control(value: str) -> bool:
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def parse_index(raw):
    """Return complete customer rows from the onboarding index JSON.

    Bad rows are skipped. Duplicate repositories keep the newest record.
    States such as removed or cancelled stay in the list with other records.
    """
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_INDEX_BYTES:
            raise ValueError("the customer index is too large")
        try:
            text = bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("the customer index is not valid UTF-8 text") from None
    elif isinstance(raw, str):
        if len(raw) > MAX_INDEX_BYTES:
            raise ValueError("the customer index is too large")
        try:
            oversized = len(raw.encode("utf-8")) > MAX_INDEX_BYTES
        except UnicodeEncodeError:
            raise ValueError("the customer index is not valid text") from None
        if oversized:
            raise ValueError("the customer index is too large")
        text = raw
    else:
        raise ValueError("the customer index is not text")
    if not text.strip():
        raise ValueError("the customer index is empty")
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("the customer index is not valid JSON") from None
    rows = data.get("customers") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("the customer index has no customers list")
    if len(rows) > MAX_INDEX_ROWS:
        raise ValueError("the customer index has too many rows")
    selected: dict[str, dict] = {}
    order: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        repository = row.get("repository")
        state = row.get("state")
        updated = row.get("updated")
        if not isinstance(repository, str) or not isinstance(state, str):
            continue
        if updated is None:
            updated = ""
        elif not isinstance(updated, str):
            continue
        repository = repository.strip()
        state = state.strip()
        updated = updated.strip()
        if not repository or not state:
            continue
        if (
            len(repository) > MAX_REPOSITORY_LENGTH
            or len(state) > MAX_STATE_LENGTH
            or len(updated) > MAX_UPDATED_LENGTH
        ):
            continue
        if (
            _has_bad_control(repository)
            or _has_bad_control(state)
            or _has_bad_control(updated)
        ):
            continue
        item = {
            "repository": repository,
            "state": state,
            "updated": updated,
        }
        existing = selected.get(repository)
        if existing is None:
            order.append(repository)
            selected[repository] = item
        elif updated >= existing["updated"]:
            selected[repository] = item
    return [selected[repository] for repository in order]


def _safe_url(url) -> str:
    if not isinstance(url, str):
        raise ValueError("the customer index address is not valid")
    clean = url.strip()
    if (
        not clean
        or len(clean) > MAX_URL_LENGTH
        or _has_bad_control(clean)
        or any(char.isspace() for char in clean)
    ):
        raise ValueError("the customer index address is not valid")
    try:
        parts = urlsplit(clean)
        host = parts.hostname
        _port = parts.port
    except ValueError:
        raise ValueError("the customer index address is not valid") from None
    if (
        parts.scheme.lower() != "https"
        or not host
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise ValueError("the customer index address is not valid")
    return clean


def _safe_timeout(timeout) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError("the customer index timeout is not valid")
    value = float(timeout)
    if not math.isfinite(value) or value <= 0 or value > MAX_TIMEOUT:
        raise ValueError("the customer index timeout is not valid")
    return value


def _safe_limit(limit) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("the customer index limit is not valid")
    if limit < 0:
        raise ValueError("the customer index limit is not valid")
    return min(limit, MAX_CUSTOMERS)


def _status_value(value) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        clean = value.strip()
        if clean.isascii() and clean.isdigit() and len(clean) <= 3:
            return int(clean)
    return None


def _read_body(response):
    try:
        raw = response.read(MAX_INDEX_BYTES + 1)
    except TypeError:
        raw = response.read()
    if not isinstance(raw, (str, bytes, bytearray)):
        raise _FeedError("the customer index body is not valid")
    if len(raw) > MAX_INDEX_BYTES:
        raise _FeedError("the customer index is too large")
    return raw


def fetch_customers(
    url=RAW_INDEX_URL, opener=None, timeout=3.0, limit=MAX_CUSTOMERS
):
    """Fetch the index and return the newest customers first."""
    clean_url = _safe_url(url)
    if opener is None:
        opener = urllib.request.urlopen
    if not callable(opener):
        raise ValueError("the customer index opener is not valid")
    clean_timeout = _safe_timeout(timeout)
    clean_limit = _safe_limit(limit)
    try:
        request = urllib.request.Request(
            clean_url, headers={"User-Agent": USER_AGENT}
        )
    except Exception:
        raise ValueError("the customer index address is not valid") from None
    try:
        with opener(request, timeout=clean_timeout) as response:
            status = _status_value(getattr(response, "status", 200))
            if status is None:
                raise _FeedError("the customer index request failed")
            if not 200 <= status < 300:
                if 100 <= status <= 999:
                    raise _FeedError(
                        "the customer index request failed: status %d" % status
                    )
                raise _FeedError("the customer index request failed")
            raw = _read_body(response)
    except _FeedError as error:
        raise ValueError(str(error)) from None
    except Exception:
        raise ValueError("the customer index is not available") from None
    customers = parse_index(raw)
    customers.sort(
        key=lambda item: (item.get("updated") or "", item.get("repository") or ""),
        reverse=True,
    )
    return customers[:clean_limit]

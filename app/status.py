"""Private audit status lookup and one-time status link mail.

The raw key lives only in the customer mail link. The store keeps its SHA-256
hash. A bad key, an old row with no key, a revoked key or a store failure all
look the same to the visitor: not found.
"""
from __future__ import annotations

import hmac
from urllib.parse import urlsplit

from app import emailer, store, tokens

MAX_KEY_LENGTH = 256
MAX_REPO_NAME = 36
STATUS_WORDS = {
    "not_started": "Not started",
    "queued": "Queued",
    "running": "Running",
    "ready": "Ready",
    "failed": "Failed",
}


def key_is_well_formed(key) -> bool:
    if not isinstance(key, str) or not key or len(key) > MAX_KEY_LENGTH:
        return False
    if not key.isascii():
        return False
    return all(ch.isalnum() or ch in "-_" for ch in key)


def repository_name(repository) -> str:
    """Show only the repository name, never the owner, URL or host."""
    if not isinstance(repository, str):
        return "Repository"
    text = repository.strip()
    if not text:
        return "Repository"
    try:
        parts = urlsplit(text)
        if parts.scheme or parts.netloc:
            path = parts.path
        else:
            path = text.split("?", 1)[0].split("#", 1)[0]
    except Exception:
        path = text
    name = path.rstrip("/").rsplit("/", 1)[-1]
    if name.endswith(".git"):
        name = name[:-4]
    name = "".join(ch for ch in name if ord(ch) >= 32 and ord(ch) != 127).strip()
    if not name:
        return "Repository"
    if len(name) > MAX_REPO_NAME:
        name = name[: MAX_REPO_NAME - 1].rstrip() + "…"
    return name


def safe_report_url(value) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > 2048:
        return ""
    if any(ord(ch) < 33 or ord(ch) == 127 for ch in text):
        return ""
    try:
        parts = urlsplit(text)
        parts.port
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https"):
        return ""
    if not parts.hostname or parts.username is not None or parts.password is not None:
        return ""
    return text


def lookup(key) -> dict | None:
    """Return the four public page fields, or None for every non-match."""
    if not key_is_well_formed(key):
        return None
    digest = tokens.fingerprint(key)
    if not digest:
        return None
    try:
        row = store.service_request_by_status_key(digest)
    except Exception:
        return None
    if not row:
        return None
    word = STATUS_WORDS.get(row.get("audit_status", ""))
    changed_day = row.get("changed_day", "")
    if not word or not isinstance(changed_day, str) or not changed_day:
        return None
    report_url = ""
    if row.get("audit_status") == "ready":
        report_url = safe_report_url(row.get("report_url", ""))
    return {
        "repository": repository_name(row.get("repository", "")),
        "status": word,
        "changed": changed_day,
        "report_url": report_url,
    }


def send_link_once(request_id: int, status_key: str, link: str) -> str:
    """Mail one private status link for one request row, once.

    Return the mail status. A row with no stored key is never given one.
    """
    if not key_is_well_formed(status_key):
        return "failed"
    digest = tokens.fingerprint(status_key)
    if not digest:
        return "failed"
    try:
        state = store.service_request_status_link_state(request_id)
    except Exception:
        return "failed"
    if not state or state.get("status_link_mailed_at"):
        return "skipped"
    stored = state.get("status_key_hash", "")
    if not stored or not hmac.compare_digest(stored, digest):
        return "failed"
    try:
        status = emailer.send_status_link(
            state["email"], state["repository"], link
        )
    except Exception:
        return "failed"
    if status == "sent":
        try:
            store.mark_service_request_status_link_mailed(request_id)
        except Exception:
            pass
    return status

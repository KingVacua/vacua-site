"""Public productions list.

A production is one thing a coder or team is building in public. Entries
hold only public data: name, one line, stack tags, link, and the latest public
build state of the linked repo. No submitter name, email, or address is stored.
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

_LOCK = threading.RLock()
_ENTRIES: list[dict[str, Any]] = []
_LOADED = False


def _file_path() -> str:
    return os.environ.get("VACUA_PRODUCTIONS_FILE", "").strip() or os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "data", "productions.json"
    )


def _load() -> None:
    global _LOADED
    with _LOCK:
        if _LOADED:
            return
        path = _file_path()
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, list):
                _ENTRIES.clear()
                _ENTRIES.extend(item for item in data if isinstance(item, dict))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            pass
        _LOADED = True


def _save() -> None:
    path = _file_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(_ENTRIES, handle, ensure_ascii=False, indent=2)
    except OSError:
        pass


def reset() -> None:
    """Clear the in-memory list. Used by tests."""
    global _LOADED
    with _LOCK:
        _ENTRIES.clear()
        _LOADED = True


def list_entries() -> list[dict[str, Any]]:
    _load()
    with _LOCK:
        return [dict(item) for item in reversed(_ENTRIES)]


def add_entry(
    name: str,
    summary: str,
    tags: list[str],
    link: str,
    build_state: str = "unknown",
) -> dict[str, Any]:
    _load()
    entry = {
        "name": name.strip(),
        "summary": summary.strip(),
        "tags": [tag.strip() for tag in tags if tag.strip()],
        "link": link.strip(),
        "build": build_state if build_state in ("pass", "fail", "unknown") else "unknown",
        "tool_url": tool_for_tags(tags),
        "submitted_at": datetime.now(timezone.utc).isoformat(),
    }
    with _LOCK:
        _ENTRIES.append(entry)
    _save()
    return dict(entry)


def tool_for_tags(tags: list[str]) -> str:
    lowered = [str(tag).lower() for tag in tags]
    if any("python" in tag for tag in lowered):
        return "/checks"
    if any("github" in tag for tag in lowered):
        return "/fixes"
    if any("web" in tag or "js" in tag or "javascript" in tag for tag in lowered):
        return "/read"
    return "/checks"


def _github_repo_parts(url: str) -> tuple[str, str] | None:
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if host not in ("github.com", "www.github.com"):
        return None
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    if len(parts) < 2:
        return None
    owner = parts[0]
    repo = parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not owner or not repo:
        return None
    return owner, repo


def is_public_repo(url: str) -> bool:
    parts = _github_repo_parts(url)
    if parts is None:
        return False
    owner, repo = parts
    api_url = "https://api.github.com/repos/%s/%s" % (owner, repo)
    try:
        request = urllib.request.Request(
            api_url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "vacua-site",
            },
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
        if not isinstance(data, dict):
            return False
        if data.get("private") is True:
            return False
        return True
    except urllib.error.HTTPError:
        return False
    except Exception:
        # Keep the page usable when the GitHub API is unavailable.
        return True


def fetch_build_state(url: str) -> str:
    parts = _github_repo_parts(url)
    if parts is None:
        return "unknown"
    owner, repo = parts
    api_url = "https://api.github.com/repos/%s/%s/actions/runs?per_page=1" % (
        owner,
        repo,
    )
    try:
        request = urllib.request.Request(
            api_url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "vacua-site",
            },
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
        runs = data.get("workflow_runs") if isinstance(data, dict) else None
        if not isinstance(runs, list) or not runs:
            return "unknown"
        conclusion = str(runs[0].get("conclusion") or "").lower()
        if conclusion == "success":
            return "pass"
        if conclusion in ("failure", "cancelled", "timed_out", "action_required"):
            return "fail"
        return "unknown"
    except Exception:
        return "unknown"


PROMISE_WORDS = (
    "guaranteed",
    "results",
    "win",
    "profit",
    "success",
    "best",
    "number one",
    "top",
)


def contains_promise(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(word in lowered for word in PROMISE_WORDS)


def scan_entries(entries=None) -> list[dict]:
    if entries is None:
        entries = list_entries()
    bad = []
    for entry in entries:
        copy = " ".join(
            [str(entry.get("name", "")), str(entry.get("summary", ""))]
            + [str(tag) for tag in entry.get("tags", [])]
        )
        if contains_promise(copy):
            bad.append(entry)
    return bad

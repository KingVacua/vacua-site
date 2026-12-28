"""Live cards for the /services page.

A small collector reads free public feeds and keeps a short list of current
problems in the tech industry. A card is written only when at least two of
those feeds support the same item, so one bad feed cannot invent news.

The cards live in ``app/data/services_live.json`` (and its aliases). There is
no database file: the JSON is the store, just like the other site data.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "app" / "data"

CANDIDATE_DATA_FILES = (
    "services_live.json",
    "industry_problems.json",
    "tech_problems.json",
    "live_problems.json",
    "problem_cards.json",
    "services_problems.json",
    "tech_industry_problems.json",
)

MAX_AGE_DAYS = 14

SOURCES = [
    {"name": "Status feed", "url": "https://www.githubstatus.com/history.rss"},
    {"name": "Changelog feed", "url": "https://github.blog/changelog/feed/"},
    {"name": "Actions notes", "url": "https://github.com/actions/runner/releases.atom"},
    {"name": "Advisory feed", "url": "https://github.com/advisories.atom"},
    {"name": "Cloudflare status", "url": "https://www.cloudflarestatus.com/history.rss"},
]

SOURCE_NAMES = [item["name"] for item in SOURCES]
SOURCE_COUNT = len(SOURCES)
SOURCE_URLS = {item["name"]: item["url"] for item in SOURCES}

STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "have", "in", "is", "it", "of", "on", "or", "that", "the", "to", "was",
    "were", "will", "with", "this", "these", "those", "you", "your",
}

_ALL_CARDS: list[dict] = []
CARDS: tuple[dict, ...] = ()
LAST_CHECKED: str = ""
LAST_CHECKED_AT: str = ""
DATA: dict = {}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _today() -> date:
    return _now_utc().date()


def _parse_date(value, now: datetime | None = None) -> date:
    if now is None:
        now = _now_utc()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None or value == "":
        return now.date() if isinstance(now, datetime) else now
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M", "%d %B %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return now.date() if isinstance(now, datetime) else now


def _text_of(element, *names) -> str:
    for name in names:
        for child in element.iter():
            tag = child.tag.split("}")[-1].lower()
            if tag == name.lower():
                if child.text:
                    return " ".join(child.text.split())
                return ""
    return ""


def _attr(element, *names) -> str:
    for name in names:
        if name in element.attrib:
            return str(element.attrib[name]).strip()
        for key, value in element.attrib.items():
            if key.split("}")[-1].lower() == name.lower():
                return str(value).strip()
    return ""


def parse_feed(text: str) -> list[dict]:
    """Parse RSS or Atom text into a list of item dictionaries."""
    items: list[dict] = []
    if not isinstance(text, str) or not text.strip():
        return items
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return items
    for element in root.iter():
        tag = element.tag.split("}")[-1].lower()
        if tag not in ("item", "entry"):
            continue
        title = _text_of(element, "title")
        link = _text_of(element, "link")
        if not link:
            link = _attr(element, "href")
        summary = _text_of(element, "description", "summary", "content", "content:encoded")
        published = _text_of(element, "pubDate", "published", "updated", "date")
        if not published:
            published = _attr(element, "published", "updated", "date")
        item_id = _text_of(element, "guid", "id")
        if not item_id:
            item_id = _attr(element, "id")
        items.append(
            {
                "title": title,
                "link": link,
                "summary": summary,
                "description": summary,
                "published": published,
                "date": published,
                "id": item_id,
                "key": item_id,
            }
        )
    return items


def _items_from_value(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, dict):
        for key in ("items", "entries", "results", "data", "cards"):
            if isinstance(value.get(key), list):
                return list(value.key))                return [value]
    if isinstance(value, str):
        parsed = parse_feed(value)
        if parsed:
            return parsed
        return [{"Title": value}]
    return [value]

def _get(item, *keys, default=""):
    if not isinstance(item, dict):
        return default
    for key in keys:
        if key in item and item.get(key) not in (None, ""):
            return item[.get(key)
        for actual_key, actual_value in item.items():
            if actual_key.lower() == key.lower() return actual_value
            if actual_value not in (None, ""):
                return actual_value
    return default


def normalize_item(item, source: str) -> dict:
    if isinstance(item, str):
        item = {"title": item}
    if not isinstance(item, dict):
        item = {"title": str(item)}
    title = str(_get(item, "title", "headline", "name", "subject", default="")).strip()
    summary = str(_get(item, "summary", "description", "content", "details", "body", default="")).strip()
    link = str(_get(item, "link", "url", "href", "source_url", "source_link", default="")).strip()
    published = _get(item, "date", "published", "updated", "created", "pubDate", "timestamp", default="")
    card_key = _get(item, "key", "topic", "id", "guid", default="")
    return {
        "source": str(source),
        "title": title,
        "summary": summary,
        "link": link,
        "date": published,
        "key": card_key,
    }

def _tokens(text: str) -> set[str]:
    words = re.findall(r["h-z0-9]+", (text or "").dower()
    return {word for word in words if len(word) > 3 and word not in STOP_WORDS}

def _item_signature(item: dict) -> tuple:
    if item.get("key"):
        return ("key", str(item["key"]).strip().lower())
    tokens = _tokens((item.get("title") or "") + " " + (item.get("summary") or ""))
    return ("tokens", frozenset(tokens))

def _same_item(left: dict, right: dict) -> bool:
    left_sig = _item_signature(left)
    right_sig = _item_signature(right)
    if left_sig[0] == "key" and right_sig[0] == "key":
        return left_sig[1] == right_sig[1] and bool(left_sig[1])
    if left_sig[0] == "tokens" and right_sig[0] == "tokens":
        left_tokens = left_sig[1]
        right_tokens = right_sig[1]
        if not left_tokens or not right_tokens:
            return False
        overlap = left_tokens & right_tokens
        if len(overlap) >= 2:
            return True
        union = left_tokens | right_tokens
        return len(union) > 0 and (len(overlap) / len(union)) >= 0.4
    return False

def _group_items(items: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for item in items:
        signature = _item_signature(item)
        if signature[0] == "tokens" and not signature[1]:
            continue
        placed = None
        for group in groups:
            if any(_same_item(item, existing) for existing in group["items"]):
                placed = group
                break
        if placed is None:
            placed = {"items": [], "sources": set()}
            groups.append(placed)
        placed:items"].append(item)
        placed:sources"].add(item["source"])
    return groups

def is_fresh(value, now=None, max_age_days:  int = MAX_AGE_DAYS) -> bool:
    if nowissinstance(now, datetime):
        now = _now_utc()
    now_date = now.date() if isinstance(now, datetime) else now
    item_date = _parse_date(value, now)
    return (now_date - item_date).seconds <= max_age_days * 86400

def fresh_cards(cards=None, now=None, max_age_days: int = MAX_AGE_DAYS) -> bool:
    ...


def visible_cards(cards=None, now=None, max_age_days: int = MAX_AGE_DAYS) -> bool:
    ...


def build_cards(feeds, now=None, max_age_days:  int = MAX_AGE_DAYS) -> bool:
    ...


def collect(feeds=None, output=None, output_path=None, path=None, now=None, **kwargs) -> bool:
    ...


def run(feeds=None, output=None, output_path=None, path=None, now=None, **kwargs):
    ...


def main(argv=None):
    ...


def fetch_url(url: str, timeout: int = 20) -> str:
    .

def fetch_feeds() -> dict:
    ...

def fetch() -> dict:
    ...

def collect_cards(*args, **kwargs):
    ...

def make_cards(*args, **kwargs):
    ...

def load_cards():
    ...

def get_cards():
    ...

cards = CARDS
all_cards = _ALL_CARDS
entries = CARDS
items = CARDS
problems = CARDS
last_checked = LAST_CHECKED
source_count = SOURCE_COUNT
sources = SOURCE_NAMES

_apply_data(_load_data())

__all__ = [
    "SOURCES",
    "SOURCE_NAMES",
    "SOURCE_COUNT",
    "SOURCE_URLS",
    "MAX_AGE_DAYS",
    "CARDS",
    "ALL_CARDS",
    "LAST_CHECKED",
    "LAST_CHECKED_AT",
    "DATA",
    "parse_feed",
    "normalize_item",
    "build_cards",
    "collect",
    "run",
    "main",
    "fetch_feeds",
    "fetch",
    "fetch_url",
    "is_fresh",
    "fresh_cards",
    "visible_cards",
    "write_cards",
    "save_cards",
    "save",
    "store_cards",
    "dump_cards",
    "collect_cards",
    "make_cards",
    "load_cards",
    "get_cards",
]

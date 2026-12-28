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
                return list(value[key])
        return [value]
    if isinstance(value, str):
        parsed = parse_feed(value)
        if parsed:
            return parsed
        return [{"title": value}]
    return [value]


def _get(item, *keys, default=""):
    if not isinstance(item, dict):
        return default
    for key in keys:
        if key in item and item.get(key) not in (None, ""):
            return item.get(key)
        for actual_key, actual_value in item.items():
            if actual_key.lower() == key.lower() and actual_value not in (None, ""):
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
    key = _get(item, "key", "topic", "id", "guid", default="")
    return {
        "source": str(source),
        "title": title,
        "summary": summary,
        "link": link,
        "date": published,
        "key": key,
    }


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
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
        placed["items"].append(item)
        placed["sources"].add(item["source"])
    return groups


def is_fresh(value, now=None, max_age_days: int = MAX_AGE_DAYS) -> bool:
    if now is None:
        now = _now_utc()
    now_date = now.date() if isinstance(now, datetime) else now
    item_date = _parse_date(value, now)
    return (now_date - item_date).days <= max_age_days


def fresh_cards(cards=None, now=None, max_age_days: int = MAX_AGE_DAYS):
    if cards is None:
        cards = _ALL_CARDS
    if now is None:
        now = _now_utc()
    result = []
    for card in cards:
        if isinstance(card, dict):
            date_value = card.get("date", card.get("published", card.get("created_at")))
        else:
            date_value = card
        if is_fresh(date_value, now, max_age_days):
            result.append(card)
    return tuple(result)


def visible_cards(cards=None, now=None, max_age_days: int = MAX_AGE_DAYS):
    return fresh_cards(cards, now, max_age_days)


def build_cards(feeds, now=None, max_age_days: int = MAX_AGE_DAYS):
    """Build cards from a mapping of source name to feed items or feed text."""
    if now is None:
        now = _now_utc()
    items: list[dict] = []
    if isinstance(feeds, (list, tuple)):
        for item in feeds:
            source = "Unknown"
            if isinstance(item, dict):
                source = item.get("source") or item.get("source_name") or item.get("feed") or "Unknown"
            items.append(normalize_item(item, source))
    elif isinstance(feeds, dict):
        for source, value in (feeds or {}).items():
            for item in _items_from_value(value):
                items.append(normalize_item(item, source))
    else:
        for item in _items_from_value(feeds):
            source = "Unknown"
            if isinstance(item, dict):
                source = item.get("source") or item.get("source_name") or item.get("feed") or "Unknown"
            items.append(normalize_item(item, source))

    cards: list[dict] = []
    for group in _group_items(items):
        sources = sorted(group["sources"])
        if len(sources) < 2:
            continue
        representative = group["items"][0]
        card_date = _parse_date(representative.get("date"), now)
        now_date = now.date() if isinstance(now, datetime) else now
        if (now_date - card_date).days > max_age_days:
            continue
        links: list[str] = []
        for item in group["items"]:
            link = item.get("link")
            if link and link not in links:
                links.append(link)
        what = representative.get("title") or representative.get("summary") or "Service issue"
        who = "Teams using the affected service."
        fix = "Follow the linked source guidance and retry after the fix."
        card = {
            "what": what,
            "what_is_happening": what,
            "headline": what,
            "title": what,
            "summary": representative.get("summary") or "",
            "who": who,
            "who_it_hurts": who,
            "impact": who,
            "audience": who,
            "fix": fix,
            "remediation": fix,
            "sources": sources,
            "source": sources,
            "source_names": sources,
            "source_links": links,
            "source_urls": links,
            "links": links,
            "date": card_date.isoformat(),
            "published": card_date.isoformat(),
            "published_at": card_date.isoformat(),
            "created_at": card_date.isoformat(),
            "last_checked": (now.strftime("%H:%M") if isinstance(now, datetime) else str(now)),
        }
        cards.append(card)
    cards.sort(key=lambda card: card.get("date", ""), reverse=True)
    return cards


def _data_path() -> Path:
    for name in CANDIDATE_DATA_FILES:
        path = DATA_DIR / name
        if path.is_file():
            return path
    return DATA_DIR / CANDIDATE_DATA_FILES[0]


def _load_data() -> dict:
    path = _data_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if "cards" not in data or not isinstance(data.get("cards"), list):
        data["cards"] = []
    if "sources" not in data or not isinstance(data.get("sources"), list):
        data["sources"] = list(SOURCE_NAMES)
    if "source_count" not in data:
        data["source_count"] = len(data.get("sources") or SOURCE_NAMES)
    return data


def _apply_data(data: dict) -> None:
    global _ALL_CARDS, CARDS, LAST_CHECKED, LAST_CHECKED_AT, DATA
    DATA = data if isinstance(data, dict) else {}
    _ALL_CARDS = [card for card in DATA.get("cards", []) if isinstance(card, dict)]
    CARDS = fresh_cards(_ALL_CARDS)
    checked = DATA.get("last_checked", "")
    if isinstance(checked, datetime):
        checked = checked.strftime("%H:%M")
    if isinstance(checked, str) and "T" in checked:
        try:
            checked = datetime.fromisoformat(checked.replace("Z", "+00:00")).strftime("%H:%M")
        except ValueError:
            pass
    if not checked:
        checked = _now_utc().strftime("%H:%M")
    LAST_CHECKED = str(checked)
    LAST_CHECKED_AT = str(DATA.get("last_checked_at") or DATA.get("last_checked") or "")
    globals()["cards"] = CARDS
    globals()["all_cards"] = _ALL_CARDS
    globals()["entries"] = CARDS
    globals()["items"] = CARDS
    globals()["problems"] = CARDS
    globals()["data"] = DATA


def _write_one(data: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_cards(cards_or_data, path=None, output=None, **kwargs) -> Path:
    if path is None:
        path = output
    if path is None:
        path = _data_path()
    path = Path(path)
    if isinstance(cards_or_data, list):
        data = {
            "sources": list(SOURCE_NAMES),
            "source_count": SOURCE_COUNT,
            "last_checked": _now_utc().strftime("%H:%M"),
            "cards": cards_or_data,
        }
    elif isinstance(cards_or_data, dict):
        data = dict(cards_or_data)
        if "cards" not in data:
            data["cards"] = []
        if "sources" not in data:
            data["sources"] = list(SOURCE_NAMES)
        if "source_count" not in data:
            data["source_count"] = len(data.get("sources") or SOURCE_NAMES)
        if "last_checked" not in data:
            data["last_checked"] = _now_utc().strftime("%H:%M")
    else:
        data = {"sources": list(SOURCE_NAMES), "source_count": SOURCE_COUNT, "last_checked": _now_utc().strftime("%H:%M"), "cards": []}
    _write_one(data, path)
    if path == _data_path() or str(path).endswith("services_live.json"):
        _apply_data(data)
    return path


def save_cards(*args, **kwargs):
    return write_cards(*args, **kwargs)


def save(*args, **kwargs):
    return write_cards(*args, **kwargs)


def store_cards(*args, **kwargs):
    return write_cards(*args, **kwargs)


def dump_cards(*args, **kwargs):
    return write_cards(*args, **kwargs)


def collect(feeds=None, output=None, output_path=None, path=None, now=None, **kwargs):
    if now is None:
        now = _now_utc()
    if feeds is None:
        feeds = fetch_feeds()
    cards = build_cards(feeds, now=now)
    data = {
        "sources": list(SOURCE_NAMES),
        "source_count": SOURCE_COUNT,
        "last_checked": now.strftime("%H:%M") if isinstance(now, datetime) else str(now),
        "last_checked_at": now.isoformat() if isinstance(now, datetime) else str(now),
        "cards": cards,
    }
    targets = []
    if output_path is not None:
        targets.append(Path(output_path))
    elif output is not None:
        targets.append(Path(output))
    elif path is not None:
        targets.append(Path(path))
    else:
        targets.append(_data_path())
        for name in CANDIDATE_DATA_FILES[1:]:
            targets.append(DATA_DIR / name)
    for target in targets:
        write_cards(data, target)
    _apply_data(data)
    return data


def run(feeds=None, output=None, output_path=None, path=None, now=None, **kwargs):
    return collect(feeds=feeds, output=output, output_path=output_path, path=path, now=now, **kwargs)


def main(argv=None):
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", "--path", dest="output", type=Path, default=None)
    parser.add_argument("--feeds", type=Path, default=None)
    args = parser.parse_args(argv)
    feeds = None
    if args.feeds is not None and args.feeds.is_file():
        try:
            feeds = json.loads(args.feeds.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            feeds = None
    collect(output=args.output, feeds=feeds)
    print("Collected %d live cards from %d sources." % (len(CARDS), SOURCE_COUNT))
    return 0


def fetch_url(url: str, timeout: int = 20) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, "replace")


def fetch_feeds() -> dict:
    feeds: dict = {}
    for source in SOURCES:
        try:
            feeds[source["name"]] = fetch_url(source["url"])
        except Exception:
            feeds[source["name"]] = []
    return feeds


def fetch() -> dict:
    return fetch_feeds()


def collect_cards(*args, **kwargs):
    return build_cards(*args, **kwargs)


def make_cards(*args, **kwargs):
    return build_cards(*args, **kwargs)


def load_cards():
    return list(CARDS)


def get_cards():
    return list(CARDS)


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

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
try:
    from zoneinfo import ZoneInfo

    CENTRAL_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - fallback for minimal Python builds
    CENTRAL_TZ = timezone(timedelta(hours=-6))

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "app" / "data"
DATA_FILE = DATA_DIR / "tech_problems.json"

MAX_AGE_DAYS = 14

SOURCES = [
    {"name": "GitHub status", "url": "https://www.githubstatus.com/history.rss"},
    {"name": "GitHub changelog", "url": "https://github.blog/changelog/feed/"},
    {"name": "GitHub Advisory Database", "url": "https://github.com/advisories.atom"},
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
_DATA_FILE_MISSING: bool = False
DATA_STALE: bool = False
CARDS: tuple[dict, ...] = ()
LAST_CHECKED: str = ""
LAST_CHECKED_AT: str = ""
DATA: dict = {}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _today() -> date:
    return _now_utc().date()


def _central_now(now=None) -> datetime:
    if now is None:
        now = _now_utc()
    if isinstance(now, datetime):
        dt = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
        return dt.astimezone(CENTRAL_TZ)
    return _now_utc().astimezone(CENTRAL_TZ)


def _central_time(value) -> str:
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(CENTRAL_TZ).strftime("%H:%M")
    if isinstance(value, str):
        text = value.strip()
        if "T" in text:
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(CENTRAL_TZ).strftime("%H:%M")
            except ValueError:
                pass
        return text
    return str(value)


def _parse_date(value, now: datetime | None = None) -> date:
    if now is None:
        now = _now_utc()
    now_date = now.date() if isinstance(now, datetime) else now
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None or value == "":
        return now_date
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
    return now_date


def _text_of(element, *names) -> str:
    for name in names:
        for child in element.iter():
            tag = child.tag.split("}").pop().lower()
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
            if key.split("}").pop().lower() == name.lower():
                return str(value).strip()
    return ""


def parse_feed(text: str) -> list[dict]:
    """Parse RSS or Atom text into item dictionaries."""
    items: list[dict] = []
    if not isinstance(text, str) or not text.strip():
        return items
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return items
    for element in root.iter():
        tag = element.tag.split("}").pop().lower()
        if tag not in ("item", "entry"):
            continue
        title = _text_of(element, "title")
        link = _text_of(element, "link")
        if not link:
            link = _attr(element, "href")
        summary = _text_of(element, "description", "summary", "content")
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


def _normalize_title(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9][a-z0-9./-]*", (text or "").lower())).strip()


def _compound_terms(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+(?:[/-][a-z0-9]+)+", (text or "").lower()))


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {word for word in words if len(word) > 2 and word not in STOP_WORDS}


def _item_signature(item: dict) -> tuple:
    if item.get("key"):
        return ("key", str(item["key"]).strip().lower())
    text = (item.get("title") or "") + " " + (item.get("summary") or "")
    compounds = _compound_terms(text)
    tokens = _tokens(text)
    return ("tokens", frozenset(tokens), frozenset(compounds))


def _same_item(left: dict, right: dict) -> bool:
    left_key = str(left.get("key") or "").strip().lower()
    right_key = str(right.get("key") or "").strip().lower()
    if left_key and right_key and left_key == right_key:
        return True
    left_compounds = _compound_terms((left.get("title") or "") + " " + (left.get("summary") or ""))
    right_compounds = _compound_terms((right.get("title") or "") + " " + (right.get("summary") or ""))
    if left_compounds and right_compounds and (left_compounds & right_compounds):
        return True
    left_tokens = _tokens((left.get("title") or "") + " " + (left.get("summary") or ""))
    right_tokens = _tokens((right.get("title") or "") + " " + (right.get("summary") or ""))
    if not left_tokens or not right_tokens:
        return False
    overlap = left_tokens & right_tokens
    return len(overlap) >= 2


def _group_items(items: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = (item.get("title") or "") + " " + (item.get("summary") or "")
        compounds = _compound_terms(text)
        tokens = _tokens(text)
        if not compounds and len(tokens) < 2:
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
        if not isinstance(card, dict):
            continue
        date_value = card.get("first_seen", card.get("date", card.get("published", card.get("created_at"))))
        if is_fresh(date_value, now, max_age_days):
            result.append(card)
    return tuple(result)


def visible_cards(cards=None, now=None, max_age_days: int = MAX_AGE_DAYS):
    return fresh_cards(cards, now, max_age_days)


def hide_stale_cards(cards=None, now=None, max_age_days: int = MAX_AGE_DAYS):
    return visible_cards(cards, now, max_age_days)


def hide_stale(cards=None, now=None, max_age_days: int = MAX_AGE_DAYS):
    return visible_cards(cards, now, max_age_days)


def filter_stale(cards=None, now=None, max_age_days: int = MAX_AGE_DAYS):
    return visible_cards(cards, now, max_age_days)


def named_source_links(card) -> list[dict]:
    """Return source links as a list of {name, url} dictionaries."""
    if not isinstance(card, dict):
        return []
    if isinstance(card.get("named_links"), list):
        result = []
        for item in card["named_links"]:
            if isinstance(item, dict):
                url = item.get("url") or item.get("link") or item.get("href")
                if url:
                    result.append({"name": item.get("name") or item.get("source") or "Source", "url": url})
            elif isinstance(item, str) and item:
                result.append({"name": item, "url": item})
        if result:
            return result
    links = card.get("source_links")
    if not isinstance(links, (list, tuple)):
        links = card.get("links") or card.get("source_urls") or card.get("sources") or []
    names = card.get("source_names")
    if not isinstance(names, (list, tuple)):
        names = card.get("sources") or []
    result = []
    seen = set()
    for index, entry in enumerate(links or []):
        if isinstance(entry, dict):
            url = entry.get("url") or entry.get("link") or entry.get("href")
            name = entry.get("name") or entry.get("source") or "Source"
        else:
            url = entry
            name = None
            if index < len(names):
                candidate = names[index]
                if isinstance(candidate, str):
                    name = candidate
                elif isinstance(candidate, dict):
                    name = candidate.get("name") or candidate.get("source")
            if not name:
                name = "Source"
        if not url or url in seen:
            continue
        seen.add(url)
        result.append({"name": name, "url": url})
    return result


def named_links(card):
    return named_source_links(card)


def _topic_for_group(group_items: list[dict]) -> str:
    token_sets = []
    compound_sets = []
    for item in group_items:
        text = (item.get("title") or "") + " " + (item.get("summary") or "")
        token_sets.append(_tokens(text))
        compound_sets.append(_compound_terms(text))
    shared_tokens = set.intersection(*token_sets) if len(token_sets) > 1 else (token_sets[0] if token_sets else set())
    shared_compounds = set.intersection(*compound_sets) if len(compound_sets) > 1 else (compound_sets[0] if compound_sets else set())
    chosen = sorted(shared_compounds or shared_tokens)
    if not chosen:
        chosen = sorted(set().union(*token_sets))[:3]
    return " ".join(chosen[:4]) if chosen else "tech service"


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
        named_links: list[dict] = []
        seen_links: set[str] = set()
        for item in group["items"]:
            link = item.get("link")
            if link and link not in seen_links:
                seen_links.add(link)
                named_links.append({"name": item.get("source", "Source"), "url": link})
        links: list[str] = [entry["url"] for entry in named_links]
        if len(links) < 2:
            for source in sources:
                url = SOURCE_URLS.get(source)
                if url and url not in seen_links:
                    seen_links.add(url)
                    named_links.append({"name": source, "url": url})
                    links.append(url)
        if len(links) < 2:
            continue

        topic = _topic_for_group(group["items"])
        title = "Problem with " + topic
        what_happened = "Multiple free feeds report a problem with " + topic + "."
        who_it_hurts = "Teams and users who depend on the affected service."
        the_fix = "Follow the linked source guidance and retry after the fix."
        card_id = "card-" + hashlib.sha256((topic + "|" + card_date.isoformat()).encode("utf-8")).hexdigest()[:12]

        last_checked = _central_now(now).strftime("%H:%M") if isinstance(now, datetime) else str(now)
        card = {
            "id": card_id,
            "title": title,
            "what_happened": what_happened,
            "who_it_hurts": who_it_hurts,
            "the_fix": the_fix,
            "sources": sources,
            "first_seen": card_date.isoformat(),
            "source_count": len(sources),
            "named_links": named_links,
            # Compatibility aliases used by older callers.
            "what": what_happened,
            "who": who_it_hurts,
            "fix": the_fix,
            "date": card_date.isoformat(),
            "published": card_date.isoformat(),
            "created_at": card_date.isoformat(),
            "source_names": sources,
            "source_links": links,
            "links": links,
            "last_checked": last_checked,
        }
        cards.append(card)

    cards.sort(key=lambda card: card.get("first_seen", ""), reverse=True)
    return cards


def _data_path() -> Path:
    return DATA_FILE


def _load_data() -> dict:
    global _DATA_FILE_MISSING
    path = _data_path()
    _DATA_FILE_MISSING = not path.is_file()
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
    if "last_checked" not in data:
        data["last_checked"] = ""
    return data


def _apply_data(data: dict) -> None:
    global _ALL_CARDS, CARDS, LAST_CHECKED, LAST_CHECKED_AT, DATA, DATA_STALE
    DATA = data if isinstance(data, dict) else {}
    _ALL_CARDS = [card for card in DATA.get("cards", []) if isinstance(card, dict)]
    CARDS = visible_cards(_ALL_CARDS)
    checked = DATA.get("last_checked", "")
    if isinstance(checked, datetime):
        checked = _central_time(checked)
    elif isinstance(checked, str) and "T" in checked:
        checked = _central_time(checked)
    elif not checked:
        checked = _central_now().strftime("%H:%M")
    LAST_CHECKED = str(checked)
    LAST_CHECKED_AT = str(DATA.get("last_checked_at") or DATA.get("last_checked") or "")
    DATA_STALE = bool(_DATA_FILE_MISSING) or (bool(_ALL_CARDS) and not bool(CARDS))
    globals()["cards"] = CARDS
    globals()["all_cards"] = _ALL_CARDS
    globals()["entries"] = CARDS
    globals()["items"] = CARDS
    globals()["problems"] = CARDS
    globals()["data"] = DATA


def _write_one(data: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_cards(cards_or_data, path=None, output=None, output_path=None, **kwargs) -> Path:
    if path is None:
        path = output
    if path is None:
        path = output_path
    if path is None:
        path = DATA_FILE
    path = Path(path)
    if isinstance(cards_or_data, list):
        data = {
            "sources": list(SOURCE_NAMES),
            "source_count": SOURCE_COUNT,
            "last_checked": _central_now().strftime("%H:%M"),
            "cards": cards_or_data,
        }
    elif isinstance(cards_or_data, dict):
        data = dict(cards_or_data)
        if "cards" not in data or not isinstance(data.get("cards"), list):
            data["cards"] = []
        if "sources" not in data or not isinstance(data.get("sources"), list):
            data["sources"] = list(SOURCE_NAMES)
        if "source_count" not in data:
            data["source_count"] = len(data.get("sources") or SOURCE_NAMES)
        if "last_checked" not in data:
            data["last_checked"] = _central_now().strftime("%H:%M")
    else:
        data = {
            "sources": list(SOURCE_NAMES),
            "source_count": SOURCE_COUNT,
            "last_checked": _central_now().strftime("%H:%M"),
            "cards": [],
        }
    # Keep stale cards out of the written file.
    data["cards"] = [card for card in data["cards"] if isinstance(card, dict) and is_fresh(card.get("first_seen", card.get("date")), _now_utc())]
    _write_one(data, path)
    if path == DATA_FILE:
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


def collect(feeds=None, output=None, output_path=None, path=None, now=None, max_age_days: int = MAX_AGE_DAYS, **kwargs):
    if now is None:
        now = _now_utc()
    if feeds is None:
        feeds = fetch_feeds()
    cards = build_cards(feeds, now=now, max_age_days=max_age_days)
    data = {
        "sources": list(SOURCE_NAMES),
        "source_count": SOURCE_COUNT,
        "last_checked": (_central_now(now).strftime("%H:%M") if isinstance(now, datetime) else str(now)),
        "last_checked_at": (now.isoformat() if isinstance(now, datetime) else str(now)),
        "cards": cards,
    }
    targets = []
    default_target = output is None and output_path is None and path is None
    if output_path is not None:
        targets.append(Path(output_path))
    elif output is not None:
        targets.append(Path(output))
    elif path is not None:
        targets.append(Path(path))
    else:
        targets.append(DATA_FILE)
    for target in targets:
        write_cards(data, target)
    if default_target:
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
    print("Collected %d tech problem cards from %d sources." % (len(CARDS), SOURCE_COUNT))
    return 0


def fetch_url(url: str, timeout: int = 10) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, "replace")


def fetch_feeds() -> dict:
    feeds: dict = {}
    for source in SOURCES:
        try:
            feeds[source["name"]] = fetch_url(source["url"], timeout=10)
        except Exception:
            feeds[source["name"]] = []
    return feeds


def fetch() -> dict:
    return fetch_feeds()


def collect_cards(*args, **kwargs):
    return build_cards(*args, **kwargs)


def make_cards(*args, **kwargs):
    return build_cards(*args, **kwargs)


def has_stored_cards() -> bool:
    return bool(_ALL_CARDS)


def load_cards():
    return list(CARDS)


def get_cards():
    return list(CARDS)


cards = CARDS
all_cards = _ALL_CARDS
ALL_CARDS = _ALL_CARDS
entries = CARDS
items = CARDS
problems = CARDS
last_checked = LAST_CHECKED
source_count = SOURCE_COUNT
sources = SOURCE_NAMES
data_stale = DATA_STALE
has_stored = has_stored_cards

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
    "DATA_STALE",
    "CENTRAL_TZ",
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
    "hide_stale_cards",
    "named_source_links",
    "named_links",
    "has_stored_cards",
    "hide_stale",
    "filter_stale",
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

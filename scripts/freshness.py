#!/usr/bin/env python3
"""Check that public content agrees and dated text is not stale.

Run with:

    python scripts/freshness.py

The script reads the public content sources: price, service name, promises
and any dated text in the templates. It checks that mentions agree with each
other and that the newest dated text is under 90 days old. It only reports;
it never changes page text.

One issue titled ``Freshness`` is kept in place with one line per item.
"""
from __future__ import annotations

import ast
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import launch_readiness
from launch_files import ConfigFileError, read_config

CONTENT_PATH = ROOT / "app" / "content.py"
SAMPLE_REPORT_PATH = ROOT / "app" / "sample_report.py"
TEMPLATES_DIR = ROOT / "app" / "templates"
ISSUE_TITLE = "Freshness"
ASSIGNEE = "KingVacua"
MARKER = "<!-- freshness -->"
MAX_AGE_DAYS = 90
MAX_SETTING_LENGTH = 4096

ITEM_NAMES = ("price", "service name", "promises", "dated text")

PRICE_RE = re.compile(r"\$\s*([0-9]+(?:\.[0-9]{1,2})?)")
CADENCE_PATTERNS = (
    (
        "month",
        re.compile(r"\b(?:per|a|each|every)\s+month\b|\bmonthly\b|/\s*month\b", re.I),
    ),
    (
        "year",
        re.compile(r"\b(?:per|a|each|every)\s+year\b|\byearly\b|/\s*year\b", re.I),
    ),
    (
        "week",
        re.compile(r"\b(?:per|a|each|every)\s+week\b|\bweekly\b|/\s*week\b", re.I),
    ),
    ("one time", re.compile(r"\b(?:one[- ]time|once|a log)\b", re.I)),
)
CADENCE_PHRASE = {
    "month": "a month",
    "year": "a year",
    "week": "a week",
    "one time": "one time",
}

PROMISE_GROUPS = (
    (
        "no other mail",
        re.compile(r"\bno other mail\b", re.I),
        (
            "home.signup.email_hint",
            "home.states.confirmed.body",
            "privacy.what_happens",
        ),
    ),
    (
        "cancel any time",
        re.compile(r"\bcancel any time\b", re.I),
        ("pricing.note", "services.description", "services.stop"),
    ),
    (
        "one mail",
        re.compile(r"\bone\b[^.]{0,30}\bmail\b", re.I),
        (
            "home.signup.body",
            "home.signup.email_hint",
            "privacy.what_happens",
            "signup_link.body",
        ),
    ),
)

MONTH_NUM = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}
MONTH_TEXT = (
    r"(?:January|February|March|April|May|June|July|August|September|October|"
    r"November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
)
ISO_DATE_RE = re.compile(r"\b((?:19|20)\d{2})[-/]([0-9]{1,2})[-/]([0-9]{1,2})\b")
MONTH_DAY_YEAR_RE = re.compile(
    r"\b(" + MONTH_TEXT + r")\.?\s+([0-9]{1,2})(?:st|nd|rd|th)?,?\s+"
    r"((?:19|20)\d{2})\b",
    re.I,
)
DAY_MONTH_YEAR_RE = re.compile(
    r"\b([0-9]{1,2})(?:st|nd|rd|th)?\s+(" + MONTH_TEXT + r")\.?,?\s+"
    r"((?:19|20)\d{2})\b",
    re.I,
)
MONTH_YEAR_RE = re.compile(
    r"\b(" + MONTH_TEXT + r")\.?\s+((?:19|20)\d{2})\b", re.I
)


class FreshnessError(RuntimeError):
    """A plain freshness error that never contains a secret."""


@dataclass(frozen=True)
class FreshnessItem:
    name: str
    ok: bool
    state: str
    detail: str

    @property
    def line(self) -> str:
        return "%s: %s - %s" % (self.name, self.state, self.detail)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _time_text(now=None) -> str:
    if now is None:
        return utc_now()
    if callable(now):
        return str(now())
    if isinstance(now, datetime):
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(now)


def _today_date(today=None, now=None) -> date:
    if isinstance(today, datetime):
        return today.astimezone(timezone.utc).date() if today.tzinfo else today.date()
    if isinstance(today, date):
        return today
    if isinstance(today, str):
        try:
            return date.fromisoformat(today.strip()[:10])
        except ValueError:
            pass
    if isinstance(now, datetime):
        return now.astimezone(timezone.utc).date() if now.tzinfo else now.date()
    if callable(now):
        try:
            text = str(now())
            return date.fromisoformat(text.strip()[:10])
        except Exception:
            pass
    return datetime.now(timezone.utc).date()


def _read_setting(source, name: str) -> str:
    try:
        value = source.get(name, "")
    except Exception:
        return ""
    if value is None or not isinstance(value, str):
        return ""
    value = value.strip()
    if len(value) > MAX_SETTING_LENGTH:
        return ""
    return value


def _literal_from_source(source: str, name: str):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    value = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    value = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
        ):
            value = node.value
    if value is None:
        return None
    try:
        return ast.literal_eval(value)
    except Exception:
        return None


def load_content(path: Path | str = CONTENT_PATH) -> dict:
    try:
        source = read_config(Path(path), "app/content.py")
    except ConfigFileError as error:
        raise FreshnessError(str(error)) from None
    content = _literal_from_source(source, "CONTENT")
    if not isinstance(content, dict) or not content:
        raise FreshnessError("app/content.py: no CONTENT found")
    return content


def load_sample_report(path: Path | str = SAMPLE_REPORT_PATH) -> dict:
    try:
        source = read_config(Path(path), "app/sample_report.py")
    except ConfigFileError:
        return {}
    value = _literal_from_source(source, "SAMPLE_REPORT")
    return value if isinstance(value, dict) else {}


def load_templates(directory: Path | str = TEMPLATES_DIR) -> dict[str, str]:
    folder = Path(directory)
    templates: dict[str, str] = {}
    try:
        paths = sorted(folder.glob("*.html"))
    except OSError:
        return templates
    for path in paths:
        try:
            templates[path.name] = read_config(path, "app/templates/" + path.name)
        except ConfigFileError:
            continue
    return templates


def flatten_strings(node, prefix: str = "") -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            child = "%s.%s" % (prefix, key) if prefix else str(key)
            values.extend(flatten_strings(value, child))
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            child = "%s.%d" % (prefix, index) if prefix else str(index)
            values.extend(flatten_strings(value, child))
    elif isinstance(node, str):
        values.append((prefix, node))
    return values


def get_path(content: dict, path: str):
    node = content
    for part in path.split("."):
        if isinstance(node, dict):
            if part not in node:
                return None
            node = node[part]
        elif isinstance(node, (list, tuple)):
            try:
                index = int(part)
            except ValueError:
                return None
            if index < 0 or index >= len(node):
                return None
            node = node[index]
        else:
            return None
    return node


def _normalize_amount(text: str) -> str:
    try:
        value = Decimal(text).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return text
    return format(value, "f")


def _cadence(text: str) -> str:
    for name, pattern in CADENCE_PATTERNS:
        if pattern.search(text):
            return name
    return ""


def _price_sources(
    content: dict,
    sample_report: dict,
    templates: dict[str, str],
) -> list[tuple[str, str]]:
    sources = [
        (path, text)
        for path, text in flatten_strings(content)
        if "price_lines" not in str(path)
    ]
    sources.extend(
        ("sample_report." + path, text)
        for path, text in flatten_strings(sample_report)
    )
    for name, text in templates.items():
        sources.append(("templates/" + str(name), str(text)))
    return sources


def check_price(
    content: dict,
    sample_report: dict,
    templates: dict[str, str],
) -> FreshnessItem:
    canonical_text = get_path(content, "pricing.price")
    if not isinstance(canonical_text, str) or not canonical_text.strip():
        return FreshnessItem(
            "price", False, "disagrees", "pricing.price is missing"
        )
    canonical_match = PRICE_RE.search(canonical_text)
    if not canonical_match:
        return FreshnessItem(
            "price", False, "disagrees", "pricing.price has no clear price"
        )
    expected_amount = _normalize_amount(canonical_match.group(1))
    expected_cadence = _cadence(canonical_text)
    if not expected_cadence:
        return FreshnessItem(
            "price",
            False,
            "disagrees",
            "pricing.price has no clear billing period",
        )
    mentions: list[tuple[str, str, str]] = []
    for label, text in _price_sources(content, sample_report, templates):
        if label == "templates/pack.html":
            continue
        for match in PRICE_RE.finditer(text):
            window = text[max(0, match.start() - 20) : match.end() + 50]
            cadence = _cadence(window)
            if cadence == "one time":
                continue
            mentions.append(
                (
                    label,
                    _normalize_amount(match.group(1)),
                    cadence,
                )
            )
    for label, amount, cadence in mentions:
        if amount != expected_amount or cadence != expected_cadence:
            if not cadence:
                return FreshnessItem(
                    "price",
                    False,
                    "disagrees",
                    "%s has $%s with no clear billing period, expected $%s %s"
                    % (
                        label,
                        amount,
                        expected_amount,
                        CADENCE_PHRASE[expected_cadence],
                    ),
                )
            return FreshnessItem(
                "price",
                False,
                "disagrees",
                "%s says $%s %s, expected $%s %s"
                % (
                    label,
                    amount,
                    CADENCE_PHRASE.get(cadence, cadence),
                    expected_amount,
                    CADENCE_PHRASE[expected_cadence],
                ),
            )
    if len(mentions) == 1:
        detail = "1 price mention agrees on $%s %s" % (
            expected_amount,
            CADENCE_PHRASE[expected_cadence],
        )
    else:
        detail = "%d price mentions agree on $%s %s" % (
            len(mentions),
            expected_amount,
            CADENCE_PHRASE[expected_cadence],
        )
    return FreshnessItem("price", True, "ok", detail)


def _normalized_phrase(value: str) -> str:
    return " ".join(value.lower().split()).rstrip(".")


def check_service_name(content: dict) -> FreshnessItem:
    site = content.get("site") if isinstance(content.get("site"), dict) else {}
    brand = site.get("name")
    if not isinstance(brand, str) or not brand.strip():
        return FreshnessItem(
            "service name", False, "disagrees", "site.name is missing"
        )
    brand = brand.strip()
    problems: list[str] = []
    if site.get("footer") != brand:
        problems.append("site.footer")
    if site.get("default_title") != brand:
        problems.append("site.default_title")
    for path, text in flatten_strings(content):
        if path == "site.name" or path == "site.footer":
            continue
        if path.endswith(".title") or path == "site.default_title":
            if brand not in text:
                problems.append(path)
    services = content.get("services") if isinstance(content.get("services"), dict) else {}
    heading = services.get("heading") if isinstance(services.get("heading"), str) else ""
    description = (
        services.get("description")
        if isinstance(services.get("description"), str)
        else ""
    )
    heading_name = ""
    description_name = ""
    heading_match = re.search(r"\bwatch\s+(.+?)\.?\s*$", heading, re.I)
    if heading_match:
        heading_name = heading_match.group(1).strip()
    description_match = re.search(r"\bwatch for\s+(.+?)\s+on\b", description, re.I)
    if description_match:
        description_name = description_match.group(1).strip()
    if (
        heading_name
        and description_name
        and _normalized_phrase(heading_name) != _normalized_phrase(description_name)
    ):
        problems.append(
            "services.heading names %s but services.description names %s"
            % (heading_name, description_name)
        )
    if problems:
        return FreshnessItem(
            "service name", False, "disagrees", "; ".join(problems[:3])
        )
    if heading_name and description_name:
        detail = "%s and %s agree across public sources" % (
            brand,
            heading_name,
        )
    else:
        detail = "%s agrees across public sources" % brand
    return FreshnessItem("service name", True, "ok", detail)


def _resolve_facts(value: str, content: dict) -> str:
    pricing = content.get("pricing") if isinstance(content.get("pricing"), dict) else {}
    price = pricing.get("price") if isinstance(pricing.get("price"), str) else ""
    note = pricing.get("note") if isinstance(pricing.get("note"), str) else ""
    return value.replace("{price}", price).replace("{cancel}", note)


def check_promises(content: dict) -> FreshnessItem:
    problems: list[str] = []
    for label, pattern, paths in PROMISE_GROUPS:
        for path in paths:
            value = get_path(content, path)
            if isinstance(value, str):
                value = _resolve_facts(value, content)
            if not isinstance(value, str) or not pattern.search(value):
                problems.append("%s does not say %s" % (path, label))
    status_home = get_path(content, "home.status")
    status_link = get_path(content, "signup_link.status")
    if (
        not isinstance(status_home, str)
        or not isinstance(status_link, str)
        or not status_home.strip()
        or not status_link.strip()
    ):
        problems.append("home.status or signup_link.status is missing")
    elif _normalized_phrase(status_home) != _normalized_phrase(status_link):
        problems.append("home.status and signup_link.status differ")
    if problems:
        return FreshnessItem(
            "promises", False, "disagree", "; ".join(problems[:3])
        )
    labels = ", ".join(group[0] for group in PROMISE_GROUPS)
    return FreshnessItem(
        "promises",
        True,
        "ok",
        "%s and the status line agree" % labels,
    )


def _month_number(name: str) -> int:
    return MONTH_NUM.get(name.lower().rstrip("."), 0)


def _make_date(year, month, day) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except (TypeError, ValueError):
        return None


def find_dates(text: str) -> list[tuple[date, int, int]]:
    """Return (date, start, end) for each dated text in one string."""
    found: list[tuple[date, int, int]] = []
    occupied: list[tuple[int, int]] = []

    def add(value: date | None, start: int, end: int) -> None:
        if value is None:
            return
        if any(not (end <= used_start or start >= used_end) for used_start, used_end in occupied):
            return
        occupied.append((start, end))
        found.append((value, start, end))

    for match in ISO_DATE_RE.finditer(text):
        add(
            _make_date(match.group(1), match.group(2), match.group(3)),
            match.start(),
            match.end(),
        )
    for match in MONTH_DAY_YEAR_RE.finditer(text):
        add(
            _make_date(
                match.group(3),
                _month_number(match.group(1)),
                match.group(2),
            ),
            match.start(),
            match.end(),
        )
    for match in DAY_MONTH_YEAR_RE.finditer(text):
        add(
            _make_date(
                match.group(3),
                _month_number(match.group(2)),
                match.group(1),
            ),
            match.start(),
            match.end(),
        )
    for match in MONTH_YEAR_RE.finditer(text):
        add(
            _make_date(
                match.group(2),
                _month_number(match.group(1)),
                1,
            ),
            match.start(),
            match.end(),
        )
    found.sort(key=lambda item: item[1])
    return found


def check_dated_text(
    content: dict,
    sample_report: dict,
    templates: dict[str, str],
    today: date,
) -> FreshnessItem:
    dated: list[tuple[date, str]] = []
    for label, text in flatten_strings(content):
        for value, _start, _end in find_dates(text):
            dated.append((value, label))
    for label, text in flatten_strings(sample_report):
        for value, _start, _end in find_dates(text):
            dated.append((value, "sample_report." + label))
    for name, text in templates.items():
        for value, _start, _end in find_dates(str(text)):
            dated.append((value, "templates/" + str(name)))
    unique = sorted(set(dated), key=lambda item: (item[0], item[1]))
    if not unique:
        return FreshnessItem(
            "dated text", True, "fresh", "no dated text found"
        )
    newest_date, newest_label = unique[-1]
    age = (today - newest_date).days
    if age < MAX_AGE_DAYS:
        return FreshnessItem(
            "dated text",
            True,
            "fresh",
            "newest %s is %d days old (limit %d days) in %s"
            % (newest_date.isoformat(), age, MAX_AGE_DAYS, newest_label),
        )
    return FreshnessItem(
        "dated text",
        False,
        "stale",
        "newest %s is %d days old (limit %d days) in %s"
        % (newest_date.isoformat(), age, MAX_AGE_DAYS, newest_label),
    )


def evaluate(
    content: dict,
    sample_report: dict | None = None,
    templates: dict[str, str] | None = None,
    today: date | None = None,
) -> list[FreshnessItem]:
    report = sample_report or {}
    pages = templates or {}
    day = today if isinstance(today, date) else _today_date(today)
    return [
        check_price(content, report, pages),
        check_service_name(content),
        check_promises(content),
        check_dated_text(content, report, pages, day),
    ]


def summary_line(items: list[FreshnessItem]) -> str:
    parts = []
    for item in items:
        if item.name == "dated text":
            state = "fresh" if item.ok else "stale"
        elif item.name == "promises":
            state = "ok" if item.ok else "disagree"
        else:
            state = "ok" if item.ok else "disagrees"
        parts.append("%s %s" % (item.name, state))
    return "Freshness: " + "; ".join(parts) + "."


def issue_body(items: list[FreshnessItem], time_text: str) -> str:
    lines = [
        MARKER,
        "Updated: %s" % time_text,
        "",
    ]
    lines.extend(item.line for item in items)
    return "\n".join(lines) + "\n"


def _github_client(source):
    repository = _read_setting(source, "GITHUB_REPOSITORY")
    token = _read_setting(source, "GH_TOKEN") or _read_setting(source, "GITHUB_TOKEN")
    if not repository and not token:
        return None
    try:
        return launch_readiness._github_from_env(source)
    except Exception:
        raise FreshnessError("GitHub issue settings are not valid") from None


def _issue_number(item, action: str) -> int:
    if not isinstance(item, dict):
        raise FreshnessError("GitHub issue could not be %s" % action)
    number = item.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        raise FreshnessError("GitHub issue could not be %s" % action)
    return number


def update_issue(client, body: str) -> int | None:
    if client is None:
        return None
    try:
        existing = client.find_issue(ISSUE_TITLE)
        if existing is None:
            created = client.create_issue(ISSUE_TITLE, body)
            return _issue_number(created, "created")
        number = _issue_number(existing, "found")
        updated = client.update_issue(number, body)
        _issue_number(updated, "updated")
        return number
    except FreshnessError:
        raise
    except Exception:
        raise FreshnessError("GitHub issue call failed") from None


def run(
    env=None,
    out=print,
    github=None,
    now=None,
    today=None,
    issue=True,
    content: dict | None = None,
    content_source: str | None = None,
    sample_report: dict | None = None,
    sample_report_source: str | None = None,
    templates: dict[str, str] | None = None,
    templates_dir: Path | str = TEMPLATES_DIR,
) -> int:
    source = os.environ if env is None else env
    try:
        if content is None:
            if content_source is not None:
                content = _literal_from_source(content_source, "CONTENT")
                if not isinstance(content, dict) or not content:
                    raise FreshnessError("app/content.py: no CONTENT found")
            else:
                content = load_content()
        if sample_report is None:
            if sample_report_source is not None:
                sample_report = _literal_from_source(
                    sample_report_source, "SAMPLE_REPORT"
                )
                if not isinstance(sample_report, dict):
                    sample_report = {}
            else:
                sample_report = load_sample_report()
        if templates is None:
            templates = load_templates(templates_dir)
        day = _today_date(today, now)
        items = evaluate(content, sample_report, templates, today=day)
        client = github
        if client is None and issue:
            client = _github_client(source)
        body = issue_body(items, _time_text(now))
        if issue:
            update_issue(client, body)
    except FreshnessError as error:
        out("Error: %s." % error)
        return 1
    except Exception:
        out("Error: freshness check failed.")
        return 1
    out(summary_line(items))
    return 0 if all(item.ok for item in items) else 1


def main(argv: list[str] | None = None, out=print) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv:
        out("Error: bad arguments.")
        return 1
    try:
        return run(out=out)
    except Exception:
        out("Error: freshness check failed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

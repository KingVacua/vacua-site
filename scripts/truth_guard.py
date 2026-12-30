#!/usr/bin/env python3
"""Check that public claims match the code and page dates are current.

Run with:

    python scripts/truth_guard.py

Every failure is one plain line naming the page and the claim. A page date
newer than the shown "Last updated" date fails. A shown date more than 45 days
old prints a warning and does not fail. Dates come from the page text only, so
the check also works on a plain copy with no version history.
"""
from __future__ import annotations

import html as html_lib
import re
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import freshness

STALE_WARN_DAYS = 45

# Every FAQ claim must match a line in the limits or sample report code.
FAQ_CLAIMS = {
    "What does a scan check?": (
        (
            "finds problems you can fix",
            "app/limits.py",
            "A scan reads the automation files in one repository and finds problems you can fix. Covered checks are listed in the report you receive.",
        ),
    ),
    "How long does a fix take?": (
        (
            "There is no set time for a fix.",
            "app/limits.py",
            "There is no set time for a fix.",
        ),
        (
            "I reply by email with the next step and a payment link.",
            "app/limits.py",
            "I reply by email with the next step and a payment link.",
        ),
        (
            "Fixes are sent as small changes you review and accept.",
            "app/limits.py",
            "Fixes are sent as small changes you review and accept.",
        ),
    ),
    "What happens when a check keeps failing?": (
        (
            "When a check keeps failing, it stays on the list.",
            "app/limits.py",
            "When a check keeps failing, it stays on the list.",
        ),
        (
            "Each month you get a new report with the same checks and a list of new findings.",
            "app/sample_report.py",
            "Each month you get a new report with the same checks",
        ),
        (
            "Fixes are sent as small changes you review and accept.",
            "app/limits.py",
            "Fixes are sent as small changes you review and accept.",
        ),
        (
            "I do not promise green checks during a third-party outage.",
            "app/limits.py",
            "I do not promise green checks during a third-party outage.",
        ),
    ),
    "What do I need to give you?": (
        (
            "The request form asks for your name, your email and the repository address, plus one optional line.",
            "app/limits.py",
            "The request form asks for your name, your email and the repository address, plus one optional line.",
        ),
        (
            "Do not send secrets or access details.",
            "app/limits.py",
            "Do not send secrets or access details.",
        ),
        ("100 characters for your name", "app/limits.py", "REQUEST_NAME_MAX_LENGTH = 100"),
        ("254 for your email", "app/limits.py", "REQUEST_EMAIL_MAX_LENGTH = 254"),
        (
            "300 for the repository address",
            "app/limits.py",
            "REQUEST_REPOSITORY_MAX_LENGTH = 300",
        ),
        ("500 for the optional line", "app/limits.py", "REQUEST_NOTE_MAX_LENGTH = 500"),
    ),
    "How do I reach you?": (
        (
            "I reply by email to the address you give me.",
            "app/limits.py",
            "I reply by email to the address you give me.",
        ),
    ),
    "How does billing and cancel work?": (
        (
            "The price is one flat monthly fee for each repository.",
            "app/limits.py",
            "The price is one flat monthly fee for each repository.",
        ),
        (
            "The site takes no payment.",
            "app/limits.py",
            "The site takes no payment.",
        ),
        (
            "I reply by email with the next step and a payment link.",
            "app/limits.py",
            "I reply by email with the next step and a payment link.",
        ),
        (
            "Cancel any time. Send a note and I stop the watch for that repository.",
            "app/limits.py",
            "{cancel} Send a note and I stop the watch for that repository.",
        ),
    ),
    "What will you not touch in my repository?": (
        (
            "Only automation files that the scan finds and you accept are changed.",
            "app/limits.py",
            "Only automation files that the scan finds and you accept are changed.",
        ),
        (
            "I do not build new automation or add features to your repository.",
            "app/limits.py",
            "I do not build new automation or add features to your repository.",
        ),
        (
            "You decide what your product does.",
            "app/limits.py",
            "No product choices. You decide what your product does.",
        ),
        (
            "the repository you name",
            "app/limits.py",
            "No work outside the repository you name.",
        ),
    ),
    "What happens to secrets?": (
        (
            "I do not ask for secrets, store them or handle secret values.",
            "app/limits.py",
            "I do not ask for secrets, store them or handle secret values.",
        ),
        (
            "Do not send secrets or access details.",
            "app/limits.py",
            "Do not send secrets or access details.",
        ),
        (
            "no access to your data beyond what you send",
            "app/limits.py",
            "No access to your data beyond what you send me.",
        ),
        (
            "file and line to check without seeing the value",
            "app/sample_report.py",
            "File %s, line %s: %s",
        ),
    ),
    "What do the 30 days of watching cover?": (
        (
            "A month of watching is 30 days for one repository.",
            "app/limits.py",
            "A month of watching is 30 days for one repository.",
        ),
        ("WATCH_PERIOD_DAYS = 30", "app/limits.py", "WATCH_PERIOD_DAYS = 30"),
        (
            "WATCH_REPOSITORY_COUNT = 1",
            "app/limits.py",
            "WATCH_REPOSITORY_COUNT = 1",
        ),
        (
            "Each month you get a new report with the same checks and a list of new findings.",
            "app/sample_report.py",
            "Each month you get a new report with the same checks",
        ),
        (
            "New breaks found in that period are fixed the same way.",
            "app/limits.py",
            "New breaks found in that period are fixed the same way.",
        ),
        (
            "Fixes are sent as small changes you review and accept.",
            "app/limits.py",
            "Fixes are sent as small changes you review and accept.",
        ),
    ),
}

# First-person feature verbs that the service code does not back. A negative
# sentence such as "I do not build new automation" is allowed.
FEATURE_CLAIM_RE = re.compile(
    r"\b(?:I|we)\s+(?:also\s+|now\s+)?"
    r"(deploy|host|build|create|design|develop|maintain|manage|offer|provide|"
    r"support|integrate|write|sell|train|teach)\b[^.!?]*[.!?]?",
    re.I,
)
NEGATIVE_RE = re.compile(r"\b(?:do not|don't|not|never|no)\b", re.I)

# Every number or time promise on a /fix/ page needs a backing line in the repo.
FIX_BACKED_NUMBERS = {
    "60": (".github/keepalive.md", "60 days"),
}
FIX_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)?\b")
FIX_PROMISE_RE = re.compile(
    r"\b(?:guarantee[ds]?|promis(?:e|es|ed)|always|"
    r"within\s+(?:\w+\s+)?(?:minutes?|hours?|days?|weeks?)|\b"
    r"fix(?:es|ed)?\b[^.!?]{0,30}\b(?:minutes?|hours?|days?|weeks?)\b|"
    r"(?:minutes?|hours?|days?|weeks?)\s+to\s+fix)\b",
    re.I,
)


def folded(text: str) -> str:
    return " ".join(str(text).lower().split())


def resolved(text: str, content: dict) -> str:
    pricing = content.get("pricing") if isinstance(content, dict) else {}
    if not isinstance(pricing, dict):
        pricing = {}
    price = str(pricing.get("price") or "")
    note = str(pricing.get("note") or "")
    return str(text).replace("{price}", price).replace("{cancel}", note)


def page_text(html: str) -> str:
    html = html_lib.unescape(html)
    if "<main" in html:
        html = html.split("<main", 1)[1].split("</main>", 1)[0]
    had_space = lambda chunk: " ".join(chunk.split())
    plain = []
    for chunk in html.replace("<", " <").split(">"):
        text = had_space(chunk)
        if text:
            plain.append(text)
    return folded(" ".join(plain))


def full_text(html: str, lower: bool = True) -> str:
    html = html_lib.unescape(html)
    plain = []
    for chunk in html.replace("<", " <").split(">"):
        text = " ".join(chunk.split())
        if text:
            plain.append(text)
    joined = " ".join(plain)
    return folded(joined) if lower else joined


def _failure(page: str, claim: str, detail: str = "") -> str:
    line = "FAIL: %s: %s" % (page, claim)
    if detail:
        line += ": " + detail
    return line


def _read_source(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        return ""


def check_sample_report(pages: dict[str, str], content: dict, report: dict) -> list[str]:
    failures: list[str] = []
    html = pages.get("/sample-report", "")
    text = page_text(html)
    labels = content.get("sample_report") if isinstance(content.get("sample_report"), dict) else {}
    pricing = content.get("pricing") if isinstance(content.get("pricing"), dict) else {}

    headings = (
        ("checked_heading", "checked"),
        ("counts_heading", "counts"),
        ("findings_heading", "findings"),
        ("fix_heading", "fix"),
        ("clean_heading", "clean"),
        ("monthly_heading", "monthly"),
        ("cost_heading", "cost"),
    )
    for key, kind in headings:
        heading = labels.get(key)
        if not isinstance(heading, str) or not heading.strip():
            failures.append(
                _failure("/sample-report", 'report section "%s"' % key, "is missing from content")
            )
            continue
        if folded(heading) not in text:
            failures.append(
                _failure(
                    "/sample-report",
                    'report section "%s"' % heading,
                    "is missing from the page",
                )
            )
            continue
        problem = ""
        if kind == "checked":
            checks = report.get("checks") if isinstance(report.get("checks"), (list, tuple)) else ()
            if not checks:
                problem = "has no check lines in the report code"
            else:
                for line in checks:
                    if folded(line) not in text:
                        problem = 'is missing check "%s"' % line
                        break
        elif kind == "counts":
            counts = report.get("counts") if isinstance(report.get("counts"), (list, tuple)) else ()
            if not counts:
                problem = "has no count lines in the report code"
            else:
                for row in counts:
                    if not isinstance(row, dict):
                        continue
                    line = "%s: %s" % (row.get("level", ""), row.get("count", ""))
                    if folded(line) not in text:
                        problem = 'is missing count "%s"' % line
                        break
        elif kind == "findings":
            findings = report.get("findings") if isinstance(report.get("findings"), (list, tuple)) else ()
            if not findings:
                problem = "has no finding lines in the report code"
            else:
                for row in findings:
                    if not isinstance(row, dict):
                        continue
                    title = str(row.get("title") or "")
                    if title and folded(title) not in text:
                        problem = 'is missing finding "%s"' % title
                        break
        elif kind == "fix":
            fix = report.get("fix_first")
            if not isinstance(fix, str) or not fix.strip():
                problem = "has no fix line in the report code"
            elif folded(fix) not in text:
                problem = "is missing the fix line from the report code"
        elif kind == "clean":
            for field in ("clean_findings", "clean_fix"):
                line = report.get(field)
                if not isinstance(line, str) or not line.strip():
                    problem = "has no clean report line in the report code"
                    break
                if folded(line) not in text:
                    problem = 'is missing clean line "%s"' % line
                    break
        elif kind == "monthly":
            line = report.get("monthly_line")
            if not isinstance(line, str) or not line.strip():
                problem = "has no monthly line in the report code"
            elif folded(line) not in text:
                problem = "is missing the monthly line from the report code"
        elif kind == "cost":
            price = resolved(str(pricing.get("price") or ""), content)
            note = resolved(str(pricing.get("note") or ""), content)
            if not price or not note:
                problem = "has no price source"
            elif folded(price) not in text or folded(note) not in text:
                problem = "is missing the price block text"
        if problem:
            failures.append(
                _failure(
                    "/sample-report",
                    'report section "%s"' % heading,
                    problem,
                )
            )

    note = labels.get("sample_note") if isinstance(labels.get("sample_note"), str) else ""
    if "not a customer" not in folded(note):
        failures.append(
            _failure('/sample-report', 'sample label "not a customer"', "is missing")
        )
    elif folded(note) not in text:
        failures.append(
            _failure('/sample-report', 'sample label "not a customer"', "is missing from the page")
        )
    return failures


def check_sample_work(pages: dict[str, str], content: dict) -> list[str]:
    failures: list[str] = []
    labels = content.get("sample_work") if isinstance(content.get("sample_work"), dict) else {}
    lead = labels.get("lead") if isinstance(labels.get("lead"), str) else ""
    text = page_text(pages.get("/sample-work", ""))
    if "not a customer" not in folded(lead):
        failures.append(
            _failure('/sample-work', 'sample label "not a customer"', "is missing")
        )
    elif folded(lead) not in text:
        failures.append(
            _failure('/sample-work', 'sample label "not a customer"', "is missing from the page")
        )
    return failures


def check_faq(pages: dict[str, str], content: dict) -> list[str]:
    failures: list[str] = []
    faq = content.get("faq") if isinstance(content.get("faq"), dict) else {}
    questions = faq.get("questions") if isinstance(faq.get("questions"), (list, tuple)) else ()
    items = {}
    for item in questions:
        if isinstance(item, dict) and isinstance(item.get("q"), str):
            items[item["q"]] = resolved(str(item.get("a") or ""), content)
    for question in sorted(set(items) - set(FAQ_CLAIMS)):
        failures.append(
            _failure("/faq", 'FAQ question "%s"' % question, "has no backing code line")
        )
    for question, claims in FAQ_CLAIMS.items():
        answer = items.get(question)
        if answer is None:
            failures.append(
                _failure("/faq", 'FAQ question "%s"' % question, "is missing")
            )
            continue
        for phrase, relative, backing in claims:
            source = _read_source(relative)
            if phrase.startswith("WATCH_"):
                if folded(phrase) in folded(source):
                    continue
                failures.append(
                    _failure(
                        "/faq",
                        'FAQ answer "%s"' % question,
                        'backing line is missing from %s: "%s"' % (relative, phrase),
                    )
                )
                break
            if folded(phrase) in folded(answer) and folded(backing) in folded(source):
                continue
            if folded(phrase) not in folded(answer):
                detail = 'does not match the limits page or report code: missing "%s"' % phrase
            else:
                detail = 'backing line is missing from %s: "%s"' % (relative, backing)
            failures.append(
                _failure("/faq", 'FAQ answer "%s"' % question, detail)
            )
            break
    rendered = page_text(pages.get("/faq", ""))
    for question, answer in items.items():
        if question and folded(question) not in rendered:
            failures.append(
                _failure("/faq", 'FAQ question "%s"' % question, "is missing from the page")
            )
        elif answer and folded(answer) not in rendered:
            failures.append(
                _failure("/faq", 'FAQ answer "%s"' % question, "is missing from the page")
            )
    return failures


def check_limits(pages: dict[str, str], limits_module) -> list[str]:
    failures: list[str] = []
    text = page_text(pages.get("/limits", ""))
    for line in getattr(limits_module, "SERVICE_LIMITS", ()):
        if folded(line) not in text:
            failures.append(
                _failure("/limits", 'limit "%s"' % line, "is missing from the page")
            )
    return failures


def check_feature_claims(pages: dict[str, str]) -> list[str]:
    failures: list[str] = []
    for path, html in pages.items():
        text = full_text(html, lower=False)
        seen = set()
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if NEGATIVE_RE.search(sentence):
                continue
            for match in FEATURE_CLAIM_RE.finditer(sentence):
                claim = " ".join(match.group(0).split())
                if claim in seen:
                    continue
                seen.add(claim)
                failures.append(
                    _failure(
                        path,
                        'feature claim "%s"' % claim,
                        "is not supported by the code",
                    )
                )
    return failures


def check_fact_tokens(pages: dict[str, str]) -> list[str]:
    failures: list[str] = []
    for path, html in pages.items():
        for token in ("{cancel}", "{price}"):
            if token in html:
                failures.append(
                    _failure(path, 'fact token "%s"' % token, "was not resolved")
                )
    return failures


def check_staleness(
    pages: dict[str, str],
    shown_date: date,
    today: date,
    max_age_days: int = STALE_WARN_DAYS,
) -> tuple[list[str], list[str]]:
    failures: list[str] = []
    warnings: list[str] = []
    age = (today - shown_date).days
    for path in sorted(pages):
        text = full_text(pages[path])
        found = freshness.find_dates(text)
        newer = sorted({value for value, _start, _end in found if value > shown_date})
        if newer:
            failures.append(
                _failure(
                    path,
                    "content date %s is newer than Last updated %s"
                    % (newer[-1].isoformat(), shown_date.isoformat()),
                )
            )
        shows_date = any(value == shown_date for value, _start, _end in found)
        if shows_date and age > max_age_days:
            warnings.append(
                "WARN: %s: Last updated %s is %d days old (limit %d days)"
                % (path, shown_date.isoformat(), age, max_age_days)
            )
    return failures, warnings


def _fix_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _fix_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _fix_strings(item)


def _fix_backing_ok(relative: str, phrase: str) -> bool:
    return folded(phrase) in folded(_read_source(relative))


def check_fix_pages(pages: dict[str, str], content: dict, fix_module=None) -> list[str]:
    if fix_module is None:
        from app import fix_pages as fix_module

    failures: list[str] = []
    records = tuple(getattr(fix_module, "PAGES", ()))
    groups = tuple(getattr(fix_module, "GROUPS", ()))
    index_data = getattr(fix_module, "INDEX", {})
    by_slug = {record.get("slug"): record for record in records if isinstance(record, dict)}
    valid_kinds = {kind for kind, _label in groups}

    blocks = index_data.get("blocks") if isinstance(index_data, dict) else {}
    blocks = blocks if isinstance(blocks, dict) else {}
    required_blocks = ("see", "causes", "steps", "proof", "scan_heading", "scan_body")
    for field in required_blocks:
        if not isinstance(blocks.get(field), str) or not blocks.get(field, "").strip():
            failures.append(_failure("/fix", 'index block "%s"' % field, "is missing from the data file"))

    index_html = pages.get("/fix", "")
    index_text = page_text(index_html)
    if not index_html.strip():
        failures.append(_failure("/fix", "index page", "is missing from the rendered pages"))
    for field in ("title", "description", "eyebrow", "heading", "lead"):
        value = index_data.get(field) if isinstance(index_data, dict) else ""
        if not isinstance(value, str) or not value.strip():
            failures.append(_failure("/fix", 'index field "%s"' % field, "is missing from the data file"))
        elif field in ("title", "description"):
            if folded(value) not in folded(full_text(index_html)):
                failures.append(_failure("/fix", 'index field "%s"' % field, "is missing from the page"))
        elif folded(value) not in index_text:
            failures.append(_failure("/fix", 'index field "%s"' % field, "is missing from the page"))

    grouped = getattr(fix_module, "grouped", lambda: ())()
    grouped_slugs = {item.get("slug") for group in grouped for item in group.get("pages", ())}
    if grouped_slugs != set(by_slug) or len(records) != len(grouped_slugs):
        failures.append(_failure("/fix", "index groups", "do not list every record once"))
    for kind, label in groups:
        if folded(label) not in index_text:
            failures.append(_failure("/fix", 'index group "%s"' % label, "is missing from the page"))
        for record in records:
            if record.get("kind") != kind:
                continue
            slug = record.get("slug", "")
            symptom = str(record.get("symptom") or "")
            link = '<a href="/fix/%s">%s</a>' % (slug, html_lib.escape(symptom))
            if link not in index_html:
                failures.append(
                    _failure("/fix", 'index link "%s"' % symptom, "is missing from the page")
                )

    pricing = content.get("pricing") if isinstance(content, dict) else {}
    pricing = pricing if isinstance(pricing, dict) else {}
    cta_href = str(pricing.get("cta_href") or "")
    cta_label = str(pricing.get("cta") or "")

    for record in records:
        slug = str(record.get("slug") or "")
        path = "/fix/" + slug if slug else "/fix/<missing slug>"
        if not slug:
            failures.append(_failure(path, "record slug", "is missing"))
            continue
        if record.get("kind") not in valid_kinds:
            failures.append(_failure(path, "record kind", "is not one of the index groups"))
        for field in ("symptom", "title", "description", "eyebrow", "heading", "lead"):
            value = record.get(field)
            if not isinstance(value, str) or not value.strip():
                failures.append(_failure(path, 'field "%s"' % field, "is missing"))
        for field in ("see", "causes", "steps", "proof"):
            value = record.get(field)
            if not isinstance(value, (list, tuple)) or not value or not all(
                isinstance(line, str) and line.strip() for line in value
            ):
                failures.append(_failure(path, 'block "%s"' % field, "has no plain lines"))

        related = record.get("related")
        if (
            not isinstance(related, (list, tuple))
            or len(related) != 2
            or len(set(related)) != 2
            or slug in related
        ):
            failures.append(_failure(path, "related links", "must name two other fix pages"))
            related = ()
        for target in related:
            if target not in by_slug:
                failures.append(
                    _failure(path, 'related link "/fix/%s"' % target, "points to no fix record")
                )

        html = pages.get(path)
        if not isinstance(html, str) or not html.strip():
            failures.append(_failure(path, "fix page", "is missing from the rendered pages"))
            continue
        text = page_text(html)
        for field in ("symptom", "heading", "lead"):
            value = record.get(field)
            if isinstance(value, str) and value.strip() and folded(value) not in text:
                failures.append(_failure(path, 'field "%s"' % field, "is missing from the page"))
        for field in ("see", "causes", "steps", "proof"):
            heading = blocks.get(field)
            if isinstance(heading, str) and heading.strip() and folded(heading) not in text:
                failures.append(
                    _failure(path, 'block "%s"' % heading, "is missing from the page")
                )
            value = record.get(field)
            if isinstance(value, (list, tuple)):
                for line in value:
                    if isinstance(line, str) and line.strip() and folded(line) not in text:
                        failures.append(
                            _failure(path, 'line "%s"' % line, "is missing from the page")
                        )
        for field in ("scan_heading", "scan_body"):
            value = blocks.get(field)
            if isinstance(value, str) and value.strip() and folded(value) not in text:
                failures.append(
                    _failure(path, 'scan block "%s"' % value, "is missing from the page")
                )
        if cta_href and ('href="%s"' % html_lib.escape(cta_href)) not in html:
            failures.append(
                _failure(path, 'scan link "%s"' % cta_href, "is missing from the page")
            )
        if cta_label and folded(cta_label) not in text:
            failures.append(
                _failure(path, 'scan link text "%s"' % cta_label, "is missing from the page")
            )
        for target in related:
            if target in by_slug:
                link = 'href="/fix/%s"' % target
                if link not in html:
                    failures.append(
                        _failure(path, 'related link "/fix/%s"' % target, "is missing from the page")
                    )

        record_text = folded(" ".join(_fix_strings(record)))
        for match in FIX_NUMBER_RE.finditer(record_text):
            number = match.group(0)
            backing = FIX_BACKED_NUMBERS.get(number)
            if backing is None:
                failures.append(
                    _failure(path, 'number "%s"' % number, "has no backing in the repo")
                )
            else:
                relative, phrase = backing
                if folded(phrase) not in record_text or not _fix_backing_ok(relative, phrase):
                    failures.append(
                        _failure(
                            path,
                            'number claim "%s"' % phrase,
                            'does not match %s' % relative,
                        )
                    )
        for match in FIX_PROMISE_RE.finditer(record_text):
            claim = " ".join(match.group(0).split())
            failures.append(
                _failure(path, 'fix promise "%s"' % claim, "makes a claim the site cannot keep")
            )
    return failures


def evaluate(
    pages_list,
    content: dict,
    limits_module,
    report: dict,
    shown_date: date,
    today: date,
    fix_module=None,
) -> tuple[list[str], list[str]]:
    pages = dict(pages_list)
    failures: list[str] = []
    failures.extend(check_sample_report(pages, content, report))
    failures.extend(check_sample_work(pages, content))
    failures.extend(check_faq(pages, content))
    failures.extend(check_limits(pages, limits_module))
    failures.extend(check_feature_claims(pages))
    failures.extend(check_fact_tokens(pages))
    failures.extend(check_fix_pages(pages, content, fix_module))
    stale_failures, warnings = check_staleness(pages, shown_date, today)
    failures.extend(stale_failures)
    return failures, warnings


def load_pages() -> list[tuple[str, str]]:
    import public_words_check

    with public_words_check.check_environment():
        from fastapi.testclient import TestClient
        from app import main

        with TestClient(main.app) as client:
            return [
                (path, client.get(path).text)
                for path in main.PUBLIC_PAGES
            ]


def run(
    out=print,
    pages=None,
    content=None,
    limits_module=None,
    report=None,
    shown_date: date | None = None,
    today: date | None = None,
) -> int:
    if content is None:
        from app.content import CONTENT as content
    if limits_module is None:
        from app import limits as limits_module
    if report is None:
        from app import sample_report

        report = sample_report.report()
    if shown_date is None:
        from app import dates

        try:
            shown_date = datetime.strptime(dates.LAST_UPDATED, "%B %d, %Y").date()
        except (TypeError, ValueError):
            out("FAIL: dates: Last updated date cannot be read")
            return 1
    if today is None:
        today = date.today()
    if pages is None:
        pages = load_pages()
    failures, warnings = evaluate(
        pages, content, limits_module, report, shown_date, today
    )
    for line in failures:
        out(line)
    for line in warnings:
        out(line)
    if failures:
        return 1
    if warnings:
        out("PASS: site truth and dates ok (%d warnings)" % len(warnings))
    else:
        out("PASS: site truth and dates ok")
    return 0


def main(argv=None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments:
        print("Error: truth_guard takes no arguments")
        return 1
    return run()


if __name__ == "__main__":
    raise SystemExit(main())

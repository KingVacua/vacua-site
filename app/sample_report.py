"""Sanitized current sample report and its pass and fail lines.

The date, repository names, file names and extra comments are removed.
"""
from __future__ import annotations

import json
import logging
import re

SAMPLE_REPORT = {
    "checks": (
        "Every action is pinned to a full version ID.",
        "Every automation file sets permissions at the top or on every job.",
        "No automation file grants write permission at the top level.",
        "Every automation file has a Purpose line and a State line (advice).",
        "No schedule uses a range with a step.",
        "No automation file is parked or in an unknown state.",
    ),
    "checked": "Automation files read: 6.",
    "counts": (
        {"level": "High", "count": 1},
        {"level": "Medium", "count": 1},
        {"level": "Low", "count": 1},
        {"level": "Total", "count": 3},
    ),
    "findings": (
        {
            "level": "High",
            "file": "1",
            "line": 20,
            "title": "Write permission is granted at the top level",
        },
        {
            "level": "Medium",
            "file": "2",
            "line": 14,
            "title": "Permission block is missing",
        },
        {
            "level": "Low",
            "file": "3",
            "line": 28,
            "title": "Purpose line or State line is missing (advice)",
        },
    ),
    "fix_first": (
        "Fix first: the High finding in file 1 at line 20 "
        "(Write permission is granted at the top level). Why: High findings can let "
        "an automation file run different code or use more access than it needs. "
        "After High findings, fix Medium findings, then Low advice."
    ),
    "clean_findings": "None. No findings were found.",
    "clean_fix": (
        "Nothing needs a fix first. No problems were found in the automation files checked."
    ),
    "monthly_line": (
        "Each month you get a new report with the same checks and a list of new "
        "findings."
    ),
}

# Which check fails at which severity in the sample. Each fail names a finding.
CHECK_STATUS = {
    "Every action is pinned to a full version ID.": ("Pass", ""),
    "Every automation file sets permissions at the top or on every job.": ("Fail", "Medium"),
    "No automation file grants write permission at the top level.": ("Fail", "High"),
    "Every automation file has a Purpose line and a State line (advice).": (
        "Fail",
        "Low",
    ),
    "No schedule uses a range with a step.": ("Pass", ""),
    "No automation file is parked or in an unknown state.": ("Pass", ""),
}
MAX_REPORT_BYTES = 100_000
MAX_REPORT_KEYS = 16
MAX_CHECKS = 50
MAX_COUNTS = 10
MAX_FINDINGS = 50
MAX_CHECK_LENGTH = 500
MAX_CHECKED_LENGTH = 300
MAX_TITLE_LENGTH = 300
MAX_LONG_TEXT_LENGTH = 1000
MAX_SHORT_TEXT_LENGTH = 500
MAX_COUNT = 1_000_000
MAX_LINE = 1_000_000
MAX_FILE_ID_LENGTH = 6

SEVERITY_RANK = {"High": 0, "Medium": 1, "Low": 2, "Total": 3}
DATE_RE = re.compile(r"\b(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}\b")
ALLOWED_KEYS = frozenset(
    {
        "checks",
        "checked",
        "counts",
        "findings",
        "fix_first",
        "clean_findings",
        "clean_fix",
        "monthly_line",
    }
)

logger = logging.getLogger(__name__)


def _invalid(reason: str = "the data is not valid") -> ValueError:
    return ValueError("sample report %s" % reason)


def _text(value, max_length: int, required: bool = True) -> str:
    if not isinstance(value, str):
        raise _invalid("has an invalid field")
    if len(value) > max_length:
        raise _invalid("text is too long")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise _invalid("has a control character")
    if DATE_RE.search(value):
        raise _invalid("contains a date")
    text = value.strip()
    if required and not text:
        raise _invalid("has an empty field")
    return text


def _load_source(data):
    if data is None:
        return SAMPLE_REPORT
    if isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
        if len(raw) > MAX_REPORT_BYTES:
            raise _invalid("is too large")
        if not raw.strip():
            raise _invalid("is empty")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise _invalid("is not valid UTF-8 text") from None
        try:
            return json.loads(text)
        except (ValueError, TypeError, RecursionError):
            raise _invalid("is not valid JSON") from None
    if isinstance(data, str):
        try:
            raw = data.encode("utf-8")
        except UnicodeEncodeError:
            raise _invalid("is not valid text") from None
        if len(raw) > MAX_REPORT_BYTES:
            raise _invalid("is too large")
        if not data.strip():
            raise _invalid("is empty")
        try:
            return json.loads(data)
        except (ValueError, TypeError, RecursionError):
            raise _invalid("is not valid JSON") from None
    return data


def _clean_counts(raw_counts) -> list[dict]:
    if not isinstance(raw_counts, (list, tuple)):
        raise _invalid("counts are not valid")
    if not raw_counts or len(raw_counts) > MAX_COUNTS:
        raise _invalid("counts are not valid")
    seen = set()
    severity_sum = 0
    total = None
    cleaned = []
    for item in raw_counts:
        if not isinstance(item, dict) or set(item) != {"level", "count"}:
            raise _invalid("counts are not valid")
        level = item["level"]
        count = item["count"]
        if not isinstance(level, str) or level not in SEVERITY_RANK or level in seen:
            raise _invalid("counts are not valid")
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or count < 0
            or count > MAX_COUNT
        ):
            raise _invalid("counts are not valid")
        seen.add(level)
        if level == "Total":
            total = count
        else:
            severity_sum += count
            cleaned.append({"level": level, "count": count})
    if total is None or total != severity_sum:
        raise _invalid("counts are not valid")
    cleaned.append({"level": "Total", "count": total})
    cleaned.sort(key=lambda item: SEVERITY_RANK[item["level"]])
    return cleaned


def _clean_findings(raw_findings) -> list[dict]:
    if not isinstance(raw_findings, (list, tuple)):
        raise _invalid("findings are not valid")
    if not raw_findings or len(raw_findings) > MAX_FINDINGS:
        raise _invalid("findings are not valid")
    cleaned = []
    for item in raw_findings:
        if not isinstance(item, dict) or set(item) != {"level", "file", "line", "title"}:
            raise _invalid("findings are not valid")
        level = item["level"]
        file_id = item["file"]
        line = item["line"]
        if level not in ("High", "Medium", "Low"):
            raise _invalid("findings are not valid")
        if (
            not isinstance(file_id, str)
            or not file_id.isascii()
            or not file_id.isdigit()
            or len(file_id) > MAX_FILE_ID_LENGTH
            or int(file_id) < 1
        ):
            raise _invalid("findings are not valid")
        if (
            isinstance(line, bool)
            or not isinstance(line, int)
            or line < 1
            or line > MAX_LINE
        ):
            raise _invalid("findings are not valid")
        title = _text(item["title"], MAX_TITLE_LENGTH)
        cleaned.append(
            {
                "level": level,
                "file": file_id,
                "line": line,
                "title": title,
            }
        )
    cleaned.sort(
        key=lambda item: (
            SEVERITY_RANK[item["level"]],
            int(item["file"]),
            item["line"],
            item["title"],
        )
    )
    return cleaned


def validate(data=None) -> dict:
    """Return a checked, sorted copy of the sample report or raise ValueError."""
    source = _load_source(data)
    if not isinstance(source, dict):
        raise _invalid("has the wrong shape")
    if len(source) > MAX_REPORT_KEYS or set(source) - ALLOWED_KEYS:
        raise _invalid("has an invalid field")
    raw_checks = source.get("checks")
    if not isinstance(raw_checks, (list, tuple)) or not raw_checks:
        raise _invalid("checks are not valid")
    if len(raw_checks) > MAX_CHECKS:
        raise _invalid("checks are not valid")
    checks = sorted(_text(item, MAX_CHECK_LENGTH) for item in raw_checks)
    checked = _text(source.get("checked"), MAX_CHECKED_LENGTH)
    counts = _clean_counts(source.get("counts"))
    findings = _clean_findings(source.get("findings"))
    fix_first = _text(source.get("fix_first"), MAX_LONG_TEXT_LENGTH)
    clean_findings = _text(source.get("clean_findings"), MAX_LONG_TEXT_LENGTH)
    clean_fix = _text(source.get("clean_fix"), MAX_LONG_TEXT_LENGTH)
    monthly_line = _text(source.get("monthly_line"), MAX_SHORT_TEXT_LENGTH)
    finding_by_level = {item["level"]: item for item in findings}
    check_results = []
    for check in checks:
        status, level = CHECK_STATUS.get(check, ("Pass", ""))
        line = ""
        finding = finding_by_level.get(level)
        if finding:
            line = "File %s, line %s: %s" % (
                finding["file"],
                finding["line"],
                finding["title"],
            )
        check_results.append({"check": check, "status": status, "line": line})
    return {
        "checks": tuple(checks),
        "check_results": tuple(check_results),
        "checked": checked,
        "counts": tuple(counts),
        "findings": tuple(findings),
        "fix_first": fix_first,
        "clean_findings": clean_findings,
        "clean_fix": clean_fix,
        "monthly_line": monthly_line,
    }


def _empty_report() -> dict:
    return {
        "checks": (),
        "check_results": (),
        "checked": "",
        "counts": (),
        "findings": (),
        "fix_first": "",
        "clean_findings": "",
        "clean_fix": "",
        "monthly_line": "",
    }


def report(data=None) -> dict:
    """Return checked report data, or an empty safe copy with one plain line."""
    try:
        return validate(data)
    except ValueError as error:
        logger.warning("sample report unavailable: %s", error)
        return _empty_report()
    except Exception:
        logger.warning("sample report unavailable: the data is not valid")
        return _empty_report()

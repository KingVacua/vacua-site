"""Sanitized copy of a real sample report.

The date, repository names, file names and extra comments are removed.
"""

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
            "title": "Top permission block is not empty (advice)",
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
        "findings for $19.77 per month."
    ),
}

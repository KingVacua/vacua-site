"""Sanitized copy of a real sample report.

The date, repository names, file names and owner notes are removed.
"""

SAMPLE_REPORT = {
    "checked": "The scan read 18 repositories.",
    "counts": (
        {"level": "High", "count": 4},
        {"level": "Medium", "count": 2},
    ),
    "findings": (
        {
            "level": "High",
            "file": "1",
            "line": 20,
            "title": "Write permission is granted at the top level.",
            "detail": "Write permission at the top applies to every job.",
            "fix": "Move write permission to the job that needs it and set the top block to empty.",
        },
        {
            "level": "High",
            "file": "2",
            "line": 21,
            "title": "Write permission is granted at the top level.",
            "detail": "Write permission at the top applies to every job.",
            "fix": "Move write permission to the job that needs it and set the top block to empty.",
        },
        {
            "level": "High",
            "file": "3",
            "line": 23,
            "title": "Write permission is granted at the top level.",
            "detail": "Write permission at the top applies to every job.",
            "fix": "Move write permission to the job that needs it and set the top block to empty.",
        },
    ),
    "fix_first": "Move write permission from the top level to the job that needs it, and set the top permission block to empty.",
}

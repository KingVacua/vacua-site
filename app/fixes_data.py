"""Fix library content for the /fixes pages.

Ten failure classes from real runs. Plain words. No client names, no repo
names, no internal notes. Each entry: what you see, why it happens, what to
do, how to stop it coming back.
"""

from __future__ import annotations

FIXES = [
    {
        "slug": "push-to-protected-main",
        "title": "A scheduled workflow fails when it tries to commit",
        "symptom": "The job dies at the commit or push step, with a message about protected branches or GH006.",
        "cause": "The workflow writes to main with the workflow token, and branch protection blocks that push. Some settings only allow pushes through pull requests.",
        "fix": "Open a pull request from the job, or commit to an unprotected branch, or give the job its own token with the rights it needs.",
        "prevention": "Check every workflow that writes a file back to the repo. Each one needs a path that protection allows.",
    },
    {
        "slug": "concurrency-cancel",
        "title": "Runs show as cancelled, not failed",
        "symptom": "Several scheduled runs appear cancelled at the same moment.",
        "cause": "A concurrency group with cancel-in-progress on cancels older runs when a new one starts. On busy schedules this is normal.",
        "fix": "Nothing, if the newest run finished. Rerun by hand only when the newest run also failed.",
        "prevention": "Give each schedule its own group, or drop cancel-in-progress for jobs that must always finish.",
    },
    {
        "slug": "missing-permission",
        "title": "The token cannot write issues or comments",
        "symptom": "Sample GitHub Actions error: Resource not accessible by integration. This public example contains no customer data.",
        "cause": "The workflow or the job does not grant issues: write, or the repository setting for workflow permissions is read-only.",
        "fix": "Add the permission at the job that needs it, not at the top of the file.",
        "prevention": "Keep contents: read at the top. Grant one write permission per job, only where it is used.",
    },
    {
        "slug": "pinned-tool-too-new",
        "title": "A tool needs a newer runtime than the runner has",
        "symptom": "A step that installs or fetches a tool fails, and the log says the tool requires a newer language version than the one running.",
        "cause": "The tool raised its minimum version. The runner uses an older one, and the toolchain download is switched off.",
        "fix": "Let the toolchain download a newer version, or pin the tool to a version that still builds on the runner's runtime.",
        "prevention": "Pin both the tool and the runtime, and bump them together in one change.",
    },
    {
        "slug": "flaky-network-step",
        "title": "One step fails while the same pin works on every other job",
        "symptom": "Fifteen jobs pass and one fails at the same step, fetching the same commit or package.",
        "cause": "A network fetch or a download gave up on that runner. The pinned thing is fine.",
        "fix": "Rerun the failed job. If it fails again, look for a rate limit or a blocked host.",
        "prevention": "Keep the retry loop inside the step, and log which attempt failed.",
    },
    {
        "slug": "cve-strict-audit",
        "title": "The dependency audit fails with one known vulnerability",
        "symptom": "pip-audit or a similar strict audit exits non-zero and names a package and an advisory.",
        "cause": "A pinned dependency has a published advisory. A strict flag fails on any advisory, whether or not the code can reach it.",
        "fix": "Bump the package to a fixed version, or pin the patched release.",
        "prevention": "Run the audit on a schedule so a new advisory is a small bump, not a surprise on a release day.",
    },
    {
        "slug": "dead-model-id",
        "title": "Every call returns 404 and zero tokens",
        "symptom": "A model test scores zero, and the log shows an HTTP 404 with no output.",
        "cause": "The model identifier no longer exists at the provider.",
        "fix": "Replace the identifier with a live one and rerun. The gate was right.",
        "prevention": "Keep the model list in one file, and check it weekly against the provider's list.",
    },
    {
        "slug": "empty-table-regression",
        "title": "Staging shows zero rows where the last good build had nine",
        "symptom": "A staging or preview check fails with a row count of zero against a baseline of nine, and the deploy steps are skipped.",
        "cause": "The file or query the page reads was empty in that build. The page rendered, so it looked fine by hand.",
        "fix": "Find what fills the table, and check that file in staging. A build with no data is a failed build.",
        "prevention": "Keep the row count check, and make the empty state impossible to ship.",
    },
    {
        "slug": "one-timeout-in-a-large-suite",
        "title": "Three hundred tests pass and one times out",
        "symptom": "A large browser test suite fails one test on a locator timeout, and the summary shows almost everything green.",
        "cause": "The runner was slow with several workers on one machine. The test waits for something that is fine on a quiet machine.",
        "fix": "Rerun. If it follows you, raise the timeout for that spec or reduce the worker count.",
        "prevention": "Track how long each spec takes, and keep the slowest ones on their own job.",
    },
    {
        "slug": "leftover-node-warning",
        "title": "A deprecation warning about the Node version actions run on",
        "symptom": "The run logs a warning that an action targets an older Node version than the runner now forces.",
        "cause": "The action's own version is behind the runner image.",
        "fix": "Bump the action to its current version.",
        "prevention": "Let Dependabot keep actions current, and treat the warning as a task, not noise.",
    },
]

# Common aliases, in case callers use a different name for the list.
ENTRIES = FIXES
ITEMS = FIXES
DATA = FIXES
FIXES_DATA = FIXES
RECORDS = FIXES

INDEX = {
    "title": "GitHub Actions fix library — VacuaInterval",
    "description": "Plain fixes for real GitHub Actions failures, grouped by checkout, caching, permissions, scheduled runs, hooks, Godot, pytest and deploy.",
    "eyebrow": "Fix library",
    "heading": "Every GitHub Actions cause I have fixed.",
    "lead": "Pick the family that fits your failure. Each entry shows the symptom in plain words, the cause and the fix.",
    "families_heading": "Families",
    "short_heading": "Short fixes",
    "last_checked": "Last checked",
    "rules_label": "rules",
    "synced_label": "synced on",
    "entry_labels": {
        "symptom": "Symptom",
        "cause": "Cause",
        "fix": "Fix",
    },
}


def page(slug: str):
    for entry in FIXES:
        if entry["slug"] == slug:
            return entry
    raise KeyError(slug)

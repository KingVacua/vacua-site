"""The plain fix library. Add one record here to add one /fix/ page."""
from __future__ import annotations

GROUPS = (
    ("schedule", "Schedule"),
    ("test", "Tests and checks"),
    ("cost", "Cost"),
    ("deploy", "Deploy"),
    ("timing", "Timing"),
)

INDEX = {
    "title": "GitHub Actions fixes — VacuaInterval",
    "description": "Plain fixes for common GitHub Actions problems: schedules, failed jobs, permissions, cost, deploys, timeouts and cache misses.",
    "eyebrow": "Fix library",
    "heading": "GitHub Actions fixes.",
    "lead": "Pick the symptom you see. Each page shows what to check, the smallest fix and how to prove it worked.",
    "back_link": "Back to services",
    "related_heading": "Related fixes",
    "related_label": "Related fixes",
    "blocks": {
        "see": "What you see",
        "causes": "What usually causes it",
        "steps": "The smallest fix in steps",
        "proof": "How to prove it is fixed",
        "scan_heading": "Still red? Request a scan",
        "scan_body": "I scan one repository, send small fixes you review and watch the checks each month.",
    },
}

PAGES = (
    {
        "slug": "scheduled-workflow-never-runs",
        "kind": "schedule",
        "symptom": "A scheduled job never runs",
        "title": "Scheduled job never runs — VacuaInterval",
        "description": "Fix a GitHub Actions scheduled job that never runs. Check the 60-day switch-off, the default branch and the schedule syntax.",
        "eyebrow": "Fix: schedule",
        "heading": "A scheduled job never runs",
        "lead": "A schedule can be valid and still never start. Check these three causes first.",
        "see": (
            "The schedule is in the file, but no run starts at the set time.",
            "Other jobs in the same file still run on push.",
            "No error appears in the job list.",
        ),
        "causes": (
            "GitHub switches a schedule off after 60 days with no repository activity.",
            "A schedule only runs from the default branch, usually the main line.",
            "The cron line uses a time or syntax that GitHub does not accept.",
        ),
        "steps": (
            "Open the Actions tab and check that the schedule is enabled.",
            "Read the schedule line and use five plain cron fields.",
            "Make one small repository change, wait one cycle and check the job list.",
            "Run the job by hand once to prove the steps work.",
        ),
        "proof": (
            "A fresh run appears at the next set time without a manual start.",
            "The run log shows the expected date and the job ends green.",
        ),
        "related": ("scheduled-workflow-runs-at-wrong-time", "job-works-on-pr-but-fails-on-main"),
    },
    {
        "slug": "scheduled-workflow-runs-at-wrong-time",
        "kind": "schedule",
        "symptom": "A scheduled job starts at the wrong time",
        "title": "Scheduled job starts at the wrong time — VacuaInterval",
        "description": "Fix a GitHub Actions schedule that starts at the wrong time. Check the time zone, the start minute and the queue.",
        "eyebrow": "Fix: schedule",
        "heading": "A scheduled job starts at the wrong time",
        "lead": "A schedule can run on time and still look wrong on your clock. Check the time zone and the queue first.",
        "see": (
            "The job starts at an hour you did not expect.",
            "Two jobs start together and one waits.",
            "A run starts late on a busy day.",
        ),
        "causes": (
            "Cron uses UTC, not your local clock.",
            "Many schedules share the same minute and start late when GitHub is busy.",
            "A long run is still active and the next run waits on a concurrency group.",
        ),
        "steps": (
            "Convert the time you want to UTC.",
            "Give the job a start minute that no other schedule uses.",
            "Set a concurrency group and choose whether the new run waits or cancels the old one.",
            "Start one run by hand and check the shown start time.",
        ),
        "proof": (
            "The run starts in the UTC minute you chose.",
            "The job starts once at the expected time and does not stack.",
        ),
        "related": ("scheduled-workflow-never-runs", "flaky-timeout"),
    },
    {
        "slug": "job-works-on-pr-but-fails-on-main",
        "kind": "test",
        "symptom": "A job passes on a PR but fails on main",
        "title": "Job passes on a PR but fails on main — VacuaInterval",
        "description": "Fix a GitHub Actions job that passes on a PR and fails on main. Compare the event, the stored settings and the job permissions.",
        "eyebrow": "Fix: tests and checks",
        "heading": "A job passes on a PR but fails on main",
        "lead": "The same test can take a different path on a PR and on main. Compare the run inputs first.",
        "see": (
            "The check is green on the PR and red after the change lands on main.",
            "The log fails before the test starts.",
            "The main run has a value or permission the PR run did not have.",
        ),
        "causes": (
            "Stored repository settings are not given to runs from outside contributors.",
            "The main run uses a protected environment or a stricter permission set.",
            "A path filter or cache scope differs between the two events.",
            "The code on main has another change that the PR run did not test alone.",
        ),
        "steps": (
            "Compare the event, the permission block and the environment for both runs.",
            "Pass each needed value as a plain input for the job, not as a hidden setting.",
            "Use the same setup steps for both events.",
            "Re-run the job on main and compare the log with the PR run.",
        ),
        "proof": (
            "The same test command passes on both events.",
            "The logs show the same setup input and the same tool versions.",
        ),
        "related": ("write-permission-at-top-level", "missing-workflow-permissions"),
    },
    {
        "slug": "write-permission-at-top-level",
        "kind": "test",
        "symptom": "A check flags write access at the top level",
        "title": "Write access at the top level — VacuaInterval",
        "description": "Fix a check about write access at the top level of a GitHub Actions file. Set read-only access and grant write access only where a job needs it.",
        "eyebrow": "Fix: tests and checks",
        "heading": "A check flags write access at the top level",
        "lead": "One job needs to write and every job gets write access. Narrow it to that one job.",
        "see": (
            "A scan reports a top-level write permission finding.",
            "Every job in the file can change repository content.",
            "The file asks for more access than any one job uses.",
        ),
        "causes": (
            "A top-level permissions block grants write access to all jobs.",
            "A job writes a comment or release and the whole file was opened to make it work.",
            "The default repository setting is wider than the job needs.",
        ),
        "steps": (
            "Set permissions at the top of the file to contents: read.",
            "Add a job-level permissions block only on the job that must write.",
            "List only the one scope that job needs.",
            "Run the job and check that the write step still works.",
        ),
        "proof": (
            "The scan no longer reports write access at the top level.",
            "Read-only jobs still pass.",
            "The write job succeeds with the narrow scope.",
        ),
        "related": ("missing-workflow-permissions", "action-not-pinned-to-full-version"),
    },
    {
        "slug": "action-not-pinned-to-full-version",
        "kind": "test",
        "symptom": "A check flags an action that is not pinned to a full version",
        "title": "Action not pinned to a full version — VacuaInterval",
        "description": "Fix a GitHub Actions check about action versions. Pin each action to a full version ID and keep the version name in a short comment.",
        "eyebrow": "Fix: tests and checks",
        "heading": "A check flags an action that is not pinned to a full version",
        "lead": "A moving tag can change under you. Pin the action to one full version ID.",
        "see": (
            "A scan reports an action that uses a moving tag.",
            "The action line ends in a short version such as v4.",
            "A copied step was never pinned.",
        ),
        "causes": (
            "The action line uses a moving tag such as v4.",
            "An action uses a short version or a moving name.",
            "A copied snippet was never pinned.",
        ),
        "steps": (
            "Open the action's release page and copy its full version ID.",
            "Replace the tag after the @ sign with the full version ID in each use line.",
            "Add a short comment with the release name beside the line.",
            "Run one job to confirm the action downloads.",
        ),
        "proof": (
            "A scan finds no action with a moving tag.",
            "The job log shows the action at the version you chose.",
            "The job passes with the new pin.",
        ),
        "related": ("write-permission-at-top-level", "missing-workflow-permissions"),
    },
    {
        "slug": "missing-workflow-permissions",
        "kind": "test",
        "symptom": "A job fails after write access is removed",
        "title": "Job fails with a permissions error — VacuaInterval",
        "description": "Fix a GitHub Actions job that fails with a permissions error. Give the one job the scope it needs and keep the rest read-only.",
        "eyebrow": "Fix: tests and checks",
        "heading": "A job fails after write access is removed",
        "lead": "A read-only default is right. Give the write step only the scope it asks for.",
        "see": (
            "The job passes before a permission change and fails after it.",
            "The log names a permission or a refused write action.",
            "Other jobs in the same file still pass.",
        ),
        "causes": (
            "The job posts a comment, uploads a release or changes a label and has no write scope.",
            "A top-level read-only block was added and no job block replaced it.",
            "A run from an outside repository gets a read-only set by design and cannot write.",
        ),
        "steps": (
            "Read the error line and name the scope it asks for.",
            "Add a job-level permissions block with only that scope.",
            "Keep contents: read at the top of the file.",
            "Run the job and check the write step.",
        ),
        "proof": (
            "The job passes with the narrow scope.",
            "Other jobs still run with read-only access.",
            "The error line is gone from a fresh run.",
        ),
        "related": ("write-permission-at-top-level", "job-works-on-pr-but-fails-on-main"),
    },
    {
        "slug": "actions-billing-limit",
        "kind": "cost",
        "symptom": "Actions jobs stop starting at the billing limit",
        "title": "Actions jobs stop starting at the billing limit — VacuaInterval",
        "description": "Fix GitHub Actions jobs that stop starting at the billing limit. Find the limit, stop repeated work and set a clear cap.",
        "eyebrow": "Fix: cost",
        "heading": "Actions jobs stop starting at the billing limit",
        "lead": "When the limit is reached, paid jobs cannot start. Check usage before you raise the cap.",
        "see": (
            "New jobs stay queued or fail with a billing message.",
            "The account has a spending limit set and usage has reached it.",
            "One job runs many times and uses most of the minutes.",
        ),
        "causes": (
            "The account spending limit is reached, so paid jobs cannot start.",
            "Included minutes are used up and the account has no paid budget.",
            "A stuck or repeated job uses minutes every day.",
        ),
        "steps": (
            "Open the billing page and read the limit and the usage for the month.",
            "Find the jobs that run most often and stop any duplicate starts.",
            "Raise the limit or move the work to a runner you control.",
            "Start one job by hand and check that it starts.",
        ),
        "proof": (
            "The job list shows a new start, not a billing refusal.",
            "The monthly usage stays under the cap you chose.",
        ),
        "related": ("duplicate-workflow-runs", "flaky-timeout"),
    },
    {
        "slug": "duplicate-workflow-runs",
        "kind": "cost",
        "symptom": "One change starts the same job twice",
        "title": "One change starts the same job twice — VacuaInterval",
        "description": "Fix GitHub Actions jobs that run twice for one change. Tighten the triggers and add a concurrency group so the older run stops.",
        "eyebrow": "Fix: cost",
        "heading": "One change starts the same job twice",
        "lead": "Two starts for one change waste minutes and can race each other. Pick one trigger and add a concurrency group.",
        "see": (
            "The run list has two copies of the same job for one change.",
            "More minutes are used than the work needs.",
            "One run finishes and the other is still queued or running.",
        ),
        "causes": (
            "The file listens to two triggers for the same change.",
            "A second schedule or a manual start lands while the first run is active.",
            "No concurrency group exists, so each start gets its own run.",
        ),
        "steps": (
            "List the triggers in the on block and remove the overlap.",
            "Add a concurrency group named after the job and the change.",
            "Set cancel-in-progress: true for check jobs that can stop.",
            "Make one small change and count the new runs.",
        ),
        "proof": (
            "One change makes one run for each job.",
            "The run list shows the older run cancelled, not stuck.",
        ),
        "related": ("actions-billing-limit", "action-not-pinned-to-full-version"),
    },
    {
        "slug": "render-deploy-exits",
        "kind": "deploy",
        "symptom": "The deploy exits before the site answers",
        "title": "Deploy exits before the site answers — VacuaInterval",
        "description": "Fix a deploy that exits before the site answers. Check the start command, the port the app listens on and the required settings.",
        "eyebrow": "Fix: deploy",
        "heading": "The deploy exits before the site answers",
        "lead": "A deploy that exits at once is usually a start or setting problem, not a code problem.",
        "see": (
            "The deploy log ends with an exit line before the site opens.",
            "The service starts and stops in a loop.",
            "The health address never answers.",
        ),
        "causes": (
            "The start command exits at once because a required setting is missing.",
            "The app listens on a fixed port instead of the port the host gives it.",
            "The build step fails before the start command runs.",
        ),
        "steps": (
            "Open the deploy log and read the last plain error line.",
            "Run the start command with the same settings on your machine.",
            "Make the app listen on the host port and on all addresses.",
            "Set every required value in the host settings, then deploy again.",
        ),
        "proof": (
            "The deploy log has no exit line and the service stays up.",
            "The health address answers with a success status.",
            "The home page opens at the public address.",
        ),
        "related": ("deploy-health-check-fails", "flaky-timeout"),
    },
    {
        "slug": "deploy-health-check-fails",
        "kind": "deploy",
        "symptom": "The deploy stays up but the health check fails",
        "title": "Deploy health check fails while the app runs — VacuaInterval",
        "description": "Fix a deploy that stays up while the health check fails. Check the health path, the status code and the service the check depends on.",
        "eyebrow": "Fix: deploy",
        "heading": "The deploy stays up but the health check fails",
        "lead": "A failed health check keeps the old version live. Test the health path the same way the host does.",
        "see": (
            "The app answers on its public address, but the deploy is marked failed.",
            "The health path returns a missing page or an error status.",
            "The deploy log shows the health request failed, then the old version stays live.",
        ),
        "causes": (
            "The health path in the host settings does not match a route in the app.",
            "The health route returns an error when a service it calls is down.",
            "The app binds to local only and the host cannot reach it.",
        ),
        "steps": (
            "Open the health path in a browser or with a plain request.",
            "Match the path in the host settings to the app route.",
            "Keep the health answer small and return success when the app can serve pages.",
            "Deploy again and watch the first health request.",
        ),
        "proof": (
            "The health path answers with a success status and a short plain body.",
            "The deploy finishes and keeps the new version live.",
        ),
        "related": ("render-deploy-exits", "job-works-on-pr-but-fails-on-main"),
    },
    {
        "slug": "flaky-timeout",
        "kind": "timing",
        "symptom": "A job times out only some of the time",
        "title": "A job times out only some of the time — VacuaInterval",
        "description": "Fix a GitHub Actions job that times out now and then. Find the slow step, remove repeated work and set a limit that fits the job.",
        "eyebrow": "Fix: timing",
        "heading": "A job times out only some of the time",
        "lead": "A timeout that comes and goes is a slow step or a wait, not a random fault.",
        "see": (
            "The same job passes most runs and times out on some.",
            "The log stops in a download, install or test step.",
            "A re-run often passes with no code change.",
        ),
        "causes": (
            "A download or install step is slow on some runners.",
            "Two jobs share a lock and one waits until the timeout.",
            "The timeout limit is short for the real run time.",
            "A test waits for a network answer and never gets one.",
        ),
        "steps": (
            "Read the log of a failed run and find the last step that started.",
            "Split that step from the rest and time it alone.",
            "Cache only files that change on most runs, not the whole folder.",
            "Set timeout-minutes a little above the normal run time.",
        ),
        "proof": (
            "Repeated runs finish without a timeout.",
            "The slow step shows a steady time in the log.",
        ),
        "related": ("cache-restore-miss", "render-deploy-exits"),
    },
    {
        "slug": "cache-restore-miss",
        "kind": "timing",
        "symptom": "The cache misses on every run",
        "title": "The cache misses on every run — VacuaInterval",
        "description": "Fix a GitHub Actions cache that misses on every run. Check the folder path, the cache key and what changes between runs.",
        "eyebrow": "Fix: timing",
        "heading": "The cache misses on every run",
        "lead": "A cache that never restores adds time to every run. Check the path and the cache key first.",
        "see": (
            "Every run installs or builds from scratch.",
            "The log has a cache miss line on each run.",
            "A save step says the cache already exists or finds nothing to save.",
        ),
        "causes": (
            "The cache path does not match the folder the tool writes.",
            "The cache key contains a value that changes on every run.",
            "The cache step runs after the install step, so there is nothing to save.",
            "The lock file changes often and every new value starts a cold cache.",
        ),
        "steps": (
            "Check the folder the tool writes and list that same folder in the cache path.",
            "Build the cache key from the operating system and the lock file only.",
            "Restore the cache before the install step.",
            "Run once to save a cache, then run again and read the restore line.",
        ),
        "proof": (
            "The second run log says the cache was restored.",
            "The install step skips work it did the first time.",
        ),
        "related": ("flaky-timeout", "duplicate-workflow-runs"),
    },
)


def by_slug(slug: str):
    for record in PAGES:
        if record["slug"] == slug:
            return record
    return None


def page(slug: str):
    record = by_slug(slug)
    if record is None:
        return None
    value = dict(record)
    value["related_pages"] = tuple(by_slug(item) for item in record["related"])
    return value


def route(slug: str) -> str:
    return "/fix/" + slug


def grouped():
    result = []
    for kind, label in GROUPS:
        result.append(
            {
                "kind": kind,
                "label": label,
                "pages": tuple(record for record in PAGES if record["kind"] == kind),
            }
        )
    return tuple(result)

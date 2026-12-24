"""Four short guides for visitors who search for GitHub Actions problems.

Each guide has a title, a short intro, a few short sections and one
copyable example. The /guides routes render them.
"""

GUIDES = (
    {
        "slug": "scheduled-workflow-fails",
        "title": "Scheduled workflow fails at night - VacuaInterval",
        "description": "Why a GitHub Actions scheduled job fails or never starts, and the small fixes.",
        "eyebrow": "Guide: schedule",
        "heading": "A scheduled workflow fails at night",
        "lead": "A schedule can look right and still fail at night. Check the trigger, the default branch and the permissions first.",
        "sections": (
            {
                "heading": "The schedule only runs on the default branch",
                "body": "GitHub runs a schedule only from the default branch. A change on another branch does not start the job.",
            },
            {
                "heading": "Sixty days without activity switches it off",
                "body": "GitHub disables a schedule after sixty days with no repository activity. Make one small change and push to wake it.",
            },
            {
                "heading": "The cron syntax must be plain",
                "body": "Use five fields in UTC. A wrong field or a name like MON makes the line invalid.",
            },
            {
                "heading": "Missing permissions stop the job",
                "body": "A job that writes needs write access. A read-only token makes the step fail.",
            },
        ),
        "yaml": "on:\n  schedule:\n    - cron: '0 2 * * *'\npermissions:\n  contents: read",
    },
    {
        "slug": "unused-workflow-permissions",
        "title": "Unused workflow permissions - VacuaInterval",
        "description": "How to remove permissions a GitHub Actions job does not use.",
        "eyebrow": "Guide: permissions",
        "heading": "Unused permissions in a workflow",
        "lead": "A job that asks for more access than it uses is a risk. Cut the permissions down to what the steps need.",
        "sections": (
            {
                "heading": "Start from read-only",
                "body": "Set the top-level permission to read-only. Add write access only where a step needs it.",
            },
            {
                "heading": "Name the permission per job",
                "body": "Move permissions inside each job. A job that only reads code does not need write access.",
            },
            {
                "heading": "Check tokens on command lines",
                "body": "A token passed on a command line can be read by any process. Use the built-in token through the environment instead.",
            },
            {
                "heading": "Prove the smaller scope works",
                "body": "Run the job once after the change. A green run proves the smaller scope is enough.",
            },
        ),
        "yaml": "permissions:\n  contents: read\njobs:\n  build:\n    permissions:\n      contents: read\n    runs-on: ubuntu-latest",
    },
    {
        "slug": "workflow-concurrency",
        "title": "Workflow concurrency - VacuaInterval",
        "description": "How to stop two runs of the same job from clashing.",
        "eyebrow": "Guide: concurrency",
        "heading": "Workflow concurrency",
        "lead": "Two pushes can start the same job twice. A concurrency group makes the second run wait or cancel the first.",
        "sections": (
            {
                "heading": "Name the group on the ref",
                "body": "Key the group on the branch or tag so runs on different refs do not block each other.",
            },
            {
                "heading": "Cancel stale runs",
                "body": "Set cancel-in-progress to true for push and pull request jobs. Old runs stop when a new one starts.",
            },
            {
                "heading": "Keep scheduled runs separate",
                "body": "Give scheduled runs their own group. A push should not cancel a nightly run.",
            },
            {
                "heading": "Check the group name",
                "body": "A typo in the group name creates a new group and the clash returns.",
            },
        ),
        "yaml": "concurrency:\n  group: build-${{ github.ref }}\n  cancel-in-progress: true",
    },
    {
        "slug": "workflow-queued-billing",
        "title": "Workflow queued by billing - VacuaInterval",
        "description": "Why a GitHub Actions job on a private repository stays queued or is cancelled, and how billing holds differ from schedule or permission problems.",
        "eyebrow": "Guide: billing",
        "heading": "A workflow stays queued because of billing",
        "lead": "A job that never starts on a private repository often waits on billing. Check the account billing page before you change the workflow.",
        "sections": (
            {
                "heading": "Private repositories use included minutes",
                "body": "Private repositories draw on the included minutes in your account. After those minutes run out, the job uses paid minutes.",
            },
            {
                "heading": "A spending limit of zero stops the job",
                "body": "A spending limit set to zero stops jobs on private repositories. The job does not start until you raise the limit or add payment.",
            },
            {
                "heading": "Public repositories do not use those minutes",
                "body": "Public repositories do not use included or paid minutes. A job there runs without touching the account limit.",
            },
            {
                "heading": "A failed payment holds the job too",
                "body": "A job can also be held by a spending limit or a failed payment. Both show on the account billing page.",
            },
            {
                "heading": "How to tell a billing hold apart",
                "body": "A billing hold fails before the first step. A schedule or permission problem shows a different result, such as a skipped run or a permission error.",
            },
        ),
        "yaml": "name: nightly\non:\n  schedule:\n    - cron: '0 2 * * *'\njobs:\n  run:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hello",
    },
)


INDEX = {
    "title": "GitHub Actions guides — VacuaInterval",
    "description": "Short guides for GitHub Actions schedules, permissions and concurrency.",
    "eyebrow": "Guides",
    "heading": "GitHub Actions guides.",
    "lead": "Short guides for the problems you search for at night. Pick one and read it in a minute.",
}


def page(slug: str):
    for item in GUIDES:
        if item["slug"] == slug:
            return item
    return None


def slugs():
    return tuple(item["slug"] for item in GUIDES)

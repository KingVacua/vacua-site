"""Three short guide pages that bring search traffic to the site.

Each guide answers one real question about GitHub Actions. The words come from
the rule names the repo already carries. No price is named here.
"""

GUIDES = (
    {
        "slug": "scheduled-workflow-fails",
        "title": "Why a scheduled GitHub Actions run fails - VacuaInterval",
        "description": "Why a scheduled GitHub Actions workflow fails and how to find the cause.",
        "eyebrow": "Guide",
        "heading": "Why a scheduled run fails.",
        "answer": "A scheduled run fails when two jobs start on the same minute or when the schedule stops after long inactivity. Check the run log, the cron line and the branch that holds the file.",
        "sections": (
            {
                "heading": "What a schedule does",
                "body": "A schedule starts a job at fixed minutes using a cron line in the workflow file. The job runs on the default branch only.",
            },
            {
                "heading": "Schedule clash",
                "body": "Two workflows that start on the same minute share a runner and can fail together. Move one start minute so no two start together.",
            },
            {
                "heading": "Schedule keepalive",
                "body": "A scheduled job stops after sixty days with no commit to the default branch. Add a small commit or a keepalive step to keep it alive.",
            },
            {
                "heading": "How to find the cause",
                "body": "Open the failed run, read the first red step, then check the cron line and the branch that holds the file. Compare the start minute with other workflows.",
            },
            {
                "heading": "Smallest safe fix",
                "body": "Change one start minute or add one keepalive commit. Do not weaken the check that found the clash.",
            },
        ),
        "yaml": "on:\n  schedule:\n    - cron: \"7,22,37,52 * * * *\"\njobs:\n  run:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4",
    },
    {
        "slug": "unused-workflow-permissions",
        "title": "How to find unused workflow permissions - VacuaInterval",
        "description": "How to find permissions a workflow does not use, and the smallest safe fix.",
        "eyebrow": "Guide",
        "heading": "Unused permissions.",
        "answer": "A permissions block lists what a job may do. Remove a permission only when no step in that job uses it.",
        "sections": (
            {
                "heading": "What the block does",
                "body": "The permissions block sets the access a job gets. With no block, the job gets the repository default, which is often too wide.",
            },
            {
                "heading": "Find unused ones",
                "body": "Read each step and note which access it needs. A permission with no matching step is unused.",
            },
            {
                "heading": "Smallest safe fix",
                "body": "Delete the unused line and keep the rest. Set the top level to read-only, then add write only where a step needs it.",
            },
            {
                "heading": "Permissions block rule",
                "body": "A workflow with no permissions block gets the repository default access scope. Add an explicit block so the scope is known.",
            },
            {
                "heading": "How to prove it",
                "body": "Run the job again and check the access error log. If a step fails on access, add that permission back.",
            },
        ),
        "yaml": "permissions:\n  contents: read\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4",
    },
    {
        "slug": "workflow-concurrency",
        "title": "What concurrency and cancel-in-progress do - VacuaInterval",
        "description": "What cancel-in-progress and concurrency do, and when they cancel a run by mistake.",
        "eyebrow": "Guide",
        "heading": "Concurrency and cancel-in-progress.",
        "answer": "A concurrency group names runs that must not overlap. Cancel-in-progress stops an older run when a new one starts.",
        "sections": (
            {
                "heading": "What concurrency does",
                "body": "Concurrency groups runs by a shared key. Only one run in the group runs at a time.",
            },
            {
                "heading": "What cancel-in-progress does",
                "body": "When a new run starts, the old run in the same group stops. This saves runner time but can drop a release.",
            },
            {
                "heading": "When it cancels by mistake",
                "body": "A group key that is too broad cancels unrelated runs. A group key that includes the branch cancels across branches.",
            },
            {
                "heading": "Concurrency rule",
                "body": "Two pushes can run the same automation at the same time. A group stops that overlap.",
            },
            {
                "heading": "Smallest safe fix",
                "body": "Make the group key match the real overlap, such as the workflow and the branch. Turn cancel-in-progress off for releases.",
            },
        ),
        "yaml": "concurrency:\n  group: ${{ github.workflow }}-${{ github.ref }}\n  cancel-in-progress: true",
    },
)


def page(slug):
    for item in GUIDES:
        if item["slug"] == slug:
            return item
    return None

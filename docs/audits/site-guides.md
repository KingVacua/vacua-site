# Site guides

Three short guide pages live under `/guides/`. Each gives a two-sentence answer
at the top, 4 to 6 short sections in plain words, one copyable workflow YAML
snippet, and one closing line that links to `/checks` and to `/fix`. No image,
no JavaScript and no new dependency were added. No price is named.

## Pages

- `/guides/scheduled-workflow-fails` — Why a scheduled GitHub Actions run fails,
  from the Schedule clash and Schedule keepalive rules. It covers what a
  schedule does, a clash of start minutes, the sixty-day keepalive stop, how to
  find the cause and the smallest safe fix.
- `/guides/unused-workflow-permissions` — How to find permissions a workflow does
  not use, from the Permissions block rule. It covers what the block does, how
  to find unused permissions, the smallest safe fix, and how to prove it.
- `/guides/workflow-concurrency` — What `concurrency` and `cancel-in-progress`
  do, from the Concurrency rule. It covers grouping, cancelling an older run,
  cancelling by mistake and the smallest safe fix.

## Links

- `/checks` has a Guides section that links to all three guides.
- The footer has one Guides link to the Guides section on `/checks`.
- Each guide links to `/checks` and to `/fix`.
- The routes are registered in `scripts/link_check.py` and
  `scripts/access_check.py`.

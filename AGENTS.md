# AGENTS.md - KingVacua/vacua-site

## Process rules

- Follow `docs/METHOD.md`: define the promise, assign one owner, set limits,
  make the smallest change, prove it and close the loop.
- Start from `docs/FOUNDATION.md` and `app/foundation.py`: change the one shared
  source for a layer, and keep the layer map and its check true.
- Work on a branch; never commit to `main`.
- Open a pull request; merge only when every job passed (green). Never merge red.
- Never weaken, skip or remove a check, a rule, a guard or a required job.
- Keep public pages listed in the page lists, route table, checks and tests.
- Keep public words in `app/content.py` and use `docs/CONTENT.md` to find them.
  Change a shared block once; do not copy a price, link or action into pages.
- Keep secrets out of logs, answers, commits and chat. Never write a setting value.
- Keep cash and game currency separate: follow `docs/WORLD.md`. Cash must never become game currency, game currency must never become cash, and areas unlock through play, not payment.
- Update `docs/OPERATIONS.md` when a site job or setting changes.
- Reassign or retire a temporary tool or branch when its job is done.

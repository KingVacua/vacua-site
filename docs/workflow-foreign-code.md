# Workflow foreign code check

`scripts/workflow_foreign_code_check.py` scans every file in `.github/workflows`.
It fails on five patterns that let a workflow run or store code it did not write.

## Rules

1. Untrusted trigger.
   - Pattern: `pull_request_target`, `workflow_run`, or `issue_comment` in a workflow.
   - Why: these triggers can run code from a pull request or a comment, often with secrets present.
   - Correct pattern: use `pull_request` or `push`, check out the trusted base ref, and keep secrets out of the job.

2. Unpinned action.
   - Pattern: `uses: owner/repo@tag` or `uses: owner/repo@branch`.
   - Why: a tag or branch can move and pull in different code later.
   - Correct pattern: `uses: owner/repo@<40-character commit sha>  # v1.2.3`.

3. Inline expression in a `run:` block.
   - Pattern: `${{ ... }}` written directly inside `run:`.
   - Why: GitHub evaluates the expression before the shell runs, so untrusted text becomes shell code.
   - Correct pattern: set the value in `env:` and use `"$VAR"` in the shell.

4. Downloaded script execution.
   - Pattern: `curl ... | bash`, `wget ... | sh`, or a package install from a floating branch.
   - Why: the workflow runs code from the network without review.
   - Correct pattern: download to a file, verify a checksum, then run the local file. Pin package versions and commits.

5. Network file commit.
   - Pattern: a workflow that downloads a file and then runs `git add`, `git commit`, or `git push`.
   - Why: unreviewed network content becomes a repository commit.
   - Correct pattern: open a pull request and review the diff before merge.

## Allowed exceptions

A line may be exempt only with a same-line comment that names the reason:

`# foreign-code-allow: reason`

The scanner still reports every other unmarked line. There is no file-wide skip list.
PY
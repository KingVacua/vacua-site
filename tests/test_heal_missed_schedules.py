"""Self-break tests for the vacua-site missed-run healer copy."""

import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "self-check" / "heal_missed_schedules.py"
REPO = "KingVacua/vacua-site"
NOW = dt.datetime(2026, 12, 20, 17, 0, tzinfo=dt.timezone.utc)
CRON = "8,23,38,53 * * * *"


def load_healer():
    spec = importlib.util.spec_from_file_location("vacua_site_heal", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


heal = load_healer()


class FakeClient:
    def __init__(self, runs_by_file=None, issues=None, jobs_by_run=None, annotations_by_job=None):
        self.runs_by_file = runs_by_file or {}
        self.issues = list(issues or [])
        self.jobs_by_run = jobs_by_run or {}
        self.annotations_by_job = annotations_by_job or {}
        self.dispatches = []
        self.issue_posts = []
        self.comments = []
        self.patches = []
        self._next = 500

    def get(self, path):
        if "/issues?" in path:
            return [dict(item) for item in self.issues if "pull_request" not in item]
        decoded = urllib.parse.unquote(path)
        if "/actions/runs/" in decoded and "/jobs" in decoded:
            run_id = decoded.split("/actions/runs/", 1)[1].split("/jobs", 1)[0]
            return {"jobs": list(self.jobs_by_run.get(run_id, []))}
        if "/check-runs/" in decoded and "/annotations" in decoded:
            job_id = decoded.split("/check-runs/", 1)[1].split("/annotations", 1)[0]
            return list(self.annotations_by_job.get(job_id, []))
        for filename, runs in self.runs_by_file.items():
            if "/actions/workflows/%s/runs" % filename in decoded:
                return {"workflow_runs": runs}
        return {"workflow_runs": []}

    def post(self, path, data=None):
        if path.endswith("/dispatches"):
            self.dispatches.append((path, data))
            return {}
        if path.endswith("/comments"):
            self.comments.append((path, data))
            return {"id": len(self.comments), "body": data.get("body")}
        if "/issues" in path:
            self.issue_posts.append((path, data))
            issue = {
                "number": self._next,
                "title": data.get("title"),
                "body": data.get("body"),
                "state": "open",
            }
            self._next += 1
            self.issues.append(issue)
            return issue
        raise AssertionError("unexpected POST path: %s" % path)

    def patch(self, path, data=None):
        self.patches.append((path, data))
        number = int(path.rsplit("/", 1)[-1])
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(data)
                return issue
        raise AssertionError("no issue #%s to update" % number)


def completed_run(minutes_ago, conclusion="success", run_id=7):
    stamp = (NOW - dt.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [
        {
            "id": run_id,
            "status": "completed",
            "conclusion": conclusion,
            "created_at": stamp,
            "updated_at": stamp,
        }
    ]


def active_run(status, minutes_ago=40, run_id=8):
    stamp = (NOW - dt.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [
        {
            "id": run_id,
            "status": status,
            "conclusion": None,
            "created_at": stamp,
            "updated_at": stamp,
        }
    ]


class VacuaSiteHealerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.state = os.path.join(self.root, "status", "heal.json")
        folder = os.path.join(self.root, ".github", "workflows")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "audit-poll.yml"), "w", encoding="utf-8") as handle:
            handle.write(
                "name: audit poll\n"
                "on:\n"
                "  schedule:\n"
                "    - cron: '%s'\n"
                "  workflow_dispatch:\n"
                "jobs:\n"
                "  a:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: echo ok\n" % CRON
            )

    def args(self):
        return heal.argparse.Namespace(
            repo=REPO,
            root=self.root,
            state=self.state,
            dry_run=False,
            own_repo=True,
            cooldown_minutes=60,
            self_workflow=".github/workflows/heal-schedules.yml",
            self_name="heal missed schedules",
            event="workflow_dispatch",
        )

    def run_heal(self, client):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}, clear=False):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = heal.run(self.args(), now=NOW, client=client)
        return code, out.getvalue(), err.getvalue()

    def test_queued_or_running_workflow_is_not_dispatched(self):
        for status in ("queued", "in_progress", "waiting", "pending", "requested"):
            with self.subTest(status=status):
                client = FakeClient({"audit-poll.yml": active_run(status)})
                code, out, err = self.run_heal(client)
                self.assertEqual(code, 0, err)
                self.assertEqual(client.dispatches, [])
                self.assertEqual(client.issue_posts, [])
                self.assertIn("queued or in progress" if status in ("queued", "in_progress") else status, out)
        runs = completed_run(minutes_ago=40) + active_run("queued", minutes_ago=50, run_id=9)
        client = FakeClient({"audit-poll.yml": runs})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertIn("dispatched 0; skipped 1", out)

    def test_skipped_or_billing_blocked_run_is_not_counted_as_missed(self):
        cases = (
            ("skipped", completed_run(minutes_ago=400, conclusion="skipped"), {}, {}),
            (
                "billing",
                completed_run(minutes_ago=400, conclusion="failure", run_id=77),
                {"77": [{"id": 99, "steps": []}]},
                {
                    "99": [
                        {
                            "message": "The job was not started because recent account "
                            "payments have failed or your spending limit needs to be increased."
                        }
                    ]
                },
            ),
        )
        for label, runs, jobs, annotations in cases:
            with self.subTest(label=label):
                client = FakeClient(
                    {"audit-poll.yml": runs},
                    jobs_by_run=jobs,
                    annotations_by_job=annotations,
                )
                code, out, err = self.run_heal(client)
                self.assertEqual(code, 0, err)
                self.assertEqual(client.dispatches, [])
                self.assertEqual(client.issue_posts, [])
                self.assertIn("last run was skipped by the runner quota or billing", out)
                self.assertIn("not counted as a missed schedule", out)
                self.assertFalse(os.path.exists(self.state))

    def test_new_workflow_with_no_run_history_is_left_alone(self):
        client = FakeClient({"audit-poll.yml": []})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.issue_posts, [])
        self.assertIn("no completed run on main yet; new workflows are left alone", out)
        self.assertIn("dispatched 0; skipped 1", out)

    def test_dispatch_403_and_422_print_one_line_and_do_not_duplicate_issue(self):
        class Response:
            def __init__(self, data):
                self.data = data

            def read(self):
                return self.data

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        existing = {
            "number": 12,
            "title": "Missed schedule healing",
            "body": "<!-- schedule-heal-summary -->\nold\n",
            "state": "open",
        }
        for status in (403, 422):
            with self.subTest(status=status):
                requests = []
                real = heal.Client("token")

                def fake_urlopen(request, timeout=30):
                    url = getattr(request, "full_url", request)
                    method = getattr(request, "get_method", lambda: "GET")()
                    requests.append((method, url))
                    if method == "GET" and "/actions/workflows/" in url:
                        return Response(
                            b'{"workflow_runs": '
                            + json.dumps(completed_run(minutes_ago=40)).encode()
                            + b"}"
                        )
                    if method == "GET" and "/issues?" in url:
                        return Response(json.dumps([existing]).encode())
                    if method == "GET" and "/jobs" in url:
                        return Response(b'{"jobs": []}')
                    if method == "POST" and url.endswith("/dispatches"):
                        raise urllib.error.HTTPError(
                            url, status, "Forbidden" if status == 403 else "Unprocessable", {}, None
                        )
                    raise AssertionError("unexpected request %s %s" % (method, url))

                out = io.StringIO()
                err = io.StringIO()
                with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}, clear=False):
                    with mock.patch("urllib.request.urlopen", fake_urlopen):
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            code = heal.run(self.args(), now=NOW, client=real)
                lines = [line for line in out.getvalue().splitlines() if "dispatch failed" in line]
                self.assertEqual(code, 0, err.getvalue())
                self.assertEqual(err.getvalue(), "")
                self.assertEqual(len(lines), 1, out.getvalue())
                self.assertIn("dispatch failed for audit-poll.yml", lines[0])
                self.assertIn("HTTP %d" % status, lines[0])
                self.assertFalse(any(method == "PATCH" for method, _url in requests))
                self.assertFalse(any(url.endswith("/comments") for _m, url in requests))
                self.assertFalse(any(method == "POST" and "/issues" in url for method, url in requests))
                self.assertFalse(os.path.exists(self.state))

    def test_issue_updated_in_place_with_comment_only_when_facts_change(self):
        healed = [
            {
                "file": "audit-poll.yml",
                "name": "audit poll",
                "age_minutes": 40,
                "gap_minutes": 15,
            }
        ]
        body = heal.render_summary(REPO, healed, NOW, checked=1, skipped=0)
        existing = {
            "number": 12,
            "title": "Missed schedule healing",
            "body": body,
            "state": "open",
        }
        client = FakeClient({"audit-poll.yml": completed_run(minutes_ago=40)}, issues=[existing])
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.dispatches), 1)
        self.assertEqual(client.issue_posts, [])
        self.assertEqual(client.patches, [])
        self.assertEqual(client.comments, [])
        self.assertIn("summary issue unchanged", out)
        self.assertEqual(len(client.issues), 1)

        if os.path.exists(self.state):
            os.remove(self.state)
        old = dict(existing, body="<!-- schedule-heal-summary -->\nold\n", state="closed")
        client = FakeClient({"audit-poll.yml": completed_run(minutes_ago=40)}, issues=[old])
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.issue_posts, [])
        self.assertEqual(len(client.issues), 1)
        self.assertEqual(len(client.patches), 1)
        self.assertEqual(client.patches[0][0], "/repos/%s/issues/12" % REPO)
        self.assertEqual(client.patches[0][1].get("state"), "open")
        self.assertEqual(len(client.comments), 1)
        self.assertIn("Schedule healing facts changed", client.comments[0][1]["body"])


if __name__ == "__main__":
    unittest.main()

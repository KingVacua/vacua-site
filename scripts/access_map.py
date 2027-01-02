#!/usr/bin/env python3
"""Print every app route with an explicit access tag.

Each route is tagged as one of: public, member, owner, machine. A route
with no tag is a failure (default deny), so a new route cannot ship
without a decision about who may reach it.

Usage:
    python scripts/access_map.py            # check every route is tagged
    python scripts/access_map.py --list     # print every route and its tag
    python scripts/access_map.py --check    # same as the default
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

VALID_TAGS = frozenset({"public", "member", "owner", "machine"})

# Explicit tag for every real app route. Keyed by (METHOD, path). A route
# that is missing here has no tag and fails the check (default deny).
ROUTE_TAGS = {
    ("GET", "/"): "public",
    ("GET", "/universe"): "public",
    ("GET", "/novel"): "public",
    ("GET", "/game"): "public",
    ("GET", "/services"): "public",
    ("GET", "/report"): "public",
    ("GET", "/pack"): "public",
    ("GET", "/checks"): "public",
    ("GET", "/checks/github-actions-failures"): "public",
    ("GET", "/services/sample"): "public",
    ("GET", "/sample-report"): "public",
    ("GET", "/sample-work"): "public",
    ("GET", "/faq"): "public",
    ("GET", "/limits"): "public",
    ("GET", "/privacy"): "public",
    ("GET", "/terms"): "public",
    ("GET", "/security"): "public",
    ("GET", "/contact"): "public",
    ("GET", "/fix"): "public",
    ("GET", "/fixes"): "public",
    ("GET", "/fixes/{slug}"): "public",
    ("GET", "/music"): "public",
    ("GET", "/fix-log"): "public",
    ("GET", "/sponsor"): "public",
    ("GET", "/pricing"): "public",
    ("GET", "/fix/scheduled-workflow-never-runs"): "public",
    ("GET", "/fix/scheduled-workflow-runs-at-wrong-time"): "public",
    ("GET", "/fix/job-works-on-pr-but-fails-on-main"): "public",
    ("GET", "/fix/write-permission-at-top-level"): "public",
    ("GET", "/fix/action-not-pinned-to-full-version"): "public",
    ("GET", "/fix/missing-workflow-permissions"): "public",
    ("GET", "/fix/actions-billing-limit"): "public",
    ("GET", "/fix/duplicate-workflow-runs"): "public",
    ("GET", "/fix/render-deploy-exits"): "public",
    ("GET", "/fix/deploy-health-check-fails"): "public",
    ("GET", "/fix/flaky-timeout"): "public",
    ("GET", "/fix/cache-restore-miss"): "public",
    ("GET", "/fix/push-to-protected-main"): "public",
    ("GET", "/fix/concurrency-cancel"): "public",
    ("GET", "/fix/missing-permission"): "public",
    ("GET", "/fix/pinned-tool-too-new"): "public",
    ("GET", "/fix/flaky-network-step"): "public",
    ("GET", "/fix/cve-strict-audit"): "public",
    ("GET", "/fix/dead-model-id"): "public",
    ("GET", "/fix/empty-table-regression"): "public",
    ("GET", "/fix/one-timeout-in-a-large-suite"): "public",
    ("GET", "/fix/leftover-node-warning"): "public",
    ("GET", "/fixes/push-to-protected-main"): "public",
    ("GET", "/fixes/concurrency-cancel"): "public",
    ("GET", "/fixes/missing-permission"): "public",
    ("GET", "/fixes/pinned-tool-too-new"): "public",
    ("GET", "/fixes/flaky-network-step"): "public",
    ("GET", "/fixes/cve-strict-audit"): "public",
    ("GET", "/fixes/dead-model-id"): "public",
    ("GET", "/fixes/empty-table-regression"): "public",
    ("GET", "/fixes/one-timeout-in-a-large-suite"): "public",
    ("GET", "/fixes/leftover-node-warning"): "public",
    ("GET", "/guides"): "public",
    ("GET", "/guides/scheduled-workflow-fails"): "public",
    ("GET", "/guides/unused-workflow-permissions"): "public",
    ("GET", "/guides/workflow-concurrency"): "public",
    ("GET", "/guides/workflow-queued-billing"): "public",
    ("GET", "/healthz"): "public",
    ("GET", "/robots.txt"): "public",
    ("GET", "/ads.txt"): "public",
    ("GET", "/sitemap.xml"): "public",
    ("GET", "/structured-data.json"): "public",
    ("GET", "/llms.txt"): "public",
    ("GET", "/feed.xml"): "public",
    ("GET", "/.well-known/security.txt"): "public",
    ("GET", "/game/play"): "public",
    ("GET", "/game/play/"): "public",
    ("GET", "/game/play/{asset_path:path}"): "public",
    ("GET", "/confirm"): "public",
    ("GET", "/leave"): "public",
    ("GET", "/static"): "public",
    ("POST", "/join"): "public",
    ("POST", "/services/request"): "public",
    ("POST", "/fix-log"): "public",
    ("GET", "/read"): "public",
    ("GET", "/productions"): "public",
    ("GET", "/productions/submit"): "public",
    ("POST", "/read"): "public",
    ("POST", "/productions/submit"): "public",
    ("POST", "/csp-report"): "public",
    ("POST", "/resend/webhook"): "public",
    ("POST", "/webhooks/resend"): "public",
    ("POST", "/webhook/resend"): "public",
    ("POST", "/resend-webhook"): "public",
    ("GET", "/owner/address-guard"): "owner",
    ("POST", "/owner/address-guard"): "owner",
    ("GET", "/owner"): "owner",
    ("POST", "/owner"): "owner",
    ("GET", "/owner/export"): "owner",
    ("GET", "/owner/job-tokens"): "owner",
    ("GET", "/owner/tokens"): "owner",
    ("POST", "/owner/job-tokens"): "owner",
    ("POST", "/owner/tokens"): "owner",
    ("POST", "/owner/job-tokens/{token_id}/revoke"): "owner",
    ("POST", "/owner/tokens/{token_id}/revoke"): "owner",
    ("GET", "/owner/metrics"): "owner",
    ("GET", "/owner/requests/{request_id}/handled"): "owner",
    ("HEAD", "/owner/requests/{request_id}/handled"): "owner",
    ("POST", "/owner/requests/{request_id}/handled"): "owner",
    ("GET", "/owner/requests/{request_id}/note"): "owner",
    ("HEAD", "/owner/requests/{request_id}/note"): "owner",
    ("POST", "/owner/requests/{request_id}/note"): "owner",
    ("GET", "/owner/requests/{request_id}/start-audit"): "owner",
    ("HEAD", "/owner/requests/{request_id}/start-audit"): "owner",
    ("POST", "/owner/requests/{request_id}/start-audit"): "owner",
    ("POST", "/owner/bot/run"): "owner",
    ("GET", "/job"): "machine",
    ("GET", "/job-check"): "machine",
    ("GET", "/jobs"): "machine",
    ("GET", "/api/job"): "machine",
    ("GET", "/api/jobs"): "machine",
    ("GET", "/status"): "member",
    ("GET", "/status/"): "member",
    ("GET", "/status/{key:path}"): "member",
    ("GET", "/invoice/{number:path}"): "member",
}

# Alias used by callers that expect a shorter name.
TAGS = ROUTE_TAGS


class RouteSpec:
    def __init__(self, method: str, path: str, tag):
        self.method = method
        self.path = path
        self.tag = tag
        # Compatibility aliases.
        self.access = tag
        self.scope = tag

    @property
    def is_public(self) -> bool:
        return self.tag == "public"

    def line(self) -> str:
        state = "TAGGED" if self.tag in VALID_TAGS else "UNTAGGED"
        return "%-9s %-7s %-6s %s" % (state, self.tag, self.method, self.path)


def classify_route(method: str, path: str):
    """Return the explicit tag for a route, or None when it has no tag."""
    return ROUTE_TAGS.get((str(method).upper(), str(path)))


def real_route_keys(app_main) -> list[tuple[str, str]]:
    keys: list[tuple[str, str]] = []
    for route in app_main.app.routes:
        path = getattr(route, "path", "")
        if not path:
            continue
        methods = getattr(route, "methods", None)
        if methods:
            for method in sorted(methods):
                if method.upper() in ("HEAD", "OPTIONS"):
                    continue
                key = (method.upper(), path)
                if key not in keys:
                    keys.append(key)
        else:
            key = ("GET", path)
            if key not in keys:
                keys.append(key)
    return keys


def route_inventory(app_main) -> list[RouteSpec]:
    return [
        RouteSpec(method, path, classify_route(method, path))
        for method, path in real_route_keys(app_main)
    ]


def _load_app():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app import main as app_main

    return app_main


def _ensure_env():
    defaults = {
        "DATABASE_URL": "sqlite:///:memory:",
        "VACUA_SECRET_KEY": "access-map-test-key-0123456789abcdef",
        "VACUA_EMAIL_SENDER": "check@example.com",
        "RESEND_API_KEY": "re_access_map_test",
    }
    for key, value in defaults.items():
        os.environ.setdefault(key, value)


def run(out=print) -> int:
    _ensure_env()
    app_main = _load_app()
    inventory = route_inventory(app_main)
    findings: list[str] = []
    for spec in inventory:
        if spec.tag not in VALID_TAGS:
            findings.append(
                "FAIL Access map: %s %s has no tag (default deny)"
                % (spec.method, spec.path)
            )
    for finding in findings:
        out(finding)
    if findings:
        out(
            "FAIL Access map: %d route(s) untagged out of %d."
            % (len(findings), len(inventory))
        )
        return 1
    out(
        "PASS Access map: %d routes tagged (public, member, owner, machine)."
        % len(inventory)
    )
    return 0


def list_routes(out=print) -> int:
    _ensure_env()
    app_main = _load_app()
    for line in sorted(spec.line() for spec in route_inventory(app_main)):
        out(line)
    return 0


def main(argv=None, out=print) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["--list"],):
        return list_routes(out=out)
    if args in (["--check"], []):
        return run(out=out)
    out("Error: usage: python scripts/access_map.py [--list|--check]")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

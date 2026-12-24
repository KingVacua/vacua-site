#!/usr/bin/env python3
"""Check content and public words before launch.

Fail on a marked TODO line, an empty or missing content key, a page with no
title or description, or a banned public word. Use --allow-marked while the
marked launch lines are still open; marked lines print as OPEN and do not fail.
"""
from __future__ import annotations

import argparse
import ast
import io
import re
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT_PATH = ROOT / "app" / "content.py"
SCRIPTS_DIR = ROOT / "scripts"

for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from jinja2 import UndefinedError

import launch_files
import public_words_check
import render_config_check
from app import content as content_module
from app.security import parse_trusted_proxy, trusted_proxy_value


def _content_entries(source_text: str) -> list[tuple[int, int, tuple[str, ...]]]:
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return []
    root = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "CONTENT":
                    root = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "CONTENT"
        ):
            root = node.value
    if root is None:
        return []

    entries: list[tuple[int, int, tuple[str, ...]]] = []

    def walk(node, path: tuple[str, ...]) -> None:
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    child = path + (key.value,)
                    start = key.lineno
                    end = getattr(value, "end_lineno", None) or value.lineno
                    entries.append((start, end, child))
                    walk(value, child)
        elif isinstance(node, (ast.List, ast.Tuple)):
            for index, item in enumerate(node.elts):
                child = path + (str(index),)
                start = getattr(item, "lineno", 1)
                end = getattr(item, "end_lineno", None) or start
                entries.append((start, end, child))
                walk(item, child)

    walk(root, ())
    return entries


def _path_at_line(
    entries: list[tuple[int, int, tuple[str, ...]]], line_no: int, inline: bool
) -> tuple[str, ...]:
    if inline:
        inside = [item for item in entries if item[0] <= line_no <= item[1]]
        if inside:
            return max(inside, key=lambda item: len(item[2]))[2]
    after = [item for item in entries if item[0] > line_no]
    if after:
        nearest = min(item[0] for item in after)
        return max(
            [item for item in after if item[0] == nearest],
            key=lambda item: len(item[2]),
        )[2]
    inside = [item for item in entries if item[0] <= line_no <= item[1]]
    if inside:
        return max(inside, key=lambda item: len(item[2]))[2]
    return ()


def marked_keys(source_text: str) -> list[tuple[str, str]]:
    entries = _content_entries(source_text)
    lines = source_text.splitlines()
    found: list[tuple[str, str]] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source_text).readline)
        for token in tokens:
            if token.type != tokenize.COMMENT or "TODO" not in token.string:
                continue
            line_no = token.start[0]
            raw = lines[line_no - 1] if line_no <= len(lines) else ""
            inline = bool(raw[: token.start[1]].strip())
            path = _path_at_line(entries, line_no, inline)
            if path:
                page = path[0]
                key = ".".join(path[1:]) if len(path) > 1 else path[0]
            else:
                page, key = "content", "source"
            if (page, key) not in found:
                found.append((page, key))
    except tokenize.TokenError:
        pass
    return found


def empty_keys(content: dict) -> list[tuple[str, str, str]]:
    findings: list[tuple[str, str, str]] = []

    def walk(node, page: str, path: list[str]) -> None:
        if isinstance(node, dict):
            if not node:
                findings.append((page, ".".join(path) or page, "empty content key"))
            for key, value in node.items():
                walk(value, page, path + [str(key)])
        elif isinstance(node, (list, tuple)):
            if not node:
                findings.append((page, ".".join(path) or page, "empty content key"))
            for index, value in enumerate(node):
                walk(value, page, path + [str(index)])
        elif isinstance(node, str):
            if not node.strip():
                findings.append(
                    (page, ".".join(path) or page, "empty content key")
                )
        elif node is None:
            findings.append((page, ".".join(path) or page, "empty content key"))

    if isinstance(content, dict):
        for page, group in content.items():
            walk(group, str(page), [])
    else:
        findings.append(("content", "CONTENT", "empty content key"))
    return findings


def _undefined_key(error: Exception) -> str:
    text = str(error)
    match = re.search(r"has no attribute '([^']+)'", text)
    if not match:
        match = re.search(r"'([^']+)' is undefined", text)
    return match.group(1) if match else "content"


def rendered_pages(content: dict) -> tuple[list[tuple[str, str, str]], list]:
    findings: list[tuple[str, str, str]] = []
    rendered: list[tuple[str, str, str]] = []
    env = public_words_check.template_env(strict=True)
    for label, page_name, template_name, context in public_words_check.public_page_specs():
        render_context = dict(context)
        render_context["content"] = content
        try:
            html = env.get_template(template_name).render(**render_context)
        except UndefinedError as error:
            findings.append((page_name, _undefined_key(error), "missing content key"))
            continue
        except Exception as error:
            findings.append(
                (page_name, template_name, "page did not render: %s" % error)
            )
            continue
        title_match = re.search(r"<title>(.*?)</title>", html, re.S)
        if not title_match or not title_match.group(1).strip():
            findings.append((page_name, "title", "page has no title"))
        desc_match = re.search(
            r'<meta name="description" content="([^"]*)">', html, re.S
        )
        if not desc_match or not desc_match.group(1).strip():
            findings.append((page_name, "description", "page has no description"))
        rendered.append((label, page_name, html))
    return findings, rendered


def _key_with_word(content: dict, page_name: str, word: str) -> str:
    group = content.get(page_name) if isinstance(content, dict) else None
    queue = [(group, [])]
    while queue:
        node, path = queue.pop(0)
        if isinstance(node, str):
            if word in public_words_check.find_banned_words(node):
                return ".".join(path) if path else page_name
        elif isinstance(node, dict):
            for key, value in node.items():
                queue.append((value, path + [str(key)]))
        elif isinstance(node, (list, tuple)):
            for index, value in enumerate(node):
                queue.append((value, path + [str(index)]))
    return "page output"


def _key_with_direction(content: dict, page_name: str) -> str:
    group = content.get(page_name) if isinstance(content, dict) else None
    queue = [(group, [])]
    pattern = re.compile(r"\b(?:below|above)\b", re.I)
    while queue:
        node, path = queue.pop(0)
        if isinstance(node, str):
            if pattern.search(node):
                return ".".join(path) if path else page_name
        elif isinstance(node, dict):
            for key, value in node.items():
                queue.append((value, path + [str(key)]))
        elif isinstance(node, (list, tuple)):
            for index, value in enumerate(node):
                queue.append((value, path + [str(index)]))
    return "page output"


def direction_findings(
    content: dict, rendered: list[tuple[str, str, str]]
) -> list[tuple[str, str, str]]:
    findings: list[tuple[str, str, str]] = []
    for _label, page_name, html in rendered:
        problems = public_words_check.find_direction_problems(html)
        if not problems:
            continue
        key = _key_with_direction(content, page_name)
        for problem in problems:
            finding = (page_name, key, problem)
            if finding not in findings:
                findings.append(finding)
    return findings


def banned_findings(
    content: dict,
    rendered: list[tuple[str, str, str]],
    allow_entries=None,
) -> list[tuple[str, str, str]]:
    findings: list[tuple[str, str, str]] = []
    for label, page_name, html in rendered:
        for word in public_words_check.find_banned_words(
            html, allow_entries, label
        ):
            key = _key_with_word(content, page_name, word)
            finding = (page_name, key, "banned word: %s" % word)
            if finding not in findings:
                findings.append(finding)
    for label, line in public_words_check.response_text_states(content):
        for word in public_words_check.find_banned_words(
            line, allow_entries, label
        ):
            key = _key_with_word(content, "services", word)
            finding = ("services", key, "banned word: %s" % word)
            if finding not in findings:
                findings.append(finding)
    return findings


def _unique(items: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    unique = []
    for item in items:
        if item not in unique:
            unique.append(item)
    return unique


def collect_problems(
    content: dict,
    source_text: str,
    allow_entries=None,
) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]], list]:
    marked = [
        (page, key, "marked line still present")
        for page, key in marked_keys(source_text)
    ]
    failures: list[tuple[str, str, str]] = []
    failures.extend(empty_keys(content))
    render_findings, rendered = rendered_pages(content)
    failures.extend(render_findings)
    failures.extend(banned_findings(content, rendered, allow_entries))
    failures.extend(direction_findings(content, rendered))
    return _unique(failures), _unique(marked), rendered


def trusted_proxy_failure(value: str | None = None) -> bool:
    """Return True when the trusted proxy setting cannot be read."""
    raw = trusted_proxy_value() if value is None else value
    try:
        parse_trusted_proxy(raw)
    except ValueError:
        return True
    return False


def run(
    content: dict | None = None,
    source_text: str | None = None,
    out=print,
    allow_marked: bool = False,
    trusted_proxy: str | None = None,
) -> int:
    if content is None:
        content = content_module.CONTENT
    if source_text is None:
        try:
            source_text = launch_files.read_config(CONTENT_PATH, "app/content.py")
        except launch_files.ConfigFileError as error:
            out("Error: %s" % error)
            return 1
    else:
        if not isinstance(source_text, str) or not source_text.strip():
            out("Error: app/content.py: file is empty")
            return 1
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        out("Error: app/content.py: could not be parsed")
        return 1
    has_content = False
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(
                isinstance(target, ast.Name) and target.id == "CONTENT"
                for target in node.targets
            ):
                has_content = True
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "CONTENT"
        ):
            has_content = True
    if not has_content:
        out("Error: app/content.py: no CONTENT found")
        return 1
    allow_entries = public_words_check.active_allow_entries()
    failures, marked, _rendered = collect_problems(
        content, source_text, allow_entries
    )
    proxy_failed = trusted_proxy_failure(trusted_proxy)
    if proxy_failed:
        out(
            "FAIL: settings: VACUA_TRUSTED_PROXY: "
            "value must be yes, no, or a proxy address"
        )
    try:
        render_text = launch_files.read_config(
            render_config_check.BLUEPRINT_PATH, "render.yaml"
        )
        render_failures = render_config_check.check_blueprint(render_text)
    except launch_files.ConfigFileError as error:
        render_failures = ["Error: %s" % error]
    for page, key, problem in failures:
        out("FAIL: %s: %s: %s" % (page, key, problem))
    for page, key, problem in marked:
        if allow_marked:
            out("OPEN: %s: %s: %s" % (page, key, problem))
        else:
            out("FAIL: %s: %s: %s" % (page, key, problem))
    for failure in render_failures:
        out(failure)
    if (
        not failures
        and not render_failures
        and not proxy_failed
        and (allow_marked or not marked)
    ):
        out("PASS: content check ok")
    return (
        1
        if failures
        or render_failures
        or proxy_failed
        or (marked and not allow_marked)
        else 0
    )


def main(argv: list[str] | None = None, out=print) -> int:
    parser = launch_files.PlainArgumentParser(
        description="Check every public word and page before launch."
    )
    parser.add_argument(
        "--allow-marked",
        action="store_true",
        help="report marked lines as OPEN but do not fail on them",
    )
    arguments = sys.argv[1:] if argv is None else list(argv)
    try:
        args = parser.parse_args(arguments)
    except launch_files.BadArguments as error:
        out("Error: %s" % error)
        return 1
    return run(out=out, allow_marked=args.allow_marked)


if __name__ == "__main__":
    raise SystemExit(main())

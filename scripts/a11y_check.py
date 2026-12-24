#!/usr/bin/env python3
"""Check every public page state and form answer for accessibility problems.

Render every public page state and form answer through the app test client,
then check structure, labels, names, focus order, click handlers, live regions
and forms with plain error text. Also check every text, link, button and error
colour pair in the stylesheet against its background for WCAG AA contrast.

The check reports real findings in rendered HTML and the stylesheet only. It
does not guess about interaction from CSS classes. Usage:

    python scripts/a11y_check.py

It prints one plain line per finding and exits non-zero. When clean, it prints
one plain line with the counts checked.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import guard_files
STYLE = ROOT / "app" / "static" / "style.css"
TOKENS = ROOT / "app" / "static" / "css" / "tokens.css"

CHECK_ENV = {
    "VACUA_SECRET_KEY": "public-words-check-key",
    "VACUA_EMAIL_SENDER": "check@example.com",
    "RESEND_API_KEY": "re_check",
    "VACUA_EMAIL_PROVIDER": "log",
    "VACUA_OWNER_TOKEN": "a11y-owner-token-0123456789abcdef",
    "VACUA_INTAKE_URL": "",
    "VACUA_INTAKE_TOKEN": "",
    "VACUA_BASE_URL": "http://testserver",
    "VACUA_FORM_HOURLY_LIMIT": "1000",
    "VACUA_FORM_DAILY_LIMIT": "1000",
    "VACUA_MAIL_HOURLY_LIMIT": "1000",
    "VACUA_FORM_MIN_SECONDS": "2",
    "VACUA_TRUSTED_PROXY": "no",
}

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
SKIP_TEXT_TAGS = {"script", "style", "template"}
CLICK_ATTRS = (
    "onclick",
    "ondblclick",
    "onmousedown",
    "onmouseup",
    "onpointerdown",
    "onpointerup",
)
FOCUSABLE_NATIVE = {"button", "select", "textarea", "summary"}


class Page:
    def __init__(self, label: str, url: str, html: str, kind: str = "page", public: bool = True):
        self.label = label
        self.url = url
        self.html = html
        self.kind = kind  # page, refusal, status
        self.public = public


class FormAnswer:
    def __init__(
        self,
        label: str,
        body: str,
        status_code: int = 200,
        content_type: str = "text/plain",
        kind: str = "success",
    ):
        self.label = label
        self.body = body
        self.status_code = status_code
        self.content_type = content_type
        self.kind = kind  # success, refusal


class Node:
    def __init__(self, tag, attrs=None, parent=None, order=0):
        self.tag = tag
        self.attrs = attrs or {}
        self.parent = parent
        self.order = order
        self.children = []

    @property
    def classes(self):
        return set(self.attrs.get("class", "").split())

    def find_all(self, tag=None):
        found = []
        for child in self.children:
            if not isinstance(child, Node):
                continue
            if tag is None or child.tag == tag:
                found.append(child)
            found.extend(child.find_all(tag))
        return found


class DOMParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]
        self.nodes = []
        self.order = 0

    def _start(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        self.order += 1
        node = Node(tag, values, self.stack[-1], self.order)
        self.stack[-1].children.append(node)
        self.nodes.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)
        return node

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        node = self._start(tag, attrs)
        if tag not in VOID_TAGS and self.stack[-1] is node:
            self.stack.pop()

    def handle_data(self, data):
        self.stack[-1].children.append(data)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break


def parse_dom(html: str):
    parser = DOMParser()
    parser.feed(html)
    return parser.root, parser.nodes


def _hidden(node):
    current = node
    while current is not None:
        attrs = current.attrs
        if "hidden" in attrs:
            return True
        if attrs.get("aria-hidden", "").strip().lower() == "true":
            return True
        style = attrs.get("style", "").lower().replace(" ", "")
        if "display:none" in style or "visibility:hidden" in style:
            return True
        current = current.parent
    return False


def _node_text(node, include_alt=False):
    parts = []

    def walk(current):
        for child in current.children:
            if isinstance(child, str):
                parts.append(child)
                continue
            if child.tag in SKIP_TEXT_TAGS or _hidden(child):
                continue
            if include_alt and child.tag == "img":
                parts.append(" " + child.attrs.get("alt", "") + " ")
            else:
                walk(child)

    walk(node)
    return " ".join(" ".join(parts).split())


def _has_plain_words(text: str) -> bool:
    cleaned = " ".join(text.split())
    if len(cleaned) < 8:
        return False
    words = cleaned.split()
    if len(words) < 2:
        return False
    if any("_" in word or "=" in word for word in words):
        return False
    alpha_words = re.findall(r"[A-Za-z][A-Za-z'’-]{1,}", cleaned)
    return len(alpha_words) >= 2


def _finding(page: Page, reason: str) -> str:
    return "FAIL: page=%s reason=%s" % (page.label, reason)


def _answer_finding(answer: FormAnswer, reason: str) -> str:
    return "FAIL: answer=%s reason=%s" % (answer.label, reason)


def _error_placement_ok(node, forms):
    for form in forms:
        if form is node or _is_descendant(node, form):
            fields = [
                field
                for field in form.find_all()
                if _is_form_field(field) and not _hidden(field)
            ]
            if not fields:
                return True
            if node.order < min(field.order for field in fields):
                return True
            for field in fields:
                # A field wrapper can hold the field and its error beside it.
                # A direct form child below the last field is not at the top.
                if node.parent is field.parent and node.parent is not form:
                    return True
        else:
            siblings = [
                child
                for child in node.parent.children
                if isinstance(child, Node)
            ] if node.parent is not None else []
            if form in siblings:
                try:
                    index = siblings.index(node)
                    if siblings[index + 1] is form:
                        return True
                except (ValueError, IndexError):
                    pass
    return False


def _is_descendant(node, ancestor):
    current = node.parent
    while current is not None:
        if current is ancestor:
            return True
        current = current.parent
    return False


def _is_form_field(node):
    if node.tag in ("textarea", "select"):
        return True
    if node.tag != "input":
        return False
    return node.attrs.get("type", "text").lower() not in (
        "hidden", "submit", "button", "reset",
    )


def _check_document(page: Page, root) -> list[str]:
    findings = []
    html_nodes = root.find_all("html")
    if not html_nodes:
        findings.append(_finding(page, "page has no html element with a lang attribute"))
    elif len(html_nodes) != 1:
        findings.append(_finding(page, "page has %d html elements" % len(html_nodes)))
    elif not html_nodes[0].attrs.get("lang", "").strip():
        findings.append(_finding(page, "html has no lang attribute"))
    elif not re.fullmatch(
        r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*",
        html_nodes[0].attrs.get("lang", "").strip(),
    ):
        findings.append(_finding(page, "html lang attribute is not a valid language tag"))

    headings = [
        node for node in root.find_all() if re.fullmatch(r"h[1-6]", node.tag)
    ]
    levels = [int(node.tag[1]) for node in headings]
    if not headings:
        findings.append(_finding(page, "page has no main heading"))
    else:
        if levels.count(1) == 0:
            findings.append(_finding(page, "page has no main heading"))
        elif levels.count(1) != 1:
            findings.append(
                _finding(page, "page has %d main headings" % levels.count(1))
            )
        if levels[0] != 1:
            findings.append(
                _finding(page, "first heading is h%d, not h1" % levels[0])
            )
        for previous, current in zip(levels, levels[1:]):
            if current > previous + 1:
                findings.append(
                    _finding(
                        page,
                        "heading level skips from h%d to h%d"
                        % (previous, current),
                    )
                )

    for image in root.find_all("img"):
        if "alt" not in image.attrs:
            findings.append(
                _finding(page, "image has no alt attribute (src=%s)" % image.attrs.get("src", ""))
            )
            continue
        alt = image.attrs.get("alt", "").strip()
        if alt:
            continue
        decorative = (
            image.attrs.get("role", "").strip().lower() in ("presentation", "none")
            or image.attrs.get("aria-hidden", "").strip().lower() == "true"
        )
        if not decorative:
            findings.append(
                _finding(
                    page,
                    "image has empty alt but is not marked as decoration (src=%s)"
                    % image.attrs.get("src", ""),
                )
            )
    return findings


def _check_title(page: Page, root) -> list[str]:
    titles = root.find_all("title")
    if not titles:
        return [_finding(page, "page has no title")]
    if len(titles) != 1:
        return [_finding(page, "page has %d title elements, expected 1" % len(titles))]
    text = _node_text(titles[0]).strip()
    if not text:
        return [_finding(page, "page title is empty")]
    if len(re.findall(r"[A-Za-z0-9]+", text)) < 2:
        return [_finding(page, "page title is not descriptive")]
    return []


def _check_landmarks(page: Page, root) -> list[str]:
    if not getattr(page, "public", True):
        return []
    findings = []
    for tag in ("header", "nav", "main", "footer"):
        count = len(root.find_all(tag))
        if count != 1:
            findings.append(
                _finding(page, "page has %d %s landmarks, expected 1" % (count, tag))
            )
    return findings


def _check_skip_and_main(page: Page, root) -> list[str]:
    findings = []
    mains = [
        node
        for node in root.find_all()
        if node.tag == "main" or node.attrs.get("role", "").strip().lower() == "main"
    ]
    if len(mains) != 1:
        findings.append(
            _finding(page, "page has %d main landmarks, expected 1" % len(mains))
        )
        return findings
    main = mains[0]
    main_id = main.attrs.get("id", "").strip()
    if not main_id:
        findings.append(_finding(page, "main landmark has no id for a skip link"))
        return findings
    target = "#" + main_id
    skip_links = [
        node
        for node in root.find_all("a")
        if node.attrs.get("href", "").strip() == target
    ]
    if not skip_links:
        findings.append(
            _finding(page, "page has no skip link to main content (#%s)" % main_id)
        )
        return findings
    skip = skip_links[0]
    name = (
        _node_text(skip, include_alt=True)
        or skip.attrs.get("aria-label", "").strip()
        or skip.attrs.get("title", "").strip()
    )
    if not name:
        findings.append(_finding(page, "skip link has no accessible name"))
    if skip.order > main.order:
        findings.append(_finding(page, "skip link comes after the main landmark"))
    return findings


def _accessible_name(node) -> str:
    return (
        _node_text(node, include_alt=True)
        or node.attrs.get("aria-label", "").strip()
        or node.attrs.get("title", "").strip()
    )


def _element_ids(root) -> dict[str, list]:
    ids: dict[str, list] = {}
    for node in root.find_all():
        value = node.attrs.get("id", "").strip()
        if value:
            ids.setdefault(value, []).append(node)
    return ids


def _check_ids(page: Page, root) -> list[str]:
    findings = []
    ids = _element_ids(root)
    for value in sorted(ids):
        nodes = ids[value]
        if len(nodes) > 1:
            findings.append(
                _finding(
                    page,
                    'duplicate id "%s" appears %d times' % (value, len(nodes)),
                )
            )
    for label in root.find_all("label"):
        target = label.attrs.get("for", "").strip()
        if target and target not in ids:
            findings.append(
                _finding(
                    page,
                    'label for="%s" has no matching id' % target,
                )
            )
    for node in root.find_all():
        for attr in ("aria-labelledby", "aria-describedby"):
            raw = node.attrs.get(attr, "").strip()
            if not raw:
                continue
            for ref in raw.split():
                if ref not in ids:
                    findings.append(
                        _finding(
                            page,
                            '%s="%s" on <%s> has no matching id'
                            % (attr, ref, node.tag),
                        )
                    )
    return findings


def _check_labels(page: Page, root) -> list[str]:
    findings = []
    ids = _element_ids(root)
    label_targets: dict[str, list] = {}
    for label in root.find_all("label"):
        target = label.attrs.get("for", "").strip()
        if target and not _hidden(label) and _accessible_name(label):
            label_targets.setdefault(target, []).append(label)
    for node in root.find_all():
        if node.tag == "input":
            kind = node.attrs.get("type", "text").lower()
            if kind in ("hidden", "submit", "button", "reset"):
                continue
        elif node.tag not in ("textarea", "select"):
            continue
        aria_label = node.attrs.get("aria-label", "").strip()
        field_id = node.attrs.get("id", "").strip()
        if aria_label:
            continue
        labelled_by = node.attrs.get("aria-labelledby", "").strip().split()
        if labelled_by and all(ref in ids for ref in labelled_by):
            if any(_accessible_name(ids[ref][0]) for ref in labelled_by):
                continue
        if field_id and label_targets.get(field_id):
            continue
        parent = node.parent
        wrapped = False
        while parent is not None:
            if parent.tag == "label":
                if not _hidden(parent) and _accessible_name(parent):
                    wrapped = True
                break
            parent = parent.parent
        if wrapped:
            continue
        findings.append(
            _finding(
                page,
                "%s has no label tied by for/id or aria-label%s"
                % (
                    node.tag,
                    (" (id=%s)" % field_id) if field_id else " (missing id)",
                ),
            )
        )
    return findings


GENERIC_LINK_TEXT = {
    "click here",
    "here",
    "read more",
    "more",
    "learn more",
    "link",
    "this link",
    "back to the page",
}


def _check_controls(page: Page, root) -> list[str]:
    findings = []
    for node in root.find_all():
        is_link = node.tag == "a" and "href" in node.attrs
        is_button = node.tag == "button"
        is_input_button = node.tag == "input" and node.attrs.get("type", "").lower() in (
            "submit", "button", "reset",
        )
        if not (is_link or is_button or is_input_button):
            continue
        name = _node_text(node, include_alt=True)
        if not name:
            name = node.attrs.get("aria-label", "").strip()
        if not name:
            name = node.attrs.get("title", "").strip()
        if not name and is_input_button:
            name = node.attrs.get("value", "").strip()
        if not name:
            label = "link" if is_link else "button"
            findings.append(
                _finding(
                    page,
                    "%s has no accessible name (text, aria-label or title)" % label,
                )
            )
        elif is_link and name.strip().lower() in GENERIC_LINK_TEXT:
            findings.append(
                _finding(
                    page,
                    "link text '%s' is not meaningful out of context" % name.strip(),
                )
            )
    return findings


def _check_signup_form(page: Page, root) -> list[str]:
    findings = []
    ids = _element_ids(root)
    for form in root.find_all("form"):
        action = form.attrs.get("action", "").strip()
        if action != "/join":
            continue
        fields = [
            field
            for field in form.find_all()
            if _is_form_field(field) and not _hidden(field)
        ]
        if not fields:
            findings.append(_finding(page, "signup form has no visible fields"))
            continue
        errors = [
            node
            for node in form.find_all()
            if "error" in node.classes
            or node.attrs.get("role", "").strip().lower() == "alert"
        ]
        error_ids = {node.attrs.get("id", "").strip() for node in errors}
        error_ids.discard("")
        if errors and not error_ids:
            findings.append(
                _finding(page, "signup error message has no id to tie it to a field")
            )
        for field in fields:
            fid = field.attrs.get("id", "").strip()
            visible_label = False
            if fid:
                visible_label = any(
                    label.attrs.get("for", "").strip() == fid
                    and not _hidden(label)
                    and bool(_node_text(label))
                    for label in form.find_all("label")
                )
            if not visible_label:
                parent = field.parent
                while parent is not None:
                    if parent.tag == "label":
                        if not _hidden(parent) and _node_text(parent):
                            visible_label = True
                        break
                    parent = parent.parent
            if not visible_label:
                labelled_by = field.attrs.get("aria-labelledby", "").strip().split()
                if labelled_by:
                    visible_label = all(
                        any(
                            not _hidden(target) and _node_text(target)
                            for target in ids.get(ref, [])
                        )
                        for ref in labelled_by
                    )
            if not visible_label:
                if field.attrs.get("placeholder", "").strip():
                    findings.append(
                        _finding(
                            page,
                            "signup field %s uses a placeholder instead of a visible label"
                            % (fid or "(no id)"),
                        )
                    )
                else:
                    findings.append(
                        _finding(
                            page,
                            "signup field %s has no visible label"
                            % (fid or "(no id)"),
                        )
                    )
            described = field.attrs.get("aria-describedby", "").strip().split()
            has_hint = False
            for ref in described:
                for target in ids.get(ref, []):
                    if _hidden(target):
                        continue
                    if (
                        "error" in target.classes
                        or target.attrs.get("role", "").strip().lower() == "alert"
                    ):
                        continue
                    if _node_text(target):
                        has_hint = True
            if not has_hint:
                findings.append(
                    _finding(
                        page,
                        "signup field %s has no visible hint tied by aria-describedby"
                        % (fid or "(no id)"),
                    )
                )
        if error_ids:
            linked_error_ids = {
                ref
                for field in fields
                for ref in field.attrs.get("aria-describedby", "").strip().split()
            }
            if not error_ids <= linked_error_ids:
                findings.append(
                    _finding(
                        page,
                        "signup error message is not tied to field by aria-describedby",
                    )
                )
        live = any(
            not _hidden(node)
            and _is_live(node)
            and node.attrs.get("role", "").strip().lower() in ("status", "log")
            for node in form.find_all()
        )
        if not live:
            findings.append(
                _finding(page, "signup form has no live message area for result changes")
            )
    return findings


def _check_tabindex_and_clicks(page: Page, root) -> list[str]:
    findings = []
    for node in root.find_all():
        raw = node.attrs.get("tabindex", "").strip()
        if raw:
            try:
                value = int(raw)
            except ValueError:
                value = None
            if value is not None and value > 0:
                findings.append(
                    _finding(page, "positive tabindex %d on <%s>" % (value, node.tag))
                )
            if value is not None and value < 0 and (
                node.tag in FOCUSABLE_NATIVE
                or (node.tag == "a" and "href" in node.attrs)
                or (
                    node.tag == "input"
                    and node.attrs.get("type", "text").lower() != "hidden"
                )
            ):
                findings.append(
                    _finding(
                        page,
                        "negative tabindex %d on keyboard control <%s>"
                        % (value, node.tag),
                    )
                )

        click_attrs = [name for name in CLICK_ATTRS if node.attrs.get(name, "").strip()]
        if not click_attrs:
            continue
        native_focusable = (
            node.tag in FOCUSABLE_NATIVE
            or (node.tag == "a" and node.attrs.get("href", "").strip())
            or (node.tag == "input" and node.attrs.get("type", "text").lower() != "hidden")
        )
        try:
            tabindex = int(node.attrs.get("tabindex", "-1").strip() or "-1")
        except ValueError:
            tabindex = -1
        if not native_focusable and tabindex < 0:
            findings.append(
                _finding(
                    page,
                    "<%s> has %s but no keyboard reach (no focusable control or tabindex >= 0)"
                    % (node.tag, click_attrs[0]),
                )
            )
    return findings


def _is_live(node) -> bool:
    role = node.attrs.get("role", "").strip().lower()
    live = node.attrs.get("aria-live", "").strip().lower()
    return role in ("status", "alert", "log") and live in ("polite", "assertive")


def _check_live_regions(page: Page, root) -> list[str]:
    findings = []
    live_count = 0
    for node in root.find_all():
        role = node.attrs.get("role", "").strip().lower()
        live = node.attrs.get("aria-live", "").strip().lower()
        is_live_node = _is_live(node)
        if is_live_node and _node_text(node):
            live_count += 1
        if role in ("status", "alert") and live not in ("polite", "assertive"):
            findings.append(
                _finding(
                    page,
                    "%s with role=%s has no aria-live setting" % (node.tag, role),
                )
            )
        if live and role not in ("status", "alert", "log"):
            findings.append(
                _finding(
                    page,
                    "%s with aria-live=%s has no status or alert role"
                    % (node.tag, live),
                )
            )
        if "error" in node.classes or (
            node.tag in ("section", "div") and "join" in node.classes
            and ("done" in node.classes or role in ("status", "alert"))
        ):
            if not is_live_node:
                findings.append(
                    _finding(
                        page,
                        "%s message area needs a role and aria-live region"
                        % node.tag,
                    )
                )
    if page.kind in ("refusal", "status") and live_count == 0:
        findings.append(
            _finding(page, "%s state has no visible live region" % page.kind)
        )
    return findings


def _check_refusal(page: Page, root) -> list[str]:
    if page.kind != "refusal":
        return []
    findings = []
    forms = root.find_all("form")
    if not forms:
        return [
            _finding(page, "refusal state has no form with a visible error")
        ]
    candidates = [
        node
        for node in root.find_all()
        if "error" in node.classes
        or node.attrs.get("role", "").strip().lower() == "alert"
    ]
    valid = False
    for node in candidates:
        if _hidden(node):
            continue
        if not _has_plain_words(_node_text(node)):
            continue
        if _error_placement_ok(node, forms):
            valid = True
            break
    if not valid:
        if not candidates:
            reason = "refusal state has no plain error text beside a field or at the top of the form"
        else:
            reason = (
                "refusal state has no plain error text beside a field or at the top of the form"
            )
        findings.append(_finding(page, reason))
    return findings


def check_page(page: Page) -> list[str]:
    """Return plain findings for one rendered HTML page state."""
    root, _nodes = parse_dom(page.html)
    findings = []
    findings.extend(_check_document(page, root))
    findings.extend(_check_title(page, root))
    findings.extend(_check_ids(page, root))
    findings.extend(_check_landmarks(page, root))
    findings.extend(_check_skip_and_main(page, root))
    findings.extend(_check_labels(page, root))
    findings.extend(_check_signup_form(page, root))
    findings.extend(_check_controls(page, root))
    findings.extend(_check_tabindex_and_clicks(page, root))
    findings.extend(_check_live_regions(page, root))
    findings.extend(_check_refusal(page, root))
    return findings


def check_answer(answer: FormAnswer) -> list[str]:
    """Return plain findings for one form response answer."""
    findings = []
    body = (answer.body or "").strip()
    if not body:
        return [_answer_finding(answer, "answer has no visible text")]
    if answer.kind == "refusal":
        if not _has_plain_words(body):
            findings.append(
                _answer_finding(answer, "refusal answer has no plain error text")
            )
        if re.search(r"<[A-Za-z!/]", body):
            findings.append(
                _answer_finding(answer, "refusal answer shows markup instead of plain text")
            )
    return findings


def check_answers(answers) -> list[str]:
    findings = []
    for answer in answers:
        findings.extend(check_answer(answer))
    return findings


# CSS colour contrast -----------------------------------------------------

def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _css_blocks(text: str):
    blocks: list[tuple[str, str]] = []
    index = 0
    length = len(text)
    while index < length:
        while index < length and text[index] in " \t\r\n":
            index += 1
        if index >= length:
            break
        start = index
        while index < length and text[index] not in "{;":
            index += 1
        if index >= length:
            break
        if text[index] == ";":
            index += 1
            continue
        prelude = " ".join(text[start:index].split())
        depth = 1
        body_start = index + 1
        index += 1
        while index < length and depth:
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
            index += 1
        body = text[body_start:index - 1] if depth == 0 else text[body_start:]
        blocks.append((prelude, body))
    return blocks


def _parse_css_variables(body: str) -> dict[str, str]:
    return {
        name.strip(): value.strip().rstrip(";")
        for name, value in re.findall(r"--([\w-]+)\s*:\s*([^;]+);?", body)
    }


def read_style_themes(css: str | None = None) -> dict[str, dict[str, str]]:
    if css is None:
        css = TOKENS.read_text(encoding="utf-8")
    if "--ground:" not in css and "--text:" not in css:
        css = TOKENS.read_text(encoding="utf-8") + "\n" + css
    text = _strip_css_comments(css)
    themes: dict[str, dict[str, str]] = {"dark": {}, "light": {}}
    light_seen = False
    for prelude, body in _css_blocks(text):
        if prelude == ":root":
            themes["dark"].update(_parse_css_variables(body))
        elif prelude.startswith("@media") and re.search(
            r"prefers-color-scheme\s*:\s*light", prelude, re.I
        ):
            for inner, inner_body in _css_blocks(body):
                if inner == ":root":
                    themes["light"].update(_parse_css_variables(inner_body))
                    light_seen = True
    if light_seen:
        merged = dict(themes["dark"])
        merged.update(themes["light"])
        themes["light"] = merged
    else:
        themes["light"] = {}
    return themes


def read_style_variables(css: str | None = None) -> dict[str, str]:
    return read_style_themes(css).get("dark", {})


def _css_rules(css: str):
    text = _strip_css_comments(css)
    for prelude, body in _css_blocks(text):
        if not prelude or prelude.startswith("@") or prelude == ":root":
            continue
        decls = {}
        for part in body.split(";"):
            if ":" not in part:
                continue
            prop, value = part.split(":", 1)
            prop = prop.strip().lower()
            if prop:
                decls[prop] = value.strip().replace("!important", "").strip()
        yield prelude, decls


def _hex_to_rgb(value: str):
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    if len(text) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        return None
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


def _resolve_color(value: str, variables: dict[str, str], seen=None) -> str | None:
    if not value:
        return None
    seen = set() if seen is None else set(seen)
    text = value.strip()
    var = re.search(r"var\(\s*--([\w-]+)", text)
    if var:
        name = var.group(1)
        if name in seen or name not in variables:
            return None
        seen.add(name)
        return _resolve_color(variables[name], variables, seen)
    rgb_match = re.search(
        r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", text, re.I
    )
    if rgb_match:
        red, green, blue = (int(part) for part in rgb_match.groups())
        if all(0 <= part <= 255 for part in (red, green, blue)):
            return "#%02x%02x%02x" % (red, green, blue)
    hex_match = re.search(r"#[0-9a-fA-F]{3,8}\b", text)
    if hex_match:
        raw = hex_match.group(0)
        if len(raw) in (4, 7, 9):
            rgb = _hex_to_rgb(raw)
            if rgb is not None:
                return "#%02x%02x%02x" % rgb
    return None


def _relative_luminance(color: str) -> float:
    rgb = _hex_to_rgb(color)
    if rgb is None:
        return 0.0
    channels = []
    for channel in rgb:
        value = channel / 255
        if value <= 0.04045:
            channels.append(value / 12.92)
        else:
            channels.append(((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(one: str, two: str) -> float:
    high, low = sorted(
        (_relative_luminance(one), _relative_luminance(two)), reverse=True
    )
    return (high + 0.05) / (low + 0.05)


def _px_values(value: str) -> list[float]:
    return [float(item) for item in re.findall(r"(\d+(?:\.\d+)?)px", value)]


def _font_size_and_weight(decls: dict[str, str], base_size: float, base_weight: int):
    size = base_size
    weight = base_weight
    if "font-size" in decls:
        values = _px_values(decls["font-size"])
        if values:
            size = values[0]
    if "font" in decls:
        shorthand = decls["font"]
        match = re.search(r"(?:(\d{3})\s+)?(\d+(?:\.\d+)?)px", shorthand)
        if match:
            if match.group(1):
                weight = int(match.group(1))
            size = float(match.group(2))
    if "font-weight" in decls:
        match = re.search(r"\b(\d{3})\b", decls["font-weight"])
        if match:
            weight = int(match.group(1))
    return size, weight


def _required_ratio(size_px: float, weight: int) -> float:
    # WCAG AA: 3:1 for large text (24px normal or 18.66px bold), else 4.5:1.
    if size_px >= 24 or (size_px >= 18.66 and weight >= 700):
        return 3.0
    return 4.5


def _contrast_pairs(css: str):
    themes = read_style_themes(css)
    rules = list(_css_rules(css))
    pairs = []
    seen = set()
    for theme_name in ("dark", "light"):
        variables = themes.get(theme_name) or {}
        if not variables:
            continue
        base_color = _resolve_color(variables.get("text", ""), variables)
        base_background = _resolve_color(variables.get("ground", ""), variables)
        base_size = 17.0
        base_weight = 400
        for selector, decls in rules:
            if "body" in [part.strip() for part in selector.split(",")]:
                if "color" in decls:
                    base_color = _resolve_color(decls["color"], variables) or base_color
                background = decls.get("background-color") or decls.get("background")
                if background:
                    base_background = _resolve_color(background, variables) or base_background
                base_size, base_weight = _font_size_and_weight(decls, base_size, base_weight)
                break
        if not base_color or not base_background:
            continue
        for selector, decls in rules:
            if selector.strip() == ":root" or "color" not in decls:
                continue
            if selector.startswith("@"):
                continue
            foreground = _resolve_color(decls["color"], variables)
            background_value = decls.get("background-color") or decls.get("background")
            background = (
                _resolve_color(background_value, variables)
                if background_value
                else base_background
            )
            if background is None:
                background = base_background
            if not foreground or not background:
                continue
            size, weight = _font_size_and_weight(
                decls,
                base_size if selector.strip() != "body" else 17.0,
                base_weight,
            )
            label = "%s: %s" % (theme_name, selector)
            key = (label, foreground, background, round(size, 2), weight)
            if key in seen:
                continue
            seen.add(key)
            pairs.append((label, foreground, background, size, weight))
    return pairs


def _check_css_features(css: str) -> list[str]:
    findings = []
    text = _strip_css_comments(css)
    rules = list(_css_rules(css))
    blocks = _css_blocks(text)
    for selector, decls in rules:
        for prop in ("outline", "outline-width"):
            value = decls.get(prop, "").lower().replace(" ", "")
            if value in ("none", "0", "0px"):
                findings.append(
                    "FAIL: stylesheet removes focus outline selector=%s" % selector
                )
    focus_selectors = " ".join(
        selector
        for selector, decls in rules
        if ":focus-visible" in selector
        and decls.get("outline", "").strip().lower() not in ("", "none", "0", "0px")
    )
    for control in ("a", "button", "input", "select", "textarea"):
        if not re.search(r"(?<![-\w])%s:focus-visible" % re.escape(control), focus_selectors):
            findings.append(
                "FAIL: stylesheet has no visible focus ring for %s:focus-visible" % control
            )
    skip_focus = [
        (selector, decls)
        for selector, decls in rules
        if ".skip:focus" in selector
    ]
    if not skip_focus:
        findings.append("FAIL: stylesheet has no .skip:focus rule")
    else:
        for selector, decls in skip_focus:
            outline = decls.get("outline", "").strip().lower()
            visible_position = any(
                key in decls for key in ("left", "top", "inset", "position", "transform")
            )
            if not outline or outline in ("none", "0", "0px"):
                findings.append("FAIL: skip link focus has no visible outline")
            if not visible_position:
                findings.append(
                    "FAIL: skip link focus does not move the link into view"
                )
    reduced = False
    for prelude, body in blocks:
        if prelude.startswith("@media") and re.search(
            r"prefers-reduced-motion\s*:\s*reduce", prelude, re.I
        ):
            if re.search(r"(?:animation|transition|scroll-behavior)", body, re.I) and re.search(
                r"(?:none|0\.01ms|0s|auto|!important)", body, re.I
            ):
                reduced = True
    if not reduced:
        findings.append("FAIL: stylesheet has no reduced-motion rule")
    return findings


def check_css(css: str | None = None) -> list[str]:
    if css is None:
        text, problem = guard_files.read_text_file(
            STYLE, ROOT, tree_root=STYLE.parent
        )
        if problem:
            return ["FAIL: file=%s" % problem]
        css = text or ""
    text = css
    if not text.strip():
        return ["FAIL: stylesheet is empty"]
    findings = []
    themes = read_style_themes(css)
    for theme_name in ("dark", "light"):
        variables = themes.get(theme_name) or {}
        if not variables:
            findings.append(
                "FAIL: stylesheet has no %s colour theme" % theme_name
            )
            continue
        for name in ("ground", "text", "muted", "accent"):
            if not variables.get(name):
                findings.append(
                    "FAIL: %s theme is missing --%s" % (theme_name, name)
                )
    pairs = _contrast_pairs(text)
    if not pairs:
        findings.append("FAIL: stylesheet has no colour pairs to check")
    for selector, foreground, background, size, weight in pairs:
        ratio = contrast_ratio(foreground, background)
        required = _required_ratio(size, weight)
        if ratio + 1e-9 < required:
            findings.append(
                "FAIL: contrast selector=%s text=%s background=%s size=%.1fpx weight=%d ratio=%.2f required=%.1f"
                % (selector, foreground, background, size, weight, ratio, required)
            )
    findings.extend(_check_css_features(text))
    return findings


# Render all page states and form answers --------------------------------

def _load_app():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app import main as app_main
    from app import store, tokens
    from app.content import CONTENT

    return app_main, store, tokens, CONTENT


@contextmanager
def check_environment():
    """Use a temporary SQLite file and fake settings for the check."""
    with tempfile.TemporaryDirectory(prefix="vacua-a11y-check-") as folder:
        overrides = dict(CHECK_ENV)
        overrides["DATABASE_URL"] = "sqlite:///" + os.path.join(folder, "a11y.db")
        overrides["VACUA_EMAIL_LOG"] = os.path.join(folder, "mail.log")
        previous = {key: os.environ.get(key) for key in overrides}
        os.environ.update(overrides)
        logger = logging.getLogger("app.main")
        old_level = logger.level
        logger.setLevel(logging.ERROR)
        try:
            yield
        finally:
            logger.setLevel(old_level)
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def _public_state_pages(
    client, app_main, store, tokens, errors: list[str] | None = None
) -> list[Page]:
    client.cookies.clear()
    pages: list[Page] = []
    local_errors: list[str] = []
    if errors is None:
        errors = local_errors

    def add(label: str, url: str, kind: str = "page") -> None:
        try:
            answer = client.get(url, follow_redirects=False)
        except Exception as error:  # noqa: BLE001 - report instead of skipping
            errors.append(
                "FAIL: page=%s url=%s could not be loaded: %s"
                % (label, url, type(error).__name__)
            )
            return
        pages.append(Page(label, url, answer.text, kind))

    add("page: /", "/")
    for error in ("bad", "offline", "link", "expired"):
        add("page: /?error=%s" % error, "/?error=" + error, "refusal")
    for query in (
        "?confirmed=1",
        "?already=1",
        "?joined=1",
        "?joined=1&mail=sent",
        "?joined=1&mail=pending",
        "?joined=1&mail=off",
        "?joined=1&mail=failed",
    ):
        add("page: /" + query, "/" + query, "status")
    for path in app_main.PUBLIC_PAGES:
        if path != "/":
            add("page: %s" % path, path)
    add("page: /no-such-page", "/no-such-page")

    client.cookies.set("vacua_leave", "sampleLeaveToken0123456789")
    add("signup link: check email", "/?joined=1&mail=sent", "status")
    client.cookies.clear()

    add("leave result: invalid", "/leave", "status")
    leave_token = "sampleLeaveToken0123456789"
    try:
        store.ensure_table()
        if store.add("a11y-check@example.com") != "ok":
            raise RuntimeError("could not seed the leave row")
        if not store.set_leave_token(
            "a11y-check@example.com", tokens.fingerprint(leave_token)
        ):
            raise RuntimeError("could not seed the leave token")
        add("leave result: removed", "/leave?token=" + leave_token, "status")
        status_key = tokens.make_status_key()
        status, status_id = store.add_service_request_with_id(
            "A11y Reader",
            "a11y-status@example.com",
            "https://example.org/example-org/sample-app",
            "",
            status_key_hash=tokens.fingerprint(status_key),
        )
        if status == "ok" and status_id is not None:
            add("page: /status/<key>", "/status/" + status_key)
    except Exception as error:  # noqa: BLE001 - report instead of skipping
        errors.append(
            "FAIL: page=leave result: removed could not be loaded: %s"
            % type(error).__name__
        )
    return pages


def _collect_form_answers(client, app_main, content) -> list[FormAnswer]:
    client.cookies.clear()
    answers: list[FormAnswer] = []

    def add(label: str, response, kind: str) -> None:
        content_type = (
            response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        )
        answers.append(
            FormAnswer(label, response.text, response.status_code, content_type, kind)
        )

    # Waitlist plain-text refusal answers.
    add(
        "waitlist answer: bad_form",
        client.post(
            "/join",
            content=b'{"email":"x"}',
            headers={"content-type": "application/json"},
            follow_redirects=False,
        ),
        "refusal",
    )
    add(
        "waitlist answer: too_big",
        client.post(
            "/join",
            content=("email=" + "a" * 4096).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        ),
        "refusal",
    )
    add(
        "waitlist answer: too_long",
        client.post(
            "/join",
            data={"email": "a" * 250 + "@example.com"},
            follow_redirects=False,
        ),
        "refusal",
    )
    for _ in range(5):
        client.post(
            "/join",
            data={"email": "a11y-too-many@example.com"},
            follow_redirects=False,
        )
    add(
        "waitlist answer: too_many",
        client.post(
            "/join",
            data={"email": "a11y-too-many@example.com"},
            follow_redirects=False,
        ),
        "refusal",
    )

    # Service request plain-text refusal and success answers.
    add(
        "services answer: bad_form",
        client.post(
            "/services/request",
            content=b'{"name":"Sam"}',
            headers={"content-type": "application/json"},
            follow_redirects=False,
        ),
        "refusal",
    )
    add(
        "services answer: too_big",
        client.post(
            "/services/request",
            content=("note=" + "a" * 2048).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        ),
        "refusal",
    )
    valid_request = {
        "name": "Sam Reader",
        "email": "a11y-request@example.com",
        "repository": "https://example.org/example-org/sample-app",
        "note": "Please check the build.",
    }
    add(
        "services answer: too_long",
        client.post(
            "/services/request",
            data={**valid_request, "name": "a" * 101},
            follow_redirects=False,
        ),
        "refusal",
    )
    add(
        "services answer: name",
        client.post(
            "/services/request",
            data={**valid_request, "name": "   "},
            follow_redirects=False,
        ),
        "refusal",
    )
    add(
        "services answer: email",
        client.post(
            "/services/request",
            data={**valid_request, "email": "not-an-email"},
            follow_redirects=False,
        ),
        "refusal",
    )
    add(
        "services answer: repository",
        client.post(
            "/services/request",
            data={**valid_request, "repository": "bad repo"},
            follow_redirects=False,
        ),
        "refusal",
    )
    sent = client.post(
        "/services/request",
        data=valid_request,
        follow_redirects=False,
    )
    add("services answer: sent", sent, "success")
    for _ in range(4):
        client.post(
            "/services/request",
            data=valid_request,
            follow_redirects=False,
        )
    add(
        "services answer: too_many",
        client.post(
            "/services/request",
            data=valid_request,
            follow_redirects=False,
        ),
        "refusal",
    )

    original_add = app_main.store.add_service_request_with_id

    def fail_request(*args, **kwargs):
        raise RuntimeError("check failure")

    try:
        app_main.store.add_service_request_with_id = fail_request
        add(
            "services answer: unavailable",
            client.post(
                "/services/request",
                data={
                    **valid_request,
                    "email": "a11y-unavailable@example.com",
                },
                follow_redirects=False,
            ),
            "refusal",
        )
    finally:
        app_main.store.add_service_request_with_id = original_add
    return answers


def _owner_pages(client, app_main, owner_token) -> list[Page]:
    client.cookies.clear()
    pages: list[Page] = []
    login = client.get(
        "/owner", params={"token": owner_token}, follow_redirects=False
    )
    pages.append(
        Page(
            "owner page: lists",
            "/owner",
            login.text,
            "status" if "Request marked handled." in login.text else "page",
            public=False,
        )
    )
    for done in ("handled", "note"):
        answer = client.get(
            "/owner", params={"done": done}, follow_redirects=False
        )
        pages.append(
            Page(
                "owner page: done %s" % done,
                "/owner?done=" + done,
                answer.text,
                "status",
                public=False,
            )
        )
    original_customers = app_main._owner_customers
    try:
        app_main._owner_customers = lambda: ([], True)
        answer = client.get("/owner", follow_redirects=False)
        pages.append(
            Page(
                "owner page: customer error",
                "/owner",
                answer.text,
                "status",
                public=False,
            )
        )
    finally:
        app_main._owner_customers = original_customers
    original_waitlist = app_main.store.owner_waitlist

    def fail_waitlist(*args, **kwargs):
        raise RuntimeError("check failure")

    try:
        app_main.store.owner_waitlist = fail_waitlist
        answer = client.get("/owner", follow_redirects=False)
        pages.append(
            Page(
                "owner page: load error",
                "/owner",
                answer.text,
                "status" if "not available right now" in answer.text else "page",
                public=False,
            )
        )
    finally:
        app_main.store.owner_waitlist = original_waitlist
    client.cookies.clear()
    return pages


def check_pages(pages) -> list[str]:
    findings = []
    for page in pages:
        findings.extend(check_page(page))
    return findings


def run(
    out=print,
    pages=None,
    answers=None,
    css=None,
    client=None,
    app_main=None,
    store=None,
    tokens=None,
    content=None,
) -> int:
    """Check the rendered site and print plain result lines."""
    def execute() -> int:
        loaded_main, loaded_store, loaded_tokens, loaded_content = _load_app()
        app_obj = app_main or loaded_main
        store_obj = store or loaded_store
        tokens_obj = tokens or loaded_tokens
        content_obj = content or loaded_content
        active_client = client
        if pages is None or answers is None:
            if active_client is None:
                from fastapi.testclient import TestClient

                active_client = TestClient(app_obj.app)
        setup_findings: list[str] = []
        for problem in guard_files.public_file_problems(ROOT):
            setup_findings.append("FAIL: file=%s" % problem)
        if pages is None:
            page_list = _public_state_pages(
                active_client,
                app_obj,
                store_obj,
                tokens_obj,
                errors=setup_findings,
            )
            page_list.extend(
                _owner_pages(active_client, app_obj, CHECK_ENV["VACUA_OWNER_TOKEN"])
            )
        else:
            page_list = list(pages)
        if answers is None:
            answer_list = _collect_form_answers(
                active_client, app_obj, content_obj
            )
        else:
            answer_list = list(answers)
        style_findings: list[str] = []
        if css is None:
            css_text, style_problem = guard_files.read_text_file(
                STYLE, ROOT, tree_root=STYLE.parent
            )
            if style_problem:
                setup_findings.append("FAIL: file=%s" % style_problem)
                css_text = ""
            else:
                css_text = css_text or ""
                style_findings = check_css(css_text)
        else:
            css_text = css
            style_findings = check_css(css_text)
        findings = setup_findings + check_pages(page_list)
        findings.extend(check_answers(answer_list))
        findings.extend(style_findings)
        if not page_list:
            findings.append("FAIL: no pages were checked")
        findings = sorted(dict.fromkeys(findings))
        pair_count = len(_contrast_pairs(css_text)) if css_text else 0
        for finding in findings:
            out(finding)
        if findings:
            out(
                "FAIL: %d pages, %d form answers and %d colour pairs checked, %d problem(s) found."
                % (len(page_list), len(answer_list), pair_count, len(findings))
            )
            return 1
        out(
            "PASS: %d pages, %d form answers and %d colour pairs checked, no problems."
            % (len(page_list), len(answer_list), pair_count)
        )
        return 0

    if pages is not None and answers is not None and css is not None and client is not None:
        # Caller supplied everything; still load app only if needed. Tests that
        # pass full custom data can avoid starting the app.
        return execute()
    with check_environment():
        return execute()


def main(argv=None, out=print) -> int:
    if argv:
        out("Error: a11y_check takes no arguments")
        return 1
    try:
        return run(out=out)
    except Exception as error:  # noqa: BLE001 - one plain line, no traceback
        out("FAIL: accessibility check could not run (%s)" % type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

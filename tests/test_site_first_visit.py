"""Tests for the guided first-visit path on the site."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
CHECKER_SCRIPT = ROOT / "scripts" / "public_words_check.py"
STEP_LABELS = (
    "What this is",
    "Who it is for",
    "What you get",
    "Price and how to start",
)
STRIP_RE = re.compile(r'<aside class="start-strip".*?</aside>', re.S)
TRACK_RE = re.compile(r'<section class="first-visit".*?</section>', re.S)


def load_checker():
    spec = importlib.util.spec_from_file_location(
        "public_words_check_first_visit", CHECKER_SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from all_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from all_strings(item)


def test_track_has_four_short_steps_in_order():
    steps = CONTENT["first_visit"]["steps"]

    assert len(steps) == 4
    assert tuple(step["label"] for step in steps) == STEP_LABELS
    for step in steps:
        text = step["text"]
        assert text and text[0].isupper() and text.endswith("."), step
        assert text.count(".") == 1, step
        assert len(text.split()) <= 20, step
        assert "$" not in text and "9.77" not in text, step
        assert "http" not in text and "@" not in text, step


def check_track(html, heading, steps):
    track = TRACK_RE.search(html)
    assert track, "home has no first-visit track"
    text = track.group(0)
    assert heading in text
    items = re.findall(r"<li>(.*?)</li>", text, re.S)
    assert len(items) == 4
    assert len(items) == len(STEP_LABELS)
    assert tuple(step["label"] for step in steps) == STEP_LABELS
    for step, item in zip(steps, items):
        assert step["label"] in item
        assert step["text"] in item
    return text


def test_home_shows_the_track_under_the_headline(client):
    html = client.get("/").text
    first_visit = CONTENT["first_visit"]
    check_track(html, first_visit["heading"], first_visit["steps"])

    assert html.count('class="first-visit"') == 1
    assert html.count('id="start-here"') == 1
    assert html.index("<h1>") < html.index('class="first-visit"')
    assert html.index('class="first-visit"') < html.index(
        CONTENT["home"]["cards"][0]["heading"]
    )
    assert 'class="start-strip"' not in html


def test_track_reads_in_order_with_styles_off(client):
    html = client.get("/").text
    track = TRACK_RE.search(html).group(0)
    labels = [step["label"] for step in CONTENT["first_visit"]["steps"]]

    positions = [track.index(label) for label in labels]
    assert positions == sorted(positions)
    assert "<ol" in track and track.count("<li>") == 4
    html_check = re.sub(
        r'<script\b[^>]*src\s*=\s*["\']?/static/theme\.js["\']?[^>]*>.*?</script>',
        "",
        html.lower(),
        flags=re.S,
    )
    assert "<script" not in html_check
    assert "javascript:" not in html.lower()
    assert " onclick=" not in html.lower()


def test_dropping_a_step_fails_the_track_check(client, monkeypatch):
    changed = dict(CONTENT)
    changed["first_visit"] = dict(CONTENT["first_visit"])
    changed["first_visit"]["steps"] = CONTENT["first_visit"]["steps"][:-1]
    monkeypatch.setitem(main.templates.env.globals, "content", changed)
    html = client.get("/").text

    with pytest.raises(AssertionError):
        check_track(
            html,
            changed["first_visit"]["heading"],
            changed["first_visit"]["steps"],
        )


def test_every_public_page_but_home_has_the_start_here_strip(client):
    strip = CONTENT["first_visit"]["strip"]
    link = '<a href="%s">%s</a>' % (strip["href"], strip["label"])
    blocks = set()

    for path in main.PUBLIC_PAGES:
        html = client.get(path).text
        if path == "/":
            assert 'class="start-strip"' not in html, path
            continue
        assert html.count('class="start-strip"') == 1, path
        assert html.count(link) == 1, path
        block = STRIP_RE.search(html)
        assert block, path
        assert strip["lead"] in block.group(0), path
        assert strip["label"] in block.group(0), path
        assert html.index('class="start-strip"') < html.index("<h1>"), path
        blocks.add(block.group(0))

    assert len(blocks) == 1
    for path in ("/no-such-page", "/leave"):
        html = client.get(path).text
        assert html.count('class="start-strip"') == 1, path
        assert html.count(link) == 1, path
        blocks.add(STRIP_RE.search(html).group(0))
    assert len(blocks) == 1


def test_every_rendered_public_page_state_has_or_skips_the_strip():
    pages = dict(checker.render_public_pages())
    strip = CONTENT["first_visit"]["strip"]
    link = '<a href="%s">%s</a>' % (strip["href"], strip["label"])

    for label, _page_name, template_name, _context in checker.public_page_specs():
        html = pages[label]
        if template_name == "index.html":
            assert 'class="start-strip"' not in html, label
            assert 'class="first-visit"' in html, label
        else:
            assert html.count('class="start-strip"') == 1, label
            assert html.count(link) == 1, label


def test_no_second_price_or_button_label_under_app(client):
    hits = []
    for path in sorted((ROOT / "app").rglob("*")):
        if path.suffix not in (".py", ".html", ".css", ".js"):
            continue
        if "__pycache__" in path.parts:
            continue
        for line_no, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1
        ):
            if "9.77" in line:
                hits.append(
                    (path.relative_to(ROOT).as_posix(), line_no, line.strip())
                )

    assert len(hits) == 1, hits
    assert hits[0][0] == "app/content.py"
    for text in all_strings(CONTENT["first_visit"]):
        assert "$" not in text and "9.77" not in text, text

    for path in ("/", "/services", "/sample-report", "/services/sample",
                 "/sample-work", "/faq"):
        html = client.get(path).text
        assert html.count(CONTENT["pricing"]["price"]) == 1, path
        assert html.count('class="pricing"') == 1, path
        labels = re.findall(
            r'<a class="button" href="[^"]+">([^<]+)</a>', html
        )
        assert set(labels) == {CONTENT["pricing"]["cta"]}, path
    html = client.get("/").text
    track = TRACK_RE.search(html).group(0)
    assert 'class="button"' not in track
    for html in (client.get("/services").text, client.get("/universe").text):
        assert 'class="button"' not in STRIP_RE.search(html).group(0)


def test_public_pages_show_no_internal_word_or_repo_link():
    pages = checker.render_public_pages()
    entries = checker.active_allow_entries()
    used = set()

    assert checker.scan(pages, entries, used) == []
    assert checker.direction_findings(pages) == []
    for name, html in pages:
        assert checker.find_banned_words(html, entries, name, used) == [], name
        for word in (
            "github.com",
            "KingVacua",
            "vacua-site",
            "pre-push-audit",
            "buffy",
            "freebuff",
            "codex",
        ):
            assert word.lower() not in html.lower(), (name, word)
        assert not re.search(
            r"https?://(?:www\.)?(?:github|gitlab|bitbucket|codeberg)\.[\w.-]+/\S+",
            html,
            re.I,
        ), name
    for text in all_strings(CONTENT["first_visit"]):
        for word in ("http", "github.com", "kingvacua", "vacua-site",
                     "buffy", "freebuff", "codex", "@"):
            assert word not in text.lower(), (text, word)

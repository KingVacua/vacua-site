"""Tests for the start strip and the under-construction home page."""
from __future__ import annotations

import importlib.util
import re
from html import unescape
from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent


def _normalize_snippet(value):
    value = re.sub(r">\s+<", "><", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value
CHECKER_SCRIPT = ROOT / "scripts" / "public_words_check.py"
STRIP_RE = re.compile(r'<aside class="start-strip".*?</aside>', re.S)


def load_checker():
    spec = importlib.util.spec_from_file_location(
        "public_words_check_first_visit", CHECKER_SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


def client_fixture(monkeypatch):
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


def test_home_is_under_construction_with_the_logo_and_service_link(monkeypatch):
    client = client_fixture(monkeypatch)
    html = client.get("/").text

    assert CONTENT["home"]["heading"] == "Broken builds and checks, fixed and watched each month."
    assert "<h1>Broken builds and checks, fixed and watched each month.</h1>" in html
    assert html.count("<h1>") == 1
    assert 'src="/static/uo-logo.' in html
    assert 'alt="%s"' % CONTENT["home"]["logo_alt"] in unescape(html)
    assert '<a class="button" href="/read">Read a failing build free</a>' in html
    assert 'class="first-visit"' not in html
    assert 'id="start-here"' not in html
    assert 'class="start-strip"' not in html
    assert 'class="first-visit"' not in html
    assert 'id="start-here"' not in html
    assert 'class="start-strip"' not in html


def test_home_uses_no_script_for_its_message(monkeypatch):
    client = client_fixture(monkeypatch)
    html = client.get("/").text
    html_check = re.sub(
        r'<script\b[^>]*src\s*=\s*["\']?/static/theme\.[0-9a-f]{6}\.js["\']?[^>]*>.*?</script>|<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>.*?</script>',
        "",
        html.lower(),
        flags=re.S,
    )
    assert "<script" not in html_check
    assert "javascript:" not in html.lower()
    assert " onclick=" not in html.lower()


def test_every_public_page_but_home_has_the_start_here_strip(monkeypatch):
    client = client_fixture(monkeypatch)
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
        blocks.add(_normalize_snippet(block.group(0)))

    assert len(blocks) == 1
    for path in ("/leave",):
        html = client.get(path).text
        assert html.count('class="start-strip"') == 1, path
        assert html.count(link) == 1, path
        blocks.add(_normalize_snippet(STRIP_RE.search(html).group(0)))
    assert len(blocks) == 1


def test_every_rendered_public_page_state_has_or_skips_the_strip():
    pages = dict(checker.render_public_pages())
    strip = CONTENT["first_visit"]["strip"]
    link = '<a href="%s">%s</a>' % (strip["href"], strip["label"])

    for label, _page_name, template_name, _context in checker.public_page_specs():
        html = pages[label]
        if template_name == "index.html" or template_name == "404.html":
            assert 'class="start-strip"' not in html, label
            assert 'class="first-visit"' not in html, label
        else:
            assert html.count('class="start-strip"') == 1, label
            assert html.count(link) == 1, label


def test_no_second_price_or_button_label_under_app(monkeypatch):
    client = client_fixture(monkeypatch)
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

    assert len(hits) == 4, hits
    assert hits[0][0] == "app/content.py"
    for text in all_strings(CONTENT["first_visit"]):
        assert "$" not in text and "9.77" not in text, text

    for path in ("/services", "/sample-report", "/services/sample",
                 "/sample-work", "/faq"):
        html = client.get(path).text
        assert html.count(CONTENT["pricing"]["price"]) == 1, path
        assert html.count('class="pricing"') == 1, path
        main = re.search(r"<main\b.*?</main>", html, re.S).group(0)
        labels = re.findall(
            r'<a class="button" href="[^"]+">([^<]+)</a>', main
        )
        assert CONTENT["pricing"]["cta"] in labels, path
    home = client.get("/").text
    assert home.count(CONTENT["pricing"]["price"]) == 1
    main = re.search(r"<main\b.*?</main>", home, re.S).group(0)
    labels = re.findall(r'<a class="button" href="[^"]+">([^<]+)</a>', main)
    assert "Read a failing build free" in labels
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

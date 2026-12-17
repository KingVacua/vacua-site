#!/usr/bin/env python3
"""Check that the sample report has no horizontal scroll at phone width.

Fetch the page and the stylesheet from a running site. Check the viewport
setting, fixed widths, nowrap text, scrollable overflow, long unbroken words
and elements that can overflow. Print one plain line.
"""
from __future__ import annotations

import argparse
import re
from html.parser import HTMLParser
from urllib.request import urlopen

PHONE_WIDTH = 320
MAX_WORD_LENGTH = 40


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.viewport = ""
        self.text: list[str] = []
        self.tags: list[tuple[str, dict[str, str]]] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        self.tags.append((tag, values))
        if tag == "meta" and values.get("name", "").lower() == "viewport":
            self.viewport = values.get("content", "")
        if tag in ("head", "script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("head", "script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.text.append(" ".join(data.split()))


def check_css(css: str) -> list[str]:
    problems: list[str] = []
    text = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    pattern = re.compile(
        r"(?<![\w-])(width|min-width|white-space|overflow-x)\s*:\s*([^;{}]+?)\s*(?:;|(?=\}))",
        re.I,
    )
    for match in pattern.finditer(text):
        prop = match.group(1).lower()
        value = match.group(2).strip().lower()
        if prop in ("width", "min-width"):
            for px in re.findall(r"(\d+(?:\.\d+)?)px", value):
                if float(px) > PHONE_WIDTH:
                    problems.append("%s %spx" % (prop, px))
        elif prop == "white-space" and value in ("nowrap", "pre"):
            problems.append("white-space %s" % value)
        elif prop == "overflow-x" and value in ("auto", "scroll"):
            problems.append("overflow-x %s" % value)
    return problems


def check_page(html: str, css: str) -> list[str]:
    parser = PageParser()
    parser.feed(html)
    problems: list[str] = []
    if "width=device-width" not in parser.viewport:
        problems.append("viewport does not set width=device-width")
    if not re.search(r"overflow-wrap\s*:\s*anywhere", css, re.I):
        problems.append("no overflow-wrap: anywhere rule")
    if not re.search(r"box-sizing\s*:\s*border-box", css, re.I):
        problems.append("no box-sizing: border-box rule")
    problems.extend(check_css(css))
    for text in parser.text:
        for word in text.split():
            if len(word) > MAX_WORD_LENGTH:
                problems.append("long unbroken word: %s" % word[:20])
    for tag, attrs in parser.tags:
        if tag in ("table", "pre"):
            problems.append("element can overflow: %s" % tag)
        style = attrs.get("style", "")
        for px in re.findall(r"width\s*:\s*(\d+(?:\.\d+)?)px", style, re.I):
            if float(px) > PHONE_WIDTH:
                problems.append("inline width %spx" % px)
    return problems


def fetch(url: str) -> str:
    with urlopen(url, timeout=15) as answer:
        return answer.read().decode("utf-8", "replace")


def main(argv: list[str] | None = None, out=print) -> int:
    parser = argparse.ArgumentParser(
        description="Check the sample report for horizontal scroll at phone width."
    )
    parser.add_argument("site", help="site address, for example http://127.0.0.1:8000")
    args = parser.parse_args(argv)
    base = args.site.rstrip("/")
    try:
        html = fetch(base + "/sample-report")
        css = fetch(base + "/static/style.css")
    except Exception as error:
        out("FAIL Phone layout: could not read the page: %s" % error)
        return 1
    problems = check_page(html, css)
    if problems:
        for problem in problems:
            out("FAIL Phone layout: " + problem)
        return 1
    out("PASS Phone layout: no horizontal scroll at 320px")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

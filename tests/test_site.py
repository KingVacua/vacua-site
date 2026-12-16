"""Tests for the shared layout, the public pages, 404, robots and sitemap."""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app import main

PUBLIC_TITLES = {
    "/": "VacuaInterval — one universe, a novel and a game",
    "/universe": "The universe — VacuaInterval",
    "/novel": "The graphic novel — VacuaInterval",
    "/game": "Rift Wardens — VacuaInterval",
    "/privacy": "Privacy — VacuaInterval",
    "/contact": "Contact — VacuaInterval",
}
SITEMAP_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def links_in(html: str) -> list[str]:
    class LinkParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.links = []

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                href = dict(attrs).get("href")
                if href:
                    self.links.append(href)

    parser = LinkParser()
    parser.feed(html)
    return parser.links


def description_in(html: str) -> str:
    match = re.search(r'<meta name="description" content="([^"]+)">', html)
    assert match, "page has no description"
    return match.group(1)


def assert_shared_frame(html: str) -> None:
    assert 'href="/static/style.css"' in html
    assert 'class="skip" href="#main"' in html
    assert '<header class="site-header">' in html
    assert '<main id="main">' in html
    assert "<footer>" in html
    assert html.count("<header") == 1
    assert html.count("<footer>") == 1


def test_public_pages_match_the_expected_list():
    assert len(main.PUBLIC_PAGES) == len(set(main.PUBLIC_PAGES))
    assert set(main.PUBLIC_PAGES) == set(PUBLIC_TITLES)


@pytest.mark.parametrize("path,title", list(PUBLIC_TITLES.items()))
def test_each_public_page_answers_200_with_its_own_title(client, path, title):
    answer = client.get(path)

    assert answer.status_code == 200
    assert "<title>%s</title>" % title in answer.text
    assert description_in(answer.text)
    assert_shared_frame(answer.text)


def test_public_titles_and_descriptions_are_all_different(client):
    titles = []
    descriptions = []
    for path in PUBLIC_TITLES:
        html = client.get(path).text
        titles.append(re.search(r"<title>(.*?)</title>", html).group(1))
        descriptions.append(description_in(html))

    assert len(set(titles)) == len(titles)
    assert len(set(descriptions)) == len(descriptions)


@pytest.mark.parametrize("path", list(PUBLIC_TITLES))
def test_every_internal_link_on_every_public_page_resolves(client, path):
    page = client.get(path)
    assert page.status_code == 200
    internal_links = [
        href
        for href in links_in(page.text)
        if href.startswith("/") and not href.startswith("//")
    ]
    assert internal_links

    for href in internal_links:
        target = urlsplit(href).path or "/"
        answer = client.get(target)
        assert answer.status_code == 200, (path, href, answer.status_code)


def test_signup_and_leave_pages_use_the_shared_layout(client):
    leave_page = client.get("/leave")
    assert leave_page.status_code == 200
    assert "<title>VacuaInterval — leave the list</title>" in leave_page.text
    assert_shared_frame(leave_page.text)

    signup_html = main.templates.env.get_template("signup_link.html").render(
        token="sampleLeaveToken0123456789"
    )
    assert "<title>VacuaInterval — check your email</title>" in signup_html
    assert "Remove my email" in signup_html
    assert_shared_frame(signup_html)
    for href in links_in(signup_html):
        if href.startswith("/"):
            target = urlsplit(href).path or "/"
            assert client.get(target).status_code == 200, href


def test_unknown_path_answers_404_with_the_404_page(client):
    answer = client.get("/no-such-page")

    assert answer.status_code == 404
    assert answer.headers["content-type"].startswith("text/html")
    assert "<title>Page not found — VacuaInterval</title>" in answer.text
    assert "Page not found." in answer.text
    assert 'href="/"' in answer.text
    assert_shared_frame(answer.text)


def test_sitemap_lists_exactly_the_public_pages(client):
    answer = client.get("/sitemap.xml")

    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("application/xml")
    root = ElementTree.fromstring(answer.text)
    locs = [node.text for node in root.findall("s:url/s:loc", SITEMAP_NS)]
    paths = [urlsplit(loc).path for loc in locs]
    assert paths == list(main.PUBLIC_PAGES)
    for path in paths:
        assert client.get(path).status_code == 200


def test_robots_allows_exactly_the_public_pages_and_names_the_sitemap(client):
    answer = client.get("/robots.txt")

    assert answer.status_code == 200
    lines = answer.text.strip().splitlines()
    assert lines[0] == "User-agent: *"
    allowed = [line[len("Allow: "):] for line in lines if line.startswith("Allow: ")]
    assert allowed == list(main.PUBLIC_PAGES)
    sitemap_lines = [line for line in lines if line.startswith("Sitemap: ")]
    assert len(sitemap_lines) == 1
    assert sitemap_lines[0].endswith("/sitemap.xml")

"""Tests for link previews, the shared preview image and wording directions."""
import copy
import importlib.util
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app import fix_pages, main, security
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
WORDS_SCRIPT = ROOT / "scripts" / "public_words_check.py"
LAUNCH_SCRIPT = ROOT / "scripts" / "launch_check.py"
CONTENT_PATH = ROOT / "app" / "content.py"
PAGE_CONTENT = {
    "/": "home",
    "/universe": "universe",
    "/novel": "novel",
    "/game": "game",
    "/workforce": "workforce",
    "/services": "services",
    "/services/sample": "services_sample",
    "/sample-report": "sample_report",
    "/sample-work": "sample_work",
    "/faq": "faq",
    "/limits": "limits",
    "/privacy": "privacy",
    "/contact": "contact",
}


def load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_script("public_words_check", WORDS_SCRIPT)
launcher = load_script("launch_check", LAUNCH_SCRIPT)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def site_root(domain):
    domain = domain.strip().rstrip("/")
    if domain.startswith(("http://", "https://")):
        return domain
    return "https://" + domain


class HeadParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.meta = []
        self.links = []
        self.attr_values = []
        self._in_head = False
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        if self._in_head:
            self.attr_values.append(values)
        if tag == "head":
            self._in_head = True
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            self.meta.append(values)
        elif tag == "link":
            self.links.append(values)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title.append(data)

    def handle_endtag(self, tag):
        if tag == "head":
            self._in_head = False
        if tag == "title":
            self._in_title = False

    @property
    def title_text(self):
        return "".join(self.title)

    def meta_map(self):
        return {
            item.get("property", item.get("name", "")): item.get("content", "")
            for item in self.meta
            if item.get("property") or item.get("name")
        }

    def link_map(self):
        return {
            item.get("rel", ""): item.get("href", "")
            for item in self.links
            if item.get("rel")
        }


def parse_head(html):
    parser = HeadParser()
    parser.feed(html)
    return parser


def test_every_public_page_has_a_preview_card(client):
    root = site_root(CONTENT["site"]["domain"])
    image = root + CONTENT["site"]["preview_image"]

    pages = dict(PAGE_CONTENT)
    pages["/fix"] = fix_pages.INDEX
    for record in fix_pages.PAGES:
        pages["/fix/" + record["slug"]] = record
    for path, data in pages.items():
        answer = client.get(path)
        assert answer.status_code == 200, path
        page = parse_head(answer.text)
        meta = page.meta_map()
        links = page.link_map()
        if isinstance(data, str):
            data = CONTENT[data]
        title = data["title"]
        description = data["description"].replace(
            "{cancel}", CONTENT["pricing"]["note"]
        )
        url = root + path

        assert page.title_text == title, path
        assert meta["description"] == description, path
        assert links["canonical"] == url, path
        assert links["image_src"] == image, path
        assert meta["og:type"] == "website", path
        assert meta["og:site_name"] == CONTENT["site"]["name"], path
        assert meta["og:title"] == title, path
        assert meta["og:description"] == description, path
        assert meta["og:url"] == url, path
        assert meta["og:image"] == image, path
        assert meta["og:image:type"] == "image/png", path
        assert meta["og:image:width"] == str(CONTENT["site"]["preview_image_width"]), path
        assert meta["og:image:height"] == str(CONTENT["site"]["preview_image_height"]), path
        assert meta["twitter:card"] == "summary_large_image", path
        assert meta["twitter:title"] == title, path
        assert meta["twitter:description"] == description, path
        assert meta["twitter:image"] == image, path


def test_no_preview_tag_points_at_another_site(client):
    root = site_root(CONTENT["site"]["domain"])
    for path in main.PUBLIC_PAGES:
        page = parse_head(client.get(path).text)
        for values in page.attr_values:
            for value in values.values():
                if value.startswith(("http://", "https://", "//")):
                    assert value.startswith(root + "/") or value == root, (path, value)


def test_absolute_preview_address_comes_from_content_setting(monkeypatch):
    changed = copy.deepcopy(CONTENT)
    changed["site"]["domain"] = "preview.example.test"
    monkeypatch.setitem(main.templates.env.globals, "content", changed)
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)

    answer = TestClient(main.app).get("/universe")
    page = parse_head(answer.text)
    meta = page.meta_map()
    links = page.link_map()

    assert links["canonical"] == "https://preview.example.test/universe"
    assert meta["og:url"] == "https://preview.example.test/universe"
    assert meta["og:image"] == "https://preview.example.test/static/preview.png"
    assert links["image_src"] == "https://preview.example.test/static/preview.png"


def test_preview_image_file_exists_and_is_small(client):
    relative = CONTENT["site"]["preview_image"].lstrip("/")
    path = ROOT / "app" / relative
    data = path.read_bytes()

    assert path.is_file()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(data) < 200 * 1024
    assert len(data) > 0
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    assert (width, height) == (
        CONTENT["site"]["preview_image_width"],
        CONTENT["site"]["preview_image_height"],
    )

    answer = client.get(CONTENT["site"]["preview_image"])
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "image/png"
    assert len(answer.content) == len(data)
    assert answer.headers["cache-control"] == security.STATIC_CACHE_CONTROL


def test_services_page_points_above_to_the_request_form(client):
    start = CONTENT["services"]["start"]
    assert " above" in start.lower()
    assert " below" not in start.lower()
    html = client.get("/services").text
    assert start in html
    assert checker.find_direction_problems(html) == []
    form_at = html.index("<form")
    line_at = html.index(start)
    assert form_at < line_at


def test_wording_check_catches_below_or_above_with_no_matching_element():
    below_missing = checker.find_direction_problems("<p>Use the request form below.</p>")
    above_missing = checker.find_direction_problems("<p>Use the request form above.</p><form></form>")
    below_wrong_side = checker.find_direction_problems(
        "<form></form><p>Use the request form below.</p>"
    )

    assert below_missing and "below" in below_missing[0] and "form" in below_missing[0]
    assert above_missing and "above" in above_missing[0]
    assert below_wrong_side and "below" in below_wrong_side[0]
    assert checker.find_direction_problems("<form></form><p>Use the request form above.</p>") == []
    assert checker.find_direction_problems("<p>Use the request form below.</p><form></form>") == []
    assert checker.scan([("Page under test", "<p>Use the link below.</p>")])


def test_launch_check_catches_a_misplaced_direction(monkeypatch):
    changed = copy.deepcopy(CONTENT)
    changed["universe"]["body"] = "See the request form below."
    source = re.sub(
        r"#\s*TODO[^\n]*",
        "# done",
        CONTENT_PATH.read_text(encoding="utf-8"),
    )
    lines = []
    status = launcher.run(content=changed, source_text=source, out=lines.append)
    assert status == 1
    assert any(
        line.startswith("FAIL: universe:") and "below" in line for line in lines
    ), lines


def test_current_public_pages_have_no_lost_direction_lines():
    assert checker.direction_findings(checker.render_public_pages()) == []


def test_sitemap_lists_the_preview_image_for_each_public_page(client):
    answer = client.get("/sitemap.xml")
    assert answer.status_code == 200
    root = ElementTree.fromstring(answer.text)
    ns = {
        "s": "http://www.sitemaps.org/schemas/sitemap/0.9",
        "image": "http://www.google.com/schemas/sitemap-image/1.1",
    }
    urls = root.findall("s:url", ns)
    assert len(urls) == len(main.PUBLIC_PAGES)
    for node, path in zip(urls, main.PUBLIC_PAGES):
        loc = node.find("s:loc", ns).text
        assert urlsplit(loc).path == path
        images = node.findall("image:image", ns)
        assert len(images) == 1
        image_loc = images[0].find("image:loc", ns).text
        assert urlsplit(image_loc).path == CONTENT["site"]["preview_image"]

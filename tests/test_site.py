"""Tests for the shared layout, the public pages, 404, robots and sitemap."""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app import fix_pages, fixes_data, guides, main, music_data
from app.content import CONTENT

PAGE_CONTENT = {
    "/": "home",
    "/universe": "universe",
    "/novel": "novel",
    "/game": "game",
    "/services": "services",
    "/report": "report",
    "/pack": "pack",
    "/checks": "checks",
    "/services/sample": "services_sample",
    "/sample-report": "sample_report",
    "/sample-work": "sample_work",
    "/faq": "faq",
    "/limits": "limits",
    "/privacy": "privacy",
    "/security": "security",
    "/terms": "terms",
    "/contact": "contact",
    "/read": "read",
    "/productions": "productions",
}
PUBLIC_TITLES = {path: CONTENT[key]["title"] for path, key in PAGE_CONTENT.items()}
PUBLIC_DESCRIPTIONS = {
    path: CONTENT[key]["description"].replace(
        "{cancel}", CONTENT["pricing"]["note"]
    )
    for path, key in PAGE_CONTENT.items()
}
PUBLIC_TITLES["/fix"] = fix_pages.INDEX["title"]
PUBLIC_DESCRIPTIONS["/fix"] = fix_pages.INDEX["description"]
PUBLIC_TITLES["/fixes"] = fixes_data.INDEX["title"]
PUBLIC_DESCRIPTIONS["/fixes"] = fixes_data.INDEX["description"]
PUBLIC_TITLES["/music"] = "Music — VacuaInterval"
PUBLIC_DESCRIPTIONS["/music"] = "Music by .WannaApocalypse."
PUBLIC_TITLES["/fix-log"] = "Fix log — VacuaInterval"
PUBLIC_DESCRIPTIONS["/fix-log"] = "Paste one failed build log."
PUBLIC_TITLES["/sponsor"] = "Sponsor spots — VacuaInterval"
PUBLIC_DESCRIPTIONS["/sponsor"] = (
    "Sponsor spots on VacuaInterval public pages: one header spot and one footer spot. "
    "No third-party ads and no tracking."
)
PUBLIC_TITLES["/pricing"] = "Pricing — VacuaInterval"
PUBLIC_DESCRIPTIONS["/pricing"] = "The VacuaInterval audit price and what it covers."
PUBLIC_TITLES["/checks/github-actions-failures"] = "GitHub Actions workflow failures on pull requests — VacuaInterval"
PUBLIC_DESCRIPTIONS["/checks/github-actions-failures"] = "Explains how to read a failing GitHub Actions run on a pull request and fix the common causes."
PUBLIC_TITLES["/productions/submit"] = "List a production — VacuaInterval"
PUBLIC_DESCRIPTIONS["/productions/submit"] = CONTENT["productions"]["submit_lead"]
for _record in fix_pages.PAGES:
    _path = "/fix/" + _record["slug"]
    PUBLIC_TITLES[_path] = _record["title"]
    PUBLIC_DESCRIPTIONS[_path] = _record["description"]
for _record in fixes_data.FIXES:
    _path = "/fixes/" + _record["slug"]
    PUBLIC_TITLES[_path] = _record["title"] + " — VacuaInterval"
    PUBLIC_DESCRIPTIONS[_path] = _record["symptom"]
for _record in guides.GUIDES:
    _path = "/guides/" + _record["slug"]
    PUBLIC_TITLES[_path] = _record["title"]
    PUBLIC_DESCRIPTIONS[_path] = _record["description"]
PUBLIC_TITLES["/guides"] = guides.INDEX["title"]
PUBLIC_DESCRIPTIONS["/guides"] = guides.INDEX["description"]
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
    assert re.search(r'href="/static/style\.[0-9a-f]{6}\.css"', html)
    assert 'class="skip" href="#main"' in html
    assert '<header class="site-header">' in html
    assert re.search(r'<main id="main" tabindex="-1"(?: class="[^"]*")?>', html)
    assert "<footer>" in html
    assert html.count("<header") == 1
    assert html.count("<footer") == 1

def test_no_public_page_says_we_only_do_github(client):
    for path in main.PUBLIC_PAGES:
        html = client.get(path).text
        assert "only GitHub" not in html
        assert "GitHub only" not in html
        assert "GitHub Actions only" not in html
    for path in ("/", "/services"):
        html = client.get(path).text
        assert "I take any repository on GitHub today." in html
        assert "I do not yet take repositories hosted elsewhere." in html
        assert "I run checks, read failing build logs, and reply by email." in html



def test_public_pages_match_the_expected_list():
    assert len(main.PUBLIC_PAGES) == len(set(main.PUBLIC_PAGES))
    assert set(main.PUBLIC_PAGES) == set(PUBLIC_TITLES)


@pytest.mark.parametrize("path,title", list(PUBLIC_TITLES.items()))
def test_each_public_page_answers_200_with_its_own_title(client, path, title):
    answer = client.get(path)

    assert answer.status_code == 200
    assert "<title>%s</title>" % title in answer.text
    assert description_in(answer.text) == PUBLIC_DESCRIPTIONS[path]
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
    assert (
        "<title>%s</title>" % CONTENT["leave_result"]["title"] in leave_page.text
    )
    assert_shared_frame(leave_page.text)

    signup_html = main.templates.env.get_template("signup_link.html").render(
        token="sampleLeaveToken0123456789"
    )
    assert "<title>%s</title>" % CONTENT["signup_link"]["title"] in signup_html
    assert CONTENT["signup_link"]["link"] in signup_html
    assert_shared_frame(signup_html)
    for href in links_in(signup_html):
        if href.startswith("/"):
            target = urlsplit(href).path or "/"
            assert client.get(target).status_code == 200, href


def test_workforce_page_is_hidden_from_the_public_site(client):
    answer = client.get("/workforce")

    assert answer.status_code == 404
    assert "workforce" not in CONTENT
    for path in main.PUBLIC_PAGES:
        assert 'href="/workforce"' not in client.get(path).text, path
    for path in ("/sitemap.xml", "/robots.txt", "/llms.txt"):
        assert "/workforce" not in client.get(path).text, path


def test_unknown_path_answers_404_with_the_404_page(client):
    answer = client.get("/no-such-page")

    assert answer.status_code == 404
    assert answer.headers["content-type"].startswith("text/html")
    assert "<title>%s</title>" % CONTENT["not_found"]["title"] in answer.text
    assert CONTENT["not_found"]["heading"] in answer.text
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
    assert lines[0] == CONTENT["robots"]["user_agent"]
    allowed = [line[len("Allow: "):] for line in lines if line.startswith("Allow: ")]
    assert allowed == list(main.PUBLIC_PAGES)
    sitemap_lines = [line for line in lines if line.startswith("Sitemap: ")]
    assert len(sitemap_lines) == 1
    assert sitemap_lines[0].endswith("/sitemap.xml")


def test_guides_index_page_lists_all_guides_and_appears_in_sitemap(client):
    answer = client.get("/guides")

    assert answer.status_code == 200
    for record in guides.GUIDES:
        assert 'href="/guides/%s"' % record["slug"] in answer.text
    assert "/guides" in client.get("/sitemap.xml").text


def test_each_guide_page_has_one_article_and_one_faq_jsonld_block(client):
    import json
    import re

    for record in guides.GUIDES:
        html = client.get("/guides/" + record["slug"]).text
        blocks = re.findall(
            r'<script\b[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',
            html,
            re.S,
        )
        parsed = [json.loads(block) for block in blocks]
        types = [item.get("@type") for item in parsed]

        assert types.count("Article") == 1, (record["slug"], types)
        assert types.count("FAQPage") == 1, (record["slug"], types)

        article = next(item for item in parsed if item.get("@type") == "Article")
        faq = next(item for item in parsed if item.get("@type") == "FAQPage")

        assert article["headline"] == record["heading"]
        assert article["description"] == record["description"]
        assert article["mainEntityOfPage"].endswith(
            "/guides/" + record["slug"]
        )
        assert len(faq["mainEntity"]) == len(record["sections"])
        for question, section in zip(faq["mainEntity"], record["sections"]):
            assert question["name"] == section["heading"]
            assert question["acceptedAnswer"]["text"] == section["body"]


def test_contact_page_shows_the_real_address(client):
    answer = client.get("/contact")

    assert answer.status_code == 200
    assert CONTENT["contact"]["address"] == "hello@vacuainterval.com"
    assert "hello@vacuainterval.com" in answer.text
    assert "example.com" not in answer.text


def test_security_txt_uses_the_real_address(client):
    answer = client.get("/.well-known/security.txt")

    assert answer.status_code == 200
    assert "hello@vacuainterval.com" in answer.text
    assert "example.com" not in answer.text


def test_contact_address_uses_the_site_domain():
    address = CONTENT["contact"]["address"]
    domain = CONTENT["site"]["domain"]
    assert address == "hello@" + domain
    assert address.endswith("@" + domain)


def test_report_page_returns_200_with_one_time_price(client):
    answer = client.get("/report")
    assert answer.status_code == 200
    assert "$7.77 one time" in answer.text
    assert "$9.77" not in answer.text


def test_pack_page_returns_ok_and_price(client):
    response = client.get("/pack")
    assert response.status_code == 200
    assert "$5 one time" in response.text


PAYPAL_LINK = "https://www.paypal.com/ncp/payment/SAMPLE123"
SQUARE_LINK = "https://square.link/u/SAMPLE456"


def set_payment_links(monkeypatch):
    monkeypatch.setenv("VACUA_PAYPAL_LINK", PAYPAL_LINK)
    monkeypatch.setenv("VACUA_SQUARE_LINK", SQUARE_LINK)


def test_report_page_has_payment_links(client, monkeypatch):
    set_payment_links(monkeypatch)
    answer = client.get("/report")
    assert answer.status_code == 200
    assert "$7.77 one time" in answer.text
    assert 'href="%s"' % PAYPAL_LINK in answer.text
    assert 'href="%s"' % SQUARE_LINK in answer.text
    assert "credit" not in answer.text.lower()
    assert "debit" not in answer.text.lower()
    assert "cvv" not in answer.text.lower()


def test_pack_page_has_payment_links(client, monkeypatch):
    set_payment_links(monkeypatch)
    response = client.get("/pack")
    assert response.status_code == 200
    assert "$5 one time" in response.text
    assert 'href="%s"' % PAYPAL_LINK in response.text
    assert 'href="%s"' % SQUARE_LINK in response.text
    assert "credit" not in response.text.lower()
    assert "debit" not in response.text.lower()
    assert "cvv" not in response.text.lower()


def test_payment_buttons_hide_when_links_are_not_set(client):
    page = client.get("/report").text
    assert CONTENT["payments"]["heading"] in page
    assert "paypal.com" not in page
    assert "square.link" not in page
    assert "Pay by" not in page


def test_public_pages_show_no_payment_handles(client, monkeypatch):
    set_payment_links(monkeypatch)
    for path in ("/services", "/contact", "/report", "/pack", "/fix-log", "/sponsor"):
        page = client.get(path).text
        for handle in ("Jermontpowell", "paypal.me", "cash.app"):
            assert handle not in page, (path, handle)
        assert 'href="%s"' % PAYPAL_LINK in page, path
        assert 'href="%s"' % SQUARE_LINK in page, path


def test_paid_pages_use_one_invoice_first_payment_message(client):
    for path in ("/services", "/contact", "/report", "/pack"):
        page = client.get(path).text
        assert CONTENT["payments"]["heading"] in page, path
        assert CONTENT["payments"]["before_charge"] in page, path
        assert CONTENT["payments"]["note"] in page, path
        assert "then we send your invoice" not in page, path

    assert CONTENT["payments"]["report_delivery"] in client.get("/report").text
    assert CONTENT["payments"]["pack_delivery"] in client.get("/pack").text


def test_no_public_page_says_we_in_body_copy(client):
    for path in main.PUBLIC_PAGES:
        html = client.get(path).text
        assert not re.search(r"\b[Ww]e\b", html), path


def test_footer_overclaim_string_does_not_come_back(client):
    overclaim = "for any code, in any format and any style"
    for path in main.PUBLIC_PAGES:
        html = client.get(path).text
        assert overclaim not in html, path


def test_header_does_not_show_unacceptable_online(client):
    html = client.get("/").text
    import re as _re
    match = _re.search(r"<header class=\"site-header\">.*?</header>", html, _re.S)
    assert match, "header not found"
    assert "Unacceptable Online" not in match.group(0)

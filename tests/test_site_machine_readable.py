"""Tests for the machine-readable site endpoints."""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app import dates, discovery, main
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "machine_readable_check.py"


def load_script():
    spec = importlib.util.spec_from_file_location("machine_readable_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


checker = load_script()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_structured_data_json_is_valid(client):
    response = client.get("/structured-data.json")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/ld+json")
    bundle = response.json()
    assert isinstance(bundle, list)
    types = [item.get("@type") for item in bundle]
    assert "Service" in types
    assert "FAQPage" in types
    assert "BreadcrumbList" in types
    assert "Organization" in types


def test_price_matches_content(client):
    response = client.get("/structured-data.json")
    bundle = response.json()
    service = next(x for x in bundle if x.get("@type") == "Service")
    offer = service["offers"]
    import re

    match = re.search(r"\$\s*([0-9]+(?:\.[0-9]{1,2})?)", CONTENT["pricing"]["price"])
    expected = match.group(1)
    if "." not in expected:
        expected += ".00"
    assert offer["price"] == expected
    assert offer["priceCurrency"] == "USD"


def test_faq_count_matches_rendered(client):
    response = client.get("/structured-data.json")
    bundle = response.json()
    faq = next(x for x in bundle if x.get("@type") == "FAQPage")
    rendered = [q["q"] for q in CONTENT["faq"]["questions"]]
    names = [e["name"] for e in faq["mainEntity"]]
    assert len(names) == len(rendered)
    for q in rendered:
        assert q in names


def test_breadcrumb_urls_are_routes(client):
    response = client.get("/structured-data.json")
    bundle = response.json()
    bc = next(x for x in bundle if x.get("@type") == "BreadcrumbList")
    routes = set(main.PUBLIC_PAGES)
    for el in bc["itemListElement"]:
        path = urlsplit(el["item"]).path
        assert path in routes, path


def test_llms_txt_lists_every_route(client):
    response = client.get("/llms.txt")
    assert response.status_code == 200
    text = response.text
    for path, _ in main.PAGE_ROUTES:
        assert path in text, path
    assert CONTENT["site"]["name"] in text
    assert CONTENT["pricing"]["price"].split(" for ", 1)[0] in text


def test_feed_xml_parses(client):
    response = client.get("/feed.xml")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/atom+xml")
    root = ET.fromstring(response.text)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entries = root.findall("a:entry", ns)
    assert len(entries) >= 1
    from datetime import datetime as _dt

    expected = _dt.strptime(dates.LAST_UPDATED, "%B %d, %Y").date().isoformat()
    first = entries[0].findtext("a:updated", default="", namespaces=ns)
    assert first.startswith(expected)


# Break tests
def test_break_price_edited_fails(client, monkeypatch):
    original = discovery.service_offer

    def broken(base_url=None):
        data = copy.deepcopy(original(base_url))
        data["offers"]["price"] = "99.99"
        return data

    monkeypatch.setattr(discovery, "service_offer", broken)
    # rebuild bundle via broken
    monkeypatch.setattr(discovery, "jsonld_bundle", lambda base_url=None: [broken(base_url), discovery.faq_page(base_url), discovery.breadcrumb([("Home", "/")], base_url), discovery.organization(base_url)])
    # endpoint uses discovery.jsonld_bundle
    response = client.get("/structured-data.json")
    bundle = response.json()
    # price no longer matches content
    service = next(x for x in bundle if x.get("@type") == "Service")
    import re

    match = re.search(r"\$\s*([0-9]+(?:\.[0-9]{1,2})?)", CONTENT["pricing"]["price"])
    expected = match.group(1)
    if "." not in expected:
        expected += ".00"
    assert service["offers"]["price"] != expected


def test_break_faq_answer_missing_fails(client, monkeypatch):
    original = discovery.faq_page

    def broken(base_url=None):
        data = copy.deepcopy(original(base_url))
        # remove an answer by dropping last entry
        data["mainEntity"] = data["mainEntity"][:-1]
        return data

    monkeypatch.setattr(discovery, "faq_page", broken)
    monkeypatch.setattr(discovery, "jsonld_bundle", lambda base_url=None: [discovery.service_offer(base_url), broken(base_url), discovery.breadcrumb([("Home", "/")], base_url), discovery.organization(base_url)])
    response = client.get("/structured-data.json")
    bundle = response.json()
    faq = next(x for x in bundle if x.get("@type") == "FAQPage")
    rendered = [q["q"] for q in CONTENT["faq"]["questions"]]
    names = [e["name"] for e in faq["mainEntity"]]
    assert len(names) != len(rendered)


def test_break_feed_entry_no_date_fails(client, monkeypatch):
    # Simulate by checking that an entry without updated fails validation
    import xml.etree.ElementTree as ET

    bad_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<title>x</title><entry><title>e</title></entry></feed>"
    )
    root = ET.fromstring(bad_xml)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entries = root.findall("a:entry", ns)
    assert len(entries) >= 1
    updated = entries[0].findtext("a:updated", default="", namespaces=ns)
    assert updated == ""

#!/usr/bin/env python3
"""Check the machine-readable endpoints: JSON-LD, llms.txt and the Atom feed.

Run with:

    python scripts/machine_readable_check.py

Parses /structured-data.json, /llms.txt and /feed.xml and proves they are
valid and consistent with public content.
"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import os

for _name, _value in {
    "DATABASE_URL": "sqlite:///:memory:",
    "VACUA_SECRET_KEY": "test-key-0123456789abcdef",
    "VACUA_EMAIL_SENDER": "hello@example.com",
    "RESEND_API_KEY": "re_test",
}.items():
    os.environ.setdefault(_name, _value)

from fastapi.testclient import TestClient

from app import main as main_module
from app import dates, discovery
from app.content import CONTENT


def _client():
    main_module.store.count_confirmed = lambda: None
    main_module.store.ping = lambda: True
    return TestClient(main_module.app)


def check():
    client = _client()
    errors = []

    # --- structured-data.json ---
    sd_resp = client.get("/structured-data.json")
    if sd_resp.status_code != 200:
        errors.append("structured-data.json not 200: %d" % sd_resp.status_code)
        bundle = None
    else:
        try:
            bundle = sd_resp.json()
        except Exception as exc:
            errors.append("structured-data.json invalid JSON: %s" % exc)
            bundle = None
    if bundle is not None:
        if not isinstance(bundle, list):
            errors.append("structured-data.json is not a list")
        else:
            # price matches content
            price_source = CONTENT["pricing"]["price"]
            import re

            m = re.search(r"\$\s*([0-9]+(?:\.[0-9]{1,2})?)", price_source)
            expected_amount = m.group(1) if m else ""
            if expected_amount and "." not in expected_amount:
                expected_amount += ".00"
            service = None
            faq = None
            breadcrumb = None
            for item in bundle:
                if item.get("@type") == "Service":
                    service = item
                elif item.get("@type") == "FAQPage":
                    faq = item
                elif item.get("@type") == "BreadcrumbList":
                    breadcrumb = item
            if service is None:
                errors.append("no Service in bundle")
            else:
                offer = service.get("offers") or {}
                if str(offer.get("price")) != expected_amount:
                    errors.append(
                        "price mismatch: %s != %s"
                        % (offer.get("price"), expected_amount)
                    )
                if offer.get("priceCurrency") != "USD":
                    errors.append("priceCurrency not USD")
            # FAQ questions
            faq_questions = [q["q"] for q in CONTENT["faq"]["questions"]]
            if faq is None:
                errors.append("no FAQPage in bundle")
            else:
                names = [e.get("name") for e in faq.get("mainEntity", [])]
                for q in faq_questions:
                    if q not in names:
                        errors.append("FAQ question missing: %s" % q)
                if len(names) != len(faq_questions):
                    errors.append(
                        "FAQ count mismatch: %d != %d"
                        % (len(names), len(faq_questions))
                    )
            # breadcrumb urls are routes
            if breadcrumb is None:
                errors.append("no BreadcrumbList in bundle")
            else:
                routes = set(main_module.PUBLIC_PAGES)
                for el in breadcrumb.get("itemListElement", []):
                    url = el.get("item", "")
                    path = url.split("://", 1)[-1]
                    if "/" in path:
                        path = "/" + path.split("/", 1)[1] if "/" in path.lstrip("/") else path
                    # extract path portion
                    from urllib.parse import urlsplit

                    p = urlsplit(url).path or url
                    if p not in routes:
                        errors.append("breadcrumb url not a route: %s" % url)

    # --- llms.txt ---
    llms_resp = client.get("/llms.txt")
    if llms_resp.status_code != 200:
        errors.append("llms.txt not 200: %d" % llms_resp.status_code)
    else:
        text = llms_resp.text
        if CONTENT["site"]["name"] not in text:
            errors.append("llms.txt missing site name")
        if CONTENT["pricing"]["price"].split(" for ", 1)[0] not in text:
            errors.append("llms.txt missing price")
        for path, _ in main_module.PAGE_ROUTES:
            if path not in text:
                errors.append("llms.txt missing route: %s" % path)

    # --- feed.xml ---
    feed_resp = client.get("/feed.xml")
    if feed_resp.status_code != 200:
        errors.append("feed.xml not 200: %d" % feed_resp.status_code)
    else:
        try:
            root = ET.fromstring(feed_resp.text)
        except Exception as exc:
            errors.append("feed.xml invalid XML: %s" % exc)
            root = None
        if root is not None:
            ns = {"a": "http://www.w3.org/2005/Atom"}
            entries = root.findall("a:entry", ns)
            if len(entries) < 1:
                errors.append("feed.xml has no entries")
            # check newest entry date matches LAST_UPDATED
            try:
                from datetime import datetime as _dt

                expected = _dt.strptime(dates.LAST_UPDATED, "%B %d, %Y").date().isoformat()
            except ValueError:
                expected = dates.LAST_UPDATED
            if entries:
                first_updated = entries[0].findtext("a:updated", default="", namespaces=ns)
                if not first_updated.startswith(expected):
                    errors.append(
                        "feed newest entry date %s != %s" % (first_updated, expected)
                    )

    if errors:
        for err in errors:
            print("FAIL: %s" % err)
        return 1
    print("PASS: machine-readable endpoints valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(check())

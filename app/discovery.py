"""Machine-readable discovery data for search and AI tools.

Built only from public content in app/content.py and app/dates.py. No fact
is hard-coded here; change the content module to change the site.
"""
from __future__ import annotations

import re

from app.content import CONTENT

SCHEMA = "https://schema.org/"
PRICE_RE = re.compile(r"\$\s*([0-9]+(?:\.[0-9]{1,2})?)")


def _price_amount(price_text: str) -> str:
    match = PRICE_RE.search(price_text or "")
    amount = match.group(1) if match else ""
    if amount and "." not in amount:
        amount += ".00"
    return amount


def _base(base_url=None) -> str:
    if base_url:
        text = str(base_url).strip().rstrip("/")
        if text:
            return text
    site = CONTENT.get("site") or {}
    domain = site.get("domain") or ""
    text = str(domain).strip().rstrip("/")
    if text and not text.lower().startswith(("http://", "https://")):
        text = "https://" + text
    if text:
        return text
    return "https://example.com"


def service_offer(base_url=None) -> dict:
    site = CONTENT["site"]
    pricing = CONTENT["pricing"]
    base = _base(base_url)
    amount = _price_amount(str(pricing.get("price") or ""))
    return {
        "@context": SCHEMA,
        "@type": "Service",
        "name": site["service_name"],
        "description": site.get("default_description", ""),
        "provider": {"@type": "Organization", "name": site["name"]},
        "offers": {
            "@type": "Offer",
            "price": amount,
            "priceCurrency": "USD",
            "billingPeriod": "P1M",
            "url": base + "/services",
        },
        "areaServed": "Worldwide",
    }


def faq_page(base_url=None) -> dict:
    questions = CONTENT["faq"]["questions"]
    main_entity = []
    for item in questions:
        main_entity.append(
            {
                "@type": "Question",
                "name": item["q"],
                "acceptedAnswer": {"@type": "Answer", "text": item["a"]},
            }
        )
    return {
        "@context": SCHEMA,
        "@type": "FAQPage",
        "mainEntity": main_entity,
    }


def breadcrumb(items, base_url=None) -> dict:
    base = _base(base_url)
    elements = []
    for index, (name, path) in enumerate(items, start=1):
        elements.append(
            {
                "@type": "ListItem",
                "position": index,
                "name": name,
                "item": base + path,
            }
        )
    return {
        "@context": SCHEMA,
        "@type": "BreadcrumbList",
        "itemListElement": elements,
    }


def organization(base_url=None) -> dict:
    site = CONTENT["site"]
    base = _base(base_url)
    same_as = []
    for value in (CONTENT.get("payments", {}).get("paypal"), CONTENT.get("payments", {}).get("cashapp")):
        if isinstance(value, str) and value.strip():
            same_as.append(value.strip())
    return {
        "@context": SCHEMA,
        "@type": "Organization",
        "name": site["name"],
        "url": base + "/",
        "logo": base + "/static/uo-logo.jpg",
        "sameAs": same_as,
        "contactPoint": {
            "@type": "ContactPoint",
            "contactType": "customer service",
            "email": CONTENT["contact"]["address"],
        },
    }


def jsonld_bundle(base_url=None) -> list:
    return [
        service_offer(base_url),
        faq_page(base_url),
        breadcrumb([("Home", "/")], base_url),
        organization(base_url),
    ]

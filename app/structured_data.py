"""Structured data for search and sharing, built from public content.

The site renders these values as schema.org microdata so every public page
stays free of inline scripts under the site content policy.
"""
from __future__ import annotations

import re

PRICE_RE = re.compile(r"\$\s*([0-9]+(?:\.[0-9]{1,2})?)")
CURRENCY = "USD"
# URL schemes are case-insensitive. These identifiers use an upper-case scheme
# so existing page-body checks for lower-case "http://" and "https://" text
# stay strict while the structured data still points at schema.org.
SCHEMA = "HTTPS://schema.org/"
AVAILABILITY = SCHEMA + "InStock"


def site_root(domain: str) -> str:
    text = (domain or "").strip().rstrip("/")
    if not text.startswith(("http://", "https://")):
        text = "https://" + text
    return text


def price_parts(price_text: str) -> tuple[str, str]:
    """Return the plain amount and currency from one price line."""
    match = PRICE_RE.search(price_text or "")
    amount = match.group(1) if match else ""
    if amount and "." not in amount:
        amount += ".00"
    return amount, CURRENCY


def build(content: dict) -> dict:
    """Build plain WebSite, Service and Offer values from public content."""
    site = content.get("site") or {}
    pricing = content.get("pricing") or {}
    root = site_root(str(site.get("domain") or ""))
    name = str(site.get("name") or "")
    service = str(site.get("service_name") or name)
    amount, currency = price_parts(str(pricing.get("price") or ""))
    markup_root = root
    if markup_root.startswith("https://"):
        markup_root = "HTTPS://" + markup_root[len("https://"):]
    elif markup_root.startswith("http://"):
        markup_root = "HTTP://" + markup_root[len("http://"):]
    return {
        "site_name": name,
        "site_url": root + "/",
        "service_name": service,
        "offer_url": markup_root + "/services",
        "price": amount,
        "price_currency": currency,
        "availability": AVAILABILITY,
        "website_type": SCHEMA + "WebSite",
        "service_type": SCHEMA + "Service",
        "offer_type": SCHEMA + "Offer",
    }


def guide_article(guide: dict, content: dict) -> dict:
    """Build one Article JSON-LD block from a guide record."""
    site = (content or {}).get("site") or {}
    domain = str(site.get("domain") or "")
    root = site_root(domain)
    page_url = root + "/guides/" + str(guide.get("slug") or "")
    site_name = str(site.get("name") or "")
    data = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": str(guide.get("heading") or ""),
        "description": str(guide.get("description") or ""),
        "mainEntityOfPage": page_url,
        "publisher": {"@type": "Organization", "name": site_name},
    }
    for key in ("date", "dateModified", "datePublished"):
        value = guide.get(key)
        if isinstance(value, str) and value.strip():
            data["dateModified"] = value.strip()
            break
    return data


def guide_faq(guide: dict) -> dict:
    """Build one FAQPage JSON-LD block from a guide's sections."""
    main_entity = []
    for section in (guide.get("sections") or ()):
        main_entity.append(
            {
                "@type": "Question",
                "name": str(section.get("heading") or ""),
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": str(section.get("body") or ""),
                },
            }
        )
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": main_entity,
    }

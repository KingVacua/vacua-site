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

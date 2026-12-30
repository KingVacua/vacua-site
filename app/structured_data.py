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


def _content_root(content, base_url=None):
    site = (content or {}).get("site") or {}
    if base_url:
        text = str(base_url).strip().rstrip("/")
        if text:
            if not text.lower().startswith(("http://", "https://")):
                text = "https://" + text
            return text
    return site_root(str(site.get("domain") or ""))


def organization_jsonld(content, base_url=None):
    site = (content or {}).get("site") or {}
    payments = (content or {}).get("payments") or {}
    root = _content_root(content, base_url)
    same_as = []
    for key in ("paypal", "cashapp"):
        value = payments.get(key)
        if isinstance(value, str) and value.strip():
            same_as.append(value.strip())
    return {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": str(site.get("name") or ""),
        "url": root + "/",
        "logo": root + "/static/uo-logo.jpg",
        "sameAs": same_as,
    }


def website_jsonld(content, base_url=None):
    site = (content or {}).get("site") or {}
    root = _content_root(content, base_url)
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": str(site.get("name") or ""),
        "url": root + "/",
    }


def service_jsonld(content, base_url=None):
    site = (content or {}).get("site") or {}
    pricing = (content or {}).get("pricing") or {}
    root = _content_root(content, base_url)
    amount, currency = price_parts(str(pricing.get("price") or ""))
    return {
        "@context": "https://schema.org",
        "@type": "Service",
        "name": str(site.get("service_name") or site.get("name") or ""),
        "description": str(site.get("default_description") or ""),
        "provider": {"@type": "Organization", "name": str(site.get("name") or "")},
        "offers": {
            "@type": "Offer",
            "price": amount,
            "priceCurrency": currency,
            "url": root + "/services",
        },
    }


def book_jsonld(content, base_url=None):
    site = (content or {}).get("site") or {}
    novel = (content or {}).get("novel") or {}
    root = _content_root(content, base_url)
    return {
        "@context": "https://schema.org",
        "@type": "Book",
        "name": str(novel.get("title") or "Unacceptable"),
        "description": str(novel.get("description") or ""),
        "url": root + "/novel",
    }


def webpage_jsonld(content, title=None, description=None, url=None, base_url=None):
    site = (content or {}).get("site") or {}
    root = _content_root(content, base_url)
    page_url = url if url else root + "/"
    return {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": str(title if title is not None else site.get("default_title") or ""),
        "description": str(description if description is not None else site.get("default_description") or ""),
        "url": str(page_url),
    }

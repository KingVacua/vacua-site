"""One rule for the public base address used by search and share files.

The configured address is CONTENT["site"]["domain"]. While that value is the
marked pre-launch placeholder, sitemap.xml and robots.txt use the address the
site is actually served from instead, so no placeholder host reaches a crawler.
"""
from __future__ import annotations

import os

PLACEHOLDER_DOMAIN = "vacuainterval.com"


def site_root(domain: str) -> str:
    text = (domain or "").strip().rstrip("/")
    if not text.startswith(("http://", "https://")):
        text = "https://" + text
    return text


def host_of(domain: str) -> str:
    text = (domain or "").strip().lower()
    if "://" in text:
        text = text.split("://", 1)[1]
    return text.split("/", 1)[0].split(":", 1)[0].rstrip(".")


def is_placeholder(content: dict) -> bool:
    site = content.get("site") if isinstance(content, dict) else {}
    domain = site.get("domain") if isinstance(site, dict) else ""
    return isinstance(domain, str) and host_of(domain) == PLACEHOLDER_DOMAIN


def serving_root(request) -> str:
    fixed = os.environ.get("VACUA_BASE_URL", "").strip().rstrip("/")
    if fixed:
        return fixed
    return str(request.base_url).rstrip("/")


def public_base(request, content: dict) -> str:
    """Return the one public base address for sitemap.xml and robots.txt."""
    site = content.get("site") if isinstance(content, dict) else {}
    domain = site.get("domain") if isinstance(site, dict) else ""
    if isinstance(domain, str) and domain.strip() and not is_placeholder(content):
        return site_root(domain)
    return serving_root(request)

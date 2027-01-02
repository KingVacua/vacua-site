"""Payment links for PayPal and Cash App, read from the host environment.

The PayPal link comes from a PayPal Business payment link. The Cash App link
comes from a Square payment link with Cash App Pay turned on. Both links live
in Render environment values, not in this repo, so the public pages show no
account handle or email address. A link shows only when it is a plain https
address of 500 characters or fewer.
"""
from __future__ import annotations

import os

from app.sponsor import valid_url

MAX_LINK_LENGTH = 500


def _clean(raw) -> str:
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if not text or len(text) > MAX_LINK_LENGTH:
        return ""
    if not text.lower().startswith("https://"):
        return ""
    if not valid_url(text):
        return ""
    return text


def paypal_link() -> str:
    """Return the PayPal payment link from the environment, or ''."""
    return _clean(os.environ.get("VACUA_PAYPAL_LINK", ""))


def square_link() -> str:
    """Return the Square payment link (Cash App Pay) from the environment, or ''."""
    return _clean(os.environ.get("VACUA_SQUARE_LINK", ""))


def links() -> dict:
    """Return both payment links. An unset or bad link is an empty string."""
    return {"paypal": paypal_link(), "cashapp": square_link()}


def display_link(url: str) -> str:
    """Return the link as plain text for copy or a stripped mail client."""
    text = (url or "").strip()
    if text.lower().startswith("https://"):
        text = text[len("https://"):]
    return text.rstrip("/")

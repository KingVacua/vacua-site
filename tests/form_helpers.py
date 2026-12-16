"""Shared helpers for posting a real public form in tests."""
from __future__ import annotations

from app import human, store


def form_fields(scope: str, age_seconds: int = 60) -> dict[str, str]:
    now = store._now().timestamp()
    return {
        "form_started": human.form_token(scope, now=now - age_seconds),
        "person_check": "blue",
    }


def with_form(data: dict, scope: str, age_seconds: int = 60) -> dict:
    return {**data, **form_fields(scope, age_seconds)}

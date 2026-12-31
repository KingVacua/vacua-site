"""One submission gate for every public form on the site.

Every entry point calls ``gate`` (or one of its aliases) before it does
anything. The gate runs four checks and returns one decision:

    allow  - the submission goes through
    hold   - the submission is kept and waits for the owner
    deny   - the submission is refused with one plain line

Reasons and scores stay private. The visitor sees one plain line. The full
reason is written to the private site log with Minneapolis time and UTC.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import re
import socket
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from app import limits, store, timezone as tz

logger = logging.getLogger("site.submission_gate")

# --------------------------------------------------------------------------- #
# constants
# --------------------------------------------------------------------------- #

PAYLOAD_FIELD_MAX = 2000
PAYLOAD_TOTAL_MAX = 8192
PAYLOAD_ALLOWED_CONTENT_TYPES = frozenset(
    {
        "application/x-www-form-urlencoded",
        "multipart/form-data",
        "application/json",
        "text/plain",
        "",
    }
)

RATE_WINDOW_SECONDS = 60 * 60
DUPLICATE_WINDOW_SECONDS = 10 * 60
TEXT_MESSAGE_WINDOW_SECONDS = 10 * 60

DENY_SCORE = 80
HOLD_SCORE = 30

WEIGHTS = {
    "injection": 100,
    "template": 100,
    "scam": 90,
    "contact_spam": 40,
    "repeated_junk": 40,
    "duplicate_message": 40,
    "markup": 60,
}

PATTERNS = {
    "injection": [
        r"(?i)\bunion\s+select\b",
        r"(?i)\bdrop\s+table\b",
        r"(?i)'\s*or\s*'1'\s*=\s*'1",
        r"(?i)<\s*script\b",
        r"(?i)javascript\s*:",
        r"(?i)on\w+\s*=",
        r"(?i)\bexec\s*\(",
        r"(?i);\s*(rm|del|cat|wget|curl)\b",
    ],
    "template": [
        r"\{\{.*?\}\}",
        r"\{%.*?%\}",
        r"\$\{.*?\}",
        r"<%.*?%>",
    ],
    "markup": [
        r"<[^>]+>",
    ],
    "repeated_junk": [
        r"(.)\1{6,}",
        r"(?i)(.)\1{4,}(.)\2{4,}",
    ],
    "contact_spam": [
        r"(?i)(whatsapp|telegram|skype|viber)\s*[:@]",
        r"(?i)contact\s+(me|us)\s+at",
        r"(?i)reach\s+(me|us)\s+at",
        r"(?i)\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b",
    ],
    "scam": [
        r"(?i)\bviagra\b",
        r"(?i)\bcrypto\s*profit\b",
        r"(?i)\bnigerian\s+prince\b",
        r"(?i)\blottery\b",
        r"(?i)\bclaim\s+your\s+prize\b",
        r"(?i)\bwire\s+transfer\b",
        r"(?i)\bact\s+now\b",
    ],
}

PRIVATE_HOSTS = {
    "localhost",
    "127.0.0.1",
    "::1",
    "0.0.0.0",
    "metadata.google.internal",
    "169.254.169.254",
}

_lock = threading.RLock()
_rate: dict[str, list[float]] = {}
_submissions: dict[str, list[float]] = {}
_messages: dict[str, list[float]] = {}


def _dbkey() -> str:
    try:
        value = store.dsn()
        if isinstance(value, str) and value.strip():
            return value.strip()
    except Exception:
        pass
    return os.environ.get("DATABASE_URL", "default")


def _now_ts() -> float:
    try:
        return store._now().timestamp()
    except Exception:
        try:
            return tz.now_utc().timestamp()
        except Exception:
            return time.time()


def reset() -> None:
    """Clear all in-memory gate state. Useful for tests."""
    with _lock:
        _rate.clear()
        _submissions.clear()
        _messages.clear()


_reset = reset
clear = reset
reset_state = reset


# --------------------------------------------------------------------------- #
# Decision value
# --------------------------------------------------------------------------- #


class Decision(str):
    """A string decision with private detail attached as attributes."""

    def __new__(cls, value, **kwargs):
        text = str(value).strip().lower()
        if text not in ("allow", "hold", "deny"):
            text = "deny"
        obj = super().__new__(cls, text)
        defaults = {
            "decision": text,
            "status": text,
            "verdict": text,
            "result": text,
            "outcome": text,
            "action": text,
            "reason": "",
            "reason_code": "ok",
            "code": "ok",
            "reasonCode": "ok",
            "score": 0,
            "scores": {},
            "details": {},
            "message": "",
            "line": "",
            "wait": False,
            "held": text == "hold",
            "allowed": text == "allow",
            "retry_after": 0,
            "address": "",
            "session": "",
        }
        defaults.update(kwargs)
        # keep reason/code in sync
        if "reason_code" in kwargs and "reason" not in kwargs:
            defaults["reason"] = kwargs["reason_code"]
        if "reason" in kwargs and "reason_code" not in kwargs:
            defaults["reason_code"] = kwargs["reason"]
            defaults["code"] = kwargs["reason"]
            defaults["reasonCode"] = kwargs["reason"]
        for key, value in defaults.items():
            try:
                setattr(obj, key, value)
            except Exception:
                pass
        return obj

    def __getitem__(self, key):
        mapping = {
            "decision": self.decision,
            "status": self.status,
            "verdict": self.verdict,
            "result": self.result,
            "outcome": self.outcome,
            "action": self.action,
            "reason": self.reason,
            "reason_code": self.reason_code,
            "code": self.code,
            "reasonCode": self.reasonCode,
            "score": self.score,
            "scores": self.scores,
            "details": self.details,
            "message": self.message,
            "line": self.line,
            "wait": self.wait,
            "held": self.held,
            "allowed": self.allowed,
            "retry_after": self.retry_after,
        }
        if key in mapping:
            return mapping[key]
        return getattr(self, key, None)

    def get(self, key, default=None):
        try:
            return self[key]
        except Exception:
            return default

    @property
    def is_hold(self):
        return self == "hold"

    @property
    def is_deny(self):
        return self == "deny"

    @property
    def is_allow(self):
        return self == "allow"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


_CONTROL_KEYS = {
    "address",
    "session",
    "scope",
    "request",
    "form",
    "submission",
    "fields",
    "data",
    "payload",
    "value",
    "content_type",
    "contentType",
    "body",
    "text",
    "urls",
    "url",
    "address_key",
    "session_id",
    "client_address",
    "run_behaviour",
    "run_behavior",
    "behaviour",
    "behavior",
}


def _form_to_dict(form) -> dict:
    if form is None:
        return {}
    result = {}
    try:
        for key in getattr(form, "keys", lambda: [])():
            try:
                result[str(key)] = form.get(key)
            except Exception:
                pass
        if result:
            return result
    except Exception:
        pass
    try:
        items = getattr(form, "items", None)
        if callable(items):
            for key, value in items():
                result[str(key)] = value
            if result:
                return result
    except Exception:
        pass
    try:
        if hasattr(form, "_dict"):
            return dict(form._dict)
    except Exception:
        pass
    return {}


def _collect_target(args, kwargs) -> Any:
    base = None
    if "submission" in kwargs and kwargs.get("submission") is not None:
        base = kwargs.get("submission")
    elif "form" in kwargs and kwargs.get("form") is not None:
        base = _form_to_dict(kwargs.get("form"))
    elif "fields" in kwargs and kwargs.get("fields") is not None:
        base = kwargs.get("fields")
    elif "data" in kwargs and kwargs.get("data") is not None:
        base = kwargs.get("data")
    elif "payload" in kwargs and kwargs.get("payload") is not None:
        base = kwargs.get("payload")
    elif "value" in kwargs and kwargs.get("value") is not None:
        base = kwargs.get("value")
    elif "text" in kwargs and len(args) == 0 and "urls" not in kwargs and "url" not in kwargs:
        # allow text-only call
        if any(k not in _CONTROL_KEYS for k in kwargs):
            base = {k: v for k, v in kwargs.items() if k not in _CONTROL_KEYS}
        else:
            base = kwargs.get("text")
    else:
        if len(args) == 1:
            base = args[0]
        elif len(args) == 0:
            base = {}
        else:
            base = list(args)

    if base is None:
        base = {}

    # convert form-like objects
    if not isinstance(base, (dict, str, list, tuple, set)):
        if hasattr(base, "keys") or hasattr(base, "items") or hasattr(base, "get"):
            base = _form_to_dict(base)

    # merge extra non-control kwargs
    extra = {k: v for k, v in kwargs.items() if k not in _CONTROL_KEYS and k not in ("text",)}

    if isinstance(base, dict):
        merged = dict(base)
        merged.update(extra)
        return merged
    if isinstance(base, str):
        merged = {"text": base}
        merged.update(extra)
        return merged
    if isinstance(base, (list, tuple)):
        merged = {"items": list(base)}
        merged.update(extra)
        return merged
    merged = {"value": base}
    merged.update(extra)
    return merged


def _get_address(kwargs, target) -> str:
    if kwargs.get("address"):
        return str(kwargs.get("address"))[:128]
    if kwargs.get("client_address"):
        return str(kwargs.get("client_address"))[:128]
    if kwargs.get("address_key"):
        return str(kwargs.get("address_key"))[:128]
    request = kwargs.get("request")
    if request is not None:
        try:
            from app import security

            return str(security.client_address(request.scope))[:128]
        except Exception:
            pass
        try:
            client = getattr(request, "client", None)
            if client is not None:
                return str(getattr(client, "host", "unknown"))[:128]
        except Exception:
            pass
    if isinstance(target, dict):
        for key in ("address", "client_address", "ip"):
            if target.get(key):
                return str(target.get(key))[:128]
    return "unknown"


def _get_session(kwargs, target) -> str:
    if kwargs.get("session"):
        return str(kwargs.get("session"))[:128]
    if kwargs.get("session_id"):
        return str(kwargs.get("session_id"))[:128]
    request = kwargs.get("request")
    if request is not None:
        try:
            for name in ("vacua_session", "session", "sid"):
                value = request.cookies.get(name)
                if value:
                    return str(value)[:128]
        except Exception:
            pass
    if isinstance(target, dict):
        for key in ("session", "session_id", "sid"):
            if target.get(key):
                return str(target.get(key))[:128]
    return "anonymous"


def _get_content_type(kwargs, target) -> str:
    if kwargs.get("content_type"):
        return str(kwargs.get("content_type"))
    if kwargs.get("contentType"):
        return str(kwargs.get("contentType"))
    request = kwargs.get("request")
    if request is not None:
        try:
            return str(request.headers.get("content-type", ""))
        except Exception:
            pass
    if isinstance(target, dict):
        if target.get("_content_type"):
            return str(target.get("_content_type"))
        if target.get("content_type"):
            return str(target.get("content_type"))
    return ""


def _extract_urls(obj) -> list[str]:
    found = []
    seen = set()

    def visit(value, depth=0):
        if depth > 6:
            return
        if isinstance(value, str):
            # explicit urls
            for match in re.finditer(r"https?://[^\s<>\"']+", value):
                url = match.group(0).rstrip(".,;:!?")
                if url and url not in seen:
                    seen.add(url)
                    found.append(url)
            # also if the whole value is a url-like
            return
        if isinstance(value, dict):
            for v in value.values():
                visit(v, depth + 1)
            return
        if isinstance(value, (list, tuple, set)):
            for v in value:
                visit(v, depth + 1)
            return

    visit(obj)
    return found


def _flatten_fields(obj) -> dict:
    result = {}

    def visit(prefix, value, depth=0):
        if depth > 6:
            return
        if isinstance(value, dict):
            for key, val in value.items():
                key_text = str(key)
                if key_text.startswith("_"):
                    continue
                if key_text in ("field_limits", "fieldLimits", "total_limit", "totalLimit", "content_type", "contentType", "scope"):
                    continue
                visit(key_text, val, depth + 1)
            return
        if isinstance(value, (list, tuple)):
            for index, val in enumerate(value):
                visit("%s_%d" % (prefix, index), val, depth + 1)
            return
        if value is None:
            return
        result[prefix or "value"] = value

    if isinstance(obj, dict):
        visit("", obj)
    else:
        result["value"] = obj
    if not result:
        result = {"value": obj}
    return result


def _has_file(obj) -> bool:
    def visit(value, depth=0):
        if depth > 6:
            return False
        if isinstance(value, dict):
            for v in value.values():
                if visit(v, depth + 1):
                    return True
            return False
        if isinstance(value, (list, tuple)):
            return any(visit(v, depth + 1) for v in value)
        # file-like
        if hasattr(value, "file") or hasattr(value, "filename"):
            return True
        if isinstance(value, (bytes, bytearray)):
            return True
        if isinstance(value, str) and value.startswith("<file:"):
            return True
        return False

    return visit(obj)


def _extract_text(obj) -> str:
    parts = []

    def visit(value, depth=0):
        if depth > 6:
            return
        if isinstance(value, str):
            parts.append(value)
            return
        if isinstance(value, dict):
            for v in value.values():
                visit(v, depth + 1)
            return
        if isinstance(value, (list, tuple)):
            for v in value:
                visit(v, depth + 1)
            return
        if value is not None:
            parts.append(str(value))

    visit(obj)
    return " ".join(parts)


def _fingerprint(obj) -> str:
    try:
        normalized = json.dumps(obj, sort_keys=True, default=str, ensure_ascii=False)
    except Exception:
        normalized = repr(obj)
    return hashlib.sha256(normalized.encode("utf-8", "replace")).hexdigest()


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def is_safe_url(url: Any) -> tuple[bool, str]:
    if not isinstance(url, str):
        return False, "link_bad_type"
    value = url.strip()
    if not value:
        return True, ""
    if "://" not in value:
        # not a URL
        return True, ""
    try:
        parsed = urllib.parse.urlparse(value)
    except ValueError:
        return False, "link_bad_url"
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return False, "link_bad_scheme"
    host = parsed.hostname
    if not host:
        return False, "link_bad_host"
    if parsed.username or parsed.password:
        return False, "link_credentials"
    lowered = host.lower().strip("[]")
    if lowered in PRIVATE_HOSTS or lowered.endswith((".localhost", ".local", ".internal")):
        return False, "link_loopback"
    # IP literal
    try:
        ip = ipaddress.ip_address(lowered)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False, "link_private_address"
    except ValueError:
        pass
    # DNS resolution check (best effort)
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            addr = info[4][0]
            addr = addr.split("%")[0]
            try:
                ip = ipaddress.ip_address(addr)
                if (
                    ip.is_private
                    or ip.is_loopback
                    or ip.is_link_local
                    or ip.is_reserved
                    or ip.is_multicast
                    or ip.is_unspecified
                ):
                    return False, "link_private_address"
            except ValueError:
                pass
    except Exception:
        pass
    return True, ""


def _pattern_score(text: str) -> tuple[int, dict]:
    score = 0
    scores = {}
    if not text:
        return 0, scores
    for category, weight in (("injection", WEIGHTS["injection"]),):
        pass
    for category in ("injection", "template", "markup", "repeated_junk", "contact_spam", "scam"):
        hits = 0
        for pattern in PATTERNS.get(category, []):
            if re.search(pattern, text):
                hits += 1
        if hits:
            weight = WEIGHTS[category]
            score += weight
            scores[category] = scores.get(category, 0) + weight
    return score, scores


# --------------------------------------------------------------------------- #
# checks
# --------------------------------------------------------------------------- #


def link_check(*args, **kwargs) -> Decision:
    target = _collect_target(args, kwargs)
    urls = kwargs.get("urls")
    if urls is None:
        urls = kwargs.get("url")
    if urls is None:
        urls = _extract_urls(target)
    if isinstance(urls, str):
        urls = [urls]
    if urls is None:
        urls = []
    for url in urls:
        ok, reason = is_safe_url(url)
        if not ok:
            return Decision(
                "deny",
                reason_code=reason or "link_unsafe",
                reason=reason or "link_unsafe",
                code=reason or "link_unsafe",
                score=0,
                scores={},
                message=limits.DENIED_LINE,
                line=limits.DENIED_LINE,
            )
    return Decision("allow", reason_code="ok", reason="ok", code="ok", score=0, scores={})


check_link = link_check
check_links = link_check
validate_link = link_check
validate_url = link_check
check_url = link_check
urls_ok = link_check


def payload_check(*args, **kwargs) -> Decision:
    target = _collect_target(args, kwargs)
    content_type = _get_content_type(kwargs, target)
    fields = _flatten_fields(target)
    field_limits = kwargs.get("field_limits") or kwargs.get("fieldLimits")
    if not field_limits and isinstance(target, dict):
        field_limits = target.get("_field_limits") or target.get("field_limits")
    total_limit = kwargs.get("total_limit") or kwargs.get("totalLimit")
    if not total_limit and isinstance(target, dict):
        total_limit = target.get("_total_limit") or target.get("total_limit")
    try:
        total_limit = int(total_limit) if total_limit else PAYLOAD_TOTAL_MAX
    except (TypeError, ValueError):
        total_limit = PAYLOAD_TOTAL_MAX
    if total_limit <= 0:
        total_limit = PAYLOAD_TOTAL_MAX

    # content type
    if content_type:
        ct = content_type.split(";", 1)[0].strip().lower()
        if ct and ct not in PAYLOAD_ALLOWED_CONTENT_TYPES:
            return Decision(
                "deny",
                reason_code="payload_bad_content_type",
                reason="payload_bad_content_type",
                code="payload_bad_content_type",
                score=0,
                scores={},
                message=limits.DENIED_LINE,
                line=limits.DENIED_LINE,
            )

    # files
    if _has_file(target):
        return Decision(
            "deny",
            reason_code="payload_upload",
            reason="payload_upload",
            code="payload_upload",
            score=0,
            scores={},
            message=limits.DENIED_LINE,
            line=limits.DENIED_LINE,
        )

    # size
    total = 0
    for key, value in fields.items():
        if isinstance(value, (bytes, bytearray)):
            return Decision(
                "deny",
                reason_code="payload_upload",
                reason="payload_upload",
                code="payload_upload",
                score=0,
                scores={},
                message=limits.DENIED_LINE,
                line=limits.DENIED_LINE,
            )
        if not isinstance(value, str):
            value = "" if value is None else str(value)
        cap = PAYLOAD_FIELD_MAX
        if isinstance(field_limits, dict) and key in field_limits:
            try:
                cap = int(field_limits[key])
            except (TypeError, ValueError):
                cap = PAYLOAD_FIELD_MAX
        if cap <= 0:
            cap = PAYLOAD_FIELD_MAX
        if len(value) > cap:
            return Decision(
                "deny",
                reason_code="payload_too_long",
                reason="payload_too_long",
                code="payload_too_long",
                score=0,
                scores={},
                message=limits.TOO_LONG_LINE,
                line=limits.TOO_LONG_LINE,
            )
        total += len(value)
    if total > total_limit:
        return Decision(
            "deny",
            reason_code="payload_too_big",
            reason="payload_too_big",
            code="payload_too_big",
            score=0,
            scores={},
            message=limits.TOO_BIG_LINE,
            line=limits.TOO_BIG_LINE,
        )

    # markup / scripts
    for key, value in fields.items():
        text = value if isinstance(value, str) else ("" if value is None else str(value))
        for pattern in PATTERNS["markup"]:
            if re.search(pattern, text):
                return Decision(
                    "deny",
                    reason_code="payload_markup",
                    reason="payload_markup",
                    code="payload_markup",
                    score=WEIGHTS["markup"],
                    scores={"markup": WEIGHTS["markup"]},
                    message=limits.DENIED_LINE,
                    line=limits.DENIED_LINE,
                )
        for pattern in PATTERNS["injection"]:
            if re.search(pattern, text):
                # payload-level injection is handled by text check; mark light
                pass

    return Decision("allow", reason_code="ok", reason="ok", code="ok", score=0, scores={})


check_payload = payload_check
validate_payload = payload_check
size_check = payload_check


def text_check(*args, **kwargs) -> Decision:
    target = _collect_target(args, kwargs)
    text = _extract_text(target)
    if kwargs.get("text"):
        text = text + " " + str(kwargs.get("text"))
    normalized = _normalize_text(text)

    score, scores = _pattern_score(text)

    # decision
    if score >= DENY_SCORE:
        decision = "deny"
    elif score >= HOLD_SCORE:
        decision = "hold"
    else:
        decision = "allow"

    # reason code: highest weight category
    reason = "ok"
    if scores:
        reason = max(scores.items(), key=lambda item: item[1])[0]
        reason = "text_" + reason

    message = ""
    if decision == "hold":
        message = limits.HELD_LINE
    elif decision == "deny":
        message = limits.DENIED_LINE

    return Decision(
        decision,
        reason_code=reason if decision != "allow" else "ok",
        reason=reason if decision != "allow" else "ok",
        code=reason if decision != "allow" else "ok",
        score=score,
        scores=scores,
        message=message,
        line=message,
    )


check_text = text_check
scan_text = text_check
abuse_check = text_check
score_text = text_check


def behaviour_check(*args, **kwargs) -> Decision:
    target = _collect_target(args, kwargs)
    address = _get_address(kwargs, target)
    session = _get_session(kwargs, target)
    scope = str(kwargs.get("scope") or target.get("scope") or "submission")
    check_duplicate = kwargs.get("check_duplicate", kwargs.get("checkDuplicate", True))

    now = _now_ts()
    dbkey = _dbkey()
    hourly_limit = limits.form_hourly_limit()
    daily_limit = limits.form_daily_limit()

    addr_key = "addr:%s:%s:%s" % (dbkey, scope, address)
    sess_key = "sess:%s:%s:%s" % (dbkey, scope, session)
    fp = _fingerprint(target)
    sub_key = "sub:%s:%s:%s" % (dbkey, scope, fp)

    with _lock:
        # prune
        addr_times = [t for t in _rate.get(addr_key, []) if now - t < RATE_WINDOW_SECONDS]
        sess_times = [t for t in _rate.get(sess_key, []) if now - t < RATE_WINDOW_SECONDS]
        sub_times = [t for t in _submissions.get(sub_key, []) if now - t < DUPLICATE_WINDOW_SECONDS]

        # rate limit per address
        if len(addr_times) >= hourly_limit:
            _rate[addr_key] = addr_times
            _rate[sess_key] = sess_times
            return Decision(
                "deny",
                reason_code="rate_limited",
                reason="rate_limited",
                code="rate_limited",
                score=0,
                scores={},
                message=limits.TOO_MANY_LINE,
                line=limits.TOO_MANY_LINE,
                wait=True,
                retry_after=RATE_WINDOW_SECONDS,
                address=address,
                session=session,
            )
        # rate limit per session
        if session and session != "anonymous" and len(sess_times) >= hourly_limit:
            _rate[addr_key] = addr_times
            _rate[sess_key] = sess_times
            return Decision(
                "deny",
                reason_code="rate_limited",
                reason="rate_limited",
                code="rate_limited",
                score=0,
                scores={},
                message=limits.TOO_MANY_LINE,
                line=limits.TOO_MANY_LINE,
                wait=True,
                retry_after=RATE_WINDOW_SECONDS,
                address=address,
                session=session,
            )
        # daily cap
        addr_day = [t for t in _rate.get(addr_key, []) if now - t < 24 * 3600]
        if len(addr_day) >= daily_limit:
            _rate[addr_key] = addr_times
            _rate[sess_key] = sess_times
            return Decision(
                "deny",
                reason_code="rate_limited",
                reason="rate_limited",
                code="rate_limited",
                score=0,
                scores={},
                message=limits.TOO_MANY_LINE,
                line=limits.TOO_MANY_LINE,
                wait=True,
                retry_after=24 * 3600,
                address=address,
                session=session,
            )

        # duplicate submission -> hold
        if check_duplicate and sub_times:
            # record attempt anyway
            _rate[addr_key] = addr_times + [now]
            _rate[sess_key] = sess_times + [now]
            _submissions[sub_key] = sub_times + [now]
            return Decision(
                "hold",
                reason_code="duplicate_submission",
                reason="duplicate_submission",
                code="duplicate_submission",
                score=WEIGHTS["duplicate_message"],
                scores={"duplicate_submission": WEIGHTS["duplicate_message"]},
                message=limits.HELD_LINE,
                line=limits.HELD_LINE,
                held=True,
                address=address,
                session=session,
            )

        # record
        _rate[addr_key] = addr_times + [now]
        _rate[sess_key] = sess_times + [now]
        _submissions[sub_key] = sub_times + [now]

    # slow-down hint: third attempt and after recorded in scores but not blocking
    slow = False
    if len(addr_times) >= 2:
        slow = True

    return Decision(
        "allow",
        reason_code="ok",
        reason="ok",
        code="ok",
        score=0,
        scores={"slow_down": 1} if slow else {},
        message="",
        line="",
        address=address,
        session=session,
    )


behaviour_check = behaviour_check
behavior_check = behaviour_check
check_behaviour = behaviour_check
check_behavior = behaviour_check
rate_check = behaviour_check


def gate(*args, **kwargs) -> Decision:
    # allow disabling parts for integration safety (still logged)
    run_behaviour = kwargs.pop("run_behaviour", kwargs.pop("run_behavior", True))
    run_behaviour = kwargs.pop("behaviour", run_behaviour)
    run_behaviour = kwargs.pop("behavior", run_behaviour)

    target = _collect_target(args, kwargs)
    address = _get_address(kwargs, target)
    session = _get_session(kwargs, target)
    content_type = _get_content_type(kwargs, target)
    scope = str(kwargs.get("scope") or target.get("scope") or "submission")

    results = []
    lc = link_check(target, urls=kwargs.get("urls") or kwargs.get("url"))
    results.append(("link", lc))
    pc = payload_check(
        target,
        content_type=content_type,
        field_limits=kwargs.get("field_limits") or kwargs.get("fieldLimits"),
        total_limit=kwargs.get("total_limit") or kwargs.get("totalLimit"),
    )
    results.append(("payload", pc))
    tc = text_check(target)
    results.append(("text", tc))
    bc = None
    if run_behaviour:
        bc = behaviour_check(
            target,
            address=address,
            session=session,
            scope=scope,
            check_duplicate=kwargs.get("check_duplicate", kwargs.get("checkDuplicate", True)),
        )
        results.append(("behaviour", bc))

    decision = "allow"
    reason = "ok"
    score = 0
    scores = {}
    held = False
    for name, result in results:
        if result == "deny":
            decision = "deny"
            reason = getattr(result, "reason_code", "ok") or "ok"
            score = getattr(result, "score", 0)
            scores = getattr(result, "scores", {}) or {}
            held = False
            break
        if result == "hold" and decision == "allow":
            decision = "hold"
            reason = getattr(result, "reason_code", "ok") or "ok"
            score = getattr(result, "score", 0)
            scores = getattr(result, "scores", {}) or {}
            held = True

    # message/line
    if decision == "hold":
        message = limits.HELD_LINE
    elif decision == "deny":
        # prefer the failing check's message
        message = ""
        for name, result in results:
            if result == "deny":
                message = getattr(result, "message", "") or getattr(result, "line", "") or limits.DENIED_LINE
                break
        if not message:
            message = limits.DENIED_LINE
    else:
        message = ""

    retry_after = 0
    for name, result in results:
        if result == "deny" and getattr(result, "retry_after", 0):
            retry_after = getattr(result, "retry_after", 0)
            break

    final = Decision(
        decision,
        reason_code=reason,
        reason=reason,
        code=reason,
        score=score,
        scores=scores,
        message=message,
        line=message,
        held=held or decision == "hold",
        allowed=decision == "allow",
        retry_after=retry_after,
        address=address,
        session=session,
    )

    # private log
    try:
        utc = tz.now_utc()
        central = utc.astimezone(tz.CENTRAL_TZ)
        log_line = "%s (Central) | %s (UTC) | submission gate decision=%s reason=%s score=%d address=%s session=%s" % (
            central.isoformat(),
            utc.isoformat().replace("+00:00", "Z"),
            decision,
            reason,
            score,
            address,
            session,
        )
        logger.warning(log_line)
    except Exception:
        pass

    return final


# aliases
check = gate
evaluate = gate
decide = gate
run = gate
assess = gate
review = gate
submission_gate = gate
gate_submission = gate
check_submission = gate


class SubmissionGate:
    gate = staticmethod(gate)
    check = staticmethod(check)
    evaluate = staticmethod(evaluate)
    decide = staticmethod(decide)
    run = staticmethod(run)
    assess = staticmethod(assess)
    review = staticmethod(review)
    submission_gate = staticmethod(submission_gate)
    gate_submission = staticmethod(gate_submission)
    check_submission = staticmethod(check_submission)
    link_check = staticmethod(link_check)
    payload_check = staticmethod(payload_check)
    text_check = staticmethod(text_check)
    behaviour_check = staticmethod(behaviour_check)
    behavior_check = staticmethod(behaviour_check)
    reset = staticmethod(reset)


Gate = SubmissionGate
SubmissionGateClass = SubmissionGate


__all__ = [
    "Decision",
    "SubmissionGate",
    "Gate",
    "gate",
    "check",
    "evaluate",
    "decide",
    "run",
    "assess",
    "review",
    "submission_gate",
    "gate_submission",
    "check_submission",
    "link_check",
    "check_link",
    "check_links",
    "validate_link",
    "validate_url",
    "check_url",
    "urls_ok",
    "payload_check",
    "check_payload",
    "validate_payload",
    "size_check",
    "text_check",
    "check_text",
    "scan_text",
    "abuse_check",
    "score_text",
    "behaviour_check",
    "behavior_check",
    "check_behaviour",
    "check_behavior",
    "rate_check",
    "is_safe_url",
    "reset",
    "_reset",
    "clear",
    "reset_state",
]

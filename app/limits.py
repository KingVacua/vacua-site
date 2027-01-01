"""Limits for the public forms. Change the default numbers here."""

import os

from app.content import CONTENT

# One email address may make this many signup attempts in this many seconds.
SIGNUP_LIMIT = 5
SIGNUP_WINDOW_SECONDS = 10 * 60

# Signup answers: how the visitor found the site and their age.
FOUND_OPTIONS = CONTENT["home"]["signup"]["found_options"]
FOUND_MAX_LENGTH = 80
SIGNUP_AGE_MIN = 1
SIGNUP_AGE_MAX = 120

# One signup POST body may be this many bytes.
MAX_SIGNUP_BODY_BYTES = 4096

# One email address may make this many request attempts in this many seconds.
REQUEST_LIMIT = 5
REQUEST_WINDOW_SECONDS = 10 * 60

# One client address may make this many request attempts in this many seconds.
REQUEST_ADDRESS_LIMIT = 5
REQUEST_ADDRESS_WINDOW_SECONDS = 10 * 60

# One client address or email may hold this many unconfirmed waitlist rows.
MAX_UNCONFIRMED_WAITLIST_PER_ADDRESS = 10
MAX_UNCONFIRMED_WAITLIST_PER_EMAIL = 1

# Stored service request caps per client address, per email and in total.
MAX_REQUESTS_PER_ADDRESS = 10
MAX_REQUESTS_PER_EMAIL = 10
MAX_STORED_REQUESTS = 100

# One email address may get this many confirmation mails in this many seconds.
CONFIRM_MAIL_LIMIT = 1
CONFIRM_MAIL_WINDOW_SECONDS = 10 * 60

# A repeat of the same email and repository in this window sends no new mail.
REQUEST_MAIL_WINDOW_SECONDS = 10 * 60

# One request POST body may be this many bytes.
MAX_REQUEST_BODY_BYTES = 2048

# One address may make this many bad owner token tries in this many seconds.
OWNER_TRY_LIMIT = 10
OWNER_TRY_WINDOW_SECONDS = 15 * 60

# Form and mail limits can be changed with environment settings.
DEFAULT_FORM_HOURLY_LIMIT = 2
DEFAULT_FORM_DAILY_LIMIT = 10
DEFAULT_MAIL_HOURLY_LIMIT = 20
DEFAULT_FORM_MIN_SECONDS = 2
FORM_HOUR_SECONDS = 60 * 60
FORM_DAY_SECONDS = 24 * 60 * 60
MAIL_HOUR_SECONDS = 60 * 60


# Settings accept only whole positive ASCII numbers up to these limits.
# A bad or very large setting falls back to the safe default.
MAX_LIMIT_SETTING = 100_000
MAX_FORM_MIN_SECONDS = 86_400

# What the service does not do. The limits page shows these lines as written.
SERVICE_LIMITS = (
    "No new features. I do not build new automation or add features to your repository.",
    "No product choices. You decide what your product does.",
    "No secrets handling. I do not ask for secrets, store them or handle secret values.",
    "No access to your data beyond what you send me.",
    "No guarantee of green checks during third-party outages.",
    "No work outside the repository you name.",
)

# Service promises that the FAQ repeats. Keep each line in step with the site copy.
SERVICE_PROMISES = (
    "A scan reads the automation files in one repository and finds problems you can fix. Covered checks are listed in the report you receive.",
    "There is no set time for a fix.",
    "Fixes are sent as small changes you review and accept.",
    "Each month you get a new report with the same checks and a list of new findings.",
    "When a check keeps failing, it stays on the list.",
    "I do not promise green checks during a third-party outage.",
    "The request form asks for your name, your email and the repository address, plus one optional line.",
    "Do not send secrets or access details.",
    "I reply by email to the address you give me.",
    "The price is one flat monthly fee for each repository.",
    "The site takes no payment.",
    "I reply by email with the next step and a payment link.",
    "{cancel} Send a note and I stop the watch for that repository.",
    "Only automation files that the scan finds and you accept are changed.",
    "A month of watching is 30 days for one repository.",
    "New breaks found in that period are fixed the same way.",
    "If a finding involves a secret, I tell you the file and line to check without seeing the value.",
)

# One month of watching covers one repository for this many days.
WATCH_PERIOD_DAYS = 30
WATCH_REPOSITORY_COUNT = 1


def _positive(raw: str, default: int, maximum: int = MAX_LIMIT_SETTING) -> int:
    if not isinstance(raw, str):
        return default
    text = raw.strip()
    if not text or not text.isascii() or not text.isdigit():
        return default
    if len(text) > 6:
        return default
    try:
        value = int(text)
    except ValueError:
        return default
    if value <= 0 or value > maximum:
        return default
    return value


def form_hourly_limit() -> int:
    raw = os.environ.get("VACUA_FORM_HOURLY_LIMIT", "2")
    return _positive(raw, DEFAULT_FORM_HOURLY_LIMIT)


def form_daily_limit() -> int:
    raw = os.environ.get("VACUA_FORM_DAILY_LIMIT", "10")
    return _positive(raw, DEFAULT_FORM_DAILY_LIMIT)


def mail_hourly_limit() -> int:
    raw = os.environ.get("VACUA_MAIL_HOURLY_LIMIT", "20")
    return _positive(raw, DEFAULT_MAIL_HOURLY_LIMIT)


def form_min_seconds() -> int:
    raw = os.environ.get("VACUA_FORM_MIN_SECONDS", "2")
    return _positive(raw, DEFAULT_FORM_MIN_SECONDS, MAX_FORM_MIN_SECONDS)


# Maximum number of characters in each form field, after stripping spaces.
EMAIL_MAX_LENGTH = 254
SIGNUP_SOURCE_MAX_LENGTH = 100
REQUEST_NAME_MAX_LENGTH = 100
REQUEST_EMAIL_MAX_LENGTH = 254
REQUEST_REPOSITORY_MAX_LENGTH = 300
REQUEST_NOTE_MAX_LENGTH = 500
PRODUCTION_NAME_MAX_LENGTH = 80
PRODUCTION_SUMMARY_MAX_LENGTH = 160
PRODUCTION_TAGS_MAX_LENGTH = 120
PRODUCTION_LINK_MAX_LENGTH = 300

TOO_MANY_LINE = CONTENT["responses"]["too_many"]
TOO_BIG_LINE = CONTENT["responses"]["too_big"]
TOO_LONG_LINE = CONTENT["responses"]["too_long"]
BAD_FORM_LINE = CONTENT["responses"]["bad_form"]
OWNER_WAIT_LINE = CONTENT["responses"]["owner_wait"]
REQUEST_TOO_MANY_LINE = CONTENT["services"]["errors"]["too_many"]
REQUEST_TOO_BIG_LINE = CONTENT["services"]["errors"]["too_big"]
REQUEST_TOO_LONG_LINE = CONTENT["services"]["errors"]["too_long"]
REQUEST_BAD_FORM_LINE = CONTENT["services"]["errors"]["bad_form"]
HELD_LINE = "We will look at this."
HELD_MESSAGE = HELD_LINE
HOLD_LINE = HELD_LINE
HELD_RESPONSE = HELD_LINE
DENIED_LINE = "That submission is not allowed."
DENY_LINE = DENIED_LINE

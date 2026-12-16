"""Limits for the public signup form. Change the numbers in one place here."""

from app.content import CONTENT

# One email address may make this many signup attempts in this many seconds.
SIGNUP_LIMIT = 5
SIGNUP_WINDOW_SECONDS = 10 * 60

# One signup POST body may be this many bytes.
MAX_SIGNUP_BODY_BYTES = 4096

TOO_MANY_LINE = CONTENT["responses"]["too_many"]
TOO_BIG_LINE = CONTENT["responses"]["too_big"]
BAD_FORM_LINE = CONTENT["responses"]["bad_form"]

"""Limits for the public signup form. Change the numbers in one place here."""

# One email address may make this many signup attempts in this many seconds.
SIGNUP_LIMIT = 5
SIGNUP_WINDOW_SECONDS = 10 * 60

# One signup POST body may be this many bytes.
MAX_SIGNUP_BODY_BYTES = 4096

TOO_MANY_LINE = "Too many tries. Wait a few minutes and try again."
TOO_BIG_LINE = "That signup is too big. Send it again with just your email."
BAD_FORM_LINE = "That signup form is not valid. Send it again with your email."

# Privacy

The site has no accounts and no sign-in. It takes no payments and stores
no card or bank details.

## Request signals (first-party, cookie-free)

The site records, for each request: the path, the time in Minneapolis time
with UTC beside it, the status code, the referrer host only (never a full
URL), a coarse country, and whether the visitor looked like a known bot.
It does not store IP addresses, cross-site ids, or personal data. These
counts live in the same database as the waitlist and survive a restart.
They are used only to find useful pages to add or fix.
"""
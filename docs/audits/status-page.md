# Private audit status page

Each accepted service request gets one long random status key. The customer
link is `GET /status/<key>`. The page lets a customer see where an audit stands
without sending a mail to Jermont.

The tests are in `tests/test_status_page.py`. They use a local SQLite store and
the log mail provider only. No real mail is sent and no outside service is
called.

## Key creation and storage

- At request creation, `tokens.make_status_key()` makes one key from 32 random
  bytes with `secrets.token_urlsafe(32)` (43 URL-safe characters).
- The raw key exists only in the customer mail link. The store keeps only
  `tokens.fingerprint(key)`, its SHA-256 hex digest, in
  `service_requests.status_key_hash`.
- The key is never written to the database, an application log, an access log,
  a public page or the request form answer. Access log lines redact
  `/status/<key>` to `/status/[redacted]`, and mail failure logs also remove
  status paths.
- The backup and roundtrip tools leave `status_key_hash` out, like the waitlist
  token fields.

## Page content

`GET /status/<key>` shows only:

- the repository name only (the last path part, with any `.git` suffix and any
  owner, host or web address removed),
- one short status word: `Not started`, `Queued`, `Running`, `Ready` or
  `Failed`,
- the UTC day the row last changed (`audit_updated_at`, or `created_at` when
  the audit has not changed yet),
- when the status is `Ready`, one link to the saved report address.

It shows no owner name, email address, note, owner note, run link, failure
reason, request number, other customer's data or status key. The page uses the
shared stylesheet, header, nav, main landmark, skip link and footer, with no
JavaScript and no outside assets. `scripts/a11y_check.py` and
`scripts/check_phone_layout.py` include the status page. Its responses carry
`Cache-Control: no-store` and `X-Robots-Tag: noindex, nofollow`.

## Not-found behaviour

A wrong key, a missing key (`/status` or `/status/`), an old row with no stored
key, a revoked key (a changed or cleared hash), an unknown request and a store
error all return the same plain 404 page as any unknown path. The page never
hints that a key exists. A slow or down store is caught and turned into that
same plain page, with no stack trace or driver text.

Old rows with no key are never given one. The audit poll only changes audit
fields, so a later poll does not create a status key or status link mail for an
old row.

## One status link mail

When a human-checked request is accepted and stored, the app calls
`status.send_link_once()`. It checks `status_link_mailed_at`, compares the
stored hash with the new key's hash in constant time, then uses
`emailer.send_status_link()` through the existing emailer. The timestamp
`service_requests.status_link_mailed_at` is saved only after the mail goes out.
A later call for the same row returns without sending. If mail is not
configured, the hourly cap is reached or the provider fails, the link is not
sent and the time stays empty.

The status link is never added to a public page or to the public request form
answer. Existing public pages and copy do not change.

## Store columns

| Column | Meaning |
| --- | --- |
| `status_key_hash` | SHA-256 hex digest of the status key; empty for old rows and never filled by the poll. |
| `status_link_mailed_at` | Time the one status link mail went out; null until then. |

Both columns are added by the SQLite and Postgres schema setup for older
stores. Backups exclude `status_key_hash`, while `status_link_mailed_at` is
kept with the other audit fields.

# DNS guide and checker audit

Date: 2026-12-20.

Audit of `docs/DNS.md`, `scripts/dns_check.py`, the not-pointed wording in
`scripts/live_watch.py`, and their tests. Public pages, public copy, canon
text, the price, and Jermont's Render settings were not changed. No domain,
DNS record, or deployment setting was changed. No workflow file was changed.

## What the DNS guide covers

`docs/DNS.md` is a phone walkthrough for `vacuainterval.com` at iFreeDomains.
It tells Jermont to add the domain in Render **Custom Domains** first, then
open iFreeDomains **My Domains → Manage Domain → Management Tools →
Nameservers** (use default nameservers) and **Manage iFreeDomains DNS**.

- **Case A** uses the records Render shows: the record type, the name field,
  the value field, and the place to delete an old parking record, `AAAA`
  record, or redirect.
- **Case B** keeps iFreeDomains DNS and adds only the apex `A` record
  (`216.24.57.1`) and the `www` `CNAME` record
  (`vacua-site.onrender.com`).
- When iFreeDomains has no DNS editor, it gives two ways out: ask support with
  a paste-ready plain message, or move nameservers to Cloudflare free with
  phone steps and the DNS-only Cloudflare records.
- It says not to judge the result by eye and tells Jermont to run
  `python scripts/dns_check.py` until both lines say `correct`.

## What the checker covers

`scripts/dns_check.py` asks Cloudflare's public DNS-over-HTTPS endpoint for
`vacuainterval.com` and `www.vacuainterval.com`. It needs no local DNS setup.
It prints one plain line per name with what it found and what it should be, and
exits non-zero until both names are correct.

- It names `no record yet`, `registrar parking page`, and `wrong address`
  plainly.
- It accepts an apex `A` of `216.24.57.1` or a `CNAME`/`ALIAS` to the Render
  target, and a `www` `CNAME` to the Render target.
- The expected Render target is read from `DEPLOY.md`, so the checker and the
  deploy guide cannot drift apart.
- `--json` prints the same result as machine-readable JSON.
- DNS failures, oversized or bad answers and resolver errors become plain
  lines with no traceback or echoed secret.

## Live watch wording

`scripts/live_watch.py` now puts this plain line in the health-failure issue:
`The domain is not pointed at the site yet, see docs/DNS.md.` The existing
`Site page did not answer:` title and page issue body remain separate for a
real public-page failure.

## How it was tested

New tests in `tests/test_dns_check.py` use a fake resolver only and cover:

- correct `A` and correct `CNAME`;
- parking page (by CNAME host and by parking IP);
- no record yet (NXDOMAIN and empty answer);
- wrong address;
- one name right and one name wrong;
- `--json` output;
- the target read from `DEPLOY.md`;
- resolver failure without traceback or echoed secrets.

`tests/test_live_watch.py` adds a test that the not-pointed issue carries the
plain `docs/DNS.md` line and does not look like a page-failure issue.
`tests/test_live_watch.py` also checks that a page-failure issue keeps its
different line and does not carry the DNS line.

## Risk left

- The checker only reads public DNS; it cannot verify the Render dashboard
  custom-domain status or the TLS certificate. Jermont still taps **Verify** in
  Render.
- Parking detection uses common parking host names and addresses, including
  iFreeDomains's own hosting addresses. A previously unknown parking provider
  may show as `wrong address` instead of `registrar parking page`, but it still
  exits non-zero and shows the address to fix.
- The checker expects the Render service the deploy guide names. If the
  Render service is renamed, `DEPLOY.md` and the Render custom-domain target
  must be updated together.
- DNS propagation can take minutes to hours; the checker is expected to fail
  non-zero until the records are live.

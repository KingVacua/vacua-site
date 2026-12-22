# Site funnel check (S37)

A real-browser proof of the whole buyer path: from a public page, through the
one request call to action, to a saved request that shows on `/owner`, to the
mail the visitor gets. The same run also proves the signup confirmation mail
and its removal link.

## What a buyer does

1. Open `/`.
2. Find the one call to action, "Request a scan", and follow it to
   `/services#request`.
3. Fill the request form with a name, an email address at the fixture domain
   `example.com`, the repository address and one plain problem line.
4. Answer the person check and send the form.
5. Read the page answer: "Thank you. Your request is saved. I reply by email
   with the next step."
6. The owner opens `/owner?token=...` and sees the name, problem text and time.
7. The visitor gets a confirmation mail and a private status link mail.

The same request call to action is also followed from `/sample-report` and
`/fix/actions-billing-limit`, so every entry point is proven. The signup form
on `/` is used once to prove the confirmation mail, the confirm link and the
removal link.

## What it proves

- `PASS entry /:` the one call to action led to `/services#request` and the form answered with its sent line.
- `PASS entry /sample-report:` the one call to action led to `/services#request` and the form answered with its sent line.
- `PASS entry /fix/actions-billing-limit:` the one call to action led to `/services#request` and the form answered with its sent line.
- `PASS empty fields:` empty name, email and repository were refused and stored nothing.
- `PASS bad email:` a bad email was refused with HTTP 400 and stored nothing.
- `PASS request mail:` owner notices and visitor confirmations for 3 entry points reached the file mailer with real bodies and correct subjects.
- `PASS signup confirmation mail:` the file mailer got the right subject, a real body and an absolute confirm link.
- `PASS removal link:` one use showed "You are off the list." and removed the signup address from the waitlist.
- `PASS request stored:` all 3 requests are stored once in the temporary SQLite file.
- `PASS owner page:` the token opened `/owner` and showed each name, problem text and time.
- `PASS page status:` no page threw a 500 on this run.
- `PASS response time:` every page and form answer took under 2 seconds on this machine.

The run uses a free local port, a temporary SQLite file and the file mailer
(the log provider, never Resend). It sends no real mail and touches no real
store.

## What the check refuses

The check prints one plain `FAIL` line per fault and exits non-zero when any
fault is found:

- `form accepted an empty field`
- `form accepted a bad email`
- `form sent no mail`
- `a link in the mail is not absolute`
- `removal link did not remove`
- `owner page did not show the request`
- `request stored twice on a double submit`
- `any page threw a 500`
- `any page took over 2 seconds to answer on this machine`

It also fails on a wrong mail subject, a missing real body, a wrong recipient,
a confirm link that does not confirm, an owner token shown in the page body,
and a signup address still on the owner page after the removal link.

## What the pass found and fixed

- Real browser form posts failed with HTTP 403. With `Referrer-Policy:
  no-referrer`, Chromium sends `Origin: null` for a same-origin form post, and
  the same-origin guard refused it. The guard now accepts `Origin: null` only
  when the browser-set `Sec-Fetch-Site` header is `same-origin`. A crafted
  request with `Origin: null` and no fetch metadata header is still refused.
- A double submit stored the request twice. The request form now carries one
  hidden per-render `form_nonce`, and the server accepts that nonce only once.
  Existing repeat posts without the nonce stay under the existing limits.
- The owner request list showed only the date. It now shows the time too, for
  example `2026-12-22 15:30 UTC`.
- No empty-field, bad-email, mail, link, removal, owner-visibility, 500 or slow
  page fault was found.

The change adds a hidden field to the request form, no asset and no JavaScript.
The public page, stylesheet and image byte budgets stay as they are.

## Break tests

`tests/test_funnel_check.py` copies the repo to a temporary folder for each
break, like the other rehearsal breaks:

- break the file mailer so no mail is handed over, then require
  `FAIL form sent no mail:` and a non-zero exit;
- disable the one-time form nonce so a double submit stores two rows, then
  require `FAIL request stored twice on a double submit:` and a non-zero exit.

The clean-tree test runs the real command and requires every `PASS` proof line
and the summary line.

## Run it again

From the repo root:

```sh
python scripts/funnel_check.py
```

The check needs Playwright Chromium or a local Chrome or Chromium, the same as
`scripts/visual_check.py`. It prints one PASS line per proof, or one FAIL line
per fault, and one summary line. It exits 0 only when every proof passes.

# Mail

The site uses [Resend](https://resend.com) for mail.

## Provider and limits

- Resend has a free tier: 3,000 mails a month and 100 mails a day. It needs no card.
- One signup sends one confirmation mail. A service request sends one owner notice and one visitor receipt.
- One email address may get one confirmation mail in 10 minutes. A faster resend gets a plain wait line and no mail.
- The owner digest runs daily at 13:17 UTC via `.github/workflows/owner-digest.yml` and can still be run by hand.
- The site sends no mail for a repeat service request with the same email and repository inside 10 minutes.
- The app sends no more than `VACUA_MAIL_HOURLY_LIMIT` mails in one hour (default 20). When the cap is reached, the entry is saved and the owner page says `mail not sent`.

## Sender

`VACUA_EMAIL_SENDER` must be an exact address or domain verified in Resend. If you use a domain, add the DNS records Resend shows and wait for verification. An unverified sender or domain is refused by Resend.

Set `VACUA_REQUEST_EMAIL` to the inbox for service requests. If it is empty, notices go to `VACUA_EMAIL_SENDER`.

## Prove delivery

Set `VACUA_EMAIL_SENDER` and `RESEND_API_KEY` in your shell first. Leave `VACUA_EMAIL_PROVIDER` as `resend` or empty. Run the test script with your own address:

```sh
python scripts/send_test_mail.py your-address@example.com
```

A good answer is:

```text
Accepted: yes
Message id: <id>
Status code: 200
```

A refusal prints `Accepted: no`, the provider message and the status code. Run the command once and read the answer. It does not retry.

A missing or bad setting or address prints one `Error:` line and sends no mail. The script accepts only the `resend` provider, limits the provider answer size and hides addresses, keys and database paths in errors. See `docs/audits/live-checks-hardening.md` for the live check audit.

## What a failure looks like to a visitor

A visitor never sees a mail error or provider message.

- Signup: the page says **Saved, not confirmed.** and **I could not send the email. Try again later.**
- Service request: the visitor still sees the normal one-line answer. The request stays saved.
- The app log has one line with the kind of mail that failed, the provider message, the status code, and `[address]` or `[key]` in place of private values.

## Where to change settings

Change live values in the Render dashboard: **vacua-site** service, then **Environment**. Keep `RESEND_API_KEY` secret. Do not commit it. Local runs use your shell or `.env` values.

| Setting | What it changes |
| --- | --- |
| `VACUA_EMAIL_PROVIDER` | Mail provider. Use `resend` for live mail and `log` for local runs. |
| `VACUA_EMAIL_SENDER` | Address mail comes from. Must be verified in Resend. |
| `RESEND_API_KEY` | Resend API key. Keep it secret. |
| `VACUA_REQUEST_EMAIL` | Inbox for service request notices. Empty uses `VACUA_EMAIL_SENDER`. |
| `VACUA_BASE_URL` | Public site address used in links in mail. |
| `VACUA_EMAIL_LOG` | File path for the local log mailer. Empty prints log lines. |
| `VACUA_MAIL_HOURLY_LIMIT` | Most mails the app sends in one hour. Default 20. |

The code is in `app/emailer.py`. The blueprint is `render.yaml`.

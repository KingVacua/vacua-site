# VacuaInterval site

The public page for the VacuaInterval universe: the graphic novel and the co-op
game, Rift Wardens. It has one job: collect emails for the first pages and the
first playtest.

No accounts and no payments yet. This is the first slice.

## What it does

- `GET /` — the page, with three cards, the canon panel, and the signup form.
- `POST /join` — checks the email, saves it **unconfirmed**, and sends one mail
  with one signed link.
- `GET /confirm?token=…` — checks the link and marks the address confirmed.
- `GET /healthz` — says the app is alive, whether the list is connected,
  whether the mail sender is set, and whether the signing key is set. It never
  shows a key value.
- `GET /robots.txt` — allows crawlers.

One table: `waitlist(email primary key, source, created_at, confirmed_at,
token_hash, token_expires_at, token_sent_at)`. The app makes it on first use,
and adds the last four columns to an older table.

## How the list works

1. A signup saves the address as unconfirmed and mails one link.
2. The link is signed and expires after 48 hours. A guessed or edited link
   confirms nothing.
3. Only a confirmed address is on the list. The page count counts confirmed
   rows only.
4. A second signup of the same address changes nothing:
   - already confirmed: no mail, the page says so;
   - unconfirmed and the link is still in date: no second mail, the page says
     to open the earlier mail;
   - unconfirmed and the link expired: one new mail.

The app starts without a database. Then the page still loads, and the form says
the list is not connected. It never says it saved an address when it did not.

The app also starts without a mail sender or a signing key. Then the address is
still saved as unconfirmed, the page says the sender is not connected yet, and
nothing claims a mail went out.

## What the page says

| After | The page says |
| --- | --- |
| a signup that sent the mail | Check your email. (never "you are on the list") |
| a second signup, link still in date | Check your email. Open the link in the mail I sent earlier. |
| a signup with no sender or no signing key | Saved, not confirmed. The mail sender is not connected yet, so no email went out. |
| a signup where the mail service failed | Saved, not confirmed. I could not reach the mail service, so no email went out. |
| a good confirm link | Your address is confirmed. |
| a second signup of a confirmed address | You are on the list. That address was already confirmed. Nothing changed. |
| an expired link | That link has expired. Sign up again to get a new one. |
| a guessed or edited link | That link is not valid. |
| no database | The list is not connected yet. |

## Canon panel

The page can show one character, one action and one image slot. The text comes
from `app/data/canon_panel.json`, a copy of one file in
[VacuaInterval-Canon](https://github.com/KingVacua/VacuaInterval-Canon), with
the source file and commit named in the data. Story facts are never written in
this repo. When the file is missing, the panel does not show and the page still
loads. See `app/data/README.md`.

## Environment variables

| Key | What it does |
| --- | --- |
| `DATABASE_URL` | the Postgres address. Missing: the list is off, the page still loads. |
| `VACUA_EMAIL_SENDER` | the address the confirmation mail comes from. |
| `RESEND_API_KEY` | the key for the mail provider. |
| `VACUA_SECRET_KEY` | 16+ characters, signs the confirm links. Keep it secret. |
| `VACUA_BASE_URL` | the public address used in links, for example `https://vacua-site.onrender.com`. |

The mail provider sits behind `app/emailer.py`. To swap Resend for another
provider, write one function there and set `VACUA_EMAIL_PROVIDER`.

## Run it here

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8099
```

Open http://localhost:8099. Without `DATABASE_URL` the form answers
"the list is not connected yet". That is correct, not a fault. To see the whole
flow locally, set `DATABASE_URL` and `VACUA_SECRET_KEY`, and read the confirm
link from the app log instead of a mailbox.

The signup end-to-end tests use a temporary SQLite file and need no database
service or secrets: `.venv/bin/python -m pytest tests/test_signup_e2e.py -q`.

## Run it with a database

```sh
export DATABASE_URL="postgresql://user:pass@host:5432/vacua"
.venv/bin/uvicorn app.main:app --port 8099
```

## Deploy

`render.yaml` is a Render blueprint. It makes one web service and one Postgres
database, and it gives the service the database address as `DATABASE_URL`.

The full go-live runbook is in [DEPLOY.md](DEPLOY.md): what to click, which
variables to set, how to read the health check, and how to sign up once for
real.

Free Render Postgres expires. Move to a paid plan before you tell people about
the list.

## Next steps, in order

1. Add a payment page. Stripe Checkout with one plan is enough for the first
   paying customer.
2. Copy a canon entry into `app/data/canon_panel.json` once the Canon repo has
   an approved character.

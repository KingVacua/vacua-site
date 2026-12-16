# Go live

Short and exact. Do these in order. Nothing here costs money until step 8.

## 1. Apply the blueprint in Render

1. Open <https://dashboard.render.com/blueprints>.
2. Click **New Blueprint Instance**.
3. Pick the repo `KingVacua/vacua-site`. Branch `main`.
4. Click **Apply**.
5. Render makes two things from `render.yaml`: the web service `vacua-site`
   and the free Postgres `vacua-waitlist`. `DATABASE_URL` is filled in for
   you.

Wait until the web service says **Live**.

## 2. Set the environment variables

When you applied the blueprint, Render asked for three values. Fill them:

| Key | Value | Why |
| --- | --- | --- |
| `VACUA_EMAIL_SENDER` | the address the mail comes from, for example `hello@yourdomain.com` | the sender line of the confirmation mail |
| `RESEND_API_KEY` | your Resend API key | lets the app send the mail |
| `VACUA_BASE_URL` | `https://vacua-site.onrender.com` with your real service name | the link in the mail points here |

Two more are made for you:

- `DATABASE_URL` — the blueprint fills it from the Postgres database.
- `VACUA_SECRET_KEY` — Render makes a random value and never shows it. It signs
  the confirm links. If you prefer your own, paste 64 hex characters made by
  `python3 -c "import secrets;print(secrets.token_hex(32))"`.

To change any of them later: open the web service, then **Environment**.

Do not paste any of these values into this repo, a commit, or a chat.

Resend needs a verified domain, or a verified single sender address, before it
will send from `VACUA_EMAIL_SENDER`. Set that up in the Resend dashboard.

Save. Render redeploys on its own.

## 3. Read the health check

```sh
curl -s https://vacua-site.onrender.com/healthz
```

You want an HTTP 200 answer with:

```text
ok
```

If a required setting is missing, the app stops at start. The Render log shows
one line that names the missing setting, for example
`missing required setting: DATABASE_URL`.

An HTTP 503 answer with `database unavailable` means the app is up but the
database is not answering. Check `DATABASE_URL` and the Postgres service.

The check never shows a connection string or a key.

## 4. Run the live smoke check

From the repo, run:

```sh
python scripts/smoke_live.py https://vacua-site.onrender.com
```

It checks the live site in order and prints one line per step:

- `PASS Address answers` — the live address answers.
- `PASS Health path` — `/healthz` answers 200 with `ok`.
- `PASS Signup page` — the signup page loads with its form.
- `PASS Test signup` — a reserved test address is accepted and gives a removal link.
- `PASS Leave link` — the removal link removes the test row.

The default test address is random, like `smoke+a1b2@example.com`.
Use `--email smoke+test@example.com` to choose a test address.
The script refuses any address that is not clearly a test address.
If you control a test domain later, add it to `RESERVED_DOMAINS` in `scripts/smoke_live.py`.
Use `--dry-run` to check the first steps without posting a signup.

When every line starts with `PASS`, the live site works.

If a line starts with `FAIL`, it names the step and the reason:

- `FAIL Address answers` — the site did not answer. Check the address and wait until Render says **Live**.
- `FAIL Health path` — `/healthz` did not answer 200 with `ok`. Check the Render log, `DATABASE_URL`, and the Postgres service.
- `FAIL Signup page` — the page did not load or has no signup form. Check the Render log and the deploy.
- `FAIL Test signup` — the test signup was refused or failed. For a refused address, let the script make one or use `--email smoke+...@example.com`. For a failed signup, check `VACUA_EMAIL_SENDER`, `RESEND_API_KEY`, and `VACUA_BASE_URL`.
- `FAIL Leave link` — the removal link did not work. Check the Render log and that the database is still up.

## 5. Sign up once for real

1. Open the page. Enter your own address. Click **Join the list**.
2. The page says **Check your email.**
3. Open the mail. Click the link once.
4. The page says **Your address is confirmed.**
5. Read the row:

   ```sql
   select email, created_at, confirmed_at, token_hash
   from waitlist order by created_at desc limit 5;
   ```

   You want your address with `confirmed_at` filled and `token_hash` empty.

6. Sign up again with the same address. The page says you are already on the
   list. No second mail arrives.

## 6. Export a copy of the list

The waitlist lives in one database. Export a copy by hand after a signup burst
and before any host change. There is no automatic schedule.

Set `DATABASE_URL` to the same value the app uses, then run:

```sh
python scripts/export_waitlist.py exports waitlist-2026-12-16.csv
```

The command writes one row for each confirmed person and prints only the row
count and the file path. It never prints an email address.

- It refuses a path outside `exports`.
- It refuses to replace an existing file unless you pass `--overwrite`.
- A relative output name is joined to the `exports` folder.

The CSV holds email addresses, so it is personal data. Keep it private and off
the public repo. Store copies in a private folder on your computer or in private
storage you control. Do not upload it to a public place.

## 7. Check the canon panel (optional)

The panel shows only when `app/data/canon_panel.json` exists. See
`app/data/README.md`. The Canon repo has no approved character yet, so the
panel is off today.

## 8. Before you share the link

- Replace the marked contact address and domain in `app/content.py` (`contact.address` and `site.domain`), then run `python scripts/launch_check.py` until it passes.
- Set `VACUA_BASE_URL` to the real domain, for example `https://vacuainterval.com`.

**The free Render Postgres expires.** Free databases are deleted about 30 days
after creation. Move `vacua-waitlist` to a paid plan before you share the page
or the list is lost, confirmed rows included.

Then share the URL.

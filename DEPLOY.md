# Go live

Short and exact. Do these in order. Nothing here costs money until step 6.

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

You want:

```json
{"ok":true,"waitlist":true,"email":true,"signing":true,"ready":true}
```

Read it field by field:

- `waitlist` — false means `DATABASE_URL` is missing or wrong. The page still
  loads, but no address is saved.
- `email` — false means `VACUA_EMAIL_SENDER` or `RESEND_API_KEY` is missing.
  Signups are saved as unconfirmed and no mail goes out.
- `signing` — false means `VACUA_SECRET_KEY` is missing or shorter than 16
  characters. No confirm link can be made or checked.
- `ready` — true only when all three are true. This is the field to watch.

The check never shows a key. It shows only whether one is set.

## 4. Sign up once for real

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

## 5. Check the canon panel (optional)

The panel shows only when `app/data/canon_panel.json` exists. See
`app/data/README.md`. The Canon repo has no approved character yet, so the
panel is off today.

## 6. Before you share the link

**The free Render Postgres expires.** Free databases are deleted about 30 days
after creation. Move `vacua-waitlist` to a paid plan before you share the page
or the list is lost, confirmed rows included.

Then share the URL.

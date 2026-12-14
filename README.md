# VacuaInterval site

The public page for the VacuaInterval universe: the graphic novel and the co-op
game, Rift Wardens. It has one job: collect emails for the first pages and the
first playtest.

No accounts and no payments yet. This is the first slice.

## What it does

- `GET /` — the page, with three cards and the signup form.
- `POST /join` — checks the email, saves one row in Postgres, returns to the page.
- `GET /healthz` — says the app is alive, and whether the waitlist is wired up.
- `GET /robots.txt` — allows crawlers.

One table: `waitlist(email primary key, source, created_at)`. The app makes it
on first use. A second signup with the same email changes nothing.

The app starts without a database. Then the page still loads, and the form says
the list is not connected. It never says it saved an address when it did not.

## Run it here

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8099
```

Open http://localhost:8099. Without `DATABASE_URL` the form answers
"the list is not connected yet". That is correct, not a fault.

## Run it with a database

```sh
export DATABASE_URL="postgresql://user:pass@host:5432/vacua"
.venv/bin/uvicorn app.main:app --port 8099
```

## Deploy

`render.yaml` is a Render blueprint. It makes one web service and one Postgres
database, and it gives the service the database address as `DATABASE_URL`.

1. Push this repo to GitHub. Done: `KingVacua/vacua-site`.
2. In Render: New → Blueprint, pick this repo, apply.
3. Check `https://<service>.onrender.com/healthz` shows `{"ok": true, "waitlist": true}`.
4. Sign up once with your own address, then read the row:

   ```sql
   select email, source, created_at from waitlist order by created_at desc limit 5;
   ```

Free Render Postgres expires. Move to a paid plan before you tell people about
the list.

## Next steps, in order

1. Send a confirmation mail. Today the page only promises "no other mail".
2. Add a payment page. Stripe Checkout with one plan is enough for the first
   paying customer.
3. Copy the canon into the page: one character, one faction, one panel. Facts
   come from `VacuaInterval-Canon`, never from this repo.

# Go live

Do these in order. One action per step. Do not paste any setting into the repo,
a commit, or a chat.

**Free Render Postgres expires.** Free databases are deleted about 30 days
after creation. Move `vacua-waitlist` to a paid plan before you share the page
or the list is lost, confirmed rows included. Step 14 covers this.

1. **Create the database and apply the blueprint.**
   - **Do:** Open <https://dashboard.render.com/blueprints>, click **New
     Blueprint Instance**, choose repo `KingVacua/vacua-site`, branch `main`,
     click **Apply**.
   - **Done:** Render shows the Postgres database `vacua-waitlist` and the web
     service `vacua-site`. `DATABASE_URL` is filled from the database.
   - **If it fails:** Check that Render can read the repo and branch. Read the
     first red line on the page, then click **Apply** again.

2. **Set the secret.**
   - **Do:** Open the web service, then **Environment**. Check that
     `VACUA_SECRET_KEY` is there. The blueprint makes it for you with
     `generateValue: true`. If it is missing, run
     `python3 -c "import secrets;print(secrets.token_hex(32))"` and paste the
     result as its value.
   - **Done:** `VACUA_SECRET_KEY` is set and hidden, with 16 or more characters.
   - **If it fails:** A shorter value stops the app at start. Replace it with a
     new value of 64 hex characters and save.

3. **Set the sender.**
   - **Do:** In the Resend dashboard, verify a domain or a single sender
     address. Then paste that exact address into `VACUA_EMAIL_SENDER` and
     save.
   - **Done:** The value is saved, and Resend shows the domain or address as
     verified.
   - **If it fails:** Resend will not send from an unverified address. Verify
     it in Resend, paste the exact address again, and save.

4. **Set the mail key.**
   - **Do:** In the Resend dashboard, open **API Keys**, create a key, and
     paste it into `RESEND_API_KEY`. Save.
   - **Done:** `RESEND_API_KEY` is set and hidden.
   - **If it fails:** A wrong or revoked key makes mail fail. Create a new key
     in Resend, paste it with no extra spaces, and save.

5. **Run the mail check (`mail-check`).**
   - **Do:** Load `VACUA_EMAIL_SENDER` and `RESEND_API_KEY` into your shell
     with the real values. Check that `VACUA_EMAIL_PROVIDER` is `resend` or
     empty. Run the script to your own address from the repo:

     ```sh
     python scripts/send_test_mail.py your-own-address@example.com
     ```

     Replace the address with your own. This proves the mail path works before
     launch day.
   - **Done:** The command prints three lines:

     ```text
     Accepted: yes
     Message id: <id>
     Status code: 200
     ```

     The mail arrives in your inbox.
   - **If it fails:** Read the `Message:` and `Status code:` lines. If the
     message says the sender address is not verified, verify that exact address
     in Resend or set `VACUA_EMAIL_SENDER` to a verified sender, then save and
     run the command again. If the message says the domain is not verified or
     is not set up, add the domain in Resend, add the DNS records Resend shows,
     wait for verification, then save and run the command again. A missing
     setting prints one line naming that setting. Run the command once; it does
     not retry.

6. **Set the base URL.**
   - **Do:** Paste `https://vacua-site.onrender.com` into `VACUA_BASE_URL`,
     using your real service name. If you already have a custom domain, use
     that instead. Save.
   - **Done:** `VACUA_BASE_URL` is saved. Links in mail and the sitemap point
     to this address.
   - **If it fails:** Links point to the wrong host. Use only `https://` and
     the host, with no path or query, then save.
   - **Custom domain:** Follow [docs/DNS.md](docs/DNS.md) for the phone steps,
     then run `python scripts/dns_check.py` until both names say `correct`.

7. **Deploy.**
   - **Do:** Click **Manual Deploy**, then **Deploy latest commit**. Saving an
     environment variable also starts a deploy.
   - **Done:** The service says **Live** and the log ends with
     `Application startup complete.`
   - **If it fails:** If the log shows `missing required setting: NAME`, set
     that variable from steps 2 to 6 and save. For any other error, read the
     last error line in the log.

8. **Check the health path.**
   - **Do:** Run:

     ```sh
     curl -s -i https://vacua-site.onrender.com/healthz
     ```

   - **Done:** The answer is HTTP 200 and the body is `ok`.
   - **If it fails:** HTTP 503 with `not available` means the database
     is not answering; check that `DATABASE_URL` comes from `vacua-waitlist`
     and that the database is up. Connection refused or timeout means the
     service is not live yet; wait and run the command again. A missing
     setting is named in the Render log.

9. **Run the live smoke check.**
   - **Do:** From the repo, run:

     ```sh
     python scripts/smoke_live.py https://vacua-site.onrender.com
     ```

   - **Done:** Ten lines print, each starts with `PASS`, and the test row is
     removed again. The lines after `Leave link` check the confirm page, the
     404 page, robots, the sitemap, and that public pages show no internal
     word.
   - **If it fails:** The line starts with `FAIL <step>: reason`. Fix the
     reason named there, then run the command again. For a failed signup or
     leave link, check `VACUA_EMAIL_SENDER`, `RESEND_API_KEY`, and
     `VACUA_BASE_URL`.

10. **Make one real signup.**
   - **Do:** Open the site, enter your own email address, and click **Join the
     list**.
   - **Done:** The page says **Check your email.** It does not say you are on
     the list. The page also shows a removal link.
   - **If it fails:** Read the line on the page. For a mail error, check
     `VACUA_EMAIL_SENDER`, `RESEND_API_KEY`, and that the sender is verified in
     Resend, then save and deploy again.

11. **Confirm the email arrives.**
    - **Do:** Open your inbox, check the spam folder if needed, open the mail,
      and click the link once.
    - **Done:** The page says **Your address is confirmed.** The link works for
      48 hours.
    - **If it fails:** No mail means Resend did not send it. Open the Resend
      **Logs** page, read the error, fix the sender or key, and sign up again.
      An expired link needs a new signup.

12. **Remove it with the link.**
   - **Do:** Return to the signup page from step 10, or sign up with the same
      address again if you closed it, and click the removal link.
    - **Done:** The page says **You are off the list.** The row is gone from
      `waitlist`.
    - **If it fails:** A bad or used link says **That link is not valid.** and
      changes nothing. Sign up again to get a new removal link. If the page
      errors, check that the database is up.

13. **Check the privacy page matches what the app does.**
    - **Do:** Open `/privacy` and compare its words with what the app really
      does: it stores the email address, sends one confirmation mail, removes
      the row with the removal link, and has no accounts or payments.
    - **Done:** Every statement on the privacy page matches the app.
    - **If it fails:** If the wording is wrong, edit `app/content.py`, run
      `python scripts/launch_check.py`, commit, and deploy again before you
      share the link.

14. **Before you share the link.**
    - **Do:** Replace the marked contact address and domain in `app/content.py`
      (`contact.address` and `site.domain`), then run
      `python scripts/launch_check.py` until it passes. Set `VACUA_BASE_URL` to
      the real domain if you use one. Move `vacua-waitlist` to a paid plan.
    - **Done:** The launch check passes, the database has a paid plan, and the
      page and links use your real domain and contact address.
    - **If it fails:** The launch check names the open line in `app/content.py`
      or the empty key. Fix it and run the check again. Never share a free
      database; Render deletes it after about 30 days.

## Weekly self check

The workflow `.github/workflows/site-self-check.yml` runs every site check each
Monday at 09:26 UTC and by hand. It runs `python scripts/site_check.py`, then
checks the public words, links, accessibility, phone layout, private route
access, store roundtrip, settings and launch files, and the full test suite. One failed or
crashed check does not stop the rest.

On success it prints one quiet line and opens nothing. On failure it opens one
issue titled `Site self check failed`, with marker `site-self-check`, assigned
to KingVacua. The issue names the failing checks and shows the plain output
tail. Later failures add a comment to the same open issue. When a later run
passes, it closes the issue.

To fix a failed self check, run `python scripts/site_check.py` from the repo.
Read the `FAIL` line for each named check, fix it, and run the command again
until the last line says `All checks passed.`. Then push the fix. The next green
run closes the issue.

## Keep a copy of the list

The waitlist lives in one database. Export a copy by hand after a signup burst
and before any host change. Set `DATABASE_URL` to the same value the app uses,
then run:

```sh
python scripts/export_waitlist.py exports waitlist-2026-12-16.csv
```

The command writes one row for each confirmed person and prints only the row
count and the file path. It never prints an email address. The CSV holds email
addresses, so it is personal data. Keep it private and off the public repo.

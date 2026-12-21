# Launch day

Do these in order. This is the short list. For the full click path and
commands, see [DEPLOY.md](DEPLOY.md).

Before the steps below, run `python scripts/preflight.py` on the server (or
locally with the same settings). It prints one plain line per setting and
checks the database connection. It never prints a setting value. It exits
non-zero when a required setting is missing or fails its rule.

To prove the full owner path before launch, run
`python scripts/launch_rehearsal.py` from a fresh clone. It reads the required
settings from `render.yaml`, starts the app on a local port with a temporary
database and the fake log mail provider, and walks the public pages, signup,
confirm, leave, service request, owner page, owner export, backup and restore,
and the live smoke check. It sends no real mail, touches no real database and
needs no outside network. On failure it prints one plain line. On success it
ends with the list of what still needs Jermont. See
[docs/audits/launch-rehearsal.md](docs/audits/launch-rehearsal.md).

The domain steps are in [docs/DNS.md](docs/DNS.md). Run
`python scripts/dns_check.py` to check the DNS records instead of judging by
eye. The audit for the DNS guide and checker is in
[docs/audits/dns-guide.md](docs/audits/dns-guide.md).

The live site watches itself through `.github/workflows/live-watch.yml`. In
GitHub, open **Settings → Secrets and variables → Actions → Variables** and add
a repository variable named `VACUA_BASE_URL` with the live site address from
step 6 below. When that variable is empty, the watch prints
`Waiting: no site address yet.` and exits 0 without opening an issue. It checks
`/healthz` twice, 30 seconds apart, every 15 minutes and by hand. When the
health path answers, it also checks the public pages, robots file and sitemap
for a 200 answer. After a failed check twice in a row, it opens one issue
assigned to KingVacua; the issue names the page when a page is at fault. When
the site answers again, it closes that issue.

1. **Replace the contact address.** <!-- item: content-contact -->
   - Do: In `app/content.py`, set `contact.address` to your real address.
   - Worked: `python scripts/launch_check.py` shows no OPEN line for
     `contact.address`.
   - Check if it fails: The address is not empty and the `TODO` comment is gone.

2. **Set the site domain line.** <!-- item: content-domain -->
   - Do: In `app/content.py`, set `site.domain` to your real domain.
   - Worked: `python scripts/launch_check.py` shows no OPEN line for
     `site.domain`.
   - Check if it fails: The domain is plain text and the `TODO` comment is gone.

3. **Match the privacy page to the app.** <!-- item: privacy-page -->
   - Do: Open `/privacy`. Add a short line if the page does not say what the
     site keeps, how to remove it, and that there are no accounts, no sign-in,
     no payments and no card or bank details.
   - Worked: The page says all these facts and `python scripts/launch_report.py`
     drops this item.
   - Check if it fails: Edit `app/content.py` under `privacy`, run
     `python scripts/launch_check.py`, and deploy again.

4. **Get the secret key.** <!-- item: secret-key -->
   - Do: Apply the Render blueprint. In the web service, open **Environment**
     and check `VACUA_SECRET_KEY`. If it is missing, run
     `python3 -c "import secrets;print(secrets.token_hex(32))"` and paste it.
   - Worked: `VACUA_SECRET_KEY` is set and hidden, with 16 or more characters.
   - Check if it fails: A short key stops the app at start. Paste 64 hex
     characters and save.

5. **Create the database.** <!-- item: database -->
   - Do: On the Render blueprint page, click **Apply** for repo
     `KingVacua/vacua-site` branch `main`. Wait for `vacua-waitlist` to be ready.
   - Worked: Render shows `vacua-waitlist` and `DATABASE_URL` filled from it.
   - Check if it fails: Check Render can read the repo and branch. Read the
     first red line.

6. **Set the base address.** <!-- item: base-address -->
   - Do: Paste `https://vacua-site.onrender.com` into `VACUA_BASE_URL` in
     Render **Environment**, using your real service name or domain. Save.
   - Worked: `VACUA_BASE_URL` is saved and mail and sitemap links use it.
   - Check if it fails: Use only `https://` and the host. No path and no query.

7. **Set the mail sender.** <!-- item: mail-sender -->
   - Do: In Resend, verify a domain or single sender address. Paste that
     exact address into `VACUA_EMAIL_SENDER` in Render **Environment**. Save.
   - Worked: The value is saved and Resend shows the sender as verified.
   - Check if it fails: Resend will not send from an unverified address.
     Verify it in Resend and save again.

8. **Set the mail key.** <!-- item: mail-key -->
   - Do: In Resend, open **API Keys**, create a key, and paste it into
     `RESEND_API_KEY` in Render **Environment**. Save.
   - Worked: `RESEND_API_KEY` is set and hidden.
   - Check if it fails: Make a new key in Resend and paste it with no extra
     spaces.

9. **Point the domain.** <!-- item: domain -->
   - Do: Follow [docs/DNS.md](docs/DNS.md) on your phone to point
     `vacuainterval.com` at the Render web service and delete any parking
     record. Make `site.domain` in `app/content.py` match its host. If
     iFreeDomains has no DNS editor, use the support message or Cloudflare
     steps in docs/DNS.md.
   - Worked: `python scripts/dns_check.py` exits 0 and prints `correct` for
     both `vacuainterval.com` and `www.vacuainterval.com`, and the site domain
     line matches the host in `VACUA_BASE_URL`.
   - Check if it fails: Run `python scripts/dns_check.py` and read the line for
     each name. It says `no record yet`, `registrar parking page`, or `wrong
     address`. Fix that record as docs/DNS.md says, wait, and run it again.

10. **Move the database to a paid plan.** <!-- item: paid-database -->
    - Do: In Render, change `vacua-waitlist` to a paid plan. In `render.yaml`,
      change `plan: free` to the paid plan name. Deploy.
    - Worked: Render shows a paid plan and `render.yaml` no longer says
      `plan: free`.
    - Check if it fails: Do not share the link on a free plan. Render deletes
      it after about 30 days.

11. **Make one real signup.** <!-- item: real-signup -->
    - Do: Open the live site, enter your own email address, and click
      **Join the list**.
    - Worked: The page says **Check your email.** and shows a removal link.
    - Check if it fails: Read the line on the page. Check the sender and mail
      key in Render, then save and deploy again.

12. **Confirm the email.** <!-- item: confirm-email -->
    - Do: Open your inbox, check the spam folder, open the mail, and click
      the link once.
    - Worked: The page says **Your address is confirmed.**
    - Check if it fails: No mail means Resend did not send it. Read **Logs**
      in Resend and fix the sender or key.

13. **Remove the signup with the link.** <!-- item: removal-link -->
    - Do: Return to the signup page from step 11 and click the removal link.
      Sign up again if you closed the page.
    - Worked: The page says **You are off the list.**
    - Check if it fails: A bad or used link says **That link is not valid.**
      Sign up again for a new link.

14. **Set the service request email.** <!-- item: request-email -->
    - Do: In Render **Environment**, set `VACUA_REQUEST_EMAIL` to the
      inbox you read for service requests. If empty, notices use
      `VACUA_EMAIL_SENDER`.
    - Worked: The value is set to an inbox you chose.
    - Check if it fails: Request notices go to the sender address when it is
      empty. Set a different address if you want them in another inbox.

15. **Set the mail log path.** <!-- item: mail-log -->
    - Do: In Render **Environment**, set `VACUA_EMAIL_LOG` to the file path
      you chose for logged mail. If empty, log lines print to standard output.
    - Worked: The value is set to the log file path you chose.
    - Check if it fails: The log mailer writes to the log file only when
      `VACUA_EMAIL_PROVIDER` is `log`.

16. **Open the owner page.** <!-- item: owner-token -->
    - Do: Copy `VACUA_OWNER_TOKEN` from Render **Environment**. It has 32
      or more characters. Open `https://your-site/owner?token=THE_TOKEN` on
      your phone once. The page sets a cookie, so later open `/owner` only.
    - Worked: The page shows the waitlist and service requests, and `/owner`
      opens again without the token in the address.
    - Check if it fails: A wrong or missing token says **Page not found.**
      Check the value in Render and open the link with the full token again.

17. **Set the trusted proxy.** <!-- item: trusted-proxy -->
    - Do: In Render **Environment**, set `VACUA_TRUSTED_PROXY` to `yes`
      when only the host proxy reaches the app, or to the proxy address.
      It defaults to `no`.
    - Worked: Open `/owner?token=THE_TOKEN` once over HTTPS, then open
      `/owner` without the token.
    - Check if it fails: The default `no` ignores forwarded https headers.
      Use the proxy address or `yes`, then open the token link once again.

18. **Set the audit intake address.** <!-- item: audit-intake-url -->
    - Do: In Render **Environment** and in GitHub **Settings → Secrets and
      variables → Actions → Secrets**, set `VACUA_INTAKE_URL` to the audit
      intake endpoint in `docs/audits/audit-intake.md`.
    - Worked: The owner page **Start audit** action starts one audit, and the
      audit poll workflow runs without the "not set up yet" line.
    - Check if it fails: Use the full http or https address with a host, no
      user name, no password, no query and no fragment.

19. **Set the audit intake token.** <!-- item: audit-intake-token -->
    - Do: In Render **Environment** and in GitHub **Settings → Secrets and
      variables → Actions → Secrets**, set `VACUA_INTAKE_TOKEN` to the token
      the audit intake expects. Keep it secret.
    - Worked: The **Start audit** action sends the request with a bearer
      token, and the audit poll workflow checks status every 15 minutes.
    - Check if it fails: An empty or invalid token keeps request intake, the
      Start audit action and audit polling off with no network call.

The private customer status page is at `/status/<key>`. Each accepted service
request mails its one private link to the customer; no setting is needed. See
[docs/audits/status-page.md](docs/audits/status-page.md).

The stuck watch mails Jermont once when a queued or running request has no
change for 24 hours, mails once more when it changes again, and mails once
when the audit runner looks down after three failed polls and again when a
poll succeeds. The owner page shows request counts at the top of the list,
and a failed start shows **Try again** while a started request never starts
twice. No setting is needed. See
[docs/audits/stuck-watch.md](docs/audits/stuck-watch.md).

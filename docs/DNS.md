# Point vacuainterval.com at the site

This is the phone path. You do not need a computer. Do not paste a password,
token or key into a message, a commit or a chat.

The site runs on Render at `https://vacua-site.onrender.com`. Your domain is
`vacuainterval.com` and `www.vacuainterval.com`.

## 1. First, tell Render about the domain

Do this before you change DNS in iFreeDomains.

1. On your phone, open <https://dashboard.render.com> and sign in.
2. Tap the menu icon, then **Web Services**, then **vacua-site** (or your
   service name if it is different).
3. Tap **Settings**, then scroll to **Custom Domains**, then tap **Add Custom
   Domain**.
4. Type `vacuainterval.com` and tap **Add**. Do it again and add
   `www.vacuainterval.com`.
5. Render shows **Verification needed** and the record or records to add.
   Leave this page open. Do not tap **Verify** until after step 3.

For this service Render usually shows these two records. If Render shows a
different value for your service name, use the value Render shows.

| Name | Type | Value or target |
| --- | --- | --- |
| `vacuainterval.com` (blank name or `@`) | `A` | `216.24.57.1` |
| `www.vacuainterval.com` (`www`) | `CNAME` | `vacua-site.onrender.com` |

## 2. Find the iFreeDomains DNS page on your phone

1. Open <https://ifreedomains.com/clientarea.php> on your phone and sign in.
2. Tap the menu icon, then **My Domains**.
3. Find `vacuainterval.com` and tap **Manage Domain**.
4. Tap **Management Tools**, then **Nameservers**.
5. Tap **Use default nameservers** if it is not already selected, then tap
   **Change Nameservers**. The default nameservers are iFreeDomains's own.
   Wait about 30 minutes if you just changed them.
6. Go back to the domain page and tap **Manage iFreeDomains DNS**. It may be
   under **Management Tools**. If you see this button, continue with Case A or
   Case B below. If you do not see it, or the page has no way to add records,
   go to **If iFreeDomains has no DNS editing**.

## 3. Choose Case A or Case B

Both cases use the **Manage iFreeDomains DNS** page. Choose Case A if you want
to copy the records shown in Render, including a different service target or an
`ALIAS`/`ANAME` record. Choose Case B if iFreeDomains keeps the DNS and you only
want to add the two standard records.

### Case A: iFreeDomains points the domain at the Render service

Use the records Render shows on the **Custom Domains** page from step 1.

1. On **Manage iFreeDomains DNS**, look at the existing records.
2. Delete an old parking record if it is in the way. A default parking record
   is often an `A` record on a blank name or `@` with an address that is not
   Render's, a `CNAME` on `www` such as `parking...`, `ifreedomains...` or
   `solidhosting.pro`, or a **URL** / **Redirect** / **Forwarding** record on
   the blank name or `www`. Tap its **Delete** or trash icon and confirm.
3. Delete any `AAAA` record on the blank name, `@` or `www`. Render uses IPv4
   only. Keep `MX` and `TXT` records if you use email; do not delete those.
4. Tap **Add Record** (or **Add DNS Record**).
5. Pick the type Render shows for the main address. For this service that is
   **A**. If Render shows **ALIAS** or **ANAME** and iFreeDomains offers it,
   pick that instead. If Render shows **CNAME** for the blank name and the form
   accepts a blank name, pick **CNAME**.
6. In **Name**, leave it blank for the whole domain. If the form requires a
   name, type `@`.
7. In **Value** (it may be called **Content**, **Target**, or **Points to**),
   type `216.24.57.1` for the **A** record, or copy the exact value Render
   shows. Do not add `https://` and do not add a slash at the end.
8. Leave **TTL** at the default, or type `300` (five minutes). Tap **Save** or
   **Add**.
9. Tap **Add Record** again and add the `www` record Render shows. For this
   service: type **CNAME**, Name `www`, Value or Target
   `vacua-site.onrender.com`. Tap **Save** or **Add**.

### Case B: iFreeDomains keeps the DNS and only the records are added

Use this when iFreeDomains nameservers stay in place and you only add records.
Do not change the nameservers on this path.

1. On **Manage iFreeDomains DNS**, delete any old parking record that points
   somewhere else: an `A` record on the blank name or `@` that is not
   `216.24.57.1`, a `CNAME` on `www` that is not `vacua-site.onrender.com`, a
   **URL** / **Redirect** record on the blank name or `www`, and any `AAAA`
   record on the blank name, `@` or `www`. Keep your `MX` and `TXT` records if
   you use email.
2. Add these two records, one at a time:

   | What it is for | Type | Name | Value / Target | TTL |
   | --- | --- | --- | --- | --- |
   | Main address `vacuainterval.com` | `A` | blank (or `@` if required) | `216.24.57.1` | default or `300` |
   | `www.vacuainterval.com` | `CNAME` | `www` | `vacua-site.onrender.com` | default or `300` |

3. For each record, tap **Add Record**, choose the type, fill **Name** and
   **Value** (also called **Content**, **Target**, or **Points to**), leave the
   TTL at the default or `300`, and tap **Save** or **Add**.
4. Do not put `https://` in a value and do not add a trailing slash. Type the
   name `www` by itself, not `www.vacuainterval.com`.

## 4. If iFreeDomains has no DNS editing

This is common when a reseller sold you the domain. You have two ways out.

### Way 1: Ask iFreeDomains support to set the records

1. Open <https://ifreedomains.com/submitticket.php> in your phone browser and
   sign in, or email <Support@iFreeDomains.com>. The contact page is
   <https://ifreedomains.com/contact.php> and the phone number there is
   +1 843-468-2068.
2. Paste this message, changing only your name if you want to:

```text
Hello,

I own vacuainterval.com and I need it to open my website, which is hosted at Render. I cannot find any place in my account to edit my domain's DNS records.

Please make these two changes for vacuainterval.com:

1. Main address (vacuainterval.com): add an address record. In your form that is Type A, Name blank (or @), Value 216.24.57.1.
2. www address (www.vacuainterval.com): add a name record. In your form that is Type CNAME, Name www, Value vacua-site.onrender.com.

Please also remove any old parking page records and any AAAA (IPv6) records for vacuainterval.com and www.vacuainterval.com.

Please reply when it is done. Thank you.
```

3. Wait for their reply. If they can set the records, skip to **How to know
   it worked**.

### Way 2: Move the nameservers to Cloudflare free

Use this when you can change nameservers at iFreeDomains, even if it has no DNS
record editor. Cloudflare then holds the records.

1. On your phone, open <https://dash.cloudflare.com>, sign in or make a free
   account, tap **Add a domain** (or **Add site**), type `vacuainterval.com`,
   choose the **Free** plan, and tap **Continue**.
2. Cloudflare shows two nameservers. They look like
   `name1.ns.cloudflare.com` and `name2.ns.cloudflare.com`. Copy both exactly.
3. In iFreeDomains, go to **My Domains**, **Manage Domain**,
   **Management Tools**, **Nameservers**. Type the two Cloudflare nameservers
   in place of the old ones and tap **Change Nameservers**.
4. Wait until Cloudflare shows the domain as **Active**. This can take minutes
   or up to 24 hours. If iFreeDomains has no nameserver control either, ask
   support to change the nameservers to the two Cloudflare names and use the
   message in Way 1 as a guide.
5. In Cloudflare, open **DNS**, then **Records**. Delete any old parking
   records and any `A` or `AAAA` records for the blank name `@` and for `www`.
6. Add one record: Type **CNAME**, Name `@`, Target
   `vacua-site.onrender.com`, Proxy status **DNS only** (grey cloud, not
   orange), TTL **Auto**. Tap **Save**.
7. Add a second record: Type **CNAME**, Name `www`, Target
   `vacua-site.onrender.com`, Proxy status **DNS only** (grey cloud), TTL
   **Auto**. Tap **Save**.

Cloudflare supports a root `CNAME`; Render asks for a `CNAME` instead of an
`A` record when Cloudflare holds the DNS. Keep the proxy grey (**DNS only**)
so Render can verify the domain and issue the certificate.

## 5. How to know it worked

Nothing to check by eye. Do not judge it by opening the page on your phone.
Run this from the repo on any machine, or ask the agent to run it:

```sh
python scripts/dns_check.py
```

The script asks public DNS about `vacuainterval.com` and
`www.vacuainterval.com`. It needs no DNS setup on your side. Each line says
what it found and what it should be. It exits 0 only when both names are right.

Good output looks like this:

```text
vacuainterval.com: found A 216.24.57.1; should be A 216.24.57.1 (or CNAME/ALIAS to vacua-site.onrender.com); correct.
www.vacuainterval.com: found CNAME to vacua-site.onrender.com; A 216.24.57.1; should be CNAME to vacua-site.onrender.com; correct.
```

Bad output says `no record yet`, `registrar parking page`, or `wrong address`
and exits non-zero. Wait 5 to 30 minutes after a DNS change, then run the
command again. If the script names a parking page, delete the old parking
record. If it says `no record yet`, add the missing record. If it says `wrong
address`, correct the value or remove the extra `AAAA` or old record. To get a
machine copy, add `--json`.

After both lines say `correct`, go back to Render's **Custom Domains** page and
tap **Verify** for each name if it has not already changed to verified. The
certificate can take a few more minutes. If `www` is correct and the main
address is not, fix the blank-name `A` record. If the main address is correct
and `www` is not, fix the `www` `CNAME` record.

## 6. Mail for hello@vacuainterval.com (Cloudflare Email Routing)

The sending records already work. Keep them. Only add the receiving
records below. The MX record does not exist yet, so mail to
hello@vacuainterval.com is lost today.

Mail path chosen: Cloudflare Email Routing. Resend inbound receiving is
disabled for vacuainterval.com (sending only), so Resend's inbound MX is
not used; Cloudflare Email Routing forwards hello@ to powellmonty13@gmail.com.

### What to keep (do not change)
- `resend._domainkey` TXT (DKIM) — verified sending.
- `send` MX and TXT (SPF) — verified sending.
- `rsend` CNAME — verified sending.
- `_dmarc` TXT — keep, and add `rua=mailto:hello@vacuainterval.com` to the existing value.
- The apex A record and www CNAME for the site.

### What to add (Cloudflare Email Routing)
In the Cloudflare dashboard for zone vacuainterval.com:

1. Open **Email**, then **Email Routing**, then **Get started** / **Enable
   Email Routing**. Cloudflare adds the MX and SPF records below.
2. Add a routing rule: **Create address** for `hello@vacuainterval.com`,
   action **Send to an email**, destination `powellmonty13@gmail.com`.
   Cloudflare sends a verification email to that Gmail; open it and confirm.
3. Make sure the catch-all rule is set to **Drop** (or leave disabled) so
   unknown addresses do not forward.

### Exact records (if you must add them by hand)
| Name | Type | Content | Priority | TTL |
| --- | --- | --- | --- | --- |
| `vacuainterval.com` (`@`) | `MX` | `route1.mx.cloudflare.net` | `11` | Auto |
| `vacuainterval.com` (`@`) | `MX` | `route2.mx.cloudflare.net` | `31` | Auto |
| `vacuainterval.com` (`@`) | `MX` | `route3.mx.cloudflare.net` | `99` | Auto |
| `vacuainterval.com` (`@`) | `TXT` | `v=spf1 include:_spf.mx.cloudflare.net ~all` | — | Auto |

### DMARC report address (add to the existing `_dmarc` TXT)
Append `rua=mailto:hello@vacuainterval.com` to the current `_dmarc` TXT value.
Do not replace the existing value.

### How to know it worked
```sh
dig MX vacuainterval.com +short
```
Should print the three `route*.mx.cloudflare.net` lines. Then send a test
mail to hello@vacuainterval.com from a different address and check that it
arrives in powellmonty13@gmail.com. Do not send test mail to a real
stranger.

Note: Cloudflare zone access is required to make these changes. If the
connected Cloudflare app returns 403 on zone calls, reconnect it in the
Apps panel with zone/DNS permissions first.

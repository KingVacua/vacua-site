# Site content freshness (S32)

This pass answers what the service does, what it does not do, and what the
`$19.77 a month for each repository` fee buys. The current sample report, FAQ
and limits pages share one `Last updated` date.

"Before" means the text at commit `5636d59364c9e038cac58c2478272fbf81ba6281`.
"After" means the public pages in this pass. The backing lines are in the
public code that defines the service; the route and form wiring is in
`app/main.py`.

## Claims checked

| # | Claim checked | Before | After | Backing code lines |
| --- | --- | --- | --- | --- |
| 1 | What a scan checks | Home card: "finds failing checks, weak spots and steps that waste your time." No list of checks on a buyer page. | Home card: "finds broken checks and weak spots." The FAQ lists all six checks, taken from the report code. | `app/sample_report.py:13-18` (six checks), `app/limits.py:71-89` (`SERVICE_PROMISES`) |
| 2 | Sample report is a real current sample, not a customer | "This is an example from a real repository, with the name removed." | "This is a sample repository, not a customer. Every check, count and line comes from the report code." A second line says "Sample repository only. This is not a customer report." | `app/content.py:290-296`, `app/templates/sample_report.html:8-9`, `app/sample_report.py:64-76` |
| 3 | Pass and fail lines in the sample report | Checks were shown without a pass/fail result. | Each check shows `Pass` or `Fail` and a failing check names its file, line and finding. | `app/sample_report.py:64-76` (`CHECK_STATUS`), `app/sample_report.py:263-277` (`check_results`), `app/templates/sample_report.html:12-18` |
| 4 | Low finding matches a check | Low finding was "Top permission block is not empty (advice)" and matched no listed check. | Low finding is "Purpose line or State line is missing (advice)", tied to the Purpose and State advice check. | `app/sample_report.py:16`, `app/sample_report.py:36-39`, `app/sample_report.py:68-71` |
| 5 | What a customer gets sample page | "This is an example from a real repository, with the name removed." | "This is a sample repository, not a customer. It shows what a customer gets from the same report code." It shows the same pass and fail lines. | `app/content.py:273-277`, `app/templates/sample_work.html`, `app/sample_report.py:64-76` |
| 6 | Short monthly sample page | Title was "Sample report — VacuaInterval" and the example said a stored key expired and was renewed. That implied secrets handling and repeated the sample report title. | Title is "Sample monthly report — VacuaInterval". The story uses a top-level write access finding and a read access fix, matching the report checks. It is marked "A made-up repository". | `app/content.py:226-260`, `app/sample_report.py:15`, `app/limits.py:61-68` |
| 7 | What the service does not do | Not stated on any public page. | New `/limits` page states six plain limits: no new features, no product choices, no secrets handling, no access to your data beyond what you send me, no guarantee of green checks during third-party outages, and no work outside the repository you name. | `app/limits.py:61-68` (`SERVICE_LIMITS`), `app/templates/limits.html:11-13` |
| 8 | How long a fix takes | Not answered. | FAQ: "There is no set time for a fix. I reply by email with the next step and a payment link. Fixes are sent as small changes you review and accept." No fixed time promise is made. | `app/limits.py:71-89` (`SERVICE_PROMISES`), `app/content.py:449-450` (reply mail) |
| 9 | What happens when a check keeps failing | Only "Each month you get a new report with the same checks and a list of new findings." | FAQ adds: the check stays on the list, the next monthly report lists new findings, a fix is a change you review and accept, and green is not promised during a third-party outage. | `app/sample_report.py:57-60`, `app/limits.py:61-68`, `app/limits.py:71-89` |
| 10 | What I need to give you | Form asked for name, email, repository address and one optional line, with no plain field limits. | FAQ states those four fields and the limits: name 100 characters, email 254, repository address 300, optional line 500. It says do not send secrets or access details. | `app/main.py:1122-1125` (form fields), `app/limits.py:136-139` (field lengths), `app/limits.py:71-89` |
| 11 | How to reach the service | Reply by email was on the home and services pages. No FAQ answer. | FAQ: send the request form on the Services page; I reply by email to the address you give me; for anything else use the Contact page. No new email address is invented. | `app/main.py:1101-1236` (`/services/request` and reply mail), `app/templates/contact.html`, `app/templates/partials/footer.html:3` |
| 12 | Billing and cancel | Price block: "$19.77 a month for each repository" and "Cancel any time." The reply mail mentioned a payment link. | FAQ repeats that the price is one flat monthly fee for each repository, the site takes no payment, the reply email has the next step and a payment link, and "Cancel any time: send a note and I stop the watch for that repository." The price still has one code line. | `app/content.py:37` (one price line), `app/content.py:378` (no payments on the site), `app/content.py:449-450` (payment link in reply), `app/limits.py:71-89` |
| 13 | What will not be touched in the repository | Not stated. | FAQ: only automation files that the scan finds and you accept are changed; no new automation or features; you decide what your product does; work stays in the repository you name. | `app/limits.py:61-68`, `app/limits.py:71-89` |
| 14 | What happens to secrets | Not stated. | FAQ: I do not ask for secrets, store them or handle secret values; do not send secrets or access details; no access to your data beyond what you send; a finding names the file and line to check without seeing the value. | `app/limits.py:61-68`, `app/limits.py:71-89`, `app/sample_report.py:271-275` (file and line finding) |
| 15 | What 30 days of watching covers | "Each month" appeared, without a day count or repository count. | FAQ: "A month of watching is 30 days for one repository." Each month gives a new report with the same checks and new findings. New breaks found in that period are fixed the same way. | `app/limits.py:92-93` (`WATCH_PERIOD_DAYS = 30`, `WATCH_REPOSITORY_COUNT = 1`), `app/sample_report.py:57-60`, `app/limits.py:71-89` |
| 16 | What the site keeps | "The site keeps only what you send through the waitlist or service request form." The code also stores the network address for rate limits and form refusals. | Privacy now says the site keeps what you send plus "the network address used for rate limits and form refusal counts." The rest of the one-mail and removal promise is unchanged. | `app/content.py:379`, `app/main.py:293-296`, `app/main.py:1171-1172`, `app/main.py:1207` |
| 17 | One price and one call to action | Price only in `CONTENT["pricing"]["price"]`; one button label "Request a scan". | Kept. FAQ uses the shared pricing block. The home page adds a plain "Read the FAQ" link near the price, not a second button. | `app/content.py:37`, `app/content.py:38`, `app/templates/partials/pricing.html`, `app/templates/index.html:14` |

## Claims checked and kept

These were compared with the code and left as written:

- **One mail to confirm; no other mail** for the waitlist. Backed by
  `app/main.py` (`/join` sends one confirmation mail) and
  `app/content.py` `privacy.what_happens`.
- **No accounts, no sign-in, no payments and no card or bank details on the
  site.** Backed by `app/content.py:378`; the site has no account, sign-in or
  payment route.
- **Free request form fields and limits.** Backed by `app/main.py:1122-1125`
  and `app/limits.py:136-139`; the form has no secret field.
- **Cancel any time.** Kept in the pricing note, services stop line and FAQ.
- **GitHub Actions audit and repair on one repository.** Kept as the service
  name and page subject.
- **Contact page address** is still the marked pre-launch placeholder in
  `app/content.py:388` (`# TODO: replace before launch...`). The FAQ does not
  repeat that address; it points to the Contact page and the request form.

## One date source

`app/dates.py:7` holds `LAST_UPDATED = "December 22, 2026"`. `app/main.py:144`
passes it to every template as `last_updated`. The sample report, FAQ and
limits templates render it as `Last updated December 22, 2026`. To bump the
date, change that one line in `app/dates.py`. The date was set to the day this
content actually changed; no other page shows a date.

## Links and routes

- New routes: `/faq` -> `faq.html`, `/limits` -> `limits.html`
  (`app/main.py:167-168`).
- FAQ is linked from the footer on every public page
  (`app/templates/partials/footer.html:3`) and from the home page next to the
  price block (`app/templates/index.html:14`).
- Limits is linked from the footer and from the FAQ. The sample report and
  sample work pages link to each other and to the FAQ.
- The public route lists in the access check, public words check, live watch,
  smoke check, launch rehearsal and startup tests include both new routes.

## Page sizes after the change

Measured with the FastAPI app through `TestClient` over a temporary SQLite
store. Budgets are the S31 budgets from `docs/audits/site-speed.md`: HTML raw
7,000 bytes, HTML gzip 2,500 bytes, CSS raw 9,500 bytes, CSS gzip 2,400 bytes,
image 5,000 bytes.

| Route | Raw bytes | Gzip bytes sent | Budget |
| --- | ---: | ---: | --- |
| `/faq` | 6,629 | 2,208 | HTML raw/gzip |
| `/limits` | 4,061 | 1,254 | HTML raw/gzip |
| `/sample-report` | 6,817 | 1,972 | HTML raw/gzip |
| `/` | 6,812 | 2,257 | HTML raw/gzip |
| CSS `style.css` | 9,071 | 2,153 | CSS raw/gzip (unchanged) |
| `preview.png` | 3,756 | - | image (unchanged) |

## Tests

`tests/test_site_freshness.py` adds:

- a claim-to-code test: every FAQ question and promise phrase must map to a
  line in `app/limits.py` or `app/sample_report.py`, every line in
  `SERVICE_PROMISES` must appear in the FAQ, and every line in
  `SERVICE_LIMITS` must appear on `/limits`;
- an FAQ answer-present test for all nine questions and all six report checks;
- a sample report pass/fail line test and a sample-work sample-repository test;
- a date-present test for the three pages and a bump test proving all three
  read one template value;
- a footer/home link test;
- a byte budget test for `/faq`, `/limits` and `/sample-report`.

Existing tests that list public pages, public words template specs, allowed
fields, sample report text facts and sample report output were updated for the
new pages and pass/fail lines. No guard assertion was removed.

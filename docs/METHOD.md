# Agency and Regency method

This is how we choose, do, prove and finish site work. It keeps every job owned, small and useful. It helps us move with agency and regency without losing control.

## Two ideas

- **Agency** means one worker owns one outcome. The worker makes the call inside the written limits, then reports what changed, what was checked and what could not be checked.
- **Regency** means the owner gives a worker a written standard, scope, limits and report rule. The worker acts for the owner inside that rule. The worker asks the owner only when the work goes outside it.

The owner keeps the final say on money, public promises, secrets, new services and anything that cannot be undone. Everything else stays with the named worker.

## The six-step loop

1. **Define the promise.** Write the one result a visitor or buyer gets. Name the page and the action that proves it.
2. **Assign one owner.** Use one of the workers in `docs/WORKFORCE.md`. Do not split one job across two owners.
3. **Set the limits.** Name the files, the rules, the byte or cost limit, the check and the stop point before work starts.
4. **Make the smallest change.** One branch, one reason, one pull request. Change the shared source, not copied pages.
5. **Prove it.** Run the named check and the full site check. Look at the live page when the change is public. Record the number or line that proves it.
6. **Close the loop.** Update the content map or operations note. Retire or reassign every temporary branch, tool or job. Leave one clear next step.

A job is not done because code shipped. It is done when it is proved, written down and closed.

## Decision rights

| Decision | Worker may decide | Owner must decide |
| --- | --- | --- |
| Wording on an existing public page | Yes, if it keeps one price and the truth guard passes | A new public promise or service |
| Layout, links, navigation order and calls to action | Yes, if accessibility, phone and byte budgets pass | Removing a public page |
| Price, discount, refund or payment path | No | Always |
| Cash prices, game-currency earn rules and the boundary between them | No; may apply the rules in `docs/WORLD.md` | Always if cash buys something new or the boundary changes |
| New setting, workflow or outside service | No | Always |
| Bug fix inside one worker's files | Yes, with a test or check | A change to a security guard |
| Branch and temporary tool cleanup | Yes, after merge and proof | Deleting unmerged work |
| Report and next step | Yes | Final review each month |

## Scorecard

Each area has one worker, one place where it lives and one way to see whether it is healthy. Review this table each month and pick the three weakest rows for the next loop.

| Area | What good looks like | Where it lives now | Proof or measure | Worker |
| --- | --- | --- | --- | --- |
| Value proposition | A visitor sees where things stand and reaches the live offer in one click. | Under-construction home, services and pricing copy in `app/content.py` | Home, service and pricing checks pass | Offer Keeper |
| Calls to action | One clear action repeats on every selling page and at the end of proof pages. | Shared pricing block, request form and link rows | Every selling page has the one price and button | Offer Keeper |
| Navigation | A visitor reaches services, proof and contact in one or two clicks. | Shared header, footer and start strip | Public link check passes | Site Specification Keeper |
| Technical performance | Pages are small, cached and compressed; no outside assets load. | GZip middleware, static cache headers, one stylesheet, one small script | Page budgets and load test pass | Signal Keeper |
| Page speed | Pages stay readable before styles arrive and fit phone screens. | System fonts, small HTML and CSS | Byte, phone and browser checks pass | Signal Keeper |
| Foundational SEO | Pages have one title, description, canonical address and valid sitemap. | Page data, sitemap, robots and share meta | Truth guard and link check pass | Signal Keeper |
| SaaS offer | The service is a clear monthly or one-time plan with limits and cancel path. | Services, pricing, report, pack and FAQ | Price and promise checks pass | Offer Keeper |
| CMS | A person can find and edit any public word in one place, then prove it. | `app/content.py`, `docs/CONTENT.md`, shared templates | Content, words and truth checks pass | Site Specification Keeper |
| Analytics and tracking | We know which pages and actions work without tracking people. | Server request log with no cookies, plus owner counts | Request log and owner counts are readable | Signal Keeper |
| Trust and credibility | Claims match code; limits, sample work and contact path are plain. | Truth guard, limits page, sample report, security.txt | Truth and claim-backing checks pass | Trust Keeper |
| Context mastery | Each page states what it is, what is live and what happens next. | Under-construction notices, page intros, FAQ and guides | Content and freshness checks pass | Site Specification Keeper |
| Images | Images help explain the offer, load late and have alt text and size. | Share preview and service flow image | Image size, alt and budget checks pass | Signal Keeper |
| Community | People can join, leave and reach a person without an account. | Waitlist, removal link, contact page and email replies | Signup and contact checks pass | Offer Keeper |
| World and economy | Avatars meet in shared areas; areas unlock through play; cash and game currency stay in separate loops. | `docs/WORLD.md`, future world code and catalogs; logo and under-construction home now | Economy boundary checks for each world change; home and logo checks now | World Keeper |
| Customisation | The owner can change copy, theme and shared blocks without forking pages. | One content file, theme tokens, shared macros | One edit reaches every page that shares it | Site Specification Keeper |
| Communication | Every request gets a plain reply and clear next step. | Request form, receipt mail, contact page and FAQ | Request and mail checks pass | Offer Keeper |
| Connection | Pages link to the right proof, guide or fix in context. | Footer, link rows, fix library and guides | Public link check passes | Site Specification Keeper |
| Connectivity | The site works on phone and slow links with no outside request. | Local CSS, local SVG, system fonts and lazy images | Phone and outside-asset checks pass | Signal Keeper |
| Commerce | Price, payment link and invoice come before any charge; cancel is plain. | Pricing block, payment partial, report, pack and invoices | Payment, invoice and price checks pass | Offer Keeper |
| Accessibility | Keyboard, screen reader, contrast and phone users can use every page. | Templates, stylesheet and form labels | Accessibility and phone checks pass | Trust Keeper |
| Fresh content | Dates and claims are current; stale text fails a check. | `app/dates.py`, truth guard and freshness check | Dated text stays under 90 days old | Trust Keeper |
| Security | Secrets never show; settings stop a bad boot; headers stay strong. | Start-up checks, log filter, headers and security.txt | Security, header and secret-scan tests pass | Boot Guard and Log Keeper |
| Search and AI discovery | Crawlers and AI tools can read pages, feed, sitemap, llms file and structured data. | Discovery routes and head links | Machine-readable check passes | Signal Keeper |
| Compression and consolidation | Shared blocks and small files replace copies; pages stay inside budgets. | Shared partials, macros, minified CSS and gzip | Raw and gzip byte budgets pass | Signal Keeper |

## Cadence

- **Each change:** one branch, one pull request, one named check and one proof line. Merge only when all jobs pass.
- **Each week:** the site self check runs and reports failures. The Organization Keeper closes or reassigns stale work.
- **Each month:** review this scorecard. Pick three weak rows. Give each a worker, a limit and a finish date. Retire tools that no longer earn their place.
- **Each quarter:** check the offer, price, sample report and proof pages again. Keep what is true; remove what is not.

## Limits

- A worker never weakens a check, hides a failure or writes a secret.
- A worker never pushes to `main` or merges a red pull request.
- A worker reports what changed, what was checked and what was not checked.
- A temporary tool, branch or job is retired or reassigned when its task ends.
- A new outside service needs the owner's approval and a written privacy and exit plan.

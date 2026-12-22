# Site attraction audit, part 1

A visitor read of every public page, the shared layout, the stylesheet and the
home page copy. The home page was changed in the same step; the other pages
keep their content and only gain the versioned stylesheet URL.

## What good sites of this kind do well

A small technical service sells best when the first screen answers five
questions with no scrolling:

1. **Clear promise.** One headline names the result the buyer gets, not the
   company or the method. "Your checks pass again" beats "We are a platform".
2. **Proof.** A short sample of the work, real numbers, and plain words about
   what happens after payment. A made-up sample report or a real one with the
   name removed both work.
3. **Plain price.** The amount and the billing period sit in the first screen
   and match on every page. No "contact us for pricing".
4. **One next step.** One primary action, repeated at the top and the bottom
   of the page, with the same words each time. Other actions stay quiet.
5. **Fast load.** System fonts, one small stylesheet, no scripts, no outside
   requests. The page is readable before the stylesheet arrives and fully
   readable without it.

## Shared look and static assets

- What a visitor sees: one column, dark ground with a light scheme from the
  browser setting, a small top nav with seven links, one heading, one footer.
  System fonts only, one stylesheet, no scripts, no images on the first screen.
- Weak spot: the stylesheet URL had no version, so a browser with a cached
  copy could keep old styles after an edit. Static files are cached for a long
  time by the response headers, which makes a version in the URL important.
- Fix in this step: every stylesheet link now uses
  `/static/style.css?v=<short hash of the file bytes>`. The hash is the first
  six hex characters of the SHA-256 of the file. A changed byte changes the
  URL, so the browser loads fresh CSS. The helper is `app/assets.py`.
- Weak spot: the stylesheet has no visual weight for a primary link action,
  only for `<button>` inside forms.
- Fix in this step: a `.button` link style uses the same accent colour and
  4.5:1 contrast as form buttons.

## Home page `/`

- What a visitor saw: "One universe. A novel and a game." with three cards
  about the graphic novel, the game and the shared canon, a signup form for the
  list, an optional canon panel, and a status line. The paid service was only
  reachable through the nav link "Services".
- What was weak: the strongest commercial offer was not on the home page. A
  visitor who sells or builds software lands on a page about a novel and a
  game, with no promise, no price and no service action. The first action was
  a mailing-list signup, not a way to buy the service. There was no single
  call to action repeated down the page.
- What changed in this step:
  - One headline that names the result: "GitHub Actions that keep working.
    Fixed for you, watched every month."
  - A lead in plain words on what the service does, then the price
    "$19.77 a month for each repository" and "Cancel any time."
  - One primary action, "Request a scan", as a link to the services form,
    shown after the price and again at the bottom of the page.
  - Three short cards on what the visitor gets, then one short block on who it
    is for.
  - The waitlist signup, the canon panel and the status line stay as they were,
    below the service offer, so no working feature was removed.
  - No new scripts, fonts, images or outside requests.

## Services page `/services`

- What a visitor sees: "I repair and watch GitHub Actions.", a lead for small
  teams, the exact price "$19.77 a month for each repository", "Cancel any
  time.", a four-line list of what they get, the request form, how it starts,
  how it stops, and a link to the sample report.
- What is weak: proof is one link away (the sample report) and the price note
  is a separate small paragraph with no visual tie to the price. The form
  asks for four fields plus the person question, which is fine, but the first
  screen does not show any sign of how the work is done or how fast the reply
  comes. There is no repeated call to action at the bottom of the page; the
  form sits in the middle.
- What good sites do well here: keep the price block tight with the button,
  show one line of proof next to the offer, and repeat the request action at
  the end of the page. The page already has the right words and the right
  price; the next pass can tighten the layout.

## Sample report `/sample-report`

- What a visitor sees: "A real sample report." with what was checked, counts
  by severity, the three worst findings, what to fix first, what happens when
  nothing is found, and what they get each month.
- What is weak: there is no price and no request form on this page, only two
  text links at the end. A visitor who reads the sample and is convinced has
  to click back to services to act. Headings are clear and the page loads
  fast, so this is a small gap.
- What good sites do well: put the same primary call to action and the price
  under the sample, because the proof page is where many visitors decide.

## Sample monthly report `/services/sample`

- What a visitor sees: a four-part made-up monthly report for "maple-books",
  with what was checked, found, fixed and what stays watched, then a back
  link and a request link.
- What is weak: the two end links are plain text with a dot between them, not
  a clear primary action. There is no price line on the page.
- What good sites do well: one strong action at the end, one quiet back link.

## Contact `/contact`

- What a visitor sees: one heading and one contact address line.
- What is weak: the address is still the marked placeholder in the content
  file until launch. There is no note on what to write about or when to expect
  a reply. A visitor with a question about the service has no form here.
- What good sites do well: one line on what this address is for and when a
  reply comes, plus a direct link to the service form for paid work.

## Privacy `/privacy`

- What a visitor sees: plain words on what the site keeps, how confirmation
  works, and how to remove an email address.
- What is weak: it does not mention the service request form in the same
  level of detail as the waitlist, and it does not say that requests are used
  only to reply. The words are clear and the page is short, which is a
  strength.
- What good sites do well: one short section per form, each in the same
  pattern.

## Universe, Novel, Game and Workforce pages

- What a visitor sees: one short page each for the universe, the graphic
  novel, the game and the workforce idea. Each has a heading, a lead, one
  paragraph and a link to the home list where that applies.
- What is weak: these pages sell the creative side, not the paid service, and
  they all link to the home waitlist instead of the service. With the new home
  page, the waitlist still lives at `/#signup`, so the links keep working.
  The pages are quiet and readable; they do not need a hard sell, but a nav
  that names "Services" is now the main path to revenue and is easy to miss
  on a phone.
- What good sites do well: keep the brand pages short, and make the paid
  service the most obvious next step on the page that sells things.

## 404 page

- What a visitor sees: "Page not found." with one link home.
- What is weak: nothing for a visitor looking for the service; a link to
  services next to the link home would help.
- What good sites do well: one clear link back, and never a dead end.

## Signup link and leave result pages

- What a visitor sees: "Check your email." with a removal link, or the plain
  result of a removal.
- What is weak: the signup link page still says the list is for the first
  pages and playtest; that is correct for the list, but the home page now
  leads with the service, so a visitor who lands here from the service side
  may wonder where the service went. The page is short and safe; no change is
  needed for this step.
- What good sites do well: one message, one action, no extra links.

## Fast load and public guards

- The first screen asks for one file: the stylesheet. The stylesheet has no
  `@import`, no `@font-face` and no `url()`. All colours live in two `:root`
  blocks with verified contrast. Text sizes are 16 pixels or more. All of this
  stays true after this step, and the public word, link, accessibility and
  phone layout checks still pass.

## Next passes

1. Tighten the services page: price and request action together, proof line
   near the offer, repeat the action at the end.
2. Add the primary action and price to the sample report and the sample
   monthly report.
3. Name the service in the contact page and make the nav point at it on a
   phone.
4. Keep dated text fresh and the price matching on every page.

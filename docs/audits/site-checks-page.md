# Site checks page

## Where the list comes from

The list lives in one place: `app/checks.py`, as the `CHECKS` tuple.
Each entry has a plain `name` and a sentence (`catches`) that says what it
catches. The names and sentences come from the numbered rules in
`KingVacua/pre-push-audit` (rules P1 to P23), as listed in that repo's
README rules table and its audit knowledge notes. Only checks that really run
on a repository's GitHub Actions files are listed.

`app/content.py` holds the page copy (title, eyebrow, heading, lead, nav label).
It does not hold the list.

## How it stays true

- `app/checks.py` is the single source. The `/checks` template renders it.
- The home page and other pages do not copy the list.
- A test reads `app.checks.CHECKS` and checks every entry has a name and a
  sentence.
- `scripts/link_check.py` and `scripts/access_check.py` treat `/checks` as a
  public page.

## Which tests hold it

- `tests/test_checks_page.py`: renders the page, checks each entry, checks the
  one call to action, checks the route is in the navigation, checks no price.
- `tests/test_site_templates.py`: shared layout, no price leak.
- `tests/test_discovery.py`: route discovery.
- `scripts/site_check.py` (non-browser part): full site check.

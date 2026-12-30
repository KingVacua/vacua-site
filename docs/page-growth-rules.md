# Page growth rules

The site grows only by strict rules. A page must earn its place and say
which rule it meets.

## A page must do at least one of these

1. Answer a real user need that the site answers nowhere else.
2. Offer a service or link a visitor can act on.
3. Answer a search term people really use, and answer it well.
4. Meet a legal or trust need: terms, privacy, security or status.

## A page must also state

- why it exists, using one of the four rules above
- what it adds, in one sentence
- the date it was added
- its owner

## Banned

- thin pages
- duplicate intents
- pages made only to hold keywords
- pages with no clear action or answer

## Machine check

`scripts/page_growth_check.py` fails when a public route has no register
entry, when an entry has no reason or no "what it adds" line, when two
entries claim the same intent, or when an entry points at a route that no
longer exists. The register is `data/page-register.yml`.
"""
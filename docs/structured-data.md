# Structured data

This page lists the schema.org JSON-LD blocks rendered on the site. Each value comes from `app/content.py` or another existing source. No address, phone number, or rating is invented.

## Organization

- Page: home (`/`).
- Source: `app/structured_data.py::organization_jsonld` (also `app/discovery.py::organization`).
- Values:
  - `name`: `content.site.name` (`VacuaInterval`).
  - `url`: `https://vacuainterval.com/` from `content.site.domain`.
  - `logo`: `/static/uo-logo.jpg`.
  - `sameAs`: `content.payments.paypal` and `content.payments.cashapp`.

## WebSite

- Page: home (`/`).
- Source: `app/structured_data.py::website_jsonld`.
- Values:
  - `name`: `content.site.name`.
  - `url`: `https://vacuainterval.com/` from `content.site.domain`.

## WebPage

- Pages: every public page with its own URL.
- Source: `app/structured_data.py::webpage_jsonld`, rendered in `app/templates/base.html`.
- Values:
  - `name`: the page title.
  - `description`: the page description.
  - `url`: the page canonical URL.

## Service

- Pages: services (`/services`) and pricing (`/pricing`).
- Source: `app/structured_data.py::service_jsonld`.
- Values:
  - `name`: `content.site.service_name`.
  - `description`: `content.site.default_description`.
  - `provider.name`: `content.site.name`.
  - `offers.price`: the amount parsed from `content.pricing.price`.
  - `offers.priceCurrency`: `USD`.
  - `offers.url`: `https://vacuainterval.com/services`.

## Book

- Page: novel (`/novel`).
- Source: `app/structured_data.py::book_jsonld`.
- Values:
  - `name`: `content.novel.title`.
  - `description`: `content.novel.description`.
  - `url`: `https://vacuainterval.com/novel`.

## Article and FAQPage

- Pages: guide pages (`/guides/<slug>`).
- Source: `app/structured_data.py::guide_article` and `guide_faq`.

## Share image

- File: `app/static/preview.png`.
- Size: 1200 by 630 pixels.
- Used by: `og:image`, `twitter:image`, and `image_src` in `app/templates/base.html`.

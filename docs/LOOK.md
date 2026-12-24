# The look

The site uses one small set of named values for colour, space and text width. They sit at the top of `app/static/style.css` in the block that starts with `:root`. Every rule uses these names, so a change there changes every page.

The colour, space, font-size and radius tokens now live in `app/static/css/tokens.css`, and the site header has a toggle that switches light and dark and saves the choice.

## Colour

| Name | Value | Use | Why |
| --- | --- | --- | --- |
| `--ground` | `#0c0d10` | Page background | A dark ground with a slight blue cast. It is quiet and lets the text stand out. |
| `--text` | `#f2efe6` | Main text | A warm light colour that is easy to read for a long time on the dark ground. |
| `--muted` | `#9aa0ad` | Quiet text | A softer grey-blue for supporting text. It still reads clearly. |
| `--accent` | `#e8563f` | Actions and small marks | A warm red-orange that points at the button, links and small labels. Use it in small amounts. |
| `--line` | `#262a33` | Borders and dividers | A very quiet line colour. It shapes the page without pulling attention from the words. |

When the browser asks for a light colour scheme, `@media (prefers-color-scheme: light)` overrides only these five colour names in a second `:root` block:

| Name | Light value | Use |
| --- | --- | --- |
| `--ground` | `#f7f4ec` | Page background |
| `--text` | `#15171c` | Main text |
| `--muted` | `#4a4f5c` | Quiet text |
| `--accent` | `#a32612` | Actions and small marks |
| `--line` | `#c9c5ba` | Borders and dividers |

All colours live in those two `:root` blocks. No rule writes a colour directly. The page keeps the browser's light or dark setting before the first paint.

## Space and width

| Name | Value | Use | Why |
| --- | --- | --- | --- |
| `--space-1` | `0.5rem` | Small gaps | For label gaps and tight pairs. |
| `--space-2` | `0.75rem` | Gap inside a control row | Keeps the input and button close but separate. |
| `--space-3` | `1rem` | Normal gap and phone edge | A base step that feels open on a phone. |
| `--space-4` | `1.5rem` | Card and panel padding, desktop edge | Gives panels room inside and keeps the page edge calm. |
| `--space-5` | `2rem` | Space below the intro and above the footer | Lets the first block breathe. |
| `--space-6` | `3rem` | Space between big sections and page bottom | Gives each section its own space. |
| `--measure` | `65ch` | Longest text line | Keeps lines near 65 characters for easy reading. |
| `--page` | `760px` | Widest page column | Holds a two-column card row while keeping the page compact. |
| `--radius` | `4px` | Corner roundness | A small soft edge on cards, panels and inputs. |

## Contrast

Each text colour is checked against the colour behind it in both schemes. Every body-text pair is above 4.5 to 1. Large text needs at least 3 to 1.

Dark scheme:

| Text | Background | Ratio | Where it shows |
| --- | --- | --- | --- |
| `--text` | `--ground` | 16.9:1 | Main text and paragraphs |
| `--muted` | `--ground` | 7.4:1 | Ledes, labels, footer and quiet lines |
| `--accent` | `--ground` | 5.4:1 | Eyebrows, errors and link hover |
| `--ground` | `--accent` | 5.4:1 | Button text on the accent button |
| `--ground` | `--text` | 16.9:1 | Skip link text on its light strip |

Light scheme:

| Text | Background | Ratio | Where it shows |
| --- | --- | --- | --- |
| `--text` | `--ground` | 16.3:1 | Main text and paragraphs |
| `--muted` | `--ground` | 7.5:1 | Ledes, labels, footer and quiet lines |
| `--accent` | `--ground` | 6.7:1 | Eyebrows, errors and link hover |
| `--ground` | `--accent` | 6.7:1 | Button text on the accent button |
| `--ground` | `--text` | 16.3:1 | Skip link text on its dark strip |

`--line` is only for borders and dividers, not for text.

## Shift the whole site

To change the whole look, change `--ground`, `--text` or `--accent` at the top of `app/static/style.css`; every page follows.

To make every page tighter or roomier, change the `--space-*` steps in the same block.

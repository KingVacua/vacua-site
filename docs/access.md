# Access control

Every route on the site has an explicit access tag. The tag decides who may
reach it.

## Tags

| Tag | Meaning |
| --- | --- |
| `public` | Anyone, signed in or not. |
| `member` | A site user tagged as a member of VacuaInterval.com or the company. |
| `owner` | Jermont only. |
| `machine` | Job tokens and other machine callers. |

## Default deny

A route with no tag fails the build. `scripts/access_map.py` prints every
route from the app and exits non-zero when any route is untagged. New
routes must be tagged before they can ship.

## How to tag a new route

1. Add the route to the app as usual.
2. Add one entry to `ROUTE_TAGS` in `scripts/access_map.py`, keyed by
   `(METHOD, path)` with one of `public`, `member`, `owner`, or `machine`.
3. Run `python scripts/access_map.py` and confirm it prints `PASS`.
4. If the route is `owner`, also add it to the owner route list used by
   the leak sweep and verify it returns 404 or a redirect to sign-in
   without a cookie.

## Leak sweep

The daily live site check probes every `owner` route and owner POST path
without a cookie. Any answer other than 404, 403 or a redirect to
sign-in fails the check.

## Member tag

People records carry a member status: `owner`, `member`, or `visitor`.
Only owners and members reach member data; a signed-in visitor gets
nothing. There is no public write path to set member status. The owner
sets it from the owner page, and every change is logged in Central time
with UTC behind it.

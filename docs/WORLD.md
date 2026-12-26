# VacuaInterval world and economy boundaries

This note sets the direction for the browser world and the line between cash
and game currency. It is an internal working rule, not a public promise.

## Where the site is now

- The main page at `/` is under construction. It shows the official logo, the
  under-construction notice, a link to the live service pages and the waitlist
  form.
- The service pages stay live: `/services`, `/checks`, proof pages, guides,
  privacy and contact. The service offer and its price are separate from the
  game. Service payment links never pay for game items.
- `/universe`, `/novel` and `/game` are under construction. The current game
  is not the new browser world.
- A local Godot 3D prototype lives in `game/` and is described in
  `docs/GAME.md`. It has one local saved character chosen from a character
  menu, two areas, an earn-only Sparks game wallet and one cosmetic item. It is
  not live to the public: there are no accounts or login yet, online play, cash
  purchases or payment provider, `/game` stays under construction, and
  `/game/play/` shows the browser loading page until a web export is present
  in the ignored build slot.

## Direction

The main page will become the interface for a browser social world. Players
will have avatars, meet in shared areas, interact with each other and with the
world, and unlock more areas as they take part. Some accessories and items
will be available for cash, and some for game currency. The two currencies
must stay separate in the data, in the interface and in the rules.

## Build order

1. **Now:** logo, under-construction home, live service pages, written
   boundaries, and a small visual proof of the logo.
2. **In progress:** a local Godot 3D prototype with one avatar, one safe
   area, interactions and an earn-only game wallet (see `docs/GAME.md`).
   Accounts, shared areas and public play are next; no payments.
3. **Then:** shared areas, presence, simple interactions and area unlocks
   earned by taking part.
4. **Then:** accessory and item catalog. Game-currency wallet first, with
   earn and spend rules. Cash purchases come later, after the owner approves
   the payment provider and the price list.
5. **Then:** moderation, reporting, blocking and age rules before open signup.

Each step needs its own branch, pull request, checks and proof. The World
Keeper owns the world rules and keeps this file current. The Offer Keeper
owns real-money price and payment paths. The owner decides all cash prices,
payment providers, refunds and anything that changes these boundaries.

## Two currencies, two closed loops

| Question | Cash | Game currency |
| --- | --- | --- |
| What is it | Real money paid through an approved payment provider | Points earned inside the world |
| How it is earned | Bought by the player | Earned by play, interaction and events |
| What it buys | Cash items or accessory packs, unless the owner adds more | Game-currency items, accessories and keys |
| Can it buy the other? | No | No |
| Can it become real money? | No, except a refund through the original provider | No cash-out, ever |
| Ledger | Separate cash purchase and refund records | Separate earn and spend records |
| Label in the interface | `Cash` with the real price and currency | `Game currency` with no cash value |
| Who sets the price | The owner, in one price source | The World Keeper, inside the economy rules |

## Rules

1. **No exchange.** Cash never turns into game currency, and game currency
   never turns into cash. No bundle, bonus, gift, refund or support action may
   move value across the two loops.
2. **Game currency is earned only in play.** Do not sell game currency for
   cash. Do not give game currency as a cash purchase bonus. A refund of a
   cash item removes only that cash item; it never adds or removes game
   currency.
3. **Cash items are discretionary.** Cash may sell accessories, outfits,
   decorative items or item packs. Cash must not buy area access, story
   progress, social reach or any win that others must earn through play.
   Areas unlock by taking part in the world.
4. **Same item, two choices, one grant.** If an accessory has both options,
   it has two separate listings with separate fixed prices: one in cash and
   one in game currency. Buying either grants the item once. There is no
   return, exchange or refund across the two listings.
5. **Separate wallets and ledgers.** Each player has two distinct balances
   with different names, icons and records. A purchase confirmation names the
   wallet that changed. Server code must reject any request that tries to
   spend or credit the other wallet.
6. **No player cash trading.** Players cannot trade cash items or game
   currency for real money, and cannot cash out. Gifting, if added later, is
   one-way, account-bound and logged. No paid loot boxes or random rewards.
7. **No card data on the site.** The site never stores card or bank details.
   Use an approved provider after the owner chooses it. Keep provider secrets
   out of content, logs and commits.
8. **Clear receipts and limits.** Every cash purchase shows the item, the
   fixed price, the currency, the refund rule and the support address before
   payment. Spending caps, minor and guardian rules, and tax handling are
   written here before cash sales start.
9. **Audit and recovery.** Each wallet change is an append-only record with a
   unique purchase or event id. Replays must not double-credit. Refunds
   reverse only the same wallet. Logs show ids, never secrets or full payment
   details.
10. **People first.** Avatars, chat, area access and profiles need default
    safety: report, block, plain rules and moderation. Outside services for
    accounts, payment, storage or chat need the owner's approval and a
    privacy and exit plan.

## Checks for world code

- A cash purchase cannot credit game currency, and a game-currency spend
  cannot create a cash balance.
- A cash refund reverses only its own cash item.
- An area unlock cannot be bought through a cash route.
- Every price has one source, and interface labels use `Cash` or
  `Game currency` as defined here.
- No game secret or payment detail appears in public words or logs.

Checks in place for the first slice:

- `game/tests/test_runner.gd` checks the single game wallet, append-only
  ledger, event idempotence, save validation, automatic session save,
  checksummed backup and temp recovery, progression limits on saved data, the
  cash boundary
  (`game_wallet_can_fund("cash")` is false and state has no cash or
  area-purchase method), area unlock only through all three pylons, the one
  cosmetic price in `WorldState.ITEMS`, and that the interface says
  `game currency`. It also checks that doors swing, block when closed, stay
  open for a player in the doorway, save their state, follow the day and
  night lamps, and never change scenes. It also checks the one character slot,
  character presets, natural body limits, male and female combat growth caps,
  the 3D avatar parts and that saves sanitize the chosen look and combat time.
  It also checks idle, active and winded movement, body weight from body
  measures, item `weight_kg` gear load, effort, stamina drain and recovery,
  idle and active avatar animation, and the static performance budgets.
- `tests/test_game_web.py` checks that `/game/play/` shows the loading page
  with the strict site CSP until a complete export exists, and that a present export gets only
  the scoped `wasm-unsafe-eval` CSP with no inline or eval sources.
- `tests/test_godot_check.py` and `tests/test_game_build.py` check the pinned
  toolchain, budget limits, export size limits and the CSP-clean HTML build.
- The cash purchase and cash refund checks stay open until a cash path is
  designed and approved; no cash path exists in this slice.

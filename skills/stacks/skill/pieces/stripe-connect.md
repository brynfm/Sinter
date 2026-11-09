---
name: stripe-connect
kind: piece
realm: web
status: suggested
proven_by:
description: Stripe Connect destination charges + manual payouts: a marketplace holds a seller's share until a release rule pays it out.
---

## Pick it when

- A marketplace takes the buyer's payment and pays the seller later (on delivery, after a hold).
- The platform must not keep buyers' money on its own balance.

## Pros

- Destination charges: the seller's share waits on the seller's connected account; the platform creates the payout when
  its release rule says so.
- Refunds and disputes stay under platform control.
- Wide reach (countries, methods).

## Cons

- Fees: a monthly fee per active account plus per-payout and volume fees; on small sales the fixed parts dominate
  (about 9-11% total on a 40 EUR sale, price pages 2026-11).
- Bank transfers (customer balance) cannot use `on_behalf_of`; unmatched or partial funds wait on the platform's account
  and are swept to its balance after 90 days: a licensing question for a lawyer before go-live (2026-11).
- Money path needs idempotency, webhook re-fetch and a release sweeper by lease: design them before code.

## Lessons

- Small sales lose most to fixed fees -> show sellers an itemised net estimate when they set a price (a public
  marketplace web app, 2026-11).
- Bank-transfer funds can land on the platform's balance -> legal check before go-live (a public marketplace web app,
  2026-11).

## Proven by

Not yet used by a project of the user's. Chosen after research and an independent review for a public marketplace web
app taking held payments (2026-11, build not started).

## Instead

- Separate charges and transfers, direct charges: more ledger work, or less platform control over refunds (2026-11).
- Mollie Connect: best EU-only alternative, smaller reach (2026-11).

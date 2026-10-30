---
name: thin-callbacks-pure-core
kind: piece
realm: web
status: proven
proven_by: data web app, trainer web app
description: Logic in a pure core behind named functions; GUI callbacks only wire inputs to it.
---

## Pick it when

- Any GUI app, Dash especially: callbacks are hard to test and grow fast.

## Pros

- Core tested without browser or server: fast unit tests.
- Callbacks short, readable; GUI swappable (keeps local-desktop-app's later native swap cheap).

## Cons

- Discipline, extra layer: tempting to put "just one" rule in a callback.

## Lessons

- Callback files grew past 90 KB -> logic moved to pure `src/` functions; callback module past ~400 lines = smell (a data web app, by 2026-10).

## Proven by

- A data web app: pure `src/` core under the Dash GUI; large (2026-10-21).
- A trainer web app: same split from the start; 2026-08.

## Instead

- Logic in callbacks: rejected after the 90 KB files.

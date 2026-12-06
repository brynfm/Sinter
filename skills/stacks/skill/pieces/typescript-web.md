---
name: typescript-web
kind: piece
realm: web
status: suggested
proven_by:
description: TypeScript for a public web site: tsc --noEmit, unit tests, Playwright end-to-end, dev-server run check.
---

## Pick it when

- Public site or browser app for many users; host runs only JavaScript.

## Pros

- Types catch errors before run; `tsc --noEmit` as a gate.
- Playwright end-to-end against the built site.
- Broad ecosystem for hosting and frameworks.

## Cons

- Needs Node + build chain on every dev machine.
- Framework choice churn; pick one and record why.

## Lessons

None recorded.

## Proven by

Not yet used by a project of the user's. Default from new-project's web type. Nearest: Sinter's board pages, small
TypeScript web views (2026-10).

## Instead

- Local single-user app -> dash (proven).
- Timing-critical module inside a Dash app -> clientside-js-module.

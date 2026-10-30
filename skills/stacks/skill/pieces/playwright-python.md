---
name: playwright-python
kind: piece
realm: web
status: proven
proven_by: data web app, trainer web app
description: Playwright through Python bindings: page checks, JS unit tests, end-to-end; no Node needed.
---

## Pick it when

- Browser tests in a Python project: page loads, end-to-end flows, JS unit tests.

## Pros

- Same language as the app; no Node install.
- App served in-process for tests (werkzeug `make_server` on `create_app()`).
- JS unit tests on a static harness page over a file URL, no server: fast.

## Cons

- Browser binaries to install per machine.
- Slower than unit tests: keep end-to-end tests few.

## Lessons

- Dash swallows callback exceptions -> each page check asserts browser console AND server log clean (a data web app, by 2026-10).

## Proven by

- A data web app: serves `create_app()` via `make_server`, checks pages (2026-10-21).
- A trainer web app: JS unit tests on a static harness page + one end-to-end test; 2026-08.

## Instead

- Playwright for Node: needs Node; fits typescript-web.

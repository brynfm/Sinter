---
name: clientside-js-module
kind: piece
realm: web
status: tried
proven_by: trainer web app
description: One hand-written JS module in a Dash app, no Node or bundler, for interaction a round trip cannot serve.
---

## Pick it when

- Per-keystroke, timing-critical or high-rate interaction inside a Dash app.

## Pros

- Capture, `performance.now()` timing, rendering in the browser; no round trip.
- Hands a completed log to Dash at boundaries; Dash keeps storage and pages.
- No Node, no bundler: served as a Dash asset.

## Cons

- Second language; plain JS, no typecheck. The Languages rule says TypeScript for browser code: a trainer web app
  chose plain JS to keep the machine free of Node; a module that grows -> typescript-committed-js.
- Tests need a browser (playwright-python on a static harness page).

## Lessons

- Callback per keystroke disqualifies timing (10-50 ms round trip, jitter) -> input surface in one JS module, Dash only at boundaries (a trainer web app, 2026-08).

## Proven by

- A trainer web app: whole input surface (its input module); 2026-08; one module, one project: tried.

## Instead

- Dash callback per keystroke: rejected (timing).
- Module grows large or needs types -> TypeScript with a build (typescript-web); adds Node.

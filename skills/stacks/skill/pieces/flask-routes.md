---
name: flask-routes
kind: piece
realm: web
status: tried
proven_by: data web app
description: Plain Flask routes beside Dash for pages Dash should not own, e.g. login; security headers.
---

## Pick it when

- Page must work before or without Dash's JS bundle: login.
- Response headers or raw HTTP control needed.

## Pros

- No circular dependency with Dash's JS bundle.
- Full control: security headers, redirects.

## Cons

- Second routing style in one app.
- Auth is own code to maintain: hashing, rate limit, HTTPS.

## Lessons

- Login as a Dash page -> circular dependency with Dash's JS bundle -> plain Flask route (a data web app, by 2026-10).

## Proven by

- A data web app: login route + security headers; login on by default, hashed password, rate limit, self-signed
  HTTPS; flags `--no-password`, `--no-https` (2026-10-21). One route: tried, not a pattern yet.

## Instead

- Login as a Dash page: rejected (circular dependency).
- No login on a localhost-only app: allowed via `--no-password`; LAN exposure needs it.

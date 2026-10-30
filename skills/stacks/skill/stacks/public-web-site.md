---
name: public-web-site
kind: stack
realm: web
status: suggested
proven_by:
description: Public web site or web app for many users: TypeScript, typecheck, unit + Playwright end-to-end gates.
---

## Pick it when

- Site or app served to the public or many users; host runs only JavaScript in the browser.

## Not for

- Local single-user data app -> local-data-web-app (proven).
- Desktop app -> local-desktop-app.

## Pieces

- [typescript-web](../pieces/typescript-web.md): language, typecheck, tests, dev-server run check
- [gate-scripts](../pieces/gate-scripts.md): gates exit non-zero, quiet output
- [vercel](../pieces/vercel.md): hosting, previews per branch, AI agent runtime (optional)

## Proven by

Not yet used by a project of the user's. Default from new-project's former web type (TypeScript, `tsc --noEmit`, unit
tests, Playwright end-to-end, dev-server run check).

## Gaps

- No framework, hosting, auth or database chosen: research per project (knowledge skill), record why.

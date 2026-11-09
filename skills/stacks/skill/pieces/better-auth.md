---
name: better-auth
kind: piece
realm: web
status: suggested
proven_by:
description: Better Auth: self-hosted sign-in for a TypeScript web app; users in the app's own database, passkeys and 2FA as plugins.
---

## Pick it when

- A public TypeScript web app that keeps its users in its own database, with no per-user fees.
- Passkeys, 2FA or admin roles are wanted as plugins rather than built by hand.

## Pros

- Self-hosted: user data stays in the app's database; no per-user pricing.
- Plugins for passkey, 2FA, admin.
- Guest flows (an order without an account) sit beside it as the app's own hashed tokens.

## Cons

- The app owns auth security: the security session audits it; patch releases are the app's job.

## Lessons

None recorded: chosen, not built yet.

## Proven by

Not yet used by a project of the user's. Chosen after research and an independent review for a public marketplace web
app (Better Auth 1.7; 2026-11, build not started).

## Instead

- Auth.js, Clerk: per-user pricing or data off-site (2026-11).
- Lucia: archived (2026-11).

---
name: nextjs
kind: piece
realm: web
status: suggested
proven_by:
description: Next.js on Node LTS with TypeScript: pages, server actions and API routes in one codebase for a public web app.
---

## Pick it when

- A public web app (public-web-site) with pages, forms and an API in one TypeScript codebase.
- The host runs it first-class (vercel); i18n and an accessible component library sit on the app's own CSS tokens.

## Pros

- One codebase for pages, server actions and API routes; one test and type gate.
- i18n (next-intl) and accessible components (react-aria-components) fit over existing design tokens.
- Largest ecosystem for auth and payments among the frameworks weighed (a public marketplace web app, 2026-11).

## Cons

- Needs Node and a build chain on every dev machine (typescript-web).
- Edge runtimes lag the Node runtime: a Workers host via an adapter had gaps for this version (2026-11).

## Lessons

None recorded: chosen, not built yet.

## Proven by

Not yet used by a project of the user's. Chosen after research and an independent review for a public marketplace web
app taking held payments (Next.js 16.4, Node 26 LTS, TypeScript 6.0; design closed 2026-11, build not started).

## Instead

- Remix / React Router, SvelteKit, Astro: smaller ecosystem for auth and payments (2026-11).
- A local single-user app -> dash (proven).

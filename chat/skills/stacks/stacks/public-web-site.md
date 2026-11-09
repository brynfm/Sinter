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

- Local single-user data app -> a local stack (not in this pack).
- Desktop app -> local-desktop-app.

## Pieces

- [typescript-web](../pieces/typescript-web.md): language, typecheck, tests, dev-server run check
- [gate-scripts](../pieces/gate-scripts.md): gates exit non-zero, quiet output
- [vercel](../pieces/vercel.md): hosting, previews per branch, AI agent runtime (optional)
- [nextjs](../pieces/nextjs.md): framework for an app with pages, forms and an API (optional)
- [postgres-drizzle](../pieces/postgres-drizzle.md): database where money or locks matter; two test tiers (optional)
- [better-auth](../pieces/better-auth.md): self-hosted sign-in, passkeys, 2FA (optional)
- [stripe-connect](../pieces/stripe-connect.md): marketplace payments held until release (optional)

## Tools

Skills, plugins and mods that suit this kind of app; status as entries, `declined` = considered, not to be proposed (why given).

- website skill (suggested): honest pages (no invented facts), a check against AI-looking design, a light SEO check; Python, no Node.
- design-direction skill (suggested): visual direction (palette, type, layout) before the build.
- humanizer skill (suggested): page copy, after the website skill's copy limits.
- claude-seo (declined, 2026-11): 26 skills, 19 agents and an edit hook for one audit; the website skill's SEO check covers the free checks.
- MotionSites (declined, 2026-11): sells a paid catalogue in every reply; pages play videos from its servers; 40-60k tokens a use.

## Proven by

Not yet used by a project of the user's. Default from the author's project template (TypeScript, `tsc --noEmit`, unit
tests, Playwright end-to-end, dev-server run check).

## Gaps

- Framework, database, auth and payments: one researched set (nextjs, postgres-drizzle, better-auth, stripe-connect,
  2026-11), none built yet; another project still researches its own (knowledge skill) and records why.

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
- [nextjs](../pieces/nextjs.md): framework for an app with pages, forms and an API (optional)
- [postgres-drizzle](../pieces/postgres-drizzle.md): database where money or locks matter; two test tiers (optional)
- [better-auth](../pieces/better-auth.md): self-hosted sign-in, passkeys, 2FA (optional)
- [stripe-connect](../pieces/stripe-connect.md): marketplace payments held until release (optional)
- [pwa](../pieces/pwa.md): install + offline, when users return to it as an app (suggested, optional)

## Roles

These roles build on the project’s core team. Reuse a role that already covers the work. Open a session for an additional role when its first work arrives.

A public marketplace project used architect, frontend, backend, tests, security and brand during design (2026-11).

- architect (tried): leads the stack recommendation and design across roles, including interfaces, open questions, acceptance checks and the handoff to builders. For a shared change, give each role the other role's record and commit (2026-11). Opens: first stack or cross-domain design decision.
- frontend (tried): owns pages, components, design tokens and localised UI. Opens: first real page.
- backend (tried): owns APIs, business logic and jobs. It can also cover the database, payments and sign-in while they share one design. Opens: first API beyond a stub.
- auth (suggested): takes over sign-in, user sessions and permissions once they outgrow backend. Security audits the implementation. Opens: first login that needs a separate owner.
- database (suggested): takes over schema, migrations, query cost and data repairs once they outgrow backend. Opens: first migration on important data that needs a separate owner.
- tests (tried): owns the test map, tiers, budget and gate scripts. The backup role owns the backup plan. Builders own their feature tests. Opens: with the design.
- security (tried): defines the threat model and acceptance checklist during design, plans audits for each trust boundary and reports findings to the responsible roles. Opens: with the design, before code.
- brand (tried): researches name viability, trademarks, name clashes, domains and handles. Opens: only when a name is at stake.
- platform (suggested): owns the hosting estate: servers, domains, DNS and CDN, cloud and host accounts, deploy jobs and their runbooks; runs the hosting-checklist piece. One per estate. Opens: first server, domain or deploy job outside the dev machine.

## Tools

Skills, plugins and mods that suit this kind of app; status as entries, `declined` = considered, not to be proposed (why given). Outside tools: the toolbox skill sets them up, per project, on the user's yes.

- website skill (suggested): honest pages (no invented facts), a check against AI-looking design, a light SEO check; Python, no Node.
- frontend-design plugin (suggested): visual direction (palette, type, layout) before the build.
- humanizer skill (suggested): page copy, after the website skill's copy limits.
- Playwright CLI, toolbox (suggested): the session works the page itself (click, screenshot, console, network).
- Hallmark, toolbox (suggested): the same job where Node is installed: design skill + its own checker, more polish, more tokens a page (toolbox entry: Cost and trust). Free; its image generation is paid: left off. Compare with the website skill on the first site.
- website-pack, toolbox (suggested): once a page is live or runs: access (WCAG), speed, lost search traffic, AI answers, conversion; the website skill's checker goes first. Free; the paid tools it names are left off.
- claude-seo (declined, 2026-11): 26 skills, 19 agents and an edit hook for one audit; the website skill's SEO check covers the free checks.
- MotionSites (declined, 2026-11): sells a paid catalogue in every reply; pages play videos from its servers; 40-60k tokens a use.

## Proven by

Not yet used by a project of the user's. Default from new-project's former web type (TypeScript, `tsc --noEmit`, unit
tests, Playwright end-to-end, dev-server run check).

## Gaps

- Framework, database, auth and payments: one researched set (nextjs, postgres-drizzle, better-auth, stripe-connect,
  2026-11), none built yet; another project still researches its own (knowledge skill) and records why.

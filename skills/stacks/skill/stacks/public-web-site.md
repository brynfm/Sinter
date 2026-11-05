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

## Sessions

A map to propose from; each opens when its first real work arrives. Backup, tests, security: every project (`/sessions suggest`).

- frontend (suggested): pages, components, design tokens, browser tests. Not APIs. Opens: first real page.
- backend (suggested): APIs, business logic, jobs. Not schema changes, not sign-in. Opens: first API past a stub.
- auth (suggested): sign-in, sessions, permissions. Builds them; the security session audits them. Opens: first login.
- database (suggested): schema, migrations, query cost, data fixes. Not business logic. Opens: first migration on data that matters.

## Tools

Skills, plugins and mods that suit this kind of app; status as entries, `declined` = considered, not to be proposed (why given). Outside tools: the toolbox skill sets them up, per project, on the user's yes.

- website skill (suggested): honest pages (no invented facts), a check against AI-looking design, a light SEO check; Python, no Node.
- frontend-design plugin (suggested): visual direction (palette, type, layout) before the build.
- humanizer skill (suggested): page copy, after the website skill's copy limits.
- Playwright CLI, toolbox (suggested): the session works the page itself (click, screenshot, console, network).
- Hallmark, toolbox (suggested): the same job where Node is installed: design skill + its own checker, more polish, more tokens a page (toolbox entry: Cost and trust). Free; its image generation is paid: left off. Compare with the website skill on the first site.
- claude-seo (declined, 2026-11): 26 skills, 19 agents and an edit hook for one audit; the website skill's SEO check covers the free checks.
- MotionSites (declined, 2026-11): sells a paid catalogue in every reply; pages play videos from its servers; 40-60k tokens a use.

## Proven by

Not yet used by a project of the user's. Default from new-project's former web type (TypeScript, `tsc --noEmit`, unit
tests, Playwright end-to-end, dev-server run check).

## Gaps

- No framework, hosting, auth or database chosen: research per project (knowledge skill), record why.

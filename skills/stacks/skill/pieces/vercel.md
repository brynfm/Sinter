---
name: vercel
kind: piece
realm: web
status: suggested
proven_by:
description: Vercel: managed hosting and agentic infrastructure for public web apps and AI agents; serverless, pay per use.
---

## Pick it when

- A public web site or app (public-web-site): deploy on git push, a preview per branch, global CDN, no server to run.
- An app with AI agents: one vendor for the agent's runtime: AI SDK, AI Gateway (one key, many model providers),
  Sandbox (isolated microVMs for code an agent writes), Workflow SDK (durable long-running agents).
- TypeScript or Next.js front ends first; Python back ends (Flask, FastAPI) run too.

## Pros

- Git push -> deploy; a preview URL per branch or pull request.
- Fluid compute bills active CPU time, not time spent waiting on a model (Vercel platform page, 2026-10).
- Agent pieces under one roof: AI Gateway routes 200+ models (Vercel platform page, 2026-10).
- Free Hobby tier to try it.

## Cons

- Serverless: no lasting local disk, so SQLite (sqlite-sqlalchemy-alembic) does not fit; data needs a hosted store
  (Postgres, blob or key-value, from its marketplace).
- Python runtime labelled Beta on all plans (Vercel docs, 2026-10). Dash keeps state on its server and runs long
  callbacks: a poor fit.
- Long-lived processes (windows-service-and-tasks, daemon-thread-jobs) do not run as they are: they need Workflow SDK
  or scheduled jobs.
- Lock-in for the agent pieces; a usage-based bill can surprise.
- Hobby is non-commercial, and fair use counts advertising a product for sale as commercial: a public site that
  sells, even a pre-launch catalogue, needs Pro (2026-11).
- Marketplace serverless Postgres: compute scales to zero only when idle, pooled connections run in transaction mode
  (no session advisory locks or LISTEN; `FOR UPDATE SKIP LOCKED` inside one transaction works) (2026-11).
- Data and code leave the user's machine: a work project checks its employer's rules first.

## Lessons

- Hobby forbids selling -> develop locally until go-live, then Pro (a public marketplace web app, 2026-11).
- Removing a Marketplace database integration deletes its databases and data -> backups off-platform (object storage
  under another account); never uninstall the integration to tidy up (a public marketplace web app, 2026-11).
- A per-minute cron (a release sweeper) keeps serverless Postgres awake -> budget the always-on floor (about 20 USD a
  month at the smallest compute size, prices 2026-11) or run it less often (a public marketplace web app, 2026-11).
- Pooled transaction mode drops session advisory locks -> lease rows instead; migrations over the direct URL (a
  public marketplace web app, 2026-11).

## Proven by

Not yet used by a project of the user's. Chosen for a public marketplace web app (Pro, EU region, Marketplace
Postgres, Blob for images; one account and bill, per-minute cron on Pro; decided, not deployed, 2026-11). Added at the
user's request, 2026-10-21; facts from Vercel's platform and
Python runtime pages (web, 2026-10-21), unverified by use.

## Instead

- A local single-user app -> stay on the user's own machine (local-data-web-app, windows-service-and-tasks): no
  bill, no data leaving it.
- A long-running Python back end with SQLite -> a VM or container host (none proven; research).
- Render: always-on, simple pricing. A small VPS with Coolify: cheapest, but no point-in-time restore and all patching
  by the operator. Cloudflare Workers via OpenNext: Node runtime gaps for Next.js 16 (all 2026-11).
- Running agent-written code on the user's machine: nothing proven; Vercel Sandbox is the one candidate recorded.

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
- Lock-in for the agent pieces; a usage-based bill can surprise; the Hobby tier is for non-commercial use.
- Data and code leave the user's machine: a work project checks its employer's rules first.

## Lessons

None recorded.

## Proven by

Not yet used by a project of the user's. Added at the user's request, 2026-10-21; facts from Vercel's platform and
Python runtime pages (web, 2026-10-21), unverified by use.

## Instead

- A local single-user app -> stay on the user's own machine (local-data-web-app, windows-service-and-tasks): no
  bill, no data leaving it.
- A long-running Python back end with SQLite -> a VM or container host (none proven; research).
- Running agent-written code on the user's machine: nothing proven; Vercel Sandbox is the one candidate recorded.

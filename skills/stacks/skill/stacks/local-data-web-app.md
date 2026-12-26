---
name: local-data-web-app
kind: stack
realm: web
status: proven
proven_by: data web app, trainer web app
description: Python + Dash app served on localhost: data, charts, tables, one user on own machine.
---

## Pick it when

- Single user (or own LAN), own machine, data-heavy: tables, charts, forms, jobs.
- GUI wanted without a JS build chain; core logic in Python.
- Same shape across many apps wanted: familiar tools, not a fresh choice each time.
- Language by where the code runs: the code written is Python on the server; the browser runs Dash's own JS.
  TypeScript-for-web-pages applies where the page code is written by hand (public-web-site).

## Not for

- Public site, many users, SEO -> public-web-site.
- Per-keystroke or frame-timed interaction as the whole app -> add clientside-js-module, or rethink.
- Installer-packaged desktop product -> local-desktop-app (gap).

## Pieces

- [python](../pieces/python.md): language for core, GUI, tests, scripts
- [dash](../pieces/dash.md): GUI framework, pages + callbacks
- [plotly](../pieces/plotly.md): charts, one shared template
- [design-tokens-mirror](../pieces/design-tokens-mirror.md): one palette for CSS and Python-styled widgets
- [thin-callbacks-pure-core](../pieces/thin-callbacks-pure-core.md): logic in a pure core, callbacks wire only
- [sqlite-sqlalchemy-alembic](../pieces/sqlite-sqlalchemy-alembic.md): storage + migrations
- [playwright-python](../pieces/playwright-python.md): browser tests
- [gate-scripts](../pieces/gate-scripts.md): test, lint, run-check gates
- [decision-records](../pieces/decision-records.md): why each choice was made
- [flask-routes](../pieces/flask-routes.md): pages outside Dash, e.g. login (optional)
- [clientside-js-module](../pieces/clientside-js-module.md): timing-critical interaction in the browser (optional)
- [daemon-thread-jobs](../pieces/daemon-thread-jobs.md): background page jobs in-process (optional)
- [windows-service-and-tasks](../pieces/windows-service-and-tasks.md): long-running workers, unattended jobs (optional)
- [mcp-thin-adapter](../pieces/mcp-thin-adapter.md): typed access for sessions, a third adapter over the core (optional)
- [encrypted-archive-backup](../pieces/encrypted-archive-backup.md): data and secrets git does not hold (optional)

## Roles

These roles build on the project’s core team. Reuse a role that already covers the work. Open a session for an additional role when its first work arrives.

- core (suggested): owns calculations, domain logic and reference results. Opens: first calculation people rely on.
- GUI (suggested): owns pages, callbacks, charts and design tokens. Opens: when pages grow beyond a handful.
- data (suggested): handles intake, schemas, migrations and storage upkeep. Opens: first outside data feed.
- services (suggested): handles Windows services, scheduled tasks, watchdogs and deployments. Opens: first worker that outlives the GUI.
- platform (suggested): takes over hosting once the app leaves the own machine or LAN: server, domain, cloud or host account, deploy jobs; services keeps deployments on the own machine. Opens: first server, domain or deploy job beyond the own machine or LAN.

## Tools

Skills, plugins and mods that suit this kind of app; status as entries, `declined` = considered, not to be proposed (why given). Outside tools: the toolbox skill sets them up, per project, on the user's yes.

- redesign-page skill (tried): a page of a Dash GUI designed in Claude Design, merged through shared tokens.
- Playwright CLI, toolbox (suggested): the session works the running app itself (click, screenshot, console).

## Proven by

- A data web app: data web app with background jobs; in use before 2026-07; ~448 test files, 158 decision
  records (2026-10-21). Uses every core piece + flask-routes, daemon-thread-jobs, windows-service-and-tasks.
- A trainer web app: a trainer app, local web app used as a desktop app; 123 commits 2026-08-11..14. Core pieces +
  clientside-js-module.

## Gaps

- Packaging into an installer: none proven; app runs from source.
- Multi-user hosting: Postgres deferred, not tried (see sqlite-sqlalchemy-alembic).

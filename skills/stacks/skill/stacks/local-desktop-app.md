---
name: local-desktop-app
kind: stack
realm: desktop
status: gap
proven_by:
description: Desktop app for the user: proven only as a local web app in the browser; native toolkits unproven.
---

## Pick it when

- App runs on one machine for its user, opened like a desktop program.
- Proven route today = local web app in the browser (a trainer web app); a native need -> the Gaps below.

## Not for

- Needs native OS integration (tray, file associations, offline installer, OS widgets): nothing proven; research.
- Public or multi-user -> public-web-site.

## Pieces

- [python](../pieces/python.md): language for core, GUI, tests
- [dash](../pieces/dash.md): GUI in the browser
- [plotly](../pieces/plotly.md): charts
- [design-tokens-mirror](../pieces/design-tokens-mirror.md): one palette
- [thin-callbacks-pure-core](../pieces/thin-callbacks-pure-core.md): pure core, GUI swappable later
- [sqlite-sqlalchemy-alembic](../pieces/sqlite-sqlalchemy-alembic.md): local storage
- [clientside-js-module](../pieces/clientside-js-module.md): responsive input, timing in the browser
- [playwright-python](../pieces/playwright-python.md): browser tests
- [gate-scripts](../pieces/gate-scripts.md): gates
- [decision-records](../pieces/decision-records.md): why each choice was made

## Proven by

Status gap: no native desktop app in the user's projects. Nearest: a trainer web app run as a local web
app used as a desktop app (2026-08; 123 commits 2026-08-11..14).

## Gaps

- No native toolkit proven. Candidates a session would research: a Qt binding, a web-view shell. Unproven; say so.
- No packaging into an installer proven.
- Pure core (thin-callbacks-pure-core) keeps a later GUI swap cheap.

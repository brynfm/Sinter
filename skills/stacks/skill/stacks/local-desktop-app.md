---
name: local-desktop-app
kind: stack
realm: desktop
status: gap
proven_by:
description: Desktop app for the user: proven only as a local web app in the browser; one native route tried, not proven.
---

## Pick it when

- App runs on one machine for its user, opened like a desktop program.
- Proven route today = local web app in the browser (a trainer web app); a native need -> the Gaps below.
- Small always-running Windows tool with a live view -> egui-eframe-tray + rust (tried).

## Not for

- Needs native OS integration (file associations, offline installer, OS widgets): nothing proven; researched candidates tauri, electron (suggested). Windows tray: tried, egui-eframe-tray.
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
- [egui-eframe-tray](../pieces/egui-eframe-tray.md): native route, tried
- [tauri](../pieces/tauri.md): web-view shell, Rust core (suggested, optional)
- [electron](../pieces/electron.md): web-view shell with own Chromium (suggested, optional)

## Roles

These roles build on the project’s core team. Reuse a role that already covers the work. Open a session for an additional role when its first work arrives.

- core (tried): owns the pipeline, profiles, tuning window, gates, specs and plans. Opens: at the start.
- hardware (tried): owns the protocol, firmware and setup for a device or sensor. Opens: first device work beyond a stub.
- model (tried): owns datasets, training, evaluation and inference. Core handles integration. Opens: the app trains its own model.
- site (tried): owns the website and store pages. Opens: the app ships to others.
- platform (suggested): owns the site's hosting: server or host account, domain, DNS, deploy jobs; runs the hosting-checklist piece; site keeps the pages. Opens: first server, domain or deploy job for the site.

## Tools

Skills, plugins and mods that suit this kind of app; status as entries, `declined` = considered, not to be proposed (why given). Outside tools: the toolbox skill sets them up, per project, on the user's yes.

- REA, toolbox (suggested): read a shipped app with no source (installer, Electron, binary) to back a claim.

## Proven by

Status gap: native route days old, not proven: a native desktop app with hardware input, egui-eframe-tray + rust
(2026-10). Nearest proven: a trainer web app run as a local web
app used as a desktop app (2026-08; 123 commits 2026-08-11..14).

## Gaps

- No native toolkit proven: egui-eframe-tray tried, unknown for a large forms-heavy app. Other candidates, not tried: a Qt binding; web-view shells tauri and electron researched 2026-12 (pieces). Say so.
- No packaging into an installer proven (tauri and electron pieces describe the routes).
- Pure core (thin-callbacks-pure-core) keeps a later GUI swap cheap.

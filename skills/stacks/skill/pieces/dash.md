---
name: dash
kind: piece
realm: web
status: proven
proven_by: data web app, trainer web app
description: Dash + dash-bootstrap-components: Python-only GUI for local data apps; no JS build chain.
---

## Pick it when

- Local single-user data app: tables, charts, forms. GUI in Python, no Node or bundler.

## Pros

- Plotly native; dash-bootstrap-components dark theme (DARKLY) in both apps.
- Pages split `gui/{layouts,callbacks,components,services}`.
- ROUTES dict path -> layout function + `render_page()` usable without a server -> smoke test renders every page
  in milliseconds (a trainer web app).

## Cons

- Server round trip per interaction: 10-50 ms with jitter (a trainer web app, 2026-08).
- Callback exceptions swallowed into the page: silent failures.
- Callback modules grow without discipline.

## Lessons

- Callback exceptions swallowed into the page -> tests assert on browser console AND server log (a data web app, by 2026-10).
- Callback files grew past 90 KB -> thin-callbacks-pure-core; callback module past ~400 lines = smell (a data web app, by 2026-10).
- Callback per keystroke disqualifies timing -> clientside-js-module, Dash only at boundaries (a trainer web app, 2026-08).
- HTML number input accepts only min + n * step; off-lattice value reaches the callback as None, no warning; callbacks defaulting None ran a different setting from the one on screen and reported the typed one; audit of dozens of fields found some rejecting their own default -> one shared step helper; required field refuses None; test types an off-step value, asserts used or refused (a data web app, 2026-08).

## Proven by

- A data web app: whole GUI of the app; before 2026-07; large (2026-10-21).
- A trainer web app: all pages of a trainer app; 2026-08.

## Instead

- Per-keystroke or frame-timed UI -> clientside-js-module inside Dash.
- Page that must load outside Dash's JS bundle (login) -> flask-routes.
- Public site -> typescript-web.
- Dash background callbacks for jobs: rejected, too heavy (ADR-0052) -> daemon-thread-jobs.

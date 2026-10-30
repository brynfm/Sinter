---
name: plotly
kind: piece
realm: web
status: proven
proven_by: data web app, trainer web app
description: Plotly charts in Dash apps with one shared template; matplotlib only in offline scripts.
---

## Pick it when

- Interactive charts in a Dash app.

## Pros

- Native in Dash; zoom, hover, legends free.
- One shared template = same look on every chart; values from design-tokens-mirror.

## Cons

- Styling lives in Python, apart from CSS -> drifts unless mirrored (design-tokens-mirror).
- Large series = heavy page payload; downsample first.

## Lessons

None recorded.

## Proven by

- A data web app: all GUI charts; before 2026-07 (2026-10-21).
- A trainer web app: progress charts; 2026-08.

## Instead

- matplotlib: static images; kept for scripts only.

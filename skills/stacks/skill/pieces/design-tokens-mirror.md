---
name: design-tokens-mirror
kind: piece
realm: web
status: proven
proven_by: data web app, trainer web app
description: CSS custom-property tokens + semantic CSS, mirrored by a Python theme for tables and charts; test-locked.
---

## Pick it when

- Dash app: HTML styled by CSS, DataTable and Plotly styled from Python. One palette for both.
- A look shared across projects: adopt a design system (the design-systems skill); theme.py builds on its design_tokens.py.

## Pros

- `tokens.css` (custom properties) + semantic `style.css`; no per-page CSS.
- `theme.py` mirrors tokens for DataTable and Plotly; a test locks the mirror.
- Errors carry a non-colour signal too (not colour alone).

## Cons

- Two copies by design: mirror test mandatory; a token change touches both.

## Lessons

- Palette drifted between CSS and Python -> tokens mirrored in `theme.py`, locked by a test (a data web app ADR-0049, before 2026-08).

## Proven by

- A data web app: ADR-0049; whole GUI (2026-10-21).
- A trainer web app: copied the pattern, mirror test `tests/test_theme.py`; 2026-08.

## Instead

- Per-page CSS: rejected, drift.
- CSS only: DataTable and Plotly need values in Python.

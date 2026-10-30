---
name: redesign-page
description: Redesign or create a page of the Dash GUI via Claude Design (claude.ai), then merge the returned self-contained HTML mockup into the codebase through ONE shared design-token + component-class architecture (no per-page CSS). Use when the user runs /redesign-page, references redesigning or creating a GUI page, wants to turn a Claude Design HTML artifact into Dash layout code, or asks about the app's styling/theme architecture.
---

# Redesign Page

Two-phase loop that turns a page redesign into mergeable code while keeping ONE
shared styling system. The user designs in **Claude Design** (claude.ai / artifacts);
this skill writes the brief that goes in, and merges the HTML that comes out.

Target app: the Plotly **Dash 4.x + dash-bootstrap-components** GUI of the project,
`<app>/gui/`. Pages are Python functions `create_<page>_layout()` in
`gui/layouts/`, wired by route in `gui/app.py`, styled by `gui/assets/*.css`.

## The one styling rule

**Values live in tokens; pages reuse classes; nothing gets its own CSS file.**
- `gui/assets/tokens.css` — `:root` CSS variables = the single source of truth for
  every colour, spacing, radius, type size.
- `gui/theme.py` — a Python mirror of those values, for the places Dash needs raw
  hex *in Python* (`DataTable` `style_*`, Plotly figures, `CHART_COLORS`).
- Shared, **semantic** component classes (`.surface-card`, `.metric-card`) in the
  shared CSS, reused across pages. New visuals → new shared class or new token,
  **never** a `<page>.css` and **never** a fresh hardcoded hex where a token exists.

See [REFERENCE.md](REFERENCE.md) for the token list, `theme.py` shape, and the
HTML→Dash mapping table.

## Invocation & mode detection

`/redesign-page <page>` (e.g. `home`, `reports`, a new name) — pick the mode by state:

1. **INIT-THEME** — run first if `gui/assets/tokens.css` + `gui/theme.py` don't exist
   yet (or on `/redesign-page --init-theme`). Bootstrap the token architecture once,
   then continue. See [REFERENCE.md](REFERENCE.md) § Bootstrap.
2. **BRIEF** — no `redesign/<page>/design.html` yet → write the brief.
3. **MERGE** — a design artifact present (`design.html`, else `<page>.html`, else the
   newest `*.html` in the folder — users often keep the downloaded name) and newer than
   any `MERGE_NOTES.md` → merge it.
4. Already merged → report, offer to iterate (re-brief) or re-merge.

`redesign/` lives at the app root (sibling of `gui/`). One sub-folder per page:
`redesign/<page>/{brief.md, design.html, MERGE_NOTES.md}`.

## BRIEF mode — checklist

1. Resolve the page. Existing → run `python <skill>/scripts/inventory_page.py <page>`
   to capture its route, every component **id** (across *all* the page's callback
   modules, not just `<page>_callbacks.py`), and `dcc.Store/Interval` ids.
   New → ask the user 2-3 lines on purpose, the data it shows, and key controls.
2. Read `gui/assets/tokens.css` + `gui/theme.py` so the brief carries the live palette.
3. Fill [templates/brief_template.md](templates/brief_template.md): purpose, the full
   control/data inventory (so nothing is lost), the design-system constraints, and the
   output contract (one self-contained `.html`, our token names, `data-dash-id` on each
   interactive element, realistic sample data, no build tooling). Save to
   `redesign/<page>/brief.md`.
4. Tell the user: paste `brief.md` into Claude Design → download the artifact as
   `redesign/<page>/design.html` → re-run `/redesign-page <page>`.

## MERGE mode — checklist

1. Read `design.html`; re-run the inventory script for the page. Build the **id set
   that MUST survive** (every id the callbacks reference). This is the #1 risk. A page's
   callbacks routinely **span several modules** (`<page>_callbacks.py` +
   `<page>_persistence_callbacks.py` + …); the script now finds them all (sibling filename
   + id-usage), but still `Glob gui/callbacks/*<page>*` to sanity-check, and make sure
   every form field a callback **writes back** (e.g. a load-preset) survives the rewrite.
2. Reconcile visuals **adapt-to-palette**: map the mockup's colours/spacing onto
   existing tokens; propose NEW tokens only where genuinely needed; never silently
   change global tokens. (A bold full reskin → confirm with the user first.)
3. Write `redesign/<page>/MERGE_NOTES.md`: HTML→Dash component map, class/token
   changes, files touched, preserved-id list. See [REFERENCE.md](REFERENCE.md) § Merge.
4. Apply: rewrite `create_<page>_layout()` with `dbc`/`html` + shared classes,
   **preserving every id, `dcc.Store`, `dcc.Interval`, and callback prop**. Add new
   shared classes to the shared CSS and new tokens to `tokens.css` (+ `gui/theme.py`).
   New page → also do § New page registration in [REFERENCE.md](REFERENCE.md).
5. Verify (don't skip): `python -c "from gui.app import create_app; create_app()"`
   then render the page function. Optionally the Playwright click-through from
   `CLAUDE.md`. Record the result in `MERGE_NOTES.md`.

## Guardrails

- Preserve behaviour: a merge that drops or renames a callback id breaks the page.
  When in doubt, keep the id and restyle around it.
- No per-page CSS files; no new hardcoded hex when a token fits; keep `tokens.css`
  and `theme.py` in lockstep.
- Stay surgical — touch only the page's layout (+ shared CSS/theme for genuinely new
  tokens). For a deeper styling-architecture pass, defer to
  `/improve-codebase-architecture`.

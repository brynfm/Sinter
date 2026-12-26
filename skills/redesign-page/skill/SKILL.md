---
name: redesign-page
description: Redesign or create a Dash GUI page via Claude Design, then merge the returned HTML mockup into code through one shared design-token + component-class system. Use for /redesign-page, redesigning or creating a GUI page, a Claude Design artifact into Dash code, or the app's styling/theme setup.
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
- `gui/theme.py` — builds from those values (the generated `design_tokens` module when
  a design system is adopted), for the places Dash needs raw hex *in Python*
  (`DataTable` `style_*`, Plotly figures, `CHART_COLORS`).
- Shared, **semantic** component classes (`.surface-card`, `.metric-card`) in the
  shared CSS, reused across pages. New visuals → new shared class or new token,
  **never** a `<page>.css` and **never** a fresh hardcoded hex where a token exists.

See [REFERENCE.md](REFERENCE.md) for the token list, `theme.py` shape, and the
HTML→Dash mapping table.

## Invocation & mode detection

`/redesign-page <page>` (e.g. `home`, `reports`, a new name) — pick the mode by state.

Every run (INIT-THEME, BRIEF, MERGE) starts with
`python "$HOME/.claude/skills/design-systems/design_system.py" check` (`python3` where
`python` is absent). It says `edited here`, `missing` or a newer source: tell the user
before BRIEF or MERGE; never hand-edit the generated files.

1. **INIT-THEME** — run first if `gui/assets/tokens.css` + `gui/theme.py` don't exist
   yet (or on `/redesign-page --init-theme`).
   - Adopted (a design system in `.claude/design-system.json`): no `tokens.css`
     bootstrap. The system's `tokens.css` and `design_tokens.py` are already in the
     project (adopt with `--to web=gui/assets --to python=gui`). `gui/theme.py` imports
     `design_tokens` and keeps only the app's own parts (table styles, chart colours,
     Plotly template). `check` lists them elsewhere: re-adopt with those `--to` (moves
     unedited copies).
   - Not adopted: bootstrap the token architecture once with the D1 token names, then
     continue. See [REFERENCE.md](REFERENCE.md) § Bootstrap.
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
2. Read `gui/assets/tokens.css` + `gui/theme.py` (adopted: also `design_system.py show <name>`
   and the guidance it names) so the brief carries the live palette.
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
   Adopted: new tokens go to `gui/assets/tokens.local.css` (Dash loads assets alphabetically:
   `tokens.css`, then `tokens.local.css`), or back into the design system (its owner's
   change, then `design_system.py release`); never into the generated `tokens.css`.
   New page → also do § New page registration in [REFERENCE.md](REFERENCE.md).
5. Verify (don't skip): `python -c "from gui.app import create_app; create_app()"`
   then render the page function. Optionally the Playwright click-through from
   the project's guide. Record the result in `MERGE_NOTES.md`.

## Guardrails

- Preserve behaviour: a merge that drops or renames a callback id breaks the page.
  When in doubt, keep the id and restyle around it.
- No per-page CSS files; no new hardcoded hex when a token fits; `theme.py` builds from
  `design_tokens`, never copies values.
- Stay surgical — touch only the page's layout (+ shared CSS/theme for genuinely new
  tokens). For a deeper styling-architecture pass, defer to
  `/improve-codebase-architecture`.

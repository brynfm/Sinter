# Redesign Page — Reference

Detail for the [SKILL.md](SKILL.md) workflow. Read the section for the mode you're in.

---

## App map (what to touch)

| Concern | Location |
|---|---|
| Page layout | `gui/layouts/<page>_layout.py` → `create_<page>_layout()` (some pages are a package dir `gui/layouts/<page>/`) |
| Routing | `gui/app.py` → `display_page()` if/elif on `pathname` |
| Sidebar nav | `gui/config.py` → `NAV_ITEMS`; active state in `app.py` → `update_nav_active_state()` |
| Interactivity | `gui/callbacks/<page>_callbacks.py` (or `gui/callbacks/<page>/*.py`) → `register_callbacks(app)` |
| Shared CSS | `gui/assets/*.css` (Dash auto-loads ALL files here; no import/build needed) |
| Python values | `gui/design_tokens.py` (generated, adopted) and `gui/theme.py` (after bootstrap) |
| Bootstrap theme | `gui/config.py` → `BOOTSTRAP_THEME = dbc.themes.DARKLY`, `PLOTLY_TEMPLATE` |

Resolve the app root by finding the dir that contains `gui/` (normally
the app's own folder). `redesign/` is created as a sibling of `gui/`.

---

## The design system

### Tokens (`gui/assets/tokens.css`)

The single source of truth. The names are a design system's (D1); the values below are
placeholders. A design-systems system supplies the real ones: adopted, this file is
generated (never hand-edit) and app-only additions go in `tokens.local.css`.

```css
:root{
  /* surfaces */
  --surface-ground:#14161a; --surface-raised:#1d2025; --surface-sunken:#101215;
  --surface-hover:#262a30; --surface-selected:#2f3a46;
  /* lines */
  --line:#2a2e34; --line-strong:#3c424a;
  /* text */
  --text-strong:#f4f5f6; --text:#cfd2d6; --text-muted:#9a9fa6; --text-faint:#8a8e94;
  /* accent / status, each with a tint for backgrounds */
  --accent:#7fb2e0; --accent-tint:rgba(127,178,224,.14);
  --warning:#e8c15f; --warning-tint:rgba(232,193,95,.14);
  --danger:#ee6f62; --danger-tint:rgba(238,111,98,.14);
  --success:#86c99a; --success-tint:rgba(134,201,154,.14);
  /* type */
  --font-body:system-ui, sans-serif; --font-mono:ui-monospace, monospace;
  --weight-regular:400; --weight-bold:700; --line-height:1.45;
  --font-size-1:.75rem; --font-size-2:.8125rem; --font-size-3:.875rem;
  --font-size-4:1rem; --font-size-5:1.125rem;
  /* spacing */
  --space-1:4px; --space-2:8px; --space-3:12px; --space-4:16px; --space-5:24px; --space-6:32px;
  /* radii */
  --radius-1:2px; --radius-2:4px;
}
[data-theme="light"]{
  --surface-ground:#ffffff; --surface-raised:#f4f5f7; /* ...the colour tokens again, light values */
}
```

Keep the existing `--Dash-*` variables (consumed by Dash 4.x internals) and point
them at these tokens.

### Python values (`gui/design_tokens.py`, `gui/theme.py`)

For the places Dash needs raw values in Python. `design_tokens.py` is generated with
`tokens.css` (one constant per token: `SURFACE_GROUND`, `FONT_SIZE_1`, ...); `theme.py`
imports it and holds only what is the app's own, so there is no second copy to keep in step.

```python
# gui/theme.py: the app's own Dash/Plotly parts, built from the generated design_tokens.
from gui.design_tokens import (ACCENT, DANGER, LINE, SUCCESS, SURFACE_GROUND, SURFACE_RAISED,
                               SURFACE_SELECTED, TEXT)
PLOTLY_TEMPLATE = "plotly_dark"

# DataTable: import these instead of hardcoding hex in every layout.
TABLE_HEADER = {"backgroundColor": SURFACE_RAISED, "color": TEXT, "fontWeight": "bold", "textAlign": "left"}
TABLE_CELL = {"backgroundColor": SURFACE_GROUND, "color": TEXT, "border": f"1px solid {LINE}",
              "textAlign": "left", "padding": "8px"}
TABLE_SELECTED = [{"if": {"state": "selected"}, "backgroundColor": SURFACE_SELECTED,
                   "border": f"1px solid {ACCENT}"}]

CHART_COLORS = {  # the app's chart roles, each a token
    "series_up": SUCCESS, "series_down": DANGER, ...
}
```

Not adopted: write `theme.py` with the same names as module constants of its own
(`SURFACE_GROUND = "#14161a"`), so adopting later changes only the import line.

### Component classes (shared CSS)

Reusable, **semantic**, page-agnostic. Add new ones to the shared CSS, never a
per-page file. Examples that already exist or should: `.surface-card` (card on
`--surface-raised` w/ `--line`), `.metric-card`, `.metric-value`, `.nav-link-custom`,
`.section-header`. Name by role (`.metric-card`), NOT by page (`.data-page-box`).

**Decision order when styling anything:** Bootstrap/dbc utility class → existing
shared component class → new token in `tokens.css` (`tokens.local.css` when adopted) → new shared class →
inline `style=` only for truly one-off geometry. Never a new CSS file per page.

---

## Bootstrap (INIT-THEME mode)

Run once when `tokens.css`/`theme.py` are absent. "Bootstrap once, then incremental":
establish the architecture now; migrate remaining Python hex page-by-page at merge time.

1. Adopted design system (`design_system.py check` finds `.claude/design-system.json`):
   skip creating `tokens.css`; it is in `gui/assets` already. Not adopted: create
   `gui/assets/tokens.css` with the `:root` block above, the D1 names (extract any extra
   hex actually used in `gui/assets/style.css` into a token first).
2. Adopted: create `gui/theme.py` importing `design_tokens`. Not adopted: create it with
   the same names as its own constants. Move `CHART_COLORS` out of `gui/config.py` into
   `theme.py`; in `config.py` re-export (`from gui.theme import CHART_COLORS`) so
   existing imports keep working.
3. Refactor `gui/assets/style.css` to consume `var(--token)` instead of inline hex
   (search for `#` colour literals; replace with the matching var). Don't restructure
   selectors — just swap values.
4. Leave the per-page `DataTable` hex for incremental migration: each page that gets
   merged switches its `style_header`/`style_cell`/`style_data_conditional` to
   `theme.TABLE_*`.
5. Write an ADR if the repo keeps them (next number in `docs/adr/`): decision = one
   token source (`tokens.css`) that `theme.py` builds from; pages reuse shared semantic
   classes; no per-page CSS.
6. Verify import: `python -c "import gui.config, gui.theme"`. Then continue to the
   requested mode.

For a deeper consolidation pass (dedup duplicated component styles, audit specificity),
defer to `/improve-codebase-architecture`.

---

## BRIEF mode

Goal: a brief that makes Claude Design return an HTML mockup that is (a) on-palette and
(b) mergeable without losing functionality.

1. Inventory (existing page): `python <skill>/scripts/inventory_page.py <page>`. Capture
   route, all component ids, `dcc.Store`/`dcc.Interval` ids, and what each control does
   (read the layout + callbacks to describe behaviour). New page: get purpose, data,
   controls from the user.
   *(`<skill>` = this skill's directory. Run from anywhere in the repo — the script
   finds the app's `gui/` itself; or pass `--root <app-root>`.)*
   A page's callbacks usually live in **more than one module** (`<page>_callbacks.py`,
   `<page>_persistence_callbacks.py`, `<page>_bot_callbacks.py`, …). The script lists them
   all (it discovers callback files by sibling filename *and* by id-usage) — read each one
   so the brief's control inventory is complete and nothing gets dropped on merge.
2. Fill [templates/brief_template.md](templates/brief_template.md). The non-negotiable
   parts of the contract for Claude Design:
   - **One self-contained `.html`** — all CSS in a single `<style>`; no build tools, no
     JS frameworks (the structure becomes static Dash components). Bootstrap Icons via
     the same CDN the app uses is fine; otherwise system fonts.
   - **Use our token names** as CSS custom properties (paste the `:root` block) so colours
     map 1:1 on merge.
   - **Recreate every control/data element** listed in the inventory — nothing dropped.
   - **Annotate** each interactive element with `data-dash-id="<existing-id>"` (and mark
     anything NEW with `data-dash-id="NEW:<suggested-id>"`) so merge maps back precisely.
   - Realistic sample data for this data app; responsive; dark theme.
3. Save to `redesign/<page>/brief.md` and hand the paste/download/re-run instructions to
   the user.

---

## MERGE mode

1. **Protect behaviour.** Re-run the inventory script; the union of ids referenced by
   callbacks is the **must-survive set**. Cross-check `data-dash-id` annotations in
   `design.html` against it — every must-survive id has to land on the right element.
   - The set spans **all** of the page's callback modules, not just `<page>_callbacks.py`
     (the script finds siblings by filename + by id-usage; it also flags any module it
     matched only by id-usage — skim those to confirm they belong to the page). As a belt-
     and-braces check, `Glob gui/callbacks/*<page>*`.
   - Pay special attention to ids a callback **writes back to** (an `Output(..., "value")`
     on a form field — e.g. a "load preset/parameters" action that repopulates the form):
     those fields must keep both their id *and* a settable `value` prop. The inventory
     script lists them under MUST-SURVIVE; a load-style callback is easy to overlook
     because the field looks like a plain input.
   - Ids the script lists as "NOT found in the layout files" are **still must-survive** —
     they're just not literal `id="..."` (passed positionally through a layout helper, a
     shared component, or a dynamic id). Don't drop them.
2. **Reconcile visuals (adapt-to-palette default).** For each colour/space/radius in the
   mockup, map to the nearest token. Only when the design needs something genuinely new,
   add a token (`tokens.local.css` when adopted, else `tokens.css`; Python values via `theme.py`). If the mockup is a wholesale reskin that
   would change global tokens, STOP and confirm with the user (show the token diff).
3. **Write `MERGE_NOTES.md`** before editing code:
   - Component map: each HTML block → `dbc`/`html` component (table below).
   - Styling: which shared classes are reused; any new shared class (with its CSS);
     any new tokens (with values, and the `theme.py` entry if Python needs it).
   - Files touched (layout; shared CSS/theme only if tokens/classes added; app.py +
     config.py only for a new page).
   - Preserved-id list (the must-survive set) and where each lands.
4. **Apply.** Rewrite `create_<page>_layout()`:
   - Keep every id, `dcc.Store`, `dcc.Interval`, `dcc.Download`, and the exact prop the
     callbacks read/write. Restyle around them; don't rename them.
   - Use `className=` with shared classes/tokens; switch `DataTable` to `theme.TABLE_*`.
   - Match the structure/spacing/hierarchy of the mockup using `dbc.Row/Col/Card` +
     Bootstrap utilities.
5. **Verify.** `python -c "from gui.app import create_app; create_app()"`; then call the
   page function to ensure it renders. Optionally drive it headless (see the project's guide →
   "Verifying the GUI in a browser (Playwright)"). Append PASS/FAIL + notes to
   `MERGE_NOTES.md`.

### HTML → Dash mapping

| HTML in mockup | Dash / dbc component |
|---|---|
| `<div class="card">` | `dbc.Card([dbc.CardHeader(...), dbc.CardBody(...)])`, `className="surface-card"` |
| grid / flex row + columns | `dbc.Row([dbc.Col(..., md=N)], className="g-3")` |
| `<button>` | `dbc.Button(..., id=..., color="primary")` |
| `<input>` / `<select>` | `dbc.Input` / `dcc.Dropdown` / `dbc.Select` (keep id + value/options props) |
| `<table>` | `dash_table.DataTable(...)` with `style_*=theme.TABLE_*` (keep columns/id) |
| icon `<i class="bi ...">` | `html.I(className="bi bi-...")` |
| badge / pill | `dbc.Badge(..., color=..., pill=True)` |
| modal / drawer | `dbc.Modal([...], id=..., is_open=False)` |
| tabs | `dbc.Tabs([dbc.Tab(...)])` |
| collapsible section | `dbc.Collapse(..., id=..., is_open=...)` + toggle button |
| progress bar | `dbc.Progress(id=..., ...)` |
| static text/labels | `html.H*`, `html.P`, `html.Span`, `dbc.Label` |

### New page registration

When `<page>` is new, after creating `gui/layouts/<page>_layout.py`:
1. Import `create_<page>_layout` at the top of `gui/app.py`.
2. Add `elif pathname == "/<page>": return create_<page>_layout()` in `display_page()`.
3. Add `{"name":"<Title>","path":"/<page>","icon":"bi-..."}` to `NAV_ITEMS` in `config.py`.
4. In `app.py` `update_nav_active_state()`: add `Output("nav-link-<page>","active")` AND
   the matching path string in the `paths` list — **keep both lists in the same order**.
5. If interactive: create `gui/callbacks/<page>_callbacks.py` with `register_callbacks(app)`;
   add a `register_<page>_callbacks(app)` wrapper and call it inside `create_app()`.

---

## State / re-runs

- A design artifact newer than `MERGE_NOTES.md` (or no notes) → MERGE. Detect it
  flexibly: prefer `design.html`, else `<page>.html`, else the newest `*.html` in
  `redesign/<page>/`. Users often keep the downloaded filename — accept it, don't
  require a rename.
- Want a fresh look on an already-merged page → re-run BRIEF; archive the old
  `design.html` (e.g. `design.<n>.html`) so the new artifact triggers MERGE.
- Keep `brief.md` / `MERGE_NOTES.md` as the audit trail for each page.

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
| Token mirror | `gui/theme.py` (after bootstrap) |
| Bootstrap theme | `gui/config.py` → `BOOTSTRAP_THEME = dbc.themes.DARKLY`, `PLOTLY_TEMPLATE` |

Resolve the app root by finding the dir that contains `gui/` (normally
the app's own folder). `redesign/` is created as a sibling of `gui/`.

---

## The design system

### Tokens (`gui/assets/tokens.css`)

The single source of truth. Derived from today's navy/blue dark theme:

```css
:root{
  /* surfaces */
  --bg:#1a1a2e; --surface:#16213e; --surface-2:#2a2a4a;
  /* borders */
  --border:#2a2a4a; --border-weak:rgba(42,42,74,.5); --border-strong:#3a3a5a;
  /* text */
  --text:#e0e0e0; --text-muted:#adb5bd; --text-disabled:#6c757d;
  /* brand / status */
  --primary:#0d6efd; --primary-hover:#0b5ed7; --primary-active:#0a58ca;
  --success:#26A69A; --danger:#EF5350; --warning:#FF9800; --info:#00BCD4;
  --live:#dc3545; --demo:#28a745;
  /* radii */ --radius-sm:4px; --radius:8px; --radius-lg:12px;
  /* elevation */ --shadow-strong:rgba(0,0,0,.5); --shadow-weak:rgba(0,0,0,.3);
  /* spacing (aligns to Bootstrap .25rem step) */
  --space-1:.25rem; --space-2:.5rem; --space-3:1rem; --space-4:1.5rem; --space-5:3rem;
  /* type */ --fs-label:.875rem; --fs-small:.75rem; --fs-metric:1.5rem;
}
```

Keep the existing `--Dash-*` variables (consumed by Dash 4.x internals) and point
them at these tokens.

### Python mirror (`gui/theme.py`)

For the places Dash needs raw values in Python. Keep in lockstep with `tokens.css`;
each constant names its CSS var.

```python
# gui/theme.py — Python mirror of assets/tokens.css. ONE place for values Dash needs
# in Python (DataTable style_*, Plotly figures). Keep in lockstep with tokens.css.
BG="#1a1a2e"; SURFACE="#16213e"; SURFACE_2="#2a2a4a"       # --bg / --surface / --surface-2
BORDER="#2a2a4a"; TEXT="#e0e0e0"; TEXT_MUTED="#adb5bd"     # --border / --text / --text-muted
PRIMARY="#0d6efd"; SUCCESS="#26A69A"; DANGER="#EF5350"
WARNING="#FF9800"; INFO="#00BCD4"
PLOTLY_TEMPLATE="plotly_dark"

# DataTable: import these instead of hardcoding hex in every layout.
TABLE_HEADER={"backgroundColor":SURFACE,"color":TEXT,"fontWeight":"bold","textAlign":"left"}
TABLE_CELL={"backgroundColor":BG,"color":TEXT,"border":f"1px solid {BORDER}",
            "textAlign":"left","padding":"8px"}
TABLE_SELECTED=[{"if":{"state":"selected"},"backgroundColor":PRIMARY,"border":f"1px solid {PRIMARY}"}]

CHART_COLORS={  # moved from the app's config; it re-imports for back-compat
  "series_up":SUCCESS,"series_down":DANGER, ...
}
```

### Component classes (shared CSS)

Reusable, **semantic**, page-agnostic. Add new ones to the shared CSS, never a
per-page file. Examples that already exist or should: `.surface-card` (card on
`--surface` w/ `--border`), `.metric-card`, `.metric-value`, `.nav-link-custom`,
`.section-header`. Name by role (`.metric-card`), NOT by page (`.data-page-box`).

**Decision order when styling anything:** Bootstrap/dbc utility class → existing
shared component class → new token in `tokens.css` (+ mirror) → new shared class →
inline `style=` only for truly one-off geometry. Never a new CSS file per page.

---

## Bootstrap (INIT-THEME mode)

Run once when `tokens.css`/`theme.py` are absent. "Bootstrap once, then incremental":
establish the architecture now; migrate remaining Python hex page-by-page at merge time.

1. Create `gui/assets/tokens.css` with the `:root` block above (extract any extra hex
   actually used in `gui/assets/style.css` into a token first).
2. Create `gui/theme.py` as above. Move `CHART_COLORS` out of `gui/config.py` into
   `theme.py`; in `config.py` re-export (`from gui.theme import CHART_COLORS`) so
   existing imports keep working.
3. Refactor `gui/assets/style.css` to consume `var(--token)` instead of inline hex
   (search for `#` colour literals; replace with the matching var). Don't restructure
   selectors — just swap values.
4. Leave the per-page `DataTable` hex for incremental migration: each page that gets
   merged switches its `style_header`/`style_cell`/`style_data_conditional` to
   `theme.TABLE_*`.
5. Write an ADR (next number in `docs/adr/`, e.g. `0049-design-tokens-and-theme-mirror.md`):
   decision = one token source (`tokens.css`) mirrored in `theme.py`; pages reuse shared
   semantic classes; no per-page CSS. This matches the repo's ADR convention.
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
   add a token (`tokens.css` + `theme.py`). If the mockup is a wholesale reskin that
   would change global tokens, STOP and confirm with the user (show the token diff).
3. **Write `MERGE_NOTES.md`** before editing code:
   - Component map: each HTML block → `dbc`/`html` component (table below).
   - Styling: which shared classes are reused; any new shared class (with its CSS);
     any new tokens (with values + mirror entry).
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
   page function to ensure it renders. Optionally drive it headless (see `CLAUDE.md` →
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

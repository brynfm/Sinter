<!--
  BRIEF TEMPLATE — the skill fills the {{...}} placeholders during BRIEF mode and
  saves the result to redesign/<page>/brief.md. The user pastes the saved file into
  Claude Design (claude.ai). Delete this comment block when filling it in.
-->

# Design brief: {{PAGE_TITLE}}

I need a redesigned UI for one page of a dark-themed **data
dashboard**. Please produce a polished, modern mockup as **a single self-contained
HTML file** I can download.

## What the page is for

{{PURPOSE — 2-4 sentences: what the user does here, what decisions it supports.}}

## What it must contain (do not drop anything)

Every control and data element below must exist in the redesign. Keep the behaviour;
you may reorganise, regroup, and restyle freely.

{{INVENTORY — bullet list from scripts/inventory_page.py + reading the callbacks.
For each item: a human label, what it does, and its existing component id, e.g.
  - "Download" button — kicks off a data download; id `data-download-button`
  - Items multi-select — choose items; id `data-item-dropdown`
  - Cached-data table — lists item, date range and rows; id `data-cache-table`
For a NEW page, list the controls/data the user described instead.}}

## Visual language (match this exactly)

Dark theme. Use these as CSS custom properties so the colours map straight into my
codebase — reference them with `var(--token)`, do not invent new hex unless a token is
genuinely missing (call those out). {{TOKENS — paste the `:root` block of
`gui/assets/tokens.css` here (adopted design system: `design_system.py show <name>`, and
its guidance), else the names below with the project's live values.}}

```css
:root{
  --surface-ground:...; --surface-raised:...; --surface-sunken:...;
  --surface-hover:...; --surface-selected:...;
  --line:...; --line-strong:...;
  --text-strong:...; --text:...; --text-muted:...; --text-faint:...;
  --accent:...; --accent-tint:...; --success:...; --warning:...; --danger:...;
  --success-tint:...; --warning-tint:...; --danger-tint:...;
  --font-body:...; --font-mono:...; --weight-regular:...; --weight-bold:...; --line-height:...;
  --space-1:...; /* ... --space-6 */  --font-size-1:...; /* ... --font-size-5 */
  --radius-1:...; --radius-2:...;
}
```

- App chrome: app background `--surface-ground`, cards/panels on `--surface-raised` with
  `--line`, primary actions in `--accent`. Positive/up = `--success`, negative/down =
  `--danger`; tints (`--success-tint`, `--danger-tint`, ...) for status backgrounds.
- Typography: clean sans-serif (system stack is fine). Generous spacing, clear hierarchy.
- Icons: Bootstrap Icons (`<i class="bi bi-...">`) loaded from
  `https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.0/font/bootstrap-icons.css`.
- Responsive (looks right from ~1280px down to a narrow window).

## Output contract (important — this gets merged into a Plotly Dash app)

1. **One self-contained `.html` file.** All CSS in a single `<style>` block. No build
   tooling, no CSS/JS frameworks, no external JS. (The markup will be re-expressed as
   static Dash/Bootstrap components, so keep structure clean and semantic.)
2. **Annotate every interactive element** with the data attribute
   `data-dash-id="<id>"` using the ids from the inventory above. For anything genuinely
   new, use `data-dash-id="NEW:<your-suggested-id>"`.
3. Use **realistic sample data** for a data dashboard (e.g. named series,
   date ranges, counts, % changes, averages). No lorem ipsum.
4. Prefer standard layout patterns (cards, rows/columns, tables, badges, modals, tabs,
   collapsible sections) — they map cleanly to dash-bootstrap-components.
5. Keep any JavaScript to cosmetic-only (e.g. a collapse toggle) or none; real
   interactivity is wired separately in Python.

## Deliverable

A downloadable, self-contained HTML file (name it `design.html` if you can). Save it
into `redesign/{{PAGE}}/` and re-run the skill to merge — it accepts `design.html`,
`{{PAGE}}.html`, or whatever the download was named.

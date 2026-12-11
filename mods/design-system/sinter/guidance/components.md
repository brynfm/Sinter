# Components

- Control (button, toggle, chip): 1px `--line-strong` border, `--radius-2`, text `--text-muted`; hover text `--text`; pressed text + border `--accent`.
- Focus ring on every focusable element: `outline: 1px solid var(--accent); outline-offset: 2px`, plus
  `box-shadow: 0 0 6px var(--glow-tint)` (a glow in the dark themes; the tint is clear in light).
- Text on a filled area (an `--accent`, `--danger` or `--warning` fill): `--accent-ink` (the board pages: `--on-fill`),
  never the page's ground colour.
- Meter (bar, gauge, progress): `--radius-1`. Nothing else rounded.
- Input: no box; 1px bottom `--line-strong`, focus `--accent`; placeholder `--text-muted`.
- Type: nothing under `--font-size-1`. Body `--font-size-2` or `--font-size-3`, `--line-height`. Numbers `font-variant-numeric: tabular-nums`.
- Section label: sentence case, `--weight-bold`, no tracking, no rule after it; its count `--text-muted`, regular weight.
- Never dim text with `opacity`. Disabled control = `--text-muted` at 50% opacity, the one exception.
- `--text-faint` never on `--surface-selected`. Use it for marks and secondary text on ground, raised, sunken, hover.
- Spacing only from `--space-1` .. `--space-6`. Row padding vertical `--space-2`, horizontal start `--space-3`.
- Tints (`--accent-tint`, `--warning-tint`, ...) are washes behind text of the same family: text keeps its full colour.

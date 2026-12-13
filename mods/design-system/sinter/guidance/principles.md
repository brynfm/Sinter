# Principles

Read first. Rules for any page or app styled with this design system.

- In the standard themes the cool accent (`--accent`) marks the primary action, running or live, open or wanted
  items, selected or pressed (the active tab), focus. Never headings, decoration or a data series.
- Glow (`--glow-tint`, clear in light) only in the dark themes, only on the primary action, the one live mark and the
  focus ring. Never on several things at once.
- Use `--warning` for a question, approval or decision. Keep urgency in words. A stale or broken state keeps
  its danger label even when a selection or a task marker uses a warm colour.
- `--danger` = broken or stale. Not "important".
- `--success` = done, ok. Quiet; never a banner.
- One bold device per page (one filled control, one large number, one heavy heading). The rest quiet.
- The standard themes group content with space and `--line`. Keep their labels in sentence case.
- Orbit, SW, Light Side and Dark Side can use shaped rows, uppercase section labels and rails.
  Orbit uses cobalt selections, rounded rails and purple completion marks. SW uses amber selections,
  striped rails and ice blue for completion. Light Side pairs a sunset with amber controls. Dark Side
  pairs an eclipse with red controls. Keep text clear of the artwork, including in narrow views.
  Keep status words visible when a theme changes. Their task marks and heading rails use separate mark tokens.
- Add variants through the ordered `themes` registry in `mods/build/palette.json`. Supply every role and type
  value. Ordinary variants inherit the standard layout. See “The look” in `mods/README.md` for the build.
- Colour never the only signal: pair it with a word, a mark or position.
- Colours only through tokens; no literal colour in a page or drawing code. Themes switch by `[data-theme]` (web) or `THEMES` (python).
- Text reads at contrast 4.5:1 or more on every surface it sits on, except `--text-faint` on `--surface-selected`.
- Reading order of text weight: `--text-strong` > `--text` > `--text-muted` > `--text-faint`.
- Dark and light both complete. No theme picked: follow the device (`prefers-color-scheme`; `tokens.css` does it with no
  script); no device preference: the dark default.
- Motion: colour fades of 150ms at most. None when the device asks for reduced motion (`prefers-reduced-motion`) or
  the user's own switch says still; a stored choice of the user's wins over the device.

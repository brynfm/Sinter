# Principles

Read first. Rules for any page or app styled with this design system.

- Cool accent (`--accent`) = state of the machine and what to act on: the primary action, running or live, open or wanted
  items, selected or pressed (the active tab), focus. Never headings, decoration or a data series.
- Glow (`--glow-tint`, clear in light) only in the dark themes, only on the primary action, the one live mark and the
  focus ring. Never on several things at once.
- `--warning` (amber) only for what waits on a person: a question, an approval, a decision. Never decoration.
- `--danger` = broken or stale. Not "important".
- `--success` = done, ok. Quiet; never a banner.
- One bold device per page (one filled control, one large number, one heavy heading). The rest quiet.
- No boxes around content, no brackets around words, no tracked or uppercase labels. Space and `--line` group things.
- Colour never the only signal: pair it with a word, a mark or position.
- Colours only through tokens; no literal colour in a page or drawing code. Themes switch by `[data-theme]` (web) or `THEMES` (python).
- Text reads at contrast 4.5:1 or more on every surface it sits on, except `--text-faint` on `--surface-selected`.
- Reading order of text weight: `--text-strong` > `--text` > `--text-muted` > `--text-faint`.
- Dark and light both complete. No theme picked: follow the device (`prefers-color-scheme`; `tokens.css` does it with no
  script); no device preference: the dark default.
- Motion: colour fades of 150ms at most. None when the device asks for reduced motion (`prefers-reduced-motion`) or
  the user's own switch says still; a stored choice of the user's wins over the device.

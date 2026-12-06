# Principles

Read first. Rules for any page or app styled with this design system.

- Cool accent (`--accent`) = state of the machine: running, selected, pressed, focus.
- `--warning` (amber) only for what waits on a person: a question, an approval, a decision. Never decoration.
- `--danger` = broken or stale. Not "important".
- `--success` = done, ok. Quiet; never a banner.
- One bold device per page (one filled control, one large number, one heavy heading). The rest quiet.
- No boxes around content, no brackets around words, no tracked or uppercase labels. Space and `--line` group things.
- Colour never the only signal: pair it with a word, a mark or position.
- Colours only through tokens; no literal colour in a page or drawing code. Themes switch by `[data-theme]` (web) or `THEMES` (python).
- Text reads at contrast 4.5:1 or more on every surface it sits on, except `--text-faint` on `--surface-selected`.
- Reading order of text weight: `--text-strong` > `--text` > `--text-muted` > `--text-faint`.

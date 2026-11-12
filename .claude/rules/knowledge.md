<!-- knowledge standard part v1: refreshed by knowledge.py setup --refresh; edit the project part below -->
## Knowledge

- Find before reading: `python "$HOME/.claude/skills/knowledge/knowledge.py" find <words>` (`python3` where `python` is absent), then `show <path> --section <heading>`. Never read docs/knowledge/ or INDEX.md whole.
- Before a design (brainstorming, project-analysis, project-design, writing-plans): `find` the topic, cite hits used.
- Research that informed work (web, docs, analysis): record it before the turn ends (knowledge skill, capture mode). End the answer with `Recorded: <path>` or `Recorded: nothing durable -- <reason>`.
- `show` prints STALE and the work relies on the note: re-verify only the relied-on claims (web source: re-check it; local source: re-read the changed file), update `checked`. Else use as is.
- Unknown project word: `find` it (glossary).
<!-- knowledge project part -->
## This project

| Question | Store | Will NOT answer |
|---|---|---|
| How CIDE is changed: principles, traps | `CLAUDE.md`, `.claude/rules/areas/` | how to install or use CIDE |
| What CIDE does, daily use, install | README.md, INSTALL.md, mods/README.md | why a design was chosen |
| What a machine gets | `rules/`, `skills/*/skill/`, `hooks/`, `agents/`, `settings/`, `mods/` | rules for developing CIDE |
| Why: designs, plans, reviews, evidence | `docs/` (gitignored, owner-only; a clone has only the two colleague docs) | current behaviour: read the code |
| Open work, handovers | `sessions.py jobs`, `temp/` (gitignored) | settled rules |

`docs/knowledge/` sits under gitignored `docs/`: owner-only. A fact a clone needs -> `CLAUDE.md` or an area file.

<!-- knowledge standard part v3: refreshed by knowledge.py setup --refresh; edit the project part below -->
## Knowledge

- Find before reading: `python "$HOME/.claude/skills/knowledge/knowledge.py" find <words>` (`python3` where `python` is absent), then `show <path> --section <heading>`. Never read docs/knowledge/ or INDEX.md whole.
- Before a design (brainstorming, project-analysis, project-design, writing-plans): `find` the topic and `knowledge.py find --decisions <words>`, cite hits used. Work that redoes or contradicts a decision -> ask the user first.
- Research that informed work (web, docs, analysis): record it before the turn ends (knowledge skill, capture mode). End the answer with `Recorded: <path>` or `Recorded: nothing durable -- <reason>`.
- Owner decides (picks, approves, rejects, sets direction) -> `knowledge.py decide` before the turn ends; the answer ends `Recorded: <path>`. Short form: `decide --title T --tags a,b --decision W --why W`. Stand-in coordinator answer that sets direction: same with `--by coordinator`, then `sessions.py decided "<what>" --where <note path>`. Exception: an answer written into a design document during its design phase: the document holds it; one note when the user accepts the document.
- `show` prints STALE and the work relies on the note: re-verify only the relied-on claims (web source: re-check it; local source: re-read the changed file), update `checked`. Else use as is.
- Unknown project word: `find` it (glossary).
<!-- knowledge project part -->
## This project

| Question | Store | Will NOT answer |
|---|---|---|
| How Sinter is changed: principles, traps | `CLAUDE.md`, `.claude/rules/areas/` | how to install or use Sinter |
| What Sinter does, daily use, install | README.md, INSTALL.md, mods/README.md | why a design was chosen |
| What a machine gets | `rules/`, `skills/*/skill/`, `hooks/`, `agents/`, `settings/`, `mods/` | rules for developing Sinter |
| Why: designs, plans, reviews, evidence | `docs/` (private repo; never published; a clone of shared has only the two colleague docs) | current behaviour: read the code |
| Open work, handovers | `sessions.py jobs`, `temp/` (gitignored) | settled rules |

`docs/knowledge/` sits under `docs/`: private repo only, never published. A fact a clone needs -> `CLAUDE.md` or an area file.

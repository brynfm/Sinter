---
name: knowledge
description: Use when researching a question, recording what was learned (research, an analysis, a decision, a lesson, a project word), checking a project's knowledge is still true, or setting up a project's knowledge base.
---

# knowledge: find, record, check what a project knows

Core layout, every project (`.claude/rules/knowledge.md` = the always-loaded rules; its project part names the
project's other stores):

| Path | Holds |
|---|---|
| Project guide | project prose + one line per topic folder of `.claude/rules/areas/` |
| `.claude/rules/areas/<area>.md` | lessons for one area; `paths:` -> loads when work touches a match |
| `docs/knowledge/<topic>.md` | library: researched facts, best practice, chosen practice, analysis findings |
| `docs/knowledge/glossary.md` | project words, one line each |
| `docs/knowledge/decisions/` | owner decisions on lasting direction, one note each; a replacing choice updates its note |
| `docs/knowledge/archive/` | archived notes; find, INDEX and check skip them |
| `docs/knowledge/INDEX.md` | generated; never read whole |
| `docs/evidence/` | proof behind a rule |

The project guide defaults to CLAUDE.md. Use AGENTS.md only for an intact, owner-approved new-project pair.
Verify the original setup. Never infer consent from an import. If unclear, ask the owner. This skill never edits either guide.
Keep private paths, policy and managed sections out of shared prose.

Script: `python "${CLAUDE_SKILL_DIR}/knowledge.py"` (`python3` where `python` is absent), from anywhere in the
project:
- `knowledge.py find WORDS [--limit N]`: ranked `path -- description -- checked` lines; never a body.
- `knowledge.py find --decisions WORDS [--limit N]`: the decision notes on a topic, 3 lines by default; none -> `no decision found: WORDS`.
- `knowledge.py decide --title T --tags a,b (--decision W --why W | --body-file F) [--where P]... [--supersedes|--amends PATH]
  [--deferred --reopen-when R] [--by owner|coordinator]`: write an owner decision as `docs/knowledge/decisions/<date>-<slug>.md`; prints its path.
- `knowledge.py show PATH [--section HEADING]`: one note or one section; a file over 150 lines or without frontmatter prints its headings instead; `STALE (...)` first when stale.
- `knowledge.py index`: regenerate INDEX.md.
- `knowledge.py check [--days N]`: structural problems (exit 1); stale notes listed; `warn:` and `budget:` lines
  (rule files or a CLAUDE.md index that load too much context, an old standard part) never fail.
- `knowledge.py setup [--refresh] [--dry-run]`: create the core; refresh the standard part.

Read the mode file for the job, only that one:
- setting up a project's knowledge: `${CLAUDE_SKILL_DIR}/setup.md`
- answering a question by research: `${CLAUDE_SKILL_DIR}/research.md`
- recording what was learned: `${CLAUDE_SKILL_DIR}/capture.md`
- is it still true?: `${CLAUDE_SKILL_DIR}/check.md`

Never read the library whole: `find`, then `show --section`.

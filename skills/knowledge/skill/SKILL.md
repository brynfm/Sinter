---
name: knowledge
description: Use when researching a question, recording what was learned (research, an analysis, a decision, a lesson, a project word), checking a project's knowledge is still true, or setting up a project's knowledge base.
---

# knowledge: find, record, check what a project knows

Core layout (`.claude/rules/knowledge.md` = always-loaded rules; its project part names other stores):

| Path | Holds |
|---|---|
| Project guide | project prose + one line per topic folder of `.claude/rules/areas/` |
| `.claude/rules/areas/<area>.md` | lessons for one area; `paths:` -> loads on a matching file |
| `docs/knowledge/<topic>.md` | library: researched facts, practices, analysis findings |
| `docs/knowledge/glossary.md` | project words |
| `docs/knowledge/decisions/` | owner decisions on lasting direction, one note each |
| `docs/knowledge/archive/` | archived notes; find, INDEX, check skip them |
| `docs/knowledge/INDEX.md` | generated; never whole |
| `docs/evidence/` | proof behind a rule |

The project guide defaults to CLAUDE.md. Use AGENTS.md only for an intact, owner-approved new-project pair.
Verify the original setup. Never infer consent from an import; unclear -> ask the owner. This skill never edits either guide.
Keep private paths, policy, managed sections out of shared prose.

Script: `python "${CLAUDE_SKILL_DIR}/knowledge.py"` (`python3` where `python` is absent), from anywhere in the
project:
- `knowledge.py find WORDS [--limit N]`: ranked `path -- description -- checked`; never a body.
- `knowledge.py find --decisions WORDS [--limit N]`: decisions on a topic, 3 by default; none -> `no decision found: WORDS`.
- `knowledge.py decide --title T --tags a,b (--decision W --why W | --body-file F) [--where P]... [--supersedes|--amends PATH]
  [--deferred --reopen-when R] [--by owner|coordinator]`: writes `docs/knowledge/decisions/<date>-<slug>.md`; prints its path.
- `knowledge.py show PATH [--section HEADING]`: one note or section; over 150 lines or no frontmatter -> headings instead; `STALE (...)` first when stale.
- `knowledge.py index`: regenerate INDEX.md.
- `knowledge.py check [--days N]`: structural problems (exit 1); stale notes listed; `warn:` and `budget:` lines
  (rule files or a guide index loading too much context, an old standard part) never fail.
- `knowledge.py budget`: prices rule files, imports, guides, start folders (exit 1 over).
- `knowledge.py fits FILE... [--text-file FILE F] [--new FILE] [--before REF]`: prices a rule-file change before saving; 1 = refused.
- `knowledge.py setup [--refresh] [--dry-run]`: create the core; refresh standard part.

Read the mode file for the job, only that one:
- setting up a project's knowledge: `${CLAUDE_SKILL_DIR}/setup.md`
- answering a question by research: `${CLAUDE_SKILL_DIR}/research.md`
- recording what was learned: `${CLAUDE_SKILL_DIR}/capture.md`
- is it still true?: `${CLAUDE_SKILL_DIR}/check.md`

Never read the library whole: `find`, `show --section`.

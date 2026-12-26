# knowledge: find, record, check what a project knows

Four jobs: research a question, capture what was learned, check recorded knowledge is still true, set up a store.
Never read a store whole: search it, then read the one note or section a hit names. Never rewrite a recorded claim
to fit a new one: quote both, recommend, the user decides.

Project words: where the project already has a domain glossary (GLOSSARY.md, from the domain-modeling skill), add the
word there, never a second list.

## In chat

The store is the Project's knowledge (files added to the Project) and files the user uploads. Nothing carries to
another conversation unless the user saves it there.

- **Setup:** nothing to set up: the store is the Project knowledge; offer the first note as a download to add there.
- **Research:** state the question in one line; narrow a broad one first. Search the Project knowledge and uploads
  first: a hit answers it -> answer and cite the file. Then the web, last: each web claim labelled `(web)` with its
  URL and the version it holds for; vendor docs over blogs. Answer: what exists (or "nothing", and where you looked),
  the recommendation and why, verified vs assumed, the cost.
- **Capture:** say which kind it is (a researched fact, a decision and why, a lesson from a mistake, a project word)
  and draft it in a note's shape: a one-line description first, facts terse and each traceable to a source, the date
  checked. Offer it as a file in the outputs folder for the user to add to the Project knowledge; one note per
  subject, so an update replaces the old file.
- **Check:** only notes the current work relies on or the user names. Re-read each note's sources; a claim that still
  holds gets today's date; a wrong one is quoted beside its source with a recommendation, never rewritten silently.
- End a research answer with `Recorded: <file>` or `Recorded: nothing durable -- <reason>`.

## In Claude Code

`<skill folder>` = the folder this file was read from; every path below is relative to it. Layout, in the repo:

| Path | Holds |
|---|---|
| `.claude/rules/knowledge.md` | the always-loaded rules; its project part names the project's other stores |
| the project's guide (`AGENTS.md` or `CLAUDE.md`, the one with the text) | project rules + one line per topic folder of `.claude/rules/areas/` (this skill never edits it) |
| `.claude/rules/areas/<area>.md` | lessons for one area; `paths:` -> loads when work touches a match |
| `docs/knowledge/<topic>.md` | library: researched facts, best practice, chosen practice, analysis findings |
| `docs/knowledge/glossary.md` | project words, one line each |
| `docs/knowledge/decisions/` | owner decisions on lasting direction, one note each; a replacing choice updates its note |
| `docs/knowledge/archive/` | archived notes; find, INDEX and check skip them |
| `docs/knowledge/INDEX.md` | generated; never read whole |
| `docs/evidence/` | proof behind a rule |

Script: `python <skill folder>/knowledge.py` (`python3` where `python` is absent), from anywhere in the clone:
- `python <skill folder>/knowledge.py find WORDS [--limit N]`: ranked `path -- description -- checked` lines; never a
  body.
- `python <skill folder>/knowledge.py find --decisions WORDS [--limit N]`: the decision notes on a topic, 3 lines by default; none ->
  `no decision found: WORDS`.
- `python <skill folder>/knowledge.py decide --title T --tags a,b (--decision W --why W | --body-file F) [--where P]...
  [--supersedes|--amends PATH] [--deferred --reopen-when R]`: write an owner decision as
  `docs/knowledge/decisions/<date>-<slug>.md`; prints its path.
- `python <skill folder>/knowledge.py show PATH [--section HEADING]`: one note or one section; a long file
  or without frontmatter prints its headings instead; `STALE (...)` first when stale.
- `python <skill folder>/knowledge.py index`: regenerate INDEX.md.
- `python <skill folder>/knowledge.py check [--days N]`: structural problems (exit 1); stale notes listed; `warn:` and
  `budget:` lines (rule files or a guide index that load too much context, an old standard part) never fail.
- `python <skill folder>/knowledge.py budget`: prices rule files, imports, guides, start folders (exit 1 over).
- `python <skill folder>/knowledge.py fits FILE... [--text-file FILE F] [--new FILE] [--before REF]`: prices a rule-file change before saving; 1 = refused.
- `python <skill folder>/knowledge.py setup [--refresh] [--dry-run]`: create the core; refresh the standard part.

The machine may be thrown away when the session ends: notes, rules and the index live only once committed. Commit
them by pathspec with the work they record, and push the working branch.

Read the mode file for the job, only that one:
- setting up a project's knowledge: `<skill folder>/setup.md`
- answering a question by research: `<skill folder>/research.md`
- recording what was learned: `<skill folder>/capture.md`
- is it still true?: `<skill folder>/check.md`

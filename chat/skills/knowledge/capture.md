# capture: record what was learned, in the right store

Route by who needs it, and when:

| What | Store |
|---|---|
| A mistake any session could make, whatever it works on | the project's guide: `AGENTS.md` or `CLAUDE.md`, the one with the text (sparingly: it loads every session) |
| A mistake made while working in one area | `.claude/rules/areas/<area>.md`; project guide index = one line per topic folder, never one per area file or section |
| Researched fact, best practice, chosen practice, analysis finding | library note `docs/knowledge/<topic>.md` |
| An owner decision on lasting direction or a rule (what to build or not, names, money, privacy, how sessions work; "not building X"); never a document approval, design-phase answer, pacing or order | decision note: `python <skill folder>/knowledge.py decide` -> `docs/knowledge/decisions/<date>-<slug>.md` |
| A project word a session could misread | `docs/knowledge/glossary.md` |
| Proof bulk (measurements, A/B runs, captures) | `docs/evidence/<slug>.md`, linked from its rule |
| How the agent works with the user | Claude memory; never project facts |
| A store the project part names (status docs, queues) | there |

Fold into an existing section first. A new section only for a cross-area mistake a session could make and not
detect. One or two lines per mistake, not an essay.

Steps:
1. Say the store and why, in one line.
2. `python <skill folder>/knowledge.py find <key words>`. Same topic -> update that note or section and refresh `checked`; a second note
   on one subject becomes a contradiction later. Decisions: `find --decisions <words>`; a replacing choice updates
   its note in place (decision, why, `decided`, `checked`; old wording stays in git); `--amends <old>` for an
   addition that leaves the old one current. Archived notes: `docs/knowledge/archive/`, searches skip it.
3. Grade the evidence: one measurement = a measurement (number, conditions, date); a rule needs its mechanism;
   cause unknown -> say so.
4. Write it in the store's shape (below). A mistake (project guide or area rule) ends with its guard: look for the
   test or hook that would have caught it, add one when cheap, then end the entry with
   `Guard: <test or hook: path, name>`, or `Guard: none: <why no test or hook can>`. A lesson only a reader's memory
   keeps happens again.
   Saving into `.claude/rules/**`: file present at HEAD -> edit, then `python <skill folder>/knowledge.py fits <files>`; exit 1 -> undo your
   own hunks with Edit (never `git checkout`: the file may hold other sessions' hunks), then report: `refused: make
   room in the same file (history -> docs/evidence/, fold duplicates) or report the finding to the user`. File absent
   at HEAD (new) -> `python <skill folder>/knowledge.py fits --text-file <file> <proposed>` first, write only on exit 0. A change over several
   files (split, move, fold): one `fits` call naming all. Exit 2 = not priced: follow its line (e.g. `--text-file`),
   never read it as fits.
5. `python <skill folder>/knowledge.py index`, then `python <skill folder>/knowledge.py check`; fix every error you caused. INDEX.md conflict between branches ->
   rerun `python <skill folder>/knowledge.py index`.
6. Report what went where. Commit as the project's rules say.

Library note (kebab-case filename = title words; <= 150 lines, split past it):

```
---
description: "One line; this IS the search and index line."
tags: [vault, ha]
sources: ["https://vendor/doc", "docs/projects/x/analysis.md"]
checked: 2026-10-17
versions: {vault: "1.18"}
status: current
source: hand
---
# Title words
Facts first, terse, each traceable to sources. A web claim not re-verified: `(web, unverified)`.
## Chosen here
What this project decided and why.
## Related
- [Other note](other-note.md)
```

Decision note: `python <skill folder>/knowledge.py decide --title T --tags a,b --decision W --why W [--where P]... [--supersedes|--amends PATH]
[--deferred --reopen-when R]` (or `--body-file F`, inside the project, holding the sections) prints the new path. Title states the decision;
body <= 40 lines:

```
# Title
## Decision          what, exact names and values (required)
## Why               context; the owner's words quoted, dated (required)
## Options weighed   rejected options stop re-proposals; "not building X" is a decision too
## Consequences      optional
## Reopen when       deferred only
## Where             artefacts, what each is
```

A decision that changes a rule, spec or doc lands with that edit and names the file in `--where`.

Frontmatter: one line per key; quote a value holding `:` `,` `#` `[` `{`; no block lists (`check` fails them).
`status: superseded` needs `superseded_by: <path>`.

Area rule: a heading that states the rule, not the topic; what happened, with numbers; why the obvious conclusion
is wrong, if one is; verified vs assumed (which check proved it); the cost of ignoring it. A tuned value: name its
cell, never the number (a measurement keeps its number, with its date). A new area file needs
`paths:` frontmatter, a YAML list of quoted globs indented two spaces: malformed, it loads in every session.
An area file is injected whole into every session and agent that reads a matching file, and again after each
compaction; no agent can skip it. So: rules only (story, measurements, history -> `docs/evidence/`); `paths:` names
the files the rule governs, never a whole plugin or folder; past `check`'s budget (`budget:` lines), split by
subsystem.

Glossary entry, one unwrapped line: `- **term** -- meaning; defined in <path>`.

Never rewrite an existing claim to fit a new one: quote both, recommend, the user decides (check.md).

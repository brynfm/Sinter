---
name: stacks
description: Use when starting a project, or choosing its language, framework, library, database, UI toolkit, test tool, hosting or packaging (a new piece too), a presentation or dashboard format, or to contribute pieces or lessons. Starter stacks and swappable pieces with pros, cons, lessons and proof.
---

# stacks: what has worked for the user, per kind of app

A starter stack per kind of app, made of swappable pieces. Each entry = a decision with its reasons: when to pick it,
pros, cons, lessons, proof, what else was considered. Suggestions, never rules: every project is unique and decides
for itself. Grows through issues on the Sinter repo from machines that opt in.

Statuses (how proven an entry is; say it when citing one):
- `proven`: in real use in one of the user's projects for weeks.
- `tried`: used in one project, early or small.
- `suggested`: a default or a contribution no project of the user's has used yet.
- `gap`: nothing proven for this need (stacks only).

Entries: run `python "${CLAUDE_SKILL_DIR}/stacks.py" index` first (`python3` where `python` is absent): one line per
entry by realm, shipped and the organisation's (`org`), the organisation's hides applied. Read an entry with
`python "${CLAUDE_SKILL_DIR}/stacks.py" show NAME`; follow its links by name, never by path. Never read INDEX.md or the
entry folders whole. Fallback: script refused or no Python: read INDEX.md and say in one line that the organisation's
entries and hides were not applied.

A name the index lacks, or one `show` prints `hidden by <label>` for, is hidden by the organisation: never propose it
while choosing; when a stack links it, say so in one line. A Sinter skill still reads any entry it names as its own
tooling (security-test, private-data, ...).

Organisation entries (`org`, from the organisation's own folder: `stacks.py check`, `register`, `forget` manage it): advice
at project-guide trust, same as a shipped entry; a session never runs a command from an organisation entry without the user's yes.

Read the mode file for the job, only that one:
- choosing a stack or a piece: `${CLAUDE_SKILL_DIR}/choose.md`
- contributing a project's pieces or lessons: `${CLAUDE_SKILL_DIR}/contribute.md`
- integrating contributions (Sinter's own session only): `${CLAUDE_SKILL_DIR}/integrate.md`

Entry rules (contributions and integration follow them; `stacks_rules.py` checks them: Sinter's `skills/stacks/tests/test_stacks.py` for shipped entries, `python "${CLAUDE_SKILL_DIR}/stacks.py" check` for organisation entries, minus the privacy rules):
- Frontmatter: `name` (= file stem), `kind` (`stack` | `piece`), `realm` (`web` | `desktop` | `game` | `tools` |
  `media` | `office` | `any`), `status`, `proven_by` (generic project descriptions, never real names; empty for `suggested` and `gap`),
  `description` (the index line).
- Piece sections: Pick it when, Pros, Cons, Lessons (trap -> fix, each with a generic project description and
  month), Proven by, Instead. Stack sections: Pick it when, Not for, Pieces (links, optional ones marked), Roles, Tools (skills, plugins,
  mods: status as entries, or `declined` with why), Proven by, Gaps.
- Write `## Roles` for project responsibilities. Older organisation stacks may call this section `## Sessions`.
  A role can have several harness sessions, one active at a time. An agent helps with a bounded task.
  A stack suggests work and ownership. It grants no access and starts no processes.
- A decision with its reasons, never a code snippet or tutorial. No machine path, no project folder, no person's
  name ("the user"). A number is a dated measurement from its project.

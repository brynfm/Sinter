---
name: project-design
description: Drive a project's design phase across sessions - the shape of a chosen product or of a feature built across sessions, its questions handed to each domain's session, their answers and the seams between pieces recorded, an exit gate, then each build piece handed out as an ordered task. Use for p<id> design, a chosen product's architecture across domains (network, compute, storage, identity, certificates), a feature built across sessions (each piece by its owner), or closing a design. Not for a feature or piece of code one session builds (superpowers:brainstorming does that, in that session).
---

# project-design: the chosen option, across domain sessions, to ordered build tasks

Run by the project's lead session; the coordinator never runs it. Spec: CIDE
`docs/2026-10-17-analysis-and-design-design.md`. Before it: `/project-analysis`. Handover shapes: `handovers.md`. Doc
shape: `design-template.md`, or the workspace's `.claude/templates/design.md` (the template, or a pointer file:
`template: <path>`, optional `file: <name>`; its header, sections and notes bind; default doc `design.md` in the
project's docs folder, `project p<id>` shows it). Unset (design came first): propose one (workspace root a git repo:
`docs/projects/<slug>/`; else your repo's docs tree), then on the user's word `project p<id> --docs <folder>`.

## Rules

- Before designing: `knowledge.py find <topic>` (knowledge skill); cite the notes the design relies on.
- Re-entrant: read the doc and `project p<id>`, say where it stands in one line, advance one thing (two closed
  decisions beat six half-asked).
- Every section stays; nothing yet reads `—`. The header carries `Task: j<id>`; close it by handle,
  `job j<task> done`, never bare. Never run superpowers:brainstorming or writing-plans in the lead's tasks:
  brainstorming runs per build piece, in the session that builds it.
- No effort, hours or per-task dates. Decisions are people's: put each to the user with a recommendation; never
  decide one the analysis deferred to a person. Draft first, then one round of asks per step; never ask cold.
- Every pass: find each open domain task's holder in the sessions listing; "Registered, not running" or no row: tell
  the user and park the row (`blocker: <session> not running`).
- With a coordinator: while the design waits on others, your status names it: `--doing`, or a `--next` entry
  (`--next` replaces the whole list: list every open item).

## Steps

1. **Start.** Analysis not decided: say so; the user may start anyway, and the header reads
   `Analysis: — (product given by <who>, <date>)`, the shape's criteria taken from them. Then
   `job new "Design: <name>"`, `job --project p<id> --phase design`; `Task: j<id>` in the header.
2. **Facts.** A product: its requirements and recommended deployment architectures, from vendor docs, cited. A
   feature: the rules and records of each area it touches (specs, design docs), cited.
3. **Shape.** The top decisions (deployment form, HA, where it runs) against the analysis's criteria; each to the
   user with a recommendation; record.
4. **Questions by domain.** Every question the build needs answered (network, compute, storage, identity and
   access, certificates, backup, monitoring, config management, the product's own setup), grouped by the session
   owning each (listing names and notes). Your own area (the product's internal setup): rows with session = you,
   answered in your area, no handover. A domain with no session: tell the user (start one, or you answer it).
5. **Hand out.** Per domain session, make its task first: `job new "Design p<id>: <domain> questions"`, then
   `job --project p<id> --phase design`; after the last, `job j<lead task> current`. Then one handover per session
   (handovers.md, design shape) naming its `j<id>`, sent without a wait. The receiver records it with
   `backlog add --from <id> --job j<id> --text-file <file>`: the task moves to it, project and phase kept.
6. **Record.** Each hand-back arrives as a follow-up entry: each answer becomes a Decisions row (decision, session,
   task, criteria, outcome, evidence, recorded in), then `backlog done j<entry>`. Domains in conflict (sizing vs
   storage tier): to both sessions, or the user. Unanswerable now: Parked, with its blocker.
   **Seams.** Where one piece meets another (a mount point, data a display reads, an event a sound fires on, a port):
   a Seams row, each side agreed by its owner in its answers; one no one owns: to the user. The exit gate covers each.
7. **Close.** The exit gate clause by clause, each observable and naming its evidence; met only on a record read
   this pass. Not met: say "not closed", list what is open, stop. Met: `Status: closed`,
   `project p<id> --note "design closed"`, `job j<task> done`. Reopened later: `Status: open`,
   `project p<id> --note "design reopened: <why>"`, a new lead task `job new "Design: <name> (reopened)"` linked as
   in step 1; closed rows and pieces stay.
8. **Build hand-off.** Per piece, make its task: `job new "Build p<id>: <piece>"`, then
   `job --project p<id> --phase build`. A piece that goes live through a production change: its change task too,
   `job new "Change p<id>: <piece>"`, `job --project p<id> --phase rollout`, after its build task (rollout:
   `/production-change`). Then every order the design needs, `job j<b> --after j<a>` (trunk before VM,
   root CA before sub-CA), so holds are in force before anyone can start. Then one handover per session
   (handovers.md, build shape) naming its `j<id>`s. After the last, `job j<id> current` on your own piece or the job
   you had before: no task meant for another session stays your current one.

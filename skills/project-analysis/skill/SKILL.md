---
name: project-analysis
description: Take a project's need to a recorded decision - requirements, a fair options study (what we have, do nothing, candidate products), money cost, a recommendation, the user's decision. Use when choosing which product or approach delivers a capability ("how do we do secrets", "which SIEM"), or for a project's analysis phase (p<id> analysis). Not for analysing code, a bug or a failure (diagnosing-bugs), nor for designing a feature (superpowers:brainstorming).
---

# project-analysis: a need to a recorded decision

Run by the project's lead session (`/sessions`, projects.md); the coordinator never runs it. Spec: CIDE
`docs/2026-10-17-analysis-and-design-design.md`. Next phase: `/project-design`.

## Rules

- Re-entrant: read the doc and `project p<id>`, say where it stands in one line, advance the next unfinished step.
- Every section stays in the doc; one with nothing yet reads `—`.
- The header carries `Task: j<id>`, the lead's task. Close it by handle, `job j<task> done`, never bare: the current
  job moves when you take a backlog entry. It stays at intake: never run superpowers:brainstorming or writing-plans
  inside it.
- never effort: no hours, estimates or per-task dates, asked or written. Cost is money only (licences, hardware,
  subscriptions), one-off and recurring, `—` when unknown; currency from the user's words or the template's note,
  else one question in the first round.
- Propose, don't interrogate: draft first, ask only the gaps, one round per step; never ask cold for a section that
  may read `—`.
- The decision is a person's: record it on the user's word, never infer it.
- Docs folder: `project p<id>` shows it. Unset: propose one (workspace root a git repo: `docs/projects/<slug>/`;
  else the lead's own repo's docs tree), then on the user's word `project p<id> --docs <folder>`.
- The house template: `<workspace>/.claude/templates/analysis.md`, when present, is the template or a pointer file
  (`template: <path>`, optional `file: <name>`). Its header or frontmatter, sections and `>` notes bind; `file:`
  names the doc (default `analysis.md`). Else `analysis-template.md` beside this file.

## Steps

1. **Project.** Name the capability, never a candidate product ("Secrets management", not "Vault rollout"); a
   product in the request: propose the capability name and say why (the analysis picks the product). No project:
   `project new "<name>" --due YYYY-MM-DD --why "<reason>"`, or `project new "<name>"` while there is no date. You
   lead it.
2. **Task.** `job new "Analysis: <name>"`, then `job --project p<id> --phase analysis`. One task; `Task: j<id>` in
   the header.
3. **Draft before asking.** Read what exists: repo, current solution, prior docs, the trigger. Draft the need (the
   current solution and its gaps, one or two lines), the trigger (dated), requirements (must / should /
   constraints, with policy or compliance refs) and the option list (current way or do nothing, anything already
   owned, the stacks skill's entries for this need, candidates). Ask the gaps and confirm the options in one
   round. A deep pass, on the user's yes: grilling,
   through the Skill tool only when it lists it (home switches it off), else the user types `/grilling` or
   `/grill-with-docs`.
4. **Options.** At least two real options; check each against every must and should (vendor docs, licences,
   support, community), each source cited once. A forced choice (contract, mandate): one option and the
   constraint, said plainly. Never invent an option to fill the table. A wide market scan: offer deep-research (it
   spawns research agents: on the user's yes only, never for a two-option question); where it is not listed, give
   the user a written prompt. Small scans: WebSearch, WebFetch. Facts found (capability, best practice, their
   sources): the knowledge skill's capture -> library notes, which this doc links.
5. **Recommendation.** One option; reasons tied to the musts, then shoulds and cost (best at lowest cost). What
   design must settle (exact topology, sizing): Deferred to design, each with its criteria.
6. **Decision.** Put section 12's asks to the user, or whoever they name (a manager, a board). On their word:
   - Decided: `Status: decided`, the decision line (option, who, date),
     `project p<id> --note "analysis decided: <option> (<who>, <date>)"`, `job j<task> done`. Next:
     `/project-design`.
   - Rejected: ask: drop the project (`project p<id> drop`, `job j<task> drop`) or revise (`Status: draft`,
     `project p<id> --note "analysis rejected: <why>"`; the task stays open).
   - Deferred: `Status: deferred`, `project p<id> --note "analysis deferred: <until or why>"`; the task stays open,
     or drops on the user's word.

## Writing it

Decision voice ("the recommended option is ..."). One statement per point; tables for grids. No policy voice ("users
must"), no procedure steps, no design-grade detail (design's). Required content: sections 1-5, 12 and 13; the rest
may read `—`.

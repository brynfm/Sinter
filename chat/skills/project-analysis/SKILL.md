# project-analysis: a need to a decision document

## In chat

- Inputs: uploads and Project knowledge (the current solution, prior docs, a house template, an earlier draft).
- Output: `<capability>-analysis.md` in the outputs folder (`/mnt/user-data/outputs` when it exists), offered as a
  download; a later chat on the same analysis starts from an upload of it or Project knowledge.
- Sources: the user's files first; web search when it is on, each page read cited; off: the facts that need a source
  become marked gaps the user can fill.

## In Claude Code

- Inputs: the repo first (a house template the user names, the current solution's docs and config, prior analyses
  in `docs/analysis/`), then what the user gives.
- Output: `docs/analysis/<capability>-analysis.md`, or the folder the house template or the user names.
- Sources: the user's files and the repo first; web search and fetch where the tools allow, each page read cited;
  none: marked gaps.
- Commit the document after each step that changes it (draft, recommendation, decision); a cloud machine is thrown
  away, so push the working branch.

## Both surfaces

`<skill folder>` = the folder this file was read from; every path below is relative to it. Shape:
`analysis-template.md`. A house template wins: its header, sections and `>` notes bind. Output: one Markdown
document, `<capability>-analysis.md` (lowercase, each non-alphanumeric run as `-`), where your part above says. Use
for "how do we do secrets", "which SIEM", "keep the spreadsheet or buy a tool". Not for analysing code, a bug or a
failure, nor for designing a feature (the brainstorming skill, if present).
Section numbers below are the built-in template's; under a house template, map each to its matching section.

## Rules

- Re-entrant: an earlier draft found (your part above): read it, say where it stands in one line, advance the next
  unfinished step.
- Every section stays in the doc; one with nothing yet reads `—`.
- No effort: no hours, estimates or per-task dates, asked or written. Cost is money only (licences, hardware,
  subscriptions), one-off and recurring, `—` when unknown; currency from the user's words or the template's note,
  else one question in the first round.
- Never invent a fact: a price, feature, licence term, support date or quote comes from a source the user gave or one
  read now, cited in section 13. No source: `—` or a marked gap, listed for the user; never a guess.
- Propose, don't interrogate: draft first, ask only the gaps, one round per step; never ask cold for a section that
  may read `—`.
- The decision is a person's: record it on the user's word, never infer it.

## Steps

1. **Capability.** Name the capability, never a candidate product ("Secrets management", not "Vault rollout"); a
   product in the request: propose the capability name and say why (the analysis picks the product).
2. **Draft before asking.** Read what the user gave and what your part above names: the current solution, prior
   docs, the trigger. Draft the need (the current solution and its gaps, one or two lines), the trigger (dated),
   requirements (must / should / constraints, with policy or compliance refs) and the option list (the current way
   or do nothing, anything already owned, the stacks skill's entries for this need, candidates). Ask the gaps and
   confirm the options in one round.
3. **Options.** At least two real options; check each against every must and should (vendor docs, licences,
   support, community), each source cited once. A forced choice (contract, mandate): one option and the constraint,
   said plainly. Never invent an option to fill the table. Sources: as your part above says. A wide market scan:
   the deep-research skill, if present, on the user's yes only, never for a two-option question; else a few narrow
   searches.
4. **Recommendation.** One option; reasons tied to the musts, then shoulds and cost (best at lowest cost). What
   design must settle (exact topology, sizing): section 11, Deferred to design, each with its criteria.
5. **Decision.** Put section 12's asks to the user, or whoever they name (a manager, a board). On their word:
   - Decided: `Status: decided`, the Decided line (option, who, date). Next: the design of that option.
   - Rejected: ask: stop there, or revise (`Status: draft`, the reason in one line under the header; back to the step
     it reopens).
   - Deferred: `Status: deferred`, until when or why, in one line under the header.
6. **Deliver.** Cut to what the decider needs, then the humanizer skill's pass over the prose, if present (tables,
   names, numbers and sources untouched). The .md where your part above says; a .docx on the user's ask, converted
   from the finished .md (the docx skill, if present). The reply: where it stands in one line, the gaps, the decision
   asked.

## Writing it

Decision voice ("the recommended option is ..."). One statement per point; tables for grids. No policy voice ("users
must"), no procedure steps, no design-grade detail (design's). Required content: sections 1-5, 12 and 13; the rest
may read `—`.

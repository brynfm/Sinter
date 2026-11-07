# project-design: the chosen option, domain by domain, to ordered build tasks

One conversation takes a chosen product, or a feature that touches several areas, from "we chose it" to a design doc
and an ordered list of build pieces. Before it: the project-analysis skill (the need, the options, the user's decision).
Doc shape: `<skill folder>/design-template.md` (`<skill folder>` = the folder this file was read from); the user's own
template, if they name one, binds instead: its header, sections and notes.

## Rules

- Before designing: look up what is already recorded on the topic with the knowledge skill; cite the notes the design
  relies on.
- Re-entrant: read the doc so far, say where it stands in one line, advance one thing (two closed decisions beat six
  half-asked).
- Every section stays; nothing yet reads `—`.
- No effort, hours or per-task dates. Decisions are people's: put each to the user with a recommendation; never decide
  one the analysis deferred to a person. Draft first, then one round of asks per step; never ask cold.
- A feature one person builds in one place is for the brainstorming skill, not this one. Brainstorming
  runs per build piece, after the design closes, never inside these steps.

## Steps

1. **Start.** Analysis not decided: say so; the user may start anyway, and the header reads
   `Analysis: — (product given by <who>, <date>)`, the shape's criteria taken from them.
2. **Facts.** A product: its requirements and recommended deployment architectures, from vendor docs, cited. A
   feature: the rules and records of each area it touches (specs, design docs), cited.
3. **Shape.** The top decisions (deployment form, HA, where it runs) against the analysis's criteria; each to the user
   with a recommendation; record.
4. **Questions by domain.** Every question the build needs answered (network, compute, storage, identity and access,
   certificates, backup, monitoring, config management, the product's own setup), grouped by domain. Each question
   carries what is fixed already and the criteria it is judged on. Your own area (the product's internal setup): you
   answer it, with evidence. The other domains: the part for your surface says who answers. A domain nobody owns: tell
   the user (name an owner, or the user answers it).
5. **Record.** Each answer becomes a Decisions row (decision, owner, criteria, outcome, evidence, recorded in), with its
   evidence (a measurement, a vendor doc, a config read). Domains in conflict (sizing vs storage tier): both answers to
   the user. Unanswerable now: Parked, with its blocker.
   **Seams.** Where one piece meets another (a mount point, data a display reads, an event a sound fires on, a port): a
   Seams row, each side agreed by its owner in its answers; one no one owns: to the user. The exit gate covers each.
6. **Close.** The exit gate clause by clause, each observable and naming its evidence; met only on a record read this
   pass. Not met: say "not closed", list what is open, stop. Met: `Status: closed`. Reopened later: `Status: open`, a
   line saying why; closed rows and pieces stay.
7. **Build pieces.** Each piece an ordered task in the Pieces table: owner, what it comes after (trunk before VM, root
   CA before sub-CA), a change task when the piece goes live through a production change (the production-change
   skill). A piece starts with the brainstorming skill, from the design doc and its area's record of its decisions.

## In chat

The analysis arrives pasted or uploaded; without it, step 1's no-analysis header. The design lives in a markdown file the user keeps: the conversation may end. Build it in the sandbox from the template
and hand it over as a download in the outputs folder (`design-<slug>.md`) after each closed step. To continue later,
the user uploads it.

- Step 4: write the questions for each other domain as one block the user can forward to that domain's owner (domain,
  numbered questions, each with its fixed constraints and criteria). Nothing is sent from here; the user brings the
  answers back, pasted or uploaded, and step 5 records them.
- Look-ups in steps 2 and 3 use the web where it is on; else the user supplies the vendor documents, and a fact not
  found is marked unverified.

## In Claude Code

Keep the doc in the repo, with the user's word on where: `docs/projects/<slug>/design.md`, or the repo's docs tree.
Commit it when a step closes, by pathspec, and push the working branch: the machine may be thrown away.

- Step 4: the user answers the other domains, or names who does. A question that vendor docs or the repo's own records
  answer may go to a subagent where the tool exists (one question each, evidence cited); its answer is a draft the
  user confirms, never a decision.
- Step 7: the Pieces table is the task list; no tracker is written to.

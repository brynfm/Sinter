---
name: project-tracker
description: Mirror a Sinter project one way into an outside tracker (Asana, Jira, GitHub Projects, Linear) through the session's connector, and report what colleagues changed there. Use for "put p<id> in Asana", "sync the tracker", "push the project to Jira". Run by the project's lead.
---

# project-tracker: the project, mirrored one way into the workspace's tracker

Not for writing a status report (project-report) or for importing work from a tracker.

Run by the project's lead only; the coordinator does no project work.
Profile shape and the Asana example: `tracker-asana.md`.
Facts: `export --json --project p<id> --with-text`, read once (exit code first: not 0 = `{"error"}`; 2 can be
busy: retry): `start`, `due`, `due_why`, `docs`, project history `change` (the `tracker:` row), `jobs` with
`handle`, `title`, `phase`, `stage`, `owner`, `counted`, `closed_how`, `after`. `--with-text` also returns job `text`
and history `note`: read, never pushed.
Sinter is the source of truth whatever the tracker shows: a change made there is never applied to Sinter by itself.
Never write an estimate, an effort field or a task date, whatever the tool offers; the project's start and due are
the only dates pushed.

## Steps

1. **Lead check, first.** `project p<id> --json` (the export carries no session ids by design): `lead.id` is not
   this session's id (`CLAUDE_CODE_SESSION_ID`): stop before any connector call ("p<id> is led by <lead.name>: ask it
   to push"). The lead is null (its lead was forgotten): on the user's word take it,
   `project p<id> --lead <this session>`, else stop.
2. **Profile.** `<workspace>/.claude/templates/tracker.md`: the profile, or a pointer file `template: <path>`.
   Absent: ask which tool, or none; draft one from the connected server's tools (its `tools/list`) or the user's
   words, shaped as `tracker-asana.md`; show it; write it on the user's word. Where the workspace has
   a house skill that already pushes plans to the tool: offer once that the user retire it; edit it only on their word.
3. **Connector.** The profile's connector present here (its MCP tools listed, its CLI on PATH, its script found).
   Absent: stop, name it and the profile's connect note, and offer the paste-ready list instead (project, phases,
   each task with `(j<id>)`, the order).
4. **Mapping.** `<project docs>/tracker.md` (`docs` resolved against the workspace root, the folder holding
   `.claude/rules/sessions.md`): header `Tracker: <tool> · Project: <outside id> <url> · Last push: <date>`; a table
   task · outside id · url · pushed (title, phase, state, after). No docs folder: propose one first. No mapping file:
   the tracker project is the history row `tracker: <tool> <url>` (step 8) in the export's project `history`; rebuild
   the header from it; no such row: this is the first push. Recovery, before any create: list the tracker project's
   items; one whose name carries `(j<id>)` and has no row is adopted (its id came from the connector, so it is not
   invented); a hit is an update, never a create.
5. **Plan the push**, compared on `j<id>` and title (an owner renamed is updated silently, never a row of its own):
   - Project: name, start, due; the reason and the docs link in its description.
   - One item per task, open and closed (the percent needs both; done ones completed on the first push): name
     `<title> (j<id>)`, the phase as section or label, the owner session in the description, the profile's
     assignee. Never the task's text: handover detail stays inside. No task due date, no estimate, ever.
   - Order: each `after` edge inside the project as the tool's dependency, within the profile's limit (said when
     reached). An edge to a task outside the project, or a tool with no dependencies: description text "after j12
     (ships, outside this project)", marked not mirrored.
   - Dropped or merged: never closed as done. The tool's not-done close where it has one (Jira "Won't Do", GitHub
     "not planned", Linear "Canceled"); else the profile's `Dropped:` rule; `none`: rename with the prefix `dropped: `.
   - Show it as one table: creates, updates, completions, removals, dependency changes, not mirrored.
6. **Apply** on the user's word: always on the first push and on any removal, else as the profile's `Confirm:` says.
   Each mapping row is written the moment its create returns, before the next call; ids and URLs exactly as the
   connector returns them, never invented. A call fails: stop, say what was and was not applied. A tool lacks a
   needed call (delete, dependency): the fallback above, said in the table.
7. **Drift.** Read the tracker project back: items completed, reopened, deleted or renamed there; dependencies
   changed there; items with no row and no `(j<id>)` (a colleague added them). Each is a finding for the user, never
   applied to Sinter by itself: this session's task, offer the change here (`job j<id> done` from intake or build
   only); another session's, ask its owner (`/sessions`); a new outside item, add it here as a task (whose?) or
   leave it.
8. **First push**: `project p<id> --note "tracker: <tool> <url>"`. `Last push: <date>` in the mapping each time.

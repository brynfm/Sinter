---
name: production-change
description: Plan a production change as a gated change request and runbook, for any ITSM (Halo, ServiceNow, Jira Service Management) or none, then record its outcome; or hand out a project's rollout changes (p<id> rollout). Use for a change request, a maintenance window, a version or firmware upgrade, a config rollback or a migration that needs approval before it runs. Not for organisational change (training, adoption) or a code change's pull request.
---

# production-change: one change, a gated record and runbook, closed on its outcome

Run by the session owning the changed system. Spec: CIDE `docs/2026-10-17-production-change-design.md`. Side files:
`interview.md` (asking), `record.md` (the record), `runbook.md`, `profile-halo.md` (the ITSM profile; Halo example),
`lead-rollout.md` (a project's rollout, by its lead). Paste only: never push to an ITSM. Never invent an ITSM value,
a computed field, a vendor URL, a ticket or a defect. No effort, hours or task dates: the window lives in the record.

## Steps

1. **Scope.** Restate it in one sentence; confirm. A bare "plan a change": one scope question first.
2. **Task.** Find its records: grep `Task: j<id>` (the handed-over or current task) in the project's `changes/`, the
   profile's records folder, `docs/changes/`. Found: read them and the task, say where it stands in one line, work
   on the record not final; a window end passed with `Status: submitted` or `approved`: ask the outcome first
   (step 12); every record final and the task open: the retry, a new record from step 4 with the same
   `Task: j<id>`, never a new task. New: a handover's `hand over j<id>` is the task; else `job new "Change: <summary>"`, then in a project
   `job --project p<id> --phase rollout` (a build-time change to a live system: `--phase build`). Header
   `Task: j<id>`; close it by handle, never bare. The task stays at intake. While it waits for its window or outcome,
   your status names it (`--next` replaces the whole list: list every open item).
3. **Profile.** `<workspace>/.claude/templates/change.md`: the profile, or a pointer file `template: <path>`.
   Absent: ask once which ITSM takes the change, or none. None: built-in fields (`record.md`). An ITSM and no
   profile: draft one (`profile-halo.md`), show it, write it on the user's word.
4. **Anchors.** Before asking: the docs that describe the changed systems (project docs folder and design, owner
   sessions' records, repo docs, runbooks, ADRs), each by path or house id. A version or vendor patch: the vendor's
   release documents for the target version. A system another session owns: ask that session for its procedure or
   steps; never write another area's commands from guesswork. Several systems in one window: the session whose
   system carries the risk owns the record; the others answer its questions.
5. **Defaults.** Pre-fill from scope and anchors; each marked as a default the user may override.
6. **Interview** by `interview.md`: one section at a time, a recommended default per field.
7. **Window.** End after start; overnight: confirm the end date; the working-hours challenge resolved. Two windows:
   two changes, the second after the first.
8. **Write** record and runbook together (`record.md`, `runbook.md`). Folder: a project's change:
   `<project docs>/changes/` (committed: project evidence); else the profile's records folder; else propose
   `docs/changes/` in your repo and confirm. Slug: start date, then the summary in lowercase with each
   non-alphanumeric run as `-`. A non-project folder and the ITSM is the system of record: flag that the user may
   git-ignore it; never edit `.gitignore`. Then the humanizer skill on the record's prose (embedded mode):
   commands, ids, times and the record's sections stay.
9. **Gate.** `python ${CLAUDE_SKILL_DIR}/scripts/check_record.py <record>` (the machine's Python). Fix every FAIL by
   cutting, or moving content to the runbook, never by dropping a section; read each WARN. Recap only after PASS.
10. **Recap.** Both paths, the verdict line, the gate result, the word count, pending sections and gaps, computed
    fields left blank; with an ITSM, the form to paste into and which part goes in which field (profile).
11. **Submitted.** The user gives the ticket id: header `Ticket: <id>` and `Status: submitted`;
    `job j<task> --title "Change <id>: <summary>"`. ITSM none: the user's go is `Status: approved` (who, date).
12. **Outcome.** After the window, on the user's word: append `## Outcome` (result: successful, backed out or
    failed; deviations from the runbook; backout used; follow-ups as new tasks or handovers) and set Status.
    Successful: `job j<task> done`. Backed out or failed: nothing delivered, so the task stays open for the retry,
    never done; what waits on it keeps waiting. The retry is a new record for its new window, same task. The user
    gives it up, or cancels before the window (`Status: cancelled`): `job j<task> drop`. A handed-over change: the
    hand-back names record, ticket and result, and the lead writes the project's note; you lead it: `lead-rollout.md`.

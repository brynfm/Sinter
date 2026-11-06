---
name: production-change
description: Plan a production change as a gated change request and runbook, any ITSM or none, then record its outcome. Use for a change request, maintenance window, or a production upgrade, rollback or migration.
---

# production-change: one change, a gated record and runbook, closed on its outcome

`<skill folder>` = the folder this file was read from; every path below is relative to it. Side files:
`interview.md` (asking), `record.md` (the record), `runbook.md`, `profile-halo.md` (the ITSM profile; Halo example).
Any ITSM (Halo, ServiceNow, Jira Service Management) or none. Paste only: never push to an ITSM. Never invent an ITSM
value, a computed field, a vendor URL, a ticket or a defect. No effort, hours or task dates: the window lives in the
record. Not for organisational change (training, adoption) or a code change's pull request.

## In chat

- Inputs: the profile, the anchors and release documents come from Project knowledge or the user's uploads. Missing:
  ask for the file once. A URL the user gives: read it when web access is on; else ask for the document itself.
- Files: write record and runbook in a work folder; deliver both to the outputs folder (`/mnt/user-data/outputs` when
  it exists), offered as downloads. The user keeps them; a later chat on the same change starts from an upload of them
  or Project knowledge.
- The gate reads the .md record only. A .docx (the user's ask, or the ITSM takes one): a conversion of the record
  after PASS (the docx skill, if present), offered beside the .md. A change after that: edit the .md, gate again,
  convert again; never hand over an edited .docx the gate has not seen.
- A system another team owns: its procedure or steps come from the user (that team's doc, an upload); never write
  another area's commands from guesswork.

## Steps

1. **Scope.** Restate it in one sentence; confirm. A bare "plan a change": one scope question first.
2. **Earlier records.** Ask once, in one round with step 3's profile question, whether this change has a record
   already (an upload, Project knowledge). Found: read
   it, say where it stands in one line, work on the record not final; a window end passed with `Status: submitted` or
   `approved`: ask the outcome first (step 12); every record final and the change still wanted: the retry, a new
   record from step 4, its Sources line naming the earlier record. None: a new record.
3. **Profile.** The house's ITSM profile from Project knowledge or an upload (its lines: `profile-halo.md`). Absent:
   ask, in step 2's round, which ITSM takes the change, or none. None: built-in fields (`record.md`). An ITSM and no profile: draft
   one (`profile-halo.md`), show it, and on the user's word offer it as a download to add to Project knowledge.
4. **Anchors.** Before asking: the documents that describe the changed systems (design docs, runbooks, procedures,
   ADRs from Project knowledge or uploads), each by name or house id. A version or vendor patch: the vendor's release
   documents for the target version. Several systems in one window: the system that carries the risk owns the record;
   the others' steps come from their owners (In chat).
5. **Defaults.** Pre-fill from scope and anchors; each marked as a default the user may override.
6. **Interview** by `interview.md`: one section at a time, a recommended default per field.
7. **Window.** End after start; overnight: confirm the end date; the working-hours challenge resolved. Two windows:
   two changes, the second after the first.
8. **Write** record and runbook together (`record.md`, `runbook.md`). Slug: start date, then the summary in lowercase
   with each non-alphanumeric run as `-`. Files: `<slug>.md` (record), `<slug>-runbook.md`. Then the humanizer skill's
   pass on the record's prose (embedded mode), if present: commands, ids, times and the record's sections stay.
9. **Gate.** `python <skill folder>/scripts/check_record.py <work folder>/<slug>.md` (the record, never the runbook).
   Exit 0 = RESULT: PASS; 1 = a FAIL; 2 = no such file, or a runbook given. Fix every FAIL by cutting, or moving
   content to the runbook, never by dropping a section; read each WARN; run again. Show the gate's output. Recap only
   after PASS.
10. **Recap.** Both files as downloads, the verdict line, the gate result, the word count, pending sections and gaps,
    computed fields left blank; with an ITSM, the form to paste into and which part goes in which field (profile).
11. **Submitted.** The user gives the ticket id: header `Ticket: <id>` and `Status: submitted`; the updated record as a
    download. ITSM none: the user's go is `Status: approved` (who, date).
12. **Outcome.** After the window, on the user's word, the record uploaded or in Project knowledge: append
    `## Outcome` (result: successful, backed out or failed; deviations from the runbook; backout used; follow-ups as a
    list for the user) and set Status; the record as a download. Backed out or failed: nothing delivered; the retry is
    a new record for its new window (step 2). Cancelled before the window: `Status: cancelled`.

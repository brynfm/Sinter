# production-change: one change, a gated record and runbook, closed on its outcome

## In chat

- Inputs: the profile, earlier records, the anchors and release documents come from Project knowledge or the user's
  uploads. Missing: ask for the file once. A URL the user gives: read it when web access is on; else ask for the
  document itself.
- Files: write record and runbook in a work folder; deliver both to the outputs folder (`/mnt/user-data/outputs` when
  it exists), offered as downloads. The user keeps them; a later chat on the same change starts from an upload of them
  or Project knowledge.
- A profile drafted at step 3: on the user's word, offered as a download to add to Project knowledge.
- The gate reads the .md record only. A .docx (the user's ask, or the ITSM takes one): a conversion of the record
  after PASS (the docx skill, if present), offered beside the .md. A change after that: edit the .md, gate again,
  convert again; never hand over an edited .docx the gate has not seen.

## In Claude Code

- Inputs: the repo first: the profile (`docs/changes/change-profile.md`, or the path the user names), earlier records
  (search `docs/changes/` and the profile's records folder for the change), the design docs, runbooks, procedures and
  ADRs that describe the changed systems; then what the user gives (a file, a URL to fetch).
- Files: propose `docs/changes/<slug>.md` and `docs/changes/<slug>-runbook.md`, or the profile's records folder when it
  names one, and confirm. The ITSM is the system of record: on a local machine, offer once that the user may keep the
  folder out of git; never edit `.gitignore`. On a cloud machine (`CLAUDE_CODE_REMOTE` = true) the machine is thrown
  away: record and runbook must be committed and pushed or they are lost.
- A profile drafted at step 3: written to `docs/changes/change-profile.md` on the user's word.
- Gate: `python <skill folder>/scripts/check_record.py docs/changes/<slug>.md`, then `docs/changes/<slug>-runbook.md`.
- After PASS, and after each later step that changes the record (ticket, outcome): when the folder is tracked, commit
  record and runbook; on a cloud machine push the working branch.

## Both surfaces

`<skill folder>` = the folder this file was read from; every path below is relative to it. Side files:
`interview.md` (asking), `record.md` (the record), `runbook.md`, `profile.md` (the ITSM profile; a stock-form example).
Any ITSM (ServiceNow, Jira Service Management, Freshservice, Halo) or none. Paste only: never push to an ITSM. Never invent an ITSM
value, a computed field, a vendor URL, a ticket or a defect. No effort, hours or task dates: the window lives in the
record. Not for organisational change (training, adoption) or a code change's pull request.

Where inputs come from and where files go: your part above. A system another team owns: its procedure or steps come
from the user (that team's doc, an upload or a repo file); never write another area's commands from guesswork.

## Steps

1. **Scope.** Restate it in one sentence; confirm. A bare "plan a change": one scope question first.
2. **Earlier records.** Look for a record of this change (your part above), and ask once, in one round with step 3's
   profile question, when none is found. Found: read it, say where it stands in one line, work on the record not
   final; a window end passed with `Status: submitted` or `approved`: ask the outcome first (step 12); every record
   final and the change still wanted: the retry, a new record from step 4, its Sources line naming the earlier
   record. None: a new record.
3. **Profile.** The house's ITSM profile (its lines: `profile.md`; where it lives: your part above). Absent:
   ask, in step 2's round, which ITSM takes the change, or none. None: built-in fields (`record.md`). An ITSM and no
   profile: draft one (`profile.md`), show it, and keep it on the user's word (your part above).
4. **Anchors.** Before asking: the documents that describe the changed systems (design docs, runbooks, procedures,
   ADRs), each by name, path or house id. A version or vendor patch: the vendor's release documents for the target
   version. Several systems in one window: the system that carries the risk owns the record; the others' steps come
   from their owners.
5. **Defaults.** Pre-fill from scope and anchors; each marked as a default the user may override.
6. **Interview** by `interview.md`: one section at a time, a recommended default per field.
7. **Window.** End after start; overnight: confirm the end date; the working-hours challenge resolved. Two windows:
   two changes, the second after the first.
8. **Write** record and runbook together (`record.md`, `runbook.md`). Slug: start date, then the summary in lowercase
   with each non-alphanumeric run as `-`. Files: `<slug>.md` (record), `<slug>-runbook.md`. Then the humanizer skill's
   pass on the record's prose (embedded mode), if present: commands, ids, times and the record's sections stay.
9. **Gate.** `python <skill folder>/scripts/check_record.py <folder>/<slug>.md` (the record), then the same on
   `<folder>/<slug>-runbook.md` (each script step says what it does). Exit 0 = RESULT: PASS; 1 = a FAIL; 2 = no such
   file. Fix every FAIL by cutting, or moving content to the runbook, never by dropping a section; read each WARN;
   run again. Show the gate's output. Recap only after both PASS.
10. **Recap.** Both files (downloads in chat, paths in Claude Code), the verdict line, the gate result, the word
    count, pending sections and gaps, computed fields left blank; with an ITSM, the form to paste into and which part
    goes in which field (profile).
11. **Submitted.** The user gives the ticket id: header `Ticket: <id>` and `Status: submitted`; the updated record
    delivered as your part above says. ITSM none: the user's go is `Status: approved` (who, date).
12. **Outcome.** After the window, on the user's word, with the record at hand (uploaded, in Project knowledge or in
    the repo): append `## Outcome` (result: successful, backed out or failed; deviations from the runbook; backout
    used; follow-ups as a list for the user) and set Status; the record delivered again. Backed out or failed:
    nothing delivered; the retry is a new record for its new window (step 2). Cancelled before the window:
    `Status: cancelled`.

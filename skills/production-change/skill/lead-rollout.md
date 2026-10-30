# A project's rollout (production-change, run by the project's lead)

Only the lead or the coordinator writes a project's notes and orders tasks across sessions. The owner sessions plan
and run each change (SKILL.md) and hand the result back.

1. **Early, at the build hand-off** (project-design step 8): a piece that goes live through a production change gets
   its change task with it: `job new "Change p<id>: <piece>"`, `job --project p<id> --phase rollout`,
   `job j<change> --after j<build piece>`, named in the same handover as the piece. Holds are in force before anyone
   can start.
2. **Rollout task.** `job new "Rollout: <project>"`, `job --project p<id> --phase rollout`. In the project's docs
   folder, `rollout.md`: header `Project: p<id> · Task: j<id> · Status: open`, then one table, change · owner
   session · task · window · record · outcome. Order, holds and states live in `project p<id>`.
3. **Changes not yet made.** One row per change (one system window each). Per row:
   `job new "Change p<id>: <summary>"`, `job --project p<id> --phase rollout`, then its order,
   `job j<change> --after j<earlier>`, only on an open task (a closed one has nothing to wait for: skip it). After
   the last, `job j<rollout task> current`: no task meant for another session stays yours. Then one handover per
   owner session (below), naming its `j<id>`s, sent without a wait.
4. **Each pass.** Per open row: its owner in the sessions listing ("Registered, not running" or no row: tell the user,
   mark the row `blocker: <session> not running`); a window end passed with no outcome: ask the owner (a question).
   Each hand-back: update the row, `project p<id> --note "change <ticket or slug>: <result>"`,
   `backlog done j<entry>`. Backed out or failed: the row stays open (the owner's task stays open for the retry);
   the row carries the current attempt, earlier ones go in its outcome cell (`backed out <date>; retry <slug>`).
   Every row closed: `Status: done`, `project p<id> --note "rollout done"`, `job j<rollout task> done`. With a
   coordinator: while waiting on owners, your status names it (`--next` replaces the whole list: list every open
   item).

## The change handover (`/sessions` "Hand over" format)

One message per owner session, all its changes in it; never a broadcast. The receiver records it with
`backlog add --from <id> --job j<id> --text-file <file>`: the task moves to it with its project, phase and holds.

    Handover from <name>: plan and run <change> for p<id> <project> (hand over j<id>).
    Project: p<id> <project> (rollout)
    Why: <the user's request; the design's piece and why it goes live now>
    What: hand over j<id>. Plan it with /production-change: record gated, submitted (or approved), runbook ready.
      Window: <constraints: after j<a> closes, out of hours, a vendor slot>. Approvals: <who>.
    Where: <design doc path>; <project docs>/changes/
    Done when: the outcome recorded; the hand-back names the record, the ticket and the result.
    Reply to: <name> (<id>)
    Rules: /sessions, Receiving

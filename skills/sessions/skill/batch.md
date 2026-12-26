# Building: a plan's independent parts at once

Pays only for `READY_LEAST` or more parts of ten minutes and up, similar length (`sessions_batch_ready.py`; usual builder
minutes: `USUAL_BUILDER` there); at most `BATCH_MOST` (`sessions_lanes.py`). Offered at `extended`; `Batch:` marks work at
every level. Never: steps needing each other's answers, one file reworked, risky areas (history, data, deployments,
security, concurrency and timing).

## Plan that splits
- Mark a batch only on disjoint files and no dependency; the plan review checks
  independence (symbols, shared modules, generated files).
- Read: `### Task <number>` or `### T<number>`; `**Files:**` or `Files:`, then `Create|Modify|Test:`, paths in backticks,
  whole from the repo root; function names there without (read as paths).
- First task: shared interfaces, data formats, generated files; landed before the rest.
- Each part: own files, own test file, similar length. File most parts need: split in first task, or one owner. Most-touched
  files (`git log --since=<14 days> --name-only`): list them; splitting one = its owner session's call.
- Free parts next to each other. No part names another by id, place or produced name; each names the first task only.
- Risky task: `(risky)` in its heading or `Risky: yes` in its section; plan-wide `Risky` list names each, no ranges.
- Many small fixes: one builder per group touching the same area, not one each.
- `sessions.py batch <plan> --ready` before the plan review (`--from <task id>`: earlier tasks done). Then write the `Batch:`
  mark; prove it with `batch` once the first task landed.

## Run: `batch` prints the steps; beside them
- Lead = session holding the plan: one place, one `go`; builds nothing meanwhile. Builders: agents table.
- Open batch refuses every other session's `land --branch`: tell the coordinator before opening; close at once after the
  last lane landed, before any test run.
- At dispatch: one background timer, twice the usual builder time. Builder not done then: one line to it, second timer of
  ten minutes; still not done: stop it, `--given-up`, build that task in order after.
- Lane that does not rebase: its builder redoes it. Generated files outside `lane-rules.json`: lead rebuilds once, after the
  last lane.
- Combined run: once, after the plan's last task or batch. Passed -> review of the combined diff.
  The run catches what tests cover: a clean merge can still break behaviour.
- Lead gone, batch open: `land --status` shows it; coordinator closes it (`--given-up` per lane not landed). Closed, no run on
  record: coordinator gives the job to another session, combined run first.
- Usage limit: finished lanes land, the rest resume later. Never another account or model by itself.
- Ledger, by the lead: minutes from first open to combined pass, each builder's minutes, lanes redone; cost:
  `tokens --jobs`.

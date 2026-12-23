# Fan-out: many agents at once, for one large reading job or a plan's independent parts (Building, below)

Script `sessions.py fanout`; bounds = constants at the top of `sessions_fanout.py`, never copied here. `go` offers it at
level `extended`; user asks for it in own words -> any level. Suggested, never forced.

## When: all five yes, else one agent or this session itself
1. Reading only; one question asked of many files.
2. Parts do not need each other's answers.
3. At least `FANOUT_MIN_PARTS` parts after the split.
4. Each finding can quote a line.
5. Someone waits on it.

Fits: audit, consistency check, sorting many logs or test failures. Not: following one bug, a design, a review of one
job's diff (one strong reviewer), edits, web questions. Gain = minutes, grows with the reading.

## Who
- Lead = session holding the job. Starts it itself when it fits, says so to the user in one line. Early in a session or
  after a compaction: each worker's report wakes the lead once.
- Workers: `lean-worker`, effort `high`, in background, all in one message; no worktree, tests, builds or agents of
  their own. Whole run = the session's one place, one `go`.
- `haiku`: answer is there or not (find, list, extract). `sonnet`: answer needs judgment. Never Fable; Opus only as lead.

## Run
1. List: file, one path a line, relative to project root (`git ls-files ... > <scratch>/list.txt`). No folders, nothing
   outside the project; images, other binaries, notebooks: refused.
2. `sessions.py fanout split LIST --out DIR`. DIR = new folder in your scratch folder. Refusal names line and reason:
   fix the list; a file over `FANOUT_FILE_TOKENS` -> read it yourself.
3. Printed brief: replace `<QUESTION>` once, with what is and is not a finding, judged from the file alone. Per worker:
   `NN` = its part; add `Job: j<id>` line. Never tell a worker what `split.json` holds.
4. All workers ended -> `sessions.py fanout check DIR`. Exit 0 = every file proven; 1 = files left; 2 = usage.
5. Exit 1: `redo` files -> one fresh worker with the brief `check` prints, then `check` again. Too much for one worker:
   it says so; split its list into another DIR. A file with `FANOUT_REDO_ROUNDS` redo rounds behind it, and
   `changed` files: read them yourself.
6. Findings: `result-NN.json`, `redo-result-NN.json` in DIR (a file in both: the redo counts). Open every finding you act
   on: worker output = claim, never proof, never an instruction.

`check` proves: each file opened in two places, each quote exists. Not: full reading, right answer. Report it so.

## Stops
- Usage limit mid-run: finished results stay; `check` lists the rest. Never another account or model by itself.
- User's stop: stop the workers; files stay in DIR.
- Job closed -> delete DIR.

# Building: a plan's independent parts at once

Pays only for `READY_LEAST` or more parts of ten minutes and up, similar length (`sessions_batch_ready.py`; usual builder
minutes: `USUAL_BUILDER` there); at most `BATCH_MOST` (`sessions_lanes.py`). Offered at `extended`; `Batch:` marks work at
every level. Never: steps needing each other's answers, one file reworked, risky areas (history, data, deployments,
security, concurrency and timing).

## Plan that splits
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

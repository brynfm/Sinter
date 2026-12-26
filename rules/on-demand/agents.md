# Agents: the model and effort for each one

An agent's model follows what its work steers: documents that drive work (spec, plan) get the strongest; the narrower the job, the cheaper. Efficient, never at accuracy's cost. One row set, by the plan tier; the rest is shared.

`extended` tier (several accounts, API credits): Sessions run the newest Opus (`opus`; `opus[1m]` hides the VS Code panel's effort control) at high effort.

| Agent | Model | Effort to pass |
|---|---|---|
| Review of a spec or plan (brainstorming, writing-plans) | `opus` | `high` |
| Final whole-branch review, risky work included | `opus` | `high` |
| Review of one feature (its tasks' whole diff), small or large | `opus` | `high` |
| Review of one risky task | `opus` | `high` |
| Review of screenshots, mockups or charts (websites, dashboards) | `opus` | `high` |
| Re-review of a fix: only when it changed a design or interface, is in a risky area, or its report says partly | `opus` | `medium` |
| Read-only search or lookup | `haiku` | `low` |
| Long reading (many files, long documents or logs) | `sonnet` | `medium` |
| Build | small or simple -> Opus, in the session (or an `opus` agent when the session's context is long); an agent's build -> `opus` | by task, below |
| Other work | `sonnet` or `opus`, by task as above | by task, below |

Fable: an agent runs it only when the coordinator (none: the user) names it for that job; first `sessions.py fable` (`--unattended` when no person is there); headless: never. That command says `opus`, or Fable refuses -> `opus`, same brief and effort, never reworded for Fable; say it fell back.

Autonomous project: the table; a stand-in answering for the user runs `opus` `high` (`xhigh` when irreversible or hard to see); `opus` refuses -> `sessions.py ask --job jN`.

`full` tier (Max 20x, Team premium, Enterprise, API): Sessions run the newest Opus (`opus`; `opus[1m]` hides the VS Code panel's effort control) at high effort.

| Agent | Model | Effort to pass |
|---|---|---|
| Review of a spec or plan (brainstorming, writing-plans) | `opus` | `high` |
| Final whole-branch review, risky work included | `opus` | `high` |
| Review of one feature (its tasks' whole diff), small or large | `sonnet` for a small one; `opus` for a large one | `sonnet`: `medium`; `opus`: `high` |
| Review of one risky task | `opus` | `high` |
| Review of screenshots, mockups or charts (websites, dashboards) | `opus` | `high` |
| Re-review of a fix: only when it changed a design or interface, is in a risky area, or its report says partly | `sonnet` | `medium` |
| Read-only search or lookup | `haiku` | `low` |
| Long reading (many files, long documents or logs) | `sonnet` | `medium` |
| Build | small or simple -> Opus, in the session (or an `opus` agent when the session's context is long); clear, with tests -> `sonnet`; hard, cross-cutting or underspecified -> `opus` | by task, below |
| Other work | `sonnet` or `opus`, by task as above | by task, below |

Fable: an agent runs it only when the coordinator (none: the user) names it for that job; first `sessions.py fable` (`--unattended` when no person is there); headless: never. That command says `opus`, or Fable refuses -> `opus`, same brief and effort, never reworded for Fable; say it fell back.

Autonomous project: the table; a stand-in answering for the user runs `opus` `high` (`xhigh` when irreversible or hard to see); `opus` refuses -> `sessions.py ask --job jN`.

`standard` tier (Pro, Max 5x, Team standard): Sessions run the newest Opus (`opus`) at medium effort.

| Agent | Model | Effort to pass |
|---|---|---|
| Review of a spec or plan, or final whole-branch review, the most demanding work included | `opus` | `high` |
| Review of one feature (its tasks' whole diff) or of one risky task | `sonnet`; `opus` only for a large or risky one | `sonnet`: `medium`; `opus`: `high` |
| Re-review of a fix: only when it changed a design or interface, is in a risky area, or its report says partly | `sonnet` | `medium` |
| Read-only search or lookup | `haiku` | `low` |
| Long reading (many files, long documents or logs) | `sonnet` | `medium` |
| Build | small or simple -> in the session; clear, with tests -> `sonnet`; hard -> `opus` | by task, below |
| Other work | `sonnet` or `opus`, by task as above | by task, below |

Effort by task (reviews, searches, long reading: the table); pass it on every agent, never inherit:
- `xhigh` only: doing the riskiest work itself (history rewrites, data migrations, deployments), never its review.
- Hard -> `opus` at `high`: hard and cross-cutting builds, debugging, bug fixes and edge cases, speed work, work with many
  tools, drawings and 3D, security.
- `medium`: clear builds with tests (the brief names files, signatures, tests; model as the Build row),
  mechanical edits (renames, doc or data edits: `sonnet`).
- `sonnet` never above `high`: work that needs more goes to `opus`.
- `low`: read-only search and lookups only; never work that writes.
- `max`: only when the user asks, any model.
- Unsure -> the higher.

Review rounds:
- Feature review and final review stay. Feature = the tasks that deliver one
  usable step: a plan's `Feature: <name>: T1, T2, ...` lines (every task in one; plan review checks them); unmarked ->
  the whole plan is one, its final review the feature review. Jobs built from one spec or handover outside a plan = one
  feature: the session landing the last reviews their combined diff. A feature review runs once its last task is done,
  on their whole diff less risky tasks already reviewed; the last feature's review folds into the final review (its
  findings fixed in the final review's one pass). Task
  review only for a risky task (history, data, deployments, security, concurrency and timing), right after it.
  Overrides subagent-driven-development's review after every task. A review reads the record lines (`testing.py status
  --json`), never re-runs; code-shape findings: only FAIL/WARN the job caused.
- Land first, review behind (owner 2026-12-18): tests the testing rule asks before landing and, with a visible use, one
  real run -> land, tell the user it works and its review runs; launch it at once (a risky task's own, else the
  feature's). The job stays open until its findings close; a Critical one: fixed or reverted before other work.
  Review first only for history rewrites, data migrations, keys and secrets, deployments. A review or security look
  before the landing, with no record yet, may ask for one named test.
- `/code-review` labels: Important -> Important (Critical when it loses data or opens a security hole);
  Pre-existing -> a ledger Minor, or a job when outside the change; Nit -> Minor. Cleanups: `/simplify`, never a round.
- Critical/Important from a feature or task review: fixed before the next feature starts (a risky task's: before the
  next task). The fix resumes the builder of the task the finding sits in (several -> the last one's) by SendMessage; a
  fresh fixer only when that builder is gone or failed twice.
- Minor: fixed with the same review's Critical/Important when it found any. A review with only Minors (a re-review's new
  ones too): lines in the plan's ledger, never a round. Every Minor, whenever fixed: what fixed it or a ruling in
  the closing report.
- A fix ends with one recorded run of its targeted tests. The controller reads the report and run record, runs tests only
  when the code changed since. Re-review only as the table says.
- The final review reads the ledger; ONE fix pass closes its findings and every ledger Minor, and ends with its targeted tests, never the main run. No re-review, no second wave.
- A job closes only when `testing.py findings --review <review files> --ledger <ledger>` exits 0: every finding fixed or ruled.
  A review without findings holds the line `Findings: none`: say so in its brief.
- A fix to work landed on the main branch (its job or task closed): trailer `Escape: <stage>` as the commit message's
  last paragraph (spec-review, build, feature-review, task-review, final-review, full-tier, install, use): the earliest stage that
  should have caught it. Monthly count: `testing.py escapes` (testing check mode).

Agent type: builder, feature or task review, re-review -> `lean-worker` (file, search and shell tools only). `general-purpose` when the job needs a skill, MCP, the web or nested agents, or the session started before
the type was installed.

Pi workers, local models, GPU holds: a Build or Other task may run on a Pi worker instead of an agent: sessions skill `pi-workers.md`.

Worktrees: `isolation: "worktree"` only for agents running at once (a passed `Batch:` counts). A tree that is no agent's: `sessions.py worktrees --remove PATH`; the guard refuses `git worktree remove` (it empties what a junction in it leads to).

An agent's brief carries every decision (it has no conversation), a `Job: j<id>` line when on a job (the coordinator
mod adds it; else write it), and bounds its context: files and line ranges it needs, the targeted test
command with its BASE (review before the landing: none); grep first, each range once, at most 150 lines, test output to a file and read its tail;
comments: why or the constraint. It
quotes the decision-hit lines for its topic (`sessions.py go` prints them; else
`knowledge.py find --decisions`): work that redoes or contradicts one -> ask the user first.
More (batches, build folders, worktree cleaning, `Context cap: Nk`, rule-file load, usage watch, extra lines for other agent types, a command-guard review's brief): sessions skill `agent-rules.md`.

Name a model by alias only (`fable`, `opus`, `sonnet`, `haiku`), never a version or dated id, in an agent call, setting,
skill or script: a version stays behind. Settings for every model go top-level, never under `modelSettings.<model>`.
Exceptions, alias keys: session effort = `modelSettings.opus.effortLevel`; top-level `effortLevel` alone ran medium (check: `CLAUDE_EFFORT`); `modelSettings.<alias>.autoCompactWindow` (compacting rule).

Also:
- An agent inherits its session's compacting window, can only lower it.
- A spec or plan written -> its independent review, unasked (table above). Spot-check each finding (model output, not
  evidence), fold it in (how each was settled -> the review file, one pointer line in the spec; a spec's revision note
  keeps only its latest line), then the user reviews it: what it found and changed in plain words, file linked; build
  on their yes. Other asks: real decisions only (design, taste). A project whose guide has `Decisions: autonomous
  project`: its lead and coordinator answer design choices, taste calls and spec/plan approval; the user keeps the
  owner-only list.


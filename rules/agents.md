# Agents: the model and effort for each one

Sessions run the newest Opus (`opus`: 1M context by default; `opus[1m]` hides the VS Code panel's effort control, 2.1.314) at high effort (the user, 2026-10-30: xhigh -> high, one step at a time; measured a week from then). Pick an agent's model by what its work steers:
the documents that drive the work (spec, plan) get the strongest model; the narrower the job, the cheaper the
model may be. Efficient, never at accuracy's cost (the user, 2026-10-17).

| Agent | Model | Effort to pass |
|---|---|---|
| Review of a spec or plan (brainstorming, writing-plans); final whole-branch review | `opus` | `xhigh` |
| The same, for the most demanding work: irreversible or hard to see (history, data, deployments, security, network prediction) | `fable`; `opus` when Fable refuses or is unavailable (say it fell back) | `xhigh` |
| Review of one task's implementation | `sonnet` for a small or bounded task; `opus` for a large or risky one | by task, below |
| Re-review of a fix: only when it changed a design or interface, is in a risky area, or its report says partly | `sonnet` | `high` |
| Build | by task, no fixed model: small or simple -> Opus, in the session (or an `opus` agent when the session's context is long); bounded and fully specified -> `sonnet` or `opus`; complex, cross-cutting or underspecified -> `opus` | by task, below |
| Other work | `sonnet` or `opus`, by task as above | by task, below |

Effort by task, as the model is (the user, 2026-10-18); pass it on every agent, never leave it to inherit:
- Hard -> `opus` at `xhigh`: complex, cross-cutting or underspecified work; risky areas (network prediction,
  security, data, history, deployments); debugging; review of a large or risky task. Never Sonnet at `max`: week
  to 2026-10-24 its median build cost 2996k input-equivalent tokens vs Opus `xhigh` 1395k (the user's choice,
  2026-10-24; CIDE `docs/2026-10-24-capture-and-agent-cost.md`).
- Bounded -> `high`: fully specified (the brief names files, signatures, tests); a long job where context, not
  reasoning, is the limit.
- Mechanical -> `medium`, `sonnet` by default: little thinking, low stakes (renames, doc or data edits,
  searches) (the user, 2026-10-31). A well-specified build stays `high`.
- Unsure -> the higher: quality first. Why it matters: an agent keeps its thinking in its context all run (j296,
  2026-10-18: ~125k of a builder's ~200k before its first edit, at `xhigh`), so `high` does more before its cap
  and re-reads less each step.

Review rounds (the user, 2026-10-27; CIDE `docs/2026-10-27-review-loop-cost/`: in one project fixers took 13.4% of all usage,
each ~0.9 of a build; 69/71 re-reviews found every fix done, but their new Minors started more rounds):
- Task review and final review stay: both find defects that passing tests miss; a review reads the record lines
  (`testing.py status --json`), never re-runs.
- Critical/Important from a task review: fixed before the next task. The fix resumes the builder (SendMessage); a
  fresh fixer only when the builder is gone or has failed at it twice.
- Minor: fixed with the same review's Critical/Important when it found any (the fixer runs anyway). A review that
  found only Minors (a re-review's new ones too): ledger lines, never a round of their own.
- A fix proves itself: its test fails first, then passes, and the targeted tests for its change are green; the
  controller reads the report and the run record and runs tests only when the code changed since. Re-review only as
  the table says; its new Minors go to the ledger.
- The final review reads the ledger; ONE fix pass closes its findings and every ledger Minor; it ends with the full
  tier (a key gate). No re-review, no second wave. The ledger is empty at the end.

Agent type: a builder, a task review or a re-review runs as `lean-worker` (CIDE `agents/`: file, search and shell
tools only; first call 44.5k vs `general-purpose` 64.6k, 2026-10-24, CIDE `docs/2026-10-24-lean-agent-spike.md`).
`general-purpose` when the job needs a skill, MCP (Unreal, Blender), the web or nested agents, or when the session
started before the type was installed (types load at session start).

Worktrees (the user, 2026-10-28, CIDE #22: in a Rust project 22 agent worktrees, each with its own Rust `target/`, held 114
GiB of a 196 GiB project; the harness removes only an unchanged one, and nothing else did):
- Sequential builders run in the main tree: no `isolation`. `isolation: "worktree"` only for agents running at once.
- Parallel builds of a compiled project share one build folder (Rust: one `CARGO_TARGET_DIR` in every brief), else
  say the disk each worktree's build takes before starting.
- An agent in a worktree commits before it reports: uncommitted work never reaches the main branch and keeps its
  worktree until someone looks.
- Once an agent's work is on the main branch and its task is closed (no fix will resume it), the controller runs
  `sessions.py worktrees --clean agent-<id>` (/sessions skill's script): removes that worktree and its branch when it
  is on its own branch, its tree is clean and every commit it held (amends aside) is on the main branch. A bare
  `--clean` removes only those idle a day (a resumed builder works on in its worktree after its first commits merge).
  It reports the rest (unmerged, uncommitted, locked, commits reset away or detached, squash-merged, merge commits),
  never deletes them. The guard mod says after an Agent call when agent worktrees have nothing unmerged, are
  removable, kept a day, or too many.

An agent's brief carries every decision (it has no conversation) and bounds its context: name the files and line
ranges it needs and the targeted test command with its BASE; grep first, read each range once, at most 150 lines, test
output to a file and read its tail. The guard mod caps context mechanically (default: its `agentContextCap` option):
at 80% the agent hears its context, at the cap its tool calls are refused and it reports. A brief needing another cap
says `Context cap: Nk` on a line; so can a resume. Every file an agent reads loads the project rule files whose
`paths:` match it, whole, and again after each compaction; no agent setting skips them. So never "explore the plugin";
size a job to finish before its agent compacts, else split it. A project keeps that load small (`knowledge.py check`,
`budget:` lines). Watch a long-running agent's usage and stop it early. On a usage-limit stop, resume the same agent
(SendMessage), not a new one.

Name a model by its alias only (`fable`, `opus`, `sonnet`, `haiku`), never a version or a dated id,
in an agent call, a setting, a skill or a script: an alias runs the newest of its family (2026-10-17:
`fable` ran Fable 5.1), a version stays behind when a new one comes out. Settings that hold for
every model go top-level (`autoCompactWindow`), never under `modelSettings.<model>`. Exception: session effort =
`modelSettings.opus.effortLevel`, alias key; top-level `effortLevel` alone ran medium (probed 2026-10-31, `CLAUDE_EFFORT`).

Never pass a level below `medium`. `haiku` (Haiku 4.5 on 2026-10-11) takes no effort setting, so
prefer Sonnet for cheap work.


---
name: catch-up
description: Use when the user says 'catch up' or 'catch me up' about a job or this chat's work.
---

# catch-up: is this job still worth doing, and if so where it stands

Answer readable in 15 seconds. Stale work goes in one step; borderline work stays.

Script: `python "$HOME/.claude/skills/sessions/sessions.py"` (`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3` where `python` is absent). Below, `sessions.py` = that.

0. Which job: the one the user named (`j<id>`). None named: this chat's current job, `sessions.py job`. No current job: `sessions.py jobs`, list them, ask which; stop.
1. `sessions.py catch-up j<id>`: the job's evidence and a lean (`done?`, `drop?`, `continue`). The lean is a hint, never a verdict. A closed job prints its close only: say so, one line, stop.
2. Read more only when short and named: the plan's ledger or a review file the evidence names; this chat's handoff note only when the job is this chat's own.
3. Judge.
   - DROP only on clear evidence: its work landed elsewhere (a related job closed done covers it), a newer decision replaced it (not cited by the job), or the request is gone.
   - `done?` (own commits landed, plan complete, nothing ahead on a branch): say so; offer `sessions.py job j<id> done`.
   - Anything borderline: CONTINUE.
4. DROP:
   - The job is this chat's (`yours`): `sessions.py catch-up j<id> --drop --why "<one line of evidence>"`. Answer: why, then the receipt (removed, kept with verdicts, also closed).
   - Kept trees: `sessions.py worktrees` lists them; `sessions.py worktrees --clean NAME` is the user's route. The drop judges only branches landed by rebase or cherry-pick; fast-forwarded ones: `sessions.py worktrees`.
   - A Codex chat only reads: `catch-up j<id>` and `jobs --all` work (no job named: list those, ask which); `job`, bare `jobs` and the drop are refused. Tell the user to drop it from a Claude Code chat.
   - Another's job: name its owner; no drop. The coordinator may flag it: `sessions.py job j<id> --to-triage --why "<line>"`.
   - Exit 1: git failed, job still open: show the blocker line, stop.
5. CONTINUE:
   - Conflicting files on its branch, or other jobs' commits on its paths since: one line on whether its design still fits; if not, the smallest rework.
   - Then four parts, plain words, no commit logs:
     1. What this is: one sentence, and why it still matters.
     2. Where it is: stage, plan progress, branch, landed or not, review state.
     3. What is left: 1-3 bullets.
     4. Next step: one action or decision, recommendation first.
6. `sessions.py` refuses this tool (a Pi or Antigravity chat): tell the user to ask a Claude Code or Codex chat "catch up j<id>".

Never: rebase (that is `sessions.py land`), merge, open a PR, close another's job, stop processes, delete worktrees by hand.

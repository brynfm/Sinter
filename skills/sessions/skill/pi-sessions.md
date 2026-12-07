# Pi sessions: interactive Pi (TUI, Zed via pi-acp) as board rows

Pi workers (`pi run ...`) are another thing: never load the extension (`-ne`).
Row = outside row like an Antigravity chat (`ag`): one implementation, `sessions_outside.py`, harness-parameterised.

## Who runs what
- Pi session verbs: `sessions.py pi session <verb>` only. Caller found by Pi env + process ancestry, not by a Claude id.
- Pi caller may run only `pi session <verb>` and bare `external` (the names list); every other verb refused. A Claude session never runs `pi session <verb>` for a Pi row.
- `pi status` = workers' runs list, not session status.
- Prefix `<prefix>` for a Pi session: source `pi-command.json` beside `sessions.py` (`sinter.py install` writes it); the extension's `session-command.json` = its copy. The join briefing prints it.

## Add a role (coordinator, on the user's word)
- `external add pi:<role>` -> role on the externals list. Row name = `pi:<role>`. Role shaped like a worker run id (`j<digits>-<digits>`) refused.
- Needs Sinter's extension installed first: `sinter.py install` copies it when the Pi agent dir exists; `python sessions.py pi install-session [--plan] [--uninstall]` does the same by hand. Pi agent dir = one per OS user; last install wins the command prefix; uninstall from any account removes it.
- Uninstall removes `index.ts` first; it cannot (a running Pi holds it) -> removes nothing, says close every Pi, exits non-zero (`sinter.py install`: Check: FAIL; `sinter.py uninstall --apply` runs the Pi side first and stops, Claude side and install record kept).
- Installed set: source list in `sessions_pi_session_install.py`. Source of truth for shared code: `outside_hook_core.py`; copy equality is tested.
- `join` refuses until the row's state has `extensionSeenAt` (set by the hook only). No extension = no joined row.

## Pi session verbs (`pi session ...`)
- `join --role R`: takes the name, makes the row's tree `.claude/worktrees/pi-<role>` on branch `pi/<role>` from main (size and free-disk checks as worktree-create), prints the briefing. Takes the name over from an ended row (successor mark from the old runtime's shutdown: new, fork, resume); else BOUND. Takeover carries open jobs, grant, starts, current job, plan items, status line.
- `leave`: name back; refused while the row owns open jobs.
- `status --doing T [--stuck T --on user|blocked|<session>]`: the board line. `--stuck ... --on user` = a question only the user can answer; stuck is the Pi row's way to the coordinator.
- `inbox [--peek]`: messages (outbox) and cleared jobs. Never wakes anything by itself.
- `go --entry j<id>`: same decision function as every session (`sessions_go.go_decision`): go or stop. Do work only on go.
- `done j<id> [--note-file F]`: closes a job it started; the note goes to the sender through the coordinator's clear. Note holding a private name -> refused (same check as `send --to external`).
- `send --to <name> --text-file F`: files an outside job; waits for the coordinator's clear. Target: a running or parked Claude session or a bound Pi/AG row, by name. The coordinator as target is refused: use `status --stuck`.
- All text: sanitised, line and text caps, shown as "(outside, unverified)". `status` and `send` text: no private-name check yet.

## Claude -> Pi
- `queue pi:R --job ...`: row backlog; waits for go; wakes nobody.
- `send --to external:pi:R`: outbox; the Pi row reads it with `pi session inbox`.
- `grant pi:R --count N` (0 takes it back), places, day total: as an Antigravity row. Coordinator pacing code is shared; coordinator sends/nudges/closes no `pi-` id.
- Closing a Pi row's entry: `backlog done j<id> --note-file F`. Note required when the entry is `from pi:<role>`; it goes to that row's outbox + wake. Other entries ignore the option. Refused names -> fixed text only.

## Wake
- Wake file `<pi state>/sessions/<row id>.wake` (empty), written after the DB commit, only on: a grant with clearance left on an open, unpaused day (paused: grant refused); a message to the row (outbox post, reverse-path note); the coordinator's clear of an outside job filed for the row. Never on a bare queue. Deleted on leave, release, takeover.
- Daily cap per row: `PI_WAKES_PER_DAY` in `sessions_wake_file.py`. Over cap -> no file; the next turn still shows the lines.
- Failed wake write never fails the verb. Grant line says "starts at once if idle, else at its next turn" or "its Pi session is not running: it sees it when it next runs" (also when it ended cleanly since last seen).
- Extension watches the folder (`fs.watch`), consumes the file, sends one follow-up turn "run ... pi session inbox". Network or `\\wsl$` paths do not fire. No UI -> next turn, no trigger.

## Extension and hook (what a Pi session gets)
- Files `<Pi agent dir>/extensions/sinter-session/`: `index.ts`, `pi_session_hook.py` (read-only DB, budget < 1 s, any error = nothing injected), `outside_hook_core.py`, `outside_hook_cost.py` (cost parser), `session-command.json`.
- Events: start, turn (busy; briefing once per name; "N new", "work cleared" lines), heartbeat, idle (busy off, cost), end (successor mark). Lines come once per notify key.
- Cost: shown only (board `costToday`, `pi models` "Pi sessions this month"). Never in worker caps or `provider_spend`.

## The tree and the fence (owner decision)
- Pi write/edit allowed only in the row's own tree and `<OS temp>/sinter-pi/<row id>/` (folder name: `SCRATCH_FOLDER` in `outside_hook_core.py`). Main tree target = blocked ("write in <tree path>").
- Denied everywhere: Claude config dir, Pi agent dir, `<pi state>`. Inside the tree: `PI_PROTECTED` in `outside_hook_core.py` (any depth, case-insensitive on Windows). Judged on the resolved path (symlinks, junctions followed).
- Hook cannot run (Python moved, config missing, timeout) -> every Pi write/edit blocked; the reason says run `sinter.py install --apply`; a notice shows at session start.
- Hook file removed under a running Pi (uninstall, sessions skill dropped) -> write/edit blocked "Sinter session hook missing": restart Pi; still so -> install again.
- NOT checked, v1: bash/powershell commands (can write anywhere on disk), other extensions' and MCP tools, Pi subagent children. Landing gate sees the repo only. Briefing says: keep commands inside the tree, each starts with a `cd` into it.

## Landing a Pi session's work
- The Pi session commits only in its tree, then `done j<id> --note-file F` naming branch and full commit id (`git rev-parse HEAD`).
- Coordinator names a Claude session to run `sessions.py land --branch pi/<role> --commit <full sha> [--protected-ok]` from the main tree (a linked worktree is refused; never a Pi caller). Only `pi/<role>` of a role on the externals list; only a commit on that branch. Refused while a batch is open (`land --status`): wait for its close.
- It lands in a temporary worktree (room check first: `MAX_TREE_MB`, `MIN_FREE_GB` in `sessions_pi_clone.py`; LFS files fetched; rebase onto main, targeted tests, `merge --ff-only`, landing lock), never rewrites the Pi branch or its live tree. Same sha twice = refused as landed.
- Protected paths refused unless `--protected-ok`, only after reading the diff and the owner's yes: `PROTECTED_BRANCH` in `sessions_pi_land.py` (worker `pi land RUN` refuses the same set: ruling j380-7), rules in `sessions_pi_land.protected_paths` (dot folders `.claude/` `.pi/` `.agents/` `.gemini/` at any depth, any part starting `.git`, any 8.3 alias part such as `CLAUDE~1`, the test map). Commit messages scanned for private names.
- Role left the externals list -> `worktrees` lists its `pi-<role>` tree `left`; `worktrees --clean pi-<role>` removes tree and `pi/<role>` branch only when clean and landed (tip on main, or in the land record), else keeps it and says why; bare `--clean` never touches them. Ignored files as agent trees': named in the verdict; non-build ones keep it in a listing; the named clean lists them, then deletes them with it.
- Pushing follows the project's rule. The Pi session rebases its own tree onto main when it next starts work.

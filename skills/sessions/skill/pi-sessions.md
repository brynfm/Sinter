# Pi sessions: interactive Pi (TUI, Zed via pi-acp) as board rows

Spec: docs/2026-12-06-pi-sessions-spec.md (private repo). Pi workers (`pi run ...`) are another thing: never load the extension (`-ne`).
Row = outside row like an Antigravity chat (`ag`): one implementation, `sessions_outside.py`, harness-parameterised.

## Who runs what
- Pi session verbs: `sessions.py pi session <verb>` only. Caller found by Pi env + process ancestry, not by a Claude id.
- Pi caller refused: `pi run|verdict|land|models` (and `land`). A Claude session never runs `pi session <verb>` for a Pi row.
- `pi status` = workers' runs list, not session status.
- Prefix `<prefix>` for a Pi session = its command file `session-command.json` (extension dir); the join briefing prints it.

## Add a role (coordinator, on the user's word)
- `external add pi:<role>` -> role on the externals list. Row name = `pi:<role>`.
- Needs Sinter's extension installed first: `sinter.py install` copies it when the Pi agent dir exists; `python sessions.py pi install-session [--plan] [--uninstall]` does the same by hand. Pi agent dir = one per OS user; last install wins the command prefix; uninstall from any account removes it.
- Installed set: source list in `sessions_pi_session_install.py`. Source of truth for shared code: `outside_hook_core.py`; copy equality is tested.
- `join` refuses until the row's state has `extensionSeenAt` (set by the hook only). No extension = no joined row.

## Pi session verbs (`pi session ...`)
- `join --role R`: takes the name, makes the row's tree `.claude/worktrees/pi-<role>` on branch `pi/<role>` from main (size and free-disk checks as worktree-create), prints the briefing. Takes the name over from an ended row (successor mark from the old runtime's shutdown: new, fork, resume); else BOUND. Takeover carries open jobs, grant, starts, current job, plan items.
- `leave`: name back; refused while the row owns open jobs.
- `status --doing T [--stuck T --on user|blocked|<session>]`: the board line. `--stuck ... --on user` = a question only the user can answer; stuck is the Pi row's way to the coordinator.
- `inbox [--peek]`: messages (j58 outbox) and cleared jobs. Never wakes anything by itself.
- `go --entry j<id>`: same decision function as every session (`sessions_go.go_decision`): go or stop. Do work only on go.
- `done j<id> [--note-file F]`: closes a job it started; the note goes to the sender through the coordinator's clear.
- `send --to <target> --text-file F`: files a j58 external job; waits for the coordinator's clear. Target: Claude session or bound Pi/AG row by id. The coordinator as target is refused: use `status --stuck`.
- All text: sanitised, line and text caps, shown as "(outside, unverified)". Private-name refusal as `send --to external`.

## Claude -> Pi
- `queue pi:R --job ...`: row backlog; waits for go; wakes nobody.
- `send --to external:pi:R`: j58 outbox; the Pi row reads it with `pi session inbox`.
- `grant pi:R [--count 0]`, places, take back, day total: as an Antigravity row. Coordinator pacing code is shared (spec D7); coordinator sends/nudges/closes no `pi-` id.
- Closing a Pi row's entry: `backlog done j<id> --note-file F`. Note required when the entry is `from pi:<role>`; it goes to that row's outbox + wake. Other entries ignore the option. Refused names -> fixed text only.

## Wake
- Wake file `<pi state>/sessions/<row id>.wake` (empty), written after the DB commit, only on: a grant with clearance left on an open day; a message to the row (outbox post, reverse-path note). Never on a bare queue.
- Daily cap per row: `PI_WAKES_PER_DAY` in `sessions_wake_file.py`. Over cap -> no file; the next turn still shows the lines.
- Failed wake write never fails the verb. Grant line says "starts at once if idle, else at its next turn" or "its Pi session is not running: it sees it when it next runs".
- Extension watches the folder (`fs.watch`), consumes the file, sends one follow-up turn "run ... pi session inbox". Network or `\\wsl$` paths do not fire. No UI -> next turn, no trigger.

## Extension and hook (what a Pi session gets)
- Files `<Pi agent dir>/extensions/sinter-session/`: `index.ts`, `pi_session_hook.py` (read-only DB, budget < 1 s, any error = nothing injected), `outside_hook_core.py`, `outside_hook_cost.py` (cost parser), `session-command.json`.
- Events: start, turn (busy; briefing once per name; "N new", "work cleared" lines), heartbeat, idle (busy off, cost), end (successor mark). Lines come once per notify key.
- Cost: shown only (board `costToday`, `pi models` "Pi sessions this month"). Never in worker caps or `provider_spend`.

## The tree and the fence (spec D6, owner decision Q4)
- Pi write/edit allowed only in the row's own tree and `<OS temp>/sinter-pi/<row id>/` (folder name: `SCRATCH_FOLDER` in `outside_hook_core.py`). Main tree target = blocked ("write in <tree path>").
- Denied everywhere: Claude config dir, Pi agent dir, `<pi state>`. Inside the tree: `PI_PROTECTED` in `outside_hook_core.py` (any depth, case-insensitive on Windows). Judged on the resolved path (symlinks, junctions followed). Hook failure -> blocked.
- NOT checked, v1: bash/powershell commands (can write anywhere on disk), other extensions' and MCP tools, Pi subagent children. Landing gate sees the repo only. Briefing says: keep commands inside the tree, each starts with a `cd` into it.
- Source: docs/knowledge/decisions/2026-12-06-pi-sessions-v1-file-edits-fenced-to-own-tree-commands.md.

## Landing a Pi session's work
- The Pi session commits only in its tree, then `done j<id> --note-file F` naming branch and commit.
- Coordinator names a Claude session to run `sessions.py land --branch pi/<role> --commit <sha> [--protected-ok]` (never a Pi caller). Only `pi/<role>` of a role on the externals list; only a commit on that branch.
- It lands in a temporary worktree (rebase onto main, targeted tests, `merge --ff-only`, landing lock), never rewrites the Pi branch or its live tree. Same sha twice = refused as landed.
- Protected paths (`PROTECTED_BRANCH` in `sessions_land_branch.py`) refused unless `--protected-ok`, only after reading the diff and the owner's yes. Commit messages scanned for private names.
- Only dev pushes. The Pi session rebases its own tree onto main when it next starts work.

## Privacy hook points (j248 S1 = j325)
- Pi rows' free-text verbs (`status`, `stuck`, `done --note-file`, `send`) are senders for j248's check once S1 lands. Before: no marks, nothing checked.

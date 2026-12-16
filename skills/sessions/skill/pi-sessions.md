# Pi sessions: interactive Pi (TUI, Zed via pi-acp) as board rows

Pi workers (`pi run ...`) are another thing: never load the extension (`-ne`).
Row = outside row like an Antigravity chat (`ag`): one implementation, `sessions_outside.py`, harness-parameterised.

## Who runs what
- Pi session verbs: `sessions.py pi session <verb>` only. Caller found by Pi env + process ancestry, not by a Claude id.
- Pi caller may run only `pi session <verb>` and bare `external` (the names list); every other verb refused. A Claude session never runs `pi session <verb>` for a Pi row.
- `pi status` = workers' runs list, not session status.
- Prefix `<prefix>` for a Pi session: source `pi-command.json` beside `sessions.py` (`sinter.py install` writes it); the extension's `session-command.json` = its copy. The join briefing prints it.

## Add a role (the user's /sinter-join in a Pi terminal; else the coordinator, on the user's word)
- `/sinter-join <role>` for an unlisted role in the Pi terminal adds it (section below). Zed/RPC: the coordinator adds it.
- `external add pi:<role>` -> role on the externals list. Row name = `pi:<role>`. Role shaped like a worker run id (`j<digits>-<digits>`) refused.
- Needs Sinter's extension installed first: `sinter.py install` copies it when the Pi agent dir exists; `python sessions.py pi install-session [--plan] [--uninstall]` does the same by hand. Pi agent dir = one per OS user; last install wins the command prefix; uninstall from any account removes it.
- Uninstall removes `index.ts` first; it cannot (a running Pi holds it) -> removes nothing, says close every Pi, exits non-zero (`sinter.py install`: Check: FAIL; `sinter.py uninstall --apply` runs the Pi side first and stops, Claude side and install record kept).
- Installed set: source list in `sessions_pi_session_install.py`. Source of truth for shared code: `outside_hook_core.py`; copy equality is tested.
- `join` refuses until the row's state has `extensionSeenAt` (set by the hook only). No extension = no joined row.

## /sinter-join (the person types it)
- Order: send Pi one message (Pi writes the session file then), then type `/sinter-join <role>`. Before the file exists `join` refuses with `PI_FIRST_MESSAGE` (`sessions_pi_caller`).
- Typed input in the TUI, or RPC `prompt` (Zed via pi-acp). Print mode (`pi -p`, no UI) refused: the handler returns before any spawn. No tool is registered for it. Residual: RPC mode reports a UI too, and a model's bash can start `pi --mode rpc` and send the command on stdin, so the `hasUI` check is no boundary: nothing may rely on it (the model can run the join verb by bash anyway).
- Runs `<python> -B <sessions> pi session join --role <role>` (no `-I`, no shell) with `PI_CODING_AGENT`, `PI_SESSION_ID`, `PI_SESSION_FILE`, cwd = Pi's. `<sessions>` = config key `sessions` of `session-command.json` (absolute path to `sessions.py`, written by install); null (old config) -> notice, nothing runs. Exit `JOIN_NOT_LISTED_EXIT` (`sessions_pi_session.py`): role not on the externals list, `--add` absent; stdout carries a fixed `project: <name>` line for the confirm.
- Notice `Joining pi:<role>...` before the spawn. Exit 0: the briefing arrives as one message for the next turn, notice `Joined pi:<role>`. Else an error notice: first stderr line (a traceback or `usage:` text: its last line), else stdout's first. Timeout `JOIN_TIMEOUT_MS` (`board.ts`) = `TREE_GIT_SECONDS` + 30 s: the process tree is killed (Windows `taskkill /T`), notice says it timed out.
- One-step add (role not listed): only when `ctx.mode` is `tui`, stdin and stdout are TTYs, and the last hook reply gave a row id and wake path. Else the not-listed refusal shows plus "Adding a role needs the Pi terminal; in Zed/RPC the coordinator adds it." Exit 4 only when an add could pass on the read: role run-shaped (`PI_RUN_SHAPED`), list at `NAMES_MAX`, or the row holding another name -> Python's own refusal, exit 2, no question; the extension's shape check stays as a backstop.
  - Extension asks `ctx.ui.select` (title "Add pi:<role> to <project folder name>'s board and join it?", options `No`, `Yes, add pi:<role>`; `blockedKind: "permission"`). Never `ctx.ui.confirm`: Pi preselects its Yes, so a stray Enter would add; select preselects the first, `No`. Only the exact yes option proceeds; anything else: "Not joined.", nothing written. Yes: writes `<pi state>/join-intents/<row id>.json` (`role`, `nonceSha256`, `createdAt`; atomic) with a fresh 32-byte hex nonce, re-runs the join spawn with `--add`, nonce on the child's stdin only (never argv or env).
  - `--add` without a valid intent refused: "This add needs /sinter-join typed in the Pi terminal." Python reads, checks and deletes the intent once the add path starts (an earlier refusal leaves it to expire): role, nonce hash, age <= `JOIN_INTENT_TTL_S` (`sessions_pi_join_intent.py`); one use. Hand-run `--add` with a terminal stdin refused at once.
  - Add and join are one transaction: join fails after staging -> name not left, no notice; no coordinator -> add refused. Success queues for the coordinator `ADD_NOTICE` (`sessions_pi_session.py`; its undo: `external release`, then `external remove`): the add shows as a notice, not a silent list change.
  - Residual: a model that drives a terminal or forges Sinter's files or database can still add a role; /sinter-join adds show as a coordinator notice, a direct database write only as a new name in `sessions.py external`; `external release` (when bound), then `external remove`, undoes either.

## Pick up one role after a restart

Choosing Pi in a template sets a preference for the first conversation. Verify `SINTER-START.md` with the installed project checker before the survey. A Pi board role needs an existing project agreement and Coordinator. Naming a role `pi:coordinator` gives it no Coordinator powers.

For example, to return to `pi:tests`, open the project with Sinter's Pi extension enabled. Workspace Resume opens `pi --resume`. Check the folder in the picker. Using `/resume` inside Pi can also switch to a different chat.

- **Same chat, still bound.** Close duplicate instances. If you need the tree and command prefix again, type `/sinter-join tests` in that chat to refresh the briefing.
- **Different chat.** Stop work in the old chat first. A fresh chat needs one message before joining. Type `/sinter-join tests` for the existing role. If asked to add it unexpectedly, cancel and check the project. If another chat still holds it, stop and check with the Coordinator. A successful takeover carries open jobs and the grant with its starts already charged. It leaves earlier conversation text behind.

At the next turn, have the main Pi chat run `<prefix> pi session inbox` first. Match the job by ID, even when titles match. For job 7, run `<prefix> pi session go --entry j7` from a fresh Pi shell tool call. Wait for Go before working in the role's tree. Even a job shown as cleared can stop at the model or spending check.

## Pi session verbs (`pi session ...`)
- `join --role R`: takes the name, makes the row's tree `.claude/worktrees/pi-<role>` on branch `pi/<role>` from main (size and free-disk checks as worktree-create), prints the briefing. Takes the name over from an ended row (successor mark from the old runtime's shutdown: new, fork, resume); else BOUND. A crashed or closed Pi frees its role for the next join: every Pi process the row listed has ended (one running or unchecked, or none listed: BOUND). Takeover carries open jobs, grant, starts, current job, plan items, status line.
- `leave`: name back; refused while the row owns open jobs.
- `status --doing T [--stuck T --on user|blocked|<session>]`: the board line. `--stuck ... --on user` = a question only the user can answer; stuck is the Pi row's way to the coordinator.
- `inbox [--peek]`: unread messages and the role's open jobs, including waiting jobs. `--peek` leaves messages unread. Never wakes anything by itself.
- `go --entry j<id>`: same decision function as every session (`sessions_go.go_decision`): go or stop. Do work only on go.
- Start a new job from a fresh Pi shell tool call. The extension checks the model selected for that shell, even before its first reply appears in the transcript. A switch, a restart, a closed or unverifiable Pi process, two instances of one chat or an observation over 60 seconds old can stop a new start. Close duplicate instances, restart with the current extension if needed and retry `go` in a new tool call. You can still check status and finish work already started.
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
- Files `<Pi agent dir>/extensions/sinter-session/`: `index.ts`, `joins.ts` and `guard/` (command check), `config.ts` (`session-command.json`, the pid and version env), `board.ts` (`/sinter-join`, lease calls, compact event), `pi_session_hook.py` (read-only DB, budget < 1 s, any error = nothing injected), `outside_hook_core.py`, `outside_hook_paths.py` (path resolver, write fence), `outside_hook_cost.py` (cost parser), `outside_hook_process.py` (process identity), `session-command.json`.
- Events: start, turn (busy; briefing once per name; "N new", "work cleared" lines), heartbeat, idle (busy off, cost), end (successor mark), compact. Lines come once per notify key.
- Key spend lines (read from `SPEND_LEVEL_FILE` (`outside_hook_core.py`) in the pi state folder; a file of an earlier month: its caps, workers 0): warn at `WARN_AT` of the provider's cap, shown once at a run start; wind-down at `WIND_DOWN_AT` and when spent, on each run start, after compaction, and once during a run at the next heartbeat. Local providers get none.
- Compact: every compaction of a bound session re-briefs it (no notify key): "Sinter: context was compacted. You are <name> on this project's board", its tree and branch, inbox first, rebase after a landing (`COMPACT_BRIEF`, `pi_session_hook.py`).
- Start, unbound, on a board with a coordinator and free roles: "Sinter: this Pi session is not on the board. Free roles: <roles>." and how to join (`UNBOUND_HINT`; at most `HINT_ROLES_MOST` named), once per set of roles.
- Start, Pi's version outside the tested range (`PI_TESTED_FROM` to below `PI_TESTED_BELOW`, `outside_hook_core.py`), missing or unreadable: "Sinter: Pi <version> is outside the tested <from> to below <below>: board lines, wake and the write fence may not work; tell the user." (`VERSION_NOTICE`), once per version, bound or not; only a version-shaped text is repeated.
- Local model lease: the extension runs `pi session lease` at start (before Pi's first message too: the project is then the session's cwd), on a model switch and each turn while the provider is local or starting, so its server stays up while the session uses it (a crash or restart is re-leased next turn). Its line (starting, not up) shows once per key, only for the provider in use: a late answer after a switch shows nothing. Texts in `sessions_pi_lease.py`: bare `pi local stop` keeps a leased server, "Local model <name> kept: Pi session <row> uses it (name it to stop anyway)." (a session's bare stop: "(only the user's terminal stops it)" instead); naming it from your terminal stops it, "Cut off: Pi session <row> used local model <name> (start it again: pi local start <name>)."; a session naming it is refused.

## Session billing

- The extension runs `pi session billing --provider P` asynchronously at session start and on model changes. For `openai` and `openai-codex` it also checks at run start and settlement, on switching away and at turn end if at least 60 seconds have passed since the last check. Idle sessions do not poll.
- A matching ChatGPT plan login before the request and after the entry confirms plan use when the intervening checks agree. An API key in the environment takes precedence. Unknown or conflicting billing counts as key use. With a Claude subscription login, the session receives a policy notice and its priced use counts toward `anthropic` dollars. Pi workers refuse that login.
- The hook records plan tokens in `cost.planByProvider` by UTC hour, even when the price is zero. `sessions.py pi models` and the board show estimates for 5 hours and 7 days, cache reads separately and a count of worker runs. Key charges count toward the monthly cap alongside key workers. At wind-down, `go` stops new key jobs.
- While a closing check is missing, the hook sets the entry aside. If it remains unresolved after `HOLD_MIN_S` (60 seconds), the next accounting pass books it as key use. A clean shutdown makes a bounded final pass. If the session ends abruptly and never restarts, its last held entries can remain unbooked.
- A recorded plan limit gives one notice per mark and stops new plan jobs for that provider. The notice gives the reset time if known. For a mark without a reset time, only the user runs `sessions.py pi models plan-clear PROVIDER` in their terminal after access returns. See [Pi workers](pi-workers.md#billing-and-limits) for the installed Sinter script on Windows and POSIX.

## The tree and the fence (owner decision)
- Pi write/edit allowed only in the row's own tree and `<OS temp>/sinter-pi/<row id>/` (folder name: `SCRATCH_FOLDER` in `outside_hook_core.py`). Main tree target = blocked ("write in <tree path>").
- Denied everywhere: Claude config dir, Pi agent dir, `<pi state>`. Inside the tree: `PI_PROTECTED` in `outside_hook_paths.py` (any depth, case-insensitive on Windows). Judged on the resolved path (symlinks, junctions followed).
- Hook cannot run (Python moved, config missing, timeout) -> every Pi write/edit blocked; the reason says run `sinter.py install --apply`; a notice shows at session start.
- Hook file removed under a running Pi (uninstall, sessions skill dropped) -> write/edit blocked "Sinter session hook missing": restart Pi; still so -> install again.
- Landing gate sees the repo only. Briefing says: keep unchecked tools' writes inside the tree and scratch folder.

## Command checks (joined, bound Pi with the extension)
- bash, powershell, `!` commands and Pi's `find`/`grep` tools meet the same command rules as Claude sessions (same rule code, copies in the extension folder; refusal text opens with one Sinter line, and G6's `ask --run` advice gets the `pi session status --stuck "<what>" --on user` form). Checked only while the row is bound; no hook spawn per command.
- Turns the board started (wakes): commands run only in the row's tree or scratch folder (`cd` into the tree first; `git -C`, `--git-dir`, `--work-tree` folders too). Pi's shell starts in the main tree each call, so that `cd` must surely take effect: existing folder; bash joins it with `&&`, PowerShell with `;` or `&&`; no pipe, `&` or earlier `||` around it; PowerShell: one path, or `-Path`/`-LiteralPath` and one path, nothing more (`[ * ?` only after `-LiteralPath`); no `cd..`, other cd shortcut or drive word (`D:`), nested PowerShell or `cmd /c` too; a `cd` in a line whose joiners are unreadable (heredoc, `$'...'`, subshell, block) -> refused; a redirection alone after a `cd` counts as a command. A check crash refuses there whatever the streak. A person typing (TUI, Zed) ends the woken turn. The board's own `pi session <verb>` commands are exempt.
- Restart mark: the extension sets `SINTER_PI_MARK` at load; the hook records its hash. A Pi started without the extension (`-ne`) or before install is refused every `pi session` verb (restart Pi) and shows `(no extension: restart Pi)` on the board; its board verbs are refused, so no work reaches it.
- Limits:
  - Not a sandbox: rules read command text; a determined model can get round them.
  - Folder check judges where a command runs, not what it touches: path arguments and redirections reach anywhere (`cd <tree> && rm -rf ../other/x` runs), so do other programs' folder options (`make -C`, `env -C`).
  - MCP and other extensions' tools unchecked. Pi subagent children unchecked (v1). An earlier extension that blocks a call or answers a `!` ends the dispatch before the check.
  - A Pi started with `-ne` runs unchecked until it next acts on the board. A run that joins is unchecked until its next hook reply. A join or leave run by a script (no `pi session join|leave` in the command's own words) keeps the old tree until the next run or wake.
  - Typed turns: after `CRASHES_BEFORE_OPEN` (guard `crash.ts`) different commands crash the check, that tool runs unchecked until one is judged; a `cd` is trusted as written. `find`/`grep` run when the check cannot load or throws.
  - Folder check reads the start folder and the command's own `cd` only; Pi's `shellCommandPrefix` is not read.
  - Folder check reads paths as written: a link or junction inside the tree can lead out of it (`cd <tree>/link && make` runs where it points).
  - macOS: a Pi shell with every Pi key and the mark dropped (`env -i`) passes as the person's terminal (Pi above a caller is found on Windows and Linux only).
  - Parser limits: builtin `cd` forms, cmd's `cd=..` and `cd;..` inside `cmd /c`, aliases, `CDPATH`, `GIT_DIR`/`GIT_WORK_TREE` env, `pwsh -wd`, junctions, `git -c core.worktree` or alias.
  - Hook and state files stay writable from bash.
  - A nested `pi -p` is its own unjoined session.
  - The mark can be replayed or planted: a model that saw it, runs the hook by hand, writes the state file, points `SINTER_PI_STATE` elsewhere or detaches from Pi gets round the restart check.

## Landing a Pi session's work
- The Pi session commits only in its tree, then `done j<id> --note-file F`. `done` records the `pi/<role>` tip as a `committed` fact on the job (full sha, shown cut to 12) unless the tip is on the target branch already or landed; the note need not name it. The full sha for `land --commit`: the page's job facts, else `git rev-parse pi/<role>` in the main tree.
- Coordinator names a Claude session to run `sessions.py land --branch pi/<role> --commit <full sha> [--protected-ok]` from the main tree (a linked worktree is refused; never a Pi caller). Also a worktree session's own branch (`j<N>[-slug]`, `worktree-agent-<id>`; no merge commits; protected paths need `--protected-ok --ok d<N>`, the coordinator's `decided "land-ok <branch> <full sha>"`). Pi: only `pi/<role>` of a role on the externals list; only a commit on that branch. Refused while a batch is open (`land --status`): wait for its close.
- The coordinator pushes main with `sessions.py push-main [--dry-run]` from the main tree: fetch, a fast-forward only, exactly the sha checked. Protected paths (`PROTECTED_PUSH` in `sessions_push_main.py`) are listed and refused (exit 2) until it logs `decided "push-ok <full sha>" --where <file>` and runs `push-main --protected-ok d<N>`. It refuses unless the testing record holds a passed full run on that sha: `testing.py run --full` on main first. `--unproven-tests d<N>` skips that only on the owner's typed yes, logged as `decided "push-ok <full sha> unproven-tests"`.
- It lands in a temporary worktree (room check first: `MAX_TREE_MB`, `MIN_FREE_GB` in `sessions_pi_clone.py`; LFS files fetched; rebase onto main, targeted tests, `merge --ff-only`, landing lock; tests run when `--tests` is on (default for `pi/` branches, else off); the push batch runs the full tier), never rewrites the Pi branch or its live tree. Same sha twice = refused as landed.
- Windows: land sets `core.longpaths` itself; a project folder whose own path passes about 230 characters still cannot land (Windows refuses it as a working folder).
- Protected paths refused unless `--protected-ok`, only after reading the diff and the owner's yes (autonomous project: or the coordinator's recorded OK, where the project's decision allows): `PROTECTED_BRANCH` in `sessions_pi_land.py` (worker `pi land RUN` refuses the same set), rules in `sessions_pi_land.protected_paths` (dot folders `.claude/` `.pi/` `.agents/` `.gemini/` at any depth, any part starting `.git`, any 8.3 alias part such as `CLAUDE~1`, the test map). Commit messages scanned for private names.
- Role left the externals list -> `worktrees` lists its `pi-<role>` tree `left`; `worktrees --clean pi-<role>` removes tree and `pi/<role>` branch only when clean and landed (tip on main, or in the land record), else keeps it and says why; bare `--clean` never touches them. Ignored files as agent trees': named in the verdict; non-build ones keep it in a listing; the named clean lists them, then deletes them with it.
- Pushing follows the project's rule. The Pi session rebases its own tree onto main when it next starts work: `go` prints the rebase line while the tree still holds commits that were landed (a rebased landing put copies on the target).
- Join briefing wording (tree, scratch folder, protected set, command rules, verbs): source `sessions_outside.PI.texts.briefing`; this doc does not copy it.

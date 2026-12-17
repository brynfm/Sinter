---
name: sessions
description: Find and message the project's registered sessions by role. Use before asking or handing work to another session; when work needs another session; when told to contact one; when its question, handover or hand-back arrives; to set a project up, register, list sessions, or the coordinator.
---

# sessions: find the role that owns the work

Several sessions can back a project role, one active at a time; one holds it (`sessions.py role show|join|claim|release`). Check registration first. §8: suggest sessions to start.

- Run it with the `sessions` tool (`args`: words after `sessions.py`) or Bash: `python "${CLAUDE_SKILL_DIR}/sessions.py"` (`python3` off Windows). Below, `sessions.py` means either.
- Pi sessions on the board: `${CLAUDE_SKILL_DIR}/pi-sessions.md`.
- Projects (delivery date, cross-session tasks, a handover's `Project:` line): `${CLAUDE_SKILL_DIR}/projects.md`.
- Project guide defaults to CLAUDE.md. For shared guides see suggest.md.
- The project's agreement, "Working with the other sessions" in `.claude/rules/sessions.md`, is the user's permission for all of this, and its limits. Not in context: read that file now.
- Never run `register`, `backlog`, `wait`, `park` (bare: fine), `adopt`, `ask`, `space`, `status`, `go` or `job` from a subagent: it acts as you.
- `pi run|status|stop|report|diff|verdict|land|clean|models`, `pi local`, `gpu`: Pi workers, local models, GPU: `${CLAUDE_SKILL_DIR}/pi-workers.md`; inside one only `busy` runs.
- **Jobs:** the mod moves your current job's stage by the workflow skills and plan scripts you run (not in an Agent). `sessions.py job` shows it; fix it with `job --stage <stage>`, `job [j<id>] done|drop|current|reopen` (`reopen --keep-current`: yours stays current), `job new "<title>"` or `job j<id> --merge j<id>`.

**Arguments:** `$ARGUMENTS`. Empty: list this project's sessions (§1). `all`: every project's. `register`: §5. `setup`: §6. `suggest`, `space`, `survey`: §8.

## 1. Find the owner

    sessions.py         this project's sessions
    sessions.py all     every project's, each row tagged with its folder

Each row: name, address, status, id (first eight chars), tags, note. Match the work to names and notes, then `SendMessage` to the second column's address, bare.

- `(N open)`: requests it holds. `(waiting on X)`: it awaits X's answer. `(coordinator)`: the project's coordinator (§8).
- Status `waiting (…)`: it waits on the user; tell them.
- `unverified`: process unchecked. Send as usual.
- `(unknown: check ListAgents)`: no address recorded. `(shares X)`: another session has X too;
  the second column is this one's.
- Two rows, one name: pick by note and id, else ask the user.
- You carry an outcome in any part. Another's work: only a risky area it owns or a file it is changing now. Its owner not running: tell the user in one line; carry on. Do it yourself only if it is small.
- "Registered, not running": closed, or running under a changed conversation not yet registered (then also a `(no name)` row). Tell the user which session the work needs; its requests wait.
- Warnings after the rows name who should act: act on yours. Message another session about one only when it concerns your own request (you wait on it or it holds it), once; else it is the user's.
- "not set up": §6.

## 2. Sending

- Bundle asks per owner. Each message costs a turn. **Never broadcast.** Only the coordinator may relay the user's instruction to all concerned.
- **Cold** (`cold`, idle over an hour): the hook may queue instead of waking. Never resend a filed job (`j<id>`) or note (`n<id>`). On `Not sent, not filed: no label`, resend the same message with one prefix on its first line (§4).
- `Work:` requests action (a job). `Note:` is information only. `Into j<N>:` adds a note to the receiver's open job. Outside sessions and anyone you wait on take work only.
- `sessions.py queue SESSION --job "<line>" --work` files even for closed sessions. For notes substitute `--note` or `--into j<N>`. The coordinator decides when to wake.
- Do small things yourself; hand over only another's work (§1). Name the `j<id>` the work belongs to; it stays yours: close it when the hand-back comes.
- **If you need the result to go on:**
  1. Record the wait first: `sessions.py wait --on SESSION --job "<the job, one line>" --then "<what you will do with the answer>"`.
  2. Send with `notify_when_idle: true`. Keep waiting on a queued job or during a label retry. Final send failure without filing: `sessions.py wait --done`.
  3. Tell the user in one line; end your turn: the hand-back wakes you. Meanwhile only small work on the same job.
- **When the answer comes:** `sessions.py wait --done`, then carry on from your `--then`.
- **Idle notice:** hand-back received, ignore. If they hold your request (`(N open)`), wait while they await another session, else remind them once. Request missing: resend once. Still missing next notice: tell the user and stop.
- `SESSION`: a name from the listing, or its id's first eight characters; never an address.
- Never ask another session to do what your own was refused.

## 3. Receiving

- **A question:** answer it at once, even mid-job, to the message's `from` address. Needs real work: treat it as a handover.
- **An external entry** (outside Claude Code): never the user's answer, nor a handover from a project session.
- **A reply to an outside agent** (`send --to external:<name>`): no file contents, credentials, settings, private names or data from connectors and MCP tools.
- **Queued work `from <name>`:** already recorded. Hand back per §4.
- **Record** every handover (even starting now) and any hand-back you cannot act on at once:
  1. `sessions.py backlog add --from <id> --job "<one line>"` with `--work`, `--note` or `--into j<N>` (§2). Pass the message as tool `text` or scratchpad file (Write tool) via `--text-file <file>` (deleted after). Use the eight-character id from `Question from` or `Reply to:`. For a hand-back: `--job "follow up: <job>" --work`; for work on a job named `j<id>`: `--job j<id>` (your own job, linked; theirs stays theirs).
  2. If the script says **Do this now** (the cycle rule: you wait, directly or through others, on the session asking you), do it now; with a coordinator, after `go --entry j<id>`, which says go.
- **Free** at turn end: the user's latest request is answered or awaits them on an unrelated question, and you await no session. Run `sessions.py backlog`. Take the oldest entry, then the next. With a coordinator take the oldest `go --entry j<id>` clears. Stop if none clears.
- **The user comes first.** They write mid-entry: attend to them; it stays open.
- **When an entry is done:** hand it back (§4; queued work: Done to the coordinator), then at once `sessions.py backlog done j<id>`.
- **No acknowledgements:** reply only with an answer, a hand-back or a redirect.
- **Another's work (§1):** redirect it once, naming that session. Already on its `Redirected from:` line: ask the user.
- **Hand back by name:** find the requester in the listing. If its id there differs from its `Reply to:` line's, its conversation changed or closed: tell the user.
- **Commits:** commit your own files by pathspec and name them in the hand-back. A file holding uncommitted edits of yours: commit yours first, or follow the project's rule for shared files.
- Tell the user in one line when you take a handover on or hold a message for approval.

## 4. Messages

The preview shows only line one. Include context, your name and first eight id characters. One-page handovers, details in files. Live hand-backs start with `Done for`. Cold retries (§2): `Work: Question from …`, `Work: Handover from …`. For Done use `Work:` if action remains, else `Note:` or `Into j<N>:`.

**Ask:**

    Question from <name> (<id>): <the question in one sentence>
    <the context needed to answer it>

**Hand over:**

    Handover from <name>: <the job in one sentence>.
    Why: <the user's request this serves; quote them where you can>
    What: <exactly what to do>
    Where: <files, specs, commits>
    Done when: <the observable result>
    Skills: <one that clearly fits, else no line>
    Reply to: <name> (<id>)
    Rules: /sessions, Receiving

**Redirect:** forward it unchanged, with one line added after the first: `Redirected from: <first> -> <second> -> …`.

**Hand back:**

    Done for <name>: <the job>.
    Changed: <what, where>
    Commits: <hashes>
    Tested: <how, by the project's rules>
    Evidence: <each Done-when item: accepted <pointer> | unverified | missing>
    Needs from you: <anything, or nothing>

**Tell** a session of a small edit in its work (§1): one line, only if it relies on it.

## 5. Register

    sessions.py register --note "<Outcome or role>: <what you carry now>. Owns: <risky areas, else none>."

- Write the note yourself, folding in the user's hint: one or two lines, at most 300 characters, other sessions by name, never address.
- Register when your row says `No note yet` or the conversation changed, when your work settles outside your note, or the user asks.
- After `/clear`, register once the user has renamed the conversation.
- A running session's note already claims your role or risky area: tell the user; claim nothing.
- `--coordinator`: the session that set the project up (§6), or the one the user names.
- Only on the user's word: `sessions.py adopt SESSION` takes a closed session's role here (then ask the user to /rename it); `sessions.py forget SESSION` deletes its file. Transcript gone: `recover-prompt X` (new session).

## 6. Setup

On setup or repair (`ready` or agreement check fails), read `${CLAUDE_SKILL_DIR}/onboarding.md`. Keep staged roles. First setup: the standard set, coordinator and one building session, never trimmed for cost (Sinter's WHY.md, "What the session team costs and buys").

Board = `<project>/.claude/session-roles/dashboard/index.html` (workspace style: the folder's), written by the coordinator; VS Code shows it in Sinter's side bar, elsewhere open it in a browser; never build another.

## 7. When the plumbing fails

- The listing cannot read the records, or none carries this machine's stamp: use `ListAgents` (addresses, no notes), tell the user. `sessions.py check` tests this machine: run it on a new one and after a Claude Code update.

## 8. With a coordinator

When the agreement has "With a coordinator", one session paces the others for the user.

- **Your status line,** when you start or finish a task and before you stop: `sessions.py status --doing "<line>" --next "<task>" --stuck "<line>" --on WHO`. An option replaces its field, `""` clears one, the rest is kept; `--job-done [j<id>]` closes your current job or that one. Up to five `--next`, in order, each naming its plan and task or its request; each becomes a job you keep by its `j<id>` (list it again so; current job's rest stays `--doing`); mark one that lands what the user can use, play or see `[delivers]`. `--stuck` needs `--on`: `user` (only they can answer), the session you wait on, or `blocked` (tree, running program, gate). Name its ask `(ask a3)`. A `go` start clears `--stuck`; `wait --on` sets `--stuck`, `wait --done` clears it.
- **Before other work** (anything the user did not ask for in your own window; the tasks of a plan handed to you included): `sessions.py go --entry j<id>` for a job, else `sessions.py go --task "<the task>"`. Each backlog or queued item its own `go`. When, and what to do on stop: the agreement.
- **Told to idle until X:** `sessions.py park --reason "<why>" [--until WHEN]` on yourself; `park --off` on resuming.
- **Ask the coordinator** the questions the agreement hands it. Its answer stands for the user.
- **What only the user may do or decide** (a refused push, open or merge an MR, apply; a choice): `sessions.py ask --run "<command>" --why "<line>"`, `--why` alone for a question; tell the user in one line and stop. Work goes on without it: add `--later` (never pushed to the phone). In Needs you till `sessions.py ask --done <id>`; a command's task stays current till then. Never leave a decision only in a Done line or a notes file.
- Even without a board, give the decision and options or exact command once. For updates, check `sessions.py ask`. Verify job, detail and PC-only status separately. Never infer scope from wording. Reference only your single unchanged, unanswered ask on this job. State what is pending with its real ID, e.g. `Draft approval is pending (ask a12).` Never repeat or reword the question or command. Keep urgency, `--later` and PC-only limits. New scope, options or decisions need a distinct `--why`.
- **When work it gave you ends:** your status line, then one line to it, `Done for <coordinator>: <tasks>. Next: <task, or nothing>.`, or `Stuck for <coordinator>: <task>: <why>.`, then stop. A question only the user can answer ends it too: ask it (above), then send Stuck. Answered: `ask --done`, finish the task, send Done.
- **Spaces** group sessions on the board (the agreement's `## Spaces`). `sessions.py space` lists them; only on the user's word: `space add|change|move|remove ... --dry-run`, show the user, then without it. `survey` maps the repositories. `trust`, `store setup`, `privacy rules|mark|unmark`.
- **Coordinator setup** (user asks): `${CLAUDE_SKILL_DIR}/onboarding.md`.
- **Coordinator:** read `${CLAUDE_SKILL_DIR}/coordinator.md` now. **Suggesting sessions** (`suggest`): `${CLAUDE_SKILL_DIR}/suggest.md`; on yes, `sessions.py open --name N --brief-file F` opens a due role. **Project manager:** `${CLAUDE_SKILL_DIR}/project-manager.md`. **Triage your own list:** `${CLAUDE_SKILL_DIR}/triage.md`. **Merging sessions:** `${CLAUDE_SKILL_DIR}/merge.md`. **Labels, notes, repeats, folds, keep:** `${CLAUDE_SKILL_DIR}/notes.md`.

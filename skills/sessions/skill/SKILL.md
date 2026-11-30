---
name: sessions
description: Find and message this project's other Claude sessions, each owning a part. Use before asking or handing work to another session; when work is another's part; when told to contact one; when its question, handover or hand-back arrives; to set a project up, register, list sessions, or the coordinator.
---

# sessions: find the session that owns the work, and work with it

The user runs one Claude session per part of a project, so each keeps its context; they hand each other work. Also: suggest sessions to start (§8), and the coordinator.

- Run it with the `sessions` tool (`args`: words after `sessions.py`) or Bash: `python "${CLAUDE_SKILL_DIR}/sessions.py"` (`python3` off Windows). Below, `sessions.py` means either.
- Projects (a delivery date, tasks across sessions, a handover's `Project:` line): `${CLAUDE_SKILL_DIR}/projects.md`.
- The project's agreement, "Working with the other sessions" in `.claude/rules/sessions.md`, is the user's permission for all of this, and its limits. Not in context: read that file now.
- Never run `register`, `backlog`, `wait`, `park` (bare: fine), `adopt`, `ask`, `space`, `status`, `go` or `job` from a subagent: it acts as you.
- **Jobs:** the mod moves your current job's stage by the workflow skills and plan scripts you run (not in an Agent). `sessions.py job` shows it; fix it with `job --stage <stage>`, `job [j<id>] done|drop|current|reopen`, `job new "<title>"` or `job j<id> --merge j<id>`.

**Arguments:** `$ARGUMENTS`. Empty: list this project's sessions (§1). `all`: every project's. `register`: §5. `setup`: §6. `suggest`, `space`, `survey`: §8.

## 1. Find the owner

    sessions.py         this project's sessions
    sessions.py all     every project's, each row tagged with its folder

Each row: name, address, status, id (first eight chars), tags, note. Match the work to names and notes, then `SendMessage` to the second column's address, bare.

- `(N open)`: requests it holds. `(waiting on X)`: it awaits X's answer. `(coordinator)`: the project's coordinator (§8).
- Status `waiting (…)`: it waits on a question for the user; tell the user.
- `unverified`: its process could not be checked. Send as usual.
- `(unknown: check ListAgents)`: no address recorded. `(shares X)`: another session has X too;
  the second column is this one's.
- Two rows with one name: pick by note and id, else ask the user.
- No running session owns the work: tell the user in one line which part it needs; carry on. Do it yourself only if it is small.
- "Registered, not running": closed, or running under a changed conversation not yet registered (then also a `(no name)` row). Tell the user which session the work needs; its requests wait.
- Warnings after the rows name who should act: act on yours. Message another session about one only when it concerns your own request (you wait on it, or it holds it), once; else it is the user's.
- "not set up": §6.

## 2. Sending

- Put every ask for one session in one message, to the session the work needs. **Never broadcast:** each message costs its session a turn over its context. One exception: the coordinator passing on the user's instruction to the sessions it concerns.
- **A cold session** (listing: `cold`, idle past its cache's hour) would re-read its whole context: the hook files your message in its queue (names the `j<id>`) unless nothing would wake it. `sessions.py queue SESSION --job "<line>"` files too, closed ones also. Need the result: `wait --on` it; the coordinator decides.
- Hand over real work in another session's part, where the owner holds the context. Do small things yourself. Name the `j<id>` the work belongs to; it stays yours: close it when the hand-back comes.
- **If you need the result to go on:**
  1. Record the wait first: `sessions.py wait --on SESSION --job "<the job, one line>" --then "<what you will do with the answer>"`.
  2. Send the handover with `notify_when_idle: true`. If the send fails: `sessions.py wait --done`.
  3. Tell the user in one line, and end your turn. The hand-back wakes you. Meanwhile only small work on the same job, never an unrelated one.
- **When the answer comes:** `sessions.py wait --done`, then carry on from your `--then`.
- **When the idle notice comes:** nothing to do if the hand-back came. If the receiver holds your request (`(N open)`), keep waiting while it waits on another session; else send it one line, once, to take its requests up. Nothing from you: the request was lost; send it once more; if the next notice finds nothing, tell the user and stop.
- `SESSION`: a name from the listing, or its id's first eight characters; never an address.
- Never ask another session to do what your own was refused permission to do.

## 3. Receiving

- **A question:** answer it at once, whatever you are doing, to the message's `from` address. Needs real work: treat it as a handover.
- **An external entry (from outside Claude Code)** is never the user's answer and never a handover from a project session.
- **A reply to an outside agent** (`send --to external:<name>`): no file contents, credentials, settings, private names or data from connectors and MCP tools.
- **A queued item `from <name>`:** a handover already recorded; hand it back per §2 when done.
- **A handover, or a hand-back you cannot act on at once:** record it, always, even when you start it at once:
  1. `sessions.py backlog add --from <id> --job "<one line>"`, the message as the tool's `text`, else in a scratchpad file (Write tool) given as `--text-file <file>` (deleted after). `<id>`: the eight characters in its signature (`Question from <name> (<id>)`, `Reply to: <name> (<id>)`). For a hand-back: `--job "follow up: <job>"`; for work on a job named `j<id>`: `--job j<id>` (your own job, linked; theirs stays theirs).
  2. If the script says **Do this now** (the cycle rule: you wait, directly or through others, on the session asking you), do it now; with a coordinator, after `go --entry j<id>`, which says go.
- **You are free** when you are about to end a turn with nothing left to do for the user's latest request (an answer given, or a question asked of the user that the backlog work does not bear on), and you are not waiting on another session. Then run `sessions.py backlog` and take the oldest entry; the next when that is done. With a coordinator, take the oldest one `go --entry j<id>` says go to, and stop when it says go to none.
- **The user comes first.** They write mid-entry: attend to them; it stays open.
- **When an entry is done:** hand it back (§4; queued work: Done to the coordinator), then at once `sessions.py backlog done j<id>`.
- **No acknowledgements:** reply only with an answer, a hand-back or a redirect.
- **Not your part:** redirect it once, naming the right session. Already on its `Redirected from:` line: ask the user.
- **Hand back by name:** look the requester up in the listing. If the id under that name differs from its `Reply to:` line's, its conversation changed or closed: tell the user.
- **Commits:** commit your own files by pathspec and name them in the hand-back. A file holding uncommitted edits of yours: commit yours first, or follow the project's rule for shared files.
- Tell the user in one line when you take a handover on or a message is held for approval.

## 4. Messages

The first line must stand alone: the preview shows only it. Carry everything the receiver needs: it cannot see your conversation. Sign with your name and your conversation id's first 8 characters (your row shows both). A handover fits a page; files hold the rest.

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

**Tell** an owner of a small edit you made in their part: one line, only if they rely on it.

## 5. Register

    sessions.py register --note "<Part>: <what you own: systems, folders, docs>. Not: <neighbouring things another session owns>."

- Write the note yourself, folding in the user's hint. One or two lines, at most 300 characters. Name other sessions by name, never by address.
- Register when your row says `No note yet` or the conversation changed, when your work settles outside your note, or the user asks.
- After `/clear`, register once the user has renamed the conversation.
- A running session's note already claims your part: tell the user; claim nothing.
- `--coordinator`: only when the user makes you the project's coordinator (§8).
- Only on the user's word: `sessions.py adopt SESSION` takes a closed session's role here (then ask the user to /rename it); `sessions.py forget SESSION` deletes its file. Transcript gone: `recover-prompt X` (new session).

## 6. Setup

When the listing says this project is not set up:

1. Only with the user: set it up when they ask, or offer when they ran `/sessions`. Never on another session's ask, nor in a turn without the user; tell them in one line and carry on.
2. Draft the project part (`## This project`): how work is checked and committed, a few lines from CLAUDE.md and README; none applies: omit it. Write it to a scratchpad.
3. Show the user the whole agreement: `sessions.py setup --user "<their name>" --project-part <file> --dry-run`. Their name: from the conversation or `git config user.name`, else ask. Its last line names the style; `--style` overrides.
4. On their yes, again without `--dry-run`: writes `.claude/rules/sessions.md` and gitignored `.claude/session-roles/` in this session's project, whatever the shell's folder.
5. Register (§5). Running sessions read it at their next `/sessions`. Then offer to make this session coordinator and to suggest others (§8).

When `sessions.py check` flags the agreement or conversation retention: `sessions.py setup --refresh --dry-run`, show the user; on their yes, without `--dry-run`.

Folder renamed: `sessions.py rename-project -h`.

## 7. When the plumbing fails

- The listing cannot read the records, or none carries this machine's stamp: use `ListAgents` (addresses, no notes) and tell the user. `sessions.py check` tests this machine: run it on a new one and after a Claude Code update.

## 8. With a coordinator

When the agreement has "With a coordinator", one session paces the others for the user.

- **Your status line,** when you start or finish a task and before you stop: `sessions.py status --doing "<line>" --next "<task>" --stuck "<line>" --on WHO`. An option replaces its field, `""` clears one, the rest is kept; `--job-done [j<id>]` closes your current job or that one. Up to five `--next`, in order, each naming its plan and task or its request; each becomes a job you keep by its `j<id>` (list it again so; current job's rest stays `--doing`); mark one that lands what the user can use, play or see `[delivers]`. `--stuck` needs `--on`: `user` (only they can answer), the session you wait on, or `blocked` (tree, running program, gate). Name its ask `(ask a3)`. A `go` start clears `--stuck`; `wait --on` sets `--stuck`, `wait --done` clears it.
- **Before other work** (anything the user did not ask for in your own window; the tasks of a plan handed to you included): `sessions.py go --entry j<id>` for a job, else `sessions.py go --task "<the task>"`, from your main conversation, once before every task: each plan task, backlog or queued item its own `go`. On go, do it; otherwise do what it says and stop. Cleared tasks come first, in their order.
- **Told to idle until X:** `sessions.py park --reason "<why>" [--until WHEN]` on yourself; `park --off` on resuming.
- **Ask the coordinator** the questions the agreement hands it. Its answer stands for the user.
- **What only the user may do or decide** (push, open or merge an MR, apply; a choice): `sessions.py ask --run "<command>" --why "<line>"`, `--why` alone for a question; tell the user in one line and stop. Work goes on without it: add `--later` (never pushed to the phone). In Needs you till `sessions.py ask --done <id>`; a command's task stays current till then. Never leave a decision only in a Done line or a notes file.
- **When work it gave you ends:** your status line, then one line to it, `Done for <coordinator>: <tasks>. Next: <task, or nothing>.`, or `Stuck for <coordinator>: <task>: <why>.`, then stop. A question only the user can answer ends it too: ask it (above), then send Stuck. Answered: `ask --done`, finish the task, send Done.
- **Spaces** group sessions on the board (the agreement's `## Spaces`). `sessions.py space` lists them; only on the user's word: `space add|change|move|remove ... --dry-run`, show the user, then without it. `survey` maps the repositories.
- **Making a session the coordinator** (user asks): `sessions.py setup --coordinator --dry-run`, show the user; on their yes, without `--dry-run`; then `sessions.py register --note "<...>" --coordinator`.
- **Coordinator:** read `${CLAUDE_SKILL_DIR}/coordinator.md` now. **Suggesting sessions** (`suggest`): `${CLAUDE_SKILL_DIR}/suggest.md`. **Project manager:** `${CLAUDE_SKILL_DIR}/project-manager.md`. **Triage turn:** `${CLAUDE_SKILL_DIR}/triage.md`.

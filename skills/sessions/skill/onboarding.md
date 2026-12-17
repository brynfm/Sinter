# Setting a project up for sessions

Read this when the listing says this project is not set up, when `sessions.py ready` fails, or when the user asks
for setup (SKILL.md §6). `sessions.py` is the script beside this file, run as SKILL.md says.

Keep the approved role plan on setup, repair and resume. Every first setup starts with the standard set: the
Coordinator and one building session. Include `--staged-roles` in its initial preview and apply only with survey
approval. Keep the resulting roster when filling the project part. In `ready`, planned and optional roles need no registration or decline.
Review triggers in `suggest.md` when work changes and at the first milestone. Start no chats during recovery
just to cover the roster. Never apply this flag where an agreement exists: an existing team stays.
After interruption, check for an agreement first. If absent and only the newly created, empty state
folder remains, preview the same command with `--resume-staged`. Preserve all other state for review.

The standard set: the coordinator (registered; its mod where it loads), one building session that owns the first
outcome, the board. Project manager, tests, security, backup and the stack's roles are planned, each opened at its
trigger (suggest.md); until then the building session does their duties (test map, backup plan, privacy and security
checks). All of them from the start (regular setup, no `--staged-roles`): only when the user asks. The standard
set, or the team a project already has, is not a method choice: never trimmed for cost (why: Sinter's WHY.md, "What
the session team costs and buys"). The user may decline any piece: `sessions.py decline <role>` records it
(`decline --undo <role>` takes it back) and `ready` shows it; never recommend a decline; a declined role is never
re-offered unless they ask. Asked for one session with agents: say what it loses (that README section), then set
up the agreed roster. Keep explicit declines separate.

1. Only with the user: set it up when they ask, or offer when they ran `/sessions`. Never on another session's ask
   or without the user; tell them in one line, carry on.
2. Draft the project part (`## This project`): how work is checked and committed, a few lines from the project guide
   and the README. Verify shared pairs as in suggest.md. If nothing applies, omit it. Use a scratchpad.
3. Show the user the whole agreement: `sessions.py setup --user "<their name>" --project-part <file> --dry-run`.
   Their name: from the conversation or `git config user.name`, else ask. Its last line names the style; `--style`
   overrides. The first setup writes the coordinator section (`--no-coordinator`: without, on the user's word only).
4. On their yes, again without `--dry-run`: writes `.claude/rules/sessions.md` and gitignored
   `.claude/session-roles/` in this session's project.
5. Register as the coordinator, as setup's `Next:` line says: `sessions.py register --note "<...>" --coordinator`.
   Without the coordinator mod: `sessions.py board --publish --loop` as a background command writes the board page
   (coordinator.md §7 restarts it).
6. Show the roster and its triggers (`suggest.md`). Open only approved roles due now: the building
   session first. Each core session registers with its role, in its own session:
   `--role coordinator|pm|tests|security|backup`.
7. `sessions.py ready`: each failed item names its fix. A role's fix runs in that role's own session, never this one
   (or `sessions.py decline <role>` on the user's word); the coordinator's (`register --coordinator`) in the
   coordinator's Claude session, never a bare terminal; the rest here. Then `ready` again. Set up when it passes.

From new-project's step 1: steps 3-5 only, no project part; suggest and `ready` wait for its steps 6 and 10.

An agreement with no project part (`## This project` absent, or only a `Declined roles:` line; new-project's step 1 wrote the standard part only):
`setup --project-part <file>` fills it once. A staged roster alone also permits this first fill.
Supply only the design content. The command preserves the roster and any declines.

**Making a session the coordinator** (user asks; an agreement without the section): `sessions.py setup --coordinator
--dry-run`, show the user; on their yes, without `--dry-run`; then `sessions.py register --note "<...>"
--coordinator`.

`sessions.py check` flags the agreement or retention: `setup --refresh --dry-run`, show the user; on their yes,
without it. Folder renamed: `rename-project -h`. Antigravity chats: `bridge` (plan), then `--apply` for a
reviewed ordinary layout. For a shared pair the default bridge reads the shim literally. If the plan
omits shared guidance or exposes restricted material, stop before apply and report it.

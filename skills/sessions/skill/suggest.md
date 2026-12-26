# Suggesting spaces and project roles

Read this when the user asks you to suggest roles or sessions (`/sessions suggest`), right after setup or,
as the coordinator, when commits, plans or requests land where no session's note covers them. `sessions.py` means
the script in this folder, as in SKILL.md. The project's guide: the file `sessions.py instructions` names.
Changes to it need owner approval. Omit private paths from shared text.

1. **Read:** `sessions.py survey` (every repository here: remotes, busy folders, plans, folders no space covers; a
   `slow git:` line = many loose objects, with the `git gc` command printed, never run: tell the user), the listing's
   notes (`sessions.py`), and `sessions.py space`. The agreement's `Style:` line (`sessions.py check` prints it)
   says this folder's style: workspace = one board for every repository under it.
2. **Spaces first.** Propose spaces from GitLab groups or group folders, from what changes together, and from
   systems that span repositories (Keycloak on VMs and on Kubernetes: one space). A space is grouping only.
3. **The stack's map first.** A project on a catalog stack (its spec or project guide names it; the stack's text via
   `python "$HOME/.claude/skills/stacks/stacks.py" show NAME` (`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3`
   where `python` is absent);
   `## Roles`, or `## Sessions` in older stacks). Show the whole map with each role's status. Identify work
   now and when other roles will be needed. The coordinator watches for that point (coordinator.md §8).
   A role belongs to its project. Several harness sessions can support it, one active at a time. Preserve its
   jobs and handoff across a switch. A matching name gives no access. Check registration before acting.
   Add a stack or domain role when its context builds up over many tasks. A skill or agent can handle a single job.
   **Standard set.** Every first setup: the Coordinator and one building session, which owns the first outcome end to
   end and does the duties of planned roles (test map, backup plan, privacy and security checks) until they open.
   The building session: the one the user names, else the one for the area with the most recent work (new project:
   the first outcome in the design document). Open exactly one; a second only when a second outcome can run at the
   same time.
   **Staged roles.** In a setup with a staged agreement, start only the Coordinator and that building session. A planned role
   has a brief and a trigger. It has no running session, grants or inbox until it is actually set up.
   Check Security before sensitive data, external access or other risky work. Review any remaining risk
   at the first milestone. Call on Backup as soon as work needs protecting and Tests at the first checkable
   result. A Project Manager is optional when several work streams need planning. Save briefs now and open
   only the roles with approved work due. The first milestone is a review, never a group wake or an audit
   of an empty folder. Keep test gates, privacy checks and backup planning from the start.
   In regular setup (the user asked for the whole team at once), each core role (coordinator, project manager, tests, security, backup) gets a session.
   Agents may assist them. Keep every core role unless the user declines it. Adapt stack roles to the project.
   **Then building roles in each space**, only after that first one (the core set and stack roles are never sized
   by commits), sized by the content: an area with steady work of its own (about 10 commits or more in 90 days, an open plan, or a distinct
   system) gets one once it has its own outcome; quiet neighbours share one. Give each a reason; the user may decline any (`sessions.py
   decline <role>`). The coordinator comes first in every project and is never trimmed for size or cost.
   Only the user can decline it. It writes the board. Regular setup gives a new repo the core set from the start plus the stack's roles with work now, plus building
   roles as in the standard set: the first build's areas (`docs/design/design.md`: Features by area, Scope) are
   outcomes in order, one building session, a second only when a second outcome can run at the same time; the
   project manager's starter prompt names `docs/design/design.md` under Read first (and the companion
   `docs/design/companion.md`, when the document is theirs). Workspace style only: a project with little
   work has one building role in its space.
   **A part is what changes together:** a folder, or a vertical feature slice (its types, logic, UI and tests) where
   features cut across folders, so one session builds a feature end to end, never handing a few lines to another.
   Files every slice touches (a shared types file, the app shell): list them in the project guide as
   `Hotspot files: <paths>: a small edit commits at once by pathspec; a task reworking one starts only when the
   coordinator clears it, or runs in its own worktree and lands by git merge --ff-only --no-overwrite-ignore.` The coordinator then
   clears one such task at a time.
   **Core roles by style (coordinator, backup, tests, security):** `Style: workspace` = one of each role for the whole
   folder, when opened, covering every repository, not one per project; it keeps its role's files in each repository
   (`.claude/tests.json`, `docs/security/audit-plan.md`, `docs/backup.md`) and runs its tools from
   inside each repository; the machine record stays per machine. Per project: one per project, as below.
   Until a role below opens, the building session keeps `docs/backup.md`, `.claude/tests.json` and, once the
   project has data, accounts or an entry point, `docs/security/audit-plan.md`.
   **Backup, a planned role (opens when work needs protecting), outside the sizing rule:** once open, a `backup`
   session in the space holding the project's workflow and tools (else its own), owning `docs/backup.md`, the backup command and the machine record; it never
   edits `.gitignore` or another session's files, and hands what it finds to their owners. Starter prompt: the
   backup skill's modes in order (machine if `backup.py where` has no record, project, plan). Backup declined
   (`sessions.py decline backup`) and no `docs/backup.md`: the building session runs the backup skill itself.
   **Testing, a planned role (opens at the first checkable result), outside the sizing rule:** once open, a `tests`
   session in the space holding the project's workflow and tools (else its own), owning `.claude/tests.json`, the test budget, slow and flaky tests, the test
   rules in the project guide and the CI test rules (Sinter rule `testing`). It never changes what another
   session's feature tests mean; it hands findings to their owners. Starter prompt: the `testing` skill's modes in
   order (adopt if `.claude/tests.json` is missing, then check). A gates-and-perf session already holding this work
   is the role (a `gates and perf` session). Tests declined (`sessions.py decline tests`) and no `.claude/tests.json`:
   the building session runs the `testing` skill itself.
   **Security, a planned role (opens before sensitive data, external access or risky work), outside the sizing
   rule:** once open, a `security` session in the space holding security (else its own), keeping `docs/security/audit-plan.md`: the project cut into audit units, each one trust boundary (a
   network entry point, sign-in, input a user controls, a deployment, a secret), with its scope paths, its profile
   (quick, standard or deep), when it was last audited, and what calls for a re-audit (a change under its paths, a
   new entry point). Each unit is sized so one standard run of the security-audit skill finishes without compacting;
   riskiest first. How many run, and when, the coordinator and the user decide. It fixes nothing in other sessions'
   files: findings go to their owners. A session already holding the project's security work takes the role.
   Scanner runs (security-test skill): only when the owner asks, never by default, under that skill's gates; each
   run one line in `docs/security/scan-runs.md`. When due, write the audit plan and audit the riskiest real unit.
   **Platform, once a project is hosted, outside the sizing rule:** a `platform` session opens with the project's
   first server, domain or deploy job; one per hosting estate (projects sharing servers and accounts share one). It
   owns the hosting repo or folders, the cloud, DNS and registrar accounts, and their runbooks. It fixes nothing in
   other sessions' files: findings go to their owners. It closes when idle with nothing queued and reopens on its
   next job. Starter prompt: do the First job in `${CLAUDE_SKILL_DIR}/platform.md` (trigger, seams, hand-off and
   re-run are there too).
   **Architect, on a cross-cutting decision, outside the sizing rule:** an `architect` session opens when a stack is
   chosen or replaced, or an architecture change touches two or more sessions' parts. It leads that project
   (projects.md): `/project-analysis`, the user decides, `/project-design`, build pieces handed to their owners by
   job. Each stack or architecture decision is the user's word. Nothing built is a
   commitment: it weighs the current stack on today's versions, keeping nothing because it exists. Not: building
   pieces, pacing, audits, the test map. It closes once the pieces are handed out; adopt it again for the next such
   decision. Architect declined: the session holding the work leads instead. Starter prompt: the trigger and the capability;
   `/project-analysis`; an independent review of the draft (the agents table's most-demanding row for money or
   security work); the user decides; `/project-design`; hand pieces out by job.
   **Brand, every project with a public name, outside the sizing rule** (a site, app, store, game or published tool;
   not an internal tool): a `brand` session opens before the first public release or domain purchase, or on a
   naming or renaming. It owns the name's viability (trademark registers and name clashes in each market it sells
   in, confusion with large brands), domain and handle research, records of permission for third-party names,
   images and works the project shows, a dated proof log of each search and its source (knowledge skill), and later
   the brand files pages read. Not: page copy or UI, the site build, the stack. Research and a recommendation only:
   buying a domain or handle, filing a trademark or forming a company is the user's decision and spend; it names what
   only a trademark attorney can clear and gives no legal advice. Quiet after; it reopens for a rename, a new market
   or a filing. Starter prompt: ask the user the facts that decide the search (countries, owning body, stylisation);
   check the registers (USPTO, EUIPO through TMview, UKIPO, WIPO Global Brand Database, by Nice class), clashes,
   domains and handles; rate the risk with sources; propose alternatives if it is weak; record; recommend in plain
   words.
4. **Name what no one covers:** the survey's uncovered folders, with their commit counts.
5. **One space at a time.** For each session: a name, short (Claude's tabs are narrow: one or two words, an area
   prefix allowed, `radar` or `job-radar`; the coordinator is the project's short name, then `coordinator`
   (the short name = the code name, from `## Names` in the project guide, where it has one), as
   `web coordinator`); its space; what it owns, and what it does not (naming the owners); why now; and a starter
   prompt:

       You are the <part> session for <project>, in the <space> space. You own <...>. Not: <...> (<session> owns that).
       Read first: <two to four files or folders>.
       Register now with /sessions (a note in your own words; a core role adds `--role <coordinator|pm|tests|security|backup>`) and write your status line. Then wait: the coordinator (<name>) or <user> will give you your first task.

   In a workspace, every starter prompt names the session's repositories (its space's folders) and says to cd there
   before git, tests, knowledge or backup. A space with no folders: it says to cd into the repository it works in.

6. **Offer a due role: one message, one button.** Two or three plain sentences: what the session does, why it helps,
   why now; then the offer, in the same message. Pressing is the user's yes: ask for no other.
   Run `sessions.py offer --name <name> --owns "<what it carries>" --why "<why now>"`, plus `--role` (a core role),
   `--not` and `--read` (once each), `--first "<first step>"`: what step 5 and the roles above put in a starter prompt
   goes in these (its repositories in `--owns`, files in `--read`, the skill to start with in `--first`). Is `suggestSession`, or another tool that shows the user
   a button for a new chat, in your tool list? Add `--card`, then call it with the title and prompt as printed.
   No such tool: without `--card` (`--model` picks its model): Sinter's side bar in VS Code asks the user, Start or Not
   now; tell them so, with the printed line and prompt for when they use no VS Code. Never run `launch` yourself.
   The new Claude chat registers with its role under you, under its name, and writes to you.
   User wants Pi or Codex for it: same command plus `--harness`, never `--card` or `--model`. Side bar, board row or
   printed line starts it in a terminal; it joins by itself, your backlog says so. Refused: it says what is missing.
   - `--harness pi --role R`: R = the one project role it joins, never `coordinator`. R new here: only the coordinator
     offers it; the press lets that chat add `pi:R`, nothing else: name it in your message.
   - `--harness codex`, no `--role`: the press lets it into this project's messages without a code; say so in your
     message. It shows a code all the same (older extension, older Codex): the user carries that to a Claude chat. A role: later, joined by the user (`role join -h`).
   `sessions.py offer` lists open offers and whether VS Code asked, `--withdraw oN` ends one; one nobody presses lapses by itself.
   Declined for good: `sessions.py decline <role>`.
7. **On the user's yes to a plan of spaces:** `sessions.py space add ... --dry-run` (or `change`), show it, then
   without `--dry-run`.
   Roster approval alone never opens a session. For staged setup, skip planned or optional roles until
   their trigger arrives and opening that role is separately approved.
   Only when the user asked you to open the session yourself: write its starter prompt to a file, run
   `sessions.py open --name <name> --brief-file <file>`
   (`--model` opus, sonnet, haiku or opusplan; never Fable; `--dry-run` shows route and argv). It opens the session
   in the project folder itself (one opened inside a single repository's folder is
   that repository's project, with its own board), named and briefed, listed under you.
   Output starting `manual:` = it could not open one: give the user the `manual:` text as printed.
   The opened terminal runs `sessions.py launch <uuid>`; never run it yourself.
   Never message sessions to recruit them.

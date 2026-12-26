# Adopt a project not made with Sinter

## When
- Code present, no `.claude/rules/sessions.md`.
- Folder of repos without Sinter: SKILL.md's style question first, then adopt per style: workspace -> once, at the folder; per project -> once per repo.

## Who runs it
- Setup runs in a fresh session opened for it; that session becomes the coordinator.
- Tell the user first: start it in a new tab, not in a session busy with work.
- At the start, on the user's yes to adopt, before Detect: SKILL.md step 1's sessions lines (`/sessions setup --user <name> --coordinator`, standard part only; `sessions.py register --note "<what it handles>" --coordinator`). The project part and the other sessions come in Apply (step 6).

## Detect
Read only. Report in plain lines:
- Build files, test commands.
- CI config: `.github/workflows`, `.gitlab-ci.yml`.
- Agent rule files: `CLAUDE.md`, `AGENTS.md`, `.cursor/rules`, `GEMINI.md`, `.github/copilot-instructions.md`.
- Folders of docs, specs, plans.
- Design documents (the SKILL.md survey's candidates).
- Licence: a `LICEN[CS]E*` or `COPYING*` file at the root, a `LICENSES/` folder, or a manifest licence field (package.json, pyproject.toml, Cargo.toml). Found: reported, nothing asked.
- Authors: `git shortlog -sne HEAD` (read only; the explicit `HEAD` is required: without a revision the command reads stdin and prints nothing from a tool call). Other authors = authors other than the user's own identities (one person may use several names or addresses: ask when unclear); no commits yet: no authors (the command fails with no `HEAD`).

## Privacy mode
SKILL.md step 1's question, after Detect, default no. No -> nothing here. Yes:
1. Detect (read only): `core.hooksPath`, hooks already there (husky, pre-commit, lfs), a tracked hooks folder, identity in use, `.gitignore`, `.claude/settings.json`, remotes and whether one is shared (the user says).
2. `sessions.py privacy history` (read only): every commit on all refs, counts by kind on stdout. The findings list goes only under the repo's `temp/`, which `privacy on` gitignores: first `git check-ignore -q temp/x`; ignored -> `--out temp/<file>`; not ignored -> counts only now, the list after `on --apply`. A shared remote with hits -> tell the user that data is already out; a key -> rotate it now.
3. `sessions.py privacy on` (plan) joins Apply's one list, each item on yes; `--apply --name <public name>` on yes. A hook already there is chained, never overwritten; a global `core.hooksPath` is refused (the plan says so).
4. Old hits stay: a history rewrite is never offered (the owner's call). The pre-push hook scans only commits a remote lacks: old hits block only a push to a new remote. Sharing later: `sessions.py privacy share`. Folder of repos: per repo, the workspace repo too.

## Design phase
- Offered after Detect, before Apply: one line, skippable.
- Knowledge core first, on that yes (`knowledge.py setup`); Apply's knowledge item then does the project part only.
- Short form drafted from what exists (README, their docs and design documents, build files, top-level layout): one page, or a companion when a design document is found. `design-phase.md` beside this file holds the steps; the draft is played back, gaps asked.
- An existing `docs/design/design.md` is theirs: the brought-document path; the companion goes to `docs/design/companion.md`, and the guide's What it is and `## Names` point there.
- Names: code name = the name the code uses now; product name = what users see now. One word today is fine; they part at the first product rename.
- The phase's guide, README and licence file changes join Apply's one shown diff, never written alone.
- Nothing renamed.
- Folder of repos: no folder-level design document; per repo, on the user's word only.

## Sessions already here
Runs after step 6: the roles are known then.
- Running ones: `sessions.py` (bare listing).
- Closed ones: `sessions.py closed` (title only: title, date, size, id, resume line). Running state unknown -> ask the user whether that session is still open before resuming it.
- Map each to a role by title. No title -> pick by date, size, folder; else leave it closed.
- Running: user names it with `/rename` in its tab, pastes a register prompt (`sessions.py register --note "<role or outcome>"`). Prompt given to the user; never typed into another session.
- Closed: resume with the printed command in the printed folder, then register; or leave it closed.
- Workspace style: a session of an inner repo registers to that repo's own board (`sessions.py check` flags it) -> leave it closed; its title only informs roles.
- Merges (the sessions skill's `merge.md`): only between registered sessions, dry run first.
- `sessions.py adopt`: only a registered closed session.

## Apply
One list shown. Tests, backup, security and sessions (step 6) always, not on yes: the standard set, other roles planned. The user may decline a piece; a decline is recorded (a session: `sessions.py decline <role>`; another piece: `knowledge.py decide`), never recommended; never the coordinator. Look: on yes.
- Guide: the file `sessions.py instructions` names, theirs kept; missing sections of `templates/AGENTS.md` appended there (`## Names` among them); diff shown. No guide yet: AGENTS.md from the template. It says AGENTS.md is hidden: `sessions.py instructions --link` too. Never a new CLAUDE.md with text beside an AGENTS.md: Claude Code would then skip theirs. One pointer line to the other agents' rule files when present.
- Knowledge: the project part (the core ran before the design phase, or runs now when the phase was skipped); existing docs indexed in place.
- Licence: none found and the user says it is shared (no check of the remote's visibility): the Licence question once (the design document's Licence line when the phase ran; phase skipped and no licence found: Apply's list asks once whether it will be shared); files and the README section as `design-phase.md`'s End of phase writes them, shown in this diff; never written unasked. Work or client project: no licence question. History with other authors: say relicensing their code needs their consent; no `LICENSE` written.
- Tests: step 8's gates where none exist, then adopt mode of the test map on the test command.
- Look (screens): design-systems `check` report; adopt only on yes.
- Backup (step 7), security (the security session's audit plan), sessions (step 6: the project part, the building session, other roles planned): as for a new project.
- Building session: the one the user names, else the one for the area with the most recent work (`git log`). Open exactly one; a second only when a second outcome can run at the same time. Sizing by commit count (sessions skill `suggest.md`) only after that.
- Then step 10: roadmap and `sessions.py ready`.

## Never
- Move, rename, reformat or delete code.
- Touch other agents' rule files (`.cursor/rules`, `GEMINI.md`, `.github/copilot-instructions.md`) beyond reading them.
- Delete a transcript.
- Read a transcript's messages: title, date, size and folder only; a session with no title is picked by date, size, folder, or left closed.
- Act in another session's window: give the user a prompt to paste.

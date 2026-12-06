---
name: new-project
description: "Use when starting or setting up a project in a folder: empty, an existing repo, or a folder of repos (web app, desktop app, game, tool, work deployment, documents, media), to set it up with gates first."
---

# new-project: start a project on the right foot

The user reviews no code, so a project starts with the checks that prove work done, before any feature.

Nothing is made, moved, renamed or deleted before the survey and the user's yes.

0. **Survey** the folder the session is in, then report it in plain lines:
   - what is there (top level: folders, files, rough size);
   - whether it is a repo (`git rev-parse --show-toplevel`; a parent's repo counts);
   - its inner repos (first level: a child folder holding `.git`), each with its last commit date;
   - leftovers of an earlier setup: recently made empty folders, and every Sinter-made path
     (`.claude/rules/sessions.md`, `.claude/session-roles/`, `.sinter/`, `docs/backup.md`), each with its date, code
     beside it or not. Say which look like an earlier setup (made in one burst, nothing since). Removal per item,
     only on yes. Unremoved, they make the folder read as an existing project;
   - candidate design documents (top two levels: `*.pdf`, `*.docx`, `*.md` with design, GDD, brief or spec in the
     name).

   Resume check: `docs/design/design.md` (or `docs/design/companion.md`) with a line starting `Status: draft (` or
   `Status: v1 agreed` and no `.claude/rules/sessions.md` = an unfinished setup (any other `Status:` line: an adopted
   repo's own document, no resume). Offer to resume: the empty-folder steps, done ones checked, not redone (existing
   files never overwritten); `draft` -> step 2 at the first open section, at the depth in the status line; `v1 agreed`
   -> step 3 on; each step checks its own output first. Code older than the document (an adopt that stopped):
   `${CLAUDE_SKILL_DIR}/adopt.md` instead, at its Design phase or Apply. A resume skips the two questions below.

   Ask once: "Do you have a design document, brief or notes?" (a path or an attachment). Nothing is copied yet.

   Code name, empty or near-empty folder: ask "Will people see `<folder>` as the product's name?" No, and the folder
   name fits `lowercase ASCII letters and digits, starting with a letter`: the folder name is the code name. Yes, or no
   fit: one plain line why a project has two names (the code name in files and systems, neutral and fixed; the product
   name people see, free to change), a few neutral candidates, then `the user makes a new empty folder named with the
   chosen code name`, opens a session there and `runs new-project again` (Windows cannot rename a folder a session has
   open; the old one is theirs to delete). Keeping the product-name folder: only as the
   user's explicit choice, recorded by `knowledge.py decide` once the knowledge core exists (before step 2).

Then the branch the survey found:
- **Empty or near-empty** (nothing, or only leftovers, a README, a `.gitignore`): the steps below.
- **An existing repo**: no scaffold. Read its README and CLAUDE.md, then propose only the missing parts, each on
  yes: look (step 4, a repo with screens), backup (step 7), test map (step 9, once it has a test command).
  Sessions (step 6) always, not on yes: only the session count is the user's to trim.
  A design document: step 1's copy rule (`docs/design/source/<name>`, committed by default).
  Design phase: offered, one line, skippable: the short form (one page, or a companion for a found design document;
  `design-phase.md`). Names: the code name is the name the code uses now, the product name what users see now;
  nothing renamed.
  A repo not made with Sinter (no `.claude/rules/sessions.md`): `${CLAUDE_SKILL_DIR}/adopt.md` has the detect, existing-session and apply steps.
- **A folder of repos**, not itself a repo: list the repos and ask which style, one message, no default and no
  recommendation. One plain line each: Per project, for development that needs its own context and parallel
  builders. Workspace, for many small or configuration repos run by one person, or for a colleague new to AI.
  - Per project: a session in each repo, each set up as an existing repo (or an empty one).
  - Workspace: one coordinator (also project manager until there is a lot to plan) and one tests, security and
    backup session for the whole folder; the three keep their files in each repo. Sessions set up in this folder write
    `Style: workspace` (`sessions.py setup --coordinator --style workspace`, run once, in this folder; without the flag a
    first setup is per project).
    `git init` here; `.gitignore` lists each inner repo folder; CLAUDE.md names the repos and what each
    is. Sessions open here, and `claudeBoard.dashboardFolder` (VS Code setting) names this folder when VS Code holds
    several. Costs, said before the yes: the workspace repo tracks no code, so agent worktrees,
    `testing.py run --since`, the guard's worktree checks and backup all work per inner repo, by hand
    (`git -C <repo>`), as one session working across two repos does today. Gain: one board and
    one CLAUDE.md over repos that each still get their own building sessions.
  - Repos without Sinter: `${CLAUDE_SKILL_DIR}/adopt.md`, once at the folder (workspace) or per repo (per project).
  - Design phase: no folder-level design document; per repo, on the user's word only.
- Inner repos are never moved, renamed or edited by the setup.

Steps for an empty folder, in order (no code: its branch below changes steps 1, 3, 8 and 9). Order: the survey (code
name settled there), step 1, step 5's knowledge core (`knowledge.py setup`), step 2; the project part after step 2.
Steps 3-10 only after the user's yes on the design document.
1. **Scaffold** (templates in `${CLAUDE_SKILL_DIR}/templates/`): `git init` unless already a repo; `.gitignore` from
   `gitignore-<kind>.txt` (web, python, desktop, unreal; combine when the project mixes them; kind unknown at step 1
   -> step 3 completes it); `README.md` and `CLAUDE.md` from their templates, placeholders left for step 2 (README
   title = the product name, CLAUDE.md title = the code name). An existing README or CLAUDE.md is
   never overwritten: show which template sections it lacks, ask. A design document the user gave: copied after
   `git init` to `docs/design/source/<name>` and committed; one the user calls confidential, or very large:
   gitignored, its path recorded in CLAUDE.md. Confidential (that source, or an idea the user calls confidential):
   `docs/design/design.md` and `docs/design/design.html` gitignored too (and `docs/design/companion.md` when made),
   before any commit; tracked only on the user's yes.
2. **Project design document:** `${CLAUDE_SKILL_DIR}/design-phase.md` runs the phase (read it first). Do not invoke
   the brainstorming skill. Input = the user's idea, a brief, notes or a document; output = `docs/design/design.md`
   from `templates/design.md` (an existing one is resumed, never overwritten). Depth by kind, the user picks; no skip
   for a new project. After a compaction or in a new session: re-read `${CLAUDE_SKILL_DIR}/design-phase.md` and
   `docs/design/design.md`, resume at the first open section. Names: the code name in files and systems, the product
   name where people read it; never a product name in a file, folder, module, identifier, env var or config key name.
   With a brought document:
   - read it: PDF by page ranges (Read tool, at most 20 pages a call); DOCX as text,
     `python "${CLAUDE_SKILL_DIR}/docx_text.py" <file>` (`python3` where `python` is absent); MD or TXT whole. Over
     about 30 pages: read and play back part by part;
   - play it back on one screen: what it is, who it is for, core loop or features, scope, platform; what it already
     decides on stack and look;
   - its gaps and contradictions, each with its section, ranked by build impact, asked one at a time; never ask what
     the document answers;
   - the companion holds the gap answers, each citing its source section; the document is the authority on intent,
     never edited.

   Ends with the user's yes on the one-screen playback, then `knowledge.py decide` (the document at v1), commit by
   pathspec, and a markdown link to `docs/design/design.md` for the user.
3. **Stack:** Steps 3-8 read the document, never the chat. A section the chosen outline lacks: one page -> First
   build / Must-do features / How; companion -> the source section its Source map names. Picks written back: one page
   -> How; companion -> Changes since (the source never edited). Reads the document's How and writes the pick back
   into How. The stacks skill: a starter stack for this kind of app, or the document's How says why not.
   Language by the Languages rule (Sinter `rules/languages.md`): where the code runs decides. Code name: not a
   well-known package name in the stack's registry, re-asked only on a clash. Kind unknown at step 1: completes the
   `.gitignore`.
4. **Look:** reads Look and feel; a project with screens: adopt a design system: a family one (registered on this machine), Sinter's
   (`sinter`), or its own started from Sinter's (`design_system.py new <name> --to <folder>`); none for a project
   without UI. `python "$HOME/.claude/skills/design-systems/design_system.py" list`, then `adopt <name>` (plan),
   then `--apply` (`python3` where `python` is absent); `--to` where the stack's app loads assets (Dash under gui/:
   `--to web=gui/assets --to python=gui`); writes the adopted design system back into Look and feel.
5. **Knowledge:** the knowledge skill's setup mode, then the project
   part: one row `docs/design/` (what, who, scope, names; will NOT answer: current behaviour).
6. **Sessions and board:** `/sessions setup --user <name> --coordinator` (needs the git repo from step 1;
   `--style workspace` on that branch), its project part drafted from the design document. This session registers
   as the coordinator (`sessions.py register --note "<what it handles>" --coordinator`): the coordinator writes
   the board. Then `/sessions
   suggest`, in one message: the core sessions (coordinator, project manager, tests, security, backup; workspace
   style: one set for the folder) plus the stack's `## Sessions` roles with work now, each with its name and
   starter prompt; the user trims the count, never the coordinator. Building parts come from Features by area in the first build;
   starter prompts cite sections; the project manager's starter prompt names the design document
   (`docs/design/design.md`, and the companion `docs/design/companion.md` when the document is theirs). Each starter prompt also goes in
   `docs/sessions/<name>.md`: the user pastes it from the file. Without the coordinator mod or Sinter extension (plain
   CLI, sandbox, web: no board in a side bar): run `sessions.py board --publish` once, tell the user to open
   `.claude/session-roles/dashboard/index.html` in a browser, and that `--loop` (a background command in this
   session) keeps it fresh. The page is display only, never a ready condition. In a sandboxed Bash, step 10's
   `sessions.py check` also says whether Sinter's sandbox rules are installed, and gives the user's command when not.
   Sandboxed: `.cache/` in `.gitignore` (the rules' scratch folder).
7. **Backup:** the backup skill: machine mode when this machine has no record yet, then project and plan modes
   (`docs/backup.md`), run by the project's session. What it covers: How: data kept.
8. **First plan = walking skeleton + gates:** the thinnest end-to-end path (the target = the document's Scope: first
   build) plus gate scripts (build, test, run check; from How: how we know it works) that exit non-zero on failure, print only failures and a summary naming their log, and pass. The test
   gate keeps every test off the project's real data: a temp folder as each test's working directory and a
   suite-wide guard (pytest: a conftest fixture) failing any test that deletes or overwrites under the project's
   folders (a red run executes the bug). The temp folder is the run's own and a passing run fails on anything
   left in it (testing skill, adopt step 6). CLAUDE.md "How work is checked" names each gate's one command. Then
   the smallest feature the user can try; the product name moves into one code source (the stack's display-name
   setting, else one constant or string resource); CLAUDE.md `## Names` then points there.
9. **Test map:** once the first plan's test gate passes, the testing skill's adopt mode: it writes
   `.claude/tests.json` (targets with their paths, the full command, a budget) and records the first full run. From
   then on: targeted tests while working, the full suite at key gates (Sinter rule `testing`).
10. Commit by pathspec. Then list what was set up, one line each, and run `sessions.py check`: ready only when it
    prints `its coordinator section matches` and `coordinator: <name>, running`. `ok    no coordinator`, or a
    section line missing or saying it differs, = not ready: setup with `--coordinator`, register with
    `--coordinator`, check again.

Kind of project (mix where it spans two):

**Code** (web, desktop, game, tool): the stacks skill's `INDEX.md` picks the stack by realm in step 3; the stack's
entry holds its pieces (gates and layout among them), sessions and tools. `.gitignore` per its kind (step 1's list). A
package it ships (installer, bundle): building it and starting the result is a gate.
Split code by area from the start, one reason to change per file; `testing.py sizes` checks file length.

**Work system / deployment**: project-analysis is the design phase there (need, options, the user's decision):
`docs/design/design.md` = the one-page outline, each section citing the analysis; then project-design, then
production-change for each rollout. Gates are the deployment's own checks: config lint, a test-environment
run, a health check after rollout.

**No code** (documents, records, office outputs, media): git, knowledge, sessions and backup as usual (steps 1, 5-7;
`.gitignore` only for what the work makes). The design document: one page usually. Step 3: the stack from the INDEX's office or media realm. Confidential
data: the private-data skill (a stand-in to build on; the real rows stay on the user's PC). Step 8's gates = the
checker each deliverable's skill names (`check_record.py` for a change record, the website skill's `check.py`, a
stack's review step); no walking skeleton and no test map until a script exists.

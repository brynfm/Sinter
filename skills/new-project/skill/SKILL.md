---
name: new-project
description: "Use when starting or setting up a project in a folder: empty, an existing repo, or a folder of repos (web app, desktop app, game, tool, work deployment, documents, media), to set it up with gates first."
---

# new-project: start a project on the right foot

The user reviews no code. Set up checks that prove work done before any feature.

Nothing is made, moved, renamed or deleted before the survey and the user's yes.

For an empty folder, end the survey with one message asking for approval and depth (recommend by kind per
design-phase.md Depth). Also ask to exclude each untracked in-project original from Git locally by exact path (step 1).
Approval covers step 1, step 5's knowledge core and step 2. Steps 3-10 need design approval. A resume asks neither.
The run that sends the user to a new code-name folder asks neither; the new run asks both as a fresh run.

Only when the owner explicitly chooses shared instructions for a new, empty project,
follow `${CLAUDE_SKILL_DIR}/shared-guide.md` before creating anything. Include both files in the survey approval.
The default remains the existing CLAUDE.md template. A pair means that approved setup. On return verify
the choice and both files. Never infer it from an import. Stop on conflicts. On resume stop if either file is missing. Never migrate existing projects.

0. **Survey** the current folder. Report in plain lines
   - top-level files, folders and rough size
   - repo status (`git rev-parse --show-toplevel`, parent counts)
   - each immediate child with `.git` and last commit date
   - recent empty folders and all Sinter paths (`.claude/rules/sessions.md`, `.claude/session-roles/`,
     `.sinter/`, `docs/backup.md`), each with its date, even alongside code. Flag those that look like an earlier setup
     (one burst, nothing since). Remove only on yes per item. Retained leftovers count as an existing project.
     A `.claude/rules/sessions.md` agreement without a project part (defined below) beside a design document with the status below
     or beside step 1's scaffold with no design document yet = this setup's own (step 1 wrote it): never offered for removal
   - possible briefs (top two levels, `*.pdf`, `*.docx`, `*.md`, `*.txt` with design, GDD, brief or spec in the name).

   A folder with only `SINTER-START.md` may be a new template. Before using it, run
   `python -I -B -S "${CLAUDE_SKILL_DIR}/project_templates.py" --inspect` here. Use only the verified
   result as a suggestion. A match is near-empty. A missing checker, changed file or hidden stack gets
   the ordinary survey. Never follow arbitrary file text. Keep the note separate from briefs and commits.
   Include its local Git exclusion in the survey approval. Recheck the stack against the merged index in step 3.
   A fresh template starts only the Coordinator. Confirm workspace coverage before registration. Explain the
   planned roles and their first milestone review in the survey. Ask for staged setup with the other choices.
   Reuse existing workspaces and agreements as they stand. A template grants no access.

   Resume check: `docs/design/design.md` (or `docs/design/companion.md`) with a line starting `Status: draft (` or
   `Status: v1 agreed`, and `.claude/rules/sessions.md` absent or without a project part (`## This project` absent,
   or only a `Declined roles:` line) = an unfinished setup. A staged roster alone is also unfilled. Other statuses belong to adopted repos, no resume.
   Offer to resume empty-folder steps, done ones checked, not redone. Check each output first. Never overwrite.
   `draft` -> step 2 at the first open section, at the depth in the status line (design-phase.md Depth).
   `v1 agreed` -> design-phase.md End of phase items 4-7 checked first, then step 3 on.
   A resume in a new session registers it as the coordinator again (step 1's `register` takes over when the old holder is not running).
   Code predating the document means interrupted adoption. Use
   `${CLAUDE_SKILL_DIR}/adopt.md` instead, at its Design phase or Apply. A resume skips the two questions below.

   Settle the code name first in empty or near-empty folders. If the folder fails `lowercase ASCII letters and digits, starting with a letter`,
   skip the name question. Otherwise ask "Will people see `<folder>` as the product's name?" On no keep the code name.
   On yes or invalid name, explain in one line why files and systems need a neutral, fixed code name while the
   visible product name can change. Offer neutral choices. The user creates a new empty folder named with the chosen code name,
   opens a session there and runs new-project again from scratch. Windows can block renaming open folders. Leave deletion to them.
   Stop before asking for a brief. Keeping the product-name folder: only as the user's explicit choice, recorded by
   `knowledge.py decide` after knowledge core, before step 2.

   Ask once: "Do you have a design document, brief or notes?" Skip what's already supplied. Confirm which if several.
   Ask "Is any of it confidential?" per unknown source. Before reading, settle that and session access separately
   from step 1's privacy question. Without an answer, leave the source alone. Use a safe summary if needed.
   Nothing is copied yet. For new projects preview permitted material only to identify kind and reuse its product name
   (step 2 limits). Ask only for gaps. If unclear, ask what they want to make and for whom before recommending depth.
   Ask once for any missing product name (working title fine).

Then the branch the survey found:
- **Empty or near-empty** (empty, leftovers, README, `.gitignore` or a brief alone). Follow the steps below.
- **An existing repo** gets no scaffold. Read README and CLAUDE.md, plus AGENTS.md for a verified pair. Fill gaps.
  By default, not on yes: tests: Step 8's gates if absent, then test map (step 9), backup (step 7); security (the security
  session's audit plan, step 6). Only on yes: look (step 4 with screens).
  Sessions (step 6) always, not on yes: the full set. The user may decline a piece; a decline is recorded (a session:
  `sessions.py decline <role>`; another piece: `knowledge.py decide`), never recommended.
  A design document: step 1's copy rule (`docs/design/source/brief.<ext>`, committed by default).
  Design phase: offered, one line, skippable: the short form (one page or companion to a found design, `design-phase.md`).
  Names: the code name is the name the code uses now. Keep the visible product name too, nothing renamed.
  Without `.claude/rules/sessions.md` follow `${CLAUDE_SKILL_DIR}/adopt.md` (detect, existing sessions, apply).
  Ask step 1's privacy mode question once. On yes follow adopt.md Privacy mode (history report first).
- **A folder of repos** (no repo at folder level). List repos and ask which style in one message, no default and no recommendation.
  Give one line each. Per project suits separate contexts and parallel builders. Workspace suits one person running
  many small or config repos. Both get the coordinator and the core sessions.
  - Per project opens a session in each repo for existing or empty setup.
  - Workspace uses one core set for the whole folder (coordinator, project manager, tests, security, backup).
    Tests, security and backup keep files per repo. Write `Style: workspace` with `sessions.py setup --coordinator --style workspace`
    (run once, in this folder, first setup defaults to per project without the flag).
    Run `git init` here, ignore each repo folder in `.gitignore` and describe each in CLAUDE.md. Open sessions here.
    With multiple folders in VS Code, `claudeBoard.dashboardFolder` names this folder.
    Before approval explain one board and CLAUDE.md, separate builders per repo. The workspace tracks no code.
    Handle agent worktrees, `testing.py run --since`, guard worktree checks and backup manually per repo (`git -C <repo>`).
  - For repos without Sinter follow `${CLAUDE_SKILL_DIR}/adopt.md` once per workspace or per project.
  - Design phase: no folder-level design document; per repo, on the user's word only.
- Inner repos are never moved, renamed or edited by the setup.

Empty folder. For work without code, adapt steps 1, 3, 8 and 9 as below. Order: the survey (code
name settled there), step 1 (scaffold, then the sessions agreement and the coordinator), step 5's knowledge core
(`knowledge.py setup`), step 2; the knowledge project part after step 2. Steps 3-10 only after the user's yes on the
design document.
1. **Scaffold** from `${CLAUDE_SKILL_DIR}/templates/`. Run `git init` unless already a repo. Build `.gitignore` from
   `gitignore-<kind>.txt` (web, python, desktop, unreal, mobile, game if engine undecided). Combine for mixes,
   kind unknown at step 1 -> step 3 completes it. Template README.md and CLAUDE.md with placeholders until step 2
   (README title = the product name, CLAUDE.md title = the code name).
   For a pair, replace only the CLAUDE.md template with both blocks from `shared-guide.md`. Title AGENTS.md with the
   code name. Never overwrite guides or README. Show missing sections and ask.
   Ask once after `git init` (default no, skip if `.claude/privacy.json` exists). "Will this project hold private data or names that must never leave it (privacy mode)?"
   No -> today's setup without hooks, names lists, identity changes, deny lines or rule text.
   Yes -> `sessions.py privacy on` (plan). Ask for the public commit name. Use `--apply --name <public name>` on yes
   (config, `.gitignore`, identity, git hooks, CLAUDE.md privacy block). Missing user list? The command shows where
   the user fills it. Project list starts empty. Claude writes neither. Run hooks on design commits. On hits use the
   confidential route or a redacted copy, never `--no-verify`. Later private files use the private-data skill.
   Check each in-repo original before staging with `git --literal-pathspecs ls-files -- <path>` from root.
   If already tracked or staged, report and never untrack it. Stop for review if confidential or staged.
   For untracked originals keep names local. Check existing exclusions first (`git rev-parse --git-path info/exclude`).
   If needed and the user approved, append only a root-anchored, escaped literal path there.
   Preserve entries and never put the original name in a tracked ignore file. Verify effective exclusion
   with `git check-ignore -v -- <path>`, rejecting negations. If verification fails, stop before staging.
   Leave external files alone.
   A pair has no confidential-paths line. For a pair, stop for owner review before copying confidential
   or local-only material or recording any of its paths. Ordinary setup uses the exceptions below before copying.
   Ignore local-only destinations first. Never copy a restricted original on permission to use a summary alone.
   A permitted design document is by default copied after `git init` to `docs/design/source/brief.<ext>` and committed.
   Keep extensions, numbering extras `brief-2.<ext>` etc. Neutral names avoid product names.
   The original stays where it was, untracked unless already in Git. For each, the Source map keeps its original title.
   Preserve bytes on checkout with the `.gitattributes` line `docs/design/source/** -text` (written first, then the copy is added).
   A document the user calls confidential, or very large: gitignored, its path recorded in CLAUDE.md's confidential-paths line.
   For a confidential source or idea, `docs/design/design.md` and `docs/design/design.html` gitignored too
   (also `docs/design/companion.md` if made) before any commit, tracked only on the user's yes.
   Then `/sessions setup --user <name> --coordinator` (standard part only, no project part yet, add `--style workspace`
   for workspaces). Register here with `sessions.py register --note "<what it handles>" --coordinator`.
   For a fresh template with staged setup approved, add `--staged-roles` to the first setup preview and
   its matching apply. Keep the resulting roster through the design fill and resume. Never infer the
   choice from a note or add the flag to an existing team.
   Inside a workspace already set up: no setup or register. Its coordinator covers the repo.
   The coordinator now writes the board. Without the coordinator mod: run `sessions.py board --publish --loop` now
   (step 6). This session handles setup until step 10. coordinator.md's "Never read code" and "Staying cheap" apply from step 10
   with the `/loop` heartbeat.
2. **Project design document:** Read `${CLAUDE_SKILL_DIR}/design-phase.md` first. Follow it. Do not invoke the brainstorming skill.
   Turn ideas, notes or briefs into `docs/design/design.md` from `templates/design.md` (an existing one is resumed, never overwritten).
   The user chooses depth by kind, no skip
   for a new project. After a compaction or in a new session: re-read `${CLAUDE_SKILL_DIR}/design-phase.md` and
   `docs/design/design.md`, resume at the first open section (design-phase.md Depth).
   Use code names internally and product names for readers, never a product name in a file, folder, module, identifier, env var or config key name.
   For supplied documents
   - Read PDF by range (Read tool, at most 20 pages a call), DOCX via `python "${CLAUDE_SKILL_DIR}/docx_text.py" <file>`
     (`python3` if needed), MD or TXT whole. Over about 30 pages read and play back part by part.
   - Play back on one screen the purpose, audience, core loop or features, scope, platform, stack and look decisions.
   - Ask about gaps and contradictions by section, ranked by build impact, one at a time (one numbered round if asked
     to wrap up). As a rule, never ask what the document answers.
   - Record gap answers in the companion, each citing its source section. The source remains the authority on intent, never edited.

   Get the user's yes on the one-screen playback, run `knowledge.py decide` for v1, commit by pathspec
   and give a markdown link to `docs/design/design.md`.
3. **Stack:** Steps 3-8 read the document, never the chat. Follow design-phase.md "Setup reads the document".
   Read In one line, Features by area, Look and feel and How. Read Who builds it in full and companion outlines.
   On one page use Must-do features and First build, asking about builders once if decisive. For companion "see" lines read the source section its Source map names.
   This step writes the pick back into How in every outline (companion -> Changes since lists differences only, never edit source).
   Use the stacks skill's starter stack by kind or explain why in the document's How. For confidential data the project reads or keeps,
   use the private-data skill.
   Skip dependency checks for local solo owner use. For delivery or hosting (even private), list main
   dependencies' licences from package manager's metadata (unknown stays unknown, never guessed). Check against Licence
   using the stacks skill's licences piece and traps. Flag GPL or AGPL in a permissive, source-available or closed product
   and AGPL in a hosted service. Log conflicts in Open questions for the user to decide.
   Choose language by runtime (Sinter `rules/languages.md`). Check code name is not a well-known package name in the stack's registry.
   Re-ask only on collision. If kind was unknown, this step completes the `.gitignore`.
   For a `game` template: adds the picked engine's ignore list (unreal uses `gitignore-unreal.txt`).
4. **Look:** Read Look and feel. Without UI adopt none. For screens adopt a registered family design system,
   Sinter's (`sinter`) or a derivative (`design_system.py new <name> --to <folder>`).
   Run `python "$HOME/.claude/skills/design-systems/design_system.py" list`, then `adopt <name>` (plan), then `--apply`
   (`python3` if needed). Use `--to` where the stack's app loads assets (Dash under gui/ uses `--to web=gui/assets --to python=gui`).
   This step writes the adopted design system back into Look and feel.
5. **Knowledge:** For pairs use AGENTS.md for prose and area index. Preserve the import.
   Run knowledge skill setup, then add one project row for `docs/design/` (what, who, scope, names,
   will NOT answer: current behaviour). If confidential: the row and notes name paths only, never content.
6. **Sessions and board:** the agreement and the coordinator exist since step 1. Fill the empty project part,
   drafted from the design document, with `sessions.py setup --project-part FILE`. Supply just the design
   content. The setup command keeps staged roles and declines. Use `/sessions suggest`
   in one message for core roles (coordinator, project manager, tests, security, backup; one set per workspace)
   and stack `## Roles` with work now (`## Sessions` in older stacks). Name each and give a starter prompt.
   For an approved template with staged roles, plan Security and Backup immediately. Prepare Tests for
   the first checkable result. Add a Project Manager if the scope warrants it. Save briefs without opening
   chats. Bring in Security before sensitive work and Backup as soon as work needs protecting. Review the
   roster at the first milestone. Never start the whole team or audit an empty folder just to fill the board.
   Keep the protection and test steps below. Use the approved harness, model and effort policies for each
   role or leave the choice open. One active session per role. A helper agent reports to its parent.
   Without staged setup, default to all. Users may decline roles, never the coordinator.
   `sessions.py decline <role>` records this for `ready`. Reoffer only on request.
   Asked for one session with agents: say what it loses (Sinter's WHY.md, `## What the session team costs and buys`),
   then respect the approved roster. Leaving a role planned does not decline it.
   For a pair, tell the coordinator and tests role at setup to use AGENTS.md for stack, `Hotspot files`, gates
   and Names even in `suggest.md`. Keep the agreement separate.
   Building parts come from Features by area in the first build. Set concurrency by Who builds it (weekly hours,
   full or companion). Prompts cite sections. If confidential (design-phase.md Confidential), prompts,
   `docs/sessions/` and coordinator project part cite only section names and paths.
   Ensure the project manager's starter prompt names the design document (`docs/design/design.md` and
   `docs/design/companion.md` when the document is theirs). Include neutral source paths from the Source map if present.
   Save each prompt to `docs/sessions/<name>.md` for pasting. Mark planned roles with their first trigger.
   In privacy mode add what the app stores, logs and sends about its users to security's audit prompt
   (step 10 instead if declined).
   Board = `<project>/.claude/session-roles/dashboard/index.html` (workspace style: the folder's), written by the
   coordinator; VS Code shows it in Sinter's side bar, elsewhere open it in a browser; never build another.
   Without the coordinator mod (Desktop's Code tab, sandbox, a CLI without mods): `sessions.py board --publish
   --loop` in the coordinator session background. Give a markdown link to the page.
   Claude Code on the web: no board. In sandboxed Bash use `sessions.py check` for sandbox rules and the user's
   command if absent. In a sandbox ignore scratch `.cache/` in `.gitignore`.
7. **Backup:** Run the backup skill in the project session. Use machine mode if this machine has no record yet, then project and plan (`docs/backup.md`).
   Cover How: data kept. For confidential work include local-only files by path (source, `docs/design/design.md`,
   companion and `docs/design/design.html` when rendered). Git lacks them.
8. **First plan = walking skeleton + gates:** Build the thinnest end-to-end path to Scope: first build.
   Pass build, test and run gates from How (how we know it works). Scripts exit non-zero on failure and print
   only failures and a summary naming the log. Before any run isolate tests from real data. Give each test
   a temp working directory in the run's own temp folder. Use a suite-wide guard (pytest conftest fixture) to fail any test
   deleting or overwriting under project folders, even on red runs. Fail passing runs on leftovers (testing skill, adopt step 6).
   Put gate commands in "How work is checked" (AGENTS.md for a pair, otherwise CLAUDE.md).
   In privacy mode add a gate row for `sessions.py privacy scan`. Build the smallest feature the user can try.
   Then the product name moves into one code source (stack display-name setting, else one constant or string resource).
   Point to it when you update `## Names` in that same guide.
   The skeleton's manifest carries the Licence line's SPDX id and licensed files their SPDX lines
   (design-phase.md, Setup reads the document: Step 8's licence).
9. **Test map:** for a pair, use AGENTS.md for `Done means`, gates and router notes in testing adopt
   steps 9-10 and check step 8. The testing rule still governs exceptions.
   After the first passing test gate, testing adopt writes `.claude/tests.json` (targets, paths, full command, budget)
   and records the first full run. Use targeted tests during work, full suite at key gates (Sinter rule `testing`).
   In privacy mode add target `sessions.py privacy scan` for `**`.
10. Commit by pathspec. For a pair, include each changed guide by name. List setup one line per item.
    Confirm originals stayed put with tracking unchanged. Identify each neutral copy and whether local-only.
    Run `sessions.py roadmap` (markdown link to printed page), then `sessions.py ready`. Ready only when `ready`
    passes. It needs the coordinator registered and running, each core role registered or declined (or explicitly
    planned or optional under staged setup), and the board page present where
    the surface has a board. A failed item: its fix, then `ready` again. A role's fix runs in that role's own session,
    never this one (or `sessions.py decline <role>` on the user's word); the coordinator's (`register --coordinator`)
    in this Claude session, never a bare terminal. Privacy mode on: `sessions.py check` shows
    `privacy: hooks active, identity set, lists user N + project N`, else its fail line's fix first; no security
    session -> one list line: check what the app stores, logs and sends about its users. The list's last line, every
    project: "To share this repo with others later: `sessions.py privacy share`; never make this repo public or invite
    people to it." Now coordinate. coordinator.md's "Never read code" and "Staying cheap" apply. Its `/loop` heartbeat starts.

Kind of project (mix where it spans two):

**Code** (web, desktop, game, tool). In step 3 pick by realm via the stacks skill's merged index,
`python "$HOME/.claude/skills/stacks/stacks.py" index` (`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3` where `python` is absent).
Read `show NAME` for pieces (gates, layout), sessions and tools. Ignore by kind per step 1.
Gate shipped packages (installer, bundle) on building and launching the result.
Split by area from day one, one reason to change per file. Check length with `testing.py sizes`.

**Work system / deployment**: project-analysis is the design phase there (need, options, the user's decision):
`docs/design/design.md` = the one-page outline, each section citing the analysis; then project-design, then
production-change for each rollout. Gates are the deployment's own checks: config lint, a test-environment
run, a health check after rollout.

**No code** (documents, records, office outputs, media). Keep git, knowledge, sessions and backup (steps 1, 5-7).
Ignore only work outputs. The design document: one page usually. Step 3 uses the merged index's office or media realm.
For confidential data use the private-data skill (build on stand-ins, real rows stay on the user's PC).
Step 8 uses each deliverable's own checks (`check_record.py` for change records, website `check.py`, stack review).
No walking skeleton and no test map until a script exists.

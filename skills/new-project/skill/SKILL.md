---
name: new-project
description: "Use when starting or setting up a project in a folder: empty, an existing repo, or a folder of repos (web app, desktop app, game, tool, work deployment, documents, media), to set it up with gates first."
---

# new-project: start a project on the right foot

The user reviews no code, so a project starts with the checks that prove work done, before any feature.

Nothing is made, moved, renamed or deleted before the survey and the user's yes.

Empty-folder yes: asked once, at the survey's end, after its questions, as one message combining the go-ahead and the
depth question (design-phase.md Depth: Claude's recommended depth by kind, from the survey). For an untracked original
inside the project, ask here to exclude its exact local path from Git (step 1). The go-ahead approves step 1, step 5's knowledge core and
step 2 (repo, scaffold, sessions agreement, coordinator, knowledge core, design document). Steps 3-10 wait for the yes
on the design document. A resume asks neither.
The run that sends the user to a new code-name folder asks neither; the new run asks both as a fresh run.

Only when the owner explicitly chooses shared instructions for a new, empty project,
follow `${CLAUDE_SKILL_DIR}/shared-guide.md` before creating anything. Include both files in the survey approval.
The default remains the existing CLAUDE.md template. A pair below means that approved setup or its
verified continuation. Check the original choice and both files on return. Never infer it from an import.
Stop on conflicts. On resume, stop if either file is missing. Never migrate an existing project.

0. **Survey** the folder the session is in, then report it in plain lines:
   - what is there (top level: folders, files, rough size);
   - whether it is a repo (`git rev-parse --show-toplevel`; a parent's repo counts);
   - its inner repos (first level: a child folder holding `.git`), each with its last commit date;
   - leftovers of an earlier setup: recently made empty folders, and every Sinter-made path
     (`.claude/rules/sessions.md`, `.claude/session-roles/`, `.sinter/`, `docs/backup.md`), each with its date, code
     beside it or not. Say which look like an earlier setup (made in one burst, nothing since). Removal per item,
     only on yes. Unremoved, they make the folder read as an existing project. An agreement
     (`.claude/rules/sessions.md`) without a project part (`## This project` absent, or only a `Declined roles:` line)
     beside a design document with the resume
     check's status line, or beside step 1's scaffold with no design document yet, = this setup's own (step 1 wrote it): never offered for removal;
   - candidate design documents (top two levels: `*.pdf`, `*.docx`, `*.md`, `*.txt` with design, GDD, brief or spec in the
     name).

   Resume check: `docs/design/design.md` (or `docs/design/companion.md`) with a line starting `Status: draft (` or
   `Status: v1 agreed`, and `.claude/rules/sessions.md` absent or without a project part (`## This project` absent,
   or only a `Declined roles:` line)
   = an unfinished setup (any other `Status:` line: an adopted repo's own document, no resume). Offer to resume: the
   empty-folder steps, done ones checked, not redone (existing files never overwritten); `draft` -> step 2 at the
   first open section, at the depth in the status line (both defined in design-phase.md Depth);
   `v1 agreed` -> design-phase.md End of phase items 4-7 checked first, then step 3 on; each step checks its own
   output first. A resume in a new session registers it as the coordinator again (step 1's `register` line; it takes over
   when the old holder is not running). Code older than the document (an adopt that stopped):
   `${CLAUDE_SKILL_DIR}/adopt.md` instead, at its Design phase or Apply. A resume skips the two questions below.

   Code name first, empty or near-empty folder. If the folder fails the rule
   `lowercase ASCII letters and digits, starting with a letter`, skip the name question and offer a new folder.
   Otherwise ask "Will people see `<folder>` as the product's name?" No means keep it as the code name.
   Yes or invalid folder: one plain line why a project has two names (the code name in files and systems, neutral and fixed;
   the product name people see, free to change), a few neutral candidates, then `the user makes a new empty folder
   named with the chosen code name`, opens a session there and `runs new-project again` (Windows cannot rename a folder
   a session has open; the old one is theirs to delete). Tell them setup starts fresh there.
   Stop before asking for a brief. Keeping the product-name folder: only as the
   user's explicit choice, recorded by `knowledge.py decide` once the knowledge core exists (before step 2).

   Ask once: "Do you have a design document, brief or notes?" Skip what was already supplied. If several
   candidates exist, confirm which to use. Ask "Is any of it confidential?" for each unknown source. Before reading
   it, settle that answer and whether this session may see it. Without an answer, leave the source alone.
   Use a safe summary if needed. Nothing is copied yet. This is separate from step 1's project privacy question.
   For a new project, preview only enough of the permitted brief or summary to identify the kind and reuse its
   product name (step 2's reading limits apply). Ask only for missing
   details. If the kind is unclear, ask what they want to make and for whom before recommending depth.
   Ask for a missing product name once (a working title is fine).

Then the branch the survey found:
- **Empty or near-empty** (nothing, or only leftovers, a README, a `.gitignore` or a brief alone): the steps below.
- **An existing repo**: no scaffold. Read its README and CLAUDE.md, plus AGENTS.md for a verified pair, then set up what is missing. By default, not on
  yes: tests: step 8's gates where none exist, then the test map (step 9); backup (step 7); security (the security
  session's audit plan, step 6). Only on yes: look (step 4, a repo with screens).
  Sessions (step 6) always, not on yes: the full set. The user may decline a piece; a decline is recorded (a session:
  `sessions.py decline <role>`; another piece: `knowledge.py decide`), never recommended.
  A design document: step 1's copy rule (`docs/design/source/brief.<ext>`, committed by default).
  Design phase: offered, one line, skippable: the short form (one page, or a companion for a found design document;
  `design-phase.md`). Names: the code name is the name the code uses now, the product name what users see now;
  nothing renamed.
  A repo not made with Sinter (no `.claude/rules/sessions.md`): `${CLAUDE_SKILL_DIR}/adopt.md` has the detect, existing-session and apply steps.
  Step 1's privacy mode question, once; yes -> adopt.md's Privacy mode section (a history report first).
- **A folder of repos**, not itself a repo: list the repos and ask which style, one message, no default and no
  recommendation. One plain line each: Per project, for development that needs its own context and parallel
  builders. Workspace, for many small or configuration repos run by one person. Both get the coordinator and the
  core sessions.
  - Per project: a session in each repo, each set up as an existing repo (or an empty one).
  - Workspace: one core set for the whole folder (coordinator, project manager, tests, security, backup); tests,
    security and backup keep their files in each repo. Sessions set up in this folder write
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
name settled there), step 1 (scaffold, then the sessions agreement and the coordinator), step 5's knowledge core
(`knowledge.py setup`), step 2; the knowledge project part after step 2. Steps 3-10 only after the user's yes on the
design document.
1. **Scaffold** (templates in `${CLAUDE_SKILL_DIR}/templates/`): `git init` unless already a repo; `.gitignore` from
   `gitignore-<kind>.txt` (web, python, desktop, unreal, mobile, game = engine undecided, step 3 adds the
   engine's; combine when the project mixes them; kind unknown at step 1 -> step 3 completes it); `README.md` and
   `CLAUDE.md` from their templates, placeholders left for step 2 (README title = the product name, CLAUDE.md title =
   the code name). For a pair, replace only the CLAUDE.md template with both blocks from `shared-guide.md`.
   Use the code name as the AGENTS.md title. Never overwrite existing guides or README. Show missing sections and ask.
   Privacy, one question after `git init`, default no (`.claude/privacy.json` present: not asked): "Will this project
   hold private data or names that must never leave it (privacy mode)?" No -> today's setup: no hooks, names lists,
   identity change, deny lines or rule text. Yes -> `sessions.py privacy on` (plan), then `--apply --name <public name>` on yes
   (the public name its commits carry: asked): config, `.gitignore` lines, repo identity, git hooks, CLAUDE.md's
   privacy block. User names list missing -> the user fills it (`on` shows its path); project list starts empty;
   Claude writes neither. Mode on: the design document's commit below runs the hooks; a hit -> the confidential route
   or a redacted copy, never `--no-verify`. A private file later -> the private-data skill.
   For each original inside the repo, check before staging. Run `git --literal-pathspecs ls-files -- <path>`
   from the root so brackets in the name cannot match a sibling. If already tracked or staged, report it and
   never untrack it. Stop for review if confidential or staged. For an untracked original, keep its name local. Use
   `git rev-parse --git-path info/exclude` to find the local exclude file. Check existing exclusions first.
   If needed and the user approved, append only a root-anchored, escaped literal path there. Preserve entries and
   never put the original name in a tracked ignore file. Verify `git check-ignore -v -- <path>` shows an
   effective exclusion, never a negation. If verification fails, stop before staging. Leave external files alone.
   A pair has no confidential-paths line. If a source or idea needs the confidential or local-only route,
   stop for owner review before copying it or recording any path. The following exceptions are for ordinary setup.
   Apply the confidential and size exceptions below before copying. Ignore local-only destinations first.
   Never copy a restricted original on permission to use a summary alone.
   A permitted design document, by default: copied after
   `git init` to `docs/design/source/brief.<ext>` and committed (a neutral name, its own extension, `brief-2.<ext>`
   and on for more: the user's file name may hold the product name; the Source map keeps its original title), with
   the `.gitattributes` line `docs/design/source/** -text` (written first, then the copy is added: git keeps it byte-identical on checkout). The original
   stays where it was, untracked unless already in Git; step 10's list says so. One the user calls confidential, or very large:
   gitignored, its path recorded in CLAUDE.md's confidential-paths line.
   Confidential (that source, or an idea the user calls confidential):
   `docs/design/design.md` and `docs/design/design.html` gitignored too (and `docs/design/companion.md` when made),
   before any commit; tracked only on the user's yes.
   Then sessions, the standard part only: `/sessions setup --user <name> --coordinator` (`--style workspace` on that
   branch; no project part yet), and this session registers as the coordinator: `sessions.py register --note "<what
   it handles>" --coordinator`. From here the coordinator writes the board. A repo inside a workspace already set up:
   no setup, no register (setup refuses): the folder's coordinator covers it. Without the coordinator mod: run
   `sessions.py board --publish --loop` now (step 6's board paragraph). Until step 10 this session does the setup work;
   coordinator.md's "Never read code" and "Staying cheap" apply from step 10, and its `/loop` heartbeat starts there.
2. **Project design document:** `${CLAUDE_SKILL_DIR}/design-phase.md` runs the phase (read it first). Do not invoke
   the brainstorming skill. Input = the user's idea, a brief, notes or a document; output = `docs/design/design.md`
   from `templates/design.md` (an existing one is resumed, never overwritten). Depth by kind, the user picks; no skip
   for a new project. After a compaction or in a new session: re-read `${CLAUDE_SKILL_DIR}/design-phase.md` and
   `docs/design/design.md`, resume at the first open section (design-phase.md Depth).
   Names: the code name in files and systems, the product
   name where people read it; never a product name in a file, folder, module, identifier, env var or config key name.
   With a brought document:
   - read it: PDF by page ranges (Read tool, at most 20 pages a call); DOCX as text,
     `python "${CLAUDE_SKILL_DIR}/docx_text.py" <file>` (`python3` where `python` is absent); MD or TXT whole. Over
     about 30 pages: read and play back part by part;
   - play it back on one screen: what it is, who it is for, core loop or features, scope, platform; what it already
     decides on stack and look;
   - its gaps and contradictions, each with its section, ranked by build impact, asked one at a time (one numbered
     round when the user asked to wrap up); never ask what the document answers;
   - the companion holds the gap answers, each citing its source section; the document is the authority on intent,
     never edited.

   Ends with the user's yes on the one-screen playback, then `knowledge.py decide` (the document at v1), commit by
   pathspec, and a markdown link to `docs/design/design.md` for the user.
3. **Stack:** Steps 3-8 read the document, never the chat. Read In one line, Features by area (one page: Must-do features), Look
   and feel and How; the rest per design-phase.md "Setup reads the document" (one page: Must-do features, First
   build; companion: a "see" line -> the source section its Source map names). Reads the document's How and Who
   builds it (full or companion; one page: ask once if it would change the pick) and writes the pick back into How, every outline
   (the source never edited; companion -> Changes since lists only what differs from the source).
   The stacks skill: a starter stack for this kind of app, or the document's How says why not.
   For confidential data the project reads or keeps, use the private-data skill.
   Skip the dependency check for local use by the owner alone. If delivered to others or hosted (private too), list the main dependencies' licences from the package manager's metadata
   (unknown stays unknown, never guessed) and flag copyleft against the document's Licence line: GPL or AGPL in a
   permissive, source-available or closed product, AGPL in a hosted service (the stacks skill's licences piece, its
   traps); a clash ->
   Open questions, the user decides.
   Language by the Languages rule (Sinter `rules/languages.md`): where the code runs decides. Code name: not a
   well-known package name in the stack's registry, re-asked only on a clash. Kind unknown at step 1: completes the
   `.gitignore`;
   a `game` template: adds the picked engine's ignore list (unreal: `gitignore-unreal.txt`).
4. **Look:** reads Look and feel; a project with screens: adopt a design system: a family one (registered on this machine), Sinter's
   (`sinter`), or its own started from Sinter's (`design_system.py new <name> --to <folder>`); none for a project
   without UI. `python "$HOME/.claude/skills/design-systems/design_system.py" list`, then `adopt <name>` (plan),
   then `--apply` (`python3` where `python` is absent); `--to` where the stack's app loads assets (Dash under gui/:
   `--to web=gui/assets --to python=gui`); writes the adopted design system back into Look and feel.
5. **Knowledge:** for a pair, read AGENTS.md for project prose and the area index. Leave the import alone.
   Run the knowledge skill's setup mode, then the project
   part: one row `docs/design/` (what, who, scope, names; will NOT answer: current behaviour);
   confidential: the row and notes name paths only, never content.
6. **Sessions and board:** the agreement and the coordinator exist since step 1. Now the project part, drafted from
   the design document: `sessions.py setup --project-part FILE` (first fill of an empty project part). Then `/sessions
   suggest`, in one message: the core roles (coordinator, project manager, tests, security, backup; workspace
   style: one set for the folder) plus the stack's `## Roles` with work now (`## Sessions` in older stacks). Give each a name and
   starter prompt. The default is all of them; no "one session with agents", "start small" or "later" for a core
   role. The user may decline a role, never the coordinator: `sessions.py decline <role>` records it; `ready` shows
   it; never offered again unless the user asks. Asked for one session with agents: say what it loses (the README
   section named next), then set up the full set unless they decline.
   For a pair, tell the coordinator and tests role in their setup context to use AGENTS.md for the stack,
   `Hotspot files`, gates and Names, including when following `suggest.md`. Keep the agreement separate.
   Why a team of sessions: Sinter's WHY.md, `## What the session team costs and buys`.
   Building parts come from Features by area in the first build; how many run at once: Who builds it (hours a
   week; full or companion); starter prompts cite sections; confidential (design-phase.md Confidential): the starter prompts,
   `docs/sessions/` and the coordinator's project part cite section names and paths, never the document's content;
   the project manager's starter prompt names the design document
   (`docs/design/design.md`, and the companion `docs/design/companion.md` when the document is theirs). Include the neutral source paths
   from the Source map when present. Each starter prompt also goes in
   `docs/sessions/<name>.md`: the user pastes it from the file.
   Privacy mode on: the security session's starter prompt (its audit plan) adds what the app stores, logs and sends
   about its users; security declined -> step 10 says it in one line instead.
   Board = `<project>/.claude/session-roles/dashboard/index.html` (workspace style: the folder's), written by the
   coordinator; VS Code shows it in Sinter's side bar, elsewhere open it in a browser; never build another.
   Without the coordinator mod (Desktop's Code tab, sandbox, a CLI without mods): `sessions.py board --publish
   --loop`, a background command in the coordinator's session, writes it; give the user a markdown link to the page.
   Claude Code on the web: no board. In a sandboxed Bash, `sessions.py check` says whether Sinter's sandbox rules are
   installed, and gives the user's command when not. Sandboxed: `.cache/` in `.gitignore` (the rules' scratch folder).
7. **Backup:** the backup skill: machine mode when this machine has no record yet, then project and plan modes
   (`docs/backup.md`), run by the project's session. What it covers: How: data kept; confidential: the local-only
   (gitignored) design files by path (`docs/design/design.md`, the source, the companion and `docs/design/design.html` when rendered): git does not hold them.
8. **First plan = walking skeleton + gates:** the thinnest end-to-end path (the target = the document's Scope: first
   build) plus gate scripts (build, test, run check; from How: how we know it works) that exit non-zero on failure, print only failures and a summary naming their log, and pass. The test
   gate keeps every test off the project's real data: a temp folder as each test's working directory and a
   suite-wide guard (pytest: a conftest fixture) failing any test that deletes or overwrites under the project's
   folders (a red run executes the bug). The temp folder is the run's own and a passing run fails on anything
   left in it (testing skill, adopt step 6). Put each gate command in "How work is checked"
   (AGENTS.md for a pair, otherwise CLAUDE.md). Privacy mode on: a row for the privacy gate, `sessions.py privacy scan`. Then
   the smallest feature the user can try; the product name moves into one code source (the stack's display-name
   setting, else one constant or string resource); update `## Names` in that same guide to point there.
   The skeleton's manifest carries the Licence line's SPDX id and licensed files their SPDX lines
   (design-phase.md, Setup reads the document: Step 8's licence).
9. **Test map:** for a pair, use AGENTS.md for `Done means`, gates and router notes in testing adopt
   steps 9-10 and check step 8. The testing rule still governs exceptions.
   Once the first plan's test gate passes, the testing skill's adopt mode writes
   `.claude/tests.json` (targets with their paths, the full command, a budget) and records the first full run. From
   then on: targeted tests while working, the full suite at key gates (Sinter rule `testing`). Privacy mode on: a
   target running `sessions.py privacy scan`, paths `**`.
10. Commit by pathspec. For a pair, include each changed guide by name. Then list what was set up, one line each (a brought document: its original stays where it
    was, with its tracking unchanged. Identify the neutral copy and whether it is local-only); run `sessions.py roadmap` (the project's roadmap
    page; give the user a markdown link to the path it prints) and `sessions.py ready`. Ready only when `ready`
    passes: coordinator registered and running, each core role registered or declined, the board page present where
    the surface has a board. A failed item: its fix, then `ready` again. A role's fix runs in that role's own session,
    never this one (or `sessions.py decline <role>` on the user's word); the coordinator's (`register --coordinator`)
    in this Claude session, never a bare terminal. Privacy mode on: `sessions.py check` shows
    `privacy: hooks active, identity set, lists user N + project N`, else its fail line's fix first; no security
    session -> one list line: check what the app stores, logs and sends about its users. The list's last line, every
    project: "To share this repo with others later: `sessions.py privacy share`; never make this repo public or invite
    people to it." From here this session works as the coordinator: coordinator.md's "Never read code" and "Staying cheap" apply, and its `/loop`
    heartbeat starts.

Kind of project (mix where it spans two):

**Code** (web, desktop, game, tool): the stacks skill's merged index (`python "$HOME/.claude/skills/stacks/stacks.py" index`
(`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3` where `python` is absent)) picks the stack by realm in step 3, `show NAME` reads it; the stack's
entry holds its pieces (gates and layout among them), sessions and tools. `.gitignore` per its kind (step 1's list). A
package it ships (installer, bundle): building it and starting the result is a gate.
Split code by area from the start, one reason to change per file; `testing.py sizes` checks file length.

**Work system / deployment**: project-analysis is the design phase there (need, options, the user's decision):
`docs/design/design.md` = the one-page outline, each section citing the analysis; then project-design, then
production-change for each rollout. Gates are the deployment's own checks: config lint, a test-environment
run, a health check after rollout.

**No code** (documents, records, office outputs, media): git, knowledge, sessions and backup as usual (steps 1, 5-7;
`.gitignore` only for what the work makes). The design document: one page usually. Step 3: the stack from the merged index's office or media realm. Confidential
data: the private-data skill (a stand-in to build on; the real rows stay on the user's PC). Step 8's gates = the
checker each deliverable's skill names (`check_record.py` for a change record, the website skill's `check.py`, a
stack's review step); no walking skeleton and no test map until a script exists.

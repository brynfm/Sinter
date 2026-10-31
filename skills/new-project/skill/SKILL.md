---
name: new-project
description: Use when starting or setting up a project in a folder: empty, an existing repo, or a folder of repos (web app, desktop app, game, tool, work deployment), to set it up with gates first.
---

# new-project: start a project on the right foot

The user reviews no code, so a project starts with the checks that prove work done, before any feature.

Nothing is made, moved, renamed or deleted before the survey and the user's yes.

0. **Survey** the folder the session is in, then report it in plain lines:
   - what is there (top level: folders, files, rough size);
   - whether it is a repo (`git rev-parse --show-toplevel`; a parent's repo counts);
   - its inner repos (first level: a child folder holding `.git`), each with its last commit date;
   - leftovers of an earlier setup: recently made empty folders, and every CIDE-made path
     (`.claude/rules/sessions.md`, `.claude/session-roles/`, `.cide/`, `docs/backup.md`), each with its date, code
     beside it or not. Say which look like an earlier setup (made in one burst, nothing since). Removal per item,
     only on yes. Unremoved, they make the folder read as an existing project.

Then the branch the survey found:
- **Empty or near-empty** (nothing, or only leftovers, a README, a `.gitignore`): the steps below.
- **An existing repo**: no scaffold. Read its README and CLAUDE.md, then propose only the missing parts, each on
  yes: sessions (step 5), backup (step 6), test map (step 8, once it has a test command).
- **A folder of repos**, not itself a repo: list the repos and offer two shapes, one message, recommend the first.
  - Per-project (default): a session in each repo, each set up as an existing repo (or an empty one).
  - Workspace: `git init` here; `.gitignore` lists each inner repo folder; CLAUDE.md names the repos and what each
    is. Sessions open here, and `claudeBoard.dashboardFolder` (VS Code setting) names this folder when VS Code holds
    several. Costs, said before the yes: the workspace repo tracks no code, so agent worktrees,
    `testing.py run --since`, the guard's worktree checks and backup all work per inner repo, by hand
    (`git -C <repo>`), as one session working across two repos does today. Recommend it only for one board and
    one CLAUDE.md over repos that each still get their own building sessions.
- Inner repos are never moved, renamed or edited by the setup.

Steps for an empty folder, in order:
1. **Scaffold** (templates in `${CLAUDE_SKILL_DIR}/templates/`): `git init` unless already a repo; `.gitignore` from
   `gitignore-<kind>.txt` (web, python, desktop, unreal; combine when the project mixes them); `README.md` and
   `CLAUDE.md` from their templates, placeholders left for step 2. An existing README or CLAUDE.md is never
   overwritten: show which template sections it lacks, ask.
2. **What it is:** superpowers:brainstorming: what it is, who uses it, the smallest thing the user can try. Its
   spec lands in this repo's `docs/`. Fill CLAUDE.md "What it is" and the README from it.
3. **Stack:** the stacks skill: a starter stack for this kind of app, or the spec says why not. Language by the
   Languages rule (CIDE `rules/languages.md`): where the code runs decides.
4. **Knowledge:** the knowledge skill's setup mode (`knowledge.py setup`, then the project part).
5. **Sessions:** `/sessions setup --user <name>` (needs the git repo from step 1), its project part drafted from
   CLAUDE.md and README; one session. The stack's `## Sessions` map: show it once; roles open as their work arrives
   (`/sessions suggest`). A coordinator only once ~3+ sessions have steady work. Then `sessions.py
   check`: in a sandboxed Bash it says whether CIDE's sandbox rules are installed, and gives the user's command when
   not. Sandboxed: `.cache/` in `.gitignore` (the rules' scratch folder).
6. **Backup:** the backup skill: machine mode when this machine has no record yet, then project and plan modes
   (`docs/backup.md`), run by the project's session.
7. **First plan = walking skeleton + gates:** the thinnest end-to-end path plus gate scripts (build, test, run
   check) that exit non-zero on failure, print only failures and a summary naming their log, and pass. The test
   gate keeps every test off the project's real data: a temp folder as each test's working directory and a
   suite-wide guard (pytest: a conftest fixture) failing any test that deletes or overwrites under the project's
   folders (a red run executes the bug; j512). The temp folder is the run's own and a passing run fails on anything
   left in it (testing skill, adopt step 6). CLAUDE.md "How work is checked" names each gate's one command. Then
   the smallest feature the user can try.
8. **Test map:** once the first plan's test gate passes, the testing skill's adopt mode: it writes
   `.claude/tests.json` (targets with their paths, the full command, a budget) and records the first full run. From
   then on: targeted tests while working, the full suite at key gates (CIDE rule `testing`).
9. Commit by pathspec.

Per type (mix where a project spans two):

**Web site / web app**: a stack from the stacks skill (a local data app: `local-data-web-app`, Python and Dash; a
public site: `public-web-site`, TypeScript). Gates: typecheck or lint, unit tests, end-to-end against the running
app, a run check (starts, serves the home page, exits clean); each gate's tool comes from the stack's pieces.
`.gitignore`: web, plus python for a Python stack.

**Desktop app**: the host decides the language (a Windows-only UI: its native stack; cross-platform: what the user
knows that ships there). The stacks skill's `local-desktop-app` holds the one proven pattern (a local web app in
the browser) and the gap. Packaging, when it ships one, is a gate: the installer or bundle builds and starts.
`.gitignore`: desktop, plus python or web for its stack.

**Game (Unreal)**: stack `unreal-multiplayer-game` (stacks skill). Game code in plugins, one per system, the project's `Source/` as glue; all logic in C++,
Blueprint only for materials, effects and data-only subclasses; tuning in CSV DataTables or `.ini`, never in binary
assets; gate scripts (build, automation tests, a dedicated-server run with clients) with exit codes and logs; a
launcher engine builds Editor and Game targets only (server targets need a source engine). `.gitignore`: unreal;
binary assets through Git LFS.

**Work system / deployment**: start at project-analysis (need, options, the user's decision), then project-design,
then production-change for each rollout. Gates are the deployment's own checks: config lint, a test-environment
run, a health check after rollout.

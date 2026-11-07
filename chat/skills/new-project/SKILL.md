# new-project: start a project on the right foot

The user reviews no code, so a project starts with the checks that prove work done, before any feature. Nothing is
made, moved, renamed or deleted before the user's yes.

Order, whatever the surface:
1. **What it is:** the brainstorming skill: what it is, who uses it, the smallest thing the user can try.
2. **Stack:** the stacks skill: a starter stack for this kind of app, or the design says why not.
3. **Scaffold** from the templates (`<skill folder>/templates/`, `<skill folder>` = the folder this file was read
   from): `.gitignore` from `gitignore-<kind>.txt` (web, python, desktop, unreal; combine when the project mixes
   them); `README.md` and `CLAUDE.md` from their templates, placeholders filled from step 1. An existing README or
   CLAUDE.md is never overwritten: show which template sections it lacks, ask.
4. **First plan = walking skeleton + gates:** the thinnest end-to-end path plus gate scripts (build, test, run check)
   that exit non-zero on failure, print only failures and a summary naming their log, and pass. The test gate keeps
   every test off the project's real data: a temp folder as each test's working directory and a suite-wide guard
   (pytest: a conftest fixture) failing any test that deletes or overwrites under the project's folders (a red run
   executes the bug). The temp folder is the run's own, and a passing run fails on anything left in it (the testing
   skill's adopt mode, step 6). The CLAUDE.md gates table names each gate's one command. Then the smallest feature the user
   can try.

Per type (mix where a project spans two):
- **Web site / web app:** gates: typecheck or lint, unit tests, end-to-end against the running app, a run check
  (starts, serves the home page, exits clean); each gate's tool from the stack's pieces. `.gitignore`: web, plus
  python for a Python stack.
- **Desktop app:** the host decides the language. Packaging, when it ships one, is a gate: the installer or bundle
  builds and starts. `.gitignore`: desktop, plus python or web for its stack.
- **Game (Unreal):** game code in plugins, one per system; logic in C++; tuning in CSV DataTables or `.ini`, never in
  binary assets; gate scripts (build, automation tests, a dedicated-server run with clients). `.gitignore`: unreal;
  binary assets through Git LFS.
- **Work system / deployment:** start at the project-analysis skill (need, options, the user's decision), then the
  project-design skill, then the production-change skill for each rollout. Gates are the deployment's own checks:
  config lint, a test-environment run, a health check after rollout.

## In chat

No repository here: build the scaffold in the sandbox and hand it over as one zip in the outputs folder.

- Steps 1 and 2 as above, in the conversation.
- Make the project folder in the sandbox: every template filled (step 3), and the walking skeleton's files with
  their gate scripts. Run what the sandbox can run (the gate scripts, the tests) and report each result; what it
  cannot run is unverified.
- Zip the folder into the outputs folder and name it in the reply, with the first commands the user runs after
  unzipping (`git init`, the gates).

## In Claude Code

In a cloud session the folder is a git clone already: no `git init`. A local folder that is not a repo yet: `git init` on the user's yes.

- Look first: an empty or near-empty repo (a README, a `.gitignore`) takes every step; an existing one gets no
  scaffold: read its README and CLAUDE.md, then propose only the missing parts, each on yes.
- After the scaffold: the knowledge skill's setup mode (its `setup` command, then the project part).
- Once the first plan's test gate passes: the testing skill's adopt mode writes `.claude/tests.json` (targets, the full
  command, a budget) and records the first full run. From then on: targeted tests while working (the testing skill's
  `run --since <BASE>`), the full suite at key gates.
- Commit by pathspec and push the working branch: the machine may be thrown away when the session ends.

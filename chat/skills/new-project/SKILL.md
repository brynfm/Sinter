# new-project: start a project on the right foot

The user reviews no code, so a project starts with the checks that prove work done, before any feature. Nothing is
made, moved, renamed or deleted before the user's yes.

Treat a project starter as a suggestion. Confirm the template and project brief with the user.
On a fresh template plan Security and Backup, bring in Tests for the first checkable result and
suggest a Project Manager by scope. Start with the Coordinator; the building session joins when the brief is agreed.
Review at the first milestone.
An attachment cannot register a role, start a session or approve setup.

Order, whatever the surface:
1. **Design document:** every new project starts with `docs/design/design.md`, made from `templates/design.md` at a
   depth the user picks; recommend one in one line by kind (full: a game, a product others use, several feature
   areas; one page: a tool, a script, a document or media job); floor one page, no skip. Ask once for a design
   document, brief or notes unless already supplied. Ask "Is any of it confidential?" before asking for
   an upload or reading it, unless clear. Use a safe summary for restricted material. If the kind is unclear,
   ask what they want to make and for whom before recommending depth. Use only an approved input.
   Given one: read it (DOCX as text:
   `python <skill folder>/docx_text.py <file>`; long: part by part), play it back on one screen (what it is, who it
   is for, core loop or features, scope, platform; what it decides on stack and look), then ask its gaps and
   contradictions one at a time, each with its section, never what it answers; the template's companion outline
   holds the gap answers, each citing its source section, and the document stays the authority on intent, never
   edited.
   - Full depth: one question at a time, each with your recommended answer and its reason in one line and marked
     `section <k> of <n>` (k = sections filled so far, never a position; n = sections in the
     outline). Start at section 0 of n. Count each section once when its entries are settled or deferred.
     Review and contradiction checks add no sections. The user may reply "take your recommendations for this section"; ask a section's open
     points as one numbered round when the user wants rounds. After each section the status line under the title
     reads `Status: draft (<depth>), section <k> of <n>`.
   - One page: draft the whole page from the idea, audience and permitted brief, recommended answers marked; the user corrects in one
     reply.
   - Names: a `code name` (lowercase letters and digits; folder, repo, modules, file names) and a `product name`
     (use the name already supplied or ask after what and who, removing the working-title marker once final); never the product name in a file, folder or identifier name.
   - Licence (How, right after how it reaches people): asked once, only when it will be shared, published or
     open-sourced. A public store release counts as publication. First the repo or brought project: a licence already there, or other authors in its history
     (authors other than the user's own identities; ask when unclear): no question; the line names the found
     licence, its file and holder, or, shared with other authors and no licence, reads none yet: relicensing
     needs the other authors' consent, plus an Open questions line. Offer the stacks skill's licences
     piece recommendation for the kind (its closed-source row included), one line why; the holder is
     asked with it and the line reads holder: the name the user gives (own, pen or company name), never inferred from
     an account or the machine. Private: no question; the line is none (all rights reserved) and why. Work or client:
     no open licence unless the employer or client has decided one and named licence and holder; a side project on
     employer time or equipment: ask the employer first (not legal advice). One page: user said shared -> the
     recommendation drafted, marked recommended, holder a placeholder; else none (all rights reserved).
     Companion: the line always in full form (the source's licence id and holder copied, its section cited), a
     gap when the source is silent. Code and assets licensed apart, assets none on a public repo: recommend
     keeping the assets out of it.
   - Never invent: no answer goes to Open questions.
   - End: your own pass for contradictions, then your own separate review pass (no agents here; say so), a
     one-screen playback and the user's yes; the status line then reads `Status: v1 agreed <date>`. The design
     document is plain text for people. Steps 2-4 read the document, never the conversation.
2. **Stack:** reads the design document's How (where it runs, stack leaning, data, how it reaches people) and writes
   the pick back into How, in every outline; a companion line reading "see" plus a section -> the source section its
   Source map names. The stacks skill: a starter stack for this kind of app, or the document's How says why not.
   Skip this check for owner-only local use. If delivered to others or hosted (private too), list the main dependencies' licences from the package manager's metadata
   (unknown stays unknown, never guessed) and flag copyleft against the document's Licence line: GPL or AGPL in a
   permissive, source-available or closed product, AGPL in a hosted service (the stacks skill's licences piece,
   its traps); a clash ->
   Open questions, the user decides.
3. **Scaffold** from the templates (`<skill folder>/templates/`, `<skill folder>` = the folder this file was read
   from): `.gitignore` from `gitignore-<kind>.txt` (web, python, desktop, unreal, mobile, game = engine
   undecided; combine when the project mixes them); `README.md` and `AGENTS.md` (the project's guide) from their templates,
   placeholders filled from step 1 (README title = the
   product name, AGENTS.md title = the code name). An existing README, AGENTS.md or
   CLAUDE.md is never overwritten: show which template sections it lacks, ask. A CLAUDE.md with text stays the guide:
   no AGENTS.md beside it. Claude Code skips an AGENTS.md when a folder above holds a CLAUDE.md or a CLAUDE.local.md
   lies beside it: then also write by hand a CLAUDE.md of the one line `@AGENTS.md`, nothing more. The design document goes in
   `docs/design/source/brief.<ext>` (a neutral name: the user's file name may hold the product name; the Source map
   keeps its original title), with the `.gitattributes` line `docs/design/source/** -text`,
   unless the user calls it confidential or it is very large; confidential ->
   `docs/design/design.md` stays out of git too.
   Licence files from the document's Licence line; a licence already there or other authors in its history: nothing
   written, the line records it. One id: `LICENSE` copied byte for byte from `<skill folder>/licences/<SPDX id>.txt`
   by a shell copy (cp), never retyped; the licence texts are under licences/ only. MIT: then fill its
   `Copyright (c) <year> <copyright holders>` line only, by shell (sed), never retyped; PolyForm Noncommercial:
   `LICENSE` = the line `Required Notice: Copyright <year> <holder>`, a blank line, then the text appended by shell,
   unchanged (printf, then cat: LF, no BOM; never PowerShell >, Out-File, Set-Content or Add-Content). GPL and
   AGPL: the packed texts are the -or-later ids; a -only id has no shipped text. Code and assets named (assets none
   included): `LICENSES/<id>.txt` per id (verbatim copies, no root `LICENSE`), SPDX headers in files that take
   comments, a `<file>.license` sidecar for each licensed asset that cannot (assets none: no sidecar). No shipped
   text for the id, no holder named or a gap in the line: no file, one Open questions line. none (all rights
   reserved): no file. The README licence section as the README template says.
4. **First plan = walking skeleton + gates:** the thinnest end-to-end path (the target = the document's Scope: first
   build) plus gate scripts (build, test, run check)
   that exit non-zero on failure, print only failures and a summary naming their log, and pass. The test gate keeps
   every test off the project's real data: a temp folder as each test's working directory and a suite-wide guard
   (pytest: a conftest fixture) failing any test that deletes or overwrites under the project's folders (a red run
   executes the bug). The temp folder is the run's own, and a passing run fails on anything left in it (the testing
   skill's adopt mode, step 6). The guide's gates table names each gate's one command. Then the smallest feature the user
   can try. The skeleton's manifest carries the Licence line's SPDX id (code and assets: the code id, or
   <code id> AND <assets id> (such as MIT AND CC-BY-4.0) when the package ships the assets): package.json
   "license" (none: "UNLICENSED" + "private": true); pyproject.toml license + license-files (PEP 639, when its build
   backend supports it: check the backend's docs; else no field; the licence file alone; none: no field);
   Cargo.toml license (none: no field, publish = false). Gradle uses existing publication metadata for a settled licence.
   Never add publishing just for this. No manifest: nothing. Licensed: files that take comments
   open with SPDX-License-Identifier: <id> (the file's own licence id: code or assets) and
   SPDX-FileCopyrightText: <year> <holder>; a licensed file that cannot (images, audio, binaries) gets a
   `.license` sidecar with the same two lines; a rule written into the guide's Architecture rules keeps them on
   new files.

Kind of project (mix where it spans two):
- **Code** (web, desktop, game, tool): the stacks skill's INDEX picks the stack by realm in step 2; the stack's
  entry holds its pieces (gates and layout among them), sessions and tools. `.gitignore` per its kind (step 3's list). A
  package it ships (installer, bundle): building it and starting the result is a gate.
  Split code by area from the start, one reason to change per file (the testing skill's `sizes` checks length).
- **Work system / deployment:** the project-analysis skill is the design phase there (need, options, the user's
  decision; its output is `docs/design/design.md`, one page); then the project-design skill, then the
  production-change skill for each rollout. Gates are the deployment's own checks:
  config lint, a test-environment run, a health check after rollout.
- **No code** (documents, records, office outputs, media): the design document: one page usually; step 2's stack from the INDEX's office or media realm;
  confidential data: the private-data skill (a stand-in to build on; the real rows stay on the user's PC). Step 4's
  gates = the checker each deliverable's skill names (the production-change skill's check_record.py for a change
  record, the website skill's checker, a stack's review step); no walking skeleton and
  no test map until a script exists.

## In chat

No repository here: build the scaffold in the sandbox and hand it over as one zip in the outputs folder.

- Steps 1 and 2 as above, in the conversation; `docs/design/design.md` goes in the zip for ordinary inputs.
  Exclude confidential sources and derivatives from every output. Check the archive before handoff.
- Make the project folder in the sandbox: every template filled (step 3), and for a code project the walking
  skeleton's files with their gate scripts (no code: the checkers its branch names). Run what the sandbox can run (the gate scripts, the tests) and report each result; what it
  cannot run is unverified.
- Licence (step 3): `LICENSE` (copied from the packed licence text) goes in the zip, or `LICENSES/` for the code
  and assets form.
- Zip the folder into the outputs folder and name it in the reply, with the first commands the user runs after
  unzipping (`git init`, the gates).

## In Claude Code

In a cloud session the folder is a git clone already: no `git init`. A local folder that is not a repo yet: `git init` on the user's yes.

- Look first: an empty or near-empty repo (a README, a `.gitignore`) takes every step; an existing one gets no
  scaffold: read its README and guide (`AGENTS.md` or `CLAUDE.md`, the one with the text), then propose only the missing parts, each on yes. Either way, a design
  document still goes in `docs/design/source/brief.<ext>` (step 3's rule) unless confidential or very large.
- Before staging, check each original with `git --literal-pathspecs ls-files -- <path>` from the repo root.
  Protect untracked originals in the repo. Find the local exclude file with
  `git rev-parse --git-path info/exclude`. Only if needed and approved by the user, append an escaped
  root-anchored literal path. Confirm a positive match with `git check-ignore -v -- <path>` and stop on failure.
  Leave tracked sources alone. Stop for review on staged originals or already tracked confidential sources.
- After the scaffold: the knowledge skill's setup mode (its `setup` command, then the project part), then one decision
  note: the design document v1 at its path.
- Once the first plan's test gate passes: the testing skill's adopt mode writes `.claude/tests.json` (targets, the full
  command, a budget) and records the first full run. From then on: one targeted run per finished job (the testing skill's
  `run --since <BASE>`);
  the main run (`run --main`; no target marked `main: true`: `run --full`) for a publish, a playtest, what the
  project guide names, before irreversible work, or when the user asks;
  the full run (`run --full --fresh`) only before production.
- Commit by pathspec and push the working branch: the machine may be thrown away when the session ends.

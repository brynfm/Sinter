# Design phase

Step 2 of new-project, read when the phase starts and again after any compaction or in a new session (SKILL.md is re-attached, this file is not). Output: one design document, `docs/design/design.md`, built to the outline in `templates/design.md` beside this file. Steps 3-10 start only after the user's yes on it.

Do not invoke the brainstorming skill: its gate ends in a plan and its spec path is its own. Brainstorming and grilling are sources of the method (Method); grilling runs as a skill only for rounds the user asks for.

Place: the survey settled the code name; step 1 made the scaffold and copied any brought document; the knowledge core ran; then this phase.

Use `shared-guide.md` only for an explicitly approved pair. Here "project guide" means AGENTS.md
for that pair and CLAUDE.md otherwise. Keep managed sections in CLAUDE.md. Verify the choice on resume.

## Inputs

One mechanism for every input: the user's idea in their words, a brought document, or notes and a brief.
- Pick the outline for the chosen depth (Depth). Sections the input covers: played back, one screen, for the user to confirm or correct. Sections it does not cover and contradictions: gaps.
- The input covers a section = it answers it, not only mentions it. Treat the input's silence as open, never as agreement.
- Gaps: ranked by build impact, asked one at a time (a user who asked to wrap up: one numbered round), never re-ask what the input answers. Gaps are measured against the chosen depth's outline (a companion: the full or one-page outline its kind gets, Depth): uncovered sections are gaps; sections of a deeper outline are not.
- User says "enough": offer to fill the setup-critical sections (Scope: first build, How; one page, companion: First build) with Claude's recommendations, marked, for the user's yes (setup reads them; never left open unasked); the other remaining sections go to Open questions. Words that ask to wrap up: one numbered round of what is left first; "enough" only on its own word.
- A brought document: Brought document. Reading it (PDF by page ranges, DOCX via `docx_text.py` beside this file, text whole; part by part when long) is SKILL.md step 2. The survey only previews permitted material for kind and name.

## Depth

- Asked in the survey's go-ahead (SKILL.md, empty-folder yes); a resume reads it from the status line.
- Once the kind is known, Claude recommends a depth by kind in one line, for an idea and a brought document alike. A document's length is evidence, never the rule. The user picks and may switch at any time.
- full: a game; a product others use; several feature areas.
- one page: a tool for the user or a small team; a script; a document or media job.
- companion: the file's outline when the user brought a design document (Brought document); the status line says `companion`. Depth by kind still applies: gaps are the full or one-page outline's sections the source leaves open (adopt's short form: one page), answered in Gap answers (a gap on a section the companion holds, such as How: in that section); full adds the independent review (End of phase). After a compaction, take the kind's depth again. The user may ask for the full or one-page outline instead of a companion.
- Floor: one page. No skip for a new project: setup reads names, scope and How from the document.
- Existing repo or adopt: offered, skippable.
- Depth lives in the status line under the title, `Status: draft (<depth>), section <k> of <n>`, with `<depth>` = `full`, `one page` or `companion`. Update it after each section. Resume reads it there; no separate depth comment.
- `<k>` = outline sections filled (progress, never position); `<n>` = sections in the chosen outline. Asking order may differ from outline order (Names is asked after What it is and Who it is for; one page: What and who): k counts filled sections whatever the order and never goes down. First open section = the first unfilled section in outline order; Names waits until What and who are filled (one page), or What it is and Who it is for (full). A companion uses the agreed names from playback. After "enough": a section moved to Open questions reads "See Open questions." and counts as filled. Start at `section 0 of n`. Count Gap answers and How once each when all their entries are settled or explicitly deferred, including a recorded absence of gaps. A contradiction pass adds no section. A review round leaves k as it is. A depth switch: `<n>` = the new outline's sections, `<k>` recounted against it. A companion counts its own sections; a gap question names the companion section its answer lands in. Everywhere else `section k of n` and "first open section" mean this.

## Size and pace

- At the start, say the chosen depth's expected size (measured 2026-12-05 in a dry run, simulated user; review round and end playback included):
  - full: about 25-30 questions, about 45-60 minutes;
  - one page: one draft, a correction and final approval, about 10-15 minutes. A simulated rerun on 2026-12-12 took 5 survey/setup replies and 3 design replies. Counts vary.
  - companion: one playback, then the gaps (their count said once the source is read), a contradiction pass and a review round; about 2.5 replies per gap, about 30-45 minutes for a 3-page brief.
- A resume: say the size left (the open sections' share of the line above).
- Each question carries "section k of n" (Depth).
- The user may answer "Take your recommendations for this section": that one reply settles every open point of that section with Claude's recommended answers, marked as such in the document.
- one page = draft then confirm: draft the whole page from the survey, the user's idea and any permitted brief. If the idea or audience is missing, ask for it first. Keep recommended answers marked; the user corrects in one reply; ask more only where a correction leaves a contradiction.

## Method

Full depth:
- Flow from brainstorming (context, one question at a time, approaches where a real choice exists) at grilling depth: each question carries Claude's recommended answer and its reason in one line. Follow each answer's branches until nothing the first build or setup depends on is open.
- Rounds on the user's word: grilling through the Skill tool when it is listed, else the user types `/grilling`. In claude.ai chat: Claude asks the section's open points as one numbered round.
- Start at In one line and What it is. After Who it is for, settle any missing product name, with one plain line on why there are two names (Names); reuse a supplied name at playback. Names stays first in the document.
- Who builds it (full, companion): the builder's skill and hours a week; step 3 reads it for the stack, step 6 for the session count.
- Write to the file section by section as each settles; update the status line each time (Resume).
- Never invent. No answer = a line in Open questions.
- Kind words per section. Game: pillars, core loop, mechanics, content, progression, art direction, audio, UI. App or tool: problem, flows, look. No code: deliverables, audience, format, sources.
- Work system or deployment: project-analysis is this phase (need, options, decision). `design.md` is the one-page outline, each section citing the analysis's section; setup reads `design.md` as for any project.
- Features by area: an area is a part one building session owns. Per feature: what the user does and sees; must or later.
- Scope: put the walking skeleton on the First build line (one page or companion: First build section). The first build is the smallest thing the user can try (step 8's walking skeleton). Later work as groups; no dates, no effort.
- How, one bullet per template label:
  - Where it runs: decides the language.
  - Stack: a leaning, or "the stacks skill picks".
  - Data kept and where.
  - Outside services and accounts.
  - How it reaches people.
  - Licence: only when it will be shared, published or open-sourced; asked once. A public store release counts as publication. This grants no publication rights.
    - First the repo, at any depth: a licence already there or other authors in its history (End of phase, item 6 defines both), new project or adopt: no question. The line names the found licence, its file and holder; other authors, no licence and it will be shared: `none yet: relicensing needs the other authors' consent`, plus an Open questions line.
    - Offer the stacks skill's licences piece recommendation for the kind (its table, the closed-source row included), one line why; one reply accepts it.
    - Holder asked with it; the line reads holder: the name the user gives (own, pen or company name); nothing inferred from git config, the OS or accounts.
    - Private: no question; the line is "none (all rights reserved)" and why.
    - Work or client: no open licence unless the employer or client has decided one; they name licence and holder, never Claude or the user alone.
    - Side project on employer time or equipment: one line, ask the employer first, marked not legal advice.
    - Companion: the line always in full form (the source's licence id and holder copied, its section cited), never a bare "see"; a gap when the source is silent and it will be shared.
    - One page: no question. User said shared -> the piece's recommendation drafted, marked recommended, holder a placeholder; else none (all rights reserved). Settled in the one correction reply.
  - How we know it works: checks the user can see.

one page: the draft-then-confirm flow (Size and pace). companion: Brought document.

At the end of every depth: Claude's own pass for contradictions across sections, before End of phase.

## Output

- The design document is text for people (the user, colleagues, a friend): plain words, nothing the reader must decode. Never: "not X but Y" contrasts; em dashes as connectors; a bold label on every list item; staged openers. Run the humanizer skill on it when it is a page or more.
- Claude reads the same file in later steps: no terse copy, no second wording elsewhere.
- The title line is `# <Product name>`: a working title until Names settles it, marked so (the survey's product name when it asked one).
- Template: `templates/design.md` beside this file holds three outlines marked `<!-- outline: full|one page|companion -->`. Keep the chosen one, delete the other two and every comment. Replace each `<...>` placeholder line with the section's content, How's guidance paragraph included (a section still open keeps its placeholder). Fill the title (working title until Names) and status line first.
- Until step 8 moves the product name into one code source, the document's Names section is its only source.

## Names

Every new project has a code name and a product name, two separate words, both settled in the document's Names section.
- Code name: neutral (says nothing of the product's name, genre or features); short; lowercase ASCII letters and digits, starting with a letter. The same word, in the stack's case convention (PascalCase for modules, upper case for the env var prefix), is the folder, repo, package, module, env var prefix and session name.
- Offer a few unrelated candidates; the user's own scheme (numbering, a theme) wins. Checked against the stack's registry at step 3 and re-asked only on a clash. A code-name change is a planned job; a folder rename goes through the sessions skill's rename-project.
- Product name: what people see. A working title is allowed, marked so; it changes freely. When the user confirms the final name, remove the working-title marker from Names and the title.
- Where each is used: the code name in the project folder, repo, packages, modules, namespaces, executables, file names, env vars, config keys, data, cache and log folders, session names and board label, project guide title and Names, doc file names. The product name in one source (the document's Names until step 8, then one source in the code: the stack's display-name setting, else one constant or string resource) read by the UI, window title, installer display name and about box; plus the README title and first line, the document title, `docs/project-overview.md` first line, site, store pages and release notes.
- Never: the product name in a file, folder, module, identifier, env var or config key name, or typed in code outside its source. The design document's file name is fixed: `docs/design/design.md`.
- The project guide's `## Names` holds the code name and a pointer to the product name's source; never a copy of the product name.
- Product rename: change the code source, the README, the design document's Names and title, the `docs/project-overview.md` first line and people pages (site, store); grep living people docs for the old name; one `knowledge.py decide` note. No file, folder, module, env var, session or repo is renamed.
- Adopt: code name = the name the code uses now; product name = what users see now; one word today is fine. Nothing renamed.

## Brought document

In step 2, read only permitted sources as directed in SKILL.md.

- Play back on one screen the purpose, audience, core loop or features, scope, platform, stack and look decisions.
- Ask about gaps and contradictions by section, ranked by build impact, one at a time (one numbered round if asked
  to wrap up). As a rule, never ask what the document answers.
- Record gap answers in the companion, each citing its source section. The source remains the authority on intent, never edited.

- The user's document stays the authority on intent and is never edited, here or by any later step. It sits at `docs/design/source/brief.<ext>` after step 1 (a neutral name: the user's file name may hold the product name; `brief-2.<ext>` and on for more); the Source map keeps its original title.
- `docs/design/design.md` is the companion, outline `companion`: Names (as the sources give them, or the pair agreed now); In one line; Source map (each source document's path, original title and its sections, one line each); Playback summary; Gap answers, each citing its source section; Who builds it, Features by area, Look and feel, First build and How, each filled only where the source is silent and "see" plus the source section elsewhere (setup reads these; How's Licence line always in full form (Method)); Changes since (what differs from the sources after the playback).
- When `docs/design/design.md` already exists and is the user's own (an adopted repo, or a brought document at that path): never overwrite it. The companion goes to `docs/design/companion.md`, same outline, and every later mention of the design document means that path.
- Replace each How placeholder with a value or a source reference. Keep the Licence line in full and record unresolved gaps.
- Later changes to the product go to the companion's Changes since, never into the source.
- Full depth on a brought source: the independent review reads the companion and the cited source sections, never the whole source again.

## Confidential

If a pair needs confidential or local-only material, stop for owner review before writing paths or content.
The Claude import file has no confidential-paths line.
For the ordinary layout, when step 1's source is gitignored, or the user calls the idea confidential:
- `design.md` (and the companion, and `design.html` once rendered) are gitignored beside the source by default, before any commit; their paths recorded in CLAUDE.md's confidential-paths line.
- Starter prompts (step 6), the coordinator's project part and every note cite section names and paths, never the document's content.
- Backup (step 7) names the local-only files, including `design.html` if rendered. Git does not hold them.
- Tracked only on the user's yes (its `.gitignore` line removed, then committed). Setup reads them locally.
- CLAUDE.md and README lines drawn from the document are shown to the user before their commit.
- For an ignored design, label the path in the v1 note as local-only and absent from a fresh clone. Never include content.
- Confidential data the product reads or keeps: the private-data skill, named at step 3.

## End of phase

1. Claude's own pass for contradictions across sections.
2. Review. The one-screen playback and the user's yes are the document's review: it is the user's own intent, not a spec under the working-with-the-user rule's independent review. Full depth adds one independent review through the agents table's spec-review row; on a brought source it reads the companion and the cited source sections. A surface without an Agent tool (claude.ai chat): Claude's own separate review pass, said so. One page: no agent review. Findings are asked as gaps, one at a time, unless the user asked to wrap up: then one numbered round; the user decides.
   Review brief: "Review the project design document `<path>` (a companion: it and the source sections it cites). Report, never rewrite. Find: contradictions across sections; sections setup reads (Who builds it, Features by area, Look and feel, Scope: first build, How) vague, open or unasked; anything the first build needs that is missing; detail the user never gave. Each finding: section, the problem, why it matters for the first build, one question for the user. Ranked by build impact."
3. Playback on one screen: each heading with one line. Wait for the user's yes. Then the status line reads `Status: v1 agreed <date>`.
4. `knowledge.py decide`: one note, decision = the document at v1 at its path. Answers given inside the phase live in the document, not in notes. Later changes: a note each. Chat: no note (no knowledge store); the status line records the yes.
5. Project guide (AGENTS.md for a pair, otherwise CLAUDE.md) "What it is" and `## Names`, README title, one line and `## Licence`: written from the document (confidential: shown first, Confidential). `## Licence` as the template says:
   - One id: `Licence: <SPDX id> (LICENSE)`; Apache-2.0, GPL, AGPL, MPL, CC BY and CC BY-SA add `Copyright <year> <holder>.`; MIT, PolyForm-Noncommercial-1.0.0 and CC0-1.0 add nothing (the file carries it, or none applies).
   - Code and assets: `Code: <id>. Assets: <id>.` (texts in `LICENSES/`), plus the copyright line when either id takes one; assets none: `Assets: all rights reserved.`
   - none: `All rights reserved.` (any visibility: no probing).
   - A licence found in the repo: the README names its file (`Licence: <id> (<file>)`, such as `COPYING`); a licence section the README already has (`## License` or `## Licence`) is kept and none added.
   - A `none yet` line or a licence left open (item 6): no section until it is settled.
6. Licence files, from the document's Licence line. Never overwrite.
   - A licence already there (`LICEN[CS]E*`, `COPYING*`, `LICENSES/`, a manifest licence field) or other authors in the history: nothing written; the Licence line records what exists (Method). Other authors = names in `git shortlog -sne HEAD` (adopt.md's Detect) other than the user's own identities (one person may use several names or addresses: ask when unclear); no commits yet: no authors.
   - One id: shell copy (cp / Copy-Item) of `licences/<SPDX-id>.txt` beside this file to `LICENSE` at the root; never retyped or written from memory, never Read then Write.
     - MIT: then fill its `Copyright (c) <year> <copyright holders>` line (this year, the holder); no second line.
     - PolyForm-Noncommercial-1.0.0: nothing in the text to fill; its Notices clause carries lines beginning `Required Notice:`. `LICENSE` = `Required Notice: Copyright <year> <holder>`, a blank line, then the shipped text appended by shell, unchanged.
     - Fills and the notice by bash (`sed -i`; `printf` for the notice lines, then `cat` the text onto them): LF, no BOM. Never PowerShell `>`, `Out-File`, `Set-Content` or `Add-Content`: they change the encoding or line endings.
     - Every other id: `LICENSE` stays byte for byte. GPL and AGPL: the shipped ids are or-later (`-or-later`); a `-only` id has no shipped text (the no-shipped-text rule below).
   - `code: <id>; assets: <id or none>`: REUSE layout: `LICENSES/<id>.txt` per id, verbatim shell copies (MIT placeholder kept), no root `LICENSE`. Per-file marking: SPDX headers in files that take comments (step 8's skeleton, kept by the project guide rule) and a `<file>.license` sidecar for each licensed asset that cannot (images, audio, binaries), written when the asset is added; both hold the two SPDX lines (Setup reads the document, step 8's licence). Assets none: no sidecar, the README says so; on a public repo recommend keeping the assets out of it.
   - No shipped text for the id. No holder named (no `holder:` in the line, or the one-page placeholder left unfilled). A Licence line holding a gap (a companion whose source is silent). Each: no licence file; one Open questions line naming what is missing; the user decides.
   - none (all rights reserved): no licence file.
7. Commit by pathspec, each path named: `docs/design/` (minus gitignored files), `docs/knowledge/` (core and the v1 note), `.claude/rules/knowledge.md`, `CLAUDE.md`, `AGENTS.md` (approved pair only), README.md, `.gitignore`, `.gitattributes`, `LICENSE`, `LICENSES/` (when written). For a pair, show both guides first. Stage each reviewed path explicitly before the commit. In all other layouts leave AGENTS.md alone. Give the user a markdown link to the document.

## Resume

- Trigger: `docs/design/design.md` or `docs/design/companion.md` holds a line starting exactly `Status: draft (` or `Status: v1 agreed`. Any other `Status:` line (an adopted repo's own document) is not a setup draft: no resume.
- `.claude/rules/sessions.md` absent, or without a project part (`## This project` absent, or only a `Declined roles:` line; SKILL.md step 1 writes it without one): an unfinished setup (the SKILL.md survey offers it); code older than the document = an adopt that stopped: `adopt.md` beside this file, at its Design phase (`draft`) or Apply (`v1 agreed`). Present with a project part (an existing Sinter repo offered the phase): a `draft` line = the phase stopped: resume the document only.
- A staged roster or declines alone leave the project part unfilled. Preserve both on resume. Use the saved timing for each role.
- A resume in a new session: `sessions.py register --note "<what it handles>" --coordinator` first (it takes over when the old holder is not running).
- `Status: draft (...)`: read `<depth>` and `<k>` from the line, re-read this file and the document, say the size left (Size and pace), and continue at the first open section (Depth). Do not re-ask what the document answers.
- `Status: v1 agreed`: End of phase items 4-7 first (the v1 note, project guide and README lines, licence files, the commit including both paths for a pair), each checked and finished where missing; then setup from step 3 (an adopt: Apply, whose one diff holds items 5-6). Each step checks its own output first and skips what is done.
- Done steps are checked, not redone: never overwrite an existing `docs/design/design.md`, nor any other file that exists.

## Setup reads the document

Setup reads the file, never the chat. Each step names the section it reads. The table names the full outline's sections.

| Step | Reads |
|---|---|
| 1 Scaffold | How: the `.gitignore` kind. Kind unknown at step 1: step 3 completes it |
| 3 Stack | How: where it runs, stack leaning, data kept, how it reaches people, licence (dependency licences checked against it); Who builds it: skill. Writes the pick back into How. Code-name registry check |
| Skills named in setup | How and kind: design-systems (screens), website (a site), private-data (confidential data), production-change (a deployment), a security audit plan (data, accounts, services) |
| 4 Look | Look and feel; none when the product has no screens. Writes the design system back into Look and feel |
| 5 Knowledge project part | one row: `docs/design/` (what, who, scope, names; will NOT answer: current behaviour) |
| 6 Sessions | For staged templates start only the Coordinator, plan Security and Backup, bring in Tests at the first checkable result and add a Project Manager by scope. Review at the first milestone. Otherwise use the full set (coordinator, project manager, tests, security, backup). Features by area that sit in the first build become the building parts (a new repo has no commit history for the sizing); stack roles with work now (the first build's areas count as work now); Who builds it: hours a week, for how many building sessions run at once; the coordinator's project part; starter prompts cite sections (confidential: never content); the project manager's prompt names the document |
| 7 Backup | How: data kept; confidential: the local-only design files |
| 8 First plan | Scope: first build; How: how we know it works becomes the gates; licence goes into the manifest; the product name moves into one code source |

Use the feature heading for the chosen outline. What differs: one page: Must-do features stands for Features by area (one area unless grouped), First build for Scope: first build; companion: First build for Scope: first build, and a line reading "see" plus a section -> the source section its Source map names. Who builds it: full and companion hold it; one page has none (a small tool): step 3 asks once only if the answer would change the pick, step 6 plans one building session. Picks are written back into How in every outline (the companion's too; Changes since only lists what differs from the source); never the source. Steps never edit the brought document.

Step 3 checks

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

Step 8's licence, from the Licence line:
- The manifest's licence field carries the SPDX id; code and assets: the code id, or `<code id> AND <assets id>` (such as `MIT AND CC-BY-4.0`) when the package ships the assets.
  - package.json `"license"`; none: `"UNLICENSED"` + `"private": true`.
  - pyproject.toml `license` + `license-files` (PEP 639, when its build backend supports it: check the backend's docs; else no field; the licence file alone; none: no field).
  - Cargo.toml `license`; none: no field, `publish = false`.
  - Gradle: use the existing publication's licence metadata if configured and the licence is settled. With no publication, keep the licence files alone. Never add publishing just to carry a licence or invent a build field.
  - No manifest: nothing.
- Licensed: files that take comments open with `SPDX-License-Identifier: <id>` (the file's own licence id: code or assets) and `SPDX-FileCopyrightText: <year> <holder>`; a licensed file that cannot (images, audio, binaries) gets a `.license` sidecar with the same two lines. Keep this rule under AGENTS.md Architecture rules for a pair, otherwise CLAUDE.md Architecture rules.

The setup session writes the document until step 10 (picks from steps 3 and 4 written back, committed again); then the project manager.

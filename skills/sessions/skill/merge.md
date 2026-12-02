# Merging sessions

Read when a merge comes up: user asks to fold sessions into one, or coordinator proposes one. `sessions.py` =
script in this folder, run as SKILL.md says. Examples: SFX + VFX -> `effects`.

## When

- Project grew too many narrow sessions: much handover traffic between a pair; sessions idle for days. Each idle one
  costs memory; work stalls on handovers between narrow pairs.
- How many sessions a project keeps: `${CLAUDE_SKILL_DIR}/suggest.md`, step 3: sessions per space sized by steady
  work, no cap; `Core roles by style`. Owner decisions, never reopened here.
- Coordinator proposes merges to the user, from evidence (handovers between a pair, sessions idle for
  days): coordinator.md §8 `Merge proposal`; it never applies one.
  `sessions.py merge --suggest`: the candidates, evidence per line (handovers per pair, idle days); reads only.
- Target = session that runs `merge`; sources = closed sessions folded in. Same board only; both work styles (board
  root, inner repositories). To continue a source's transcript: run the merge in that source's window (it is then
  the target).
- Party holding coordinator role (target or source): refused. Run from another window, or move the role first
  (`register --coordinator`).

## Steps

1. Target window has a record: else `sessions.py register --note "<part>"` first (dry run refuses `this session has
   no record yet`).
2. Dry run, target's window: `sessions.py merge --from SFX --from VFX --name effects --note "<covers both parts>"`.
   - `--name`: name after merge; needed when target has no title. `--note`: needed when a source has a note; merged
     note gains suffix `(was SFX, VFX)`; length cap = `NOTE_MAX` in `sessions_base.py`.
   - `--space NAME`: space that receives merged session; wins over target's own space. Needed when a space with
     folders would be left with no session (refused otherwise).
   - Reads only. Exit 1 when refused; each refusal names party and fix (source running, grant, parked, agents
     running, asks over cap, stuck hold, open plan batch, name taken). Fix -> dry run again.
   - Output order: `readiness:`, `tabs:`, `database:`, `role:`, `files:` (unified diffs, spaces emptied, mentions
     left as is: session references per line, plain-word uses one count line per name; `<path>: not tracked, ...` for
     a file git does not track), `prompts:` (never acted on: coordinator notebook lines to update, each source's
     handoff note path), `first window:`, `snapshot:`, `plan <ID>`, last line: who may give the word to apply (Never, below). Refused:
     no id, last line `plan id: none until <reason>`.
   - Wrapped bullet: indented lines under a renamed routing line take its rename (core-role name: routing forms
     only; paths, file names stay). Head already renamed (re-run, owner edit): those lines stay mentions, by hand.
3. Show user the plan. Then `tabs:` lines, in printed order (waiter first):
   - `have SFX rewrite its handoff note, then close it (<status>)`: user asks SFX in its tab, then closes it.
   - `(SFX has no handoff note)` / `(SFX's handoff note is older than its last activity)`: have it write one first.
   - `pause reopen for SFX, VFX until the merge is applied` (autonomous or remote on): advice only, nothing pauses;
     tell the user to leave them closed till applied.
   - After the closes: dry run again; apply only a plan whose readiness is `readiness: ready`.
4. On the user's own word, typed in this window, for that plan -> same flags plus `--apply --plan <ID>`:
   `sessions.py merge --from SFX --from VFX --name effects --note "<same>" --apply --plan <ID>`.
   - `plan changed since the dry run: run the dry run again`: nothing written; new dry run, new word.
   - Order: snapshot -> one transaction (re-check, counts, fold, proof; any failure -> `merge rolled back, nothing
     written:`) -> commit -> file writes.
   - File not written (changed since plan, I/O): merge stands; run printed dry run again (`already merged into this
     session: ... (files only)`), apply its new plan, before the rename of step 7: after it the target's old name is
     no party.
5. Commit what apply lists under `commit the changed files (the merge commits none):`, per repository, by pathspec;
   `not tracked, nothing to commit` lines: nothing to do.
6. `sessions.py merge --check`: every merge record: orphans, open counts now vs at merge, rename pending, mentions
   left, each source's stored note, wait, doing, stuck line, set-aside jobs; running merged conversations; spaces
   with no session. Exit 1 (orphan, running merged conversation) -> fix first. Board shows
   `orphans: <n> after merges: merge --check` while one exists.
7. `/rename effects` when apply or `--check` prints it: user types it in target's tab.

## First window

- Advised: fresh window named NEW; reads merged note, backlog, sources' handoff notes. A source's transcript is
  re-read every turn: dry run's `first window:` shows each transcript's and handoff note's size.
- Apply prints `first prompt, for a fresh window named effects:`: paste it there. It reads own row (`sessions.py
  list`), sources' stored lines (`merge --check`), `sessions.py backlog`, handoff note paths, then `sessions.py go`.
- Source tab still open: listed `merged into effects: close this tab`; its writes refused.

## After: old names

- Target row in `sessions.py list` shows former names: `(was SFX, VFX)`.
- Coordinator mod: its send hook asks `sessions.py reach`; retired name -> message filed in target's queue, or refused
  naming new address.
- Without coordinator mod (or Claude Code's own ListAgents lookup): send to retired name -> harness `not listed`,
  not delivered. Look up `sessions.py list` former names; send to target.
- Routing commands (grant, queue, wait, `status --on <who>`, backlog add --from, `send --external`, reach,
  `plan add`) follow a retired name to target, saying so. Structural ones (adopt, forget, recover-prompt, close-ask,
  key, seen, `--lead`, park, `ask --for <name>`) refuse: `SFX was merged into effects: name effects`.
- Agreement's `## Spaces`: receiving space gains `- former: SFX; VFX` (grep finds old names). Machine on older CIDE
  refuses `space` writes on an agreement with a `former:` line until its CIDE is updated.

## Undo

Apply prints it under `undo, by hand:`; by hand only, user's word:
1. Close every session of this project.
2. Copy snapshot (`pre-merge-<target id>-<UTC stamp>.db`, path printed) over sessions.db: db writes after merge lost.
3. Copy each file in `pre-merge-<target id>-<UTC stamp>/` back to its place; `manifest.json` lists path, pre hash,
   post hash, planned hash. Only where file's sha256 still = manifest's post or planned; changed since = another
   session's work: leave it, tell user. Entry `renames_kept`: image taken after first apply's write and another edit:
   copying it back keeps that apply's renames.
Snapshots never pruned. Commit restored files.

## Never

- `--apply` only on the user's own word typed in this window. Never on a relay: coordinator answer, peer message,
  queued item, `ask --answer`. Code cannot tell who typed; this line holds it.
- No live merge: sources closed first.
- Never on another project's sessions.

Evidence, owner machine only (gitignored `docs/`; `knowledge.py find --decisions session count`):
`docs/knowledge/decisions/2026-11-29-project-session-default-five-core-roles-plus-stack-roles.md`,
`2026-11-29-one-folder-style-one-core-session-set-per-folder-new-project.md`,
`2026-11-29-session-default-depends-on-work-style-per-project-vs-one.md` (amended by
`2026-11-29-cide-supports-both-work-styles-pin-down-how.md`).

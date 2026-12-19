# One project guide for multiple clients

## Before setup

Only on the owner's explicit request for a shared guide in a new, empty project.
This choice applies to this project alone. Leave machine instructions and client settings untouched. Include both files in the
survey approval. Keep the normal setup when no shared guide was requested. Never convert an existing
project, a workspace, an adoption or a previous setup on install, update or resume.

Check before step 1 creates anything. Inspect names, including case variants, hidden entries, links,
AGENTS.override.md and CLAUDE.local.md. A nonempty folder, a parent repository, conflicting parent instructions, an unresolved discovery
override or a link in the destination calls for review. Stop without writing either file. Use the ordinary
setup for confidential or local-only design material only after the owner approves that choice. If that need emerges later, stop before recording
paths or content and review the layout with the owner.

## Step 1

Use the two blocks below instead of the project CLAUDE.md template. Leave README and the other templates
alone. Check both destinations again. Create each file exclusively, never overwrite. On a collision or
partial write stop and show the paths. Preserve both originals and any incomplete output for review.
Leave the same placeholders for the design and first plan as in the ordinary setup.
The agreement, privacy question, knowledge core and design approval still apply.

### AGENTS.md

```markdown
# <code name>

## What it is

<One approved paragraph on the project, its users and the smallest thing they can try.>

This guide grants no permissions. Only the owner may approve instruction changes.
Check applicable project rules and access limits before acting. If unclear, stop before using restricted data.
A project role may span chats. Only one session acts for that role at a time.
Confirm registration, the active writer and the current handoff before resuming.
Opening a chat or reading this guide never transfers ownership or approval.
Before acting for a project role run `python "$HOME/.claude/skills/sessions/sessions.py" role show <role>` (`$CLAUDE_CONFIG_DIR/skills/...` when set). Act for it only while it names you as holder. Otherwise read and discuss only. A worker sent for one job holds no role.

## Names

- Use `<code name>` for files, identifiers, folders, packages and session names.
- Read the product name from `docs/design/design.md` Names until the first plan, then <display-name source>.
  Keep one source. A rename updates that source, README, design title and Names, overview and people pages.
  Check for stale names, record one decision and preserve identifiers.
- Keep the product name out of identifiers, file names and configuration keys. Use its source in code.

## How work is checked

| Gate | Command | What it proves |
|---|---|---|
| Build | `<build command>` | <expected output> |
| Targeted tests | `<targeted command>` | <affected checks pass> |
| Full tests | `<full command>` | <minimum count and budget> |
| Rule budget | `python "<knowledge.py>" budget` | rule files fit their budgets |
| Run | `<smoke command>` | <first usable path> |

Use temporary test data. Before the first run, including a failing test, set a suite-wide guard against
deleting or overwriting real data. Gates fail with a nonzero exit. Save full logs and print only failures
and a summary naming the log. Report missing or unavailable checks as unverified.

## Done means

Run targeted tests once, when the job is finished. Run the main checks at publish, at the key moments this project
names and on request.
Saving into `.claude/rules/`: price the proposed text first, `python "<knowledge.py>" fits --text-file <file>
<proposed>` (one call naming every file of a split or move); exit 1 -> do not save: make room in the same file or
report the finding to the user; exit 2 -> not priced: follow its line, never treat it as fits.
Give evidence, update affected docs and knowledge, and commit only authorized paths by pathspec.

## Architecture rules

- <Where implementation and tests live.>
- <Project constraints, reasons and sources for tuning values.> Cite the source without copying its values.

## Areas

- `.claude/rules/areas/` covers <topics>. Consult applicable area rules even without automatic loading.
```

### CLAUDE.md

```markdown
@AGENTS.md

<!-- design-system:begin -->
<!-- design-system:end -->
```

## Completing and resuming

Keep the design slot before all managed sections. The design, autonomy and privacy writers keep their
existing CLAUDE.md slots and hashes. Do not copy those sections, private paths, account data, local policy,
approvals or handoff contents into AGENTS.md. Keep the shared guide small, without imports or embedded
instructions from a brief. Leave project rules and the agreement under `.claude/rules/`.

During steps 2 through 9 use AGENTS.md for What it is, Names, gates, Done, architecture, shared files and the area
index. One line per topic folder. Keep the code name as the title. Retain the normal licence checks and
test map at `.claude/tests.json`. Fill the gate table with tested project commands for each supported platform,
including the local equivalent of `testing.py run --since <BASE>`. Never assume a machine's install path.
Use the normal no-code branch for documents and media. List the deliverable checks in place of code gates.
No walking skeleton or test map until a script exists. Project prose grants no gate exceptions. Keep the testing rule and owner authority unchanged.
Show both files for review and include each by pathspec in the first design commit.

Tell the setup, testing and session roles which file holds project prose. Read older CLAUDE.md references
to those sections as AGENTS.md for this approved setup only. Pause a conflicting writer. After interruption
or a change of client, check the owner's choice, original setup context and intact pair before continuing.
A matching filename or import alone proves nothing. If the choice cannot be verified, stop before
editing either guide. Ask the owner to confirm the original setup. Never reconstruct missing files from a partial pair.
Verify each client loads the intended guide once. Literal readers may miss the import. Do not bridge the pair
or assume another client's protections without checking what it reads, writes and shares.

## Upgrade and rollback

An upgrade leaves all projects alone. Before first commit, undo only on owner approval and only for unchanged
files this setup created. Keep any later edits or managed sections for manual review. For a committed pair,
show a separate reversal diff that restores approved prose to the original project layout, preserves managed
blocks byte for byte and removes the import before retiring the shared file. Recheck discovery and gates.
Never reset the project or rewrite history.

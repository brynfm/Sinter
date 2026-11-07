# The operator runbook (production-change step 8)

Reader: the engineer in the window; it decides how to execute. Completeness wins; no word budget. File:
`<slug>-runbook.md` beside the record (the gate refuses a runbook). In this order:

1. **Header**: the change summary, the window, a link back to the record.
2. **Stage table**: one row per stage, hop or node; call out per-stage variation (a different flag, an extra config
   edit, a stage with no vendor documentation).
3. **Pre-window preparation**: everything doable before the window opens, including any baseline the verification
   will compare against.
4. **Numbered steps**: exact commands, the operator role per step (`[admin]`, `[db]`, `[platform engineer]`: a
   role, never a person), and the stop condition that ends the window.
5. **Verification**: full tables (test, expected result, who runs it); per-stage smoke tests apart from the final
   and business validation.
6. **Backout**: full numbered revert steps, then the post-backout verification.
7. **Reference detail**: vendor ticket tables, release-note extracts, file inventories: the source behind the
   record's What Changes.

Cite a procedure doc for any step that already exists in one (its id or path and section); write out in full any step
that exists nowhere else. Another team's system: its steps come from the user (that team's doc: an upload, or a file in the repo).

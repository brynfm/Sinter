# cloudflare

Origin: https://github.com/cloudflare/security-audit-skill. Upstream commit c1c8a8c1471069fb0e188eeaff69b8e8db6564a8
(2026-09-14), `skills/security-audit/` copied whole on 2026-10-20 (a committed copy:
machines with no marketplace access get it from the install).
Licence: LICENSE beside this file (MIT, Copyright (c) 2025-2026 Cloudflare, Inc.).
Upstream paths: skills/security-audit -> security-audit
Why a copy: a core Sinter skill on every machine (every `machines/*.json` lists the pack in `third_party`),
including those whose policy blocks marketplaces and `npx skills add` (`machines/linux-sandbox.json`).

## Local changes

- `SKILL.md` `description`: upstream's loads on any security question; this one only on an explicit request for an
  audit, pen test, vulnerability review or security report, since a full run spawns many agents. The body is
  upstream's: guidance mode stays the default once loaded. Its last sentence (2026-10-29): where the
  claude-security plugin is installed, a codebase or branch scan goes to it first (Anthropic's, multi-agent,
  verified findings and patches; its licence forbids a copy, so a machine without the marketplace has only this).
  2026-12-09: plugin off in `settings/shared.json`;
  the description adds how to turn it on for a project (2026-12-24: in single quotes, it holds `: `).
- Windows: both validators' `readFileWithinLimit` refused every input where Node has no `O_NOFOLLOW` or
  `O_NONBLOCK`, which is Windows, so no Windows audit could validate. Patched, each marked `Sinter local change`: on
  Windows a symlink is refused by `lstat`, the file opens read-only, and the opened file must be the one `lstat` saw
  (volume and file id, compared as bigints); elsewhere the code is upstream's. Upstream's own tests pass on Windows
  with it (`tests/test_third_party.py` runs them on the machine's runtime).
- `security-audit/run-node.py`, Sinter's own: runs a validator with `node` on PATH, else VS Code Server's bundled node,
  else VS Code itself run as Node. Pointed to from `SKILL.md` (after the six phases), `VALIDATION-AND-REPORTING.md`
  and `RECONNAISSANCE.md`.
- Framework mapping (2026-11-23), optional, when the user names a framework (OWASP Top 10 2021 as the example):
  - `report-schema.json`: optional `framework_ids` (unique string array) on all three verdict branches, marked `Sinter local
    change` in its `description`. Upstream refuses unknown fields. The ledger validator already passes extra unit fields:
    no change there. Tests: `validate-findings.test.cjs`, `validate-coverage-ledger.test.cjs` (marked).
  - `RECONNAISSANCE.md`: a framework mapping paragraph after the bookkeeping-fields paragraph: every category gets >= 1 unit
    or an `out_of_scope` unit with a reason.
  - `VALIDATION-AND-REPORTING.md`: a framework mapping check after the validator run (parent and final critic); a
    `REPORT.md` item 8, table category -> units -> outcome (`unconfirmed` added for a category with only
    `needs_validation` records; `rejected` only = `clean`). A category with no unit: add a unit for it, assigned, or
    `deferred` with its reason.
  - `SKILL.md`: one line before the `run-node.py` paragraph: hunters and verifiers as parallel Agent calls, the Workflow
    tool only when the user opted in.

## Running it

- Validation needs a Node runtime: Phase 4 runs `validate-findings.cjs` and `validate-coverage-ledger.cjs` (they read
  files only: `fs`, `path`, `util`). `run-node.py` finds one on any machine with VS Code or VS Code Server; with
  none, a full audit ends with `run_status: "incomplete"` by the skill's own rule. Guidance mode needs none.
- Agents: the skill names two roles (`research`, `general`), not models or effort. The agents rule picks them
  (security work: the hard row). A full run spawns many (four reconnaissance calls, hunter waves, critics, one or two
  verifiers per candidate); each is held to the guard's context cap.
- Sandbox: the skill runs target code only inside an OS sandbox with no external network. Claude Code's Bash
  sandbox on a Team-plan Linux host filters the network rather than cutting it, so expect `needs_validation`
  findings there instead of executed checks (`docs/linux-team-sandbox.md`).

## Refresh

By hand: clone upstream at a newer commit, copy `skills/security-audit/` over this folder (keep `run-node.py`),
re-apply the local changes (`git diff` this folder against the commit above shows them), update the commit above,
run `tests/test_third_party.py`.

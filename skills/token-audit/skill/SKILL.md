---
name: token-audit
description: Use when asked to audit token use or the setup for token waste, when a limit runs out sooner than it should, or as the routine of the session that owns tokens; also after a new plugin, MCP server, scheduled task or major instruction file. Reports only, changes nothing.
---

# token-audit: where this setup's tokens go

Report only. Change no file, no setting. Measure, never estimate; a thing not measured = UNKNOWN. Sources: `audit.py`, then what only a session sees. Weekly numbers and history: `sessions.py tokens`; this skill = setup + cost shares.

Script: `python "${CLAUDE_SKILL_DIR}/audit.py"` (`python3` where `python` is absent).

1. `audit.py due`: `due: <reasons>` or `not due`. Routine run, not due -> stop, one line. Asked by the user -> go on.
2. `audit.py report --project <project folder>`: seven sections + draft table.
3. Fill UNKNOWNs only a session sees:
   - Tool deferral: `ToolSearch` in your tool list = ACTIVE, else NOT. Say loudly when `report` names a proxy variable: docs for the current version decide whether it turns deferral off (`claude-code-guide` agent; unverified claim from one video).
   - Connectors and cloud scheduled tasks: your deferred tool names (`mcp__...`); `RemoteTrigger` list when available, else UNKNOWN.
   - `/context`, `/usage`: a session cannot run them. Ask the user to paste them only when asked for this audit in person; a routine run writes UNKNOWN.
4. Output, in the reply, nothing else written: one table sorted by cost, highest first, UNKNOWN last:

   `FINDING | SEVERITY | EVIDENCE | WHAT IT IS COSTING`

   RED, AMBER, GREEN. Evidence = number or file path, never an adjective. Severities come from `report`; change one only with its evidence stated. Then one line: the single highest-leverage change.
5. Compare with the last audit when it was recorded (`audit.py due` prints its date; the owner's notes hold its table).
6. Weekly (routine, any day): `audit.py lookback`: propose to the user, as one short list, repeats worth a skill, script or scheduled task (a repeat worth a routine: the routine skill), and retire candidates; change nothing; a yes -> a job (`/sessions`).
7. `audit.py mark`: records today and this setup's signature, so `due` sees later changes. Its own state under `{claude}/sinter/`, no setting. Read-only there (sandbox): it says so; report that.

Findings needing work go to the session that owns them, as a job (`/sessions`), never fixed here.

Weights: input-equivalent at API price ratios: uncached 1, cache write 5 min 1.25, 1 h 2, cache read by model (`READ_WEIGHTS`: pricing page), output 5; each model in its own input price, so a Sonnet token counts like an Opus one. A plan's limit may weigh differently: shares, not money.
Thresholds (memory 5k one file, 10k total; shell 8k chars): `audit.py` constants, one video's rules of thumb, kept as flags.

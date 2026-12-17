# Pi and models setup

Walk a Claude-only machine to Pi workers and models. Optional; user may skip at any step. Never block other work.

## Rules

- Owner terminal needed for every write. Session runs only `pi scan`, `pi propose`, `pi propose --status ID`, `pi smoke NAME`. Terminal-only verbs (`pi apply`, `pi local setup|fetch|remove`, `pi models add|set|remove|budget`, `trust set|remove`): never run; the owner's terminal runs them from a proposal's printed commands.
- Never say yes for the user. Never read `~/.pi/agent/auth.json`; API keys go in by Pi login in the user's own terminal.
- No owner terminal here (sandbox, remote, no shell for the user) -> stop, one line: machine stays Claude-only. Nothing else.
- Anything unusual (scan error, refusal, odd state) -> stop, one line, show the output. No retry with other flags, no hand edits.
- Limits (context, disk, VRAM, smoke wait): name by file + key in `pi/local-limits.json` (`contextFloor`, `diskFloorGb`, `vramReserveGb`, `smokeSeconds`, ...). Never quote numbers from memory.
- `pi propose remove|install-model` hashes each artefact file: a big model on a slow disk takes minutes. Tool call timeout at its max.

## Flow

1. `sessions.py pi scan` (read-only). Read result: hardware, Pi, existing servers, models.
2. One message: what scan found + options:
   - skip (default)
   - adopt a server already found -> `adopt-server`
   - add an API model (provider Pi knows: Anthropic, OpenAI, OpenRouter, ...) -> user does Pi login in own terminal first; then `add-model` with its USD budget (`--monthly-usd`, `--max-run-usd`, `--fix-rounds`). OpenRouter fine when asked.
   - a self-hosted or company OpenAI-compatible server -> `add-endpoint`. Never for a paid API: it takes no USD cap and records cost 0.
   - install a local model -> below
3. Each pick -> `sessions.py pi propose <verb> <flags>`. Verbs: `adopt-server`, `add-endpoint`, `add-model`, `fetch`, `install-model`, `remove`. Flags per verb: `sessions.py pi propose <verb> -h`. Proposal prints an id + steps; the owner's terminal applies it.
4. Next turn: `sessions.py pi propose --status ID` -> applied / pending. Pending -> say what waits, do not re-propose.
5. Wrong pick or retire: local entry or artefact -> `remove` proposal. API model entry (`add-model`) -> no proposal verb; the owner's terminal runs `sessions.py pi models remove NAME`.

## Local model

- Read stacks piece `local-model-runners` (`skills/stacks/skill/pieces/local-model-runners.md`; `knowledge`/stacks find if path moved): recipe, sizing, lessons by hardware class.
- Sizing from scan + `pi/local-limits.json` keys; model file and runner pick per the piece.
- One `fetch` proposal per artefact (model file; runner build). Runner build + its companion zip = ONE `fetch` (`--companion-url`, `--companion-sha256`); never separate.
- The owner's terminal runs each fetch until done. `pi propose --status ID` = applied for every fetch -> then `install-model` naming both artefacts (model, runner: `--runner-artefact`). Propose it only after.
- Smoke test: no proposal step runs it. `--status` = applied for the `install-model` -> session runs `sessions.py pi smoke NAME` (NAME = its `--add-model`) itself. Report the printed PASS/FAIL line as is; never claim a pass not printed.
- Smoke never starts a server. Server down (refusal names the `pi local start` command) -> say so; a worker run or the owner's terminal running that command starts it; smoke again after.

## After

- Hardware lesson learned (what a machine class measured) -> offer stacks contribute: `skills/stacks/skill/contribute.md`, type `hardware lesson for local-model-runners`. One line, user's yes before posting.
- Report outcome to user in plain words: what is set up, what was skipped, what waits on their terminal, smoke result.

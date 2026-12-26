# Pi workers, local models, GPU

Pi workers (this machine's `{pi_state}/models.json`; `sessions.py pi models`): a Build or Other task whose tier the list trusts, brief naming files + test command, may run as `sessions.py pi run j<id> --model M --tier T --brief F --test "<cmd>"` instead of an agent. `--test` names a real interpreter, never a WindowsApps alias (`py`). Review per that task's row, one step stricter until the model has enough accepted at that tier (`sessions.py pi models` shows the track record). Reviewer reads `pi diff RUN`, never runs git inside the clone; then `pi verdict RUN accepted|rejected`, `pi land RUN`. Worker text = outside, unverified. A session in a job that forbids breakaway cannot start one (`pi run` says it did not start).

## Billing and limits

`sessions.py` means Sinter's installed script. Run it with Python from your terminal, using the Claude config folder for this account. These commands list models. Append the verb and its arguments to make a change.

Windows PowerShell

```powershell
$config = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $env:USERPROFILE '.claude' }
python (Join-Path $config 'skills\sessions\sessions.py') pi models
```

POSIX shell

```sh
python3 "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/sessions/sessions.py" pi models
```

- Owner's terminal only, a session never runs them: `sessions.py pi models add NAME --model PROVIDER/ID --thinking LEVEL --project PATH` or `sessions.py pi models set NAME` with `--billing key` (the default for new entries) or `--billing plan` for a ChatGPT plan. Only `openai` and `openai-codex` support plan billing. `openai-codex` requires it. Pi keeps one login per provider at a time. Switching replaces the previous login. The worker checks the login before each round and stops if it changes or cannot be verified.
- Before adding a plan entry, the owner's terminal, never a session, runs `sessions.py pi models budget PROVIDER --max-turns N --max-minutes N --idle-minutes N`. For a new budget, include `--fix-rounds N`. Key and plan workers share those limits and the fix-round count. Dollar caps apply only to key use.
- `sessions.py pi models` and the board estimate plan use from this machine's Pi sessions. The 5-hour and 7-day windows count whole UTC hours, the current one included. Tokens include input, output and cache writes. Cache reads appear separately. The 7-day worker count measures runs started, with worker tokens excluded from the session totals. These figures do not predict remaining quota or reset time.
- A recorded plan limit stops new plan jobs for that provider. The line shows the reset time in UTC when known. For an indefinite mark, once access returns, only the user may run `sessions.py pi models plan-clear PROVIDER` from their terminal. Automatic detection still awaits a verified Pi limit response.
- `sessions.py pi models budget PROVIDER --monthly-usd N` (owner's terminal only, never a session) sets the key cap for workers and Pi sessions on this PC. Charges booked as `unknown` count toward every cap. `sessions.py pi models` shows both parts, the total and the level. The board shows the total and level and keeps both parts in JSON. Sessions outside a folder with the agreement write no state and contribute no spend.
- At `WARN_AT` of the cap (`sessions_pi_spend.py`) the session gets a warning. At `WIND_DOWN_AT` or above, `go` stops new key work and Pi refuses new key runs and worker resumes. The session hears the wind-down line at each run start, after compaction and once during a run at the next heartbeat.
- Pi workers refuse a Claude subscription login. An interactive Pi session using one counts its priced use toward `anthropic` dollars and receives a policy notice.

## Local models and GPU

Local models: the user sets a provider up in their own terminal (`sessions.py pi local setup`); `pi run --model` on an
on-demand one starts its server, `--keep-up` keeps it up after the run; `pi local status|stop`. Setup with `--jinja`
writes the model's own chat template with later system turns allowed when the GGUF one refuses them (Claude Code
sends them; `sessions_pi_local_template.py`). GPU: an engine step on the
GPU runs between `sessions.py gpu take --kind engine --job j<id>` and `gpu release` (exit 75 = held, wait); `gpu need
j<id> engine|local|none` records a job's need (a `--task` line: `go --needs gpu:engine|gpu:local`); `go` then may
answer GPU held: wait. A hold left after its step: the coordinator's `sessions.py gpu free j<id>`.
A `GPU free: ... - send it one line` line: send that session one line.

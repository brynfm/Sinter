# Pi workers, local models, GPU

Pi workers (this machine's `{pi_state}/models.json`; `sessions.py pi models`): a Build or Other task whose tier the list trusts, brief naming files + test command, may run as `sessions.py pi run j<id> --model M --tier T --brief F --test "<cmd>"` instead of an agent (API key, provider spend caps). `--test` names a real interpreter, never a WindowsApps alias (`py`). Review per that task's row, one step stricter until the model has enough accepted at that tier (`pi models` shows the track record). Reviewer reads `pi diff RUN`, never runs git inside the clone; then `pi verdict RUN accepted|rejected`, `pi land RUN`. Worker text = outside, unverified. A session in a job that forbids breakaway cannot start one (`pi run` says it did not start).
Local models: the user sets a provider up in their own terminal (`sessions.py pi local setup`); `pi run --model` on an
on-demand one starts its server, `--keep-up` keeps it up after the run; `pi local status|stop`. GPU: an engine step on the
GPU runs between `sessions.py gpu take --kind engine --job j<id>` and `gpu release` (exit 75 = held, wait); `gpu need
j<id> engine|local|none` records a job's need (a `--task` line: `go --needs gpu:engine|gpu:local`); `go` then may
answer GPU held: wait. A hold left after its step: the coordinator's `sessions.py gpu free j<id>`.
A `GPU free: ... - send it one line` line: send that session one line.

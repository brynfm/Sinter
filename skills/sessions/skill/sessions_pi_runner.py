"""Pi runner (j240 D2/D3). `pi run` calls launch (--launch STATE RUN), which starts --run STATE RUN detached and
exits. The runner holds the worker mark (sessions_pi_identity) and a kill-on-close Job Object (sessions_pi_job).
Pi, its tools and tests inherit both. Each round checks plan limits before authentication and Pi launch, counts
cost from JSON events and checks each reply model with sessions_pi_fingerprint. The runner stops at caps,
runs tests and commits on a pass or resumes Pi on failure.

Record keys it reads (pi run writes them before launch): `job`, `project`, `title` (job title), `model` (model-list
name), `piModel` (Pi's provider/id), `provider`, `thinking`, `tier`, `clone`, `brief` (copy outside the clone),
`test` (command), `readOnly`; optional `session` (Pi session id, else `sinter-<run>`), `sessionDir` (else
STATE/sessions), `resume` (first round resumes that session). It adds: `runnerPid`, `runnerStart`, `view`, `state`,
`started`, `ended`, `reason`, `rounds`, `turns`, `tokens`, `costUsd` (every message_end), `costCheck`, `testExit`,
`testOutput`, `piExit`, `commit`, `report`. Files beside the record: `<run>.guard.json`, `.stop` (pi stop), `.pi.txt`
(Pi's stderr), `.test.txt`, `.fix-<n>.md`, `.report.md`. A private run (record `private`, j277 D23): its own class,
sessions_pi_private_runner, through the seams of `_Runner.pi_round` (PF11).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import dataclasses
import glob
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any, Callable, NoReturn

import outside_hook_core as core
import outside_hook_cost as cost
import outside_hook_plan as plans
import sessions_pi_git as pi_git
import sessions_pi_models
import sessions_pi_spend
from sessions_base import DETACHED_PROCESS, NO_WINDOW, TEXT_MAX, Refusal, process_creation_time
from sessions_land_state import pid_view
from sessions_pi_identity import hold_runner_mark, runner_env, worker_env
from sessions_pi_job import (BREAKAWAY, BREAKAWAY_FROM_JOB, NEW_PROCESS_GROUP, TRAPPED, assign_self_to_new_job,
                             end_own_job, job_stance)
from sessions_pi_billing import api_billed, run_budget
from sessions_pi_clone import CONTEXT_FILES
from sessions_pi_fingerprint import observe_reply
from sessions_pi_state import (RUNS_FOLDER, Budget, _write_atomic, append_ledger, claim_start,
                               commit_identity, load_models, read_ledger, read_run, runs, start_lock, write_record)
from sessions_pi_store import refuse_led_out
from sessions_store import sanitize, title_of

PI_COMMAND: list[str] | None = None  # test seam: the fake Pi; None -> [node, Pi's cli.js]
RUNNER_SCRIPT = Path(__file__).resolve()  # test seam: a driver that sets PI_COMMAND, then calls main
PI_DIR = Path(__file__).resolve().parent / 'pi'
GUARD_TS = PI_DIR / 'sinter-guard.ts'
GUARD_PY = PI_DIR / 'guard_pi.py'
WORKER_MD = PI_DIR / 'worker.md'
PRIVATE_WORKER_MD = PI_DIR / 'private-worker.md'  # j277 D23: a private run's system prompt
PRIVATE_FAILED = 'worker-failed'  # = sessions_pi_private REASONS value: a private record's reason is an enum only
PI_PACKAGE_NAME = '@earendil-works/pi-coding-agent'
PI_LEAST = (1, 7, 0)  # spec: Pi >= 1.7.0, major 1
PI_NEWER = ('Pi {found} is newer than the tested {least} to below {below}: the check that keeps the run in its folder may '
            'miss a file; tell the user.')
WORKER_TOOLS = 'read,grep,find,ls,edit,write'
READ_ONLY_TOOLS = 'read,grep,find,ls'
TOKEN_KEYS = ('input', 'output', 'cacheRead', 'cacheWrite')
FAILED_STOPS = ('error', 'aborted', 'length')  # last assistant stopReason that fails a round (D2 I6)
GUARD_UNAVAILABLE = 'Sinter guard unavailable'  # = pi/guard_pi.py UNAVAILABLE: Pi's tool result text = block reason
GUARD_FAILURES_MOST = 3
CAP_STATUS = {'max-run-usd': 'over-budget', 'monthly-usd': 'over-budget', 'max-turns': 'over-budget',
              'max-minutes': 'over-budget', 'idle': 'stopped', 'catalog-miss': 'stopped'}
POLL_SECONDS = 2.0
TAIL_LINES = 60
LAUNCH_SECONDS = 60
GIT_SECONDS = 120
END_LOCK_SECONDS = 600  # the end line waits this long for the start lock (a pi run cloning), then goes in anyway
DETAIL_MOST = 300
_NO_WINDOW = NO_WINDOW if sys.platform == 'win32' else 0

PI_MISSING = ('Pi {least} or a later {major}.x is needed for Pi workers ({detail}): npm install -g '
              '@earendil-works/pi-coding-agent.')
LAUNCH_FAILED = 'The Pi runner did not start (launcher exit {code}): {detail}'
LAUNCH_REFUSED = 3  # the launcher's exit when it will not start the runner (NO_BREAKAWAY)
NO_BREAKAWAY = ('this shell sits in a Job Object that keeps its children ({why}): a runner inside it would mark this '
                'session a Pi worker for the whole run. Run pi run from a shell outside that job.')
PI_FILES_MISSING = 'the runner cannot find {paths}: the Sinter install is incomplete'
PR_SET_PDEATHSIG = 1  # Linux prctl option: a signal for the child when its parent thread ends
STOP_ASKED = 'pi stop'
GUARD_DOWN = 'the Sinter guard was unavailable {count} times in a row'
PI_ABORTED = 'Pi aborted the round (agent_settled.aborted)'
PI_STOP_REASON = 'Pi ended the round with stopReason {reason}'
PI_UNSETTLED = "Pi's event stream ended without agent_settled"
NO_BUDGET = 'models.json has no budget for {provider}'
SPEND_UNVERIFIED = ('Cannot verify monthly spend before starting a paid Pi round. '
                    'Check spend with sessions.py pi models and retry.')
TESTS_FAILED = 'tests failed after {rounds} round(s) (exit {code}): {path}'
NO_CHANGES = 'tests passed; nothing changed to commit'
GIT_FAILED = 'git {verb} failed: {detail}'
RUNNER_ERROR = 'runner error: {detail}'
LOGIN_CHANGED = 'login-changed: {detail}'  # R12: Pi's login now bills another way than the run's entry
LOGIN_CHECK_FAILED = 'login-check-failed: {detail}'  # R12/M5: no ready answer: fail closed
FIX_PROMPT = '''The runner ran the tests after your last round: they failed (exit {code}). Their last {lines} lines:

```text
{tail}
```

Fix the code so the tests pass, then report as before: what changed, why, what is unverified.
'''


# -- Pi: entry and flags ----------------------------------------------------------------------------


def _pi_found() -> tuple[str, Path]:
    """(node, Pi's cli.js), from `pi` on PATH, with the package's version checked."""
    command = sessions_pi_models.pi_command()
    least = '.'.join(map(str, PI_LEAST))
    if command is None:
        raise Refusal(PI_MISSING.format(least=least, major=PI_LEAST[0], detail='pi or node is not on PATH'))
    cli = Path(command[1])
    version = sessions_pi_models.pi_package_version(cli)
    if version is None:
        raise Refusal(PI_MISSING.format(least=least, major=PI_LEAST[0], detail=f'no {PI_PACKAGE_NAME} package.json'))
    if not pi_version_meets(version):
        raise Refusal(PI_MISSING.format(least=least, major=PI_LEAST[0], detail=f'found {version}'))
    return command[0], cli


def pi_version_meets(version: str) -> bool:
    """PI_LEAST or a later release of the same major."""
    found = re.match(r'(\d+)\.(\d+)\.(\d+)', version)
    parts = tuple(int(part) for part in found.groups()) if found else ()
    return bool(parts) and parts[0] == PI_LEAST[0] and parts >= PI_LEAST


def newer_line() -> str | None:
    """What `pi run` adds when Pi is past the versions its path checks were proven with; the run goes on."""
    command = sessions_pi_models.pi_command() if PI_COMMAND is None else None
    version = sessions_pi_models.pi_package_version(Path(command[1])) if command is not None else None
    found = re.match(r'(\d+)\.(\d+)\.(\d+)', version or '')
    if found is None or tuple(int(part) for part in found.groups()) < core.PI_TESTED_BELOW:
        return None
    least, below = ('.'.join(map(str, version)) for version in (core.PI_TESTED_FROM, core.PI_TESTED_BELOW))
    return PI_NEWER.format(found=found[0], least=least, below=below)


def pi_cli() -> Path:
    """Pi's entry script (package.json bin.pi: dist/bundle/cli.js), never pi.cmd; Refusal(PI_MISSING) when pi or node
    is not on PATH or the version is not >= PI_LEAST with the same major."""
    return _pi_found()[1]


def die_with_runner(platform: str = sys.platform) -> Callable[[], None] | None:
    """Linux: a preexec for Pi and the test command that has the kernel SIGKILL the child when the runner dies (N6:
    POSIX has no kill-on-close job). Else None: Windows has the job; macOS has no such call (a killed runner leaves
    Pi running, uncapped, until it ends)."""
    if not platform.startswith('linux'):
        return None
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)  # loaded before the fork: the preexec only calls it
    kill = int(getattr(signal, 'SIGKILL'))  # absent from Windows' signal module, where mypy also reads this

    def preexec() -> None:
        libc.prctl(PR_SET_PDEATHSIG, kill)
    return preexec


def _pi_entry() -> list[str]:
    if PI_COMMAND is not None:
        return list(PI_COMMAND)
    node, cli = _pi_found()
    return [node, str(cli)]


def pi_argv(record: dict[str, Any], resume: bool, prompt_file: Path) -> list[str]:
    """Pi's flags (spec D3), all explicit: only the Sinter guard extension (-ne -e), no skills, prompts, themes, MCP or
    approvals; the six file tools (read-only: four); the prompt as an @file."""
    if record.get('private'):  # j277 T1 (a): the gated model file's agent dir, no session file; PF17: no context files
        return ['--mode', 'json', '-p', '--model', record['piModel'], '--thinking', record['thinking'],
                '--agent-dir', str(record['agentDir']), '--no-session', '-nc', '-ne', '-e', str(GUARD_TS), '-ns', '-np',
                '--no-themes', '--no-mcp', '-na', '--append-system-prompt', str(PRIVATE_WORKER_MD), '--tools',
                WORKER_TOOLS, f'@{prompt_file}']
    session = record.get('session') or f'sinter-{record["run"]}'
    tools = READ_ONLY_TOOLS if record.get('readOnly') else WORKER_TOOLS
    return ['--mode', 'json', '-p', '--model', record['piModel'], '--thinking', record['thinking'],
            '--session-dir', str(record['sessionDir']), *(['--session', session] if resume else ['--session-id', session]),
            '-ne', '-e', str(GUARD_TS), '-ns', '-np', '--no-themes', '--no-mcp', '-na',
            '--append-system-prompt', str(WORKER_MD), '--tools', tools, f'@{prompt_file}']


def _inside(path: Path, folder: Path) -> bool:
    return os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(folder)) + os.sep)


def write_guard_config(state: Path, run: str, python: str, clone: Path, brief: Path,
                       private: Path | None = None) -> Path:
    """runs/<run>.guard.json for pi/sinter-guard.ts (spec D5): {python, guard, clone, brief} (+ `private`, a private
    run's runs/<run>.private.json: j277 S6), absolute, none inside the clone (the worker writes there). Rewritten before
    every Pi round [m6]."""
    path = state / RUNS_FOLDER / f'{run}.guard.json'
    data = {'python': os.path.abspath(python), 'guard': str(GUARD_PY), 'clone': os.path.abspath(clone),
            'brief': os.path.abspath(brief)}
    if private is not None:
        data['private'] = os.path.abspath(private)
    for named in (path, *(Path(data[key]) for key in ('brief', 'private') if key in data), GUARD_PY,
                  Path(data['python'])):
        if _inside(named, clone):
            raise ValueError(f'{named} is inside the clone {clone}')
    _write_atomic(path, json.dumps(data, indent=2) + '\n')
    return path


# -- events -----------------------------------------------------------------------------------------


@dataclass
class Tally:
    """A run's live count from Pi's events: cost and tokens over every round; the rest per round."""
    cost: float = 0.0
    tokens: dict[str, int] = field(default_factory=lambda: dict.fromkeys(TOKEN_KEYS, 0))
    turns: int = 0
    settled: bool = False
    aborted: bool = False
    stop_reason: str | None = None
    last_event_at: float = 0.0
    guard_failures_in_row: int = 0


_usd = cost.usd  # R8: one cost parser, the shared core's (outside_hook_cost)
_subagent_usages = cost.subagent_usages


def _add_usage(tally: Tally, usage: object) -> None:
    if not isinstance(usage, dict):
        return
    tally.cost += _usd(usage.get('cost'))
    for key in TOKEN_KEYS:
        count = usage.get(key)
        if isinstance(count, int) and not isinstance(count, bool) and count > 0:
            tally.tokens[key] = tally.tokens.get(key, 0) + count


def _texts(message: dict[str, Any]) -> list[str]:
    content = message.get('content')
    if isinstance(content, str):
        return [content]
    return [part['text'] for part in content if isinstance(part, dict) and part.get('type') == 'text'
            and isinstance(part.get('text'), str)] if isinstance(content, list) else []


def feed(tally: Tally, event: dict[str, Any], now: float) -> None:
    """One Pi event into the tally (spec D2): an assistant message_end adds its usage and cost, a turn, its
    stopReason; a tool result adds any subagent usage and counts guard failures in a row (text starting
    GUARD_UNAVAILABLE: +1, any other: back to 0); agent_settled marks the round settled or aborted."""
    tally.last_event_at = now
    kind = event.get('type')
    if kind == 'agent_settled':
        tally.settled = True
        tally.aborted = event.get('aborted') is not False
        return
    message = event.get('message')
    if kind != 'message_end' or not isinstance(message, dict):
        return
    if message.get('role') == 'assistant':
        tally.turns += 1
        _add_usage(tally, message.get('usage'))
        reason = message.get('stopReason')
        tally.stop_reason = reason if isinstance(reason, str) else None
    elif message.get('role') == 'toolResult':
        for usage in [message.get('usage'), *_subagent_usages(message)]:  # its own usage too: overstated, never hidden
            _add_usage(tally, usage)
        texts = _texts(message)
        failed = bool(texts) and texts[0].startswith(GUARD_UNAVAILABLE)
        tally.guard_failures_in_row = tally.guard_failures_in_row + 1 if failed else 0


def assistant_text(event: dict[str, Any]) -> str | None:
    """The text of an assistant message_end (the run's report is the last one); None for any other event."""
    message = event.get('message')
    if event.get('type') != 'message_end' or not isinstance(message, dict) or message.get('role') != 'assistant':
        return None
    text = '\n'.join(_texts(message)).strip()
    return text or None


def round_status(tally: Tally) -> tuple[str, str]:
    """A Pi round's outcome from its events, never Pi's exit code (spec D2 I6): ('ok', '') or ('failed', reason)."""
    if tally.guard_failures_in_row >= GUARD_FAILURES_MOST:
        return 'failed', GUARD_DOWN.format(count=tally.guard_failures_in_row)
    if tally.aborted:
        return 'failed', PI_ABORTED
    if tally.stop_reason in FAILED_STOPS:
        return 'failed', PI_STOP_REASON.format(reason=tally.stop_reason)
    if not tally.settled:
        return 'failed', PI_UNSETTLED
    return 'ok', ''


def cap_hit(tally: Tally, budget: Budget, provider_other: float, started: float, now: float,
            api: bool) -> str | None:
    """The first cap reached (spec D2 C4), else None. `provider_other` = the provider's month spend without this run;
    `started`, `now` and the tally's last event on one clock, in seconds. A budget value left out caps nothing."""
    if api and tally.cost <= 0 and any(tally.tokens.values()):
        return 'catalog-miss'  # Pi has no price for the model: the cost caps would never fire
    if budget.max_run_usd is not None and tally.cost >= budget.max_run_usd:
        return 'max-run-usd'
    if budget.monthly_usd is not None and provider_other + tally.cost >= budget.monthly_usd:
        return 'monthly-usd'
    if budget.max_turns is not None and tally.turns >= budget.max_turns:
        return 'max-turns'
    if budget.max_minutes is not None and now - started >= budget.max_minutes * 60:
        return 'max-minutes'
    if budget.idle_minutes is not None and now - tally.last_event_at >= budget.idle_minutes * 60:
        return 'idle'
    return None


def session_total(session_file: Path) -> float:
    """USD in a Pi session JSONL: cost.entry_cost over every line (R8: one cost parser; as `feed` counts). Missing
    file -> 0; torn or foreign lines skipped."""
    try:
        raw = session_file.read_bytes()
    except FileNotFoundError:
        return 0.0
    total = 0.0
    for chunk in raw.split(b'\n'):
        try:
            entry = json.loads(chunk.decode('utf-8'))
        except ValueError:
            continue
        total += cost.entry_cost(entry)
    return total


# -- the run ----------------------------------------------------------------------------------------


class _Ended(Exception):
    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.status, self.reason = status, reason


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _cut(text: str) -> str:
    line = ' '.join(sanitize(text).split())
    return line if len(line) <= DETAIL_MOST else line[:DETAIL_MOST - 3] + '...'


def _pump(stream: IO[bytes], lines: queue.Queue[bytes | None]) -> None:
    try:
        for line in iter(stream.readline, b''):
            lines.put(line)
    except (OSError, ValueError):
        pass
    finally:
        lines.put(None)


def _event(line: bytes) -> dict[str, Any] | None:
    try:
        event = json.loads(line.decode('utf-8', errors='replace'))
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def _kill(process: subprocess.Popen[Any]) -> None:
    """The process itself; whatever it started dies with the runner's job at the end."""
    with contextlib.suppress(OSError):
        process.kill()


def _tail(path: Path, lines: int) -> str:
    try:
        text = path.read_bytes().decode('utf-8', errors='replace')
    except OSError:
        return ''
    return '\n'.join(text.splitlines()[-lines:])


class _Runner:
    def __init__(self, state: Path, run: str):
        self.state, self.run = state, run
        self.runs = state / RUNS_FOLDER
        self.record: dict[str, Any] = {}
        self.tally = Tally()
        self.budget: Budget | None = None
        self.billed, self.local, self.billing = True, False, 'key'  # the run's provider and billing, set by loop()
        self.round_unchecked = False  # a Pi round ran since the last login probe (F-M6)
        self.provider_other = 0.0
        self.started = time.monotonic()
        self.session_base: float | None = None
        self.report_text = ''
        self.reply_model: str | None = None  # the last reply model observed (fingerprint)
        self.env = worker_env(os.environ, run, state)
        self.preexec = die_with_runner()

    def file(self, suffix: str) -> Path:
        return self.runs / f'{self.run}.{suffix}'

    def pi_env(self) -> dict[str, str]:
        """Pi's env alone: a local run's key added (D1). Pi asks for `rg` and `fd` by name: Windows must not take the
        clone's own first. The test command (`gradlew test`) and git keep self.env without either."""
        import sessions_pi_run_local  # j272: lazy, it imports parts after this one
        env = sessions_pi_run_local.pi_env(self.env, self.record, os.environ)
        return {**env, 'NoDefaultCurrentDirectoryInExePath': '1'} if sys.platform == 'win32' else env

    def go(self) -> int:
        view = read_run(self.state, self.run)
        if view is None or view.record.get('state') != 'starting' or 'runnerPid' in view.record:
            return 2  # not a run waiting for its runner: leave its record alone
        if not claim_start(self.state, self.run):
            return 2  # pi run's failure path ended it first (M6.1)
        self.record = dict(view.record)
        try:
            self.start()
            status, reason = self.loop()
        except _Ended as ended:
            status, reason = ended.status, ended.reason
        except Exception as error:  # noqa: BLE001 - any failure still ends the run with a record and an end line
            status, reason = 'failed', RUNNER_ERROR.format(detail=_cut(f'{type(error).__name__}: {error}'))
        if self.round_unchecked and self.billing == 'plan':  # F-M6: one closing probe; changed -> booked key
            try:
                self.login_check()
            except _Ended as ended:  # billing now key; status kept: the work stands; not ready: reason kept
                reason = ended.reason if ended.reason.startswith(LOGIN_CHANGED.partition('{')[0]) else reason
            except Exception:  # noqa: BLE001 - no answer: booked key by login_check; the end line still comes
                pass
        self.finish(status, reason)
        import sessions_pi_run_local  # j272: lazy, it imports parts after this one
        sessions_pi_run_local.runner_ended(self.record)  # an on-demand run's lease dropped (R2: waiters kept freed)
        return 0 if status == 'done' else 1

    def start(self) -> None:
        self.record.update({'state': 'running', 'runnerPid': os.getpid(), 'runnerStart': process_creation_time(os.getpid()),
                            'view': pid_view(), 'started': _stamp(), 'rounds': 0, 'turns': 0,
                            'tokens': dict(self.tally.tokens), 'costUsd': 0.0})
        for key, value in self.session_defaults().items():
            self.record.setdefault(key, value)
        write_record(self.state, self.run, self.record)
        append_ledger(self.state, {'kind': 'start', 'run': self.run, **self.ledger_fields()})

    def session_defaults(self) -> dict[str, str]:
        return {'session': f'sinter-{self.run}', 'sessionDir': str(self.state / 'sessions')}

    def ledger_fields(self) -> dict[str, Any]:
        fields = {key: self.record.get(key) for key in ('job', 'project', 'model', 'provider', 'tier')}
        return {**fields, 'billing': 'plan'} if self.record.get('billing') == 'plan' else fields  # R9

    def budget_start(self) -> tuple[str, str] | None:
        """Before the first round: the provider's budget (none -> its failure), the clock, spend and caps."""
        provider, models = str(self.record.get('provider')), load_models(self.state)
        self.billing = str(self.record.get('billing') or 'key')  # the record's snapshot, never models.json
        self.billed, self.local = api_billed(provider, models, self.billing), provider in models.local
        budget = models.budgets.get(provider)
        if budget is None:
            return 'failed', NO_BUDGET.format(provider=provider)
        if self.billing == 'plan':
            try:
                sessions_pi_models.require_plan_caps(str(self.record.get('model')), provider, budget)
            except Refusal as error:
                return 'failed', str(error)
        self.budget = run_budget(budget, self.billing)
        self.started = time.monotonic()
        self.session_base = self.session_cost()
        self.refresh_spend()
        self.check(time.monotonic(), idle=False)
        return None

    def loop(self) -> tuple[str, str]:
        refused = self.budget_start()
        if refused is not None:
            return refused
        assert self.budget is not None
        resume, prompt, fixes = bool(self.record.get('resume')), Path(self.record['brief']), 0
        while True:
            self.pi_round(resume, prompt)
            code = self.tests()
            if code == 0:
                return self.commit()
            if fixes >= self.budget.fix_rounds:
                return 'failed', TESTS_FAILED.format(rounds=self.record['rounds'], code=code, path=self.file('test.txt'))
            fixes += 1
            prompt = self.file(f'fix-{fixes}.md')
            _write_atomic(prompt, FIX_PROMPT.format(code=code, lines=TAIL_LINES,
                                                    tail=_tail(self.file('test.txt'), TAIL_LINES)))
            resume = True

    # -- caps and the stop file

    def other_spend(self, now: datetime) -> float:
        """Exclude this run's saved cost. The cap check adds its in-memory tally once."""
        others = [view for view in runs(self.state) if view.run != self.run]
        return sessions_pi_spend.month_spend(self.state, str(self.record.get('provider')), now, views=others).total

    def refresh_spend(self) -> None:
        """The provider's month spend without this run (its record left out as read: M5.5) plus Pi sessions' (j402 D3);
        then the level file. A read that fails (another run's record locked past the retries: N4) keeps the last
        value."""
        now = datetime.now(timezone.utc)
        try:
            self.provider_other = self.other_spend(now)
        except OSError:
            pass
        try:
            sessions_pi_spend.refresh_levels(self.state, now)
        except Exception:  # noqa: BLE001 -- advisory file (refresh_levels never raises; kept so a run never fails on it)
            pass

    def check(self, now: float, idle: bool = True) -> None:
        """Raises _Ended at the stop file, a broken guard or a cap. `idle` off while the tests run: no Pi events
        then."""
        if self.file('stop').exists():
            raise _Ended('stopped', STOP_ASKED)
        if self.tally.guard_failures_in_row >= GUARD_FAILURES_MOST:
            raise _Ended(*round_status(self.tally))
        assert self.budget is not None
        tally = self.tally if idle else dataclasses.replace(self.tally, last_event_at=now)
        cap = cap_hit(tally, self.budget, self.provider_other, self.started, now, self.billed)
        if cap is not None:
            raise _Ended(CAP_STATUS[cap], cap)

    # -- one Pi round

    def write_live(self) -> None:
        """Cost, turns, tokens into the record (spec D2 p-I3). A write that fails (a reader holding the file this
        moment) is caught up at the next event."""
        self.record.update({'turns': self.tally.turns, 'tokens': dict(self.tally.tokens), 'costUsd': self.tally.cost})
        with contextlib.suppress(PermissionError):
            write_record(self.state, self.run, self.record)

    # seams of pi_round (PF11): a private run overrides them
    def guard_private(self) -> None:
        """A check before each Pi start; raises _Ended, nothing started. A clone run: its context files, which the last
        round or its tests could have made links."""
        try:
            refuse_led_out(self.pi_cwd(), CONTEXT_FILES)
        except Refusal as error:
            raise _Ended('failed', str(error)) from None

    def guard_private_file(self) -> Path | None:
        """The guard's --private config (j277 S6); a clone run has none."""
        return None

    def pi_files(self) -> tuple[Path, ...]:
        return (WORKER_MD, GUARD_TS, GUARD_PY)

    def pi_cwd(self) -> Path:
        return Path(self.record['clone'])

    def error_sink(self) -> contextlib.AbstractContextManager[Any]:
        """Pi's stderr: appended to `<run>.pi.txt`."""
        return open(self.file('pi.txt'), 'ab')

    def auth_probe(self, argv: list[str]) -> tuple[int, str]:
        """`pi <argv>` in Pi's own env, dying with the runner (T4-M2). A hang or start failure = 127."""
        return sessions_pi_models._probe_pi(argv, command=_pi_entry(), env=self.pi_env(), preexec=self.preexec)

    def login_check(self) -> None:
        """R11: Pi's login still bills as the run's entry says, at every round start and after the last (F-M6); else
        _Ended (R12). Changed after a round ran: the run books key, so its dollars reach provider_spend."""
        ran, self.round_unchecked = self.round_unchecked, False
        try:
            sessions_pi_models.auth_check(str(self.record.get('provider')), None, self.billing,
                                          str(self.record.get('model')), probe=self.auth_probe)
        except Exception as error:
            if ran:  # rounds ran on a login no longer confirmed (changed, not ready, no answer): booked key (F-M6)
                self.billing = self.record['billing'] = 'key'
            if isinstance(error, sessions_pi_models.LoginMismatch):
                raise _Ended('stopped', LOGIN_CHANGED.format(detail=_cut(str(error)))) from None
            if isinstance(error, sessions_pi_models.LoginNotReady):
                raise _Ended('stopped', LOGIN_CHECK_FAILED.format(detail=_cut(str(error)))) from None
            raise

    def check_plan_limit(self, env: dict[str, str] | None = None) -> None:
        if self.billing == 'plan':
            provider = str(self.record.get('provider'))
            if not sessions_pi_models.native_plan_route(provider, self.env if env is None else env):
                raise _Ended('stopped', sessions_pi_models.PLAN_ROUTE_UNVERIFIED)
            notice = plans.plan_notice(self.state, provider, datetime.now(timezone.utc))
            if notice is not None:
                raise _Ended('stopped', notice[1])

    def pi_round(self, resume: bool, prompt: Path) -> None:
        self.guard_private()
        missing = [str(path) for path in self.pi_files() if not path.is_file()]
        if missing:
            raise _Ended('failed', PI_FILES_MISSING.format(paths=', '.join(missing)))
        if not self.local:
            self.check_plan_limit()
            self.login_check()
        cwd = self.pi_cwd()
        write_guard_config(self.state, self.run, sys.executable, cwd, Path(self.record['brief']),
                           self.guard_private_file())
        tally = self.tally
        tally.settled, tally.aborted, tally.stop_reason, tally.guard_failures_in_row = False, False, None, 0
        tally.last_event_at = time.monotonic()
        argv = [*_pi_entry(), *pi_argv(self.record, resume, prompt)]
        with self.error_sink() as errors:
            env = self.pi_env()
            self.check_plan_limit(env)
            if self.billed and self.budget is not None and self.budget.monthly_usd is not None:
                # A new paid round needs a successful read after login and setup, even on resume.
                try:
                    self.provider_other = self.other_spend(datetime.now(timezone.utc))
                except OSError:
                    raise _Ended('stopped', SPEND_UNVERIFIED) from None
            self.check(time.monotonic(), idle=False)  # the refresh can also consume the last seconds
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=errors, creationflags=_NO_WINDOW, preexec_fn=self.preexec)
            try:
                self.record['rounds'] = int(self.record.get('rounds') or 0) + 1
                self.round_unchecked = True
                self.write_live()
                self.read_events(process)
            except BaseException:
                _kill(process)
                raise
            finally:
                self.save_report()
        self.record['piExit'] = process.returncode
        status, reason = round_status(tally)
        if status != 'ok':
            raise _Ended(status, reason)

    def read_events(self, process: subprocess.Popen[bytes]) -> None:
        assert process.stdout is not None
        lines: queue.Queue[bytes | None] = queue.Queue()
        threading.Thread(target=_pump, args=(process.stdout, lines), daemon=True).start()
        while True:
            try:
                line = lines.get(timeout=POLL_SECONDS)
            except queue.Empty:
                line = b''  # a poll: no event
            if line is None:
                break
            now = time.monotonic()
            event = _event(line) if line.strip() else None
            if event is not None:
                feed(self.tally, event, now)
                self.reply_model = observe_reply(self.state, self.record.get('model'), event, self.reply_model)
                self.report_text = assistant_text(event) or self.report_text
                if event.get('type') == 'message_end':
                    self.write_live()
                    self.refresh_spend()
            self.check(now)
        while True:
            try:
                process.wait(timeout=POLL_SECONDS)
                return
            except subprocess.TimeoutExpired:
                self.check(time.monotonic())

    def save_report(self) -> None:
        if self.report_text:
            path = self.file('report.md')
            _write_atomic(path, sanitize(self.report_text)[:TEXT_MAX])
            self.record['report'] = str(path)

    # -- tests and commit

    def tests(self) -> int:
        output = self.file('test.txt')
        with open(output, 'wb') as sink:
            process = subprocess.Popen(self.record['test'], shell=True, cwd=self.record['clone'], env=self.env,
                                       stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT,
                                       creationflags=_NO_WINDOW, preexec_fn=self.preexec)
            try:
                while True:
                    try:
                        code = process.wait(timeout=POLL_SECONDS)
                        break
                    except subprocess.TimeoutExpired:
                        self.check(time.monotonic(), idle=False)
            except BaseException:
                _kill(process)
                raise
        self.record.update({'testExit': code, 'testOutput': str(output)})
        self.write_live()
        return code

    def git(self, *args: str) -> subprocess.CompletedProcess[str]:
        done = pi_git.run(self.record['clone'], *args, seconds=GIT_SECONDS, env=self.env,
                          own=True)  # the worker's own clone, whose tests ran just before
        if done.returncode != 0:
            verb = next(arg for index, arg in enumerate(args) if arg != '-c' and args[index - 1:index] != ('-c',))
            raise _Ended('failed', GIT_FAILED.format(verb=verb, detail=_cut(done.stderr or done.stdout)))
        return done

    def commit(self) -> tuple[str, str]:
        self.git('add', '-A')
        if not self.git('status', '--porcelain').stdout.strip():
            return 'done', NO_CHANGES
        name, email = commit_identity(self.record)  # forced: never the clone's (worker-writable) or global config
        forced = [('-c', f'{key}.{part}={value}') for key in ('user', 'author', 'committer')
                  for part, value in (('name', name), ('email', email))]  # author.* / committer.* outrank user.*
        self.git(*(word for pair in forced for word in pair), 'commit', '-q', '-m',
                 f'pi {self.run}: {title_of(str(self.record.get("title") or self.record.get("job")))}')
        self.record['commit'] = self.git('rev-parse', 'HEAD').stdout.strip()
        return 'done', ''

    # -- the end

    def session_cost(self) -> float:
        folder = Path(str(self.record.get('sessionDir')))
        pattern = f'*_{glob.escape(str(self.record.get("session")))}.jsonl'
        return sum(session_total(path) for path in folder.glob(pattern))

    def finish(self, status: str, reason: str) -> None:
        """Record first, then the ledger's end line: a runner killed between them leaves a record that says how it
        ended, and reconcile writes that line."""
        with contextlib.suppress(Exception):
            self.save_report()
        session = 0.0  # before a successful baseline, a resumed session's entire history may be older work
        if self.session_base is not None:
            with contextlib.suppress(OSError):
                session = max(0.0, self.session_cost() - self.session_base)
        cost = max(self.tally.cost, session)
        self.record.update({'state': status, 'reason': reason, 'ended': _stamp(), 'turns': self.tally.turns,
                            'tokens': dict(self.tally.tokens), 'costUsd': cost,
                            'costCheck': {'events': self.tally.cost, 'session': session}})
        write_record(self.state, self.run, self.record)
        self.end_line({'kind': 'end', 'run': self.run, **self.ledger_fields(), 'costUsd': cost, 'status': status,
                       'reason': reason})

    def end_line(self, line: dict[str, Any]) -> None:
        """Under the start lock, as reconcile writes them: one end line per run, never two."""
        deadline = time.monotonic() + END_LOCK_SECONDS
        while True:
            try:
                with start_lock(self.state, datetime.now(timezone.utc)):
                    if not any(item.get('kind') == 'end' and item.get('run') == self.run
                               for item in read_ledger(self.state)):
                        append_ledger(self.state, line)
                return
            except Refusal:
                if time.monotonic() >= deadline:
                    append_ledger(self.state, line)  # spend must count: a second line overstates, never hides it
                    return


def run(state: Path, run: str) -> NoReturn:
    """The runner (spec D2): the worker mark, its own Job Object, then the run loop; ends by ending the job (Pi's
    leftovers and itself), exit 0 done, 1 otherwise, 2 not a run to start. A mark or job that cannot be made fails the
    run with its reason (M5.2). The mark stays referenced in this frame to the end: the kernel drops it with the
    runner (M5.7)."""
    state = Path(os.path.abspath(state))
    job: object = None
    code = 1
    marks: list[object] = []
    try:
        marks.append(hold_runner_mark())
        job = assign_self_to_new_job()
        view = read_run(state, run)
        runner_type: type[_Runner] = _Runner
        if view is not None and view.record.get('private'):
            import sessions_pi_private_runner  # lazy: it imports this module
            runner_type = sessions_pi_private_runner.PrivateRunner
        code = runner_type(state, run).go()  # go() reads the record again
    except Exception as error:  # noqa: BLE001 - setup failed before the loop: the record says so
        with contextlib.suppress(Exception):
            _setup_failed(state, run, RUNNER_ERROR.format(detail=_cut(f'{type(error).__name__}: {error}')))
    finally:
        end_own_job(job, code)


def _setup_failed(state: Path, run: str, reason: str) -> None:
    """A run still waiting for this runner, failed with `reason` (reconcile writes its end line), when this runner
    takes the start marker; else pi run's failure path has it."""
    view = read_run(state, run)
    if view is None or view.record.get('state') != 'starting' or 'runnerPid' in view.record:
        return
    if claim_start(state, run):
        reason = PRIVATE_FAILED if view.record.get('private') else reason
        write_record(state, run, {**view.record, 'state': 'failed', 'reason': reason, 'ended': _stamp()})


# -- start ------------------------------------------------------------------------------------------


def _runner_argv(mode: str, state: Path, run: str) -> list[str]:
    return [sys.executable, str(RUNNER_SCRIPT), mode, str(state), run]


def runner_flags(breakaway: bool) -> int:
    """Windows creation flags for the runner: detached (no console; NO_WINDOW would be ignored beside it [I5]), its
    own process group, and out of the launcher's job when that job allows it."""
    return DETACHED_PROCESS | NEW_PROCESS_GROUP | (BREAKAWAY_FROM_JOB if breakaway else 0)


def _start_runner(state: Path, run: str) -> int:
    """The launcher: starts the runner detached, stdio closed, env = runner_env (I1), and returns at once. Inside a
    Job Object that keeps its children (or whose breakaway fails): no runner, exit LAUNCH_REFUSED, reason on stderr
    (I2)."""
    argv = _runner_argv('--run', state, run)
    quiet: dict[str, Any] = {'cwd': state, 'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL,
                             'stderr': subprocess.DEVNULL, 'env': runner_env(os.environ, state)}
    if sys.platform != 'win32':
        subprocess.Popen(argv, start_new_session=True, **quiet)
        return 0
    stance = job_stance()
    if stance == TRAPPED:
        print(NO_BREAKAWAY.format(why='no breakaway allowed, or its limits cannot be read'), file=sys.stderr)
        return LAUNCH_REFUSED
    try:
        subprocess.Popen(argv, creationflags=runner_flags(stance == BREAKAWAY), **quiet)
    except OSError as error:
        if stance != BREAKAWAY:
            raise
        print(NO_BREAKAWAY.format(why=f'breakaway refused: {error}'), file=sys.stderr)  # a job further up keeps them
        return LAUNCH_REFUSED
    return 0


def launch(state: Path, run: str) -> None:
    """Starts run `run`'s runner (spec D2 spawn) through a launcher that exits at once: the runner's parent is gone
    before this returns. Raises OSError when the launcher fails."""
    state = Path(os.path.abspath(state))
    state.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(_runner_argv('--launch', state, run), cwd=state, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=LAUNCH_SECONDS,
                          creationflags=_NO_WINDOW)
    if done.returncode != 0:
        raise OSError(LAUNCH_FAILED.format(code=done.returncode, detail=_cut(done.stderr or done.stdout)))


def main(argv: list[str]) -> int:
    os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')  # Windows: runner_env drops it; no cwd git.exe
    if len(argv) == 3 and argv[0] in ('--launch', '--run'):
        state, name = Path(argv[1]), argv[2]
        return _start_runner(state, name) if argv[0] == '--launch' else run(state, name)
    print('usage: sessions_pi_runner.py --launch|--run STATE RUN', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

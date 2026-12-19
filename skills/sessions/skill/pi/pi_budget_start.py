"""Pi `start`'s rule-budget line (j550 spec C3, Adapters row Pi) for pi_session_hook.py, found beside it. The
Antigravity hook (harness/antigravity/ag_hook.py, T11) imports this file too (its install ships it beside the hook) and
uses start_budget and collect with its own margin, limit and home: one spawn and parse logic for both.

The installed knowledge.py (Claude config folder: CLAUDE_CONFIG_DIR, else <home>/.claude; absent -> nothing) runs as
`-I -B <knowledge.py> budget --start-line --json --deadline-seconds S --cwd <hook cwd>`; its `{"line", "key"}` is the
only logic: no pricing, no marked-top walk here. Pricing and the line's wording are KB's.

Order in reply (begin, emitting, marked): spawned and collected before the state lock, so the lock is never held
while the child runs (sessions.py writers wait at most sessions_outside_rows STATE_LOCK_WAIT_S for it); the line joins
the reply when `budget:<key>` is not in the state's notify keys; after the state lock is released, a second locked
write (the caller's lock wait) adds that key. Busy or any failure there: the line stays printed, unmarked, and shows
at the next start. Every `start` spawns (the child finds the marked top itself, as the Claude hook's child does); with
no agreement the hook keeps no state, so no key is marked and the line shows at every start there (ruling, as Claude).

Time rule (spec C3), clock from begin(), at reply's entry: collect by EVENT_LIMIT_SECONDS - START_MARGIN_SECONDS -
steps_worst (start's own waits, all after the collect), then killed, nothing printed; the child's own deadline is
START_MARGIN_SECONDS earlier, so it falls back to cached items itself first."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import outside_hook_core as core

EVENT_LIMIT_SECONDS = 5.0  # = sinter-session/index.ts TIMEOUT_MS / 1000 (a test pins it): spawnSync kills past it
# Interpreter start, seven sibling imports (sqlite3 among them), header_of and project_of all run before the clock
# (begin, at reply's entry): ~0.5 s on a loaded machine (docs/evidence/j550/timings.md, contention.md) + 0.3 s slack.
START_MARGIN_SECONDS = 0.8
KEY_PREFIX = 'budget:'  # notify key prefix: `budget:<the child's key>`
KEY_SHAPE = re.compile(r'[0-9A-Za-z_.:-]{1,128}')  # the key reaches the state file: plain text only
KNOWLEDGE = Path('skills') / 'knowledge' / 'knowledge.py'  # below the Claude config folder
CONFIG_ENV = 'CLAUDE_CONFIG_DIR'
NOTHING = ('', '')


def steps_worst(lock_wait: float) -> float:
    """Start's own waits after the collect, worst case (spec C3 Pi list; a test pins it): the state lock and the mark's
    lock at `lock_wait` each (pi_session_hook END_LOCK_WAIT_S), LOCK_WAIT_S, a database read at DB_TIMEOUT_S, and
    REPLACE_TRIES x REPLACE_PAUSE_S for each of the two writes."""
    return 2 * lock_wait + core.LOCK_WAIT_S + core.DB_TIMEOUT_S + 2 * core.REPLACE_TRIES * core.REPLACE_PAUSE_S


def collect_deadline(entry: float, lock_wait: float) -> float:
    """The collect deadline on the clock `entry` was read on."""
    return entry + EVENT_LIMIT_SECONDS - START_MARGIN_SECONDS - steps_worst(lock_wait)


def knowledge_script(env: Mapping[str, str], home: Path | None = None) -> Path | None:
    """The Claude install's knowledge.py: CLAUDE_CONFIG_DIR (a full path), else <home>/.claude (`home` given: the
    caller's, as ag_hook's; else the env's); not a file, a relative setting or any error -> None."""
    try:
        given = env.get(CONFIG_ENV)
        config = core._absolute(given, sys.platform, None, CONFIG_ENV) if given \
            else (home if home is not None else core._home(env, sys.platform)) / '.claude'
        script = config / KNOWLEDGE
        return script if script.is_file() else None
    except Exception:  # noqa: BLE001 -- a start never fails on this
        return None


def start_budget(cwd: Path, deadline: float, clock: Callable[[], float], env: Mapping[str, str], *,
                 margin: float = START_MARGIN_SECONDS, home: Path | None = None) -> subprocess.Popen | None:
    """Spawns the start child with `env` (the hook's own), its deadline `margin` before `deadline` (the caller's
    START_MARGIN_SECONDS); no knowledge.py, no time left or any error: None."""
    try:
        script = knowledge_script(env, home)
        seconds = deadline - clock() - margin
        if script is None or seconds <= 0:
            return None
        return subprocess.Popen([sys.executable, '-I', '-B', str(script), 'budget', '--start-line', '--json',
                                 '--deadline-seconds', f'{seconds:.3f}', '--cwd', str(cwd)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env=dict(env), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except Exception:  # noqa: BLE001
        return None


def collect(process: subprocess.Popen | None, deadline: float, clock: Callable[[], float]) -> tuple[str, str]:
    """(line, key) from the child by `deadline`: a non-empty single line and a plain key, exit 0. Past the deadline
    the child is killed. Anything else: ('', '')."""
    if process is None:
        return NOTHING
    try:
        out, _ = process.communicate(timeout=max(0.0, deadline - clock()))
        if process.returncode != 0:
            return NOTHING
        answer = json.loads(out.decode('utf-8'))
        line = answer.get('line') if isinstance(answer, dict) else None
        key = answer.get('key') if isinstance(answer, dict) else None
        if not isinstance(line, str) or not isinstance(key, str) or not KEY_SHAPE.fullmatch(key):
            return NOTHING
        line = line.strip()
        if not line or '\n' in line or '\r' in line:
            return NOTHING
        return line, key
    except Exception:  # noqa: BLE001 -- timeout included
        try:
            process.kill()
        except Exception:  # noqa: BLE001
            pass
        return NOTHING


class StartLine:
    """One event's budget line for reply: empty (inert) except a `start` whose child gave a line."""

    def __init__(self, state: Path, read: Callable[[Path], dict | None], lock_wait: float, line: str = '',
                 key: str = '') -> None:
        self.state, self.read, self.lock_wait = state, read, lock_wait
        self.line, self.key, self.shown = line, key, False

    def emitting(self, emit: Callable[[dict], None] | None) -> Callable[[dict], None] | None:
        """`emit` itself when there is no line; else one that adds the line (last) when its key is not yet in the
        state's notify keys (read as reply reads it: under the state lock, or unlocked when busy), then emits."""
        if not self.line:
            return emit

        def joined(answer: dict) -> None:
            added = not self.shown and KEY_PREFIX + self.key not in self._notified()
            if added:
                answer['lines'].append(self.line)
            if emit is not None:
                emit(answer)
            self.shown = self.shown or added  # emit raised: not shown, never marked

        return joined

    def marked(self, answer: dict) -> dict:
        """After the state lock: `budget:<key>` appended to the notify keys in a locked write of its own, only when the
        line was shown and the state file holds this hook's object (project set). Busy or any failure: unmarked.
        The next start or turn trims the keys (core.kept_keys) with its pending set. Returns `answer`."""
        if not self.shown:
            return answer
        try:
            with core.locked(core.lock_file(self.state), self.lock_wait):
                data = self.read(self.state)
                listed = data.get(core.KEY_NOTIFIED, []) if data is not None else None
                if data is None or not isinstance(data.get(core.KEY_PROJECT), str) or not isinstance(listed, list):
                    return answer
                key = KEY_PREFIX + self.key
                if key not in listed:
                    core.write_atomic(self.state, {**data, core.KEY_NOTIFIED: [*listed, key]})
        except Exception:  # noqa: BLE001 -- LockBusy included: printed, unmarked
            pass
        return answer

    def _notified(self) -> set[str]:
        try:
            data = self.read(self.state)
            listed: Any = data.get(core.KEY_NOTIFIED) if data is not None else None
            return {key for key in listed if isinstance(key, str)} if isinstance(listed, list) else set()
        except Exception:  # noqa: BLE001 -- unreadable: shown (a mark may fail too: shown again next start)
            return set()


def begin(event: str, project: Path | None, cwd: Path, env: Mapping[str, str], state: Path,
          read: Callable[[Path], dict | None], lock_wait: float,
          clock: Callable[[], float] = time.monotonic) -> StartLine:
    """reply's first step: for `start`, spawn and collect the child (before the state lock), with or without a
    project (`project` unused: kept for the caller's one call shape); any other event: an inert StartLine, nothing
    spawned."""
    line, key = NOTHING
    if event == 'start':
        try:
            deadline = collect_deadline(clock(), lock_wait)
            line, key = collect(start_budget(cwd, deadline, clock, env), deadline, clock)
        except Exception:  # noqa: BLE001
            line, key = NOTHING
    return StartLine(state, read, lock_wait, line, key)

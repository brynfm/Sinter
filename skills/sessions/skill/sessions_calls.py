"""Per-call log: one JSON line per sessions.py run from the command line, to measure the interface (calls,
failures, output size, time, store lock wait). Part of sessions.py, one module per area.

Fields only (`_line`): no argument text, no output text, no project name or path. A usage indicator: nothing reads
this file to hold or pace work.

Writer: `recording` wraps sessions.py's `__main__` call only; `main()` called in-process (tests, other modules) is
never recorded. Output is counted in characters by a proxy on sys.stdout and sys.stderr: a child process's output,
`sys.stdout.buffer` writes and text inside a `redirect_stdout` block are not counted (accepted). Logging never fails
a call: every error inside it is swallowed, rotation too (retried on the next call). Windows appends from many
processes can lose or overlap a line: the reader skips lines that do not parse. Two processes rotating at once can
drop the older file: accepted, the log is an indicator.

Reader: `calls`, one day's table by verb, caller or session. No leaf imports at load: sessions_store imports this.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import sys
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, TextIO, cast

CALLS_MAX_BYTES = 5 * 1024 * 1024  # past it: calls.jsonl -> calls.jsonl.1, one old file kept
CALLS_FILE = 'calls.jsonl'
CALL_CALLERS = ('tool', 'mod', 'hook')  # SINTER_CALLER the mods set (mods/coordinator/hooks/run.ts); else shell
CALL_CALLER_ENV = 'SINTER_CALLER'
CALL_SESSION_ENV = 'CLAUDE_CODE_SESSION_ID'
CALLS_UNLOGGED = frozenset({'calls'})  # reading the log adds no line to it
CALLS_GROUPS = ('verb', 'caller', 'session')
CALLS_LISTING = '(listing)'  # the bare listing's verb, as sessions_caller_proof.LISTING
CALL_SESSION_SHAPE = re.compile(r'[0-9A-Za-z-]{1,64}')  # sessions_base.SESSION_ID: any other value logs null

_parser_verbs: frozenset[str] = frozenset()
_lock_seconds = 0.0  # one thread per process: a plain module counter


def known_verbs(verbs: Iterable[str]) -> None:
    """The parser's verbs (sessions_parser.build_parser): a first word outside them logs as `?`."""
    global _parser_verbs
    _parser_verbs = frozenset(verbs)


def lock_waited(seconds: float) -> None:
    global _lock_seconds
    _lock_seconds += seconds


@contextlib.contextmanager
def lock_timer() -> Iterator[None]:
    """Time taking the store's write lock (sessions_store.begin_write); a timed-out wait counts too."""
    started = time.perf_counter()
    try:
        yield
    finally:
        lock_waited(time.perf_counter() - started)


class Call:
    """What `recording` yields: the caller sets `exit` to main()'s return; `out` counts characters written."""

    def __init__(self) -> None:
        self.exit: object = None
        self.out = 0


class _Counted:
    """A stream that counts characters written; every other attribute (buffer, reconfigure, isatty, fileno,
    encoding, flush) is the wrapped stream's, so encoding set-up and --json output are unchanged."""

    def __init__(self, stream: Any, call: Call) -> None:
        self._stream = stream
        self._call = call

    def write(self, text: str) -> int:
        written: int = self._stream.write(text)
        with contextlib.suppress(Exception):
            self._call.out += len(text)
        return written

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def exit_code(value: object) -> int:
    """SystemExit's code as the process exit: None = 0, an int itself, anything else (a message) = 1."""
    if value is None:
        return 0
    if isinstance(value, int):
        return value
    return 1


def verb_of(argv: Sequence[str]) -> str:
    """The first non-flag word when the parser knows it, else `?`; sub-verbs collapse to it; none = the listing."""
    words = [word for word in argv if not word.startswith('-')]
    if not words:
        return CALLS_LISTING
    return words[0] if words[0] in _parser_verbs else '?'


def caller_of(argv: Sequence[str], env: Mapping[str, str]) -> str:
    """hook for a `--hook` run (settings hooks), else the mods' SINTER_CALLER, else shell (Pi and Antigravity too)."""
    if '--hook' in argv:
        return 'hook'
    named = env.get(CALL_CALLER_ENV, '')
    return named if named in CALL_CALLERS else 'shell'


def calls_path(env: Mapping[str, str]) -> Path:
    """Beside the accounts registry: SINTER_ACCOUNTS moves both (every test redirects it)."""
    from sessions_accounts import accounts_path
    return accounts_path(env).parent / CALLS_FILE


def _line(argv: Sequence[str], env: Mapping[str, str], code: int, seconds: float, out: int) -> dict[str, object]:
    session = env.get(CALL_SESSION_ENV, '')
    session = session if CALL_SESSION_SHAPE.fullmatch(session) else ''
    return {'at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'verb': verb_of(argv), 'exit': code,
            'ms': round(seconds * 1000), 'lock_ms': round(_lock_seconds * 1000), 'out': out,
            'session': session[:8] or None, 'caller': caller_of(argv, env)}


def append(path: Path, line: Mapping[str, object]) -> None:
    """One write of one line; past CALLS_MAX_BYTES the file moves to `.1` first. Every error swallowed."""
    with contextlib.suppress(Exception):
        if path.stat().st_size >= CALLS_MAX_BYTES:
            os.replace(path, path.with_name(path.name + '.1'))  # held open elsewhere: fails, next call retries
    with contextlib.suppress(Exception):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'a', encoding='utf-8', newline='\n') as handle:
            handle.write(json.dumps(line, separators=(',', ':')) + '\n')


@contextlib.contextmanager
def recording(argv: Sequence[str], env: Mapping[str, str], started: float) -> Iterator[Call]:
    """Around sessions.py's `__main__` call: count output, then append the call's line. Exit: `call.exit` as set,
    SystemExit's code, any other exception 1 (re-raised). Never changes the exit or the output."""
    call = Call()
    streams = sys.stdout, sys.stderr
    with contextlib.suppress(Exception):
        if streams[0] is not None:  # None: pythonw, no console
            sys.stdout = cast(TextIO, _Counted(streams[0], call))
        if streams[1] is not None:
            sys.stderr = cast(TextIO, _Counted(streams[1], call))
    code = 1
    try:
        yield call
        code = exit_code(call.exit)
    except SystemExit as stop:
        code = exit_code(stop.code)
        raise
    finally:
        sys.stdout, sys.stderr = streams
        with contextlib.suppress(Exception):
            if verb_of(argv) not in CALLS_UNLOGGED:
                append(calls_path(env), _line(argv, env, code, time.perf_counter() - started, call.out))


def read_lines(paths: Iterable[Path]) -> list[dict[str, Any]]:
    """Every line that parses as a call's object; broken, partial or missing files skipped."""
    found: list[dict[str, Any]] = []
    for path in paths:
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for raw in text.splitlines():
            with contextlib.suppress(ValueError):
                line = json.loads(raw)
                if isinstance(line, dict) and isinstance(line.get('at'), str):
                    found.append(line)
    return found


def _local_day(stamp: str) -> date | None:
    try:
        return datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).astimezone().date()
    except ValueError:
        return None


def _number(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _median(values: Sequence[int]) -> int:
    ordered, middle = sorted(values), len(values) // 2
    return ordered[middle] if len(ordered) % 2 else round((ordered[middle - 1] + ordered[middle]) / 2)


def _p90(values: Sequence[int]) -> int:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def table(lines: Iterable[Mapping[str, Any]], day: date, by: str) -> list[str]:
    """The day's rows per `by` key, busiest first, then a total: calls, failed, share failed, out characters,
    median and p90 ms, lock ms."""
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for line in lines:
        if _local_day(line['at']) == day:
            groups.setdefault(str(line.get(by) or '-'), []).append(line)
    head = (by, 'calls', 'failed', '% failed', 'out chars', 'median ms', 'p90 ms', 'lock ms')
    rows = [head]
    everything = [line for group in groups.values() for line in group]
    ranked = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
    for key, group in [*ranked, *([('all', everything)] if everything else [])]:
        times = [_number(line.get('ms')) for line in group]
        failed = sum(1 for line in group if line.get('exit') != 0)
        rows.append((key, str(len(group)), str(failed), f'{round(100 * failed / len(group))}%',
                     str(sum(_number(line.get('out')) for line in group)), str(_median(times)),
                     str(_p90(times)), str(sum(_number(line.get('lock_ms')) for line in group))))
    widths = [max(len(row[column]) for row in rows) for column in range(len(head))]
    text = [f'calls {day.isoformat()} by {by}' + ('' if everything else ': none logged')]
    if everything:
        text += ['  '.join(cell.ljust(widths[0]) if column == 0 else cell.rjust(widths[column])
                           for column, cell in enumerate(row)) for row in rows]
    return text


def run_calls(env: Mapping[str, str], now: datetime, day: str | None, by: str | None) -> int:
    """`calls [--day YYYY-MM-DD] [--by verb|caller|session]`: the day's table (default today, local)."""
    from sessions_base import Refusal
    try:
        chosen = date.fromisoformat(day) if day else now.astimezone().date()
    except ValueError:
        raise Refusal('--day takes a date, YYYY-MM-DD.') from None
    path = calls_path(env)
    lines = read_lines((path.with_name(path.name + '.1'), path))
    print('\n'.join(table(lines, chosen, by or 'verb')))
    return 0

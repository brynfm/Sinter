"""waits.jsonl, beside runs.jsonl: one line per wait for the test turn of MIN_SECONDS or more, however it ended (got
the turn, paused, interrupted). The delivery speed report reads it as the jobs' turn wait. holds.jsonl: one line per `hold` command. Writing never raises: a
failed write changes no run's result, output or exit code."""
from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import testing_sandbox
from testing_records import _who, writing
from testing_slots import Need

WAITS_FILE = 'waits.jsonl'
HOLDS_FILE = 'holds.jsonl'
MIN_SECONDS = 1.0  # shorter: the turn was free, no wait to tell


def record_wait(folder: Path | None, started_ns: int, seconds: float, got: bool, why: Mapping[str, float],
                need: Need, lane: str = '') -> bool:
    """Appends the line; False when none was written (no folder, too short, or the write failed). `why`: the seconds
    by what kept it waiting (testing_turn.Turn.refused), about: the sleeps asked for; `need`: what it wanted to run
    (slots null: every slot; least: what it would start on); `lane` 'short': it waited for that lane."""
    if folder is None or seconds < MIN_SECONDS:
        return False
    return _append(folder, WAITS_FILE, lambda: {
        'time': _stamp(started_ns), 'seconds': round(seconds, 1), 'got': got, 'who': _who(),
        'why': {reason: round(spent, 1) for reason, spent in why.items()}, 'slots': need.slots,
        'least': need.settle.slots if need.settle is not None else need.slots,
        'units': list(need.units), 'lane': lane})


def record_hold(folder: Path | None, started_ns: int, seconds: float, slots: Sequence[int], program: str,
                code: int) -> bool:
    """One line per `hold` command that ran on slots of its own: without it, the time others waited for it has no
    holder on record. `program`: the file name alone, never its arguments."""
    if folder is None or not slots:
        return False
    return _append(folder, HOLDS_FILE, lambda: {
        'time': _stamp(started_ns), 'seconds': round(seconds, 1), 'held': list(slots), 'who': _who(),
        'program': program.replace('\\', '/').rsplit('/', 1)[-1], 'exit': code})


def _stamp(started_ns: int) -> str:
    return datetime.fromtimestamp(started_ns / 1e9, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _append(folder: Path, name: str, fields: Callable[[], dict[str, Any]]) -> bool:
    if testing_sandbox.inside(os.environ):  # no figure from a Codex chat is learned from
        return False
    try:
        line = json.dumps(fields()) + '\n'
        Path(folder).mkdir(parents=True, exist_ok=True)
        path = Path(folder) / name
        lead = ''
        if path.exists() and path.stat().st_size:
            with open(path, 'rb') as existing:  # a torn last line has no newline: start a line of our own
                existing.seek(-1, os.SEEK_END)
                lead = '' if existing.read(1) == b'\n' else '\n'
        handle = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_BINARY', 0), 0o644)
        try:
            with writing(Path(folder)):
                os.write(handle, (lead + line).encode('utf-8'))
        finally:
            os.close(handle)
    except Exception:  # noqa: BLE001  any failure: the run goes on exactly as without the record
        return False
    return True

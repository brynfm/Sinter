"""waits.jsonl, beside runs.jsonl: one line per wait for the test turn of MIN_SECONDS or more, however it ended (got
the turn, paused, interrupted). The delivery speed report reads it as the jobs' turn wait. Writing never raises: a
failed write changes no run's result, output or exit code."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from testing_records import _who

WAITS_FILE = 'waits.jsonl'
MIN_SECONDS = 1.0  # shorter: the turn was free, no wait to tell


def record_wait(folder: Path | None, started_ns: int, seconds: float, got: bool) -> bool:
    """Appends the line; False when none was written (no folder, too short, or the write failed)."""
    if folder is None or seconds < MIN_SECONDS:
        return False
    try:
        started = datetime.fromtimestamp(started_ns / 1e9, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        line = json.dumps({'time': started, 'seconds': round(seconds, 1), 'got': got, 'who': _who()}) + '\n'
        Path(folder).mkdir(parents=True, exist_ok=True)
        path = Path(folder) / WAITS_FILE
        lead = ''
        if path.exists() and path.stat().st_size:
            with open(path, 'rb') as existing:  # a torn last line has no newline: start a line of our own
                existing.seek(-1, os.SEEK_END)
                lead = '' if existing.read(1) == b'\n' else '\n'
        handle = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_BINARY', 0), 0o644)
        try:
            os.write(handle, (lead + line).encode('utf-8'))  # Windows: two at once may lose a line
        finally:
            os.close(handle)
    except Exception:  # noqa: BLE001  any failure: the run goes on exactly as without the record
        return False
    return True

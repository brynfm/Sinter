"""The token summary as last computed, kept beside the store: `here --json` and `board --json` ask on every mod tick,
and summing the store takes a large part of the call while it changes only at a scan (j540). One entry, keyed by the
store's and the code's file stamps and by what was asked; anything unreadable or unwritable means compute again.
Part of sessions.py (j207)."""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Callable, Sequence
from pathlib import Path


def _stamp_of(path: Path) -> list[int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return [stat.st_mtime_ns, stat.st_size]


def key(store: Path, files: Sequence[Path], asked: Sequence[object]) -> list:
    wal = _stamp_of(store.with_name(store.name + '-wal'))
    return [_stamp_of(store), wal if wal and wal[1] else None,  # an empty WAL comes and goes with readers
            [_stamp_of(path) for path in files], list(asked)]


def cached(path: Path, wanted: list, compute: Callable[[], dict | None]) -> dict | None:
    """`compute()`, or what it gave last time under the same key. None is not kept."""
    try:
        kept = json.loads(path.read_text(encoding='utf-8'))
        if kept['key'] == wanted:
            return kept['data']
    except (OSError, ValueError, KeyError, TypeError):
        pass
    data = compute()
    if data is not None:
        temporary = path.with_name(f'{path.name}.{os.getpid()}')
        try:  # replaced whole: a reader beside this write sees the old entry or the new one
            temporary.write_text(json.dumps({'key': wanted, 'data': data}), encoding='utf-8')
            os.replace(temporary, path)
        except OSError:  # a sandbox that reads the folder and cannot write it, or a reader holding the file
            with contextlib.suppress(OSError):
                temporary.unlink()
    return data

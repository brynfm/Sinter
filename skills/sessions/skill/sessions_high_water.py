"""High-water records, the writer (j248 S1 R1, R17): raises a session's record, never lowers it; a re-key, fork or
takeover inherits its parent's. Ids, ROOT and `now` only (item 6): no project, coordinator, sessions.db or caller
lookup, so S2's `pi session` raise verb and a Pi fork call these as they are. Re-exports the shared reader (R21).
Part of sessions.py, one module per area."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import outside_hook_core as core
import outside_hook_high_water as reader
from outside_hook_high_water import (  # noqa: F401 -- the reader's names, re-exported unchanged (R21)
    EXTERNAL, file_id, high_water_root, KNOWN, max_level_with_prefix, read_level, RECORD)
from outside_hook_privacy import LEVELS, Level
from sessions_base import Refusal, _stamp
from sessions_files import write_atomic

INHERITED = 'inherited'  # reason code of a record raised by inherit
EXTERNAL_HARNESS = 'external'  # the harness an `external:<name>` id names (sender titles use it, j325 T15)
UNWRITABLE = ('The high-water record of {session} could not be written ({error}), so nothing was delivered or moved. '
              'Try again once its folder is writable.')
CLAUDE_REFUSED = ("{session} is a Claude session: this version never writes a Claude session's high-water record, "
                  'so nothing was delivered or moved.')
LOCK_WAIT_S = 2.0  # a writer's wait for a record's lock (sessions.py verbs: as STATE_LOCK_WAIT_S); busy -> refused
_REASON = re.compile(r'[A-Za-z0-9_.:-]{1,64}')  # code-made reason codes only: a record holds no text (R17)


class HighWaterUnwritable(Refusal):
    """A record that could not be written (R17): the verb refuses before delivering anything; a re-key or takeover
    that cannot inherit does not happen."""


class ClaudeRecordRefused(HighWaterUnwritable):
    """R17 hardening (rev 2.5 N9): a Claude session's record is never written before S6; an explicit raise, so
    `python -O` refuses too."""


def record_harness(session_id: str) -> str:
    """`external`, `pi` or `antigravity` from the id; a Claude id (any other) raises ClaudeRecordRefused (review
    M4: never named as sessions_outside_rows.harness_of, which returns None for one)."""
    harness = _harness(session_id)
    if harness is None:
        raise ClaudeRecordRefused(CLAUDE_REFUSED.format(session=session_id))
    return harness


def _harness(session_id: str) -> str | None:
    if session_id.startswith(EXTERNAL):
        return EXTERNAL_HARNESS
    import sessions_outside_rows as outside_rows  # here, not at the top: it imports sessions_files (F5)
    return outside_rows.harness_of(session_id)


def raise_to(session_id: str, level: Level, reason: str, now: datetime) -> Level:
    """Raise the session's record to `level` at least; returns the level it holds after. Marker first, then the
    record whole (R1), read and written under the record's lock (review I1: two raisers never lower it). An id file_id
    refuses: nothing written, `restricted` (what it reads). A failed write or a lock still held after LOCK_WAIT_S
    raises HighWaterUnwritable."""
    record_harness(session_id)
    if level not in LEVELS or not _REASON.fullmatch(reason):
        raise ValueError(f'raise_to: level {level!r}, reason {reason!r}')
    name = file_id(session_id)
    if name is None:
        return 'restricted'
    try:
        folder = reader.root()
        with core.locked(core.lock_file(folder / (name + RECORD)), LOCK_WAIT_S):  # busy: LockBusy, an OSError
            top = _raise_locked(folder, name, session_id, level, reason, now)
    except OSError as error:
        raise HighWaterUnwritable(UNWRITABLE.format(session=session_id, error=type(error).__name__)) from error
    return top


def _raise_locked(folder: Path, name: str, session_id: str, level: Level, reason: str, now: datetime) -> Level:
    """raise_to's read and write, its lock held."""
    held = read_level(session_id)
    old = _stored(folder / (name + RECORD))
    top = reader.higher(held, level) or level
    kept = old.get('raisedAt') if top == held else None  # the moment it reached this level, when it did not rise
    listed = old.get('reasons')
    reasons = [code for code in (listed if isinstance(listed, list) else [])
               if isinstance(code, str) and _REASON.fullmatch(code)]
    record = {'level': top, 'raisedAt': kept if isinstance(kept, str) else _stamp(now),
              'reasons': [*reasons, *([reason] if reason not in reasons else [])]}
    (folder / KNOWN).mkdir(parents=True, exist_ok=True)
    (folder / KNOWN / name).touch()
    write_atomic(folder / (name + RECORD), json.dumps(record) + '\n')
    return top


def _stored(path: Path) -> dict[str, Any]:
    """The record as stored; unreadable or not an object -> empty (its level reads `restricted` meanwhile)."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def inherit(parent_id: str, child_id: str, now: datetime) -> None:
    """A re-key, fork or takeover: the child raised to the parent's level (never lowered). A parent with no record
    and no marker writes nothing; a failed write raises HighWaterUnwritable, so the caller's move does not happen.
    A Claude child (a /clear re-key) inherits nothing: no Claude record is written yet (R17), so inheriting could only
    fail (T14 C1). S6 removes the skip."""
    if _harness(child_id) is None:
        return
    level = read_level(parent_id)
    if level is not None:
        raise_to(child_id, level, INHERITED, now)

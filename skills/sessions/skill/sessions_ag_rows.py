"""Antigravity rows, the board's third class beside running and closed Claude sessions (spec D2): the chat state its
hook writes, busy or quiet by its age, a project's bound rows, the listing's cells.
Part of sessions.py, one module per area. Imports only base, files and store: sessions_directory imports this at top,
and sessions_ag (which imports sessions_directory) re-exports AG_PREFIX from here."""

from __future__ import annotations

import dataclasses
import json
import os
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_store as store
from sessions_base import _age, AG_PREFIX, _one_line, _parse_moment, _stamp, STUCK_ON_WORDS
from sessions_files import load_session_files, _reading, SessionFile
from sessions_state import env_value, state_dir

AG_BUSY_STALE_S = 1800  # spec D2 proposal: busy only while seenAt is newer; a long run_command sends no hook event
STATE_ENV = 'SINTER_AG_STATE'  # the chat state folder, for tests and a moved install; else under ~/.gemini
OUTSIDE = '(outside, unverified)'  # before a status an Antigravity chat wrote itself
NEVER_SEEN = 'never seen'
AG_TARGET = ('{name} is an Antigravity chat: this verb acts on Claude Code sessions only. Reach it with grant, queue, '
             'send --to external:{name}, or external release.')
AG_KIND = 'antigravity'  # a stand-in Row's kind (sessions_directory.ag_stand_ins): no record, walked beside running
AG_HEADING = 'Antigravity ({count}, outside Claude Code: grant, queue, send --to external:<name>):'
# spec D4: no message to send it; its next model call (the user's next message, or later in a turn) reads its backlog
GRANT_AG_LINE = '{name} is cleared for {what}: {line}. An Antigravity chat: it sees it at its next turn.'
_SPAN_BASE = datetime(2000, 1, 1, tzinfo=timezone.utc)  # any moment: _age's units for a span
SEEN_GRACE = timedelta(minutes=1)  # a seenAt this far ahead of now is a clock a little ahead; further: never seen


@dataclasses.dataclass(frozen=True)
class ChatState:
    """What the hook last wrote for one chat in this project: None, None, False when nothing readable is there."""
    project: str | None
    seen_at: str | None
    busy: bool


UNSEEN = ChatState(None, None, False)


@dataclasses.dataclass(frozen=True)
class AgRow:
    """A bound Antigravity row (named: running until j218 brings unreachable)."""
    name: str
    session_id: str
    status: str | None  # its own doing line, one line, sanitised; None when it set none
    seen_at: str | None
    busy: bool  # busy_now
    quiet: timedelta | None  # quiet_for
    open: int  # its open jobs
    stuck: str | None = None  # its own stuck line, one line, sanitised; None when it set none
    stuck_on: str = ''  # with stuck, as kept: user, blocked, or the conversation id it waits on
    stuck_on_name: str = ''  # stuck_on as shown: user, blocked, or that row's name


def is_ag(session_id: str) -> bool:
    """An Antigravity row's id (a Claude conversation id is a UUID: never this prefix)."""
    return session_id.startswith(AG_PREFIX)


def ag_state_dir(env: Mapping[str, str]) -> Path:
    given = env_value(env, 'AG_STATE')  # STATE_ENV names it in full
    return Path(given) if given else state_dir(Path.home() / '.gemini') / 'antigravity'


def chat_state(state_dir: Path, row_id: str, project: Path) -> ChatState:
    """`chats/<row_id>.json`: its `project`, `seenAt`, `busy`. Missing, damaged, or another project's (spec m1):
    UNSEEN. A seenAt that is no text, or a busy that is no true: as absent."""
    try:
        data = json.loads((state_dir / 'chats' / f'{row_id}.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return UNSEEN
    if not isinstance(data, dict) or not isinstance(data.get('project'), str) \
            or os.path.normcase(data['project']) != os.path.normcase(str(project)):
        return UNSEEN
    seen = data.get('seenAt')
    return ChatState(data['project'], seen if isinstance(seen, str) else None, data.get('busy') is True)


def _bounded(state: ChatState, now: datetime) -> ChatState:
    """B3a-M2: a seenAt out of datetime's range (OverflowError) or past now + SEEN_GRACE reads as never seen: else the
    listing crashes or the chat reads busy for good."""
    try:
        moment = _parse_moment(state.seen_at)
    except OverflowError:
        moment = None
    if state.seen_at is not None and (moment is None or moment > now + SEEN_GRACE):
        return dataclasses.replace(state, seen_at=None, busy=False)
    return state


def _seen_age(state: ChatState, now: datetime) -> timedelta | None:
    moment = _parse_moment(state.seen_at)
    return None if moment is None else max(now - moment, timedelta(0))


def busy_now(state: ChatState, now: datetime) -> bool:
    """Busy, and seen within AG_BUSY_STALE_S."""
    age = _seen_age(state, now)
    return state.busy and age is not None and age < timedelta(seconds=AG_BUSY_STALE_S)


def quiet_for(state: ChatState, now: datetime) -> timedelta | None:
    """How long since it was seen, once that is AG_BUSY_STALE_S or more; None before, or never seen."""
    age = _seen_age(state, now)
    return age if age is not None and age >= timedelta(seconds=AG_BUSY_STALE_S) else None


def seen_minutes(row: AgRow, now: datetime) -> int | None:
    """Whole minutes since the chat's hook last saw it (idle or quiet: the board's j78 line); None: never seen."""
    moment = _parse_moment(row.seen_at)
    return None if moment is None else int(max(now - moment, timedelta(0)).total_seconds() // 60)


def ag_rows(project: Path, env: Mapping[str, str], now: datetime,
            files: Mapping[str, SessionFile] | None = None) -> list[AgRow]:
    """The project's bound Antigravity rows, by name; `files`: its session files, read already."""
    files = load_session_files(project) if files is None else files
    bound = sorted((file for sid, file in files.items() if is_ag(sid) and file.name),
                   key=lambda file: (file.name or '').casefold())
    if not bound:
        return []
    with _reading(project) as conn:
        keys = {file.session_id: store.key_of(conn, file.session_id) if conn is not None else None for file in bound}
        counts = {sid: len(store.open_jobs(conn, key)) if conn is not None and key is not None else 0
                  for sid, key in keys.items()}
    state_dir = ag_state_dir(env)
    rows = []
    for file in bound:
        state = _bounded(chat_state(state_dir, file.session_id, project), now)
        doing = _one_line(store.sanitize(file.status.doing)) if file.status is not None else ''
        stuck = _one_line(store.sanitize(file.status.stuck)) if file.status is not None else ''
        rows.append(AgRow(name=file.name or '', session_id=file.session_id, status=doing or None,
                          seen_at=state.seen_at, busy=busy_now(state, now), quiet=quiet_for(state, now),
                          open=counts[file.session_id], stuck=stuck or None,
                          stuck_on=file.status.stuck_on if file.status is not None and stuck else '',
                          stuck_on_name=_stuck_on_shown(file, files) if stuck else ''))
    return rows


def _stuck_on_shown(file: SessionFile, files: Mapping[str, SessionFile]) -> str:
    """user or blocked, else the waited-on session's name (its id start when it has none)."""
    on = file.status.stuck_on if file.status is not None else ''
    if on in STUCK_ON_WORDS:
        return on
    other = files.get(on)
    return _one_line(store.sanitize(other.name or '')) if other is not None and other.name else on[:8]


def _quoted(row: AgRow) -> str | None:
    """Its own lines, each marked as outside text: doing, then what it is stuck on."""
    parts = ([f'{OUTSIDE} "{row.status}"'] if row.status else []) + (
        [f'stuck on {row.stuck_on_name}: {OUTSIDE} "{row.stuck}"'] if row.stuck else [])
    return '; '.join(parts) or None


def ag_cells(row: AgRow, place: str | None = None) -> tuple[str, ...]:
    """The listing's columns for one row: name, state, id start, its own status (quoted: an outside chat wrote it);
    the board's adds why it holds a place (`_place`)."""
    seen = _parse_moment(row.seen_at)
    if row.quiet is not None:
        state = 'quiet ' + _age(_stamp(_SPAN_BASE), _SPAN_BASE + row.quiet)
    elif seen is None:
        state = NEVER_SEEN
    else:
        state = ('busy' if row.busy else 'idle') + f', seen {_stamp(seen)}'
    return (_one_line(store.sanitize(row.name)), state, row.session_id[:11],
            ' '.join(([f'({row.open} open)'] if row.open else []) + ([f'holds a place: {place};'] if place else [])
                     + [_quoted(row) or 'No status.']))


def ag_item(row: AgRow, place: str | None) -> dict:
    """board --json `antigravity[]` (spec D2 [I1]): one row, keys cased as `sessions[]` items'; seenAt as the
    board's stamps, place None or why it holds one."""
    seen = _parse_moment(row.seen_at)
    return {'name': row.name, 'id': row.session_id, 'status': _quoted(row),
            'seenAt': _stamp(seen) if seen is not None else None, 'busy': row.busy,
            'quietSeconds': int(row.quiet.total_seconds()) if row.quiet is not None else None, 'open': row.open,
            'place': place}

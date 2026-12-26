"""What a beat writes in the project's sessions folder: the board page with its data, and live.json, the running Claude chats
`restore` opens again. No write of the store covers a file: before each, the seat and the file's age are asked again under
the lock every writer of the page takes. Part of sessions.py."""
from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta
from pathlib import Path

import sessions_role_lines as role_lines
import sessions_store as store
import sessions_user_view as user_view
from sessions_base import _parse_moment, _stamp, FILES_DIR
from sessions_beat import Beat, in_the_seat, WINDOW
from sessions_coordination import file_lock
from sessions_coordinator_gate import machine_view
from sessions_files import _claim, _reading, _writing, data_script, write_atomic
from sessions_own_folder import own_folder
from sessions_publish import (_own_text, _parse_board_data, BOARD_NAME, copy_page, dashboard_data, PAGE_FILES, page_folder, read_board,
                              ROLES_BUSY, ROLES_PATCH_LOCK, TICK)

NEXT_FROM_TICK = timedelta(minutes=10)  # a lone chat's ticks are this far apart: the page calls data old past two of them
CLOCK_SLACK = timedelta(seconds=5)
LIVE = 'live.json'
LIVE_MARK = 'beatLive'  # the store's setting: since when beats miss which chat
GRACE = timedelta(minutes=15)  # missed on end for this long, a chat leaves live.json; as the mod's LIVE_GRACE_MS
KEEP = timedelta(hours=24)  # LIVE_KEEP_MS
AHEAD = timedelta(minutes=5)  # LIVE_AHEAD_MS
STAMP_AGAIN = timedelta(minutes=10)  # LIVE_LIST_MS
PAUSE = timedelta(minutes=12)  # no beat for longer: nobody looked, so nothing was missed
SESSION_ID = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')


@contextlib.contextmanager
def _locked(beat: Beat) -> Iterator[None]:
    with file_lock(beat.project / FILES_DIR / ROLES_PATCH_LOCK, ROLES_BUSY):
        yield


def _is_seat(beat: Beat) -> bool:
    """The seat is still the one this beat began for."""
    with _reading(beat.project) as conn:
        return conn is not None and in_the_seat(beat, conn) is not None


def _is_newer(beat: Beat, stamp: object) -> bool:
    """Written since this beat began. Ahead of this moment: by a clock set back since, which says nothing."""
    at = _parse_moment(str(stamp or ''))
    return at is not None and beat.now < at <= beat.now + beat.elapsed() + CLOCK_SLACK


def page(beat: Beat) -> bool:
    """The page and its data, as `board --publish` writes them and always as the user sees them, whoever caused the beat."""
    folder = own_folder(beat.project, 'dashboard')
    if all((page_folder() / name).is_file() for name in PAGE_FILES):
        copy_page(page_folder(), folder)
    caller, state_of = machine_view(beat.root, beat.project)
    with user_view.shown_as_user():
        beat.shared['board'] = read_board(beat.root, caller, beat.env, beat.now, state_of)
        return write_data(beat)


def write_data(beat: Beat) -> bool:
    """The board this beat read, its roles read again under the lock."""
    board = beat.shared.get('board')
    if not isinstance(board, dict):
        return False
    target = own_folder(beat.project, 'dashboard') / 'board-data.js'
    with _locked(beat):
        caller, state_of = machine_view(beat.root, beat.project)
        with user_view.shown_as_user():
            roles = role_lines.board_roles(beat.root, caller, None, beat.now, state_of, beat.env)
        next_in = TICK if beat.by == WINDOW else NEXT_FROM_TICK
        text = data_script(BOARD_NAME, dashboard_data({**board, **roles}, None, beat.now, next_in, *_said(beat)))
        # seat and age last: the mod of a Claude chat that took the seat meanwhile writes without this lock
        before = ((_parse_board_data(_own_text(target)) or {}).get('mod') or {}).get('writtenAt')
        if not _is_seat(beat) or _is_newer(beat, before):
            return False
        write_atomic(target, text)
    return True


def _said(beat: Beat) -> tuple[Sequence[dict], Sequence[dict]]:
    """The last notices, and the last replies to the side bar's requests."""
    from sessions_beat_requests import replies  # call time: it loads most of the rest
    with _reading(beat.project) as conn:
        kept = store.get_setting(conn, NOTICES) if conn is not None else None
        answered = replies(conn) if conn is not None else []
    items = kept.get('items') if isinstance(kept, dict) else None
    return items if isinstance(items, list) else [], answered


NOTICES = 'beatNotices'  # the store's setting: what the user was told, and the last ones for the page


def live_list(beat: Beat) -> bool:
    """The running Claude chats. A restart shows none, then a few: a chat leaves the list only once beats have missed it for
    GRACE on end, and none does while no chat runs at all."""
    board = beat.shared.get('board')
    if not isinstance(board, dict):
        return False
    rows = [{'id': row['id'], 'name': row.get('name'), 'coordinator': False, 'at': _stamp(beat.now)}
            for row in board.get('sessions', []) if SESSION_ID.fullmatch(str(row.get('id')))]
    path = own_folder(beat.project) / LIVE
    with _locked(beat):
        old = _live_rows(path)
        if not _is_seat(beat) or any(_is_newer(beat, row['at']) for row in old):
            return False
        missing = _missed(beat, {str(row['id']) for row in rows}, [str(row['id']) for row in old])
        if not rows:
            return False
        seen = {row['id'] for row in rows}
        rows += [{'id': row['id'], 'name': row['name'], 'coordinator': False, 'at': row['at']} for row in old
                 if row['id'] not in seen and _is_kept(beat.now, row['at'], missing.get(str(row['id'])))]
        stamps = [at for at in (_parse_moment(str(row['at'])) for row in old) if at is not None]
        if _shape(rows) == _shape(old) and stamps and beat.now - max(stamps) < STAMP_AGAIN:
            return False
        write_atomic(path, json.dumps(rows, ensure_ascii=False))
    return True


def _live_rows(path: Path) -> list[dict]:
    try:
        found = json.loads(_own_text(path) or '[]')
    except ValueError:
        return []
    return [{'id': row['id'], 'name': row['name'] if isinstance(row.get('name'), str) else None,
             'coordinator': row.get('coordinator') is True, 'at': row.get('at')}
            for row in (found if isinstance(found, list) else [])
            if isinstance(row, dict) and isinstance(row.get('id'), str) and SESSION_ID.fullmatch(row['id'])]


def _missed(beat: Beat, running: set[str], listed: Sequence[str]) -> dict[str, str]:
    """Since when each listed chat has been missed, this beat counted."""
    _claim(beat.project)
    with _writing(beat.project) as conn:
        kept = store.get_setting(conn, LIVE_MARK)
        last = _parse_moment(str(kept.get('at'))) if isinstance(kept, dict) else None
        before = kept.get('missing') if isinstance(kept, dict) else None
        goes_on = running and last is not None and timedelta(0) <= beat.now - last <= PAUSE and isinstance(before, dict)
        missing = {name: str(before.get(name) or _stamp(beat.now)) if goes_on and isinstance(before, dict) else _stamp(beat.now)
                   for name in listed if name not in running} if running else {}
        store.set_setting(conn, LIVE_MARK, {'at': _stamp(beat.now), 'missing': missing})
    return missing


def _is_kept(now: datetime, stamp: object, missed: str | None) -> bool:
    at, since = _parse_moment(str(stamp or '')), _parse_moment(missed or '')
    return at is not None and -AHEAD <= now - at < KEEP and (since is None or now - since < GRACE)


def _shape(rows: Sequence[dict]) -> list[tuple]:
    return [(row['id'], row['name'], row['coordinator']) for row in rows]

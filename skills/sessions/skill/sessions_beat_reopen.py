"""Which closed chat with planned work a window is asked to open while a chat outside Claude coordinates: by the rule of the
coordinator mod (mods/coordinator/hooks/decide.ts reopenChoice, a test compares them), and only for an item the plan itself
would go on with. Written as the mod writes it: one file, taken by one window. Part of sessions.py."""
from __future__ import annotations

import contextlib
import dataclasses
import io
import json
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

import sessions_halt
import sessions_role_store as roles
import sessions_store as store
import sessions_user_view as user_view
from sessions_base import _stamp, REOPEN_FAILED_FILE, REOPEN_FILE, State
from sessions_beat import _failed, Beat, in_the_seat, WINDOW
from sessions_beat_page import _is_seat, _locked
from sessions_board import board_data
from sessions_busy import run_busy
from sessions_coordination import _plan_named, plan_items
from sessions_coordinator_gate import machine_view
from sessions_day import _item_row, _jobs
from sessions_directory import build_directory, Caller, Directory, Row
from sessions_files import _claim, _reading, _writing, load_session_files, once_saved, SessionFile, write_atomic
from sessions_own_folder import own_folder
from sessions_plan_run import _raw, Outside
from sessions_publish import _own_text
from sessions_reopen import reopen_pending
from sessions_seat import Seated

MARK = 'beatReopens'  # the store's setting: today's tries by chat, as the mod's memory `reopens`
ATTEMPTS = 2  # since it last ran; as the mod's REOPEN_ATTEMPTS
ATTEMPTS_A_DAY = 4  # REOPEN_ATTEMPTS_TOTAL
LATEST = timedelta(seconds=45)  # of a beat's 60: past it no try is counted, as its file might not be written any more
ASKED = 'closed chat asked open'  # role_log's action


class Choice(NamedTuple):
    target: str | None  # the chat to open
    item: str | None  # the plan item it is opened for
    failed: dict[str, str]  # the chats given up for today, with the date
    tries: dict[str, dict]


def choice(board: Mapping, kept: Mapping, now: datetime, why_not: Callable[[str, str], str | None],
           listed: Mapping[str, str] | None = None) -> Choice:
    """The first plan item that wants its closed chat open; pure. `why_not`: the plan's own reason against an item, given the
    item's id and its chat's. `listed`: the chats given up as the board's file has them; one of today that `kept` does not know
    was given up under a Claude coordinator, and stays so until it is back."""
    today, wait = (board.get('today') or {}).get('date'), board.get('reopenWaitMinutes')
    if today is None or wait is None:
        return Choice(None, None, {}, {})
    at, wait_ms = now.timestamp() * 1000, wait * 60_000
    closed = {bar['id']: bar for bar in reversed(board.get('closedBars') or [])}  # of two the first counts
    running = {row['id'] for row in board.get('sessions') or ()}
    names = {row.get('name') for row in board.get('sessions') or () if row.get('name')}

    def is_back(chat: str) -> bool:
        """Running, no longer listed as closed, or running under a new id that carries its name."""
        return chat in running or chat not in closed or closed[chat].get('name') in names

    tries = {chat: {**tried, 'attempts': 0} if is_back(chat) else dict(tried)
             for chat, tried in kept.items() if tried.get('day') == today}
    failed = {chat: day for chat, day in (listed or {}).items() if day == today and chat not in tries and not is_back(chat)}
    failed |= {chat: today for chat, tried in tries.items() if _is_spent(tried) and at - tried['at'] >= wait_ms and not is_back(chat)}
    is_pending = board.get('reopening') is not None or any(
        tried['attempts'] > 0 and at - tried['at'] < wait_ms and not is_back(chat) for chat, tried in tries.items())
    day = board.get('day') or {}
    of_now = day.get('atOnceNow')
    places = of_now if of_now is not None else day.get('atOnce') or 0
    if (board.get('halt') or not day.get('open') or day.get('pausedUntil') or day.get('room') is not True or is_pending
            or (day.get('working') or 0) >= places):
        return Choice(None, None, failed, tries)
    plan = board.get('reopenPlan') if board.get('reopenPlan') is not None else board.get('planNotRunning')
    for item in plan or ():
        chat, hold = item['id'], item.get('hold')
        bar = closed.get(chat)
        if (bar is None or bar.get('coordinator') or chat == (board.get('coordinator') or {}).get('id') or bar.get('transcriptGone')
                or is_back(chat) or bar.get('reopenFailed') or hold == 'parked' or _is_spent(tries.get(chat))):
            continue
        # a chat whose planned job waits for the user's answer is opened to show the question
        asks = hold == 'user' and (bar.get('work') or 0) > 0 and (
            (bar.get('ready') or 0) > 0 if bar.get('openMe') else bar.get('openMe') is False and bar.get('ready') == 0)
        if (asks or (hold is None and bar.get('openMe'))) and why_not(item['item'], chat) is None:
            return Choice(chat, item['item'], failed, tries)
    return Choice(None, None, failed, tries)


def _is_spent(tried: Mapping | None) -> bool:
    return tried is not None and (tried['attempts'] >= ATTEMPTS or tried['total'] >= ATTEMPTS_A_DAY)


def _tried(tries: Mapping[str, dict], chat: str, day: str, now: datetime) -> dict[str, dict]:
    before = tries.get(chat) or {'attempts': 0, 'total': 0}
    return {**tries, chat: {'day': day, 'attempts': before['attempts'] + 1, 'total': before['total'] + 1,
                            'at': int(now.timestamp() * 1000)}}


def _kept(conn: store.Connection) -> dict[str, dict]:
    kept = store.get_setting(conn, MARK)
    return {chat: tried for chat, tried in kept.items() if isinstance(tried, dict) and {'day', 'attempts', 'total', 'at'} <= tried.keys()
            } if isinstance(kept, dict) else {}


def _is_busy(beat: Beat) -> bool:
    """As the mod asks: a chat writes little, so a full disk does not hold it. No clean answer counts as busy."""
    with contextlib.redirect_stdout(io.StringIO()):
        return run_busy(beat.env, as_json=True, ignore_disk=True) != 0


def _why_not(beat: Beat, conn: store.Connection, seated: Seated, directory: Directory, files: Mapping[str, SessionFile],
             number: str, chat: str) -> str | None:
    """What the plan would say against the item if its chat were running."""
    item = next((each for each in plan_items(seated.record.data) if each['id'] == number), None)
    if item is None or item['state'] == 'done' or _item_row(item, directory) is not None:
        return 'nothing to open'
    named = _plan_named(item['tasks'])
    jobs, _ = _jobs(beat.project, named)
    is_open = [job for job in named if job in jobs and jobs[job]['closed_at'] is None]
    if not is_open:
        return 'job unavailable'
    # the directory knows running chats alone: this one's file, and the ids it had before a /clear, are added
    file = files.get(chat)
    former = [chat, item['sessionId'], *(file.former_ids if file is not None else ())]
    known = dataclasses.replace(directory, aliases={**directory.aliases, **dict.fromkeys(former, chat)},
                                files={**directory.files, **({chat: file} if file is not None else {})})
    row = Row(name=directory.display.get(chat), address=None, status='closed', short_id=chat[:8], session_id=chat, note=None,
              is_you=False, changed=False, folder=beat.project.name, kind='closed', open=0, waiting_on=None)
    return Outside(str(seated.seat.chat), conn).why_not(item, row, is_open, seated.record, known, jobs)


def reopen(beat: Beat) -> bool:
    """The last step of a window's beat: whether a window was asked to open a chat. The try is saved before the file is written:
    a process that ends between costs a try, never an uncounted one."""
    board = beat.shared.get('board')
    if beat.by != WINDOW or not isinstance(board, dict):
        return False
    with _reading(beat.project) as conn:
        kept = _kept(conn) if conn is not None else {}
    first = choice(board, kept, beat.now, lambda item, chat: None, _listed(beat))
    if first.tries != kept:
        with _writing(beat.project) as conn:
            if in_the_seat(beat, conn) is not None:
                store.set_setting(conn, MARK, first.tries)
    _say_failed(beat, first.failed)
    # the plan's own reasons before the look at the computer: an item it will never give stands there all day
    if first.target is None or not _is_wanted(beat, board, first.tries) or _is_busy(beat):
        return False
    # that look took its time, and a plan run or a command may have filled the place since: all of it read again
    now = beat.now + beat.elapsed()
    with _reading(beat.project) as conn:
        before = _raw(conn) if conn is not None else None
    caller, state_of = machine_view(beat.root, beat.project)
    with user_view.shown_as_user():
        directory, files = _chats(beat, now, caller, state_of)
        board = board_data(beat.root, caller, directory, files, now, state_of, beat.env)
    if reopen_pending(directory, now) is not None:
        return False
    _claim(beat.project)
    with _writing(beat.project) as conn:
        seated = in_the_seat(beat, conn)
        if (seated is None or before is None or _raw(conn) != before or sessions_halt.standing_in(conn) is not None
                or beat.elapsed() > LATEST):
            return False
        found = choice(board, _kept(conn), now, lambda item, chat: _why_not(beat, conn, seated, directory, files, item, chat))
        chat = found.target
        if chat is None:
            return False
        tries = _tried(found.tries, chat, board['today']['date'], now)
        store.set_setting(conn, MARK, tries)
        roles.log(conn, _stamp(now), roles.COORDINATOR, seated.seat.revision, beat.member, ASKED,
                  {'by': WINDOW, 'for': seated.seat.member, 'item': found.item, 'chat': store.key_of(conn, chat)})
    once_saved(lambda: _ask(beat, chat, tries[chat], found.tries.get(chat)))
    return True


def _chats(beat: Beat, now: datetime, caller: Caller, state_of: Callable[[int, int | None], State]
           ) -> tuple[Directory, dict[str, SessionFile]]:
    return build_directory(beat.root, beat.env, now, state_of, caller=caller), load_session_files(beat.project)


def _is_wanted(beat: Beat, board: Mapping, tries: Mapping) -> bool:
    """Whether the plan would go on with an item that `choice` finds."""
    with user_view.shown_as_user():
        directory, files = _chats(beat, beat.now, *machine_view(beat.root, beat.project))
    with _reading(beat.project) as conn:
        seated = in_the_seat(beat, conn) if conn is not None else None
        return conn is not None and seated is not None and choice(
            board, tries, beat.now, lambda item, chat: _why_not(beat, conn, seated, directory, files, item, chat)).target is not None


def _ask(beat: Beat, chat: str, tried: dict, before: dict | None) -> None:
    """The file. Surely not written: the try is taken back, and one line says why; else it stays counted."""
    is_done = False
    try:
        path = own_folder(beat.project, 'dashboard') / REOPEN_FILE
        with _locked(beat):
            if _is_seat(beat):
                at = (beat.now + beat.elapsed()).astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
                write_atomic(path, json.dumps({'id': chat, 'at': at}))
            is_done = True
    except Exception as error:  # noqa: BLE001 - said in the log: the beat's answer stands
        if not is_done:
            with _writing(beat.project) as conn:
                kept = _kept(conn)
                if in_the_seat(beat, conn) is not None and kept.get(chat) == tried:
                    others = {other: its for other, its in kept.items() if other != chat}
                    store.set_setting(conn, MARK, {**others, **({chat: before} if before is not None else {})})
        _failed(beat, 'closed chat', error)


def _listed(beat: Beat) -> dict[str, str]:
    """The chats given up, as the board's file has them: this beat's or, before the seat moved, the mod's."""
    try:
        found = json.loads(_own_text(own_folder(beat.project, 'dashboard') / REOPEN_FAILED_FILE) or '{}')
    except ValueError:
        return {}
    return {chat: day for chat, day in found.items() if isinstance(day, str)} if isinstance(found, dict) else {}


def _say_failed(beat: Beat, failed: Mapping[str, str]) -> None:
    """The chats given up for today, which the board names as such; written when the list changes."""
    path = own_folder(beat.project, 'dashboard') / REOPEN_FAILED_FILE
    before, text = _own_text(path), json.dumps(failed)
    if before != text and (before or failed):
        with _locked(beat):
            if _is_seat(beat):
                write_atomic(path, text)

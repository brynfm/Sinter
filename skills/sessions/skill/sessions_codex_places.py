"""j774: a Codex chat holding an open coordinator task holds one of the project's places (spec
docs/2026-12-19-j774-codex-task-places-spec.md). The read is sessions_msg_task.open_tasks, once per listing
(Directory.codex_tasks); here: its place rows, their text, the board's items, the release and the send's warning.
Part of sessions.py, one module per area."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_base  # process_state read at call time (the test seam)
import sessions_msg_store as msg_store
import sessions_msg_task as msg_task
import sessions_store as store
from sessions_base import _one_line, _parse_stamp, Refusal, _stamp
from sessions_coordination import Coordinator, project_coordinator
from sessions_directory import build_directory, Caller, Directory, find_caller, Row
from sessions_files import _writing

CODEX_KIND = 'codex'  # a place row's kind: never a Claude record, never an outside stand-in
CHAT_ID = re.compile(r'codex-[0-9a-f]{8}')  # sessions_msg_store.mint_codex_id's ids
GRANT_CHAT = ('{chat_id} is a Codex chat: it takes work by a task message (msg send --to {chat_id} --kind task), '
              'never a grant; --count 0 frees its place.')
RELEASED = 'Released {tasks}: {chat} no longer holds a place for them.'
NOTHING = '{chat} holds no open task: nothing to release.'
HINT = "free a Codex chat's task place ({commands}), "
RELEASE = 'grant {chat_id} --count 0'  # one per Codex holder in HINT
FULL = ('Places full: {held} of {places} held ({names}); the task is sent all the same. Free one (grant ID --count 0) '
        'or ask the user to raise it (day set --at-once N).')


def is_chat(text: str | None) -> bool:
    return text is not None and CHAT_ID.fullmatch(text.strip()) is not None


def stand_ins(directory: Directory) -> list[Row]:
    """A Row per Codex chat holding an open task, beside `running` in `_working` (no record: `_place` says 'task')."""
    return [Row(name=_label(hold), address=None, status='task', short_id=chat, session_id=chat, note=None,
                is_you=False, changed=False, folder=directory.root.name or str(directory.root), kind=CODEX_KIND,
                open=len(hold.tasks), waiting_on=None)
            for chat, hold in directory.codex_tasks.items()]


def _label(hold: msg_task.CodexHold) -> str:
    return _one_line(store.sanitize(hold.label)) or 'Codex chat'


def place_name(directory: Directory, row: Row) -> str:
    """`<label> (codex-xxxxxxxx): task m<id> since HH:MM` (its oldest open task, local time) + ` +N more`."""
    hold = directory.codex_tasks.get(row.session_id)
    if hold is None or not hold.tasks:
        return f'{row.name or row.short_id}: task'
    message_id, sent = hold.tasks[0]
    moment = _parse_stamp(sent)
    since = f' since {moment.astimezone().strftime("%H:%M")}' if moment is not None else ''
    more = f' +{len(hold.tasks) - 1} more' if len(hold.tasks) > 1 else ''
    return f'{_label(hold)} ({row.session_id}): task m{message_id}{since}{more}'


def board_items(directory: Directory) -> list[dict]:
    """board --json `codexPlaces[]`: one item per Codex chat holding a place, its oldest open task."""
    return [{'chat': chat, 'label': _label(hold), 'task': f'm{hold.tasks[0][0]}', 'since': hold.tasks[0][1],
             'more': len(hold.tasks) - 1} for chat, hold in directory.codex_tasks.items() if hold.tasks]


def release_hint(working: Iterable[Row]) -> str:
    """grant's full-day refusal: the way to free each Codex holder's place, '' when none holds one."""
    chats = [row.session_id for row in working if row.kind == CODEX_KIND]
    return HINT.format(commands=' or '.join(RELEASE.format(chat_id=chat) for chat in chats)) if chats else ''


def run_release(caller: Caller, coordinator: Coordinator, session: str, count: int, now: datetime) -> int:
    """`grant <codex chat> --count 0` (R2): a `task released` line for each of its open tasks, by the coordinator."""
    chat = session.strip()
    if count:
        raise Refusal(GRANT_CHAT.format(chat_id=chat))
    with _writing(msg_store.task_root(caller.root)) as conn:  # where the msg verbs stored its tasks
        key = store.key_of(conn, caller.session_id or coordinator.holder)
        ids = msg_task.release(conn, _stamp(now), str(key) if key is not None else None, chat, now)
    print(RELEASED.format(tasks=', '.join(f'm{each}' for each in ids), chat=chat) if ids
          else NOTHING.format(chat=chat))
    return 0


def print_full(root: Path, env: Mapping[str, str], now: datetime, chat: str) -> None:
    """After a task send (R9): one warning line when the day's places were already full without `chat`."""
    import sessions_day  # sessions_day imports this module
    from sessions_pace import places_now
    caller = find_caller(root, env)
    coordinator = project_coordinator(caller.root)
    day = coordinator.day if coordinator is not None else None
    if coordinator is None or day is None or not day.open:
        return
    directory = build_directory(root, env, now, sessions_base.process_state, caller=caller)
    working = sessions_day._working(coordinator, directory, caller.own, now)
    places = places_now(day, coordinator, caller.root, now, env)[0]
    if len([row for row in working if row.session_id != chat]) < places:
        return
    names = ', '.join(sessions_day._place_name(coordinator, row, directory, now) for row in working)
    print(FULL.format(held=len(working), places=places, names=names))

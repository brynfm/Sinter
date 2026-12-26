"""When the Codex chat that coordinates is told of its plan: at its end, or held up by what only the coordinator can change. Each
state once a day, few a day: a ring is a turn that costs the user's Codex allowance. Part of sessions.py."""
from __future__ import annotations

import contextlib
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path

import sessions_claude_wake as claude_wake
import sessions_coordinator_store as marks
import sessions_halt
import sessions_msg_ring as msg_ring
import sessions_msg_store as msg_store
import sessions_store as store
from sessions_accounts import LIMIT
from sessions_base import _one_line, _parse_moment, _stamp
from sessions_beat import Beat, in_the_seat, standing, WINDOW
from sessions_coordination import CoordinatorRecord, plan_items, record_from
from sessions_coordinator_gate import CoordinatorCaller, MEMBER_ADDRESS, USED
from sessions_files import _claim, _reading, _writing, load_session_files, once_saved
from sessions_msg_ring import NEVER_WENT_OUT, RING_TRIES
from sessions_plan_run import NOT_RUNNING, Ran, THROWN_OUT
from sessions_seat import Seated

MARK = 'beatRing'  # the store's setting: the states the last beat saw
HANDED = 'beatRingHanded'  # the store's setting: a ring that a window's beat claimed, for the process that sends it
HANDED_WITHIN = timedelta(seconds=60)  # not taken by then: that process never began
RING, RING_FAILED, READ = 'plan ring', 'plan ring failed', 'plan read'  # msg_log's actions
AN_HOUR, A_DAY = 2, 8  # tries, a failed one too, whoever holds the seat
AGAIN = timedelta(hours=1)  # after a try that failed and may yet have begun a turn
ROLE_STAMP = '%Y-%m-%dT%H:%M:%S%z'  # role_log's stamps have the local offset
AT_WORK = timedelta(minutes=10)  # since its last command: it is at work, or the user talks to it
IDLE_MINUTES = 10  # as decide.ts's STALL_MINUTES
AT_END, HELD, IDLE, UNSTARTED, FIRST = 'end', 'held', 'idle', 'unstarted', 'first'


def _plan_states(seated: Seated) -> dict[str, str]:
    """What the pacing record alone says of the plan: its states, each with its words."""
    day, data = seated.record.day, seated.record.data
    items = plan_items(data)
    if day is None or not day.open or not items:
        return {}
    ids = ','.join(f"{item['id']}={item['tasks']}" for item in items)
    if all(item['state'] == 'done' for item in items):
        return {f'{AT_END}:{ids}': f'The plan is at its end: {len(items)} of {len(items)} done.'}
    ran, waiting = data.get(marks.RUNS_FROM), ','.join(item['id'] for item in items if item['state'] == 'pending')
    has_begun = isinstance(ran, dict) and ran.get('chat') == seated.seat.chat and ran.get('revision') == seated.seat.revision
    return {} if has_begun or not waiting else {f'{FIRST}:{seated.seat.revision}:{waiting}': ''}


def _held_states(seated: Seated, ran: Ran, rows: Mapping[str, Mapping], board: object) -> dict[str, str]:
    """The items that wait for what the coordinator alone can change: a closed chat that no window will open is one."""
    found = {}
    board = board if isinstance(board, dict) else {}
    closed = {bar['id']: bar for bar in board.get('closedBars') or ()}
    lost = {entry['item']: _is_lost(closed.get(entry['id'])) for entry in board.get('reopenPlan') or board.get('planNotRunning') or ()}
    for item in plan_items(seated.record.data):
        why = ran.blocked.get(item['id'], '')
        status = (rows.get(ran.chats.get(item['id'], item['sessionId'])) or {}).get('status') or {}
        is_stuck = why == 'stuck' and status.get('stuckKind') in ('session', 'blocked')  # else the user's to answer
        if is_stuck or why in (THROWN_OUT, 'job unavailable') or 'no longer its job' in why:
            found[f"{HELD}:{item['id']}={item['tasks']}:{why}"] = ''
        elif item['state'] != 'done' and lost.get(item['id']):
            found[f"{HELD}:{item['id']}={item['tasks']}:{NOT_RUNNING}"] = ''
    return found


def _is_lost(bar: Mapping | None) -> bool:
    """No row of a closed chat on the board, its conversation file gone, or its tries used up."""
    return bar is None or bool(bar.get('transcriptGone') or bar.get('reopenFailed'))


def _idle_states(conn: store.Connection, project: Path, seated: Seated, rows: Mapping[str, Mapping], now: datetime) -> dict[str, str]:
    """Chats that stopped in the middle of a job of the plan, or before it though they were woken, with nothing that explains it."""
    files, found = load_session_files(project), {}
    for name, row in rows.items():
        status, until = row.get('status') or {}, _parse_moment(str(row.get('limitedUntil') or ''))
        idle = row.get('idleMinutes') or 0
        if (row.get('isBusy') or idle < IDLE_MINUTES or row.get('park') is not None or row.get('waitsOn') is not None
                or row.get('state') == 'waiting' or status.get('stuck') or (until is not None and until > now)
                or row.get('agents') or row.get('backgroundRunning') or any(not ask.get('answered') for ask in row.get('asks') or ())):
            continue
        file, grant = files.get(name), next((each for each in seated.record.grants if each.session_id == name), None)
        if file is None or grant is None:
            continue
        key = store.key_of(conn, name)
        stopped = {f'{IDLE}:{name}:j{number}': f'with j{number} open' for number in claude_wake.begun_jobs(conn, grant, file.starts).is_open}
        spent = claude_wake.wake_spent(conn, key, grant, file, now) if key is not None else None
        if spent is not None:  # its next job alone: the one after it is then new once this is closed
            step = f'j{spent.jobs[0]}' if spent.jobs else grant.granted
            # all of them: which one it could start is not known here
            what = ' or '.join(f'j{number}' for number in spent.jobs) or 'what it was cleared for'
            stopped[f'{UNSTARTED}:{name}:{step}'] = f'and has not started {what}'
        for state, words in stopped.items():
            address = MEMBER_ADDRESS.format(member_id=key or name)  # never its name: a chat picks that itself
            found[state] = (f"{_one_line(str(row.get('name') or row.get('shortId')))} has been idle for {idle} min {words}: ask it with "
                            f'`{address} --text "<the question>"`.')
    return found


def _rows(board: object) -> dict[str, Mapping]:
    return {row['id']: row for row in board.get('sessions') or ()} if isinstance(board, dict) else {}


def _told(conn: store.Connection, now: datetime, opened: str, used: datetime | None) -> tuple[set[str], list[datetime]]:
    """The states told or read since the local day began, and when each try of a ring was made. A plan at its end or not begun
    since the plan's own day opened, at `opened`: midnight makes neither new. A try that may have begun a turn has told them
    for AGAIN, and for good once the holder `used` a command after it or RING_TRIES were made."""
    midnight, at_open = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0), _parse_moment(opened)
    of_the_day = at_open if at_open is not None and at_open <= now else midnight
    found, tries, unsure, turns = set[str](), list[datetime](), dict[str, datetime](), Counter[str]()
    for action, at, detail in conn.execute('SELECT action, at, detail FROM msg_log WHERE action IN (?, ?, ?) ORDER BY rowid',
                                           (RING, RING_FAILED, READ)).fetchall():
        moment, given = _parse_moment(at), json.loads(detail)
        if moment is None:
            continue
        states = {state for state in given['states']
                  if moment >= (of_the_day if state.partition(':')[0] in (AT_END, FIRST) else midnight)}
        if action == RING_FAILED:
            if given.get('why') in NEVER_WENT_OUT:
                found -= states
                turns.subtract(states)
            else:
                unsure.update(dict.fromkeys(states, moment))
            continue
        found |= states
        for state in states:
            unsure.pop(state, None)
        if action == RING:
            turns.update(states)
            tries += [moment] if moment >= midnight else []
    return found - {state for state, at in unsure.items() if turns[state] < RING_TRIES and now - at >= AGAIN
                    and (used is None or used <= at)}, tries


def _last_used(conn: store.Connection, seated: Seated) -> datetime | None:
    """The holder's last command."""
    used = conn.execute('SELECT at FROM role_log WHERE action = ? AND member_id = ? ORDER BY rowid DESC LIMIT 1',
                        (USED, seated.seat.member)).fetchone()
    return datetime.strptime(used['at'], ROLE_STAMP) if used is not None else None


def _may_ring(conn: store.Connection, seated: Seated, board: object, tries: Sequence[datetime], now: datetime) -> bool:
    if len(tries) >= A_DAY or sum(now - at < timedelta(hours=1) for at in tries) >= AN_HOUR:
        return False
    used = _last_used(conn, seated)
    if used is not None and abs(now - used) < AT_WORK:
        return False
    rung = msg_ring.unanswered(msg_ring.ring_rows(conn, str(seated.seat.chat)))
    if rung is not None and now - rung.at < msg_ring.LOOK_BACK:
        return False
    for tool in (board.get('otherTools') or ()) if isinstance(board, dict) else ():
        for window in tool.get('windows') or () if tool.get('tool') == 'codex' else ():
            reset = _parse_moment(str(window.get('resetsAt') or ''))
            if (window.get('percentUsed') or 0) >= LIMIT and (reset is None or reset > now):  # unknown: as the board, still ahead
                return False  # a turn past the limit may be paid with credits the user bought
    return True


def ring(beat: Beat) -> bool:
    """The states two beats in a row have seen and nobody told today: one ring for them all, claimed in the write that asks the
    seat again, sent after it."""
    board, ran = beat.shared.get('board'), beat.shared.get('plan')
    if not isinstance(board, dict):
        return False
    rows = _rows(board)
    _claim(beat.project)
    with _writing(beat.project) as conn:
        seated = in_the_seat(beat, conn)
        if (seated is None or seated.seat.harness != 'codex' or seated.record.day is None or not seated.record.day.open
                or sessions_halt.standing_in(conn) is not None):  # asked in this write: it may have waited for a stop to be saved
            return False
        late = store.get_setting(conn, HANDED)
        if isinstance(late, dict) and not _is_handed(late, beat.now + beat.elapsed()):  # nobody else says that it never went out
            store.set_setting(conn, HANDED, None)
            msg_store.log(conn, _stamp(beat.now), late['member'], RING_FAILED, {'states': late['states'], 'why': NEVER_WENT_OUT[0]})
        states = {**_plan_states(seated), **(_held_states(seated, ran, rows, board) if isinstance(ran, Ran) else {}),
                  **_idle_states(conn, beat.project, seated, rows, beat.now)}
        kept = store.get_setting(conn, MARK)
        before = kept.get('states') if isinstance(kept, dict) else None
        store.set_setting(conn, MARK, {'states': sorted(states)})
        told, tries = _told(conn, beat.now, seated.record.day.id, _last_used(conn, seated))
        new = [state for state in states if state in (before or ()) and state not in told]
        chat = msg_store.chat_member(conn, str(seated.seat.chat))
        if (not new or chat is None or chat.state != 'member' or seated.record.day.paused_at(beat.now)
                or not _may_ring(conn, seated, board, tries, beat.now)):
            return False
        msg_store.log(conn, _stamp(beat.now), chat.member_id, RING, {'states': new})
        if beat.by == WINDOW:
            store.set_setting(conn, HANDED, {'at': _stamp(beat.now + beat.elapsed()), 'revision': beat.revision,
                                           'member': chat.member_id, 'states': new})
    once_saved(lambda: _hand_on(beat, chat, new) if beat.by == WINDOW else _send(beat.project, beat.env, beat.now, chat, new))
    return True


def _hand_on(beat: Beat, chat: msg_store.ChatMember, states: Sequence[str]) -> None:
    """A window waits for its beat's answer, never for Codex to start."""
    from sessions_msg_ring_due import spawn  # call time: few beats ring
    if not spawn(beat.project, beat.env, ('beat',)):
        with _writing(beat.project) as conn:
            store.set_setting(conn, HANDED, None)
        _failed(beat.project, beat.now, chat, states, NEVER_WENT_OUT[0])


def _is_handed(kept: Mapping, now: datetime) -> bool:
    """Its process may still begin."""
    at = _parse_moment(str(kept.get('at')))
    return at is not None and abs(now - at) < HANDED_WITHIN


def send_handed(root: Path, project: Path, env: Mapping[str, str], now: datetime) -> bool:
    """The ring a window's beat claimed a moment ago, sent once, if the seat is still the one it was claimed for."""
    def waiting(conn: store.Connection) -> dict | None:
        kept = store.get_setting(conn, HANDED)
        return kept if isinstance(kept, dict) and _is_handed(kept, now) else None
    with contextlib.suppress(Exception):  # said once, by the beat that claimed it
        with _reading(project) as conn:
            if conn is None or waiting(conn) is None:
                return False
        with _writing(project) as conn:
            kept, seated = waiting(conn), standing(conn, root, project)
            store.set_setting(conn, HANDED, None)
            if kept is None:
                return False
            is_seat = seated is not None and seated.seat.revision == kept['revision'] and sessions_halt.standing_in(conn) is None
            chat = msg_store.chat_member(conn, kept['member']) if is_seat else None
            if chat is None:
                msg_store.log(conn, _stamp(now), kept['member'], RING_FAILED, {'states': kept['states'], 'why': NEVER_WENT_OUT[0]})
                return False
        _send(project, env, now, chat, kept['states'])
        return True
    return False


def _send(project: Path, env: Mapping[str, str], now: datetime, chat: msg_store.ChatMember, states: Sequence[str]) -> None:
    why = msg_ring.ring_plan(env, chat)
    if why is not None:
        _failed(project, now, chat, states, why)


def _failed(project: Path, now: datetime, chat: msg_store.ChatMember, states: Sequence[str], why: str) -> None:
    with _writing(project) as conn:
        msg_store.log(conn, _stamp(now), chat.member_id, RING_FAILED, {'states': list(states), 'why': why})


def note_read(project: Path, now: datetime, pacer: CoordinatorCaller, lines: Callable[[str], None] | None = None,
              board: object = None, ran: Ran | None = None) -> None:
    """An answer the coordinator outside Claude just got showed it how the plan stands: no ring says the same again today.
    `lines`: says the states that have words; with it `board` tells which chats stand idle, `ran` why items wait: `advance`
    alone says that."""
    if pacer.seat is None:
        return
    with contextlib.suppress(Exception):  # the command's answer stands
        with _reading(project) as conn:
            if conn is None:
                return
            seated = Seated(pacer.seat, _record(conn) or pacer.record)
            idle = _idle_states(conn, project, seated, _rows(board), now) if board is not None else {}
            held = _held_states(seated, ran, _rows(board), board) if ran is not None else {}
            plan = _plan_states(seated)
        if lines is not None:
            for line in filter(None, (*plan.values(), *idle.values())):
                lines(line)
        else:  # `advance` alone sets a new holder's plan going
            plan = {state: words for state, words in plan.items() if not state.startswith(f'{FIRST}:')}
        states = [*plan, *idle, *held]
        if states:
            with _writing(project) as conn:
                msg_store.log(conn, _stamp(now), str(pacer.chat), READ, {'states': states})


def _record(conn: store.Connection) -> CoordinatorRecord | None:
    return record_from(store.read_coordinator(conn))


def idle_board(root: Path, env: Mapping[str, str], now: datetime, pacer: CoordinatorCaller) -> dict | None:
    from sessions_publish import read_board  # call time, as above
    with contextlib.suppress(Exception):
        return read_board(root, pacer.caller, env, now, pacer.state_of)
    return None

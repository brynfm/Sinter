"""The user's desktop notices while a chat outside Claude coordinates: which, from the board a beat just read, by the rules of
the coordinator mod (mods/coordinator/hooks/decide.ts, a test compares them), each told once. Part of sessions.py."""
from __future__ import annotations

import json
import math
import re
import subprocess
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import sessions_msg_ring as msg_ring
import sessions_msg_store as msg_store
import sessions_msg_task as msg_task
import sessions_store as store
import sessions_toast as toast
from sessions_accounts import LIMIT
from sessions_background import TESTING_IN_BACKGROUND
from sessions_base import _parse_moment, _stamp, FILES_DIR
from sessions_beat import Beat, in_the_seat
from sessions_beat_page import NOTICES, write_data
from sessions_busy import _is_heavy, heavy_programs, running_programs
from sessions_coordination import plan_items
from sessions_files import _claim, _reading, _writing
from sessions_plan_run import Ran
from sessions_publish import _own_text, _parse_board_data
from sessions_seat import Seated
from sessions_state import state_dir

NAME_MAX = 40
PROMPT_WAITS = 5  # minutes at a prompt before it is told
DAY_END = timedelta(minutes=15)
AT_MOST = 3  # a beat; the rest in one
KEPT = 20  # for the page
WEEK_SECONDS = 7 * 24 * 3600
PAST_TOTAL = 'past the total'  # advance's reason
GOES_ON = ('no place free', 'holds a grant', 'the user is talking to it', TESTING_IN_BACKGROUND)  # by itself, in time
ASK_NAME = re.compile(r'\(ask a(\d+)\)')
FOLDED = re.compile('[\\s\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]+')
FOLDED_LINE = re.compile('[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]+')
DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
TOOLS = {'codex': 'Codex', 'antigravity': 'Antigravity'}
OWN = ('dayend', 'planbroken', 'ring')  # keys no board holds: what was told of them stays told


class Notice(NamedTuple):
    key: str
    sig: str
    title: str
    text: str
    who: str


def _name(text: object) -> str:
    return FOLDED.sub(' ', str(text or '')).strip()[:NAME_MAX].rstrip()


def _seconds(stamp: object) -> float:
    at = _parse_moment(str(stamp or ''))
    return at.timestamp() if at is not None else math.nan


def _clock(seconds: float) -> str:
    at = datetime.fromtimestamp(seconds)
    return f'{DAYS[at.weekday()]} {at:%H:%M}'


def _rounded(value: float) -> int:
    return math.floor(value + 0.5)  # as JavaScript's Math.round


def _on_user(row: Mapping) -> str:
    """Its stuck line where the user alone can answer it; '' for another kind, or one the user has answered."""
    status = row.get('status') or {}
    stuck = status.get('stuck') or ''
    if not stuck or status.get('stuckKind') in ('session', 'blocked') or status.get('stuckAnswered'):
        return ''
    named = {int(number) for number in ASK_NAME.findall(stuck)}
    answered = any(ask.get('answered') and ((not ask.get('run') and ask.get('why') == stuck) or ask.get('id') in named)
                   for ask in row.get('asks') or ())
    return '' if answered else str(stuck)


def _raised(board: Mapping, now: datetime, total_waits: int | None) -> list[Notice]:
    found: list[Notice] = []
    day, budget = board.get('day') or {}, board.get('budget') or {}
    if day.get('open') and budget.get('budget') is not None and budget.get('date') and budget['usedToday'] >= budget['budget']:
        worth = f"{budget['usedToday'] / budget['budget']:.1f} days' worth" if budget['budget'] else 'all'
        found.append(Notice('budget', budget['date'], 'Usage share spent', f'{worth} used today: the day runs on.', 'usage share'))
    for account in board.get('accounts') or ():
        who, seven = _name(account.get('name')) or _name(account['key']), account.get('sevenDay') or {}
        advice = account.get('advice') or {}
        if advice.get('kind') == 'switch':
            reset = _seconds(seven.get('resetsAt'))
            sig = '' if math.isnan(reset) else str(_rounded((reset - account['anchor']) / WEEK_SECONDS))
            found.append(Notice(f"switch:{account['key']}", sig, 'Switch advised', FOLDED_LINE.sub(' ', advice['text']), who))
        if account.get('inUse') and account.get('state') == 'tracked':
            for what, window in (('weekly', seven), ('Fable weekly', account.get('fable') or {})):
                reset = _seconds(window.get('resetsAt')) if (window.get('percentUsed') or 0) >= LIMIT else math.nan
                if reset > now.timestamp():
                    found.append(Notice(f"weeklimit:{account['key']}", f'{what}:{reset * 1000:.0f}', 'Weekly limit',
                                        f'{who} is at its {what} limit until {_clock(reset)}: a free reset may be left (/limit-reset '
                                        'in a session)', who))
                    break
    found += [near for tool in board.get('otherTools') or () if (near := _near(tool)) is not None]
    rows = [(row, _name(row.get('name') or row.get('shortId'))) for row in board.get('sessions') or ()]
    titles = {row['id']: f"{name} ({_name(row['space'])})" if row.get('space') else name for row, name in rows}
    for row, name in rows:
        stuck, waits = _on_user(row), row.get('state') == 'waiting'
        asked = stuck or (f"waiting ({row['waitingFor']})" if row.get('waitingFor') else 'waiting' if waits else '')
        if (stuck or waits) and (stuck or (row.get('idleMinutes') or 0) >= PROMPT_WAITS):
            found.append(Notice(f"needs:{row['id']}", asked, f"{titles[row['id']]} needs you", asked, name))
    for row, name in rows:
        for ask in row.get('asks') or ():
            if not (ask.get('answered') or ask.get('later') or ask.get('sameAs')) and (
                    ask.get('run') or ask['why'] != ((row.get('status') or {}).get('stuck') or '')):
                found.append(Notice(f"ask:{row['id']}#{ask['id']}", ask['at'], titles[row['id']] + (
                    ' asks you to run a command' if ask.get('run') else ' asks you'), ask['why'], name))
    if total_waits and day.get('open'):
        found.append(Notice('total', f"{day.get('since')}:{day.get('total')}", "The day's total is reached",
                            f"{total_waits} planned job{'' if total_waits == 1 else 's'} wait{'s' if total_waits == 1 else ''}: raise it in "
                            f"the side bar, tell the coordinator a new total, or leave {'it' if total_waits == 1 else 'them'} for tomorrow.",
                            "the day's total"))
    return found


def _near(tool: Mapping) -> Notice | None:
    read = [window for window in tool.get('windows') or () if window.get('percentUsed') is not None] if tool.get('near') else []
    if not read:
        return None
    window = max(read, key=lambda each: each['percentUsed'])
    reset, label = _seconds(window.get('resetsAt')), window['label']
    who = _name(TOOLS.get(tool['tool'], 'Tool') + (f" {tool['name']}" if tool.get('name') else '')) + f" ({_name(tool['key'])})"
    until = '' if math.isnan(reset) else f', resets {_clock(reset)}'
    return Notice(f"othernear:{tool['key']}", f"{label}:{'' if math.isnan(reset) else _rounded(reset / 60)}", 'Near a usage limit',
                  f"{who} is near its {_name(label)} limit: {_rounded(window['percentUsed'])}%{until}; indication only: nothing stops", who)


def _is_quiet(board: Mapping, goes_on: bool) -> bool:
    """Nobody works, in no tool: nobody else watches the chats outside Claude while the coordinator is one of them."""
    day = board.get('day') or {}
    return bool(day.get('open') and not day.get('pausedUntil') and board.get('halt') is None and (day.get('started') or 0) > 0 and not goes_on
                and not board.get('codexPlaces')
                and not any(row.get('isBusy') or row.get('cleared') is not None for row in board.get('sessions') or ())
                and not any(row.get('busy') or row.get('place')
                            for name in ('piSessions', 'antigravity') for row in board.get(name) or ()))


def _broken(beat: Beat, kept: Mapping) -> list[Notice]:
    """The plan failed in this beat and in the one before, under the same holder. A key a reason: two by turns are told once each."""
    reason, last = beat.shared.get('broken'), kept.get('broken')
    was_broken = isinstance(last, dict) and last.get('revision') == beat.revision
    return [Notice(f'planbroken:{reason}', f'{beat.now.astimezone():%Y-%m-%d}', 'The plan does not run',
                   f'It failed twice in a row ({reason}): no job is handed out by itself. Tell the coordinator to give them by hand '
                   'and to report it.', 'the plan')] if reason and was_broken else []


def _unheard(conn: store.Connection, now: datetime) -> list[Notice]:
    """The tasks whose chat did not hear of them after every try: nothing rings it again."""
    found: list[Notice] = []
    for member, each in msg_ring.unheard(conn, now).items():
        chat = msg_store.chat_member(conn, member) if each.is_over else None
        if chat is None or chat.state != 'member':
            continue
        who = _name(chat.label or chat.member_id)
        said = 'It was not rung' if each.is_missed else f'Codex gave no answer {msg_ring.RING_TRIES} times'
        found += [Notice(f'ring:m{message.id}', '', f'{who} did not hear of its task', f'{said} ({each.why}): open that chat.', who)
                  for message in each.unread if msg_task.is_task(conn, message)]
    return found


def notices(board: Mapping | None, kept: Mapping, now: datetime, total_waits: int | None = 0, goes_on: bool = False,
            own: Sequence[Notice] = ()) -> tuple[list[Notice], dict]:
    """What is new to tell, and what to keep once it is told. `kept`: what was told by key, the keys kept one board more
    because their chat was away from the last one, and since when nobody has worked. `total_waits`: the items past the day's
    total; None: not looked at now, so what was told of them stays told. `own`: what the store says, told without a `board`
    too; the rest of `kept` then stays as it was."""
    told = dict(kept.get('told') or {})
    if board is None:
        fresh = [notice for notice in own if told.get(notice.key) != notice.sig]
        return fresh, {**{name: kept.get(name) for name in ('missing', 'quiet')}, 'told': {**told, **{each.key: each.sig for each in fresh}}}
    found = _raised(board, now, total_waits)
    since = (_parse_moment(str(kept.get('quiet') or '')) or now) if _is_quiet(board, goes_on) else None
    if since is not None and now - since >= DAY_END:
        day, count = board['day'], (board.get('needs') or {}).get('count', len(found))
        found.append(Notice('dayend', day['since'], 'Day done',
                            f"{day['started']} started, {count} thing{'' if count == 1 else 's'} waiting on you", 'day end'))
    found, raised = [*own, *found], {notice.key for notice in found}
    fresh = [notice for notice in found if told.get(notice.key) != notice.sig]
    present, missing = {row['id'] for row in board.get('sessions') or ()}, []
    for key in list(told):
        if key.partition(':')[0] in OWN or key in raised or (key == 'total' and total_waits is None):
            continue
        chat = key.partition(':')[2].partition('#')[0]
        if chat and chat not in present and key not in (kept.get('missing') or ()):
            missing.append(key)
        else:
            del told[key]
    told.update({notice.key: notice.sig for notice in fresh})
    return fresh, {'told': told, 'missing': missing, 'quiet': _stamp(since) if since is not None else None}


def shown(fresh: Sequence[Notice], is_first: bool) -> list[tuple[str, str]]:
    """The notices as they come up. `is_first`: the holder's first beat: the user has seen most of what stands."""
    if is_first and len(fresh) > 1:
        return [(f'{len(fresh)} things to look at', '; '.join(notice.title for notice in fresh))]
    if len(fresh) <= AT_MOST:
        return [(notice.title, notice.text) for notice in fresh]
    rest = fresh[AT_MOST - 1:]
    return [*((notice.title, notice.text) for notice in fresh[:AT_MOST - 1]),
            (f'{len(rest)} more need you', ', '.join(notice.who for notice in rest))]


def is_held(beat: Beat) -> bool:
    """A heavy program runs, or the screen is shared; a flag nobody can read and a process list that comes too late count
    as that."""
    flag = state_dir(beat.root) / 'screen-share.json'
    try:
        if flag.exists() and json.loads(flag.read_text(encoding='utf-8')).get('on') is not False:
            return True
    except (OSError, ValueError, AttributeError):
        return True
    wanted = heavy_programs(beat.env)
    try:
        return bool(wanted) and any(_is_heavy(name.lower(), want, prefix) for name in running_programs() or [] for want, prefix in wanted)
    except subprocess.TimeoutExpired:
        return True


def _last_number(folder: Path) -> int:
    """The highest number a window may have shown: its own note of it, and those in the page's file."""
    try:
        noted = json.loads(_own_text(folder / 'notified.json') or 'null')
    except ValueError:
        noted = None
    page = ((_parse_board_data(_own_text(folder / 'board-data.js')) or {}).get('mod') or {}).get('notices')
    numbers = [*(noted.values() if isinstance(noted, dict) else [noted]),
               *(item.get('id') for item in (page if isinstance(page, list) else []) if isinstance(item, dict))]
    return max([number for number in numbers if isinstance(number, int) and not isinstance(number, bool)], default=0)


def _found(beat: Beat, conn: store.Connection, board: Mapping | None, unheard: Sequence[Notice]
           ) -> tuple[Seated, dict, list[Notice], dict] | None:
    """The seat, what the store keeps, what is new to tell and what to keep then; None: the seat has moved."""
    seated, ran, found = in_the_seat(beat, conn), beat.shared.get('plan'), store.get_setting(conn, NOTICES)
    if seated is None:
        return None
    reasons, kept = ran.blocked if isinstance(ran, Ran) else {}, found if isinstance(found, dict) else {}
    # no command of the holder's yet, a stop, a step that failed: nobody looked at them
    is_unlooked = any(item['state'] == 'pending' and item['id'] not in reasons for item in plan_items(seated.record.data))
    fresh, after = notices(board, kept, beat.now, None if is_unlooked else sum(why == PAST_TOTAL for why in reasons.values()),
                           is_unlooked or any(why in GOES_ON for why in reasons.values()), [*_broken(beat, kept), *unheard])
    reason = beat.shared.get('broken')
    return seated, kept, fresh, {**after, 'broken': {'reason': reason, 'revision': beat.revision} if reason else None}


def tell(beat: Beat) -> bool:
    """Claimed in the store first, then shown: a process that ends between loses one, the page still has it. Whether they are
    held is asked outside that write, and only with something to tell: the process list takes as long as the rest of a beat."""
    read = beat.shared.get('board')
    board = read if isinstance(read, dict) else None
    with _reading(beat.project) as conn:
        unheard = _unheard(conn, beat.now) if conn is not None else []  # the whole log: never read inside the write
        before = _found(beat, conn, board, unheard) if conn is not None else None
    if before is None or board is None and not before[2] and before[3]['broken'] == before[1].get('broken'):
        return False
    may_show = bool(before[2]) and not is_held(beat)
    last = _last_number(beat.project / FILES_DIR / 'dashboard')
    _claim(beat.project)
    with _writing(beat.project) as conn:
        now_found = _found(beat, conn, board, unheard)
        if now_found is None:
            return False
        seated, kept, fresh, after = now_found
        holder = f'{seated.seat.chat}:{seated.seat.revision}'
        if fresh and not may_show:  # what ended is forgotten all the same: it would else be missing when it comes back
            new = {notice.key for notice in fresh}
            store.set_setting(conn, NOTICES, {**kept, **after, 'told': {key: sig for key, sig in after['told'].items() if key not in new}})
            return False
        items, said = list(kept.get('items') or []), [
            (store.sanitize(title), FOLDED_LINE.sub(' ', store.sanitize(text))) for title, text in shown(fresh, kept.get('holder') != holder)]
        number = max([last, *(item['id'] for item in items)])
        items += [{'id': number + index, 'at': _stamp(beat.now), 'title': title, 'text': text}
                  for index, (title, text) in enumerate(said, 1)]
        # without a board most of what stands was not said: the next beat with one is still the holder's first
        store.set_setting(conn, NOTICES, {**after, 'holder': holder if board is not None else kept.get('holder'), 'items': items[-KEPT:]})
    beat.shared['said'] = said
    return bool(said)


def show(beat: Beat) -> bool:
    """After that write: on the screen, and in the page for a window on another machine."""
    said = beat.shared.get('said')
    if not isinstance(said, list) or not said:
        return False
    for title, text in said:
        toast.show(title, text, beat.env)
    return write_data(beat)

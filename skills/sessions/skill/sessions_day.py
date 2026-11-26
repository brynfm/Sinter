"""The coordinator's commands: day, budget, usage, requests, grant, grants, park; the autonomous day roll.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import math
import re
import secrets
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

import sessions_projects  # beside this script: holds between jobs (spec 2026-10-16)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_usage_probe as usage_probe  # beside this script: the Fable weekly window, read headless (j74)
from sessions_accounts import (
    account_key, account_label, accounts_path, Account, active, anchor_of, anchors_match, apply_request, _checked,
    _day_time, in_use, load as load_accounts, load_for_write, plan_key, record_fable, record_reading, Registry,
    RegistryUnreadable, _resets)
from sessions_base import (
    ACTIVE_MINUTES, AT_ONCE_MAX, _clock, DEFAULT_AT_ONCE, FILES_DIR, GRANT_MAX, _line, _named, notebook_line,
    _parse_moment, _parse_stamp, parse_filetime, process_state, Record, Refusal, REOPEN_CLAIMED_FILE, REOPEN_FAILED_FILE, REOPEN_FILE,
    REOPEN_WAIT_MINUTES, REQUEST_MAX_AGE, REQUEST_SKEW, ROLE_UNREADABLE, _same_start, SESSION_ID, _stamp, State, _text,
    WEEK_DAYS, Who)
from sessions_pace import places_now
from sessions_files import (load_session_files, once_saved, _reading, SessionFile, _unlink_once_saved, write_atomic,
                            _writing)
from sessions_coordination import (
    AccountDay, Budget, _budget, _budget_data, clearance, Coordinator, Day, _day_data, Grant, grant_for, holder_record,
    _pause_text, plan_items, _plan_named, project_coordinator, _same_window, _save_coordinator, _spent_text, _tomorrow,
    _window_ended)
from sessions_directory import (build_directory, Caller, Directory, find_caller, _holder_name, _mine,
                                resolve_session, Row, _session_caller)
from sessions_park import park_found, park_key, park_of, parks, parks_data
from sessions_workload import _ids_of  # j161: moved there, beside the work counts it serves
from sessions_mode import AUTONOMOUS, read_day_start, read_mode, read_share, SHARE_SPENT
from sessions_decisions import print_decisions

TASK_HANDLE = re.compile(r'\bj(\d+)\b')  # a job named in grant's --tasks (coordinator.md: by j<id>)


def _is_coordinator(caller: Caller, coordinator: Coordinator,
                    state_of: Callable[[int, int | None], State] = process_state) -> bool:
    """The caller is the running holder of its project's coordinator role."""
    holder = holder_record(coordinator, caller.records, state_of)
    return holder is not None and caller.own is not None and holder.pid == caller.own.pid


def _as_coordinator(root: Path, env: Mapping[str, str],
                    state_of: Callable[[int, int | None], State] = process_state,
                    writes: bool = True, what: str = 'day and grant') -> tuple[Caller, Coordinator]:
    """The caller of a coordinator's command (`what`, for the refusal): the running holder of its project's
    coordinator role, or a refusal."""
    caller = _session_caller(root, env, unreadable=ROLE_UNREADABLE, writes=writes)
    coordinator = project_coordinator(caller.root)
    are = 'are' if ' and ' in what else 'is'
    if coordinator is None:
        raise Refusal(f"This project has no coordinator: {what} {are} the coordinator's (/sessions, §8).")
    if not _is_coordinator(caller, coordinator, state_of):
        raise Refusal(f"{what} {are} the coordinator's, and {_holder_name(root, coordinator, caller.records)} "
                      'is the coordinator, not this session.')
    return caller, coordinator


@contextlib.contextmanager
def _coordinating(root: Path, env: Mapping[str, str],
                  state_of: Callable[[int, int | None], State] = process_state,
                  writes: bool = True) -> Iterator[tuple[Caller, Coordinator]]:
    """_as_coordinator for a command that writes the coordinator's record: its reads and writes are one
    transaction (spec J8), so what it read is what it writes over."""
    yield _as_coordinator(root, env, state_of, writes)


def _day_text(day: Day) -> str:
    """Says `auto day` or `normal day`: `autonomous` names the project's mode (j68 D2), never the day's."""
    return (f'{"auto" if day.auto else "normal"} day, {day.at_once} working at once'
            + (" (the week's pace moves it)" if day.pace else '') + ', '
            + ('unlimited tasks' if day.total is None else f'at most {day.total} tasks'))


def run_day(root: Path, env: Mapping[str, str], now: datetime, action: str, at_once: int | None = None,
            total: int | None = None, unlimited: bool = False, auto: bool | None = None, until: str | None = None,
            reason: str | None = None, state_of: Callable[[int, int | None], State] = process_state,
            pace: bool | None = None) -> int:
    """`day`: the coordinator opens the working day (its grants cleared, its counts from zero), changes its
    numbers or mode, pauses it (go and grant start nothing new until a stamp) or resumes it, or closes it, after
    which go stops every session."""
    for label, value in (('--at-once', at_once), ('--total', total)):
        if value is not None and value < 1:
            raise Refusal(f'{label} must be 1 or more.')
    if action == 'pause':
        until, reason = _stamp(_until_moment(now, until or '')), _line('--reason', reason)
    with _coordinating(root, env, state_of) as (caller, coordinator):
        return _change_day(caller, coordinator, now, action, at_once, total, unlimited, auto, until, reason, pace, env)


def _until_moment(now: datetime, until: str) -> datetime:
    """An --until (day pause, park): tomorrow (the next local midnight) or a UTC stamp, later than now."""
    moment = _tomorrow(now) if until == 'tomorrow' else _parse_stamp(until or '')
    if moment is None:
        raise Refusal('--until takes tomorrow or a stamp like 2026-10-15T00:00:00Z (UTC).')
    if moment <= now:
        raise Refusal('--until must be later than now.')
    return moment


def _new_day(current: Day | None, now: datetime, action: str, at_once: int | None = None, total: int | None = None,
             unlimited: bool = False, auto: bool | None = None, until: str | None = None,
             reason: str | None = None, pace: bool | None = None, roll: bool = False) -> Day:
    """The day an action makes of the current one; refuses what the action cannot do. A day's total is a number or
    unlimited, chosen on purpose (j364, the user 2026-10-20): `open` refuses without one. `roll` (j68 D6): the
    autonomous roll carries the last day's settings, an unlimited auto day included."""
    if total is not None and unlimited:
        raise Refusal('Give --total or --unlimited, not both.')
    if action == 'open':
        if current is not None and current.open:
            raise Refusal(f'A day is open since {_clock(current.id)}: close it first (day close).')
        if total is None and not unlimited and not auto:  # autonomous: its own refusal below
            raise Refusal("Choose today's total: --total N, the most tasks the day may start, or --unlimited. Ask the "
                          'user which.')
        day = Day(id=_stamp(now), closed='', auto=bool(auto), at_once=at_once or DEFAULT_AT_ONCE, total=total,
                  pace=(current is not None and current.pace) if pace is None else pace)  # a setting: days keep it
    elif current is None or not current.open:
        raise Refusal('No day is open: open one (day open).')
    elif action == 'set':
        day = dataclasses.replace(current, at_once=at_once or current.at_once,
                                  total=None if unlimited else total or current.total,
                                  auto=current.auto if auto is None else auto,
                                  pace=current.pace if pace is None else pace)
    elif action == 'pause':
        day = dataclasses.replace(current, paused_until=until or '', pause_reason=reason or '')
    elif action == 'resume':
        day = dataclasses.replace(current, paused_until='', pause_reason='')
    else:
        day = dataclasses.replace(current, closed=_stamp(now))
    if day.auto and day.total is None and not roll:
        raise Refusal('Autonomous mode needs --total: the most tasks the day may start.')
    return day


def _change_day(caller: Caller, coordinator: Coordinator, now: datetime, action: str, at_once: int | None,
                total: int | None, unlimited: bool, auto: bool | None, until: str | None = None,
                reason: str | None = None, pace: bool | None = None, env: Mapping[str, str] | None = None) -> int:
    current = coordinator.day
    if action == 'resume' and current is not None and current.open and not current.paused_at(now):
        print('The day is not paused.')
        return 0
    day = _new_day(current, now, action, at_once, total, unlimited, auto, until, reason, pace)
    data = {**coordinator.data, 'day': _day_data(day)}
    ledger = _budget(coordinator.data.get('budget'))
    spent = (_spent_text(ledger, now, weighted_used(ledger, load_accounts(accounts_path(env)), now))
             if action == 'open' else None)
    if action in ('open', 'close'):
        data['grants'] = {}
    pending = [item for item in plan_items(coordinator.data) if item['state'] == 'pending']
    if action == 'close':  # the plan goes with the grants; its ids start again tomorrow (j549 D1)
        data.pop('plan', None)
        data.pop('planLast', None)
    _save_coordinator(caller, data, {'open': 'open the day', 'set': 'change the day', 'pause': 'pause the day',
                                     'resume': 'resume the day', 'close': 'close the day'}[action], now)
    if action == 'close':
        print('Day closed: go now stops every session; the grants are cleared.')
        if pending:
            print('Plan dropped, pending: ' + '; '.join(
                f"{item['id']} {item.get('name')} {', '.join(f'j{n}' for n in _plan_named(item['tasks']))}"
                for item in pending) + '.')
        prune = notebook_line(caller.root, at_close=True)
        if prune:
            print(prune)
    elif action == 'pause':
        print(f'Day paused until {_clock(day.paused_until)}: {day.pause_reason}. go and grant start nothing new until '
              'then; day resume lifts it.')
    elif action == 'resume':
        print('Day resumed.')
    else:
        print(f'Day {"open" if action == "open" else "set"}: {_day_text(day)}.'
              + (f' {spent[0].upper()}{spent[1:]}; day pause stops new work.' if spent else ''))
        if action == 'set' and at_once is not None and day.pace:  # j62: the number alone changes nothing visible
            places = places_now(day, coordinator, caller.root, now, env)[0]
            print(f'Pace sets places now ({places}); --at-once applies when pace is off.')
    return 0


def run_budget(root: Path, env: Mapping[str, str], now: datetime, percent: float, resets_at: str | None, at: str,
               state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`budget`: the coordinator mod reports a seven-day usage reading. The ledger counts what today used: a
    reading on a new local date starts the day at zero (the night's use is no day's); in one window each reading
    adds what the window moved; a new window after the last one ended adds its whole percent. Another window before
    it ended is another account's meter (j202): today counts from its first reading, and the left meter's readings
    count nothing until the date changes. Today's share of the week spent is a warning, never a pause (j275):
    `spent`, and `justSpent` on the reading that crossed it, for the mod's notice. A reading not newer than the last
    changes nothing. Tracking accounts (j276 D6): the registry's readings feed the ledger instead
    (_tracked_ledger), `used` is weighted across them (weighted_used), and `justSpent` fires once a day. Prints
    one JSON line."""
    if not (math.isfinite(percent) and 0 <= percent <= 100):
        raise Refusal('--percent must be 0-100.')
    moment = _parse_moment(at)
    if moment is None:
        raise Refusal('--at must be an ISO 8601 stamp with its offset, like 2026-10-15T08:00:00Z.')
    if resets_at and _parse_moment(resets_at) is None:
        raise Refusal('--resets-at must be an ISO 8601 stamp with its offset, like 2026-10-15T08:00:00Z.')
    registry = load_for_write(accounts_path(env))  # C-F5: a damaged registry refuses; read as empty it would rewrite
    with _coordinating(root, env, state_of) as (caller, coordinator):  # a tracked ledger by the untracked branch
        ledger, day = _budget(coordinator.data.get('budget')), coordinator.day
        if registry.tracking:
            before = ledger
            ledger = _tracked_ledger(ledger, registry, moment, percent, resets_at, at)
            used = weighted_used(ledger, registry, now)
            spent = _spent_text(ledger, now, used) is not None
            just_spent = spent and ledger.spent_reported != ledger.date  # a re-weighting that crosses: once a day
            ledger = dataclasses.replace(ledger, used=used,
                                         spent_reported=ledger.date if just_spent else ledger.spent_reported)
            if ledger != before:
                _save_coordinator(caller, {**coordinator.data, 'budget': _budget_data(ledger)},
                                  'record the usage reading', now)
        else:
            was_spent = _spent_text(ledger, now) is not None
            last_at = _parse_moment(ledger.at)
            date = moment.astimezone().date().isoformat()
            stray = (date == ledger.date and bool(ledger.left) and bool(resets_at)
                     and _same_window(ledger.left, resets_at or ''))  # a session still on the account left today
            if (last_at is None or moment > last_at) and not stray:
                left = ledger.left
                if date != ledger.date or ledger.last is None:
                    used, left = 0.0, ''
                elif _same_window(ledger.resets_at, resets_at or ''):
                    used = ledger.used + max(0.0, percent - ledger.last)
                elif _window_ended(ledger.resets_at, moment):
                    used = ledger.used + percent
                else:
                    used, left = 0.0, ledger.resets_at
                ledger = dataclasses.replace(ledger, date=date, used=round(used, 1), last=percent,
                                             resets_at=resets_at or ledger.resets_at, at=at, left=left)
                _save_coordinator(caller, {**coordinator.data, 'budget': _budget_data(ledger)},
                                  'record the usage reading', now)
            used = ledger.used
            spent = _spent_text(ledger, now) is not None
            just_spent = spent and not was_spent
        _note_week_used(caller.root, ledger, used)
        paused = day is not None and day.paused_at(now)
        print(json.dumps({'used': used, 'budget': ledger.share, 'weekDays': ledger.week_days,
                          'date': ledger.date or None, 'paused': paused,
                          'pausedUntil': day.paused_until if paused else None, 'spent': spent,
                          'justSpent': just_spent}))
    return 0


WEEK_USED = 'weekUsed'  # settings key (j68 T9, spec D10): {"resetsAt": <window end>, "days": {<local date>: used%}}
WINDOW_DAYS = 7  # T9-M2: no reset time ever read -> a day this many local days back no longer counts


def _week_days(days: Mapping[str, object], today: date) -> dict[str, object]:
    """`days` within the last WINDOW_DAYS local dates to `today` (T9-M2: with no reset time a week still ends)."""
    first = (today - timedelta(days=WINDOW_DAYS - 1)).isoformat()
    return {day: value for day, value in days.items() if isinstance(day, str) and day >= first}


def _note_week_used(project: Path, ledger: Budget, used: float) -> None:
    """The project's week-to-date use for its usage share (D10): today's `used` under the ledger's date. A week turn
    (the stored window ended by the reading) starts the week empty; another window while the stored one still runs
    is another account's meter (the ledger's j202 branch zeroes today): the week so far stays, today the larger
    (T9-M3: fails closed). No reset time ever read: days past WINDOW_DAYS drop (T9-M2). Every project keeps it, so one
    switched to autonomous mid-week has its week so far. No write when nothing moved."""
    if not ledger.date:
        return
    with _writing(project) as conn:
        stored = store.get_setting(conn, WEEK_USED)
        kept = stored if (isinstance(stored, dict) and isinstance(stored.get('days'), dict)
                          and isinstance(stored.get('resetsAt'), str)) else None
        moment = _parse_moment(ledger.at)
        resets_at, days, today = ledger.resets_at, {}, used
        if kept is not None and _same_window(kept['resetsAt'], ledger.resets_at):
            days = dict(kept['days'])
        elif kept is not None and moment is not None and not _window_ended(kept['resetsAt'], moment):
            resets_at, days = kept['resetsAt'], dict(kept['days'])
            earlier = days.get(ledger.date)
            if isinstance(earlier, (int, float)) and not isinstance(earlier, bool):
                today = max(earlier, used)
        days[ledger.date] = today
        if not resets_at:
            days = _week_days(days, date.fromisoformat(ledger.date))
        value = {'resetsAt': resets_at, 'days': days}
        if value != stored:
            store.set_setting(conn, WEEK_USED, value)


def week_used(project: Path, now: datetime) -> float:
    """Week-to-date used percent (D10): the sum of `weekUsed`'s days; 0 once its window has reset, before the
    new week's first reading; no reset time: the last WINDOW_DAYS local dates only (T9-M2)."""
    with _reading(project) as conn:
        stored = store.get_setting(conn, WEEK_USED) if conn is not None else None
    if not isinstance(stored, dict) or not isinstance(stored.get('days'), dict):
        return 0.0
    ends = _parse_moment(stored.get('resetsAt'))
    if ends is not None and now >= ends:
        return 0.0
    days = stored['days'] if ends is not None else _week_days(stored['days'], now.astimezone().date())
    return round(sum(value for value in days.values()
                     if isinstance(value, (int, float)) and not isinstance(value, bool)), 1)


def past_share(project: Path, now: datetime) -> int | None:
    """The project's share when it is autonomous and its week-to-date use reached it (D10); else None. Holds
    advance's fill and grant (review F3)."""
    share = read_share(project)
    return share if share is not None and week_used(project, now) >= share else None


def _local_date(stamp: str) -> str:
    """The local date a stamp falls on; '' when it is no moment."""
    moment = _parse_moment(stamp)
    return moment.astimezone().date().isoformat() if moment is not None else ''


def _newer(stamp: str, other: str) -> bool:
    """The stamp is a moment later than `other`, or `other` is none."""
    moment, before = _parse_moment(stamp), _parse_moment(other)
    return moment is not None and (before is None or moment > before)


def _owner(tracked: Iterable[Account], anchor: int | None) -> Account | None:
    """The tracked account an anchor is: its current one or one in its history, after `moved` (D6)."""
    if anchor is None:
        return None
    return next((account for account in tracked
                 if any(anchors_match(anchor, own) for own in (account.anchor,
                                                              *(entry['anchor'] for entry in account.history)))),
                None)


def weighted_used(ledger: Budget, registry: Registry, now: datetime) -> float:
    """Today's used (D6), weighted when read: not tracking -> the ledger's own; else each tracked active account's
    move today times its size, over their sizes (no move today -> 0), to 0.1. So a size change, or an account going
    inactive, re-weights today at once."""
    if not registry.tracking:
        return ledger.used
    moved: dict[int, float] = {}
    for item in ledger.accounts:
        owner = _owner(registry.tracked, item.anchor)
        if owner is not None and _local_date(item.at) == ledger.date:  # a move from a day before counts nothing
            moved[owner.anchor] = moved.get(owner.anchor, 0.0) + item.moved
    weights = [(account.size or 0.0, moved.get(account.anchor, 0.0))
               for account in registry.tracked if active(account, now)]
    total = sum(size for size, _ in weights)
    return round(sum(size * share for size, share in weights) / total, 1) if total else 0.0


def _tracked_ledger(ledger: Budget, registry: Registry, moment: datetime, percent: float, resets_at: str | None,
                    at: str) -> Budget:
    """`budget` while tracking (D6): each tracked account whose registry reading is newer than its day moves that
    day: in one window by what the window moved; in another (its reset ended, moved, or everyone's reset) by the
    whole percent. A new local date starts every account's day at zero, and an account's first reading of a day
    counts nothing (the night's use is no day's). Untracked accounts' readings count nothing. The mod's reading,
    when newer, keeps the ledger's own fields and can start a new day."""
    tracked = registry.tracked
    days = list(ledger.accounts)
    spent_reported = ledger.spent_reported
    if not days and ledger.last is not None:  # tracking begins: the account the plain ledger counted keeps its used
        owner = _owner(tracked, anchor_of(ledger.resets_at))
        if owner is not None:
            days = [AccountDay(anchor=owner.anchor, moved=ledger.used, last=ledger.last,
                               resets_at=ledger.resets_at, at=ledger.at)]
        if ledger.share is not None and ledger.used >= ledger.share:
            spent_reported = ledger.date  # the plain ledger reported it when it crossed
    owned: dict[int, AccountDay] = {}
    others = []  # days no tracked account owns (reset or retired): kept, counted for nothing
    for item in days:
        owner = _owner(tracked, item.anchor)
        if owner is None:
            others.append(item)
        elif owner.anchor not in owned or _newer(item.at, owned[owner.anchor].at):
            owned[owner.anchor] = dataclasses.replace(item, anchor=owner.anchor)  # a history anchor moves onto it
    readings = [(account, account.seven_day) for account in tracked if account.seven_day is not None
                and (account.anchor not in owned or _newer(account.at, owned[account.anchor].at))]
    newer = _newer(at, ledger.at)
    date = max([ledger.date, *(_local_date(account.at) for account, _ in readings),
                *([moment.astimezone().date().isoformat()] if newer else [])])
    owned = {anchor: item if _local_date(item.at) == date else dataclasses.replace(item, moved=0.0)
             for anchor, item in owned.items()}
    for account, window in readings:
        kept = owned.get(account.anchor)
        if kept is None or _local_date(account.at) != date or _local_date(kept.at) != date:
            moved = 0.0  # its first reading of the day, or a reading from a day before
        elif kept.last is None:
            moved = kept.moved
        elif _same_window(kept.resets_at, window['resetsAt'] or ''):
            moved = kept.moved + max(0.0, window['percentUsed'] - kept.last)
        else:
            moved = kept.moved + window['percentUsed']
        owned[account.anchor] = AccountDay(anchor=account.anchor, moved=round(moved, 1), last=window['percentUsed'],
                                           resets_at=window['resetsAt'] or (kept.resets_at if kept else ''),
                                           at=account.at)
    last, last_resets, last_at = (percent, resets_at or ledger.resets_at, at) if newer else (
        ledger.last, ledger.resets_at, ledger.at)
    return dataclasses.replace(
        ledger, date=date, left='', spent_reported=spent_reported, last=last, resets_at=last_resets, at=last_at,
        accounts=tuple(owned[account.anchor] for account in tracked if account.anchor in owned) + tuple(others))


def run_usage(root: Path, env: Mapping[str, str], now: datetime, seven_day: float | None = None,
              seven_day_resets: str | None = None, five_hour: float | None = None,
              five_hour_resets: str | None = None) -> int:
    """`usage`: a session's mod saves its newest rate-limit reading (spec J6, ruling R8: either window alone);
    `board --json` carries the newest any session saved, which the coordinator's mod gives to `budget`."""
    if seven_day is None and five_hour is None:
        raise Refusal("usage needs --seven-day or --five-hour: a window's percent used.")
    windows: dict[str, dict] = {}
    for name, percent, resets in (('seven-day', seven_day, seven_day_resets),
                                  ('five-hour', five_hour, five_hour_resets)):
        if percent is None:
            if resets:
                raise Refusal(f'--{name}-resets needs --{name}.')
            continue
        if not (math.isfinite(percent) and 0 <= percent <= 100):
            raise Refusal(f'--{name} must be 0-100.')
        if resets and _parse_moment(resets) is None:
            raise Refusal(f'--{name}-resets must be an ISO 8601 stamp with its offset, like 2026-10-15T08:00:00Z.')
        windows[name] = {'percentUsed': percent, 'resetsAt': resets or None}
    caller = _session_caller(root, env, need_records=False)
    stamp = _stamp(now)
    with _writing(caller.root) as conn:
        previous_resets = store.usage_seven_day_resets(conn, caller.session_id)
        store.write_usage(conn, caller.session_id, {'at': stamp, 'sevenDay': windows.get('seven-day'),
                                                    'fiveHour': windows.get('five-hour')})
    # The project row is saved: a registry that is locked or unwritable costs only the account record (j276); one
    # that cannot be read is kept and said (C-F5).
    try:
        record_reading(accounts_path(env), windows.get('seven-day'), windows.get('five-hour'), stamp,
                       previous_resets)
    except RegistryUnreadable as error:
        print(error)
    except (OSError, Refusal):
        pass
    print('Usage saved.')
    return 0


def _probe_usage(env: Mapping[str, str]) -> dict:
    """The newest Claude Code's `get_usage` reply, asked in CIDE's own folder beside the accounts registry."""
    program = usage_probe.claude_program(env)
    if program is None:
        raise usage_probe.ProbeFailed('no claude program found (VS Code extension or PATH)')
    return usage_probe.probe(program, accounts_path(env).parent / 'probe', env)


def run_usage_fable(root: Path, env: Mapping[str, str], now: datetime,
                    read: Callable[[Mapping[str, str]], dict] | None = None) -> int:
    """`usage --fable` (j74): the Fable weekly window, read headless (no model call), recorded on the probed account
    for the board and the Fable verdict (sessions_fable), with its read time; a reply with no Fable window is
    recorded as such (j116 I1). 0 on a recorded reading or a plan with no Fable window; 1 on a failure or no
    account to record on (the reason printed). The coordinator mod runs it every 30 minutes."""
    try:
        reply = (read or _probe_usage)(env)
    except usage_probe.ProbeFailed as failure:
        print(f'Fable week: no reading ({failure})')
        return 1
    window = usage_probe.fable_window(reply)
    recorded = None
    # The registry locked or unwritable costs only the record; the reading still prints.
    try:
        recorded = record_fable(accounts_path(env), window, usage_probe.week_resets(reply), _stamp(now))
    except RegistryUnreadable as error:
        print(error)
    except (OSError, Refusal):
        pass
    if window is None:
        print('Fable week: none (the reply holds no Fable window: a plan without one, or an older claude)')
        return 0  # no failure: the mod notes nothing
    reset = _parse_moment(window.get('resetsAt'))
    line = f"Fable week: {window['percentUsed']:.0f}% used" + (f', resets {_day_time(reset)}' if reset else '')
    print(line + ('' if recorded else ' (no account to record it on)'))
    return 0 if recorded else 1  # unrecorded: the mod notes it


AGENTS_MOST = 999  # a count past this is no mod's


def run_agents(root: Path, env: Mapping[str, str], now: datetime, running: int) -> int:
    """`agents`: a session's mod saves how many of its agents run now (the user, 2026-10-22); `board --json` gives
    each running session its count, one box per agent under its bar."""
    if not 0 <= running <= AGENTS_MOST:
        raise Refusal(f'--running must be 0-{AGENTS_MOST}.')
    caller = _session_caller(root, env, need_records=False)
    with _writing(caller.root) as conn:
        store.write_agents(conn, caller.session_id, running, _stamp(now))
    print('Agents saved.')
    return 0


def _whole(value: object, low: int, high: int | None = None) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value and (high is None or value <= high)


def _apply_account_request(body: dict, now: datetime, accounts: Path) -> tuple[bool, str | None]:
    """An account request (D3), alone in its file; the registry says what it did. A registry that stays locked: no
    reply (None), so the file waits for the next run; one that cannot be written is a refusal, not a crash."""
    if body.keys() - {'at', 'account'}:
        return False, 'refused: an account request changes nothing else'
    try:
        applied, said = apply_request(accounts, body['account'], now)
    except RegistryUnreadable as error:  # C-F5: said, not retried for ever against a file only the user can fix
        return False, f'refused: {error}'
    except Refusal:
        return False, None
    except OSError:
        return False, 'refused: the accounts registry cannot be written'
    return applied, said if applied else f'refused: {said}'


def _apply_request(body: dict, moment: datetime, now: datetime, day: Day | None, ledger: Budget,
                   accounts: Path) -> tuple[bool, str | None, Day | None, Budget]:
    """One side-bar request, against the day and ledger as the requests before it left them: whether it applied,
    what it said (None: not yet, try again next run), and the day and ledger after it. Values are absolute (the page
    sends the new limit, not +1), so one applied twice changes nothing more."""
    if now - moment > REQUEST_MAX_AGE:
        return False, 'expired', day, ledger
    if moment - now > REQUEST_SKEW:
        return False, 'refused: its time is in the future', day, ledger
    if 'account' in body:
        return (*_apply_account_request(body, now, accounts), day, ledger)
    if 'atOnce' in body and not _whole(body['atOnce'], 1, AT_ONCE_MAX):
        return False, f'refused: atOnce must be 1-{AT_ONCE_MAX}', day, ledger
    if 'total' in body and body['total'] is not None and not _whole(body['total'], 1):
        return False, 'refused: total must be 1 or more, or null', day, ledger
    week = body.get('weekDays')
    if 'weekDays' in body and (isinstance(week, bool) or week not in WEEK_DAYS):
        return False, 'refused: weekDays must be 0, 5 or 7', day, ledger
    if 'mode' in body and body['mode'] not in ('auto', 'normal'):  # j104: the board's mode picker
        return False, 'refused: mode must be auto or normal', day, ledger
    if 'pace' in body and not isinstance(body['pace'], bool):  # j440: the board's pace switch
        return False, 'refused: pace must be true or false', day, ledger
    if not {'atOnce', 'total', 'weekDays', 'mode', 'pace'} & body.keys():
        return False, 'refused: nothing to change', day, ledger
    said = []
    if 'atOnce' in body or 'total' in body or 'mode' in body or 'pace' in body:
        # The side bar shows these controls only while a day is open: a click arriving after a `day close` is not
        # the user's word to open another (review B7).
        if day is None or not day.open:
            return False, 'refused: no day is open', day, ledger
        try:
            day = _new_day(day, now, 'set', body.get('atOnce'), body.get('total'),
                           unlimited='total' in body and body['total'] is None,
                           auto=None if 'mode' not in body else body['mode'] == 'auto', pace=body.get('pace'))
        except Refusal as refusal:
            return False, f'refused: {refusal}', day, ledger
        said.append(f'Day set: {_day_text(day)}.')
    if 'weekDays' in body:
        ledger = dataclasses.replace(ledger, week_days=week)
        share = ledger.share
        text = 'Usage budget off' if share is None else f'Usage budget: a {week}-day week, {share:g}% a day'
        # A shorter week that today has already spent, weighted across tracked accounts (j276 D6).
        spent = _spent_text(ledger, now, weighted_used(ledger, load_accounts(accounts), now))
        said.append(text + (f'; {spent}' if spent else '') + '.')
    return True, ' '.join(said), day, ledger


def run_requests(root: Path, env: Mapping[str, str], now: datetime,
                 state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`requests`: the coordinator mod applies the side bar's requests (dashboard/requests/*.json, oldest first:
    the day's limit, total and mode, the budget's week). One JSON line each, {id, ok, said}. Every file read is deleted
    once the coordinator's record is saved, so none applies twice; a failed write keeps them all for the next run, as
    does the accounts registry staying locked for an account request, and one older than REQUEST_MAX_AGE is then
    deleted unapplied. No files: prints nothing."""
    with _coordinating(root, env, state_of) as (caller, coordinator):
        folder = caller.root / FILES_DIR / 'dashboard' / 'requests'
        paths = sorted(folder.glob('*.json')) if folder.is_dir() else []  # a .json.tmp is still being written
        day, ledger, replies = coordinator.day, _budget(coordinator.data.get('budget')), []
        answered = []  # the paths replied to: deleted once saved
        accounts = accounts_path(env)
        changed = False  # the day or budget: an account request leaves the coordinator's record alone
        for path in paths:
            try:
                body = json.loads(path.read_text(encoding='utf-8'))
                at = body.get('at') if isinstance(body, dict) else None
                moment = (datetime.fromtimestamp(at / 1000, timezone.utc) if isinstance(at, (int, float))
                          and not isinstance(at, bool) and math.isfinite(at) else None)
            except (OSError, ValueError, OverflowError):
                moment = None
            if moment is None:
                replies.append({'id': path.stem, 'ok': False, 'said': 'unreadable'})
                answered.append(path)
                continue
            ok, said, day, ledger = _apply_request(body, moment, now, day, ledger, accounts)
            if said is None:
                continue
            replies.append({'id': path.stem, 'ok': ok, 'said': said})
            answered.append(path)
            changed = changed or (ok and 'account' not in body)
        if changed:
            data = dict(coordinator.data)
            if ledger != _budget(coordinator.data.get('budget')):
                data['budget'] = _budget_data(ledger)
            if day is not None:
                data['day'] = _day_data(day)
            _save_coordinator(caller, data, 'apply the requests', now)
        for path, reply in zip(answered, replies):
            _unlink_once_saved(path)
            print(json.dumps(reply))
    return 0


ACCOUNT_WORDS = {'track': 'track', 'set': 'set', 'moved': 'moved', 'not-now': 'notNow', 'never': 'never',
                 'reset': 'reset', 'retire': 'retire'}


def _account_line(account: Account, using: Account | None) -> str:
    used = '-' if account.seven_day is None else f'{account.seven_day["percentUsed"]:g}%'
    size = '-' if account.size is None else f'{account.size:g}'
    return (f'{account_key(account.anchor)}  {"retired" if account.retired else account.state}  '
            f'{account.name or "-"}  plan {account.plan or "-"}  size {size}  used {used}  '
            f'resets {_resets(account)}' + ('  in use' if using is not None and using.anchor == account.anchor else ''))


def _account_named(accounts: Iterable[Account], which: str) -> Account:
    """An account by its key (`thu-1000`), its name or its anchor number."""
    text = which.strip().lower()
    found = [item for item in accounts if text in (account_key(item.anchor), (item.name or '').lower(),
                                                   str(item.anchor))]
    if not found:
        raise Refusal(f'No account is called {which}: `sessions.py account` lists them.')
    if len(found) > 1:
        raise Refusal(f'More than one account is called {which}: use its key, from `sessions.py account`.')
    return found[0]


def run_account(root: Path, env: Mapping[str, str], now: datetime, words: list[str], plan: str | None = None,
                size: float | None = None, name: str | None = None, into: str | None = None,
                state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`account` (D3): no words or `list` prints the accounts the registry holds; `track|set|moved|not-now|never|
    reset|retire <which>` writes an account request into the project's requests folder, which the coordinator mod
    applies (`requests`): the registry is the mod's to write, never the model's Bash (CIDE #6). With no coordinator
    running it says the request waits, and lapses after REQUEST_MAX_AGE."""
    registry = load_accounts(accounts_path(env))
    if not words or words == ['list']:
        using = in_use(registry, now)
        for account in registry.accounts:
            print(_account_line(account, using))
        if not registry.accounts:
            print('No account known yet: each session that reports its usage adds the account it is on.')
        return 0
    word = words[0]
    if word not in ACCOUNT_WORDS:
        raise Refusal(f'account: {word} is not one of list, {", ".join(ACCOUNT_WORDS)}.')
    if len(words) != 2:
        raise Refusal(f'account {word} needs which account: its key, name or anchor number (`sessions.py account`).')
    account = _account_named(registry.accounts, words[1])
    if word == 'moved' and into is None:
        raise Refusal('account moved needs --into: the tracked account whose weekly reset moved to this one.')
    body = {'action': ACCOUNT_WORDS[word], 'anchor': account.anchor, 'plan': plan_key(plan), 'size': size, 'name': name,
            'into': None if into is None else _account_named(registry.accounts, into).anchor}
    body = {key: value for key, value in body.items() if value is not None}
    _, refusal = _checked(body)
    if refusal:
        raise Refusal(refusal)
    caller = _session_caller(root, env, writes=False)
    moment = int(now.timestamp() * 1000)
    folder = caller.root / FILES_DIR / 'dashboard' / 'requests'
    write_atomic(folder / f'{moment}-{secrets.token_hex(2)}.json', json.dumps({'at': moment, 'account': body}))
    coordinator = project_coordinator(caller.root)
    running = coordinator is not None and holder_record(coordinator, caller.records, state_of) is not None
    minutes = int(REQUEST_MAX_AGE.total_seconds() // 60)
    when = ('the coordinator mod applies it within a minute' if running else 'no coordinator runs in this project '
            f'now: one that starts within {minutes} minutes applies it, else it lapses')
    print(f'Requested: {word} {account_key(account.anchor)} ({account_label(account)}); {when}.')
    return 0


def _clearance_of(coordinator: Coordinator, row: Row, file: SessionFile | None) -> tuple[Grant | None, int]:
    """A running session's grant and what is left of it; none outside an open day."""
    if coordinator.day is None or not coordinator.day.open:
        return None, 0
    grant = grant_for(coordinator, row.session_id, row.record)
    return grant, clearance(grant, file.starts if file is not None else ())


def _releases(coordinator: Coordinator) -> dict[str, datetime]:
    """When the coordinator last released each session (`grant SESSION --count 0`), by conversation id."""
    raw = coordinator.data.get('released')
    moments = {sid: _parse_stamp(stamp) for sid, stamp in (raw.items() if isinstance(raw, dict) else ())
               if SESSION_ID.fullmatch(sid) and isinstance(stamp, str)}
    return {sid: moment for sid, moment in moments.items() if moment is not None}


def _releases_kept(coordinator: Coordinator, now: datetime, drop: str) -> dict[str, str]:
    """The releases worth keeping, `drop`'s apart: one older than ACTIVE_MINUTES masks only state changes older
    still, which no longer count anyway."""
    return {sid: _stamp(moment) for sid, moment in _releases(coordinator).items()
            if sid != drop and timedelta(minutes=-1) <= now - moment <= timedelta(minutes=ACTIVE_MINUTES)}


def _spoken(file: SessionFile | None, now: datetime) -> datetime | None:
    """When the user last prompted a session (the mod's `spoke`), if in the last ACTIVE_MINUTES; else None. Its own
    turns and state changes never count (j289): one idle after its Done held a place ten more minutes."""
    spoken = _parse_stamp(file.spoken_at) if file is not None and file.spoken_at else None
    return spoken if spoken is not None and abs(now - spoken) <= timedelta(minutes=ACTIVE_MINUTES) else None


def _place(coordinator: Coordinator, row: Row, directory: Directory, now: datetime) -> str | None:
    """Why a running session holds a place at once: 'busy' (a turn running), 'cleared' (clearance left), 'spoken'
    (the user prompted it lately; a release does not undo that); None: it holds none. Parked (j55): busy or spoken
    only, never its clearance."""
    if row.record is None:
        return 'reopening'  # j161 R11: _working's stand-in for a fresh reopen ask
    file = directory.files.get(row.session_id)
    if row.record.status == 'busy':
        return 'busy'
    if park_of(coordinator, row.session_id, file, now) is None and _clearance_of(coordinator, row, file)[1]:
        return 'cleared'
    return 'spoken' if _spoken(file, now) is not None else None


def _working(coordinator: Coordinator, directory: Directory, holder: Record | None, now: datetime) -> list[Row]:
    """The running sessions holding a place at once (_place), the coordinator apart; then a fresh reopen ask's
    closed session (j161 R11), as a Row with no record (`_place`: 'reopening')."""
    working = []
    for row in directory.running:
        record = row.record
        if record is None or row.empty or (holder is not None and record.pid == holder.pid):
            continue  # an empty tab: hidden from the board, so never working
        if _place(coordinator, row, directory, now) is not None:
            working.append(row)
    pending = reopen_pending(directory, now)
    if pending is not None:
        sid = pending['id']
        working.append(Row(name=directory.display.get(sid), address=None, status='reopening', short_id=sid[:8] or 'unknown',
                           session_id=sid, note=None, is_you=False, changed=False,
                           folder=directory.root.name or str(directory.root), kind='reopening', open=0,
                           waiting_on=None))
    return working


def _dashboard_json(project: Path, name: str) -> Any:
    """A JSON file the coordinator mod writes in FILES_DIR/dashboard; None when missing or unreadable."""
    try:
        return json.loads((project / FILES_DIR / 'dashboard' / name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def reopen_pending(directory: Directory, now: datetime) -> dict | None:
    """The mod's reopen ask (REOPEN_FILE, j161 Part 2), or the extension's claim of it (REOPEN_CLAIMED_FILE, R21),
    `{id, at}` while it holds a place: under REOPEN_WAIT_MINUTES old (a minute ahead allowed: clocks) and its session
    not running yet, by any id it has had or (a new, unlinked id) by its name. Else None. A file present but unreadable
    (read mid-write: the mod's write is not atomic) holds the place too, timed by its mtime, id ''."""
    for name in (REOPEN_FILE, REOPEN_CLAIMED_FILE):
        ask = _reopen_ask(directory.root / FILES_DIR / 'dashboard' / name)
        if ask is None:
            continue
        sid, at = ask
        if not timedelta(minutes=-1) <= now - at < timedelta(minutes=REOPEN_WAIT_MINUTES):
            continue
        shown = directory.display.get(sid) if sid else None
        if sid and (sid in directory.aliases or any(row.session_id == sid or (shown and row.name == shown)
                                                    for row in directory.running)):
            continue  # registered: its own place rules count it now
        return {'id': sid, 'at': at.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')}
    return None


def _reopen_ask(path: Path) -> tuple[str, datetime] | None:
    """A reopen file's (id, at): None when missing or holding no id; ('', mtime) when unreadable."""
    try:
        text = path.read_text(encoding='utf-8')
        mtime = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        return None
    try:
        ask = json.loads(text)
    except ValueError:
        return '', mtime
    if not isinstance(ask, dict) or not isinstance(ask.get('id'), str) or not ask['id']:
        return None
    at = _parse_moment(ask.get('at'))
    return (ask['id'], at) if at is not None else None


def reopen_failed(project: Path, now: datetime) -> set[str]:
    """Sessions whose second reopen today did not start (REOPEN_FAILED_FILE, the mod's record): `{id: local date}`,
    today's only."""
    failed = _dashboard_json(project, REOPEN_FAILED_FILE)
    today = now.astimezone().date().isoformat()
    return {sid for sid, day in failed.items() if day == today} if isinstance(failed, dict) else set()


def _place_name(coordinator: Coordinator, row: Row, directory: Directory, now: datetime) -> str:
    """A place holder's name and why it holds one: `guns: busy`, `ships: the user spoke at 15:20, holds to 15:30`
    (j191: `you spoke` read as the coordinator's own message; the hold lapses ACTIVE_MINUTES on)."""
    name = row.name or row.short_id
    place = _place(coordinator, row, directory, now)
    spoken = _spoken(directory.files.get(row.session_id), now) if place == 'spoken' else None
    if spoken is not None:
        lapse = spoken + timedelta(minutes=ACTIVE_MINUTES)
        return (f'{name}: the user spoke at {spoken.astimezone().strftime("%H:%M")}, '
                f'holds to {lapse.astimezone().strftime("%H:%M")}')
    return f'{name}: {place}'


def _grant_row(coordinator: Coordinator, grant: Grant, directory: Directory) -> Row | None:
    """The running session a grant belongs to, by conversation or (after a /clear) by process, or None."""
    return next((row for row in directory.running if grant_for(coordinator, row.session_id, row.record) == grant),
                None)


def _grant_left(coordinator: Coordinator, grant: Grant, directory: Directory) -> int:
    """What is left of a grant, counted from its running session's own file (the one carried over after a /clear).
    A grant no running session holds (its session closed, or restarted after a /clear) counts against nothing."""
    row = _grant_row(coordinator, grant, directory)
    if row is None:
        return 0
    file = directory.files.get(row.session_id)
    return clearance(grant, file.starts if file is not None else ())


def _started_today(day: Day, files: Iterable[SessionFile]) -> int:
    """Today's starts, of both kinds, in every session's file."""
    return sum(1 for file in files for start in file.starts if start.day == day.id)


def run_grant(root: Path, env: Mapping[str, str], now: datetime, session: str | None, count: int,
              tasks: str | None = None, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`grant`: the coordinator clears a running session for its next `count` tasks, replacing any grant it had,
    or with 0 takes its clearance back. Refused past the day's total, and for a session not yet working once the
    day's sessions working at once are full."""
    if not 0 <= count <= GRANT_MAX:
        raise Refusal(f'--count must be 0 to {GRANT_MAX}: the next tasks to clear, through one that delivers.')
    with _coordinating(root, env, state_of) as (caller, coordinator):
        return _grant_to(root, env, now, session, count, tasks, state_of, caller, coordinator)


def _grant_to(root: Path, env: Mapping[str, str], now: datetime, session: str | None, count: int, tasks: str | None,
              state_of: Callable[[int, int | None], State], caller: Caller, coordinator: Coordinator) -> int:
    day = coordinator.day
    if day is None or not day.open:
        raise Refusal('No day is open: open one first (day open).')
    if count > 0 and day.paused_at(now):
        raise Refusal(f'{_pause_text(day)}: no grants until then, or the user lifts it (day resume).')
    spent_share = past_share(caller.root, now) if count > 0 else None  # review F3: the share holds grant as advance
    if spent_share is not None:
        raise Refusal(SHARE_SPENT.format(share=spent_share))
    directory = build_directory(root, env, now, state_of, caller=caller)
    try:
        who = resolve_session(directory, session or '')
    except Refusal:
        closed = resolve_session(directory, session or '', include_closed=True)  # refuses when it names no one
        if count:
            raise Refusal(f'{closed.name} is not running: grant it work when it runs.') from None
        who = closed  # a closed session's grant can still be taken back
    row = next((row for row in directory.running if row.session_id == who.session_id), None)
    record = row.record if row is not None else None
    if record is not None and caller.own is not None and record.pid == caller.own.pid:
        raise Refusal('The coordinator does no project work: grant the session that will do it.')
    if count == 0:
        taken = _take_back(coordinator, directory, who, now)
        if taken.grant is None and not taken.gone:
            print(f'{who.name} has no grant: nothing to take back.')
            return 0
        _save_coordinator(caller, {**coordinator.data, **taken.changes}, f"take back {who.name}'s grant", now)
        print('\n'.join([_no_longer_cleared(who.name, row is not None), *(line for _, line in taken.removed)]))
        return 0
    park = park_of(coordinator, who.session_id, directory.files.get(who.session_id), now)
    if park is not None:
        raise Refusal(f"{who.name} is parked ({park.reason}): `park {_named(who)} --off` first, on the user's word.")
    current = grant_for(coordinator, who.session_id, record)
    gone = _gone_grants(coordinator, directory, who.name)
    raw = coordinator.data.get('grants')
    grants = {key: value for key, value in (raw.items() if isinstance(raw, dict) else ())
              if key not in gone and (current is None or key != current.session_id)}
    released = _releases_kept(coordinator, now, who.session_id)
    if not tasks:
        raise Refusal('--tasks names the tasks it is cleared for, in order, on one line: needed for a count above 0.')
    line = _line('--tasks', tasks)
    if day.total is not None:
        files = load_session_files(caller.root)
        started = _started_today(day, files.values())
        elsewhere = sum(_grant_left(coordinator, grant, directory) for grant in coordinator.grants
                        if grant != current and grant.session_id not in gone)
        if started + elsewhere + count > day.total:
            raise Refusal(f"That would pass today's total of {day.total}: {started} started, {elsewhere} cleared for "
                          f'other sessions, and {count} more. Grant fewer, or ask the user.')
    working = _working(coordinator, directory, caller.own, now)
    places, why = places_now(day, coordinator, caller.root, now, env)
    if who.session_id not in {other.session_id for other in working} and len(working) >= places:
        names = ', '.join(_place_name(coordinator, other, directory, now) for other in working)
        raise Refusal(f'{len(working)} sessions hold places ({names}), and the day allows {places} at once'
                      + (f' ({why})' if why else '') + ': wait for one to finish with plan add (advance grants it '
                      'once a place frees), take back one that is cleared and idle (grant SESSION --count 0), or ask '
                      'the user to raise it (day set --at-once N).')
    grants[who.session_id] = {'name': who.name, 'count': count, 'tasks': line, 'granted': _stamp(now),
                              'pid': record.pid if record is not None else None,
                              'procStart': str(record.proc_start) if record and record.proc_start is not None
                              else None}
    what = 'its next task' if count == 1 else f'its next {count} tasks'
    _save_coordinator(caller, {**coordinator.data, 'grants': grants, 'released': released},
                      f'clear {who.name} for {what}', now)
    print(f'{who.name} is cleared for {what}: {line}. Send it the handover now.')
    once_saved(lambda: print_decisions(caller.root, env, _grant_words(caller.root, line)))  # never changes the grant
    return 0


def _grant_words(project: Path, tasks: str) -> str:
    """What a grant's decisions are looked up by: each `j<id>` handle's job title, then the rest of `tasks`. A handle
    naming no job is dropped; an unreadable database gives the rest alone."""
    titles: list[str] = []
    try:
        with _reading(project) as conn:
            for number in TASK_HANDLE.findall(tasks):
                found = store.job(conn, int(number)) if conn is not None else None
                titles += [str(found['title'])] if found is not None and found['title'] else []
    except Exception:  # noqa: BLE001 - the lookup is advice: a grant already saved stays as it is
        titles = []
    return ' '.join([*titles, TASK_HANDLE.sub(' ', tasks)])


def _no_longer_cleared(name: str, running: bool) -> str:
    return f'{name} is no longer cleared' + ('; it holds a place only while busy or while the user talks to it.'
                                             if running else '.')


def _gone_grants(coordinator: Coordinator, directory: Directory, name: str) -> set[str]:
    """Grants a session left behind by a /clear and a restart: its name, no running session holding them."""
    return {grant.session_id for grant in coordinator.grants
            if grant.name == name and _grant_row(coordinator, grant, directory) is None}


def _item_row(item: Mapping, directory: Directory) -> Row | None:
    """A plan item's running session: by conversation, through former ids, else by process (R6)."""
    current = directory.aliases.get(item['sessionId'], item['sessionId'])
    proc_start = parse_filetime(item.get('procStart'))
    return next((row for row in directory.running if row.session_id == current), None) or next(
        (row for row in directory.running if row.record is not None and row.record.pid == item.get('pid')
         and proc_start is not None and row.record.proc_start is not None
         and _same_start(row.record.proc_start, proc_start)), None)


def _jobs(project: Path, numbers: Iterable[int]) -> tuple[dict[int, Any], set[int]]:
    """The named jobs' rows, and the open jobs another open job holds (job_after)."""
    with _reading(project) as conn:
        if conn is None:
            return {}, set()
        rows = {number: row for number in set(numbers) if (row := store.job(conn, number)) is not None}
        return rows, set(sessions_projects.held(store.after_edges(conn)))


@dataclasses.dataclass(frozen=True)
class TakenBack:
    """_take_back's result: the record's changed parts (grants, released, plan), the clearance left that was taken,
    each plan item removed (its id, its line), the grant taken (None: none), grants left behind by a /clear."""
    changes: dict
    left: int
    removed: list[tuple[str, str]]
    grant: Grant | None
    gone: set[str]


def _take_back(coordinator: Coordinator, directory: Directory, row: Row | Who, now: datetime) -> TakenBack:
    """A session's grant taken back (grant --count 0, park, plan drop). Its granted plan items go with it (j55 D3):
    done when their jobs are closed (advance's sync rule), else removed, so no advance grants them again once the
    hand release lapses. No write, no print."""
    running = next((other for other in directory.running if other.session_id == row.session_id), None)
    name = row.name or row.session_id[:8]
    current = grant_for(coordinator, row.session_id, running.record if running is not None else None)
    gone = _gone_grants(coordinator, directory, name)
    raw = coordinator.data.get('grants')
    grants = {key: value for key, value in (raw.items() if isinstance(raw, dict) else ())
              if key not in gone and (current is None or key != current.session_id)}
    released = _releases_kept(coordinator, now, row.session_id)
    if running is not None:  # the board shows when (releasedAt)
        released[row.session_id] = _stamp(now)
    file = directory.files.get(row.session_id)
    left = clearance(current, file.starts if file is not None else ())
    ids = _ids_of(directory, row.session_id)
    items = plan_items(coordinator.data)
    taken = [item for item in items if item['state'] == 'granted' and (
        item['sessionId'] in ids or (running is not None and _item_row(item, directory) is running))]
    changes: dict = {'grants': grants, 'released': released}
    if not taken:
        return TakenBack(changes, left, [], current, gone)
    jobs, _ = _jobs(directory.root, [number for item in taken for number in _plan_named(item['tasks'])])
    plan, removed = [], []
    for item in items:
        named = _plan_named(item['tasks'])
        if not any(item is other for other in taken):
            plan.append(item)
        elif all(number not in jobs or jobs[number]['closed_at'] is not None for number in named):
            plan.append({**item, 'state': 'done'})
        else:
            removed.append((item['id'], f"{item['id']} ({', '.join(f'j{number}' for number in named)}) removed from "
                                        'the plan: `plan add` to resume.'))
    changes['plan'] = plan
    return TakenBack(changes, left, removed, current, gone)


def run_park(root: Path, env: Mapping[str, str], now: datetime, session: str | None, reason: str | None,
             until: str | None, off: bool, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`park` (j55 D1): a parked session is never ready, nudged, placed or granted until lifted or `until`. The
    coordinator parks and lifts any other session; any other session parks only itself and lifts only its own park.
    Parking takes its grant back with its granted plan items (D3); queued jobs stay queued. Bare: the list, no write."""
    listing = session is None and reason is None and until is None and not off
    if off and (reason is not None or until is not None):
        raise Refusal('--off takes no --reason or --until.')
    if not listing and not off and reason is None:
        raise Refusal('--reason is needed: why the session is parked, on one line.')
    line = _line('--reason', reason) if reason is not None else ''
    moment = _until_moment(now, until) if until is not None else None
    caller = _session_caller(root, env, unreadable=ROLE_UNREADABLE, writes=not listing)  # writes: read in the claim
    coordinator = project_coordinator(caller.root)
    if coordinator is None:
        raise Refusal("This project has no coordinator: parks are kept in the coordinator's record (/sessions, §8).")
    by_coordinator = _is_coordinator(caller, coordinator, state_of)
    directory = build_directory(root, env, now, state_of, caller=caller)
    if listing:
        return _list_parks(coordinator, directory, now)
    files = load_session_files(caller.root)
    own = directory.aliases.get(caller.session_id, caller.session_id)
    if session is None:
        who = Who(directory.display.get(own) or caller.session_id[:8], caller.session_id)
    else:
        who = resolve_session(directory, session, include_closed=True, files=files)
    is_self = directory.aliases.get(who.session_id, who.session_id) == own
    if by_coordinator and is_self and not off:  # a park set before it took the role still lifts
        raise Refusal('The coordinator is never parked: it does no project work, and it paces the others.')
    coordinator_name = _holder_name(root, coordinator, caller.records)
    if not by_coordinator and not is_self:
        raise Refusal(f'Only the coordinator parks another session: `park --reason` parks this one; ask '
                      f'{coordinator_name} to park {who.name}.')
    file = _mine(caller, files)[0] if is_self else directory.files.get(who.session_id) or files.get(who.session_id)
    found = park_found(coordinator, who.session_id, file, now)
    if found is not None and found[1].by == 'coordinator' and not by_coordinator:
        raise Refusal(f'{who.name} is parked by the coordinator: ask it ({coordinator_name}); it lifts a park on the '
                      "user's word.")
    kept = parks_data(coordinator, now)  # lapsed parks dropped at every write
    if found is not None:
        kept.pop(found[0])
    data = {key: value for key, value in coordinator.data.items() if key != 'parks'}
    if off:
        if found is None:
            print(f'{who.name} is not parked.')
            return 0
        ids = _ids_of(directory, who.session_id)  # park's take-back stamped it: dropped, else not ready ACTIVE_MINUTES
        released = {sid: _stamp(moment) for sid, moment in _releases(coordinator).items() if sid not in ids}
        _save_coordinator(caller, {**data, **({'released': released} if 'released' in data else {}),
                                   **({'parks': kept} if kept else {})}, f'unpark {who.name}', now)
        print(f'Unparked {who.name}.')
        return 0
    kept[park_key(who.session_id, file)] = {'by': 'coordinator' if by_coordinator else 'self', 'since': _stamp(now),
                                            'until': _stamp(moment) if moment is not None else None,
                                            'reason': line, 'name': who.name}
    taken = _take_back(coordinator, directory, who, now)
    changes = dict(taken.changes)
    if taken.grant is None:
        changes.pop('released')  # no grant: nothing released by hand
    _save_coordinator(caller, {**data, **changes, 'parks': kept}, f'park {who.name}', now)
    removed = [item for item, _ in taken.removed]
    took = (f'grant taken back ({taken.left} of {taken.grant.count} left)' if taken.grant is not None
            else 'no grant to take back')
    print(f'Parked {who.name}: {took}' + (f', {", ".join(removed)} removed from the plan' if removed else '')
          + f'; no ready wake, nudge, place or grant until `park {_named(who)} --off`'
          + (f' or {_clock(_stamp(moment))}' if moment is not None else '') + '.')
    return 0


def _park_lines(coordinator: Coordinator, directory: Directory, now: datetime) -> list[str]:
    """Each standing park as one line, a closed session's marked."""
    standing, stored = parks(coordinator, now), parks_data(coordinator, now)
    names = {}
    for row in directory.running:
        found = park_found(coordinator, row.session_id, directory.files.get(row.session_id), now)
        if found is not None:
            names[found[0]] = row.name or row.short_id
    return [f'{names.get(key) or _text(stored[key].get("name")) or key[:8]}: by {park.by} since '
            f'{_clock(_stamp(park.since))}' + (f', until {_clock(_stamp(park.until))}' if park.until is not None else '')
            + f': {park.reason}' + ('' if key in names else ' (closed)') for key, park in standing.items()]


def _list_parks(coordinator: Coordinator, directory: Directory, now: datetime) -> int:
    """`park` bare: each standing park, a closed session's marked."""
    lines = _park_lines(coordinator, directory, now)
    print('\n'.join(lines) if lines else 'No session is parked.')
    return 0


def run_grants(root: Path, env: Mapping[str, str], now: datetime,
               state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`grants` (j55 D5): a line per standing grant (session, what is left of its count, its tasks, when granted, the
    plan item it came from), then the parks, then the take-backs of the last ACTIVE_MINUTES. Read-only, so a
    coordinator reads what stands without the board's rest."""
    caller = _session_caller(root, env, unreadable=ROLE_UNREADABLE, writes=False)  # a listing: no write transaction
    coordinator = project_coordinator(caller.root)
    if coordinator is None:
        raise Refusal("This project has no coordinator: grants are kept in the coordinator's record (/sessions, §8).")
    directory = build_directory(root, env, now, state_of, caller=caller)
    items = [item for item in plan_items(coordinator.data) if item['state'] == 'granted']
    lines = []
    for grant in coordinator.grants:
        ids = _ids_of(directory, grant.session_id)
        item = next((item for item in items if item['sessionId'] in ids and item['tasks'] == grant.tasks), None)
        plan = f', plan {item["id"]}' if item is not None else ''  # named only when its tasks are the grant's
        if _grant_row(coordinator, grant, directory) is None:  # no count: its starts are in a file not read here
            lines.append(f'{grant.name}: grant of {grant.count} ({grant.tasks}), granted {_clock(grant.granted)}{plan}; '
                         'not running')
        else:
            lines.append(f'{grant.name}: {_grant_left(coordinator, grant, directory)} of {grant.count} left '
                         f'({grant.tasks}), granted {_clock(grant.granted)}{plan}')
    lines += [f'parked: {line}' for line in _park_lines(coordinator, directory, now)]
    for session_id, moment in sorted(_releases(coordinator).items(), key=lambda pair: pair[1]):
        if timedelta(0) <= now - moment <= timedelta(minutes=ACTIVE_MINUTES):
            name = directory.display.get(directory.aliases.get(session_id, session_id)) or session_id[:8]
            lines.append(f'taken back: {name} at {_clock(_stamp(moment))}')
    print('\n'.join(lines) if lines else 'No grants, parks or recent take-backs.')
    return 0


# -- the day roll (j68 T7, spec D6) --------------------------------------------------------------------------------

# The zone for the start hour and day dates; None = the machine's. Tests set one (no tzset on Windows).
LOCAL_ZONE: tzinfo | None = None
NO_ROLL = 'no roll'
NO_FIRST_DAY = 'no roll: no earlier day to carry; open the first day with day open'


def _local_moment(moment: datetime) -> datetime:
    return moment.astimezone(LOCAL_ZONE)


def _carried_grants(project: Path, grants: object) -> dict:
    """The grants whose session still has a current, open job: its work goes on across the roll; the rest drop."""
    if not isinstance(grants, dict):
        return {}
    kept = {}
    with _reading(project) as conn:
        if conn is None:
            return {}
        for session_id, grant in grants.items():
            key = store.key_of(conn, session_id)
            job = store.current_job(conn, key) if key is not None else None
            if job is not None and job['closed_at'] is None:
                kept[session_id] = grant
    return kept


def _dropped(data: Mapping) -> list[str]:
    """The pending plan items a roll drops: the jobs each names (`j1`), else its plan id (`p2`)."""
    dropped: list[str] = []
    for item in plan_items(data):
        if item['state'] == 'pending':
            dropped += [f'j{number}' for number in _plan_named(item['tasks'])] or [item['id']]
    return list(dict.fromkeys(dropped))


def _roll(caller: Caller, coordinator: Coordinator, now: datetime) -> tuple[str, int, list[str]] | str:
    """Today's auto day from the last one, in one write: (its id, grants carried, items dropped). Else why not:
    a day (open or closed) already carries today's local date (a day closed today stays closed), or no day to carry
    (none ever opened, or its record unreadable: the first day's numbers are the user's, j364)."""
    last = coordinator.day
    if last is None:
        return NO_FIRST_DAY
    opened = _parse_stamp(last.id)
    if opened is not None and _local_moment(opened).date() == _local_moment(now).date():
        return NO_ROLL
    # The record holds one day: today's replaces the last, closed or open (a close and an open, as one write).
    day = _new_day(None, now, 'open', at_once=last.at_once, total=last.total, unlimited=last.total is None,
                   auto=True, pace=last.pace, roll=True)  # D6: always auto, even after a `day set --normal`
    until = _parse_stamp(last.paused_until)
    if until is not None and until > now:  # final review I3: a pause past the start hour (away till Monday) holds
        day = dataclasses.replace(day, paused_until=last.paused_until, pause_reason=last.pause_reason)
    data = {**coordinator.data, 'day': _day_data(day),
            'grants': _carried_grants(caller.root, coordinator.data.get('grants'))}
    dropped = _dropped(coordinator.data)
    data.pop('plan', None)  # as day close: the plan goes, its ids start again (j549 D1)
    data.pop('planLast', None)
    _save_coordinator(caller, data, 'roll the day', now)
    return day.id, len(data['grants']), dropped


def run_day_roll(root: Path, env: Mapping[str, str], now: datetime, as_json: bool = False,
                 state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`day roll` (j68 D6): the coordinator mod's every tick. In an autonomous project, at or after its start hour
    (local), with no day carrying today's local date: today's auto day opens with the last day's at once, total and
    pace (unlimited allowed), the last closed. Grants of sessions on a current job carry, the rest drop with the
    plan. Else `no roll`, nothing changed. Text mode ends with day close's notebook prune hint; json stays one line."""
    project = find_caller(root, env, need_records=False).root
    rolled: tuple[str, int, list[str]] | str = NO_ROLL
    if read_mode(project) == AUTONOMOUS and f'{_local_moment(now):%H:%M}' >= read_day_start(project):
        with _coordinating(root, env, state_of) as (caller, coordinator):
            rolled = _roll(caller, coordinator, now)
    if as_json:
        done = not isinstance(rolled, str)
        print(json.dumps({'rolled': done, 'day': rolled[0] if done else None, 'dropped': rolled[2] if done else []}))
    elif isinstance(rolled, str):
        print(rolled)
    else:
        print(f'rolled: {rolled[1]} dropped: {" ".join(rolled[2]) or "none"}')
        prune = notebook_line(project, at_close=True)
        if prune:
            print(prune)
    return 0

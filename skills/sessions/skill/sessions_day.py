"""The coordinator's commands: day, budget, usage, requests, grant.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import math
import secrets
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_accounts import (
    account_key, account_label, accounts_path, Account, active, anchor_of, anchors_match, apply_request, _checked,
    in_use, load as load_accounts, record_reading, Registry, _resets)
from sessions_base import (
    ACTIVE_MINUTES, AT_ONCE_MAX, _clock, DEFAULT_AT_ONCE, FILES_DIR, GRANT_MAX, _line, notebook_line, _parse_moment,
    _parse_stamp, process_state, Record, Refusal, REQUEST_MAX_AGE, REQUEST_SKEW, ROLE_UNREADABLE, SESSION_ID, _stamp,
    State, TOTAL_MAX, WEEK_DAYS)
from sessions_pace import places_now
from sessions_files import load_session_files, SessionFile, _unlink_once_saved, write_atomic, _writing
from sessions_coordination import (
    AccountDay, Budget, _budget, _budget_data, clearance, Coordinator, Day, _day_data, Grant, grant_for, holder_record,
    _pause_text, plan_items, _plan_named, project_coordinator, _same_window, _save_coordinator, _spent_text, _tomorrow,
    _window_ended)
from sessions_directory import build_directory, Caller, Directory, _holder_name, resolve_session, Row, _session_caller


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
    holder = holder_record(coordinator, caller.records, state_of)
    if holder is None or caller.own is None or holder.pid != caller.own.pid:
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
    return (f'{"autonomous" if day.auto else "normal"} mode, {day.at_once} working at once'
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
        moment = _tomorrow(now) if until == 'tomorrow' else _parse_stamp(until or '')
        if moment is None:
            raise Refusal('--until takes tomorrow or a stamp like 2026-10-15T00:00:00Z (UTC).')
        if moment <= now:
            raise Refusal('--until must be later than now.')
        until, reason = _stamp(moment), _line('--reason', reason)
    with _coordinating(root, env, state_of) as (caller, coordinator):
        return _change_day(caller, coordinator, now, action, at_once, total, unlimited, auto, until, reason, pace)


def _new_day(current: Day | None, now: datetime, action: str, at_once: int | None = None, total: int | None = None,
             unlimited: bool = False, auto: bool | None = None, until: str | None = None,
             reason: str | None = None, pace: bool | None = None) -> Day:
    """The day an action makes of the current one; refuses what the action cannot do. A day's total is a number or
    unlimited, chosen on purpose (j364, the user 2026-10-20): `open` refuses without one."""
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
    if day.auto and day.total is None:
        raise Refusal('Autonomous mode needs --total: the most tasks the day may start.')
    return day


def _change_day(caller: Caller, coordinator: Coordinator, now: datetime, action: str, at_once: int | None,
                total: int | None, unlimited: bool, auto: bool | None, until: str | None = None,
                reason: str | None = None, pace: bool | None = None) -> int:
    current = coordinator.day
    if action == 'resume' and current is not None and current.open and not current.paused_at(now):
        print('The day is not paused.')
        return 0
    day = _new_day(current, now, action, at_once, total, unlimited, auto, until, reason, pace)
    data = {**coordinator.data, 'day': _day_data(day)}
    ledger = _budget(coordinator.data.get('budget'))
    spent = (_spent_text(ledger, now, weighted_used(ledger, load_accounts(accounts_path()), now))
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
    registry = load_accounts(accounts_path(env))
    with _coordinating(root, env, state_of) as (caller, coordinator):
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
        paused = day is not None and day.paused_at(now)
        print(json.dumps({'used': used, 'budget': ledger.share, 'weekDays': ledger.week_days,
                          'date': ledger.date or None, 'paused': paused,
                          'pausedUntil': day.paused_until if paused else None, 'spent': spent,
                          'justSpent': just_spent}))
    return 0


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
    # The project row is saved: a registry that is locked or unwritable costs only the account record (j276).
    with contextlib.suppress(OSError, Refusal):
        record_reading(accounts_path(env), windows.get('seven-day'), windows.get('five-hour'), stamp,
                       previous_resets)
    print('Usage saved.')
    return 0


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


def _whole(value: object, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _apply_account_request(body: dict, now: datetime, accounts: Path) -> tuple[bool, str | None]:
    """An account request (D3), alone in its file; the registry says what it did. A registry that stays locked: no
    reply (None), so the file waits for the next run; one that cannot be written is a refusal, not a crash."""
    if body.keys() - {'at', 'account'}:
        return False, 'refused: an account request changes nothing else'
    try:
        applied, said = apply_request(accounts, body['account'], now)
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
    if 'total' in body and body['total'] is not None and not _whole(body['total'], 1, TOTAL_MAX):
        return False, f'refused: total must be 1-{TOTAL_MAX} or null', day, ledger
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
    body = {'action': ACCOUNT_WORDS[word], 'anchor': account.anchor, 'plan': plan, 'size': size, 'name': name,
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
            if sid != drop and now - moment <= timedelta(minutes=ACTIVE_MINUTES)}


def _spoken(file: SessionFile | None, now: datetime) -> datetime | None:
    """When the user last prompted a session (the mod's `spoke`), if in the last ACTIVE_MINUTES; else None. Its own
    turns and state changes never count (j289): one idle after its Done held a place ten more minutes."""
    spoken = _parse_stamp(file.spoken_at) if file is not None and file.spoken_at else None
    return spoken if spoken is not None and abs(now - spoken) <= timedelta(minutes=ACTIVE_MINUTES) else None


def _place(coordinator: Coordinator, row: Row, directory: Directory, now: datetime) -> str | None:
    """Why a running session holds a place at once: 'busy' (a turn running), 'cleared' (clearance left), 'spoken'
    (the user prompted it lately; a release does not undo that); None: it holds none."""
    file = directory.files.get(row.session_id)
    if row.record.status == 'busy':
        return 'busy'
    if _clearance_of(coordinator, row, file)[1]:
        return 'cleared'
    return 'spoken' if _spoken(file, now) is not None else None


def _working(coordinator: Coordinator, directory: Directory, holder: Record | None, now: datetime) -> list[Row]:
    """The running sessions holding a place at once (_place), the coordinator apart."""
    working = []
    for row in directory.running:
        record = row.record
        if record is None or row.empty or (holder is not None and record.pid == holder.pid):
            continue  # an empty tab: hidden from the board, so never working
        if _place(coordinator, row, directory, now) is not None:
            working.append(row)
    return working


def _place_name(coordinator: Coordinator, row: Row, directory: Directory, now: datetime) -> str:
    """A place holder's name and why it holds one: `guns: busy`, `ships: you spoke at 15:20`."""
    name = row.name or row.short_id
    place = _place(coordinator, row, directory, now)
    if place == 'spoken':
        spoken = _spoken(directory.files.get(row.session_id), now)
        return f'{name}: you spoke at {spoken.astimezone().strftime("%H:%M")}'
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
    current = grant_for(coordinator, who.session_id, record)
    gone = {grant.session_id for grant in coordinator.grants  # left behind by a /clear and a restart
            if grant.name == who.name and _grant_row(coordinator, grant, directory) is None}
    raw = coordinator.data.get('grants')
    grants = {key: value for key, value in (raw.items() if isinstance(raw, dict) else ())
              if key not in gone and (current is None or key != current.session_id)}
    released = _releases_kept(coordinator, now, who.session_id)
    if count == 0:
        if current is None and not gone:
            print(f'{who.name} has no grant: nothing to take back.')
            return 0
        if row is not None:  # the board shows when (releasedAt)
            released[who.session_id] = _stamp(now)
        _save_coordinator(caller, {**coordinator.data, 'grants': grants, 'released': released},
                          f"take back {who.name}'s grant", now)
        print(f'{who.name} is no longer cleared' + ('; it holds a place only while busy or while the user talks to it.'
                                                     if row is not None else '.'))
        return 0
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
    places, why = places_now(day, coordinator, caller.root, now)
    if who.session_id not in {other.session_id for other in working} and len(working) >= places:
        names = ', '.join(_place_name(coordinator, other, directory, now) for other in working)
        raise Refusal(f'{len(working)} sessions hold places ({names}), and the day allows {places} at once'
                      + (f' ({why})' if why else '') + ': wait for one to finish, take back one that is cleared and '
                      'idle (grant SESSION --count 0), or ask the user to raise it (day set --at-once N).')
    grants[who.session_id] = {'name': who.name, 'count': count, 'tasks': line, 'granted': _stamp(now),
                              'pid': record.pid if record is not None else None,
                              'procStart': str(record.proc_start) if record and record.proc_start is not None
                              else None}
    what = 'its next task' if count == 1 else f'its next {count} tasks'
    _save_coordinator(caller, {**coordinator.data, 'grants': grants, 'released': released},
                      f'clear {who.name} for {what}', now)
    print(f'{who.name} is cleared for {what}: {line}. Send it the handover now.')
    return 0

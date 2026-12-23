"""The coordinator's commands: day, grant, grants, park; the autonomous day roll.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

import sessions_codex_places as codex_places  # j774: a Codex chat's open task holds a place
import sessions_machine  # beside this script: the machine record and warning (j497)
import sessions_projects  # beside this script: holds between jobs (spec 2026-10-16)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_accounts import accounts_path, Account, active, anchors_match, load as load_accounts, Registry
from sessions_base import (
    ACTIVE_MINUTES, _clock, DEFAULT_AT_ONCE, GRANT_MAX, _line, notebook_line, _parse_moment, _parse_stamp,
    parse_filetime, process_state, Record, Refusal, ROLE_UNREADABLE, _same_start, SESSION_ID, _stamp, State, _text,
    Who)
from sessions_pace import places_now
from sessions_when import when_text
from sessions_background import is_working, refuse_testing
from sessions_files import load_session_files, once_saved, project_limits, _reading, SessionFile
from sessions_coordination import (
    Budget, _budget, BY_PROCESS, clearance, Coordinator, coordinator_process, Day, _day_data, Grant, grant_for,
    _pause_text, plan_items, _plan_named, project_coordinator, _save_coordinator, say_unavailable, _spent_text,
    _tomorrow)
from sessions_directory import (
    build_directory, Caller, Directory, find_caller, _holder_name, _mine, outside_stand_ins, Row, _session_caller)
from sessions_harness import session_word
from sessions_resolve import resolve_session
from sessions_outside_rows import OUTSIDE_KINDS, outside_grant_line
import sessions_wake_file as wake_file  # write_wake read at call time: the seam tests replace
from sessions_state import state_dir
from sessions_park import park_found, park_key, park_of, parks, parks_data
from sessions_workload import _ids_of  # j161: moved there, beside the work counts it serves
from sessions_reopen import reopen_pending  # j427 review m5: the reopen readers
from sessions_mode import AUTONOMOUS, read_day_start, read_mode, read_share, SHARE_SPENT
from sessions_decisions import print_decision_count


TASK_HANDLE = re.compile(r'\bj(\d+)\b')  # a job named in grant's --tasks (coordinator.md: by j<id>)


def _is_coordinator(caller: Caller, coordinator: Coordinator,
                    state_of: Callable[[int, int | None], State] = process_state) -> bool:
    """The caller is the role holder's process, proven by its process chain (spec D1). Chain unreadable: identity by
    environment, as before, said once (D1a)."""
    found = coordinator_process(caller, coordinator, state_of)
    if found is None:
        say_unavailable()
    return found is not False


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
                      f'is the coordinator, not this session. {BY_PROCESS}')
    return caller, coordinator


@contextlib.contextmanager
def _coordinating(root: Path, env: Mapping[str, str],
                  state_of: Callable[[int, int | None], State] = process_state,
                  writes: bool = True) -> Iterator[tuple[Caller, Coordinator]]:
    """_as_coordinator for a command that writes the coordinator's record: its reads and writes are one
    transaction (spec J8), so what it read is what it writes over."""
    yield _as_coordinator(root, env, state_of, writes)


def _fenced(root: Path, env: Mapping[str, str]) -> None:
    """j508 D7 at grant, day and a due day roll: the role check first, as at queue (POWER_REFUSED, logged; never an
    owner code), before the write scope; the mirror's check follows in `_coordinating`."""
    import sessions_role
    sessions_role.fence(root, 'grant', env)  # day hands out the day's grants: power grant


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
    _fenced(root, env)
    if action == 'open' and at_once is None:
        at_once = _level_places(root)
    with _coordinating(root, env, state_of) as (caller, coordinator):
        return _change_day(caller, coordinator, now, action, at_once, total, unlimited, auto, until, reason, pace, env)


def _level_places(root: Path) -> int:
    """A new day's places when the user names no number."""
    from sessions_level import is_extended  # here: only an open asks
    if not is_extended(state_dir(root)):
        return DEFAULT_AT_ONCE
    return max(DEFAULT_AT_ONCE, sessions_machine._threads() // 4)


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
             reason: str | None = None, pace: bool | None = None) -> Day:
    """The day an action makes of the current one; refuses what the action cannot do. A day's total is a number or
    unlimited, chosen on purpose (j364, the user 2026-10-20): a normal `open` refuses without one. An autonomous day
    needs none (j385): without one it is unlimited."""
    if total is not None and unlimited:
        raise Refusal('Give --total or --unlimited, not both.')
    if action == 'open':
        if current is not None and current.open:
            raise Refusal(f'A day is open since {_clock(current.id)}: close it first (day close).')
        if total is None and not unlimited and not auto:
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
        print(f'Day paused until {when_text(day.paused_until, now)}: {day.pause_reason}. go and grant start nothing new until '
              'then; day resume lifts it.')
    elif action == 'resume':
        print('Day resumed.')
    else:
        print(f'Day {"open" if action == "open" else "set"}: {_day_text(day)}.'
              + (f' {spent[0].upper()}{spent[1:]}.' if spent else ''))
        if action == 'set' and at_once is not None and day.pace:  # j62: the number alone changes nothing visible
            places = places_now(day, coordinator, caller.root, now, env)[0]
            print(f'Pace sets places now ({places}); --at-once applies when pace is off.')
    return 0


WEEK_USED = 'weekUsed'  # settings key (j68 T9, spec D10): {"resetsAt": <window end>, "days": {<local date>: used%}}
WINDOW_DAYS = 7  # T9-M2: no reset time ever read -> a day this many local days back no longer counts


def _week_days(days: Mapping[str, object], today: date) -> dict[str, object]:
    """`days` within the last WINDOW_DAYS local dates to `today` (T9-M2: with no reset time a week still ends)."""
    first = (today - timedelta(days=WINDOW_DAYS - 1)).isoformat()
    return {day: value for day, value in days.items() if isinstance(day, str) and day >= first}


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
    """Why a running session holds a place at once: 'busy' (a turn running, idle with agents at work: j395, or on its
    background run: j291), 'cleared' (clearance left), 'limited' (granted, stopped at a usage limit not yet reset:
    j293), 'spoken' (the user prompted it lately; a release does not undo that); None: it holds none. Parked (j55):
    busy or spoken only, never its grant. An outside stand-in (AG spec D2, Pi D7): fresh busy or clearance left only.
    A Codex chat (j774): 'task' while it holds an open task."""
    if row.kind == codex_places.CODEX_KIND:
        return 'task' if row.session_id in directory.codex_tasks else None
    file = directory.files.get(row.session_id)
    if row.kind in OUTSIDE_KINDS:
        return 'busy' if row.status == 'busy' else 'cleared' if _clearance_of(coordinator, row, file)[1] else None
    if row.record is None:
        return 'reopening'  # j161 R11: _working's stand-in for a fresh reopen ask
    if (is_working(row) and not row.background_tests) or directory.agents(row):  # j791 T3: job runs alone free it
        return 'busy'
    if park_of(coordinator, row.session_id, file, now) is None:
        grant, left = _clearance_of(coordinator, row, file)
        if left:
            return 'cleared'
        until = _limit_reset(directory, row) if grant is not None else None
        if until is not None and until > now:  # read only here: idle, granted, clearance spent (a database read)
            return 'limited'
    return 'spoken' if _spoken(file, now) is not None else None


def _limit_reset(directory: Directory, row: Row) -> datetime | None:
    """When the session's usage limit resets (its newest reading at the limit), else None."""
    return _parse_moment(project_limits(directory.root).get(row.session_id))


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
    working += [row for row in outside_stand_ins(directory) if _place(coordinator, row, directory, now) is not None]
    working += codex_places.stand_ins(directory)  # j774: each holds its place while a task is open
    pending = reopen_pending(directory, now)
    if pending is not None:
        sid = pending['id']
        working.append(Row(name=directory.display.get(sid), address=None, status='reopening', short_id=sid[:8] or 'unknown',
                           session_id=sid, note=None, is_you=False, changed=False,
                           folder=directory.root.name or str(directory.root), kind='reopening', open=0,
                           waiting_on=None))
    return working


def machine_counts(coordinator: Coordinator | None, directory: Directory, holder: Record | None, now: datetime,
                   working: int | None = None) -> tuple[int | None, int]:
    """j497: the machine record's numbers, one count for board, grant and advance: the day's at_once (None without a
    day) and the chats working: `_working` whole with an open day (`working` when the caller has it; grant passes it
    with the session just cleared, as the next board counts it), else the running sessions, coordinator and empty
    tabs apart."""
    day = coordinator.day if coordinator is not None else None
    if coordinator is not None and day is not None and day.open:
        held = working if working is not None else len(_working(coordinator, directory, holder, now))
        return day.at_once, held
    held = sum(1 for row in directory.running if row.record is not None and not row.empty
               and (holder is None or row.record.pid != holder.pid)) + len(directory.codex_tasks)  # j774 R7
    return (day.at_once if day is not None else None), held


def machine_over_line(env: Mapping[str, str], project: Path, at_once: int | None, held: int,
                      now: datetime) -> str | None:
    """Grant and advance: write the record; the machine line only when over (text only, never a refusal)."""
    seen = sessions_machine.refresh(env, project, at_once=at_once, held=held, now=now)
    return seen[1] if seen is not None and seen[0].over else None


def outside_places(coordinator: Coordinator | None, directory: Directory, now: datetime) -> dict[str, str | None]:
    """Each bound outside row's `_place` (Antigravity, Pi), by row id; none without a coordinator."""
    return {row.session_id: _place(coordinator, row, directory, now)
            for row in outside_stand_ins(directory)} if coordinator is not None else {}


def _place_name(coordinator: Coordinator, row: Row, directory: Directory, now: datetime) -> str:
    """A place holder's name and why it holds one: `guns: busy`, `ships: the user spoke at 15:20, holds to 15:30`
    (j191: `you spoke` read as the coordinator's own message; the hold lapses ACTIVE_MINUTES on)."""
    if row.kind == codex_places.CODEX_KIND:
        return codex_places.place_name(directory, row)
    name = row.name or row.short_id
    place = _place(coordinator, row, directory, now)
    spoken = _spoken(directory.files.get(row.session_id), now) if place == 'spoken' else None
    if spoken is not None:
        lapse = spoken + timedelta(minutes=ACTIVE_MINUTES)
        return (f'{name}: the user spoke at {spoken.astimezone().strftime("%H:%M")}, '
                f'holds to {lapse.astimezone().strftime("%H:%M")}')
    if place == 'busy' and row.record is not None and row.record.status != 'busy':
        return f'{name}: {"background run" if row.background else "agents running"}'
    reset = _limit_reset(directory, row) if place == 'limited' else None
    if reset is not None:  # j300 m2: a five-hour reset reads apart from a weekly one days off
        local = reset.astimezone()
        shape = '%H:%M' if local.date() == now.astimezone().date() else '%a %d %b %H:%M'
        return f'{name}: limited until {local.strftime(shape)}'
    return f'{name}: {place}'


def _grant_row(coordinator: Coordinator, grant: Grant, directory: Directory) -> Row | None:
    """The running session a grant belongs to, by conversation or (after a /clear) by process, else the bound
    outside row it was given to, or None."""
    return next((row for row in [*directory.running, *outside_stand_ins(directory)]
                 if grant_for(coordinator, row.session_id, row.record) == grant), None)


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
    _fenced(root, env)
    with _coordinating(root, env, state_of) as (caller, coordinator):
        return _grant_to(root, env, now, session, count, tasks, state_of, caller, coordinator)


def _grant_to(root: Path, env: Mapping[str, str], now: datetime, session: str | None, count: int, tasks: str | None,
              state_of: Callable[[int, int | None], State], caller: Caller, coordinator: Coordinator) -> int:
    if codex_places.is_chat(session):  # j774 R2: --count 0 frees a Codex chat's task place
        return codex_places.run_release(caller, coordinator, session or '', count, now)
    day = coordinator.day
    if day is None or not day.open:
        raise Refusal('No day is open: open one first (day open).')
    if count > 0 and day.paused_at(now):
        raise Refusal(f'{_pause_text(day, now)}: no grants until then, or the user lifts it (day resume).')
    spent_share = past_share(caller.root, now) if count > 0 else None  # review F3: the share holds grant as advance
    if spent_share is not None:
        raise Refusal(SHARE_SPENT.format(share=spent_share))
    directory = build_directory(root, env, now, state_of, caller=caller)
    try:
        who = resolve_session(directory, session or '', antigravity=True, follow_merged=True)
    except Refusal:
        closed = resolve_session(directory, session or '', include_closed=True, antigravity=True,
                                 follow_merged=True)  # none: refused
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
    refuse_testing(row, who.name)  # j791 T3: idle on its own job run: no new work until it ends
    park = park_of(coordinator, who.session_id, directory.files.get(who.session_id), now)
    if park is not None:
        raise Refusal(f"{who.name} is parked ({park.reason}): "
                      f"`park {session_word(who.name, who.session_id, directory)} --off` first, on the user's word.")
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
    if len([other for other in working if other.session_id != who.session_id]) >= places:  # j293: as advance
        names = ', '.join(_place_name(coordinator, other, directory, now) for other in working)
        raise Refusal(f'{len(working)} sessions hold places ({names}), and the day allows {places} at once'
                      + (f' ({why})' if why else '') + ': wait for one to finish with plan add (advance grants it '
                      'once a place frees), take back one that is cleared and idle (grant SESSION --count 0), '
                      + codex_places.release_hint(working) + 'or ask the user to raise it (day set --at-once N).')
    grants[who.session_id] = {'name': who.name, 'count': count, 'tasks': line, 'granted': _stamp(now),
                              'pid': record.pid if record is not None else None,
                              'procStart': str(record.proc_start) if record and record.proc_start is not None
                              else None}
    what = 'its next task' if count == 1 else f'its next {count} tasks'
    _save_coordinator(caller, {**coordinator.data, 'grants': grants, 'released': released},
                      f'clear {who.name} for {what}', now)
    pi_row = next((each for each in directory.pi_sessions if each.session_id == who.session_id), None)
    if pi_row is not None:  # Pi spec D4: its wake after the commit, the line by whether it wakes
        once_saved(lambda: wake_file.granted(env, now, pi_row, what, line))
    else:
        print(outside_grant_line(who.session_id, who.name, what, line)
              or f'{who.name} is cleared for {what}: {line}. Send it the handover now.')
    at_once, held = machine_counts(coordinator, directory, caller.own, now,  # the one just cleared holds one too
                                   len({row.session_id for row in working} | {who.session_id}))
    once_saved(lambda: _print_machine(env, caller.root, at_once, held, now))  # j497: never changes the grant
    import sessions_triage  # triage imports handover, which in turn imports this module
    once_saved(lambda: sessions_triage.grant_line(caller.root, directory, coordinator, who.session_id, who.name, now))
    once_saved(lambda: print_decision_count(caller.root, env, _grant_words(caller.root, line)))  # never changes the grant
    return 0


def _print_machine(env: Mapping[str, str], project: Path, at_once: int | None, held: int, now: datetime) -> None:
    if (line := machine_over_line(env, project, at_once, held, now)) is not None:
        print(line)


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


def _take_back(coordinator: Coordinator, directory: Directory, row: Row | Who, now: datetime,
               pending: bool = False) -> TakenBack:
    """A session's grant taken back (grant --count 0, park, plan drop). Its granted plan items go with it (j55 D3):
    done when their jobs are closed (advance's sync rule), else removed, so no advance grants them again once the
    hand release lapses; one naming none of the grant's jobs goes back to pending (a grant naming no job covers all).
    `pending` (external release, ledger M-T14-1): its pending items too, their jobs moving away. No write, no print."""
    running = next((other for other in [*directory.running, *outside_stand_ins(directory)]
                    if other.session_id == row.session_id), None)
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
    taken = [item for item in items if (item['state'] == 'granted' or (pending and item['state'] == 'pending')) and (
        item['sessionId'] in ids or (running is not None and _item_row(item, directory) is running))]
    changes: dict = {'grants': grants, 'released': released}
    if not taken:
        return TakenBack(changes, left, [], current, gone)
    jobs, _ = _jobs(directory.root, [number for item in taken for number in _plan_named(item['tasks'])])
    # j500 C3: a granted item none of whose jobs the grant taken back names (a later grant replaced its own) waits;
    # T2: a grant naming no job clears any (j199), so it covers every item (None: removal as j55 D3)
    under = (set(_plan_named(current.tasks)) or None) if current is not None and not pending else None
    plan, removed = [], []
    for item in items:
        named = _plan_named(item['tasks'])
        if not any(item is other for other in taken):
            plan.append(item)
        elif all(number not in jobs or jobs[number]['closed_at'] is not None for number in named):
            plan.append({**item, 'state': 'done'})
        elif under is not None and item['state'] == 'granted' and not under & set(named):
            plan.append({**item, 'state': 'pending'})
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
          + f'; no ready wake, nudge, place or grant until '
            f'`park {session_word(who.name, who.session_id, directory, files)} --off`'
          + (f' or {when_text(_stamp(moment), now)}' if moment is not None else '') + '.')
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
            f'{when_text(_stamp(park.since), now)}'
            + (f', until {when_text(_stamp(park.until), now)}' if park.until is not None else '')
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


# -- the day roll (j68 T7, spec D6) -------------------------------------------------------------------------------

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


def _no_roll(last: Day | None, now: datetime) -> str | None:
    """Why a roll does nothing now: no day to carry, or one already carries today's local date. None: due."""
    if last is None:
        return NO_FIRST_DAY
    opened = _parse_stamp(last.id)
    return NO_ROLL if opened is not None and _local_moment(opened).date() == _local_moment(now).date() else None


def _roll(caller: Caller, coordinator: Coordinator, now: datetime) -> tuple[str, int, list[str]] | str:
    """Today's auto day from the last one, in one write: (its id, grants carried, items dropped: none, the pending
    plan carries over). Else why not:
    a day (open or closed) already carries today's local date (a day closed today stays closed), or no day to carry
    (none ever opened, or its record unreadable: the first day's numbers are the user's, j364)."""
    last = coordinator.day
    why = _no_roll(last, now)
    if why is not None or last is None:
        return why or NO_FIRST_DAY
    # The record holds one day: today's replaces the last, closed or open (a close and an open, as one write).
    day = _new_day(None, now, 'open', at_once=last.at_once, total=last.total, unlimited=last.total is None,
                   auto=True, pace=last.pace)  # D6: always auto, even after a `day set --normal`
    until = _parse_stamp(last.paused_until)
    if until is not None and until > now:  # final review I3: a pause past the start hour (away till Monday) holds
        day = dataclasses.replace(day, paused_until=last.paused_until, pause_reason=last.pause_reason)
    data = {**coordinator.data, 'day': _day_data(day),
            'grants': _carried_grants(caller.root, coordinator.data.get('grants'))}
    pending = [item for item in plan_items(coordinator.data) if item['state'] == 'pending']
    if pending:  # unstarted items carry over in order, ids and planLast kept; only `day close` clears the plan
        data['plan'] = pending
    else:
        data.pop('plan', None)
    _save_coordinator(caller, data, 'roll the day', now)
    return day.id, len(data['grants']), []


def run_day_roll(root: Path, env: Mapping[str, str], now: datetime, as_json: bool = False,
                 state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`day roll` (j68 D6): the coordinator mod's every tick. In an autonomous project, at or after its start hour
    (local), with no day carrying today's local date: today's auto day opens with the last day's at once, total and
    pace (unlimited allowed), the last closed. Grants of sessions on a current job carry, the rest drop;
    unstarted plan items carry over. Else `no roll`, nothing changed. Text mode ends with day close's notebook prune hint; json stays one line."""
    if as_json:
        print(json.dumps(day_roll_json(root, env, now, state_of)))
        return 0
    project, rolled = _day_roll(root, env, now, state_of)
    if isinstance(rolled, str):
        print(rolled)
    else:
        print(f'rolled: {rolled[1]} dropped: {" ".join(rolled[2]) or "none"}')
        prune = notebook_line(project, at_close=True)
        if prune:
            print(prune)
    return 0


def _day_roll(root: Path, env: Mapping[str, str], now: datetime,
              state_of: Callable[[int, int | None], State]) -> tuple[Path, tuple[str, int, list[str]] | str]:
    project = find_caller(root, env, need_records=False).root
    rolled: tuple[str, int, list[str]] | str = NO_ROLL
    if read_mode(project) == AUTONOMOUS and f'{_local_moment(now):%H:%M}' >= read_day_start(project):
        held = project_coordinator(project)  # j508 D1/D7: checked when a roll writes; a quiet tick logs nothing
        if held is not None and _no_roll(held.day, now) is None:
            _fenced(root, env)
        with _coordinating(root, env, state_of) as (caller, coordinator):
            rolled = _roll(caller, coordinator, now)
    return project, rolled


def day_roll_json(root: Path, env: Mapping[str, str], now: datetime,
                  state_of: Callable[[int, int | None], State] = process_state) -> dict:
    """`day roll --json`'s answer, as data (tick's roll part too)."""
    rolled = _day_roll(root, env, now, state_of)[1]
    done = not isinstance(rolled, str)
    return {'rolled': done, 'day': rolled[0] if done else None, 'dropped': rolled[2] if done else []}

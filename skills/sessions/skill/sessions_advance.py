"""plan and advance: the day's plan, and the routine step a Done takes (spec docs/2026-10-23-routine-done-design.md).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import sessions_halt  # beside this script: the user's stop, pause or wrap-up (j765)
import sessions_notes  # beside this script: a closed session's unread notes, to the coordinator (j478)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (ACTIVE_MINUTES, HOLD_IDLE_MINUTES, process_state, Refusal, _stamp,
                           SHELF_PREFIX, State, UNKNOWN_ADDRESS, Who)
from sessions_files import load_session_files, once_saved, _reading, SessionFile, unlisted_labels
from sessions_ask_items import asks_holding, asks_on_user, stuck_holds
from sessions_coordination import (clearance, Coordinator, CoordinatorRecord, Day, _grant, Grant, grant_for,
                                   _pause_text, _plan_named as _named, plan_items, _queued_of, regranted,
                                   _save_coordinator)
from sessions_background import is_working, TESTING_IN_BACKGROUND
from sessions_directory import build_directory, Caller, Directory, _holder_name, _mine, Row, send_address
from sessions_outside_rows import OUTSIDE_KINDS, seen_minutes
from sessions_day import (_clearance_of, _coordinating, _grant_left, _grant_row, _ids_of, _item_row,
                          _jobs, machine_counts, machine_over_line, _no_longer_cleared, past_share, _releases,
                          _releases_kept, say_went_on_later, _spoken, _started_today, _take_back, _working)
from sessions_coordinator_gate import outside_pacer
from sessions_reopen import reopen_failed, reopen_pending
from sessions_pace import places_now
from sessions_place_full import note as note_place_full
from sessions_park import park_of
from sessions_mode import AUTONOMOUS, read_mode, SHARE_SPENT
from sessions_workload import NO_WORK, open_me, open_me_text, reopen_failed_text, session_work, Work

if TYPE_CHECKING:  # it sits above this part
    from sessions_plan_run import Outside

Machine = tuple[Path, 'int | None', int]  # j497: project, at_once, held: machine_over_line's numbers
NOT_RUNNING = 'not running'
ON_THE_USER = ('asks the user', 'stuck')  # _blocker's words for a wait only a person lifts (j191: the blocked need)


def _handles(numbers) -> str:
    return ', '.join('unavailable job' if number is None else f'j{number}' for number in numbers)


def _hand_releases(coordinator: CoordinatorRecord, now: datetime) -> dict[str, datetime]:
    """The hand releases (`grant SESSION --count 0`) that still hold: the last ACTIVE_MINUTES. An older stamp holds
    nothing; it stays until the next grant prunes it (j191: one take-back of every session kept all from ready 22 h)."""
    return {sid: at for sid, at in _releases(coordinator).items()  # review M2: a stamp ahead (another clock) holds none
            if timedelta(minutes=-1) <= now - at <= timedelta(minutes=ACTIVE_MINUTES)}


def _item_name(entry: Mapping, labels: Mapping[str, str]) -> str:
    """A plan item's session as people read it: a role's shelf by its label, not the row's bare name."""
    shelf = entry['sessionId'].startswith(SHELF_PREFIX)
    return (labels.get(entry['sessionId']) if shelf else None) or str(entry.get('name'))


def _place_text(entry: Mapping, why: str, labels: Mapping[str, str]) -> str:
    """Why an item takes no free place; one for a role nobody holds needs no more than that said."""
    name = _item_name(entry, labels)
    return name if why == NOT_RUNNING and name != str(entry.get('name')) else f'{name}: {why}'


def _holds(project: Path, job: int) -> list[int | None]:
    """The open jobs `job` waits on."""
    with _reading(project) as conn:
        edges = store.after_edges(conn, for_display=True) if conn is not None else []
    return [edge['after'] for edge in edges if edge['job'] == job and edge['after_closed_at'] is None]


def run_plan(root: Path, env: Mapping[str, str], now: datetime, action: str = 'list', session: str | None = None,
             count: int | None = None, tasks: str | None = None, item: str | None = None,
             before: str | None = None, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`plan`: the day's approved items in order (D1), coordinator only: list, add (at the end, or `before` an
    item: a reorder is one drop and one add, j573), drop (an item; a granted one takes its grant back, j55 D3)."""
    outside = outside_pacer(root, env, now, 'plan', f'plan {action}')
    state_of = outside.state_of if outside is not None else state_of
    with (contextlib.nullcontext((outside.caller, outside.record)) if outside is not None else
          _coordinating(root, env, state_of)) as (caller, coordinator):
        data, items = dict(coordinator.data), plan_items(coordinator.data)
        if action == 'list':
            labels = unlisted_labels(caller.root)
            for entry in items:
                print(f"{entry['id']} {entry['state']} {_item_name(entry, labels)} {entry.get('count')}: "
                      f"{entry['tasks']}")
            if not items:
                print('No plan: plan add SESSION --count N --tasks "j7, j9".')
            if outside is not None:
                from sessions_beat_ring import note_read  # call time: it sits above this part
                once_saved(lambda: note_read(caller.root, now, outside))
            return 0
        if action == 'drop':
            found = next((entry for entry in items if entry['id'] == item), None)
            if found is None:
                raise Refusal(f'No plan item is called {item}: `sessions.py plan` lists them.')
            lines = []
            if found['state'] == 'granted':
                directory = build_directory(root, env, now, state_of, caller=caller)
                row = _item_row(found, directory)
                if grant_for(coordinator, row.session_id if row else found['sessionId'],
                             row.record if row else None) is not None:  # j55 D3: its grant goes in the same call
                    who = row or Who(found.get('name') or found['sessionId'][:8], found['sessionId'])
                    taken = _take_back(coordinator, directory, who, now)
                    data.update(taken.changes)
                    lines = [_no_longer_cleared(found.get('name') or who.session_id[:8], row is not None),
                             *(line for removed, line in taken.removed if removed != item)]
            data['plan'] = [entry for entry in plan_items(data) if entry['id'] != item]
            _save_coordinator(caller, data, f'drop {item}', now)
            print('\n'.join([*lines, f"Dropped {item}: {found.get('name')} {found['tasks']}."]))
            if outside is not None:
                say_went_on_later(root, env, now, caller.root, 'plan drop')
            return 0
        import sessions_plan_run  # call time: it sits above this part
        return sessions_plan_run.run_add(root, env, now, caller, coordinator, state_of, session, count, tasks, before,
                                         outside.chat if outside is not None else None)


def _sig(kind: str, sessions: list[str], jobs: list[int]) -> str:
    """A Needs-you condition's key: the same condition, the same key (R4), so the mod wakes once per change."""
    return f'{kind}:{",".join(sorted(set(sessions)))}:{_handles(sorted(set(jobs)))}'.replace(' ', '')


def run_advance(root: Path, env: Mapping[str, str], now: datetime, as_json: bool = False,
                state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`advance` (D2): finished grants taken back, the plan synced, pending items granted in order while places and
    the total allow; what to send, and what needs the coordinator. One transaction; no write when nothing changes."""
    outside = outside_pacer(root, env, now, 'advance', 'advance')
    if outside is not None:
        import sessions_plan_run  # call time: it sits above this part
        return sessions_plan_run.run_advance_outside(root, env, now, outside)
    answer, lines, machine = _advance(root, env, now, state_of)
    over = machine_over_line(env, *machine, now) if machine is not None else None  # j497: after the store's write
    lines += [over] if over is not None else []  # text only: the JSON answer keeps its shape
    print(json.dumps(answer) if as_json else '\n'.join(lines) if lines else 'Nothing to advance.')
    return 0


def advance_json(root: Path, env: Mapping[str, str], now: datetime,
                 state_of: Callable[[int, int | None], State] = process_state) -> dict:
    """`advance --json`'s answer, as data (tick's advance part too); the machine record written after."""
    answer, _lines, machine = _advance(root, env, now, state_of)
    if machine is not None:
        machine_over_line(env, *machine, now)
    return answer


def _advance(root: Path, env: Mapping[str, str], now: datetime,
             state_of: Callable[[int, int | None], State]) -> tuple[dict, list[str], Machine | None]:
    """advance's work: its --json answer, its text lines, and the machine record's numbers (j497: written by the
    caller once the store's write is done; none while a halt stands)."""
    with _coordinating(root, env, state_of) as (caller, coordinator):
        return advance_plan(root, env, now, state_of, caller, coordinator)


def advance_plan(root: Path, env: Mapping[str, str], now: datetime, state_of: Callable[[int, int | None], State],
                 caller: Caller, coordinator: CoordinatorRecord, outside: Outside | None = None
                 ) -> tuple[dict, list[str], Machine | None]:
    """_advance's work in the write that is open. `outside`: the seat is held outside Claude, and nobody need be there."""
    halt = sessions_halt.current(caller.root)  # j765 D4: the user's halt holds every grant and send
    if halt is not None:
        return (*sessions_halt.advance_held(halt), None)
    directory = build_directory(root, env, now, state_of, caller=caller)
    data = dict(coordinator.data)
    grants = dict(data['grants']) if isinstance(data.get('grants'), dict) else {}
    items = plan_items(data)
    named_all = [n for entry in items for n in _named(entry['tasks'])] + [
        n for value in grants.values() if isinstance(value, dict) for n in _named(str(value.get('tasks', '')))]
    jobs, held = _jobs(caller.root, named_all)
    stamp, changed = _stamp(now), False
    released: list[dict] = []
    sends: list[dict] = []
    needs: list[dict] = []
    ending: set[str] = set()  # released this run: its Done turn is ending, so busy holds no place

    def closed(number: int) -> bool:
        return number not in jobs or jobs[number]['closed_at'] is not None

    def address_of(row: Row | None) -> str | None:
        """As `reach` prints it: the mod matches a Done's from-name against it."""
        if row is None:
            return None
        return send_address(row, directory.sharing(row))

    # 1. Finished: every named job closed, one at least done or merged (R2): its own session's -> released;
    # another session's among them -> lapses (j78: one held a place 11 h). All dropped stands: its own raise the
    # dropped need each run until the coordinator acts (the mod tells a need only when it can deliver it).
    lapsed: list[dict] = []  # in --json only when some lapsed (the shape the mod reads stays)
    for key, value in list(grants.items()):
        grant = _grant(key, value)
        if grant is None:
            continue
        row = _grant_row(coordinator, grant, directory)
        ids = _ids_of(directory, row.session_id if row is not None else key)
        named = _named(grant.tasks)
        if not named or any(n not in jobs or not closed(n) for n in named):
            continue  # names no job, an unknown one or an open one: it stands
        mine = all(jobs[n]['owner_id'] in ids for n in named)
        if all(jobs[n]['closed_how'] == 'dropped' for n in named):
            if outside is not None:  # nobody acts on the need: its place would be held for ever
                del grants[key]
                changed = True
                ending.add(row.session_id if row is not None else key)
            elif mine:
                needs.append({'sig': _sig('dropped', [row.session_id if row else key], named),
                              'text': f"{grant.name}'s {_handles(named)} {'was' if len(named) == 1 else 'were'} "
                                      'dropped, nothing done.'})
            continue
        if not mine:
            del grants[key]
            changed = True
            lapsed.append({'sessionId': row.session_id if row is not None else key, 'name': grant.name})
            continue
        del grants[key]
        sid = row.session_id if row is not None else key
        changed = True  # no `released` stamp: only a hand release keeps a session from its next item (R3)
        ending.add(sid)
        released.append({'sessionId': sid, 'name': grant.name, 'address': address_of(row),
                         'text': f'Released {grant.name}: {_handles(named)} done.'})
    current = regranted(coordinator, {**data, 'grants': grants})

    # 2. Plan sync: an item taken back by hand or finished follows its jobs.
    for entry in items:
        row = _item_row(entry, directory)
        grant = grant_for(current, row.session_id if row else entry['sessionId'], row.record if row else None)
        # An unavailable row (including a partial outside clearance) is no evidence of completion.
        done = all(n in jobs and closed(n) for n in _named(entry['tasks']))
        state = entry['state']
        if state == 'granted' and grant is None:
            state = 'done' if done else 'pending'
        elif state == 'pending' and done:
            state = 'done'
        if state != entry['state']:
            entry['state'], changed = state, True

    # 3. Fill: pending items in order, while the day is open, not paused, and places and the total allow.
    day = current.day
    filling = day is not None and day.open and not day.paused_at(now)
    if outside is not None and filling and outside.sign(items, grants, current, directory):
        current, changed = regranted(current, {**data, 'grants': grants}), True
    files = load_session_files(caller.root)
    blockers: list[tuple[dict, str]] = []
    hand = _hand_releases(coordinator, now)

    def working(over: CoordinatorRecord) -> list[Row]:
        holding = []
        for row in _working(over, directory, caller.own, now):
            file = directory.files.get(row.session_id)
            if (row.session_id in ending and not _clearance_of(over, row, file)[1] and _spoken(file, now) is None
                    and not directory.agents(row) and not row.background):
                continue  # busy only with its ending Done turn (its agents or background run still hold it)
            holding.append(row)
        return holding

    places = places_now(day, current, caller.root, now, env)[0] if filling and day is not None else 0
    coordinator_name = _holder_name(root, coordinator, caller.records) if isinstance(coordinator, Coordinator) else ''
    per_job = read_mode(caller.root) == AUTONOMOUS  # j68 T5: a line tied to a job holds only that job's items
    spent_share = past_share(caller.root, now) if filling else None  # j68 T9 (D10): its week's share used
    if spent_share is not None:
        needs.append({'sig': f'share:{spent_share}', 'text': SHARE_SPENT.format(share=spent_share)})
    works = session_work(caller.root, directory, current, now, files) if filling else {}
    failed = reopen_failed(caller.root, now) if filling else set()
    # j433: a granted item whose session closed (a restart) holds a place for the items after it, so an open idle
    # session never jumps ahead of it; the mod reopens it first (planNotRunning).
    # A coordinator outside Claude: only while a VS Code window is there to open it.
    waiting = _waiting(items, directory, files, works, failed, now) if filling and (
        outside is None or outside.keeps_places(now)) else set()
    if outside is not None:  # what the plan would refuse, no window opens
        waiting = {entry['id'] for entry in items if entry['id'] in waiting
                   and outside.why_not(entry, None, [], current, directory, jobs) is None}
    ahead = 0
    for entry in items if filling else []:
        if entry['id'] in waiting:
            ahead += 1
        if entry['state'] != 'pending':
            continue
        row = _item_row(entry, directory)
        open_jobs = [n for n in _named(entry['tasks']) if not closed(n)]
        if not open_jobs:  # hidden jobs must never turn into an unnamed grant
            blockers.append((entry, 'job unavailable'))
            continue
        blocker = (outside.why_not(entry, row, open_jobs, current, directory, jobs) if outside is not None else None
                   ) or _blocker(entry, row, current, directory, closed, held, hand, caller.root, per_job, now,
                                 lambda: working(current), places - ahead)
        if blocker is not None or row is None or row.record is None:
            blockers.append((entry, blocker or NOT_RUNNING))
            continue
        if spent_share is not None:
            blockers.append((entry, 'past the share'))
            continue
        count = int(entry.get('count') or 1)
        if day is not None and day.total is not None:
            started = _started_today(day, files.values())
            elsewhere = sum(_grant_left(current, other, directory) for other in current.grants)
            if started + elsewhere + count > day.total:
                needs.append({'sig': _sig('refused', [row.session_id], open_jobs), 'text': (
                    f"{entry['id']} {entry.get('name')}: That would pass today's total of {day.total}: {started} "
                    f'started, {elsewhere} cleared for other sessions, and {count} more. Grant fewer, or ask the '
                    'user.')})
                blockers.append((entry, 'past the total'))
                continue
        name = row.name or row.short_id
        gone = [g.session_id for g in current.grants if g.name == name and _grant_row(current, g, directory) is None]
        spent = grant_for(current, row.session_id, row.record)  # j500 C2: a used-up grant the new one replaces
        for key in gone + ([spent.session_id] if spent is not None else []):
            grants.pop(key, None)
        if spent is not None:
            _settle_spent(items, entry, spent, row, directory)
        line = _handles(open_jobs)
        handles = ' '.join(f'j{number}' for number in open_jobs)
        grants[row.session_id] = {'name': name, 'count': count, 'tasks': line, 'granted': stamp,
                                  'pid': row.record.pid, 'procStart': str(row.record.proc_start)
                                  if row.record.proc_start is not None else None,
                                  **({'giver': outside.chat} if outside is not None else {})}
        data['released'] = _releases_kept(current, now, row.session_id)
        entry['state'], changed = 'granted', True
        if outside is not None:
            outside.given(entry, row, count, line, files.get(row.session_id))
        current = regranted(current, {**data, 'grants': grants})
        sends.append({'sessionId': row.session_id, 'name': name, 'address': address_of(row),
                      'text': f'Cleared from {coordinator_name} ({caller.session_id}): {line}; texts: '
                              f"sessions.py backlog show {handles}"})

    # 4. Needs you: a place free that no pending item can take, while a running session is ready. None ready
    # (j191): an item waiting on the user (an ask, a stuck line) raises `blocked:`, as only a person lifts it; the
    # mod wakes it once per sig. Other blockers lapse alone (a hand release, the user's prompt), have their own need
    # (not running: open me) or are the user's (parked).
    full = False
    if filling and day is not None:
        holding = working(current)
        room = _room(day, current, directory, files, spent_share)
        untouched = _untouched(held, works)
        ready = [row for row in directory.running if _ready(row, current, directory, untouched, ending, caller,
                                                                 now, per_job)]
        free = places - len(holding) - len(waiting)
        full = places > 0 and free <= 0 and any(why == 'no place free' for _, why in blockers)  # j791 T1
        on_user = [(entry, why) for entry, why in blockers if why in ON_THE_USER]
        shown = blockers if ready else on_user
        if free > 0 and room and (ready or on_user):
            text = (f'{free} place{"s" if free > 1 else ""} free'
                    + ('; ready: ' + ', '.join(row.name or row.short_id for row in ready) if ready
                       else ', no session ready')
                    + ''.join(f"; {entry['id']} {_place_text(entry, why, directory.display)}"
                              for entry, why in shown))
            needs.append({'sig': _sig('free' if ready else 'blocked',
                                      [row.session_id for row in ready] if ready
                                      else [entry['sessionId'] for entry, _ in on_user],
                                      [n for entry, _ in shown for n in _named(entry['tasks'])]),
                          'text': text})
    note_place_full(caller.root, filling, full, places, now)  # j791 T1: every run, the read verbs never

    # 5. Needs you (j161 R9): a closed session with ready work, not the coordinator: open it. Raised whether or not
    # another session is ready (spec [M2]); its own key per session and ready jobs.
    # j161 Part 2: the mod's second reopen today did not start -> `opened NAME, it did not start` in its place.
    if filling and spent_share is None:
        for entry in (*directory.dormant, *directory.old):
            work = works.get(entry.session_id, NO_WORK)
            if not entry.coordinator and entry.session_id not in directory.aliases and open_me(
                    work, entry.transcript_gone):
                name = entry.name or entry.short_id
                needs.append({'sig': _sig('reopen-failed', [entry.session_id], list(work.jobs)),
                              'text': reopen_failed_text(name)} if entry.session_id in failed else
                             {'sig': _sig('closed', [entry.session_id], list(work.jobs)),
                              'text': open_me_text(name, work)})
    # 6. Needs you (j478 P1): a closed session's note unread over NOTES_CLOSED_DAYS: the coordinator reads it.
    needs += sessions_notes.closed_note_needs(caller.root, directory, files, now)
    # 7. Messages from other chats wait for this coordinator (S2, j684): one wake per newest id.
    if outside is None:  # the ring tells the others
        needs += sessions_notes.message_needs(caller, _mine(caller, files)[0])
    else:
        outside.blocked = {entry['id']: why for entry, why in blockers}
        outside.chats = {entry['id']: row.session_id for entry, _ in blockers if (row := _item_row(entry, directory)) is not None}
    paused = day is not None and day.open and day.paused_at(now)

    if changed:
        data.pop('advanced', None)  # written by the first j549 build, never read
        _save_coordinator(caller, {**data, 'grants': grants, 'plan': items}, 'advance the plan', now)
    cleared = []
    for grant in current.grants:
        row = _grant_row(current, grant, directory)
        cleared.append({'sessionId': row.session_id if row is not None else grant.session_id, 'name': grant.name,
                        'address': address_of(row), 'left': _grant_left(current, grant, directory),
                        'open': [f'j{n}' for n in _named(grant.tasks) if n in jobs and not closed(n)]})
    answer = {'released': [{key: r[key] for key in ('sessionId', 'name', 'address')} for r in released],
              'sends': sends, 'needs': needs, 'cleared': cleared, **({'lapsed': lapsed} if lapsed else {})}
    lines = [r['text'] for r in released]
    lines += [f"Send {s['name']} ({s['address'] or UNKNOWN_ADDRESS.strip('()')}): {s['text']}" for s in sends]
    lines += [f"Needs you: {n['text']}" for n in needs]
    lines += [f"grant lapsed: {g['name']}: its jobs are closed" for g in lapsed]
    if paused and day is not None:
        lines.append(f'{_pause_text(day, now)}: advance grants nothing until then; day resume lifts it.')
    # j497: the places held after this run, counted as board and grant count them (_working whole)
    return answer, lines, (caller.root, *machine_counts(current, directory, caller.own, now))


def plan_not_running(items: list[dict], directory: Directory, files: Mapping[str, SessionFile],
                     works: Mapping[str, Work], *, include_held: bool = False) -> list[dict]:
    """Pending or granted plan items whose session is not running and one of whose named jobs is ready in that session
    (its `Work.jobs`: an item naming only held, blocked or closed jobs would reopen a tab advance cannot use, final
    review M-b), in plan order: `{item, id}` (j161 R11: the mod's reopen target is the first openMe one; j433: a
    granted one closed by a restart comes first in its turn). id: the closed session's current id when the item names
    one it had before a /clear (closedBars are keyed by it). With include_held the board also gets skipped items
    and the pending items that could reopen solely to show a question. Neither reserves a granted place."""
    found = [entry for entry in items
             if entry['state'] in ('pending', 'granted') and _item_row(entry, directory) is None]
    if not found:
        return []
    closed = [entry.session_id for entry in (*directory.dormant, *directory.old)]

    def current(sid: str) -> str:
        if sid in closed:
            return sid
        return next((now_id for now_id in closed
                     if sid in getattr(files.get(now_id), 'former_ids', ())), sid)

    result = []
    for entry in found:
        sid = current(entry['sessionId'])
        work = works.get(sid, NO_WORK)
        named = set(_named(entry['tasks']))
        item = {'item': entry['id'], 'id': sid}
        if named.intersection(work.jobs):
            result.append(item)
        elif include_held:
            question = entry['state'] == 'pending' and named and named.issubset(work.user_wait_jobs)
            result.append({**item, 'hold': 'parked' if work.parked else 'user' if question else 'held'})
    return result


def _waiting(items: list[dict], directory: Directory, files: Mapping[str, SessionFile], works: Mapping[str, Work],
             failed: set[str], now: datetime) -> set[str]:
    """j433: granted plan items whose session closed (a restart) and that the mod would reopen: openMe, not the
    coordinator, not failed today, no running session carrying its name (reopened under a new, unlinked id: as
    reopen_pending and decide.ts read it). Each holds a place in plan order. The session the current reopen ask names
    is left out: its stand-in in `_working` counts it already; an ask read mid-write (id '') stands for the first."""
    asked = reopen_pending(directory, now)
    closed = {entry.session_id: entry for entry in (*directory.dormant, *directory.old)}
    granted = {entry['id'] for entry in items if entry['state'] == 'granted'}
    running = {row.name for row in directory.running if row.name}
    waiting = [found['item'] for found in plan_not_running(items, directory, files, works)
               if found['item'] in granted and (entry := closed.get(found['id'])) is not None and not entry.coordinator
               and open_me(works.get(entry.session_id, NO_WORK), entry.transcript_gone)
               and entry.session_id not in failed and directory.display.get(entry.session_id) not in running
               and (asked is None or asked['id'] != entry.session_id)]
    return set(waiting[1:] if asked is not None and asked['id'] == '' else waiting)


def _settle_spent(items: list[dict], entry: dict, spent: Grant, row: Row, directory: Directory) -> None:
    """j500 T1: a spent grant replaced in step 3: the session's other granted items leave `granted`, so it holds one
    (a closed session reserves one place per granted item, `_waiting`). Done (never sent again) only when the spent
    grant named jobs and every one is the item's: its clearance went to the item. A no-job grant (clears any job, j199)
    or one naming other jobs too may have gone elsewhere: pending, re-offered (j589)."""
    covered = set(_named(spent.tasks))
    ids = _ids_of(directory, row.session_id)
    for item in items:
        if item is entry or item['state'] != 'granted':
            continue
        if item['sessionId'] in ids or _item_row(item, directory) is row:
            item['state'] = 'done' if covered and covered <= set(_named(item['tasks'])) else 'pending'


def _blocker(entry: dict, row: Row | None, coordinator: CoordinatorRecord, directory: Directory,
             closed: Callable[[int], bool], held: set[int], hand: Mapping[str, datetime], root: Path, per_job: bool,
             now: datetime, holding: Callable[[], list[Row]], places: int) -> str | None:
    """Step 3: why a pending plan item cannot be granted now, or None. 'no place free' = only the places stop it
    (`place_holders` reads that). `holding`: the sessions holding a place, asked only when nothing else blocks."""
    if row is None or row.record is None:
        return NOT_RUNNING
    if row.background_tests:  # j791 T3: idle on its own job run: its place is free, no new work until it ends
        return TESTING_IN_BACKGROUND
    file = directory.files.get(row.session_id)
    open_jobs = [n for n in _named(entry['tasks']) if not closed(n)]
    status = file.status if file is not None else None
    entry_jobs = set(_named(entry['tasks']))
    asks = asks_holding(file.asks if file is not None else (), entry_jobs, per_job)
    stuck = status is not None and file is not None and stuck_holds(status, file.asks) and (  # j142: answered: none
        not per_job or status.stuck_job is None or status.stuck_job in entry_jobs)
    waiting_on = [after for n in open_jobs if n in held for after in _holds(root, n) if after not in open_jobs]
    blocker = ('parked' if park_of(coordinator, row.session_id, file, now) is not None else
               'holds a grant' if clearance(grant_for(coordinator, row.session_id, row.record),
                                            file.starts if file is not None else ()) > 0 else  # j500 C2: used up = none
               'stuck' if stuck else
               'waits on another session' if file is not None and file.waiting is not None else
               'asks the user' if asks or row.record.waiting_for else
               'released by hand' if row.session_id in hand else
               'the user is talking to it' if _spoken(file, now) is not None else
               f'held by {_handles(waiting_on)}' if waiting_on else None)
    if blocker is None:  # j293: a place it holds already is no exemption while the others fill every place
        if len([other for other in holding() if other.session_id != row.session_id]) >= places:
            blocker = 'no place free'
    return blocker


def _room(day: Day, coordinator: CoordinatorRecord, directory: Directory, files: Mapping[str, SessionFile],
          spent_share: int | None, freed: int = 0) -> bool:
    """Step 4: the day lets one more task start: the week's share not spent, under the total with every grant's
    clearance left counted (`freed` of it taken back first)."""
    return spent_share is None and (day.total is None or (_started_today(day, files.values()) + sum(
        _grant_left(coordinator, other, directory) for other in coordinator.grants) - freed) < day.total)


def _untouched(held: set[int], works: Mapping[str, Work]) -> set[int]:
    """Jobs that make no session ready: `held` (an after edge) and those tagged to triage (j478 B: the owner reviews
    them first). Need 4, the board's `not offered` and `holding a place` read the same set."""
    return held | {number for work in works.values() for number in work.tagged}


def _ready(row: Row, coordinator: CoordinatorRecord, directory: Directory, held: set[int], ending: set[str], caller,
           now: datetime, per_job: bool = False) -> bool:
    """decide.ts's `ready`, simply: `not_ready` finds no reason. `caller`: the coordinator, which takes no work."""
    return not_ready(row, coordinator, directory, held, ending, caller.own.pid if caller.own is not None else None,
                     now, per_job) is None


def not_ready(row: Row, coordinator: CoordinatorRecord, directory: Directory, held: set[int], ending: set[str],
              own_pid: int | None, now: datetime, per_job: bool = False) -> str | None:
    """Why advance would not offer a running session work now, or None: it would (one definition, j191: the board
    shows it beside `N ready`). In order: not one to offer (not running, an empty tab, no file, the coordinator or
    `own_pid`), `parked`, `cleared` (clearance left), `busy` (its ending Done turn apart), `no next line` (no next job
    of its own nor queued work, held ones apart; not_offered: `only to triage` when all are tagged), `stuck`, `asks
    the user`, `waiting (<prompt>)`, `released by hand at HH:MM` (within ACTIVE_MINUTES), `waits on <session>`. `per_job` (autonomous, j68 T5): an ask or stuck
    line tied to a job holds only that job, so the session is ready for its others."""
    record, file = row.record, directory.files.get(row.session_id)
    if record is None:
        return 'not running'
    if row.empty:
        return 'an empty tab'
    if file is None:
        return 'no session file'
    if row.coordinator or record.pid == own_pid:
        return 'the coordinator'
    if park_of(coordinator, row.session_id, file, now) is not None:
        return 'parked'
    status = file.status
    stuck = stuck_holds(status, file.asks)  # j142: an answered ask's question holds nothing
    stuck_job = status.stuck_job if stuck and status is not None else None
    on_user = asks_on_user(file.asks)  # j142: an answered ask waits on this session, holds nothing
    tied = ({item.blocks for item in on_user if not item.turn and item.blocks is not None}
            | ({stuck_job} if stuck_job is not None else set())) if per_job else set()
    own_next = (any(n not in held and n not in tied for n in file.next_jobs) if file.next_jobs
                else bool(status is not None and status.next))
    queued = any(item.id not in held and item.id not in tied
                 for item in _queued_of(coordinator, row.session_id, file))
    released = _hand_releases(coordinator, now).get(row.session_id)
    return ('cleared' if _clearance_of(coordinator, row, file)[1] else  # review M1: what the row shows, first
            'busy' if is_working(row) and row.session_id not in ending else
            'no next line' if not (own_next or queued) else
            'stuck' if stuck and (stuck_job is None or not per_job) else
            'asks the user' if any(item.turn or item.blocks is None or not per_job for item in on_user) else
            (f'waiting ({record.waiting_for})' if record.waiting_for else 'waiting') if record.status == 'waiting' else
            f'released by hand at {released.astimezone().strftime("%H:%M")}' if released is not None else
            f'waits on {file.waiting.on_name}' if file.waiting is not None else None)


def not_offered(coordinator: CoordinatorRecord, directory: Directory, holder_pid: int | None, project: Path,
                now: datetime, works: Mapping[str, Work]) -> dict[str, str]:
    """The board's `not offered:` (j191): each running session's `not_ready` reason, held jobs (`works`: tagged ones
    too) and the mode read as advance reads them; the coordinator's process (`holder_pid`) takes no work. Sessions
    it would offer: absent."""
    held = _untouched(_jobs(project, ())[1], works)
    per_job = read_mode(project) == AUTONOMOUS
    reasons = {row.session_id: not_ready(row, coordinator, directory, held, set(), holder_pid, now, per_job)
               for row in directory.running}
    return {sid: _only_tagged(why, works.get(sid)) for sid, why in reasons.items() if why is not None}


def _only_tagged(why: str, work: Work | None) -> str:
    """`only to triage` for a session whose only open work is tagged (ledger M-T11-1): never the empty queue's line."""
    return 'only to triage' if why == 'no next line' and work is not None and work.to_triage and not work.work \
        else why


def place_holders(coordinator: CoordinatorRecord, directory: Directory, holder, caller, now: datetime,
                  env: Mapping[str, str] | None = None, files: Mapping[str, SessionFile] | None = None,
                  works: Mapping[str, Work] | None = None) -> dict[str, int]:
    """Cleared sessions idle HOLD_IDLE_MINUTES+ with no wait, ask or stuck line, holding a place while another session
    waits for one (every place held, another `_ready`, as step 4 reads it): session id -> idle minutes. An open day,
    not paused, only. `holder`: the coordinator's record, which holds no place. An outside row (B3a-M4, Pi D7): idle
    or quiet, its minutes since its hook last saw it. `files`, `works`: the board's, when it has them (j433: the
    places granted closed sessions keep count as held, `_waiting`)."""
    day = coordinator.day
    if day is None or not day.open or day.paused_at(now):
        return {}
    holding = _working(coordinator, directory, holder, now)
    places = places_now(day, coordinator, caller.root, now, env)[0]
    plan = plan_items(coordinator.data)
    files = load_session_files(caller.root) if files is None else files
    works = session_work(caller.root, directory, coordinator, now, files) if works is None else works
    waiting = _waiting(plan, directory, files, works, reopen_failed(caller.root, now), now)
    if len(holding) + len(waiting) < places:
        return {}
    items = [entry for entry in plan if entry['state'] == 'pending']
    jobs, held = _jobs(caller.root, [n for entry in items for n in _named(entry['tasks'])])
    per_job = read_mode(caller.root) == AUTONOMOUS
    hand = _hand_releases(coordinator, now)

    def closed(number: int) -> bool:
        return number not in jobs or jobs[number]['closed_at'] is not None

    # step 2's sync marks an item with every named job closed (or none named) done: never granted, so no wait for it.
    # Each with the places its plan position leaves (step 3: a waiting item keeps one for the items after it).
    pending: list[tuple[dict, int]] = []
    ahead = 0
    for entry in plan:
        if entry['id'] in waiting:
            ahead += 1
        elif entry['state'] == 'pending' and not all(closed(n) for n in _named(entry['tasks'])):
            pending.append((entry, places - ahead))

    own_pid = holder.pid if holder is not None else None  # review M4: the coordinator takes no work, the reader may
    untouched = _untouched(held, works)  # `held` alone below: a plan item's jobs are never tagged
    ready = any(not_ready(row, coordinator, directory, untouched, set(), own_pid, now, per_job) is None
                for row in directory.running)
    if not ready and not any(_blocker(entry, _item_row(entry, directory), coordinator, directory, closed, held, hand,
                                      caller.root, per_job, now, lambda: holding, left) == 'no place free'
                             for entry, left in pending):
        return {}
    spent_share = past_share(caller.root, now)
    out = {}
    chats = {chat.session_id: chat for chat in [*directory.antigravity, *directory.pi_sessions]}
    for row in holding:
        record, file = row.record, directory.files.get(row.session_id)
        if row.kind in OUTSIDE_KINDS:
            idle = seen_minutes(chats[row.session_id], now) if row.status != 'busy' else None
            if idle is None or not _clearance_of(coordinator, row, file)[1]:
                continue
        elif record is None or record.status != 'idle' or record.status_updated_at is None or row.status.endswith(
                ', unverified') or not _clearance_of(coordinator, row, file)[1] or park_of(
                coordinator, row.session_id, file, now) is not None or directory.agents(row) or row.background:
            continue  # j395, j291: idle main loop, agents or a background run at work: the place is in use
        else:
            idle = int((now - record.status_updated_at).total_seconds() // 60)
        grant = grant_for(coordinator, row.session_id, record)
        if not _room(day, coordinator, directory, files, spent_share,
                     _grant_left(coordinator, grant, directory) if grant is not None else 0):
            continue  # its place freed, the day's total or week's share still starts nothing
        if file is not None and (file.waiting is not None or file.asks or (file.status is not None
                                                                            and bool(file.status.stuck))):
            continue  # its wait, ask or stuck line explains the idle, and says so elsewhere
        if idle >= HOLD_IDLE_MINUTES:
            out[row.session_id] = idle
    return out

"""The coordinator's commands: budget, usage, usage fable, agents, requests, account.
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import dataclasses
import json
import math
import secrets
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, timezone
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_usage_probe as usage_probe  # beside this script: the Fable weekly window, read headless (j74)
from sessions_accounts import (
    account_key, account_label, accounts_path, Account, anchor_of, apply_request, _checked, _day_time, in_use,
    load as load_accounts, load_for_write, plan_key, record_fable, record_reading, Registry, RegistryUnreadable,
    _resets)
from sessions_base import (
    AT_ONCE_MAX, _parse_moment, process_state, Refusal, REQUEST_MAX_AGE, REQUEST_SKEW, _stamp, State,
    WEEK_DAYS)
from sessions_files import _unlink_once_saved, write_atomic, _writing
from sessions_coordination import (
    AccountDay, Budget, _budget, _budget_data, CoordinatorRecord, Day, _day_data, holder_record, project_coordinator, _same_window,
    _save_coordinator, _spent_text, _window_ended)
from sessions_seat import project_seat, seat_name
from sessions_directory import _session_caller, Caller
from sessions_level import account_level_lines, can_keep, keep_level, NOTHING_TO_KEEP
from sessions_links import read_own
from sessions_own_folder import own_folder, STAMPED_NAME
from sessions_other_usage import account_lines, apply_tool_body, tool_body  # j707: Codex, Antigravity; indication only
from sessions_day import _coordinating, _day_text, _local_date, _new_day, _owner, _week_days, WEEK_USED, weighted_used

PI_CAP_REFUSED = ('refused: the side bar no longer applies a cap; reload the window (Set cap types the command for you) '
                  'or run sessions.py pi models budget <provider> --monthly-usd <usd>')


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
        print(json.dumps(keep_reading(caller, coordinator, registry, now, percent, resets_at, at, moment)))
    return 0


def keep_reading(caller: Caller, coordinator: CoordinatorRecord, registry: Registry, now: datetime, percent: float,
                 resets_at: str | None, at: str, moment: datetime) -> dict[str, object]:
    """One reading into the ledger, in the write that is open, its caller judged; what run_budget prints."""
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
    return {'used': used, 'budget': ledger.share, 'weekDays': ledger.week_days,
            'date': ledger.date or None, 'paused': paused,
            'pausedUntil': day.paused_until if paused else None, 'spent': spent, 'justSpent': just_spent}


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


def _newer(stamp: str, other: str) -> bool:
    """The stamp is a moment later than `other`, or `other` is none."""
    moment, before = _parse_moment(stamp), _parse_moment(other)
    return moment is not None and (before is None or moment > before)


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
    """The newest Claude Code's `get_usage` reply, asked in Sinter's own folder beside the accounts registry."""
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
    """An account request (D3), alone in its file; the registry says what it did."""
    if body.keys() - {'at', 'account'}:
        return False, 'refused: an account request changes nothing else'
    return _on_registry(lambda: apply_request(accounts, body['account'], now))


def _apply_level_keep(body: dict, env: Mapping[str, str]) -> tuple[bool, str | None]:
    """The board's `keep <level>`, alone in its file and `true` only: the values it keeps are never the file's."""
    if body.keys() - {'at', 'levelKeep'} or body['levelKeep'] is not True:
        return False, 'refused: a levelKeep request is true and changes nothing else'
    return _on_registry(lambda: keep_level(env))


def _on_registry(apply: Callable[[], tuple[bool, str]]) -> tuple[bool, str | None]:
    """A registry that stays locked: no reply (None), so the file waits for the next run; one that cannot be written is
    a refusal, not a crash."""
    try:
        applied, said = apply()
    except RegistryUnreadable as error:  # C-F5: said, not retried for ever against a file only the user can fix
        return False, f'refused: {error}'
    except Refusal:
        return False, None
    except OSError:
        return False, 'refused: the accounts registry cannot be written'
    return applied, said if applied else f'refused: {said}'


def _apply_kind_request(body: dict) -> tuple[bool, str]:
    """A request named by its `kind`. `pi-cap` (j417) no longer applies (j438): the file is model-writable, so Set cap
    types `pi models budget` into a terminal, unrun. The reply names no value from the file."""
    kind = body['kind']
    if kind == 'pi-cap':
        return False, PI_CAP_REFUSED
    return False, f'refused: unknown kind {store.sanitize(str(kind))}'


def _apply_request(body: dict, moment: datetime, now: datetime, day: Day | None, ledger: Budget,
                   accounts: Path, env: Mapping[str, str]) -> tuple[bool, str | None, Day | None, Budget]:
    """One side-bar request, against the day and ledger as the requests before it left them: whether it applied,
    what it said (None: not yet, try again next run), and the day and ledger after it. Values are absolute (the page
    sends the new limit, not +1), so one applied twice changes nothing more."""
    if now - moment > REQUEST_MAX_AGE:
        return False, 'expired', day, ledger
    if moment - now > REQUEST_SKEW:
        return False, 'refused: its time is in the future', day, ledger
    if 'account' in body:
        return (*_apply_account_request(body, now, accounts), day, ledger)
    if 'levelKeep' in body:
        return (*_apply_level_keep(body, env), day, ledger)
    if 'tool' in body:  # j707: tools.json, never the accounts registry
        return (*apply_tool_body(body, env), day, ledger)
    if 'kind' in body:
        return (*_apply_kind_request(body), day, ledger)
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


def waiting_requests(project: Path) -> list[Path]:
    """The side bar's request files, oldest first. A file under another name is not the side bar's: left alone."""
    folder = own_folder(project, 'dashboard', 'requests')
    found = sorted(folder.glob('*.json')) if folder.is_dir() else []  # a .json.tmp is still being written
    return [path for path in found if STAMPED_NAME.fullmatch(path.name)]


@dataclasses.dataclass(frozen=True)
class Answered:
    """A request file that got its reply, and what an applied one changed: the values before and after."""
    path: Path
    reply: dict
    body: dict | None = None
    before: dict[str, object] | None = None
    after: dict[str, object] | None = None


def answer_requests(caller: Caller, record: CoordinatorRecord, env: Mapping[str, str], now: datetime, paths: Iterable[Path],
                    values_of: Callable[[dict, Day | None, Budget], dict[str, object]] | None = None,
                    waits_once: bool = False) -> list[Answered]:
    """`requests` without the question who asks: each file applied, the record saved. The caller deletes the files once that is
    committed. `values_of`: what a request is about to change, for a log. `waits_once`: after one registry that stays locked, the
    other files for a registry are left for the next run, as each wait stands inside the store's write."""
    day, ledger, answered = record.day, _budget(record.data.get('budget')), list[Answered]()
    accounts = accounts_path(env)
    of_registry, is_locked = {'account', 'levelKeep', 'tool'}, False
    changed = False  # the day or budget: an account request leaves the coordinator's record alone
    for path in paths:
        try:
            body = json.loads(read_own(path).decode('utf-8'))
            at = body.get('at') if isinstance(body, dict) else None
            moment = (datetime.fromtimestamp(at / 1000, timezone.utc) if isinstance(at, (int, float))
                      and not isinstance(at, bool) and math.isfinite(at) else None)
        except (OSError, ValueError, OverflowError, RecursionError):
            moment = None
        if moment is None:
            answered.append(Answered(path, {'id': path.stem, 'ok': False, 'said': 'unreadable'}))
            continue
        if is_locked and waits_once and of_registry & body.keys():
            continue
        before = values_of(body, day, ledger) if values_of is not None else None
        try:
            ok, said, day, ledger = _apply_request(body, moment, now, day, ledger, accounts, env)
        except OverflowError:  # a JSON integer past any float (review I2): refused, never a file that blocks the rest
            ok, said = False, 'refused: a number out of range'
        if said is None:
            is_locked = True
            continue
        answered.append(Answered(path, {'id': path.stem, 'ok': ok, 'said': said}, body, before if ok else None,
                                 values_of(body, day, ledger) if ok and values_of is not None else None))
        # those leave the record alone
        changed = changed or (ok and not {'kind', *of_registry} & body.keys())
    if changed:
        data = dict(record.data)
        if ledger != _budget(record.data.get('budget')):
            data['budget'] = _budget_data(ledger)
        if day is not None:
            data['day'] = _day_data(day)
        _save_coordinator(caller, data, 'apply the requests', now)
    return answered


def run_requests(root: Path, env: Mapping[str, str], now: datetime,
                 state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`requests`: the coordinator mod applies the side bar's requests (dashboard/requests/*.json, oldest first:
    the day's limit, total and mode, the budget's week). One JSON line each, {id, ok, said}. Every file read is deleted
    once the coordinator's record is saved, so none applies twice; a failed write keeps them all for the next run, as
    does the accounts registry staying locked for an account request, and one older than REQUEST_MAX_AGE is then
    deleted unapplied. No files: prints nothing. While a chat outside Claude coordinates, a beat applies them
    (sessions_beat_requests)."""
    with _coordinating(root, env, state_of) as (caller, coordinator):
        paths = waiting_requests(caller.root)
        if paths:
            from sessions_beat_requests import answered_names  # call time: it stands on this module
            applied = answered_names(caller.root)
            for path in paths:  # applied by a beat before the seat came back: an old number would go over a newer one
                if path.name in applied:
                    _unlink_once_saved(path)
            paths = [path for path in paths if path.name not in applied]
        for answer in answer_requests(caller, coordinator, env, now, paths):
            _unlink_once_saved(answer.path)
            print(json.dumps(answer.reply))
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


def _write_request(root: Path, env: Mapping[str, str], now: datetime, field: str, body: object,
                   state_of: Callable[[int, int | None], State]) -> str:
    """One request file for the coordinator mod; when it applies, as said to the user."""
    caller = _session_caller(root, env, writes=False)
    moment = int(now.timestamp() * 1000)
    folder = own_folder(caller.root, 'dashboard', 'requests')
    write_atomic(folder / f'{moment}-{secrets.token_hex(2)}.json', json.dumps({'at': moment, field: body}))
    coordinator = project_coordinator(caller.root)
    running = coordinator is not None and holder_record(coordinator, caller.records, state_of) is not None
    minutes = int(REQUEST_MAX_AGE.total_seconds() // 60)
    if coordinator is None and (seated := project_seat(caller.root)) is not None:
        from sessions_beat import for_a_request  # call time: it stands on this module
        is_started = for_a_request(root, caller.root, env)
        if is_started is None:
            return ("applied within about 2 minutes where a VS Code window is open on this project, else with a Claude chat's next check; "
                    f'it lapses in {minutes} minutes. The board page shows the reply')
        if is_started:
            return 'applied in a moment: the board page shows the reply'
        return (f'nothing applies it now: {seat_name(caller.root, seated.seat)} coordinates, and this chat '
                f'cannot have it applied from here; it lapses in {minutes} minutes')
    return ('the coordinator mod applies it within a minute' if running else 'no coordinator runs in this project '
            f'now: one that starts within {minutes} minutes applies it, else it lapses')


def run_account(root: Path, env: Mapping[str, str], now: datetime, words: list[str], plan: str | None = None,
                size: float | None = None, name: str | None = None, into: str | None = None, off: bool = False,
                state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`account` (D3): no words or `list` prints the usage level, the accounts the registry holds, then Codex and
    Antigravity; `keep-level` asks the mod to silence the level hint;
    `track|set|moved|not-now|never|reset|retire <which>` writes an account request into the project's requests
    folder, which the coordinator mod applies (`requests`), or a beat at once while a chat outside Claude coordinates: the
    registry is theirs to write, never the model's Bash (CIDE #6); `tool <tool> --plan P [--name N]` or `--off` the same for a tool's hand entry. With no coordinator
    running it says the request waits, and lapses after REQUEST_MAX_AGE."""
    registry = load_accounts(accounts_path(env))
    if not words or words == ['list']:
        using = in_use(registry, now)
        for line in account_level_lines(env, registry):
            print(line)
        for account in registry.accounts:
            print(_account_line(account, using))
        if not registry.accounts:
            print('No account known yet: each session that reports its usage adds the account it is on.')
        for line in account_lines(env, now):
            print(line)
        return 0
    word = words[0]
    if word == 'tool':
        if size is not None or into is not None:
            raise Refusal('account tool takes --plan, --name or --off.')
        body = tool_body(words, plan, name, off)
        when = _write_request(root, env, now, 'tool', body, state_of)
        print(f'Requested: tool {body["tool"]}' + (' off' if body['off'] else f' plan {body["plan"]}') + f'; {when}.')
        return 0
    if word == 'keep-level':
        if len(words) != 1 or off or any(value is not None for value in (plan, size, name, into)):
            raise Refusal('account keep-level takes nothing else.')
        if not can_keep(env, registry):
            raise Refusal(NOTHING_TO_KEEP)
        print(f'Requested: keep-level; {_write_request(root, env, now, "levelKeep", True, state_of)}.')
        return 0
    if off:
        raise Refusal('--off goes with account tool.')
    if word not in ACCOUNT_WORDS:
        raise Refusal(f'account: {word} is not one of list, tool, keep-level, {", ".join(ACCOUNT_WORDS)}.')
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
    when = _write_request(root, env, now, 'account', body, state_of)
    print(f'Requested: {word} {account_key(account.anchor)} ({account_label(account)}); {when}.')
    return 0

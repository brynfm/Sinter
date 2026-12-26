"""`remote` (j631, spec 2026-10-24 D1, D2, D7): while the user is away with Remote Control on the coordinator, no
session freezes on a question dialog. The switch lives in the project's database (`settings` key `remote`); in
force = on AND the coordinator running. A check or hook never blocks on its own error: anything off reads as not
remote."""
from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path

import sessions_coordination  # CHAIN read at call time (spec D7): never imported by name
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (ACTIVE_MINUTES, _clock, _cut, NOT_SET_UP, _one_line, _parse_moment,
                           process_state, Refusal, State, _stamp)
from sessions_files import load_session_files, SessionFile, _reading, _writing
from sessions_ask_items import Ask, asks_on_user, DIALOG_MARK
from sessions_coordination import (Coordinator, _holds_role, holder_record, holder_running, _pause_text,
                                   project_coordinator)
from sessions_background import is_working
from sessions_directory import build_directory, Caller, Directory, find_caller, _mine, Row
from sessions_day import _as_coordinator, _day_text, _started_today
from sessions_needs import CANNOT_REOPEN, grouped, Needs, read_needs

# j377 N3: one text each for both causes (not typed lately, remote in force); the owner-only list lives in the rule.
DENY_SESSION = (
    'No question dialog now (the user has not typed in this window lately, or is away): file it: sessions.py ask --why '
    '"<the question, one line>" --detail "<the options, one per line>" (an owner-only item, or one needing the PC: add '
    '--at-pc), then end your turn. The answer comes in this window, or as a message telling you to run sessions.py ask '
    '--answer <id>, or ask --decision <id> (an --at-pc one waits for the user at the PC).')
DENY_AGENT = ('No question dialog now (the user has not typed in this window lately, or is away). Put the question and '
              'its options in your report to your caller, and finish what you can without it.')
NOT_REMOTE = 'Not remote: ask in your window.'
HOLD_OPEN = 'The user typed here lately: ask in your window.'
HOLD_FAILED = 'Could not check whether the user is here, so the question opens in your window: {error}'
# A change of state starts its line so; the coordinator mod toasts on ON_PREFIX (j152; tests/test_remote_prefix.py
# holds its copy equal). Keep them exact.
ON_PREFIX = 'Remote on:'
OFF_PREFIX = 'Remote off:'
ALREADY_ON = 'Remote is already on. The user typed since: away again, which the board says until they have seen it.'
AWAY_AGAIN = 'Away again since {at}.'
DIALOGS_HEAD = 'Question dialogs open now (answer at the PC, or tell the session to close it):'


@dataclasses.dataclass(frozen=True)
class Remote:
    on: bool
    since: str = ''
    by: str = ''  # the conversation that switched it on
    buzzed: tuple[str, ...] = ()  # "<conversation id>#<ask id>" already pushed to the phone
    buzzed_day: str = ''  # the day its "Day done" buzz went out
    idle_day: str = ''  # the day its "Idle" buzz went out
    typed_at: str = ''  # when the user last typed a prompt that left it on: back, as far as anyone can tell
    away_again: str = ''  # when `on` last cleared such a stamp; kept when it goes off, until a board has shown it
    away_typed: bool = False  # the user has typed in the coordinator's window since: the next board is seen


def _text(value: object) -> str:
    return value if isinstance(value, str) else ''


def read_remote(project: Path) -> Remote:
    """The project's switch; off when never set, or its data is damaged."""
    with _reading(project) as conn:
        data = store.get_setting(conn, 'remote') if conn is not None else None
    return _remote_of(data)


def _remote_of(data: object) -> Remote:
    if not isinstance(data, dict):
        return Remote(on=False)
    again, seen = _text(data.get('awayAgain')), data.get('awayTyped') is True
    if data.get('on') is not True:
        return Remote(on=False, away_again=again, away_typed=seen)
    buzzed = data.get('buzzed')
    return Remote(on=True, since=_text(data.get('since')), by=_text(data.get('by')),
                  buzzed=tuple(item for item in buzzed if isinstance(item, str)) if isinstance(buzzed, list) else (),
                  buzzed_day=_text(data.get('buzzedDay')), idle_day=_text(data.get('idleDay')),
                  typed_at=str(data.get('typedAt') or ''),  # damaged, not text: a stamp all the same
                  away_again=again, away_typed=seen)


def _put_remote(conn: store.Connection, remote: Remote) -> None:
    store.set_setting(conn, 'remote', {'on': remote.on, 'since': remote.since, 'by': remote.by,
                                       'buzzed': list(remote.buzzed), 'buzzedDay': remote.buzzed_day,
                                       'idleDay': remote.idle_day,
                                       **({'typedAt': remote.typed_at} if remote.typed_at else {}),
                                       **({'awayAgain': remote.away_again} if remote.away_again else {}),
                                       **({'awayTyped': True} if remote.away_typed else {})})


def _off(current: Remote) -> Remote:
    return Remote(on=False, away_again=current.away_again, away_typed=current.away_typed)


def stamp_typed(project: Path, at: str) -> None:
    """The user typed at `at` and remote is on: back, until `remote on` says they left again. An error is the caller's:
    unstamped, the coordinator would go on deciding for a user who is here."""
    if not read_remote(project).on:
        return
    with _writing(project) as conn:
        current = _remote_of(store.get_setting(conn, 'remote'))
        if current.on:
            _put_remote(conn, dataclasses.replace(current, typed_at=at))


def _change_away(project: Path, wanted: Callable[[Remote], bool], **fields: object) -> None:
    """The `away again` line's own marks, quiet as the relayed answers': display alone, never an error."""
    try:
        if not wanted(read_remote(project)):
            return
        with _writing(project) as conn:
            current = _remote_of(store.get_setting(conn, 'remote'))
            if wanted(current):
                _put_remote(conn, dataclasses.replace(current, **fields))  # type: ignore[arg-type]
    except store.StoreError:
        pass


def mark_away_typed(project: Path) -> None:
    """The user typed in the coordinator's window, proven as for the relayed answers: the next board there is seen."""
    _change_away(project, lambda remote: bool(remote.away_again) and not remote.away_typed, away_typed=True)


def mark_away_shown(project: Path, shown: Remote) -> None:
    """A board printed `shown`'s line: gone once the user has typed since."""
    _change_away(project, lambda remote: remote.away_typed and shown.away_typed and remote.away_again == shown.away_again,
                 away_again='', away_typed=False)


def away_line(remote: Remote) -> str:
    return AWAY_AGAIN.format(at=_clock(remote.away_again)) if remote.away_again else ''


def in_force(caller: Caller, state_of: Callable[[int, int | None], State] = process_state) -> bool:
    """On, and the coordinator running: with the coordinator closed, dialogs open as before."""
    if not read_remote(caller.root).on:
        return False
    coordinator = project_coordinator(caller.root)
    return coordinator is not None and holder_running(coordinator, caller.records, state_of)


def is_holder(caller: Caller, coordinator: Coordinator,
              state_of: Callable[[int, int | None], State] = process_state) -> bool | None:
    """Whether the caller is the coordinator, tri-state, for
    routing only (deny a dialog, hold gate, typed auto-off); authority = coordinator_process.
    By process when its own record is known (CLAUDE_PID). A hook's env may lack CLAUDE_PID: then True when the
    holder's process is in this process's chain, else by conversation; None when neither is known: the coordinator
    must never deny its own dialog."""
    holder = holder_record(coordinator, caller.records, state_of)
    if caller.own is not None:
        return holder is not None and holder.pid == caller.own.pid
    if holder is not None and sessions_coordination.CHAIN(holder.pid, caller) is True:  # the holder's own hook
        return True
    if not caller.session_id:
        return None
    mine, _ = _mine(caller, load_session_files(caller.root))
    if mine is None:  # no record of this conversation (a /clear's new id): unknown, never deny
        return None
    return _holds_role(caller.session_id, mine, coordinator)


def _exempt(caller: Caller, state_of: Callable[[int, int | None], State]) -> bool:
    """Never denied by either gate: project not set up, no coordinator, or the caller is (or may be) it. Routing,
    never authority: a forged True only spares the caller's own dialog the deny and the hold (fail-safe)."""
    if not caller.set_up:
        return True
    coordinator = project_coordinator(caller.root)
    return coordinator is None or is_holder(caller, coordinator, state_of) is not False


def _denial(root: Path, env: Mapping[str, str], agent: bool,
            state_of: Callable[[int, int | None], State]) -> str | None:
    """The deny text when remote is in force and the caller is surely not the coordinator, else None."""
    caller = find_caller(root, env)
    # set_up before in_force: in_force reads the project's stores
    if not caller.set_up or not in_force(caller, state_of) or _exempt(caller, state_of):
        return None
    return DENY_AGENT if agent else DENY_SESSION


def _hold_denial(root: Path, env: Mapping[str, str], agent: bool, typed_at: datetime | None, now: datetime,
                 state_of: Callable[[int, int | None], State]) -> str | None:
    """The mod's dialog gate (j377 R1): the deny text unless the user typed in this window within ACTIVE_MINUTES (a
    stamp after now opens: two clocks). Remote never read; same exemptions as `_denial`."""
    if _exempt(find_caller(root, env), state_of):
        return None
    if typed_at is not None and now - typed_at <= timedelta(minutes=ACTIVE_MINUTES):
        return None
    return DENY_AGENT if agent else DENY_SESSION


def _hook(root: Path, env: Mapping[str, str], text: str, state_of: Callable[[int, int | None], State]) -> None:
    """PreToolUse on AskUserQuestion, without the mod: deny while in force; anything else prints nothing."""
    try:
        data = json.loads(text)
    except ValueError:
        return
    if not isinstance(data, dict):
        return
    session_id = data.get('session_id')
    if not env.get('CLAUDE_CODE_SESSION_ID') and isinstance(session_id, str):
        env = {**env, 'CLAUDE_CODE_SESSION_ID': session_id}
    reason = _denial(root, env, 'agent_id' in data, state_of)
    if reason is not None:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                                 'permissionDecisionReason': reason}}))


def switch_off_if_on(project: Path) -> bool:
    """Off when on, True when it switched: the read and the write in one write transaction, so a racing switch is
    never written over. An off one writes nothing (and makes no database)."""
    if not read_remote(project).on:
        return False
    with _writing(project) as conn:
        current = _remote_of(store.get_setting(conn, 'remote'))
        if not current.on:
            return False
        _put_remote(conn, _off(current))
    return True


def _switch(root: Path, env: Mapping[str, str], now: datetime, on: bool,
            state_of: Callable[[int, int | None], State]) -> int:
    """on|off. Read first: a call that changes nothing writes nothing (m5). A change reads again and writes in one
    write transaction (M4): a racing switch never writes over what this one read. An on clears a typed prompt's stamp,
    when it is on already too: what was buzzed stays buzzed. An on lists the running sessions' open question dialogs."""
    caller, _ = _as_coordinator(root, env, state_of, what='remote')
    current = read_remote(caller.root)
    if current.on != on or on and current.typed_at:
        with _writing(caller.root) as conn:
            current = _remote_of(store.get_setting(conn, 'remote'))
            if current.on != on:
                _put_remote(conn, dataclasses.replace(_off(current), on=True, since=_stamp(now), by=caller.session_id)
                            if on else _off(current))
            elif on and current.typed_at:
                _put_remote(conn, dataclasses.replace(current, typed_at='', away_again=_stamp(now), away_typed=False))
    if on and current.on and current.typed_at:
        print(ALREADY_ON)
    elif current.on == on:
        print(f'Remote is already {"on" if on else "off"}.')
    else:
        print(f'{ON_PREFIX} questions from the sessions come to you; sessions.py remote lists them (remote.md).' if on
              else f'{OFF_PREFIX} sessions ask in their own windows again.')
    if on:
        dialogs = _open_dialogs(build_directory(root, env, now, state_of, caller=caller), load_session_files(caller.root))
        if dialogs:
            print('\n'.join([DIALOGS_HEAD, *dialogs]))
    return 0


def _open_dialogs(directory: Directory, files: Mapping[str, SessionFile]) -> list[str]:
    """`  <name>: <question>` per open question dialog of a running session (a closed one's dialog is gone)."""
    running = {row.session_id for row in directory.running}
    return [_cut(f'  {_name(directory, file)}: {ask.why}') for session_id, file in files.items()
            if session_id in running for ask in asks_on_user(file.asks) if ask.dialog]


def _name(directory: Directory, file: SessionFile) -> str:
    return directory.display.get(file.session_id) or file.name or file.session_id[:8]


def _open_asks(directory: Directory, files: Mapping[str, SessionFile]) -> list[tuple[SessionFile, Ask]]:
    """The asks waiting on the user: those asked in their session's current job (they block it) first, then oldest
    first. An answered ask waits on its session, not on the user."""
    found = [(file, ask) for file in files.values() for ask in asks_on_user(file.asks)]
    return sorted(found, key=lambda item: (item[1].job is None or item[1].job != item[0].current_job, item[1].at,
                                           _name(directory, item[0]), item[1].id))


def _others(directory: Directory) -> list[Row]:
    """The running sessions but the coordinator, which relays the list."""
    return [row for row in directory.running if not row.coordinator]


def _row_name(directory: Directory, row: Row) -> str:
    return directory.display.get(row.session_id) or row.name or row.short_id


def _prompts(directory: Directory) -> list[str]:
    """A line per running session waiting on a permission prompt (its record's waitingFor)."""
    return [f'{_row_name(directory, row)}: waiting for {row.record.waiting_for}.'
            for row in directory.running if row.record is not None and row.record.waiting_for]


def _is_busy(row: Row) -> bool:
    return is_working(row)  # j291: a background run is work: Working names it, Idle waits for it


def _ask_text(directory: Directory, file: SessionFile, ask: Ask) -> str:
    who = f'{_name(directory, file)} a{ask.id}' + (f' ({DIALOG_MARK})' if ask.dialog else '')
    return f'{who} (run): {ask.why}: {ask.run}' if ask.run else f'{who}: {ask.why}'


Group = list[tuple[SessionFile, Ask]]  # j171 D3: one item for the user; its shown member first (group_asks)


def _blocking(group: Group) -> bool:
    """An item blocks when any member does (j171 D3); a later ask alone waits for when the user can."""
    return any(not ask.later for _, ask in group)


def _at_pc(group: Group) -> bool:
    """An item waits for the PC only when every member does: one the phone can answer keeps it on the list."""
    return all(ask.at_pc for _, ask in group)


def _also(directory: Directory, group: Group, ids: bool = True) -> str:
    """` (also NAME aN, NAME aN)` for the members after the oldest; '' for one alone."""
    rest = [_name(directory, file) + (f' a{ask.id}' if ids else '') for file, ask in group[1:]]
    return f' (also {", ".join(rest)})' if rest else ''


def _phone_group(directory: Directory, group: Group) -> list[str]:
    """Keep one item and one buzz. Distinguish each question when one set of options could mislead."""
    file, ask = group[0]
    scopes = {(item.detail, item.blocks, item.at_pc, item.dialog) for _, item in group}
    if len(scopes) == 1:
        return [_ask_text(directory, file, ask) + _also(directory, group),
                *(f'  {line}' for line in ask.detail.splitlines())]

    lines = ['Review each request separately.']
    for member, item in group:
        if item.at_pc or item.dialog:
            lines.append(f'{_name(directory, member)} a{item.id} (at the PC)')
            continue
        later = ' (when you can)' if item.later else ''
        lines.append(f'{_name(directory, member)} a{item.id}{later}: {item.why}')
        lines.extend(f'  {line}' for line in item.detail.splitlines())
    return lines


def phone_list(caller: Caller, directory: Directory, files: Mapping[str, SessionFile],
               coordinator: Coordinator | None, now: datetime, waiting: Needs) -> list[str]:
    """The phone list: the day, who works, what waits on the user (blocking first), then what needs the PC.
    Never a path, table or address; every line cut at BOARD_LINE_MAX."""
    day = coordinator.day if coordinator is not None else None
    if day is None or not day.open:
        head = 'Day: none open.'
    elif day.paused_at(now):
        head = f'Day: {_pause_text(day, now)}.'
    else:
        head = (f'Day: {_day_text(day)}; {_started_today(day, files.values())} of '
                f'{"no limit" if day.total is None else day.total} started.')
    working = ', '.join(_row_name(directory, row) for row in _others(directory) if _is_busy(row))
    place = {(file.session_id, ask.id): number for number, (file, ask) in enumerate(_open_asks(directory, files))}
    asks = sorted((item for item in waiting.items if item.group),
                  key=lambda item: min(place.get((file.session_id, ask.id), len(place))  # closed since the listing was read
                                       for file, ask in item.group))
    gone = f' ({CANNOT_REOPEN})'
    out = [head, f'Working: {working or "nobody"}.', f'Waiting on you: {waiting.words()}.',
           *(item.line() for item in waiting.items if item.kind == 'stuck')]
    when_you_can = []
    for item in asks:
        if not item.at_pc:
            lines = _phone_group(directory, list(item.group)) + ([f'  {CANNOT_REOPEN}'] if item.is_gone else [])
            (out if _blocking(list(item.group)) else when_you_can).extend(lines)
    when_you_can += [item.line() for item in waiting.items if item.kind == 'reports']
    out += ['When you can:', *when_you_can] if when_you_can else []
    if waiting.at_pc:
        out.append('At the PC:')
        out.extend(_ask_text(directory, *item.group[0]) + _also(directory, list(item.group))
                   + (gone if item.is_gone else '') for item in asks if item.at_pc)
        out.extend(item.line() for item in waiting.items if item.at_pc and not item.group)
    return [_cut(line) for line in out]


def _buzz_news(directory: Directory, files: Mapping[str, SessionFile], coordinator: Coordinator | None,
               remote: Remote, now: datetime) -> tuple[list[str], Remote]:
    """What is new for the phone since the last buzz, and the switch as it stands after saying it."""
    groups = grouped(directory, _open_asks(directory, files))
    keys = [[f'{file.session_id}#{ask.id}' for file, ask in group] for group in groups]
    # j171 D2, D3: an item is new when none of its members was buzzed; a later-only item is never said nor kept, so a
    # blocking ask joining it later is new
    new = [group for group, members in zip(groups, keys)
           if _blocking(group) and not any(key in remote.buzzed for key in members)]
    lines = [f'{len(new)} new for you:'] if new else []
    lines += [f'{_name(directory, group[0][0])}' + (f' ({DIALOG_MARK})' if group[0][1].dialog else '')
              + f': {group[0][1].why}' + (' (at the PC)' if _at_pc(group) else '') + _also(directory, group, ids=False)
              for group in new]
    today = now.astimezone().date().isoformat()
    buzzed_day, idle_day = remote.buzzed_day, remote.idle_day
    day = coordinator.day if coordinator is not None else None
    if (day is not None and day.open and day.total is not None and buzzed_day != today
            and _started_today(day, files.values()) >= day.total):
        lines.append(f'Day done: {day.total} of {day.total} started.')
        buzzed_day = today
    if (idle_day != today and (any(map(_blocking, groups)) or _prompts(directory))
            and not any(map(_is_busy, _others(directory)))):
        lines.append('Idle: every session waits on you.')
        idle_day = today
    kept = tuple(key for group, members in zip(groups, keys) if _blocking(group) for key in members)
    after = dataclasses.replace(remote, buzzed=kept, buzzed_day=buzzed_day, idle_day=idle_day)
    return [_cut(line) for line in lines], after


def _phone(root: Path, env: Mapping[str, str], now: datetime, state_of: Callable[[int, int | None], State]) -> int:
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    remote = read_remote(caller.root)
    if not remote.on:
        print('Remote is off.')
    if remote.away_again:
        print(away_line(remote))
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    print('\n'.join(phone_list(caller, directory, files, project_coordinator(caller.root), now,
                               read_needs(root, directory, files, now, caller.every_record))))
    return 0


def _buzz(root: Path, env: Mapping[str, str], now: datetime, state_of: Callable[[int, int | None], State]) -> int:
    """The coordinator mod's push: new questions, the day's end, every session idle; marks what it said. The listing
    takes a while: the switch is read again in the write, which changes the buzz fields alone. Written whole, it would undo
    an off or a typed prompt's stamp of the meantime."""
    caller = find_caller(root, env)
    remote = read_remote(caller.root)
    if not caller.set_up or not remote.on:
        return 0
    caller, coordinator = _as_coordinator(root, env, state_of, writes=False, what='remote --buzz')
    directory = build_directory(root, env, now, state_of, caller=caller)
    lines, after = _buzz_news(directory, load_session_files(caller.root), coordinator, remote, now)
    if after != remote:
        with _writing(caller.root) as conn:
            current = _remote_of(store.get_setting(conn, 'remote'))
            if not current.on:  # the user is back: nothing for the phone
                return 0
            _put_remote(conn, dataclasses.replace(current, buzzed=after.buzzed, buzzed_day=after.buzzed_day,
                                                  idle_day=after.idle_day))
    if lines:
        print('\n'.join(lines))
    return 0


def run_remote(root: Path, env: Mapping[str, str], now: datetime, action: str | None, check: bool = False,
               agent: bool = False, hook: str | None = None, buzz: bool = False, hold: bool = False,
               typed_at: str | None = None, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`remote`: on|off (the coordinator; the coordinator mod runs `on` as the phone attaches); --check (a
    session before a dialog: exit 0 and the text to follow while in force, else exit 1); --check --hold (the mod:
    the same, held unless typed lately, `typed_at`; exit 2 = the check failed twice, the dialog
    opens); --hook (PreToolUse input as `hook`; always exit 0); --buzz (the coordinator:
    what is new for the phone); no action: the phone list."""
    if action is not None and (check or buzz or hook is not None):
        raise Refusal('remote on|off takes no --check, --hook or --buzz.')
    if hook is not None:
        try:
            _hook(root, env, hook, state_of)
        except Exception:  # noqa: BLE001 - a hook never blocks a dialog by its own error
            pass
        return 0
    if agent and not check:
        raise Refusal('--agent goes with --check.')
    if hold and not check:
        raise Refusal('--hold goes with --check.')
    if typed_at is not None and not hold:
        raise Refusal('--typed-at goes with --hold.')
    if hold:
        for is_last in (False, True):  # once more: a writer locks readers out for a moment only
            try:
                reason = _hold_denial(root, env, agent, _parse_moment(typed_at), now, state_of)
                break
            except Exception as error:  # noqa: BLE001 - a check never blocks: the mod opens the dialog and notes the 2
                if is_last:
                    print(_cut(HOLD_FAILED.format(error=_one_line(str(error)) or type(error).__name__)))
                    return 2
        print(reason or HOLD_OPEN)
        return 0 if reason else 1
    if check:
        try:
            reason = _denial(root, env, agent, state_of)
        except Exception:  # noqa: BLE001 - a check never blocks: a store or record error reads as not remote
            reason = None
        print(reason or NOT_REMOTE)
        return 0 if reason else 1
    if action in ('on', 'off'):
        return _switch(root, env, now, action == 'on', state_of)
    return _buzz(root, env, now, state_of) if buzz else _phone(root, env, now, state_of)

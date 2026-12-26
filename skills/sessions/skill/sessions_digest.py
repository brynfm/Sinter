"""`decided`, `digest` (j68 T6, spec 2026-11-10 D5, D7): the decisions taken for the user in an autonomous project,
and the digest of them, the waits and the week's use written for the user. Part of sessions.py, one module per area
(j207)."""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import sessions_ask_store as ask_store  # beside this script: asks and the answers given for the user, as rows
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_accounts import _resets, accounts_path, in_use, load as load_accounts
from sessions_base import (
    AGREEMENT, FILES_DIR, LINE_MAX, NOT_SET_UP, _one_line, _parse_stamp, process_state, RecordsUnavailable, Refusal,
    _stamp, State)
from sessions_files import load_session_files, _reading, _writing
from sessions_ask_items import Ask, group_rows, key_of
from sessions_directory import build_directory, Caller, Directory, find_caller, _owner_name, _session_caller
from sessions_handover import _tied_job
from sessions_claude_md import mode_label
from sessions_coordination import BY_PROCESS, project_coordinator
from sessions_land_worktree import coordinator_here, OK_WORDS, waits_for_claude
from sessions_relayed import choice_of, is_user_press, USER_SHOWN
from sessions_needs import CANNOT_REOPEN, Needs, read_needs
from sessions_own_folder import refuse_linked
from sessions_remote import is_holder

DECIDED_DAYS = 7  # `decided` alone lists this many days back; `digest --since last` with no mark yet starts here
SHOWN_SETTING = 'digestShown'  # {"at": stamp}: the read of the seat holder's last digest; for display, no permission
DIGEST_FOLDER = FILES_DIR / 'digest'  # gitignored with the rest of session-roles (sessions_base.EXCLUDES)
# How `ask --decide` alone starts its line in the log; written by hand it would pass for a decision on an ask
ASK_LINE = re.compile(r'\W*ask\s*a\s*\d+\s*of(?!\w)', re.IGNORECASE)
TRY_PREFIX = 'Try:'  # an ask so worded is for the user to try, not to answer
ASKED_MOST_DAYS = 7  # j171 D5: `asked-most`'s default window and the digest's, back from now
ASKED_MOST_TOP = 10  # the most lines either shows


def _directory_or_none(root: Path, env: Mapping[str, str], now: datetime,
                       state_of: Callable[[int, int | None], State] = process_state) -> Directory | None:
    """The directory; None when the records cannot be read."""
    try:
        return build_directory(root, env, now, state_of, caller=find_caller(root, env, need_records=False))
    except RecordsUnavailable:
        return None


def _namer(root: Path, directory: Directory | None) -> Callable[[str], str]:
    """A session's name by its conversation id, as `jobs --all` names owners; the id's start when records cannot
    be read (no directory)."""
    if directory is None:
        return lambda owner_id: owner_id[:8]
    known: Directory = directory  # narrowed for the closure
    names: dict[str, str] = {}

    def name(owner_id: str) -> str:
        if owner_id not in names:
            names[owner_id] = _owner_name(root, known, owner_id)
        return names[owner_id]
    return name


def _local(stamp: str) -> str:
    moment = _parse_stamp(stamp)
    return f'{moment.astimezone():%Y-%m-%d %H:%M}' if moment is not None else stamp


def _decision_text(row: sqlite3.Row, name: str) -> str:
    from sessions_land_press import is_press_line  # call time: only a decision's line needs it
    if is_press_line(row):
        name = USER_SHOWN
    tied = f', j{row["job"]}' if row['job'] is not None else ''
    return f'{"taste: " if row["taste"] else ""}{row["text"]} (where: {row["where_"]}; {name}{tied})'


def _proven_recorder(project: Path, line: str) -> str | None:
    """A `land-ok` or `push-ok` line is an OK `land` or `push-main` trusts (j562, j554): written only by the
    coordinator's own process, under the role holder's id (a /clear changes the session's, not the role's). None: any
    other line."""
    word = next((word for word in OK_WORDS if line.startswith(word)), None)
    if word is None:
        return None
    coordinator = project_coordinator(project)
    if coordinator is None and (waits := waits_for_claude(project)) is not None:
        raise Refusal(f'Nothing logged: {waits}.')
    if coordinator is None or not coordinator_here(coordinator):
        raise Refusal(f'A {word.strip()} line is the coordinator\'s: nothing logged. {BY_PROCESS} A coordinator '
                      'restarted since it took the role registers again first.')
    return coordinator.holder


def run_decided(root: Path, env: Mapping[str, str], now: datetime, text: str | None, where: str | None,
                taste: bool, job: str | None) -> int:
    """`decided`: with text, log a decision this session took for the user (any session, any mode); alone, list the
    last DECIDED_DAYS days' decisions, newest first."""
    if text is None:
        if where is not None or taste or job is not None:
            raise Refusal('--where, --taste and --job go with the decision: sessions.py decided "<what>" --where '
                          '<file|commit>.')
        project = find_caller(root, env, need_records=False).root
        with _reading(project) as conn:
            rows = store.decisions_since(conn, _stamp(now - timedelta(days=DECIDED_DAYS))) if conn is not None else []
        if not rows:
            print(f'No decisions in the last {DECIDED_DAYS} days.')
            return 0
        name = _namer(root, _directory_or_none(root, env, now))
        print('\n'.join(f'{_local(row["at"])}  {_decision_text(row, name(row["session"]))}' for row in rows))
        return 0
    line, place = _one_line(text), _one_line(where or '')
    if not line:
        raise Refusal('decided needs what was decided, one line.')
    if ASK_LINE.match(line):
        raise Refusal('Nothing logged: a line `Ask a<N> of ...` is written by ask --decide alone.')
    if len(line) > LINE_MAX:
        raise Refusal(f'Keep the decision to one line of {LINE_MAX} characters; the detail goes in the --where file.')
    if not place:
        raise Refusal('decided needs --where: the file or commit that holds the decision, so the user can find and '
                      'reverse it.')
    if len(place) > LINE_MAX:
        raise Refusal(f'Keep --where to one line of {LINE_MAX} characters: the file or commit that holds the '
                      'decision.')
    caller = _session_caller(root, env, need_records=False)
    recorder = _proven_recorder(caller.root, line) or caller.session_id
    if is_user_press(recorder):
        raise Refusal("Nothing logged: only the user's press in VS Code writes under that name.")
    tied = _tied_job(caller.root, job) if job is not None else None
    with _writing(caller.root) as conn:
        number = store.add_decision(conn, _stamp(now), recorder, line, place, taste, tied)
    print(f'Logged d{number}: it shows in the digest under Decided for you.')
    return 0


def _shown_mark(conn: store.Connection) -> datetime | None:
    value = store.get_setting(conn, SHOWN_SETTING)
    at = value.get('at') if isinstance(value, dict) else None
    return _parse_stamp(at) if isinstance(at, str) else None


class Unshown(NamedTuple):
    """The decisions since the mark, as the board counts them."""
    since: datetime
    total: int  # `count` is tuple's own name
    taste: int

    def line(self) -> str:
        return (f'Decided for you since {self.since.astimezone():%Y-%m-%d %H:%M}: {self.total}, taste {self.taste}: '
                'digest')

    def data(self) -> dict:
        return {'since': _stamp(self.since), 'count': self.total, 'taste': self.taste}


def unshown(project: Path, now: datetime) -> Unshown | None:
    """The decisions since the mark (none yet: DECIDED_DAYS back) without the OK lines; None when there are none."""
    not_ok = ' AND '.join('substr(text, 1, ?) <> ?' for _ in OK_WORDS)  # not LIKE: it ignores case
    with _reading(project) as conn:
        if conn is None:
            return None
        since = _shown_mark(conn) or now - timedelta(days=DECIDED_DAYS)
        with store.classified(conn.path):
            count, taste = conn.execute(
                f'SELECT COUNT(*), TOTAL(taste) FROM decisions WHERE at >= ? AND {not_ok}',
                (_stamp(since), *(value for word in OK_WORDS for value in (len(word), word)))).fetchone()
    return Unshown(since, count, int(taste)) if count else None


def _mark_shown_quietly(caller: Caller, now: datetime, state_of: Callable[[int, int | None], State]) -> None:
    """The mark, by the seat's holder alone (unknown: not the holder). Never an error: the digest is printed by now."""
    try:
        coordinator = project_coordinator(caller.root)
        if coordinator is not None and is_holder(caller, coordinator, state_of) is True:
            with _writing(caller.root) as conn:
                store.set_setting(conn, SHOWN_SETTING, {'at': _stamp(now)})
    except Exception:  # noqa: BLE001 - by design: a locked database never fails a printed digest
        pass


def _digest_start(now: datetime, since: str | None, mark: datetime | None) -> datetime:
    """`--since last` (the default): `mark`, the last digest the seat's holder ran; none yet: DECIDED_DAYS back, as
    `unshown` counts, never a digest file's stamp: another chat's file would hide what the board counted.
    `--since <date>`: that local midnight."""
    if since is None or since == 'last':
        return mark or now - timedelta(days=DECIDED_DAYS)
    try:
        return datetime.strptime(since, '%Y-%m-%d').astimezone()
    except ValueError as error:
        raise Refusal('--since is a date, like 2026-11-03, or last (since the coordinator\'s last digest).') from error


def _week_usage(env: Mapping[str, str], now: datetime) -> str:
    """The account in use's newest seven-day reading."""
    account = in_use(load_accounts(accounts_path(env)), now)
    if account is None or account.seven_day is None:
        return 'Week usage: no reading'
    return f'Week usage: {account.seven_day["percentUsed"]:g}% used, resets {_resets(account)}'


def _wait_line(row: sqlite3.Row | dict, name: str) -> str:
    if not row['run']:
        return f'- {name} asks: {row["why"]}'
    return f'- {name}: run `{row["run"]}`' + (f' ({row["why"]})' if row['why'] else '')


def _wait_group_line(group: Sequence[sqlite3.Row | dict], name: Callable[[str], str]) -> str:
    """j171 D3: one line per item, its oldest ask; the others named; a later-only item ends `(when you can)`."""
    rest = ', '.join(f'{name(row["owner_id"])} a{row["id"]}' for row in group[1:])
    return (_wait_line(group[0], name(group[0]['owner_id'])) + (f' (also {rest})' if rest else '')
            + (' (when you can)' if all(row['later'] for row in group) else ''))


def _is_try(ask: Ask) -> bool:
    return not ask.run and ask.why.startswith(TRY_PREFIX)


def _waits_of(waiting: Needs, name: Callable[[str], str]) -> tuple[list[str], list[str]]:
    """The digest's To try and Waits on you lines: the number, then every item; those to try are named above."""
    tries, waits = [], []
    for item in waiting.items:
        if not item.group:
            waits.append(f'- {item.line()}')
            continue
        file, ask = item.group[0]
        if _is_try(ask):
            tries.append(f'- {ask.why[len(TRY_PREFIX):].strip()} ({name(file.session_id)})')
            continue
        rows = [{'owner_id': file.session_id, 'id': ask.id, 'run': ask.run, 'why': ask.why, 'later': ask.later}
                for file, ask in item.group]
        waits.append(_wait_group_line(rows, name) + (f' ({CANNOT_REOPEN})' if item.is_gone else ''))
    head = [f'Needs you: {waiting.words()}.'] if waiting.count else []
    return tries, head + waits + ([f'- {len(tries)} to try, above'] if tries else [])


def _asked_most(rows: list[sqlite3.Row], name: Callable[[str], str]) -> list[str]:
    """j171 D5: the logged asks (oldest first) by their key (`key_of`, the one rule): those asked twice or more, by
    different asks, the most first then the latest; `N x: <the first's run or why> (NAME, NAME)`, names in the order
    they first asked."""
    groups: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        groups.setdefault(key_of(row['run'], row['why']), []).append(row)
    repeated = sorted((group for group in groups.values() if len(group) >= 2),
                      key=lambda group: (len(group), max(row['at'] for row in group)), reverse=True)
    return [f'{len(group)} x: {group[0]["run"] or group[0]["why"]} ('
            + ', '.join(dict.fromkeys(name(row['session']) for row in group)) + ')'
            for group in repeated[:ASKED_MOST_TOP]]


def _asked_most_since(project: Path, since: datetime) -> list[sqlite3.Row]:
    with _reading(project) as conn:
        return ask_store.asks_logged_since(conn, _stamp(since)) if conn is not None else []


def run_asked_most(root: Path, env: Mapping[str, str], now: datetime, days: int = ASKED_MOST_DAYS,
                   state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`asked-most`: the asks put to the user most in the last `days` days, from the ask log (j171 D5). Reads only:
    any session or subagent may run it."""
    if days < 1:
        raise Refusal('--days takes a whole number of days, 1 or more.')
    project = find_caller(root, env, need_records=False).root
    rows = _asked_most_since(project, now - timedelta(days=days))
    lines = _asked_most(rows, _namer(root, _directory_or_none(root, env, now, state_of)))
    print('\n'.join(lines) if lines else f'Nothing asked twice in {days} days.')
    return 0


def _decided_lines(rows: list[sqlite3.Row], name: Callable[[str], str], first: Sequence[str] = ()) -> list[str]:
    """`## Decided for you`: `first` (lines that go above every other), the taste calls, the rest, each with where;
    then the OK lines as one count by kind."""
    kinds = [next((word for word in OK_WORDS if row['text'].startswith(word)), None) for row in rows]
    listed = sorted((row for row, kind in zip(rows, kinds) if kind is None), key=lambda row: not row['taste'])
    lines = ['All reversible: where names the file or commit that holds each one.'] if first or listed else []
    lines += [*first, *(f'- {_decision_text(row, name(row["session"]))}' for row in listed)]
    counts = [f'{kinds.count(word)} {word.strip()}' for word in OK_WORDS if word in kinds]
    return lines + ([f'- {", ".join(counts)}'] if counts else [])


def _asks_decided(asked: Sequence[sqlite3.Row], decided: Sequence[sqlite3.Row], name: Callable[[str], str]
                  ) -> tuple[list[str], list[sqlite3.Row]]:
    """The asks the coordinator decided, by the answers' own rows (never by a line's text: any chat writes lines), and
    the other decisions. A row's line in the log says the same: left out, found by the moment both were written; the
    taste mark is on that line alone."""
    taste = {(row['at'], row['where_'].partition(' of ')[0]) for row in decided if row['taste']}
    lines = []
    for row in asked:
        option, reason = choice_of(row['words'])
        mark = 'taste: ' if (row['at'], f'ask a{row["ask_id"]}') in taste else ''
        lines.append(f'- {mark}{name(row["session"]) if row["session"] else "?"} a{row["ask_id"]}: {row["question"]} -> {option}. '
                     f'{reason} (decided by the coordinator)')
    moments = {row['at'] for row in asked}
    return lines, [row for row in decided if row['at'] not in moments or ASK_LINE.match(row['text']) is None]


def _digest_text(root: Path, env: Mapping[str, str], now: datetime, project: Path, start: datetime,
                 state_of: Callable[[int, int | None], State] = process_state) -> str:
    since = _stamp(start)
    with _reading(project) as conn:
        done = store.done_jobs_since(conn, since) if conn is not None else []
        decided = store.decisions_since(conn, since) if conn is not None else []
        asked = ask_store.decided_since(conn, since) if conn is not None else []
        asks = store.open_asks(conn) if conn is not None else []
    directory = _directory_or_none(root, env, now, state_of)
    name = _namer(root, directory)
    by_owner: dict[str, list[str]] = {}
    for row in done:
        by_owner.setdefault(row['owner_id'], []).append(f'j{row["id"]} {row["title"]}')
    if directory is not None:
        to_try, waits = _waits_of(read_needs(root, directory, load_session_files(project), now), name)
    else:  # nobody can say who runs: the asks as they stand, no number
        to_try = [f'- {row["why"][len(TRY_PREFIX):].strip()} ({name(row["owner_id"])})' for row in asks
                  if not row['run'] and row['why'].startswith(TRY_PREFIX)]
        waits = [_wait_group_line(group, name) for group in group_rows(
            [row for row in asks if row['run'] or not row['why'].startswith(TRY_PREFIX)])]
    lines = [f'# Digest {now.astimezone():%Y-%m-%d %H:%M}, since {start.astimezone():%Y-%m-%d %H:%M}', '',
             '## Done by session']
    lines += [f'- {name(owner)}: {"; ".join(titles)}' for owner, titles in by_owner.items()] or ['- none']
    lines += ['', '## Decided for you']
    asks_decided, others = _asks_decided(asked, decided, name)
    lines += _decided_lines(others, name, asks_decided) or ['- none']
    lines += ['', '## To try']
    lines += to_try or ['- none']
    lines += ['', '## Waits on you']
    lines += waits or ['- none']
    lines += ['', f'## Asked most ({ASKED_MOST_DAYS} days)']  # j171 D5: back from now, not from the digest's start
    lines += [f'- {line}' for line in _asked_most(_asked_most_since(project, now - timedelta(days=ASKED_MOST_DAYS)),
                                                  name)] or ['- none repeated']
    lines += ['', _week_usage(env, now), f'Mode: {mode_label(project)}']
    return '\n'.join(lines) + '\n'


def _write_digest(folder: Path, now: datetime, text: str) -> Path:
    """The digest under its local minute's name; one already there (same minute) -> `-2`, `-3`, ...: none
    overwritten."""
    refuse_linked(folder)
    folder.mkdir(parents=True, exist_ok=True)
    base = f'{now.astimezone():%Y-%m-%d-%H%M}'
    number = 1
    while True:
        path = folder / (f'{base}.md' if number == 1 else f'{base}-{number}.md')
        try:
            with open(path, 'x', encoding='utf-8', newline='\n') as handle:
                handle.write(text)
            return path
        except FileExistsError:
            number += 1


def run_digest(root: Path, env: Mapping[str, str], now: datetime, since: str | None = None,
               state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`digest`: what the sessions did and decided for the user since `since` (a local date, or `last`: the last
    digest the seat's holder ran, none yet: DECIDED_DAYS back; the default), printed and written to DIGEST_FOLDER. Any caller, any mode; only the
    holder's run moves the mark."""
    caller = find_caller(root, env, need_records=False)
    project = caller.root
    if not (project / AGREEMENT).is_file():
        raise Refusal(NOT_SET_UP)
    with _reading(project) as conn:
        mark = _shown_mark(conn) if conn is not None else None
    start, stood = _digest_start(now, since, mark), _digest_start(now, None, mark)
    text = _digest_text(root, env, now, project, start, state_of)
    path = _write_digest(project / DIGEST_FOLDER, now, text)
    print(text, end='')
    print(f'Saved: {path.relative_to(project).as_posix()}')
    if start <= stood:  # a later start leaves a gap, which a new mark would hide
        _mark_shown_quietly(caller, now, state_of)
    return 0

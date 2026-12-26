"""`board --publish [--loop]`: the session board page and its data, written as the coordinator mod writes them, for a
machine where the mod cannot load (CIDE #7: a Team plan's policy blocks every marketplace). Display only: no wakes,
notices or side-bar requests; the mod stays the main path. The page files are installed beside this script
(skills/sessions/includes.json)."""
from __future__ import annotations

import dataclasses
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_role_lines as role_lines
import sessions_store as store
from sessions_base import (board_line, FILES_DIR, NOT_SET_UP, process_state, RecordsUnavailable, Refusal, _stamp,
                           State)
from sessions_board import board_data
from sessions_coordination import file_lock
from sessions_directory import build_directory, Caller, find_caller
from sessions_files import data_script, load_session_files, write_atomic
from sessions_links import read_own
from sessions_tokens import start_detached_update

PAGE_FILES = ('index.html', 'style.css', 'app.js')  # as the mod's copyPage
TICK = timedelta(minutes=2)  # as the mod's TICK_MS: the page calls data stale past two missed writes
TOKENS_EVERY = timedelta(minutes=60)  # as the mod's TOKENS_EVERY_MS: the token scan started once an hour
BACKOFF_MOST = timedelta(minutes=30)  # longest wait after unexpected errors running (a held file, unreadable records)
BACKOFF_STEPS = 10  # failures counted at most: TICK * 2 ** 10 is past BACKOFF_MOST, and a larger power must not overflow


def page_folder() -> Path:
    return Path(__file__).resolve().parent / 'dashboard'


def _own_text(path: Path) -> str:
    """A file of the sessions folder, where a chat may have laid anything; '': not there, or not to be read."""
    try:
        return read_own(path).decode('utf-8')
    except (OSError, ValueError):
        return ''


def copy_page(source: Path, target: Path) -> list[str]:
    """The page files into the dashboard folder, each only when it differs; the names written."""
    written = []
    for name in PAGE_FILES:
        text = (source / name).read_text(encoding='utf-8')
        if _own_text(target / name) != text:
            write_atomic(target / name, text)
            written.append(name)
    return written


def dashboard_data(board: dict | None, error: str | None, now: datetime, next_in: timedelta = TICK,
                   notices: Sequence[dict] = (), requests: Sequence[dict] = ()) -> dict:
    """The mod's DashboardData (mods/coordinator/hooks/board.ts) with nothing of the mod's own: no usage reading of
    its own (the page reads the board's), no wakes; `notices`, `requests`: a beat's own."""
    return {'board': board, 'error': error, 'usage': {'fiveHour': None, 'sevenDay': None, 'readAt': None},
            'mod': {'writtenAt': _stamp(now), 'nextTickAt': _stamp(now + next_in), 'lastWake': None, 'holdUntil': None,
                    'log': [], 'notices': list(notices), 'requests': list(requests)}}


def read_board(root: Path, caller: Caller, env: Mapping[str, str], now: datetime,
               state_of: Callable[[int, int | None], State]) -> dict:
    directory = build_directory(root, env, now, state_of, caller=caller)
    return board_data(root, caller, directory, load_session_files(caller.root), now, state_of, env)


def _publish(root: Path, env: Mapping[str, str], now: datetime, state_of: Callable[[int, int | None], State],
             source: Path) -> tuple[Path, Path, str | None]:
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    target = caller.root / FILES_DIR / 'dashboard'
    copy_page(source, target)
    board, error = None, None
    try:
        board = read_board(root, caller, env, now, state_of)
    except Refusal as refusal:
        error = str(refusal)
    except store.StoreBusy:  # another writer holds the database: the next tick tries again
        error = 'The sessions database is busy: the board is written again within two minutes.'
    written = write_atomic(target / 'board-data.js', data_script('__BOARD__', dashboard_data(board, error, now)))
    return written, caller.root, error


BOARD_NAME = '__BOARD__'
BOARD_PREFIX = re.compile(r'\s*window\.__BOARD__\s*=\s*')  # both writers' framing: data_script, the mod's dataScript
ROLES_NOT_REFRESHED = 'board: roles not refreshed in the published board ({why}); its next write brings them.'
ROLES_PATCH_LOCK = '_roles-patch.lock'  # in the main tree's sessions folder: one patch computes and writes at a time
ROLES_BUSY = 'roles patch busy'


def _parse_board_data(text: str) -> dict | None:
    """board-data.js as written by either writer (`window.__BOARD__ = <json>;`) -> its object; None when not so."""
    framed = BOARD_PREFIX.match(text)
    if framed is None:
        return None
    try:
        data, end = json.JSONDecoder().raw_decode(text, framed.end())
    except ValueError:
        return None
    return data if isinstance(data, dict) and text[end:].strip() in (';', '') else None


def patch_roles(root: Path, main_tree: Path, env: Mapping[str, str], now: datetime,
                state_of: Callable[[int, int | None], State], caller: Caller | None = None) -> str | None:
    """After a role write commits (once_saved): the main tree's published board-data.js gets fresh `roles` and
    `rolesVersion`, every other field kept as parsed; whole new text, then one atomic replace (write_atomic), so a
    write racing the mod's leaves one writer's whole file. Target = the main tree, never a worktree's folder. No file
    -> None, nothing written; unparsable, an error board (null board) or roles unreadable -> nothing written, the note
    line returned, as for a file that is a link or no plain one; any exception caught here. Not a fenced power: the fence's `publish` is the release publish.
    Roles computed, then the file read, parsed and written, all under ROLES_PATCH_LOCK: a patch whose roles predate
    another verb's commit writes before that verb's patch computes, never after it (R3's race is the mod's alone).
    `caller`: from a program that may not ask who calls, nor start another (Sinter's tool for Codex)."""
    try:
        target = main_tree / FILES_DIR / 'dashboard' / 'board-data.js'
        try:
            read_own(target)  # a link in its place would bring another folder's board in here
        except FileNotFoundError:
            return None
        with file_lock(main_tree / FILES_DIR / ROLES_PATCH_LOCK, ROLES_BUSY):
            main = main_tree if caller is not None else None
            try:
                caller = caller or find_caller(root, env)
            except RecordsUnavailable:  # role lines read unreadable records as such (holders not gone)
                caller = find_caller(root, env, need_records=False)
            if caller.root != main_tree:
                caller = dataclasses.replace(caller, root=main_tree)
            roles = role_lines.board_roles(root, caller, None, now, state_of, env, None, None, main)
            if not roles:
                return ROLES_NOT_REFRESHED.format(why='the roles could not be read')
            data = _parse_board_data(read_own(target).decode('utf-8'))  # read after the compute: newest mod fields
            if data is None:
                return ROLES_NOT_REFRESHED.format(why='its file does not parse')
            board = data.get('board')
            if not isinstance(board, dict):
                return ROLES_NOT_REFRESHED.format(why='it holds an error, no board')
            write_atomic(target, data_script(BOARD_NAME, {**data, 'board': {**board, **roles}}))
            return None
    except Refusal:  # the lock stayed held: another role write is refreshing them
        return ROLES_NOT_REFRESHED.format(why='another role write held them too long')
    except Exception as failure:  # noqa: BLE001 - after a saved role write: the verb's result stands
        return ROLES_NOT_REFRESHED.format(why=type(failure).__name__)


def _start_token_scan(root: Path) -> None:
    """`tokens --update --detach --if-older 60`: never blocks or breaks the loop; a failure is one line."""
    try:
        started = start_detached_update(root, 60)
    except Exception as failure:  # noqa: BLE001 - the board matters more than the token scan
        print(f'  tokens: the token scan could not start: {failure}')
        return
    if not started:
        print('  tokens: the token scan could not start.')


def run_publish(root: Path, env: Mapping[str, str], now: datetime, loop: bool = False,
                state_of: Callable[[int, int | None], State] = process_state,
                sleep: Callable[[float], None] = time.sleep,
                clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> int:
    """`board --publish`: the page and board-data.js once; with `--loop`, again every two minutes until stopped (run
    it as a background command in the coordinator's session, so it ends with that session), and the token scan
    started detached once an hour, as the mod's tick does (it returns at once; a start that fails is skipped). The
    first write is strict; in the loop an unexpected error is one `board:` line and a longer wait, and only an
    interrupt ends it."""
    source = page_folder()
    if not all((source / name).is_file() for name in PAGE_FILES):
        raise Refusal(f'The board page is not installed beside sessions.py ({source.as_posix()}): run '
                      '"python sinter.py install --machine <name> --apply" from Sinter.')
    path, project, error = _publish(root, env, now, state_of, source)
    print(f'Board written to {path.as_posix()}' + (' every two minutes until stopped.' if loop else '.'))
    print(board_line(project))
    if error:
        print(f'  board: {error}')
    tokens_at: datetime | None = None
    failures = 0  # unexpected errors running: each doubles the wait, at most BACKOFF_MOST
    try:
        while loop:
            sleep(min(TICK * 2 ** failures, BACKOFF_MOST).total_seconds())
            said = error
            at = clock()
            try:
                path, _, error = _publish(root, env, at, state_of, source)
                failures = 0
            except Exception as failure:  # noqa: BLE001 - a background loop nobody watches: say it, carry on
                failures = min(failures + 1, BACKOFF_STEPS)  # bounded: 2 ** failures must not overflow a timedelta
                error = str(failure) or type(failure).__name__
            if error != said:
                print(f'  board: {error}' if error else '  board: readable again.')
            if tokens_at is None or at - tokens_at >= TOKENS_EVERY:
                tokens_at = at  # marked first: a start that fails waits the hour, as the mod's
                _start_token_scan(root)
    except KeyboardInterrupt:
        pass
    return 0

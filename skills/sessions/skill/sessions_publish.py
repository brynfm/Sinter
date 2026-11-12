"""`board --publish [--loop]`: the session board page and its data, written as the coordinator mod writes them, for a
machine where the mod cannot load (CIDE #7: a Team plan's policy blocks every marketplace). Display only: no wakes,
notices or side-bar requests; the mod stays the main path. The page files are installed beside this script
(skills/sessions/includes.json)."""
from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_store as store
from sessions_base import FILES_DIR, NOT_SET_UP, process_state, Refusal, _stamp, State
from sessions_board import board_data
from sessions_directory import build_directory, find_caller
from sessions_files import load_session_files, write_atomic
from sessions_tokens import start_detached_update

PAGE_FILES = ('index.html', 'style.css', 'app.js')  # as the mod's copyPage
TICK = timedelta(minutes=2)  # as the mod's TICK_MS: the page calls data stale past two missed writes
TOKENS_EVERY = timedelta(minutes=60)  # as the mod's TOKENS_EVERY_MS: the token scan started once an hour
BACKOFF_MOST = timedelta(minutes=30)  # longest wait after unexpected errors running (a held file, unreadable records)
BACKOFF_STEPS = 10  # failures counted at most: TICK * 2 ** 10 is past BACKOFF_MOST, and a larger power must not overflow


def page_folder() -> Path:
    return Path(__file__).resolve().parent / 'dashboard'


def copy_page(source: Path, target: Path) -> list[str]:
    """The page files into the dashboard folder, each only when it differs; the names written."""
    written = []
    for name in PAGE_FILES:
        text = (source / name).read_text(encoding='utf-8')
        old = target / name
        if not old.is_file() or old.read_text(encoding='utf-8') != text:
            write_atomic(old, text)
            written.append(name)
    return written


def dashboard_data(board: dict | None, error: str | None, now: datetime) -> dict:
    """The mod's DashboardData (mods/coordinator/hooks/board.ts) with nothing of the mod's own: no usage reading of
    its own (the page reads the board's), no wakes, notices or requests."""
    return {'board': board, 'error': error, 'usage': {'fiveHour': None, 'sevenDay': None, 'readAt': None},
            'mod': {'writtenAt': _stamp(now), 'nextTickAt': _stamp(now + TICK), 'lastWake': None, 'holdUntil': None,
                    'log': [], 'notices': [], 'requests': []}}


def data_script(data: dict) -> str:
    """The data file a `file://` page loads with a script tag; `</` escaped so no text closes the script early."""
    return f"window.__BOARD__ = {json.dumps(data, ensure_ascii=False).replace('</', '<' + chr(92) + '/')};\n"


def _publish(root: Path, env: Mapping[str, str], now: datetime, state_of: Callable[[int, int | None], State],
             source: Path) -> tuple[Path, str | None]:
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    target = caller.root / FILES_DIR / 'dashboard'
    copy_page(source, target)
    board, error = None, None
    try:
        directory = build_directory(root, env, now, state_of, caller=caller)
        board = board_data(root, caller, directory, load_session_files(caller.root), now, state_of)
    except Refusal as refusal:
        error = str(refusal)
    except store.StoreBusy:  # another writer holds the database: the next tick tries again
        error = 'The sessions database is busy: the board is written again within two minutes.'
    return write_atomic(target / 'board-data.js', data_script(dashboard_data(board, error, now))), error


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
                      '"python cide.py install --machine <name> --apply" from CIDE.')
    path, error = _publish(root, env, now, state_of, source)
    print(f'Board written to {path.as_posix()}' + (' every two minutes until stopped.' if loop else '.'))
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
                path, error = _publish(root, env, at, state_of, source)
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

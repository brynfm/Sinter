"""`restore` (j68 D8): an autonomous project's sessions, opened again after a restart from the coordinator mod's live
list; `--task` the logon task that runs it. Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import harness_table
from program_lookup import find_program
from sessions_base import FILES_DIR, _parse_moment, process_state, record_state, Refusal, State
from sessions_harness import table_refusal
from sessions_files import merge_lookup
from sessions_directory import find_caller, merged_target_name, _terminal_caller
from sessions_mode import AUTONOMOUS, read_mode
from sessions_opened_store import in_terminal_tab
import sessions_routes

# the coordinator mod's list of the project's running sessions (steps.ts writeLiveList)
LIVE_LIST = FILES_DIR / 'live.json'
RESTORE_URI = 'vscode://anthropic.claude-code/open?session='  # the extension opens that session (2.1.322)
ID_NOT_USABLE = 'id not usable'  # the harness table's Claude id pattern refuses it: not opened
CREATE_NEW_CONSOLE = getattr(subprocess, 'CREATE_NEW_CONSOLE', 0x00000010)  # Windows: `claude --resume` in its own window
RESTORE_GAP_SECONDS = 3
RESTORE_STALE = timedelta(hours=24)
RESTORE_SKEW = timedelta(minutes=5)  # a row stamped later than this ahead of now is not fresh (final review I2)
_SESSION_ID = re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')
RESTORE_TASK_WAIT_SECONDS = 60  # restore --at-logon: VS Code starts, the extension loads, then restore
RESTORE_OPEN_TIMEOUT_SECONDS = 30  # a `code` that blocks (first-run dialog, broken wrapper) never hangs restore
RESTORE_LOGON_OPEN_TIMEOUT_SECONDS = 120  # --at-logon's `code .`: a cold start at logon (disk, AV busy) is slow
RESTORE_TASK_LIMIT = 261  # schtasks' cap on the /TR text
RESTORE_SCRIPT = str(Path(__file__).with_name('sessions.py').resolve())  # the logon task's script
RESTORE_PYTHON = sys.executable or 'python'  # the logon task's python (Windows task): the task's PATH may not find ours
_CMD_SPECIAL = '&^%"'  # cmd.exe reads these in a path as its own: the task's command would break
_ACCOUNT_DIR = re.compile(r'\.claude-([a-z0-9]{1,16})')  # sinterlib/account_window.py's rule, D9 (no import: standalone)
NOTHING_LISTED = f'restore: no live list ({LIVE_LIST.as_posix()}): nothing to open'
LIST_BROKEN = f'restore: the list of running chats ({LIVE_LIST.as_posix()}) cannot be read'
OPEN_YOURSELF = "Nothing was opened: open this project's chats yourself, from Claude Code's own list in VS Code."
ATTENDED_RESTORE = 'attended: opens nothing; open them from the list or switch the project to autonomous'
TASK_NOT_BUILT = 'restore --task: not built on this system'
TASK_PRINTED = 'Run that in your own terminal: restore printed it and ran nothing.'
AUTO_LOGON = ('The task runs at your logon: after a restart nothing opens until you log on; auto-logon is your own '
              'security choice.')


def _is_windows() -> bool:
    return sys.platform == 'win32'


def _live_list(project: Path) -> list[dict[str, object]] | None:
    """live.json's rows whose id is a session id, in its order; None when missing or holding none. Raises OSError or
    ValueError when it is there and cannot be read: never "no list". Any other id is skipped (final review I2): `code`
    is a .cmd shim run through cmd.exe, where `&` in an argument runs a command."""
    try:
        text = (project / LIVE_LIST).read_text(encoding='utf-8')
    except FileNotFoundError:
        return None
    parsed = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError('it holds no list')
    rows = []
    for row in parsed:
        if not isinstance(row, dict):
            continue
        if isinstance(row.get('id'), str) and _SESSION_ID.fullmatch(row['id']):
            rows.append(row)
        else:
            print('not a session id: skipped')
    return rows or None


def _restore_label(row: Mapping[str, object]) -> str:
    short = str(row['id'])[:8]
    name = row.get('name')
    label = f'{name} ({short})' if isinstance(name, str) and name else short
    return f'{label}, coordinator' if row.get('coordinator') is True else label


def _account_name(env: Mapping[str, str]) -> str | None:
    """The second account's name when CLAUDE_CONFIG_DIR is its `.claude-<name>` (D9), else None."""
    last = re.split(r'[\\/]', env.get('CLAUDE_CONFIG_DIR', '').rstrip('\\/'))[-1]
    named = _ACCOUNT_DIR.fullmatch(last)
    return None if named is None else named.group(1)


def _account_window(env: Mapping[str, str]) -> list[str]:
    """`--user-data-dir <APPDATA>\\Code-<name>` for a second account (_account_name): its sessions live in that VS Code
    instance. Else nothing."""
    name = _account_name(env)
    if name is None:
        return []
    appdata = env.get('APPDATA', '')
    if not appdata:
        raise Refusal(f'CLAUDE_CONFIG_DIR names account {name}, and APPDATA is not set: its VS Code '
                      f'window (--user-data-dir <APPDATA>\\Code-{name}) cannot be named.')
    return ['--user-data-dir', f'{appdata.rstrip(chr(92))}\\Code-{name}']


def _open_in_code(command: list[str], cwd: Path, timeout: float = RESTORE_OPEN_TIMEOUT_SECONDS) -> int:
    """Runs `code ...` in `cwd`: find_program finds code.cmd on Windows, so no shell. Review M2: a `code` that blocks
    raises subprocess.TimeoutExpired after `timeout` seconds."""
    found = find_program(command[0])
    if found is None:
        raise OSError(f'{command[0]} is not on PATH')
    return subprocess.run([found, *command[1:]], check=False, timeout=timeout,
                          cwd=cwd).returncode


def _open_failure(open_one: Callable[[list[str], Path], int], command: list[str], cwd: Path) -> str:
    """Why `command` did not open; '' when it did."""
    try:
        exit_code = open_one(command, cwd)
    except subprocess.TimeoutExpired as error:  # a SubprocessError, not an OSError
        return f'timed out after {error.timeout:g} s'
    except OSError as error:
        return str(error)
    return '' if exit_code == 0 else f'code exited {exit_code}'


def _resume_in_console(command: list[str], cwd: Path) -> int:
    """j347 D2 (Windows): starts `claude --resume <id>` in a new console window in `cwd`; waits for nothing."""
    found = find_program(command[0])
    if found is None:
        raise OSError(f'{command[0]} is not on PATH')
    subprocess.Popen([found, *command[1:]], cwd=cwd, creationflags=CREATE_NEW_CONSOLE)
    return 0


def _route_check(env: Mapping[str, str], now: datetime, record: bool) -> Callable[[], sessions_routes.Check]:
    return lambda: sessions_routes.current(env, Path.home(), now, record=record)


def _by_link(check: Callable[[], sessions_routes.Check]) -> bool:
    """j347 D2: whether restore opens by the link; False when the installed Claude Code lacks it. No extension found:
    the link, as before, said in one line."""
    try:
        found = check()
    except OSError as error:  # the record could not be written: the link, as before
        print(f'Claude Code route check failed ({error}): opening by link as before')
        return True
    if found.routes is None:
        print(f'Claude Code extension not found in {found.folder.as_posix()}: opening by link as before')
        return True
    if not found.routes.open_link:
        print(f'Claude Code {found.routes.version} has no open link: each session opens by claude --resume in a '
              f'terminal')
        return False
    return True


def _shown(command: list[str]) -> str:
    return ' '.join(f'"{part}"' if ' ' in part else part for part in command)


def _restore_task(project: Path, env: Mapping[str, str], task: str) -> int:
    """Prints the Windows logon task's command (on) or its delete (off); runs neither. The task runs
    `restore --at-logon` (review I3: one quoted python call, no cmd.exe wait). A second account (review I2): its
    CLAUDE_CONFIG_DIR set inside the cmd /c (the task's process has none), its own task name. Refuses a command
    schtasks would cap or cmd.exe would break (review M1)."""
    if not _is_windows():
        print(TASK_NOT_BUILT)
        return 1
    account = _account_name(env)
    name = f'Sinter restore {project.name}' + (f' ({account})' if account else '')
    if task == 'off':
        print(f'schtasks /Delete /TN "{name}" /F')
        print(TASK_PRINTED)
        return 0
    config = env.get('CLAUDE_CONFIG_DIR', '').rstrip('\\/') if account else ''
    paths = [path for path in (config, str(project), RESTORE_PYTHON, RESTORE_SCRIPT) if path]
    bad = next((path for path in paths if any(char in path for char in _CMD_SPECIAL)), None)
    if bad is not None:
        print(f'restore --task: {bad} holds one of & ^ % " which cmd.exe reads as its own, so the task would break: '
              f'move it to a path without them')
        return 1
    setting = f'set CLAUDE_CONFIG_DIR={config}&& ' if account else ''
    run = f'cmd /c {setting}cd /d "{project}" && "{RESTORE_PYTHON}" "{RESTORE_SCRIPT}" restore --at-logon'
    if len(run) > RESTORE_TASK_LIMIT:
        print(f"restore --task: the task's command is {len(run)} characters, over the {RESTORE_TASK_LIMIT} schtasks "
              f'allows: move the project or Sinter to a shorter path')
        return 1
    print('Run in cmd.exe (not PowerShell):')
    escaped = run.replace('"', '\\"')
    print(f'schtasks /Create /TN "{name}" /SC ONLOGON /RL LIMITED /F /TR "{escaped}"')
    print(TASK_PRINTED)
    print(AUTO_LOGON)
    return 0


def run_restore(root: Path, env: Mapping[str, str], now: datetime, dry_run: bool, task: str | None,
                opener: Callable[[list[str], Path], int] | None = None,
                sleeper: Callable[[float], None] = time.sleep,
                state_of: Callable[[int, int | None], State] = process_state, at_logon: bool = False,
                routes_of: Callable[[], sessions_routes.Check] | None = None,
                resumer: Callable[[list[str], Path], int] | None = None) -> int:
    """`restore` (j68 D8), the user's terminal or the logon task only: reopens the sessions on the coordinator mod's
    live list that are not running, each by `code --open-url vscode://anthropic.claude-code/open?session=<id>`
    (j347 D2: by `claude --resume <id>` in a console when the installed Claude Code lacks that link, `routes_of`),
    coordinator last, RESTORE_GAP_SECONDS apart. Attended: prints the list, opens nothing. A row older than
    RESTORE_STALE (re-review N1: each row's own `at`) is listed, not opened; none younger: dry run only. `task`: prints the logon task's commands.
    `at_logon` (the task's own run): first `code .` in the project (its account's window), RESTORE_TASK_WAIT_SECONDS
    for the extension to load, then as above. `code` is stopped after RESTORE_LOGON_OPEN_TIMEOUT_SECONDS for that
    window, RESTORE_OPEN_TIMEOUT_SECONDS for each session.
    A reopened session is idle: nothing here wakes it. The coordinator, opened last, wakes work as it does each day
    (the cold guard files a peer's model send; the coordinator mod's send goes). Exit 1 when any open failed."""
    project = _terminal_caller(root, env)
    if task is not None:
        return _restore_task(project, env, task)
    open_one = opener or _open_in_code
    window_failed = 0
    if at_logon:
        window = ['code', *_account_window(env), '.']
        if dry_run:
            print(f'would open VS Code: {_shown(window)}')
        else:
            why = _open_failure(opener or _open_window, window, project)
            if why:
                window_failed = 1
                print(f'VS Code did not open: {why}')
            sleeper(RESTORE_TASK_WAIT_SECONDS)
    openers = Openers(open_one, resumer or _resume_in_console, routes_of or _route_check(env, now, not dry_run))
    return max(window_failed, _reopen(root, env, project, now, dry_run, openers, sleeper, state_of))


class Openers(NamedTuple):
    """How a session opens: `code` by link, `claude --resume` in a console, and the route check choosing between."""
    by_link: Callable[[list[str], Path], int]
    by_resume: Callable[[list[str], Path], int]
    routes_of: Callable[[], sessions_routes.Check]


def _open_window(command: list[str], cwd: Path) -> int:
    return _open_in_code(command, cwd, RESTORE_LOGON_OPEN_TIMEOUT_SECONDS)


def _within_a_day(row: Mapping[str, object], now: datetime) -> bool:
    at = row.get('at')
    stamp = _parse_moment(at) if isinstance(at, str) else None
    return stamp is not None and now - stamp <= RESTORE_STALE and stamp - now <= RESTORE_SKEW


def _name_and_short_id(row: Mapping[str, object]) -> str:
    name = row.get('name')
    short = str(row['id'])[:8]
    return f'{name} {short}' if isinstance(name, str) and name else short


def _console_argv(session_id: str) -> list[str] | None:
    """The table's Claude resume argv (spec D4); None when the table refuses the id (live.json's check admits
    upper-case hex, the table's pattern does not). No fallback argv. A damaged table: Refusal, before any open."""
    try:
        return harness_table.resume_argv('claude', session_id)
    except ValueError:
        return None
    except harness_table.HarnessTableError as damaged:
        raise table_refusal(damaged) from None


def _reopen(root: Path, env: Mapping[str, str], project: Path, now: datetime, dry_run: bool,
            openers: Openers, sleeper: Callable[[float], None],
            state_of: Callable[[int, int | None], State]) -> int:
    """run_restore's reopening of the live list's sessions; 1 when any open failed."""
    try:
        rows = _live_list(project)
    except (OSError, ValueError) as broken:
        print(f'{LIST_BROKEN} ({broken}). {OPEN_YOURSELF}')
        return 1
    if rows is None:
        print(NOTHING_LISTED)
        return 0
    records = find_caller(root, env, need_records=False).records
    running = {record.session_id for record in records if record_state(record, state_of) != State.GONE}
    merged = merge_lookup(project).ids  # a merged source never comes back (j219 R9)
    in_tab = in_terminal_tab(project, [str(row['id']) for row in rows])  # j404: VS Code revives its terminal
    waiting = []
    for row in rows:
        if row['id'] in running:
            print(f'{_restore_label(row)}: running already, skipped')
        elif str(row['id']) in in_tab:
            print(f'{_restore_label(row)}: opened in a VS Code terminal tab, which brings it back: skipped')
        elif str(row['id']) in merged:
            target = merged_target_name(root, project, merged[str(row['id'])])
            print(f'{_restore_label(row)}: merged into {target}, skipped')
        else:
            waiting.append(row)
    waiting = ([row for row in waiting if row.get('coordinator') is not True]
               + [row for row in waiting if row.get('coordinator') is True])
    if not waiting:
        print('restore: nothing to open')
        return 0
    if read_mode(project) != AUTONOMOUS:
        for row in waiting:
            print(_restore_label(row))
        print(ATTENDED_RESTORE)
        return 0
    # Each row's own stamp (re-review N1): the mod keeps rows not yet back after a reboot with their old `at`, so a
    # fresh coordinator row never makes a weekend-old session's row fresh.
    young = [row for row in waiting if _within_a_day(row, now)]
    if not young:
        print('list older than 24 h: dry run only')
        dry_run = True
    else:
        for row in waiting:
            if row not in young:
                print(f'older than 24 h: not opened: {_name_and_short_id(row)}')
        waiting = young
    extra = _account_window(env)
    by_link = _by_link(openers.routes_of)
    failed = False
    for index, row in enumerate(waiting):
        command = (['code', *extra, '--open-url', f'{RESTORE_URI}{row["id"]}'] if by_link
                   else _console_argv(str(row['id'])))
        if command is None:
            failed = True
            print(f'{_restore_label(row)} did not open: {ID_NOT_USABLE}')
            continue
        where = '' if by_link else ' in a terminal'
        if dry_run:
            print(f'would open {_restore_label(row)}{where}: {_shown(command)}')
            continue
        if not by_link and not _is_windows():  # no terminal launched elsewhere: the user runs it
            print(f'{_restore_label(row)}: in {project}, run: {_shown(command)}')
            continue
        if index:
            sleeper(RESTORE_GAP_SECONDS)
        why = _open_failure(openers.by_link if by_link else openers.by_resume, command, project)
        if why:
            failed = True
            print(f'{_restore_label(row)} did not open: {why}')
        else:
            print(f'opened {_restore_label(row)}{where}')
    return 1 if failed else 0

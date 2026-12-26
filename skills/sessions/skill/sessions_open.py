"""`open` (j404): a session opens a new interactive Claude Code session itself: named, briefed, on a model the rule
allows, listed under its opener. The row is written before the spawn (name check and write in one write transaction,
committed first: the terminal's `launch` reads it). Routes in order: D, a VS Code terminal tab, B, a new console window
(Windows), else manual steps. The terminal runs `sessions.py launch <uuid>` (sessions_launch), which starts Claude Code.

Route D, this side of the handshake (the Sinter extension's: mods/sinter-extension/openrequests.ts): only under VS
Code with the project's board held. `open-<uuid>.json` ({uuid, name, cwd, at, env}) written whole in the board folder;
the extension claims it by rename (`.claimed`), answers `.started` (pid) or `.failed` (why). No claim in
OPEN_CLAIM_SECONDS -> withdrawn by this side's own rename (`.withdrawn`); only a won rename falls through to B. Claimed
-> `.started`/`.failed` awaited OPEN_WAIT_SECONDS, never B after. Markers read are deleted; those left past every
window (OPEN_MARKER_SECONDS) are swept on each open.

Spec: docs/2026-12-09-j404-coordinator-opens-sessions-spec.md, Design (open, routes). No subagent check here: the
coordinator mod's tool refuses open from a subagent. Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from types import MappingProxyType
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

import sessions_opened_store as opened
import sessions_store as store
from sessions_base import board_page, command_word, NOT_SET_UP, process_state, read_text_file, Refusal, _stamp, State
from sessions_directory import build_directory, Caller, find_caller, _mine
from sessions_files import _reading, _writing, load_session_files, write_atomic
from sessions_launch import (brief_copy, child_env, env_delta, launch_argv, manual_steps, model_allowed, MODEL_RULE)
from sessions_links import linked_folder
from sessions_pi_job import BREAKAWAY, BREAKAWAY_FROM_JOB, job_stance, TRAPPED
from sessions_relayed import is_user_press, TAKEN_NAME

CREATE_NEW_CONSOLE = getattr(subprocess, 'CREATE_NEW_CONSOLE', 0x00000010)
STARTED, FAILED, CANNOT, UNCLAIMED, DID_NOT_START = 'started', 'failed', 'cannot', 'unclaimed', 'did not start'
HARNESSES = ('claude',)
FIRST_ROUTE = 'console'  # the row's route until route D says it started the session ('vscode')
WHERE = {'vscode': 'a VS Code terminal tab', 'console': 'a new console window'}
# Route D's waits. Source of truth; openrequests.ts copies OPEN_WAIT_SECONDS (a test pins it). Claim > the extension's
# POLL_MS; claim + wait + withdraw retries < 60 s, the coordinator mod's tool limit (register.ts runSessions).
OPEN_CLAIM_SECONDS = 10
OPEN_WAIT_SECONDS = 30
OPEN_POLL_SECONDS = 0.25
WITHDRAW_TRIES = 5  # the withdraw rename, on an error other than not found (Windows: a reader holds the file)
WITHDRAW_RETRY_SECONDS = 0.1
OPEN_MARKER_SECONDS = OPEN_CLAIM_SECONDS + OPEN_WAIT_SECONDS + 60  # older: no opener or window reads it again
_MARKER = re.compile(r'open-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
                     r'\.(?:json|claimed|started|failed|withdrawn)(?:\.[^.]+\.tmp)?', re.IGNORECASE)
VSCODE_MARKERS = (('CLAUDE_CODE_ENTRYPOINT', 'claude-vscode'), ('TERM_PROGRAM', 'vscode'))  # panel; its terminal


class Runner(Protocol):
    """The routes. vscode: STARTED, FAILED, UNCLAIMED or DID_NOT_START; console: STARTED, FAILED or CANNOT."""

    def vscode(self, request: dict) -> str: ...

    def console(self, argv: list[str], cwd: Path, env: dict[str, str]) -> str: ...


@dataclasses.dataclass(frozen=True)
class Waits:
    """Route D's time and rename: the tests' seams. `clock` times the waits; `wall` ages a marker by its mtime."""
    clock: Callable[[], float] = time.monotonic
    wall: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    rename: Callable[[Path, Path], None] = os.rename


class SystemRunner:
    """The routes for real. vscode: route D's handshake (module doc), UNCLAIMED at once when this process is not under
    VS Code or the project holds no board; old markers swept either way. console: Popen in a new console window
    (sessions_restore._resume_in_console's way), out of the opener's Job Object when that job allows it; CANNOT when
    it keeps its children, or not on Windows. `env`: the opener's."""

    def __init__(self, stance: Callable[[], str] = job_stance, popen: Callable[..., Any] = subprocess.Popen,
                 windows: bool | None = None, *, env: Mapping[str, str] | None = None,
                 waits: Waits | None = None) -> None:
        self.stance, self.popen = stance, popen
        self.windows = sys.platform == 'win32' if windows is None else windows
        self.env = os.environ if env is None else env
        self.waits = Waits() if waits is None else waits

    def vscode(self, request: dict) -> str:
        page = board_page(Path(request['cwd']))
        if not page.is_file():
            return UNCLAIMED
        sweep_markers(page.parent, self.waits.wall())
        if not under_vscode(self.env):
            return UNCLAIMED
        return ask_vscode(page.parent, request, self.waits)

    def console(self, argv: list[str], cwd: Path, env: dict[str, str]) -> str:
        if not self.windows:
            return CANNOT
        stance = self.stance()
        if stance == TRAPPED:
            return CANNOT
        try:
            self.popen(argv, cwd=cwd, env=env,
                       creationflags=CREATE_NEW_CONSOLE | (BREAKAWAY_FROM_JOB if stance == BREAKAWAY else 0))
        except OSError:
            return FAILED
        return STARTED


def under_vscode(env: Mapping[str, str]) -> bool:
    """This process runs in VS Code: the Claude Code panel's session, or a CLI in its terminal."""
    return any(env.get(name) == value for name, value in VSCODE_MARKERS)


def ask_vscode(folder: Path, request: Mapping[str, Any], waits: Waits) -> str:
    """Route D's handshake in board folder `folder` (module doc): STARTED, FAILED, UNCLAIMED (withdrawn: no window
    holds it now) or DID_NOT_START (claimed, no answer)."""
    uuid = str(request['uuid'])
    asked = folder / f'open-{uuid}.json'
    try:
        write_atomic(asked, json.dumps(dict(request)))
    except (OSError, Refusal):
        if not _present(asked):  # never out: no window can take it
            return UNCLAIMED
    deadline = waits.clock() + OPEN_CLAIM_SECONDS
    while waits.clock() < deadline:
        if not _present(asked):
            return _answer(folder, uuid, waits)
        waits.sleep(OPEN_POLL_SECONDS)
    if _withdrawn(asked, folder / f'open-{uuid}.withdrawn', waits):
        return UNCLAIMED
    return _answer(folder, uuid, waits)


def _present(path: Path) -> bool:
    """`path` exists; an error other than not found: unsure, so still there (a claim is never assumed)."""
    try:
        os.stat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _withdrawn(asked: Path, withdrawn: Path, waits: Waits) -> bool:
    """The withdraw: True when this rename won (the request is gone: no window takes it; the marker deleted). Not
    found: the extension claimed it. Any other error, retried WITHDRAW_TRIES times, then lost too: its answer is
    awaited, never a second open."""
    for attempt in range(WITHDRAW_TRIES):
        if attempt:
            waits.sleep(WITHDRAW_RETRY_SECONDS)
        try:
            waits.rename(asked, withdrawn)
        except FileNotFoundError:
            return False
        except OSError:
            continue
        with contextlib.suppress(OSError):
            withdrawn.unlink()
        return True
    return False


def _answer(folder: Path, uuid: str, waits: Waits) -> str:
    """The claimed request's answer within OPEN_WAIT_SECONDS: STARTED, FAILED, else DID_NOT_START."""
    deadline = waits.clock() + OPEN_WAIT_SECONDS
    while True:
        for ending, answer in (('started', STARTED), ('failed', FAILED)):
            if _taken(folder / f'open-{uuid}.{ending}') is not None:
                return answer
        if waits.clock() >= deadline:
            return DID_NOT_START
        waits.sleep(OPEN_POLL_SECONDS)


def _taken(marker: Path) -> str | None:
    """A marker's text, the marker deleted once read; None when absent or not readable yet (the next poll looks
    again)."""
    try:
        text = marker.read_text(encoding='utf-8')
    except OSError:
        return None
    with contextlib.suppress(OSError):
        marker.unlink()
    return text


def sweep_markers(folder: Path, now: float) -> list[str]:
    """Route D's files in board folder `folder` older than OPEN_MARKER_SECONDS at `now` (epoch seconds, against each
    mtime): requests, claims, answers, withdrawals and their temp files, left by a run that ended early or a terminal
    whose process id never came. Deleted; their names returned. Younger ones, and every other file, untouched."""
    if linked_folder(folder) is not None:
        return []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    swept = []
    for name in names:
        if not _MARKER.fullmatch(name):
            continue
        path = folder / name
        try:
            if now - path.stat().st_mtime > OPEN_MARKER_SECONDS:
                path.unlink()
                swept.append(name)
        except OSError:
            continue  # gone meanwhile, or held: the next open tries again
    return swept


def _command_line(argv: list[str]) -> str:
    return subprocess.list2cmdline(argv) if sys.platform == 'win32' else shlex.join(argv)


def _refused(why: str) -> tuple[int, str]:
    return 1, f'open: refused: {why}'


def _checked(name: str, brief_file: Path, model: str, running: Mapping[str, str | None],
             closed: Mapping[str, str] = MappingProxyType({})) -> tuple[str, str]:
    """The brief's text, or why open refuses (then the text is ''). `closed`: the project's closed, not forgotten
    sessions' names -> their ids (j427: a second row of the name would show beside the closed one)."""
    if not name:
        return '', 'the session needs a name (--name).'
    if is_user_press(name):
        return '', TAKEN_NAME.format(name=name) + '.'
    try:
        brief = read_text_file(brief_file)
    except (OSError, Refusal) as error:
        return '', f'could not read the brief {brief_file} ({error}).'
    if not brief.strip():
        return '', f'the brief {brief_file} is empty.'
    if not model_allowed(model):
        return '', f'model {model!r} is outside the model rule ({MODEL_RULE}).'
    if any((held or '').strip().casefold() == name.casefold() for held in running.values()):
        return '', f'a running session is called {name}: pick another name.'
    twin = next((session_id for held, session_id in closed.items() if held.strip().casefold() == name.casefold()), None)
    if twin is not None:  # spec G4: name prose; the command apart, a bare name, else the full id (no pools here)
        return '', (f'{name} is a closed session: reopen it from the board, or free the name first:\n'
                    f'  sessions.py forget {command_word(name, twin)}')
    return brief, ''


def _opened_text(name: str, uuid: str, route: str, copy: Path, caller_key: int | None) -> str:
    under = 'under this session' if caller_key is not None else 'at the top level'
    return (f'Opened {name}, id {uuid}, in {WHERE[route]}.\n'
            f'Board: {name} shows as opening {under} until its first register.\n'
            f'Brief: {copy.as_posix()}')


def open_session(project: Path, name: str, brief_file: Path, model: str, caller_key: int | None, runner: Runner,
                 dry_run: bool, *, env: Mapping[str, str] | None = None,
                 running: Mapping[str, str | None] | None = None, now: datetime | None = None,
                 python: str = sys.executable, unsure: bool = False,
                 closed: Mapping[str, str] = MappingProxyType({})) -> tuple[int, str]:
    """Opens session `name` in `project` with `brief_file` on `model`, its row's parent `caller_key`: (exit code, text
    to print). `running`: the project's running conversation ids -> their names; `unsure`: some session records
    unread, so every running opened session's name stays held (review M3); `closed`: closed sessions' names, refused
    as running ones are, dry run too. Exit 0: started, or cannot start
    (text's first line `manual:`, the row kept for `launch`); 1: refused (nothing written), failed (row deleted,
    `manual:`), or route D's terminal did not start."""
    env = os.environ if env is None else env
    running = {} if running is None else running
    name, model = name.strip(), model.strip().lower()
    brief, refusal = _checked(name, brief_file, model, running, closed)
    if refusal:
        return _refused(refusal)
    uuid, stamp = str(uuid4()), _stamp(now or datetime.now(timezone.utc))
    argv, copy = launch_argv(project, uuid, python), brief_copy(project, uuid)
    if dry_run:
        return 0, '\n'.join((
            'dry run: nothing written, nothing started.',
            'route: a VS Code terminal tab when the extension takes the request, else a new console window '
            '(Windows), else manual steps',
            f'argv: {_command_line(argv)}',
            f'row: {name}, id {uuid}, model {model}, parent row {caller_key or "none"}, opening, route {FIRST_ROUTE}',
            f'brief: {copy.as_posix()}, copied from {brief_file}'))
    write_atomic(copy, brief)
    try:
        with _writing(project) as conn:
            key = opened.record_opening(conn, uuid, name, caller_key, FIRST_ROUTE, model, stamp, running.keys(),
                                        unsure=unsure, cwd=str(project))
    except opened.NameTaken:
        copy.unlink(missing_ok=True)
        return _refused(f'{name} is taken: an opened session opening or running holds it; pick another name.')
    except BaseException:
        copy.unlink(missing_ok=True)
        raise
    return _spawn(project, name, uuid, key, caller_key, runner, argv, copy, env, stamp)


def _spawn(project: Path, name: str, uuid: str, key: int, caller_key: int | None, runner: Runner, argv: list[str],
           copy: Path, env: Mapping[str, str], stamp: str) -> tuple[int, str]:
    """Route D, then B; their answers as open_session's. The row reads route 'vscode' before route D's request
    can be out (review I1): a terminal that starts after did not start, or after the opener died, is restore's and
    the board's route D session; back to 'console' only when no window holds the request (UNCLAIMED)."""
    with _writing(project) as conn:
        opened.set_route(conn, key, 'vscode')
    answer = runner.vscode({'uuid': uuid, 'name': name, 'cwd': str(project), 'at': stamp, 'env': env_delta(env)})
    if answer == UNCLAIMED:
        with _writing(project) as conn:
            opened.set_route(conn, key, FIRST_ROUTE)
    if answer == STARTED:
        return 0, _opened_text(name, uuid, 'vscode', copy, caller_key)
    if answer == DID_NOT_START:
        return 1, (f'{name} did not start: VS Code took the request ({uuid}) but its terminal never said it started; '
                   f'nothing else opened. Once {opened.OPEN_START_MINUTES} minutes pass with no register, this frees '
                   f'the name:\n  sessions.py forget {command_word(name, uuid)}')  # whole id: no pool here
    if answer != FAILED:
        answer = runner.console(argv, project, child_env(env))
    if answer == STARTED:
        return 0, _opened_text(name, uuid, 'console', copy, caller_key)
    if answer == CANNOT:
        return 0, (f'manual: this shell cannot open a console window (not Windows, or its Job Object keeps its '
                   f'children), so nothing started yet. In a terminal in {project}, run: {_command_line(argv)}\n'
                   f'Or {manual_steps(project, name, uuid)}')
    with _writing(project) as conn:
        opened.delete_opening(conn, key)
    return 1, (f'manual: {name} did not open ({answer}), so nothing started and its row is gone: '
               f'{manual_steps(project, name, uuid)}')


def _caller_key(caller: Caller) -> int | None:
    """The opener's own row, as register finds its session (_mine: its file, or the one before a /clear); None when
    it is no session or never registered."""
    if not caller.session_id:
        return None
    mine, _ = _mine(caller, load_session_files(caller.root))
    if mine is None:
        return None
    with _reading(caller.root) as conn:
        return store.key_of(conn, mine.session_id) if conn is not None else None


def run_open(root: Path, env: Mapping[str, str], now: datetime, name: str, brief_file: str, model: str, harness: str,
             dry_run: bool, state_of: Callable[[int, int | None], State] = process_state,
             runner: Runner | None = None) -> int:
    """`open`: in the caller's project; a name any running or closed, not forgotten session there shows is refused
    (the store refuses one an opened session holds)."""
    if harness not in HARNESSES:
        raise Refusal(f'open: only these harnesses open sessions: {", ".join(HARNESSES)}.')
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    directory = build_directory(root, env, now, state_of, caller=caller)
    running: dict[str, str | None] = {row.session_id: directory.display.get(row.session_id) or row.name
                                      for row in directory.running}
    running.update({alias: running.get(current) for alias, current in directory.aliases.items() if alias not in running})
    code, text = open_session(caller.root, name, Path(brief_file), model, _caller_key(caller),
                              SystemRunner(env=env) if runner is None else runner, dry_run, env=env, running=running,
                              now=now, unsure=directory.unreadable > 0,
                              closed={entry.name: entry.session_id for entry in (*directory.dormant, *directory.old)
                                      if entry.name})
    print(text)
    return code

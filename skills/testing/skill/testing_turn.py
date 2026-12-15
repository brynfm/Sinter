"""One heavy test run at a time on this machine, per user: an OS lock on turn.lock, which the OS frees when its holder
dies (never judged by age or pid). turn.info beside it says who holds it, for the waiting line and for runs the holder
starts itself. A folder or filesystem that cannot lock: the run goes on unqueued.
ponytail: no first-come order, a waiter can be overtaken; tickets if waiters starve."""
from __future__ import annotations

import errno
import json
import os
import secrets
import sys
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

WAIT_SECONDS = 300          # longest wait for the turn; then PAUSED (exit 75), as for a busy machine
CALL_LIMIT_SECONDS = 600    # a foreground tool call's limit: the wait leaves room for the run
CALL_MARGIN_SECONDS = 30
POLL_SECONDS = 5
ENV = 'SINTER_TEST_TURN'    # the holder's token, in its targets' environment: a run they start takes no turn
UNLISTED = 'unlisted'       # the token of a holder that could not write turn.info
HELD_ERRNOS = {errno.EACCES, errno.EAGAIN, errno.EDEADLK}


def folder(env: Mapping[str, str]) -> Path:
    """The same for every project, harness and config folder of this user."""
    if override := env.get('SINTER_TEST_QUEUE_DIR'):
        return Path(override)
    if sys.platform == 'win32':
        base = Path(env.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    else:
        base = Path.home() / '.local' / 'state'  # not XDG_STATE_HOME: Pi drops it, and the lock must be one
    return base / 'sinter' / 'test-queue'


def wait_note(limit: float, expected: float) -> str:
    """Why a paused run waited as long as it did (the PAUSED line): a run this long never waits, the wait and the run
    would not fit one tool call."""
    if expected >= CALL_LIMIT_SECONDS - CALL_MARGIN_SECONDS:
        return (f'not waited: this run alone is expected to take about {expected / 60:.0f} min, a wait plus the run '
                'would not fit one tool call')
    return f'waited {limit:.0f} s'


def wait_limit(expected: float) -> float:
    """Seconds to wait when the run that follows should take at least `expected`: the two fit one tool call."""
    return max(0.0, min(WAIT_SECONDS, CALL_LIMIT_SECONDS - CALL_MARGIN_SECONDS - expected))


def take_for(turn: Turn, root: Path, expected: float, note: Callable[[str], None]) -> str | None:
    """A run expected to take `expected` s takes the turn. None: go ahead; else who holds it, the wait noted."""
    limit = wait_limit(expected)
    holder = turn.take(os.environ, root, limit, note, expected)
    if holder is not None:
        note(f'test turn {wait_note(limit, expected)}')
    return holder


def paused_note(holder: str) -> str:
    return f'PAUSED: another test run holds the machine ({holder}): run this again when it ends'


def _lock(descriptor: int) -> None:
    """Takes the lock or raises OSError; never blocks."""
    os.lseek(descriptor, 0, os.SEEK_SET)
    if sys.platform == 'win32':
        import msvcrt
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _open(where: Path) -> int:
    where.mkdir(parents=True, exist_ok=True)
    path = where / 'turn.lock'
    try:
        return os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOINHERIT', 0))
    except OSError:  # a sandbox may read the folder and not write it: a read-only handle locks as well
        return os.open(path, os.O_RDONLY | getattr(os, 'O_NOINHERIT', 0))


def _info(where: Path) -> dict[str, Any]:
    try:
        found = json.loads((where / 'turn.info').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def held(env: Mapping[str, str]) -> bool:
    """Whether a run holds the turn now, without taking it (--plan). False where that cannot be told."""
    try:
        descriptor = _open(folder(env))
        try:
            _lock(descriptor)
        finally:
            os.close(descriptor)
    except OSError as err:
        return err.errno in HELD_ERRNOS
    except RuntimeError:  # no home folder
        return False
    return False


class Turn:
    """This run's state: nothing, a held lock, or a turn taken by the run that started this one."""

    def __init__(self) -> None:
        self.descriptor: int | None = None
        self.token: str | None = None
        self.nested = False

    def child_env(self) -> dict[str, str]:
        return {ENV: self.token} if self.token and not self.nested else {}

    def try_take(self, where: Path, project: Path, expected: float = 0.0) -> str | None:
        """None: held by us now. '' is never returned: else who holds it. OSError: this folder cannot lock."""
        descriptor = _open(where)
        try:
            _lock(descriptor)
        except OSError as err:
            os.close(descriptor)
            if err.errno not in HELD_ERRNOS:
                raise
            info = _info(where)
            whose = 'this project' if info.get('project') == str(project) else 'another project'
            since, until = info.get('since'), info.get('until')
            free = f', expected free ~{until}' if isinstance(until, str) else ''
            return f'{whose}, since {since}{free}' if isinstance(since, str) else whose
        self.descriptor, self.token = descriptor, secrets.token_hex(8)
        now = datetime.now()
        info = {'token': self.token, 'project': str(project), 'since': now.strftime('%H:%M')}
        if expected > 0:  # the holder's own estimate (testing.py _turn_or_holder): waiters retry at the right moment
            info['until'] = (now + timedelta(seconds=expected)).strftime('%H:%M')
        try:
            (where / 'turn.info').write_text(json.dumps(info), encoding='utf-8')
        except OSError:
            self.token = UNLISTED  # read-only folder: the lock stands, waiters see no holder details
        return None

    def take(self, env: Mapping[str, str], project: Path, limit: float, say: Callable[[str], None],
             expected: float = 0.0, clock: Callable[[], float] = time.monotonic,
             sleep: Callable[[float], None] = time.sleep) -> str | None:
        """None: go ahead (held, nested, or unqueued after a note). Else who still holds it after `limit` seconds."""
        try:
            where = folder(env)
            if env.get(ENV) and env[ENV] in (_info(where).get('token'), UNLISTED):
                holder = self.try_take(where, project)
                if holder is not None:  # held, by the run that started this one
                    self.nested = True
                return None  # else the marker outlived its run: this one holds the turn itself
            started, told = clock(), False
            while True:
                holder = self.try_take(where, project, expected)
                if holder is None:
                    return None
                left = limit - (clock() - started)
                if left <= 0:
                    return holder
                if not told:
                    deadline = datetime.now() + timedelta(seconds=left)
                    say(f'waiting for another test run ({holder}), up to {limit:.0f} s (until {deadline:%H:%M:%S})')
                    told = True
                sleep(min(POLL_SECONDS, left))
        except (OSError, RuntimeError) as err:  # RuntimeError: no home folder
            say(f'cannot take the test turn ({err}): running without waiting for other runs')
            return None

    def release(self) -> None:
        if self.descriptor is not None:
            os.close(self.descriptor)  # closing frees the lock
            self.descriptor = None

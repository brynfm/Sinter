"""One heavy test run at a time on this machine, per user: an OS lock on turn.lock, which the OS frees when its holder
dies (never judged by age or pid). turn.info beside it says who holds it, for the waiting line and for runs the holder
starts itself. A folder or filesystem that cannot lock: the run goes on unqueued. A run with a key waits in first-come
order (testing_queue.py tickets): only the head tries turn.lock; a wait that ends unserved leaves a reservation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from testing_queue import CALL_LIMIT_SECONDS, HELD_ERRNOS, POLL_SECONDS, RESERVE_S, SECOND_NS, Queue, Ticket

WAIT_SECONDS = 300          # longest wait for the turn; then PAUSED (exit 75), as for a busy machine
CALL_MARGIN_SECONDS = 30    # CALL_LIMIT_SECONDS less this: room for the wait and the run in one tool call
ENV = 'SINTER_TEST_TURN'    # the holder's token, in its targets' environment: a run they start takes no turn
UNLISTED = 'unlisted'       # the token of a holder that could not write turn.info
RESERVED = re.compile(r'(.*), (place \d+ of \d+), reserved')  # what Turn.take returns when it left a reservation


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


def worktree_key(root: Path) -> str:
    """A worktree's ticket key: the same across commits, so a retry from it adopts its reservation."""
    return hashlib.sha256(str(Path(root).resolve()).encode('utf-8')).hexdigest()


def take_for(turn: Turn, root: Path, expected: float, note: Callable[[str], None], key: str = '') -> str | None:
    """A run expected to take `expected` s takes the turn, in first-come order when keyed. None: go ahead; else who
    holds it, the wait noted."""
    limit = wait_limit(expected)
    holder = turn.take(os.environ, root, limit, note, expected, key=key)
    if holder is not None:
        note(f'test turn {wait_note(limit, expected)}')
    return holder


def drop_reservation(key: str) -> None:
    """A run with no heavy unit takes no ticket: it deletes the reservation its worktree left, if any. Never raises."""
    with suppress(OSError, RuntimeError):  # RuntimeError: no home folder
        Queue(folder(os.environ)).drop_reservation(key)


def paused_note(holder: str) -> str:
    """The PAUSED line. A reservation: its place and how to wait for it (the caller rules still say hold; it lapses)."""
    if found := RESERVED.fullmatch(holder):
        return (f'PAUSED: another test run holds the machine ({found[1]}): reserved ({found[2]}, lapses after '
                f'{RESERVE_S} s); to wait for it: testing.py turn --wait in the foreground ({CALL_LIMIT_SECONDS} s '
                'tool timeout)')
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


def _unlock(descriptor: int) -> None:
    os.lseek(descriptor, 0, os.SEEK_SET)
    if sys.platform == 'win32':
        import msvcrt
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(descriptor, fcntl.LOCK_UN)


def _lock_free(where: Path) -> bool:
    """turn.lock is free now: a probe takes it and lets go at once. False only when the lock call says another run
    holds it; a lock file that cannot be opened cannot tell, and the real run then goes on unqueued: free."""
    try:
        descriptor = _open(where)
    except OSError:
        return True
    try:
        _lock(descriptor)
        with suppress(OSError):
            _unlock(descriptor)  # Windows frees a closed handle's lock only when it gets to it
    except OSError as err:
        return err.errno not in HELD_ERRNOS
    finally:
        os.close(descriptor)
    return True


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


def _holder(where: Path, project: Path | str) -> str:
    """Who holds the turn, as turn.info tells; read without touching the lock."""
    info = _info(where)
    whose = 'this project' if info.get('project') == str(project) else 'another project'
    since, until = info.get('since'), info.get('until')
    free = f', expected free ~{until}' if isinstance(until, str) else ''
    return f'{whose}, since {since}{free}' if isinstance(since, str) else whose


def held(env: Mapping[str, str]) -> bool:
    """Whether a run holds the turn now, without keeping it (--plan). False where that cannot be told."""
    try:
        return not _lock_free(folder(env))
    except RuntimeError:  # no home folder
        return False


def nested(env: Mapping[str, str]) -> bool:
    """A run started by the turn's holder: it takes no ticket and drops none."""
    try:
        return _nested(env, folder(env))
    except RuntimeError:  # no home folder
        return False


def plan_notes(env: Mapping[str, str]) -> list[str]:
    """--plan's turn lines, read only: turn.lock held; tickets blocking by their written time (never a lock probe)."""
    notes = ['test turn held by another run: a heavy run would wait for it'] if held(env) else []
    try:
        queue = Queue(folder(env))
        now = queue.now_ns()
        waiting = sum(now - ticket.touched_ns < RESERVE_S * SECOND_NS for ticket in queue.listing())
    except RuntimeError:  # no home folder
        waiting = 0
    if waiting:
        runs = 'run' if waiting == 1 else 'runs'
        notes.append(f'{waiting} {runs} queued for the test turn: a heavy run would wait behind them')
    return notes


def _nested(env: Mapping[str, str], where: Path) -> bool:
    """Started by the run that holds (or held) the turn: its token is in turn.info, or it could not write one."""
    return bool(env.get(ENV)) and env[ENV] in (_info(where).get('token'), UNLISTED)


def _older_waiting(queue: Queue, started_ns: int) -> bool:
    """An unqueued run (no ticket of its own) yields to every ticket made before it started whose owner still waits.
    Unreadable: nothing to yield to."""
    try:
        return any(ticket.created_ns < started_ns and queue.present(ticket) for ticket in queue.listing())
    except OSError:
        return False


class Turn:
    """This run's state: nothing, a held lock, or a turn taken by the run that started this one; while it waits with a
    key, its ticket."""

    def __init__(self, now_ns: Callable[[], int] = time.time_ns) -> None:
        self.descriptor: int | None = None
        self.token: str | None = None
        self.nested = False
        self.now_ns = now_ns                # the tickets' clock: wall time, the same in every run
        self.queue: Queue | None = None
        self.ticket: Ticket | None = None   # held while waiting; None once taken or left as a reservation
        self.taken_ticket: Path | None = None  # deleted on taking the turn; release tries once more
        self.key = ''  # the caller's worktree key (not --plan): its reservation goes unless take() owns the ticket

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
            return _holder(where, project)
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

    def poll(self, queue: Queue, key: str, now_ns: int, project: Path | str = '',
             expected: float = 0.0) -> str | None:
        """One step of a wait in first-come order: join once, else touch the ticket; only the head tries turn.lock.
        None: held by us now, the ticket gone. Else who holds it, and this run's place. OSError: join or lock failed."""
        if self.ticket is None:
            self._join(queue, key, expected, now_ns)
        else:
            queue.refresh(self.ticket)
        ticket, where = self.ticket, queue.tickets.parent
        head, place, count = queue.order(ticket)
        if head is not ticket:  # never touch turn.lock out of turn: a probe at the release instant could take it
            ahead = place - 1   # turn.info names the last holder only: it may be gone, the head next
            runs = 'run' if ahead == 1 else 'runs'
            return f'{ahead} {runs} queued ahead, last holder {_holder(where, project)}, place {place} of {count}'
        holder = self.try_take(where, project, expected)
        if holder is None:
            self.taken_ticket = ticket.path
            self._leave(keep=False, now_ns=now_ns)
            return None
        return f'{holder}, place {place} of {count}'

    def take(self, env: Mapping[str, str], project: Path, limit: float, say: Callable[[str], None],
             expected: float = 0.0, clock: Callable[[], float] = time.monotonic,
             sleep: Callable[[float], None] = time.sleep, key: str = '') -> str | None:
        """None: go ahead (held, nested, or unqueued after a note). Else who still holds it after `limit` seconds;
        with a key, in first-come order, and the ticket then kept as a reservation (', reserved'). No key: unqueued."""
        self.key = ''  # from here this call owns the ticket: release must not drop a reservation it leaves
        try:
            where = folder(env)
            if _nested(env, where):
                holder = self.try_take(where, project)
                if holder is not None:  # held, by the run that started this one
                    self.nested = True
                return None  # else the marker outlived its run: this one holds the turn itself
            queue, readable, unqueued = (Queue(where, self.now_ns, sleep) if key else None), None, ''
            started_ns = self.now_ns()
            if queue is not None:
                try:  # ticket first, then the listing: no window between looking and joining
                    self._join(queue, key, expected, started_ns)
                except OSError as err:  # order lost, turn.lock still holds; tickets it can read still go first
                    queue, readable = None, queue
                    unqueued = f'test turn queue unavailable ({err}): running unqueued'
            started, told = clock(), False
            while True:
                if queue is not None:
                    holder = self.poll(queue, key, self.now_ns(), project, expected)
                elif readable is not None and _older_waiting(readable, started_ns):
                    holder = f'{_holder(where, project)}, older runs waiting first'
                else:
                    holder = self.try_take(where, project, expected)
                if unqueued:  # said after the first try; a lock error in it skips this: its note is the only one
                    say(unqueued)
                    unqueued = ''
                if holder is None:
                    return None
                left = limit - (clock() - started)
                if left <= 0:
                    if queue is None:
                        return holder
                    self._leave(keep=True, now_ns=self.now_ns())
                    return f'{holder}, reserved'
                if not told:
                    deadline = datetime.now() + timedelta(seconds=left)
                    say(f'waiting for another test run ({holder}), up to {limit:.0f} s (until {deadline:%H:%M:%S})')
                    told = True
                sleep(min(POLL_SECONDS, left))
        except (OSError, RuntimeError) as err:  # RuntimeError: no home folder
            self._leave(keep=False, now_ns=self.now_ns())  # running unqueued: a held ticket would block the rest
            say(f'cannot take the test turn ({err}): running without waiting for other runs')
            return None

    def _join(self, queue: Queue, key: str, expected: float, now_ns: int) -> None:
        self.ticket, self.queue = queue.join(key, expected), queue
        with suppress(OSError):  # best effort: an error here must not pass for a failed join
            queue.clean(now_ns)  # litter of runs long gone

    def _leave(self, keep: bool, now_ns: int) -> None:
        """keep: a reservation, release then does nothing. Else the ticket is deleted."""
        if self.ticket is not None and self.queue is not None:
            self.queue.leave(self.ticket, keep, now_ns)
        self.ticket = None

    def release(self) -> None:
        self._leave(keep=False, now_ns=self.now_ns())  # a wait cut short: its ticket goes
        if self.taken_ticket is not None:
            with suppress(OSError):  # gone already, or a reader's handle still refuses the delete
                os.remove(self.taken_ticket)
            self.taken_ticket = None
        if self.descriptor is not None:
            with suppress(OSError):
                _unlock(self.descriptor)  # Windows frees a closed handle's lock only when it gets to it
            os.close(self.descriptor)
            self.descriptor = None
        self.drop_reservation()  # a run that returned before asking for the turn leaves no orphan

    def drop_reservation(self) -> None:
        """No ticket taken: the reservation this run's worktree left goes, once."""
        if self.key:
            drop_reservation(self.key)  # the module function
            self.key = ''


def wait_turn(env: Mapping[str, str], key: str, project: Path | str, say: Callable[[str], None],
              clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
              now_ns: Callable[[], int] = time.time_ns) -> int:
    """`turn --wait`: a present ticket in first-come order, for a flat CALL_LIMIT_SECONDS - CALL_MARGIN_SECONDS. 0: head
    and turn.lock free: the ticket stays, touched now, for the real run to adopt by key within RESERVE_S (newcomers
    yield to it meanwhile); the lock is left for that run. 75: still waiting, the ticket kept. One line; no tests run,
    no record written."""
    try:
        where = folder(env)
        if _nested(env, where):
            say('turn --wait: started by the run that holds the turn: go ahead')
            return 0
        queue = Queue(where, now_ns, sleep)
        ticket = queue.join(key, 0.0)
    except (OSError, RuntimeError) as err:  # RuntimeError: no home folder
        say(f'turn --wait: test turn queue unavailable ({err}): go ahead, unqueued')
        return 0
    with suppress(OSError):
        queue.clean(now_ns())  # litter of runs long gone
    limit, started = CALL_LIMIT_SECONDS - CALL_MARGIN_SECONDS, clock()
    try:
        while True:
            head, place, count = queue.order(ticket)
            waited = clock() - started
            if head is ticket and _lock_free(where):
                queue.leave(ticket, keep=True, now=now_ns())
                say(f'turn --wait: place {place} of {count}, waited {waited:.0f} s: free, run now (this worktree '
                    f'keeps the place {RESERVE_S} s)')
                return 0
            if waited >= limit:
                ahead = f'held ({_holder(where, project)})' if head is ticket else f'{place - 1} queued ahead'
                say(f'turn --wait: place {place} of {count}, waited {waited:.0f} s: PAUSED, {ahead}; the place is kept')
                return 75
            sleep(min(POLL_SECONDS, limit - waited))
            queue.refresh(ticket)
    finally:
        queue.leave(ticket, keep=True, now=now_ns())  # timeout or interruption: a reservation; no-op once left


def add_parser(commands: Any) -> None:
    turn = commands.add_parser('turn', help="the machine's test turn, first-come; runs no tests, writes no record")
    turn.add_argument('--wait', action='store_true', required=True,
                      help=f"wait in the foreground (tool timeout {CALL_LIMIT_SECONDS} s) for this worktree's place; "
                           'exit 0: run at once, 75: still held, the place kept')


def command(args: argparse.Namespace) -> int:
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    root = testing.repo_root(Path.cwd()) or Path.cwd()
    return wait_turn(os.environ, worktree_key(root), testing.main_root(root), print)

"""Tickets that order the runs waiting for the test turn: one file per run in <queue>/waiting/, named
<created_ns:020d>-<token>.json, holding JSON {key, touched_ns, expected_s, slots, reserve_bytes, record_folder,
units, urgent, ranked, settle, project}: slots to units = the run's slot need (slots null or missing = every slot); settle = the
smaller share it takes instead ([slots, reserve_bytes, seconds]; null or missing = none); urgent missing = no. A field an
older runner does not know it ignores, one it did not write reads as the safe side. Order (_rank): urgent first,
then the projects without a run under way, then the longest wait compared with the run's own length; the wait is read
from the name. Beside a ticket whose `ranked` is not RANKED (a runner with another order) every run goes by name, as
that one then does: with two orders each waits for the other. A
ticket whose owner holds its OS lock is present; an absent one is a reservation: it blocks others for RESERVE_S after its
written touched_ns, its key may adopt it, and once untouched for LITTER_S any run deletes it. turn.lock stays the only
truth of who holds the turn: a queue failure loses order, never adds a holder. No pid, no mtime in any decision."""
from __future__ import annotations

import errno
import json
import os
import re
import secrets
import sys
import time
from collections.abc import Callable, Collection, Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, TypeVar

from testing_slots import ALL, Need, Settle

if sys.platform == 'win32':
    import msvcrt
else:
    import fcntl

POLL_SECONDS = 5            # a waiter's poll; a stored time later than now + this is from a clock stepped back
CALL_LIMIT_SECONDS = 600    # a foreground tool call's limit
URGENT_GAP_NS = 1_000_000   # an urgent ticket's name sits this far below the first plain one (room for more)
RESERVE_S = 120             # an absent ticket blocks others this long after its last touch
ADOPT_RETRY_S = 1.0         # a reader's brief probe must not lose an adoption
LITTER_S = 2 * CALL_LIMIT_SECONDS
UNKNOWN_LENGTH_S = 1200     # a run without an estimate queues as a long one
WIDE_PATIENCE_S = 600       # a run needing several slots goes next after this wait: each short run let by takes one
LOCK_OFFSET = 1 << 20       # Windows locks this byte, far past the JSON: readers of a present ticket never meet it
DELETE_RETRY_S = 2.0        # Windows: readers' and scanners' open handles refuse a delete for a while
RETRY_STEP_S = 0.05
READ_LIMIT = 1 << 16        # below LOCK_OFFSET
WAITING = 'waiting'
RANKED = 2                  # the order _rank gives: another order, another number
HELD_ERRNOS = {errno.EACCES, errno.EAGAIN, errno.EDEADLK}
OPEN_FLAGS = getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOINHERIT', 0)
NAME = re.compile(r'(\d{20})-([0-9a-f]+)\.json')
SECOND_NS = 1_000_000_000
Result = TypeVar('Result')


@dataclass
class Ticket:
    created_ns: int
    token: str
    key: str
    touched_ns: int
    expected_s: float
    path: Path
    fd: int | None = None   # set while this process holds the ticket's lock
    slots: int | None = None    # the run's need (testing_slots.Need); None = every slot
    reserve_bytes: int = 0
    record_folder: str = ''
    units: tuple[str, ...] = ()
    urgent: bool = False    # a run asked with --full: placed before every waiting ticket that is not urgent
    settle: Settle | None = None
    ranked: bool = True     # its runner goes by _rank
    project: str = ''       # as the slot infos name it; '': unknown, never placed behind for it

    def wide(self) -> bool:
        """Cannot start on one slot (None = every slot)."""
        least = self.settle.slots if self.settle is not None else self.slots
        return least is None or least > 1

    def need(self) -> Need:
        return Need(self.slots, self.reserve_bytes, self.record_folder, self.units, self.settle)


class Fields(NamedTuple):
    """What a ticket file holds."""
    key: str
    touched_ns: int
    expected_s: float
    slots: int | None
    reserve_bytes: int
    record_folder: str
    units: tuple[str, ...]
    urgent: bool
    settle: Settle | None
    ranked: bool
    project: str


def _set_need(ticket: Ticket, need: Need) -> None:
    ticket.slots, ticket.reserve_bytes = need.slots, need.reserve_bytes
    ticket.record_folder, ticket.units, ticket.settle = need.record_folder, tuple(need.units), need.settle


def _plain_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _settle(value: object, slots: int | None) -> Settle | None:
    """A ticket's `settle` list; None unless whole and smaller than the slots asked for."""
    if not isinstance(value, list) or len(value) != 3:
        return None
    share, reserve, seconds = value
    if not (_plain_int(share) and 1 <= share and _plain_int(reserve) and reserve >= 0):
        return None
    if slots is not None and share >= slots:
        return None
    plain = isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and 0 <= seconds < float('inf')
    return Settle(share, reserve, float(seconds)) if plain else None


def _lock_at(descriptor: int) -> None:
    """Takes the ticket's lock or raises OSError; never blocks. Windows: one byte at LOCK_OFFSET, per handle. POSIX:
    flock, per open file description: a second descriptor conflicts, closing another drops nothing."""
    if sys.platform == 'win32':
        os.lseek(descriptor, LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_at(descriptor: int) -> None:
    if sys.platform == 'win32':
        os.lseek(descriptor, LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(descriptor, fcntl.LOCK_UN)


def _release(descriptor: int) -> None:
    """Unlock before close: Windows frees a closed handle's locks only when it gets to it."""
    with suppress(OSError):
        _unlock_at(descriptor)
    with suppress(OSError):
        os.close(descriptor)


def _names(descriptor: int, path: Path) -> bool:
    """Whether `path` still names this descriptor's file. Windows: an open handle pins the name (no delete, no
    replace). POSIX: a lock on a deleted or replaced file must never pass for the ticket's."""
    if sys.platform == 'win32':
        return True
    try:
        named = os.stat(path)
    except OSError:
        return False
    held = os.fstat(descriptor)
    return (named.st_dev, named.st_ino) == (held.st_dev, held.st_ino)


def _locked(descriptor: int, path: Path) -> bool:
    """Takes the lock. False: another holds it, or `path` no longer names this file. OSError: cannot lock here."""
    try:
        _lock_at(descriptor)
    except OSError as err:
        if err.errno in HELD_ERRNOS:
            return False
        raise
    return _names(descriptor, path)


def _open_locked(path: Path, create: bool = False) -> int | None:
    """A descriptor holding the lock of the file `path` names now (made first when `create`); None: held by
    another, gone, or not writable. OSError: this filesystem cannot lock."""
    try:
        descriptor = os.open(path, os.O_RDWR | OPEN_FLAGS | (os.O_CREAT if create else 0), 0o600)
    except OSError:
        return None
    try:
        if _locked(descriptor, path):
            return descriptor
    except OSError:
        _release(descriptor)
        raise
    _release(descriptor)  # a lock taken on a file no longer named `path` must not outlive this call
    return None


def _read(descriptor: int) -> bytes:
    os.lseek(descriptor, 0, os.SEEK_SET)
    chunks, size = [], 0
    while size < READ_LIMIT and (chunk := os.read(descriptor, READ_LIMIT - size)):
        chunks.append(chunk)
        size += len(chunk)
    return b''.join(chunks)


def _read_path(path: Path) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | OPEN_FLAGS)
    try:
        return _read(descriptor)
    finally:
        os.close(descriptor)


def _fields(data: bytes, created_ns: int, now: int) -> Fields:
    """A touched_ns written later than now + POLL_SECONDS reads as 0, expired: a clock stepped back must not stall
    the queue. What cannot be read (a write in progress, a partial file) keeps the place: touched_ns = the name's
    created_ns, under the same rule (a name ahead of such a clock blocks nobody and is litter once lockable: a creator
    dead before its first write never stalls the queue). A need field missing or malformed (older versions write
    none) reads as testing_slots.ALL's: slots None = every slot, the safe side; slots below 1 too."""
    ahead = now + POLL_SECONDS * SECOND_NS
    try:
        found = json.loads(data.decode('utf-8'))
        if not isinstance(found, dict):
            raise ValueError('not an object')
        expected = found.get('expected_s')
        expected_s = float(expected) if isinstance(expected, (int, float)) and not isinstance(expected, bool) else 0.0
    except (ValueError, OverflowError, RecursionError):
        found, expected_s = {}, 0.0
    key, touched, slots = found.get('key'), found.get('touched_ns'), found.get('slots')
    reserve, folder, units = found.get('reserve_bytes'), found.get('record_folder'), found.get('units')
    ranked, project = found.get('ranked'), found.get('project')
    if _plain_int(touched):
        touched_ns = 0 if touched > ahead else touched
    else:
        touched_ns = 0 if created_ns > ahead else created_ns
    units_ok = isinstance(units, list) and all(isinstance(unit, str) for unit in units)
    slots = slots if _plain_int(slots) and slots >= 1 else ALL.slots
    return Fields(key if isinstance(key, str) else '', touched_ns, expected_s, slots,
                  reserve if _plain_int(reserve) and reserve >= 0 else ALL.reserve_bytes,
                  folder if isinstance(folder, str) else ALL.record_folder,
                  tuple(units) if units_ok else ALL.units, found.get('urgent') is True,
                  _settle(found.get('settle'), slots), _plain_int(ranked) and ranked == RANKED or not found,
                  project if isinstance(project, str) else '')


def _write(descriptor: int, ticket: Ticket) -> bool:
    """Rewrites every field from offset 0 (never at LOCK_OFFSET), so readers can read it while it is locked; a field
    left out here is lost at the next refresh. Best effort (False: not written): a reader of a partial file keeps its
    place. Too long to read back (READ_LIMIT): written as needing every slot, so the key and time still read."""
    fields = {'key': ticket.key, 'touched_ns': ticket.touched_ns, 'expected_s': ticket.expected_s,
              'slots': ticket.slots, 'reserve_bytes': ticket.reserve_bytes, 'record_folder': ticket.record_folder,
              'units': list(ticket.units) if ticket.slots is not None or ticket.settle is not None else [],
              'urgent': ticket.urgent, 'ranked': RANKED if ticket.ranked else False, 'project': ticket.project,
              'settle': list(ticket.settle) if ticket.settle is not None else None}
    data = json.dumps(fields).encode('utf-8')
    if len(data) > READ_LIMIT:
        data = json.dumps({**fields, 'slots': ALL.slots, 'units': [], 'settle': None}).encode('utf-8')
    try:
        os.lseek(descriptor, 0, os.SEEK_SET)
        written = 0
        while written < len(data):
            written += os.write(descriptor, data[written:])
        os.ftruncate(descriptor, len(data))
    except OSError:
        return False
    return True


def _name_once(source: Path, target: Path) -> None:
    """Gives `source`'s file the name `target` too, whole and at once; FileExistsError when `target` exists (never
    replaced). Windows: rename refuses an existing target. POSIX: rename replaces, a hard link does not."""
    if sys.platform == 'win32':
        os.rename(source, target)
    else:
        os.link(source, target)


def _litter(touched_ns: int, now: int) -> bool:
    return now - touched_ns > LITTER_S * SECOND_NS


def _order(ticket: Ticket) -> tuple[int, str]:
    return ticket.created_ns, ticket.token


def _rank(ticket: Ticket, now: int, running: Collection[str] = ()) -> tuple[bool, bool, bool, float, int, str]:
    """Next first: a project in `running` (it holds a slot) after the others, so no project's runs fill every slot while
    another waits; then (waited + length) / length, so a short run passes a long one soon; a newcomer starts at 1, below
    every run that waits already. A run that needs several slots comes before those once it waited WIDE_PATIENCE_S.
    Two runs may rank a pair differently for a moment (each its own now): the slot locks still decide."""
    length = max(ticket.expected_s or UNKNOWN_LENGTH_S, 1.0)
    waited = max(now - ticket.created_ns, 0) / SECOND_NS
    impatient = ticket.wide() and waited >= WIDE_PATIENCE_S
    return (not ticket.urgent, ticket.project in running, not impatient, -(waited + length) / length,
            *_order(ticket))


def _next_first(tickets: list[Ticket], now: int, running: Callable[[], Collection[str]],
                but: Ticket | None = None) -> list[Ticket]:
    """By rank; by name while the ticket of a runner with another order (never `but`) stands. `running` (it probes slot
    locks) is asked only while tickets of two projects stand."""
    if any(not ticket.ranked and ticket is not but and now - ticket.touched_ns < RESERVE_S * SECOND_NS
           for ticket in tickets):
        return sorted(tickets, key=_order)
    projects = {ticket.project for ticket in tickets if ticket.project}
    under_way = running() if len(projects) > 1 else ()
    return sorted(tickets, key=lambda ticket: _rank(ticket, now, under_way))


class Queue:
    """The tickets of one test-turn folder. Keeps no state: every run reads the same files."""

    def __init__(self, folder: Path, now_ns: Callable[[], int] = time.time_ns,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.tickets = Path(folder) / WAITING
        self.now_ns, self.sleep = now_ns, sleep

    def _running(self) -> set[str]:
        from testing_turn import running_projects  # noqa: PLC0415  it imports this module: imported when called
        return running_projects(self.tickets.parent)

    def listing(self) -> list[Ticket]:
        """Every ticket, oldest name first. A file that cannot be opened now is skipped until the next poll."""
        now = self.now_ns()
        found = []
        try:
            with os.scandir(self.tickets) as entries:
                named = [(match, Path(entry.path)) for entry in entries if (match := NAME.fullmatch(entry.name))]
        except OSError:  # no folder: nobody waits
            return []
        for match, path in named:
            created_ns = int(match[1])
            try:
                data = _read_path(path)
            except OSError:
                continue
            found.append(Ticket(created_ns=created_ns, token=match[2], path=path,
                                **_fields(data, created_ns, now)._asdict()))
        return sorted(found, key=_order)

    def present(self, ticket: Ticket) -> bool:
        """Its owner holds its lock: a try-lock by a fresh descriptor fails."""
        if ticket.fd is not None:
            return True
        try:
            descriptor = os.open(ticket.path, os.O_RDONLY | OPEN_FLAGS)
        except OSError:  # gone, or being deleted
            return False
        try:
            _lock_at(descriptor)
        except OSError as err:
            os.close(descriptor)
            return err.errno in HELD_ERRNOS
        _release(descriptor)
        return False

    def blocking(self, ticket: Ticket, now: int) -> bool:
        """Present, or absent and touched less than RESERVE_S ago. The time is checked first: no probe needed."""
        return now - ticket.touched_ns < RESERVE_S * SECOND_NS or self.present(ticket)

    def join(self, key: str, expected_s: float | None, need: Need | None = None, urgent: bool = False,
             project: str = '') -> Ticket:
        """This run's ticket, its lock held: the absent ticket of `key` adopted (place kept; its stored need and length
        kept where `need`, `expected_s` are None), else a new one after every listed ticket, holding `need` or ALL;
        `urgent`: after the urgent ones but before the first other (a name just below it, when one is free). OSError:
        this folder cannot hold tickets."""
        listed = self.listing()
        if any(ticket.key == key for ticket in listed):
            adopted = self._adopt(listed, key)
            if adopted is not None:
                adopted.touched_ns, adopted.ranked = self.now_ns(), True
                adopted.project = project or adopted.project
                if expected_s is not None:
                    adopted.expected_s = float(expected_s)
                adopted.urgent = adopted.urgent or urgent  # the place stays; a later urgent join raises it
                if need is not None:
                    _set_need(adopted, need)
                _write(adopted.fd, adopted)
                return adopted
            listed = self.listing()  # the retries took time: newer tickets may have come
        now = self.now_ns()
        self.tickets.mkdir(mode=0o700, parents=True, exist_ok=True)
        created_ns = max([now] + [ticket.created_ns + 1 for ticket in listed])
        if urgent and (plain := [ticket for ticket in listed if not ticket.urgent]):
            first_plain = min(ticket.created_ns for ticket in plain)
            older = [ticket.created_ns for ticket in listed if ticket.created_ns < first_plain]  # all urgent
            named = max(older) + 1 if older else first_plain - URGENT_GAP_NS  # room left for the next urgent ones
            if 0 < named < first_plain:
                created_ns = named  # else no free name: the end of the queue, as any run
        token = secrets.token_hex(8)
        path = self.tickets / f'{created_ns:020d}-{token}.json'
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | OPEN_FLAGS, 0o600)
        try:  # a reader may probe the new file before this run locks it
            if not self._retried(lambda: _locked(descriptor, path) or None, ADOPT_RETRY_S):
                raise OSError(errno.EACCES, 'cannot lock a new ticket', str(path))
        except OSError:
            os.close(descriptor)
            with suppress(OSError):
                os.remove(path)
            raise
        ticket = Ticket(created_ns=created_ns, token=token, key=key, touched_ns=now,
                        expected_s=float(expected_s or 0.0), path=path, fd=descriptor, urgent=urgent,
                        project=project)
        _set_need(ticket, need or ALL)
        _write(descriptor, ticket)
        return ticket

    def restore(self, ticket: Ticket, now: int) -> bool:
        """Makes `ticket`'s file again under its own name, as a reservation touched `now` holding its fields: a place
        given up by mistake stands again. Written under a spare name first and then given the ticket's name, never
        over an existing file: an empty file under an old name would read as litter, and a clean would delete it. A
        file left there by this key's own failed delete (touched 0, blocks nobody) is rewritten under its lock.
        False: another file holds the name, or the file cannot be made or written. Never raises."""
        ticket.touched_ns = now
        spare = ticket.path.with_name(f'{ticket.path.name}.{secrets.token_hex(4)}.new')  # never a ticket name
        try:
            self.tickets.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(spare, os.O_RDWR | os.O_CREAT | os.O_EXCL | OPEN_FLAGS, 0o600)
        except OSError:
            return False
        try:
            written = _write(descriptor, ticket)
        finally:
            os.close(descriptor)
        try:
            if not written:
                return False
            _name_once(spare, ticket.path)
            return True
        except FileExistsError:
            return self._rewrite_leftover(ticket)
        except OSError:
            return False
        finally:
            with suppress(OSError):
                os.remove(spare)

    def _rewrite_leftover(self, ticket: Ticket) -> bool:
        """The file under `ticket`'s name is this key's own, touched 0: it takes the ticket's fields. Else untouched."""
        try:
            descriptor = _open_locked(ticket.path)
        except OSError:
            return False
        if descriptor is None:
            return False
        try:
            found = _fields(_read(descriptor), ticket.created_ns, ticket.touched_ns)
            return bool(ticket.key) and found.key == ticket.key and found.touched_ns == 0 and _write(descriptor, ticket)
        except OSError:
            return False
        finally:
            _release(descriptor)

    def order(self, own: Ticket, aside: Callable[[Ticket], bool] | None = None) -> tuple[Ticket | None, int, int]:
        """One listing, at most one probe per ticket: the head (first blocking ticket by _rank: only it may try the
        turn), own place among the blocking tickets (1 = next) and their count; own counts even when not blocking.
        `aside`: whether a ticket before own steps aside for it now; it keeps its place and is passed over as head."""
        now, head, ranked = self.now_ns(), None, []
        for ticket in self._ordered(own, now):
            blocks = self.blocking(ticket, now)
            if blocks and head is None and (ticket is own or aside is None or not aside(ticket)):
                head = ticket
            if blocks or ticket is own:
                ranked.append(ticket)
        return head, ranked.index(own) + 1, len(ranked)

    def head(self, own: Ticket) -> Ticket | None:
        return self.order(own)[0]

    def place(self, own: Ticket) -> tuple[int, int]:
        return self.order(own)[1:]

    def refresh(self, own: Ticket) -> None:
        """Writes touched_ns = now; a file gone (or replaced) is made again under the remembered name, so the place
        stands. Errors wait for the next poll."""
        own.touched_ns = self.now_ns()
        try:
            if own.fd is None or not _names(own.fd, own.path):
                self._recreate(own)
        except OSError:
            return
        if own.fd is not None:
            _write(own.fd, own)

    def leave(self, own: Ticket, keep: bool, now: int) -> None:
        """keep: a reservation, touched now, unlocked. Else touched 0 first (a failed delete leaves a ticket that
        blocks nobody), then deleted. Nothing when this run does not hold it."""
        if own.fd is None:
            return
        own.touched_ns = now if keep else 0
        _write(own.fd, own)
        descriptor, own.fd = own.fd, None
        if keep:
            _release(descriptor)
        else:
            self._delete_held(descriptor, own.path, DELETE_RETRY_S)

    def drop_reservation(self, key: str) -> None:
        """A run of `key` that takes no ticket deletes the reservation that key left: no orphan. One try, no wait: a
        present ticket is no reservation, and one hidden by a reader's probe lapses on its own."""
        try:
            adopted = self._adopt(self.listing(), key, retry_s=0.0)
        except OSError:
            return
        if adopted is not None:
            self.leave(adopted, keep=False, now=self.now_ns())

    def clean(self, now: int) -> None:
        """Deletes litter only: untouched for over LITTER_S and the try-lock succeeds (never a present ticket)."""
        for ticket in self.listing():
            if not _litter(ticket.touched_ns, now):
                continue
            try:
                descriptor = _open_locked(ticket.path)
            except OSError:
                continue
            if descriptor is None:
                continue
            try:  # read again under the lock: an adopter may have touched it since the listing
                touched_ns = _fields(_read(descriptor), ticket.created_ns, now).touched_ns
            except OSError:
                touched_ns = now
            if _litter(touched_ns, now):
                self._delete_held(descriptor, ticket.path, 0.0)
            else:
                _release(descriptor)

    def _ordered(self, own: Ticket, now: int) -> list[Ticket]:
        """Listed tickets by rank with own in its place, also when its file is gone."""
        others = [ticket for ticket in self.listing() if _order(ticket) != _order(own)]
        return _next_first([*others, own], now, self._running, but=own)

    def waiting(self) -> Iterator[Ticket]:
        """The blocking tickets, next first."""
        now = self.now_ns()
        return (ticket for ticket in _next_first(self.listing(), now, self._running) if self.blocking(ticket, now))

    def _adopt(self, listed: list[Ticket], key: str, retry_s: float = ADOPT_RETRY_S) -> Ticket | None:
        """Locks the oldest absent ticket of `key`, retrying over readers' brief probes for up to ADOPT_RETRY_S.
        Litter met under the lock is deleted, never adopted: its place has lapsed. The adopted ticket carries the need
        and length read under the lock."""
        mine = [ticket for ticket in listed if key and ticket.key == key]

        def attempt() -> Ticket | bool | None:
            for ticket in list(mine):
                descriptor = _open_locked(ticket.path)
                if descriptor is None:
                    continue
                now = self.now_ns()
                try:  # one read under the lock: the listing may be stale
                    found = _fields(_read(descriptor), ticket.created_ns, now)
                except OSError:
                    found = None
                if found is not None and _litter(found.touched_ns, now):
                    self._delete_held(descriptor, ticket.path, 0.0)
                    mine.remove(ticket)
                elif found is not None and found.key == key:
                    ticket.fd, ticket.expected_s = descriptor, found.expected_s
                    _set_need(ticket, Need(found.slots, found.reserve_bytes, found.record_folder, found.units,
                                           found.settle))
                    return ticket
                else:
                    _release(descriptor)
            return None if mine else False  # False: nothing left to wait for

        return (self._retried(attempt, retry_s) or None) if mine else None

    def _recreate(self, own: Ticket) -> None:
        if own.fd is not None:
            _release(own.fd)
            own.fd = None
        self.tickets.mkdir(mode=0o700, parents=True, exist_ok=True)
        own.fd = _open_locked(own.path, create=True)

    def _delete_held(self, descriptor: int, path: Path, retry_s: float) -> None:
        """Deletes a ticket whose lock this run holds. POSIX: while still locked, so no run takes the name between.
        Windows: an open handle refuses a delete, so unlock and close first, then retry over readers' handles."""
        if sys.platform != 'win32':
            with suppress(OSError):
                os.remove(path)
            _release(descriptor)
            return
        _release(descriptor)

        def attempt() -> bool | None:
            try:
                os.remove(path)
            except PermissionError:
                return None
            except OSError:  # gone, or cannot be deleted at all
                pass
            return True

        self._retried(attempt, retry_s)

    def _retried(self, attempt: Callable[[], Result | None], limit_s: float) -> Result | None:
        """attempt() until it gives a result, RETRY_STEP_S apart, sleeping limit_s at most."""
        for _ in range(round(limit_s / RETRY_STEP_S)):
            if (found := attempt()) is not None:
                return found
            self.sleep(RETRY_STEP_S)
        return attempt()

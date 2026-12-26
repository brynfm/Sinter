"""Heavy test runs share this machine's test slots, per user: slot i = an OS lock on turn.lock (slot 0, the name old
runners lock) or turn-<i>.lock, which the OS frees when its holder dies (never judged by age or pid). A run takes the
slots it needs, all or none (slot count, need, reserve: testing_slots.py); beside another holder only while free memory
holds every holder's reserve. turn.info / turn-<i>.info beside each says who holds it, its memory reserve, slots,
record folder and units: for the waiting line, the memory check, a shared unit, and runs the holder starts itself
(nested over any of its slots). A folder or filesystem that cannot lock: the run goes on unqueued. A run with a key
waits in queue order (testing_queue.py: a project with a run under way after the others, then the longest wait
against its own length): only the head tries the slots, and one
that waits for its own project's run lets the next try (testing_aside.py); a wait that ends unserved leaves a
reservation. `turn --wait`: testing_turn_wait.py."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import secrets
import sys
import time
from collections.abc import Callable, Collection, Mapping
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import testing_budget
import testing_peak
import testing_slots
from testing_queue import CALL_LIMIT_SECONDS, HELD_ERRNOS, POLL_SECONDS, RESERVE_S, SECOND_NS, Queue, Ticket
from testing_slots import ALL, Need
from testing_waits import record_wait

WAIT_SECONDS = 1200         # longest wait for the turn or memory inside `run`; then PAUSED (exit 75)
QUEUE_MINUTES = 30          # `run --queue` (a background job run) waits this long for the turn, counted again from each
                            # time another run took a slot: a queue that moves is no reason to give up a place
QUEUE_LONGEST_MINUTES = 90  # that wait in all; plus the longest job run, under sessions' BACKGROUND_BUSY_MINUTES, past
                            # which the session reads idle; not counted: each heavy unit's memory wait
                            # (wait_for_memory, uncapped by --queue)
MEMORY_POLL_SECONDS = 15    # between memory readings while a lone run waits for free memory
MEMORY_WAIT_ENV = 'SINTER_TEST_MEMORY_WAIT_SECONDS'  # seconds a lone run waits for memory; unset: wait_limit(0)
HARD_CALL_LIMIT_ENV = 'SINTER_TEST_HARD_CALL_LIMIT'  # 1: the caller kills a call at CALL_LIMIT_SECONDS; 0: it does not
                            # unset: a Claude Code session moves a long call to the background (no cap); anything else
                            # (Pi workers, other harnesses) is capped so wait and run fit one call
CALL_MARGIN_SECONDS = 30    # CALL_LIMIT_SECONDS less this: room for the wait and the run in one tool call
ENV = 'SINTER_TEST_TURN'    # the holder's token, in its targets' environment: a run they start takes no turn
UNLISTED = 'unlisted'       # the token of a holder that could not write turn.info
RESERVED = re.compile(r'(.*), (place \d+ of \d+), reserved')  # what Turn.take returns when it left a reservation
SLOT_LOCK = re.compile(r'turn-(\d+)\.lock')
SHORT_SLOTS = (99, 98)      # the small lanes (testing_short.py), never a normal slot; a longer run: the second only


def folder(env: Mapping[str, str]) -> Path:
    """The same for every project, harness and config folder of this user."""
    if override := env.get('SINTER_TEST_QUEUE_DIR'):
        return Path(override)
    if sys.platform == 'win32':
        base = Path(env.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    else:
        base = Path.home() / '.local' / 'state'  # not XDG_STATE_HOME: Pi drops it, and the lock must be one
    return base / 'sinter' / 'test-queue'


def _stretched(expected: float, may_overlap: bool) -> float:
    """A run that may share the machine with another may take up to OVERLAP_FACTOR longer."""
    return expected * testing_slots.OVERLAP_FACTOR if may_overlap else expected


def hard_limited() -> bool:
    """True: wait and run must fit one tool call (the old cap). The env says so; else only a Claude Code session
    that is no Pi worker waits long."""
    asked = os.environ.get(HARD_CALL_LIMIT_ENV, '').strip().lower()
    if asked:
        return asked not in ('0', 'false', 'no')
    return not os.environ.get('CLAUDE_CODE_SESSION_ID') or bool(os.environ.get('SINTER_PI_RUN'))


def _memory_wait() -> float:
    try:
        return max(0.0, float(os.environ[MEMORY_WAIT_ENV]))
    except (KeyError, ValueError):
        return wait_limit(0.0)


def wait_for_memory(ask: Callable[[], Any], say: Callable[[str], None], sleep: Callable[[float], None] = time.sleep,
                    clock: Callable[[], float] = time.monotonic) -> Any:
    """`ask()` = the busy gate. A pause for memory is asked again every MEMORY_POLL_SECONDS up to wait_limit(0);
    a named heavy program, CPU or the end of the wait returns the gate as it stands."""
    limit = _memory_wait()
    gate, end, noted = ask(), clock() + limit, False
    while gate.pause is not None and gate.kind == 'memory' and clock() < end:
        if not noted:
            say(f'waiting for free memory ({gate.pause}), up to {limit:.0f} s')
            noted = True
        sleep(MEMORY_POLL_SECONDS)
        gate = ask()
    return gate


def wait_note(limit: float, expected: float, may_overlap: bool = False) -> str:
    """Why a paused run waited as long as it did (the PAUSED line): a run this long never waits, the wait and the run
    would not fit one tool call."""
    expected = _stretched(expected, may_overlap)
    if hard_limited() and expected >= CALL_LIMIT_SECONDS - CALL_MARGIN_SECONDS:
        alone = 'beside another run' if may_overlap else 'alone'
        return (f'not waited: this run {alone} is expected to take about {expected / 60:.0f} min, a wait plus the run '
                'would not fit one tool call')
    return f'waited {limit:.0f} s'


_spent_s = 0.0  # what this call did before the queue (the first look): a hard-limited call has that much less left


def spend(seconds: float) -> None:
    global _spent_s
    _spent_s += seconds


def wait_limit(expected: float, may_overlap: bool = False) -> float:
    """Seconds to wait when the run that follows should take at least `expected` (stretched when it may overlap
    another): the two fit one tool call when the caller hard-limits calls (HARD_CALL_LIMIT_ENV); else WAIT_SECONDS.
    Only this run's own estimate counts: never a waiting ticket's."""
    if not hard_limited():
        return float(WAIT_SECONDS)
    return max(0.0, min(WAIT_SECONDS, CALL_LIMIT_SECONDS - CALL_MARGIN_SECONDS - _spent_s
                        - _stretched(expected, may_overlap)))


def _settle_in_time(need: Need, waited: float) -> Need:
    """The need without its smaller share once it would not end inside a hard_limited caller's one tool call."""
    if need.settle is None or not hard_limited() or waited < wait_limit(need.settle.seconds, may_overlap=True):
        return need
    return dataclasses.replace(need, settle=None)


def settled(need: Need) -> Need:
    """The smaller share a need settles for, as the whole of what it asks."""
    if need.settle is None:
        return need
    return dataclasses.replace(need, slots=need.settle.slots, reserve_bytes=need.settle.reserve_bytes, settle=None)


def worktree_key(root: Path) -> str:
    """A worktree's ticket key: the same across commits, so a retry from it adopts its reservation."""
    return hashlib.sha256(str(Path(root).resolve()).encode('utf-8')).hexdigest()


def take_for(turn: Turn, root: Path, expected: float, note: Callable[[str], None], key: str = '',
             need: Need = ALL, urgent: bool = False, limit: float | None = None) -> str | None:
    """A run expected to take `expected` s takes the slots `need` asks for, in queue order when keyed (`urgent`: a
    run asked with --full goes before the waiting runs that are not). None: go ahead; else who holds them, the wait
    noted. The estimate of a run of every slot is not stretched: it is the one for running alone. `limit`: the wait
    (run --queue), else wait_limit."""
    turn.urgent = urgent
    slots = _slot_count(os.environ)
    may_overlap = need.slots is not None and min(need.slots, slots) < slots
    chosen = wait_limit(expected, may_overlap) if limit is None else limit
    holder = turn.take(os.environ, root, chosen, note, expected, key=key, need=need)
    if holder is not None:
        waited = wait_note(chosen, expected, may_overlap) if limit is None else f'waited {turn.waited_s:.0f} s'
        note(f'test turn {waited}')
    return holder


def drop_reservation(key: str) -> None:
    """A run with no heavy unit takes no ticket: it deletes the reservation its worktree left, if any. Never raises."""
    with suppress(OSError, RuntimeError):  # RuntimeError: no home folder
        Queue(folder(os.environ)).drop_reservation(key)


def paused_note(holder: str) -> str:
    """The PAUSED line. A reservation: its place and how to wait for it (the caller rules still say hold; it lapses)."""
    if found := RESERVED.fullmatch(holder):
        return (f'PAUSED: another test run holds the machine ({found[1]}): reserved ({found[2]}, lapses after '
                f'{RESERVE_S} s); to wait for it: the same testing.py run with --queue, in the background (waits '
                f'{QUEUE_MINUTES} min, longer while the queue moves); foreground: testing.py turn --wait')
    return f'PAUSED: another test run holds the machine ({holder}): run this again when it ends'


def reserved_note() -> str:
    """Added to a busy or already-running PAUSED line when Turn.reserve_place kept the run's queue place."""
    return f'queue place kept {RESERVE_S} s, if the machine frees by then'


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


def lock_path(where: Path, slot: int) -> Path:
    """Slot 0 keeps the name turn.lock: an old runner excludes every new one on it. Never deleted."""
    return where / ('turn.lock' if slot == 0 else f'turn-{slot}.lock')


def info_path(where: Path, slot: int) -> Path:
    return where / ('turn.info' if slot == 0 else f'turn-{slot}.info')


def slot_indices(where: Path, slots: int) -> list[int]:
    """Slots 0..slots-1 and every other slot lock present (a config folder with more slots made it)."""
    found = set(range(slots))
    with suppress(OSError):
        with os.scandir(where) as entries:
            found.update(int(match[1]) for entry in entries if (match := SLOT_LOCK.fullmatch(entry.name)))
    return sorted(found)


def _slot_count(env: Mapping[str, str]) -> int:
    return testing_slots.slot_count(env, testing_slots.machine_threads())


def _free(descriptor: int) -> None:
    """Unlock before close: Windows frees a closed handle's lock only when it gets to it."""
    with suppress(OSError):
        _unlock(descriptor)
    os.close(descriptor)


def _free_all(held: list[tuple[int, int]]) -> None:
    for _, descriptor in held:
        with suppress(OSError):
            _free(descriptor)


def _lock_free(where: Path, slot: int = 0) -> bool:
    """The slot is free now: a probe takes it and lets go at once. False only when the lock call says another run
    holds it; a lock file that cannot be opened cannot tell, and the real run then goes on unqueued: free."""
    try:
        descriptor = _open(where, slot)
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


def _still_held(where: Path, seen: list[int]) -> list[int]:
    """Of slots just seen held, those held on a second probe: a probe (held(), --plan, turn --wait) holds a slot for an
    instant only, a run for its whole length. Overlap counts runs, never probes."""
    return [slot for slot in seen if not _lock_free(where, slot)]


def _open(where: Path, slot: int = 0) -> int:
    where.mkdir(parents=True, exist_ok=True)
    path = lock_path(where, slot)
    try:
        return os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOINHERIT', 0))
    except OSError:  # a sandbox may read the folder and not write it: a read-only handle locks as well
        return os.open(path, os.O_RDONLY | getattr(os, 'O_NOINHERIT', 0))


def _holder_reserves(infos: Mapping[int, Mapping[str, Any]]) -> list[int]:
    """The memory each holder has yet to take, from their slot infos (a run of two slots writes its reserve in both):
    its reserve less what its processes hold now, which free memory already leaves out; what they hold unknown: the
    whole reserve. A holder with no readable reserve counts one worker's share."""
    reserves: dict[Any, int] = {}
    for slot, info in infos.items():
        token, reserve = info.get('token'), info.get('reserve_bytes')
        plain = isinstance(reserve, int) and not isinstance(reserve, bool) and reserve >= 0
        unknown = not plain or token == UNLISTED or not isinstance(token, str)
        if unknown:
            reserves[(slot,)] = int(testing_budget.workers_gib(1) * testing_budget.GIB)
        elif token not in reserves:
            reserves[token] = max(reserve - testing_peak.holder_rss(info), 0)
    return list(reserves.values())


def _info(where: Path, slot: int = 0) -> dict[str, Any]:
    try:
        found = json.loads(info_path(where, slot).read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def _since_ns(info: Mapping[str, Any]) -> int:
    """When the info's run took its slots (wall ns); -1 when it does not say (an old runner): never later than any."""
    value = info.get('since_ns')
    return value if isinstance(value, int) and not isinstance(value, bool) else -1


def _folder_key(text: str) -> str:
    return os.path.normcase(os.path.realpath(text))


def _same_folder(written: Any, own: str) -> bool:
    """One record folder however written: case (Windows), `..`, links. Empty or not text: none."""
    if not (isinstance(written, str) and written and own):
        return False
    try:
        return _folder_key(written) == _folder_key(own)
    except (OSError, ValueError):  # a path the OS refuses to resolve: compared as written
        return written == own


def running_projects(where: Path) -> set[str]:
    """The projects whose runs hold a slot now, a small lane too."""
    named = {slot: project for slot in slot_indices(where, 1)
             if isinstance(project := _info(where, slot).get('project'), str) and project}
    return {project for slot, project in named.items() if not _lock_free(where, slot)}


def _last_taken_ns(where: Path, slots: int) -> int:
    """When a run last took a normal slot (wall ns); 0: none says."""
    found = (_info(where, slot).get('taken_s') for slot in range(slots))
    return max((int(taken * SECOND_NS) for taken in found if isinstance(taken, (int, float))), default=0)


def _shared_unit(info: Mapping[str, Any], record_folder: str, units: Collection[str]) -> str | None:
    """A unit the info's run runs too, in the same record folder; None: none."""
    listed = info.get('units') if isinstance(info.get('units'), list) else []
    shared = testing_slots.shared_units(units, [unit for unit in listed if isinstance(unit, str)])
    return shared[0] if shared and _same_folder(info.get('record_folder'), record_folder) else None


def _holder_text(info: Mapping[str, Any], project: Path | str) -> str:
    whose = 'this project' if info.get('project') == str(project) else 'another project'
    since, until = info.get('since'), info.get('until')
    free = f', expected free ~{until}' if isinstance(until, str) else ''
    return f'{whose}, since {since}{free}' if isinstance(since, str) else whose


def _free_order(info: Mapping[str, Any]) -> tuple[int, float]:
    """Expected free first by the epoch time (HH:MM text alone misorders across midnight); an info without it last."""
    epoch = info.get('until_epoch_s')
    plain = isinstance(epoch, (int, float)) and not isinstance(epoch, bool)
    return (0, float(epoch)) if plain else (1, 0.0)


def _holder(where: Path, project: Path | str, held: list[int] | None = None, slots: int = 1) -> str:
    """Who holds the slots, as their infos tell; read without touching a lock. One slot: the holder of turn.lock.
    More: how many are held, and the holder expected free first (else the lowest held slot)."""
    if not held:
        return _holder_text(_info(where), project)
    infos = [_info(where, slot) for slot in sorted(held)]
    ending = [info for info in infos if isinstance(info.get('until'), str)]
    text = _holder_text(min(ending, key=_free_order) if ending else infos[0], project)
    normal = [slot for slot in held if slot not in SHORT_SLOTS]  # a small lane is no normal slot
    lane = ' (and a small lane)' if len(normal) < len(held) else ''
    return text if slots == 1 else f'{len(normal)} of {len(set(range(slots)) | set(normal))} slots held{lane}: {text}'


def held(env: Mapping[str, str]) -> int:
    """How many slots runs hold now, without keeping any (--plan). 0 where that cannot be told."""
    try:
        where = folder(env)
        return sum(not _lock_free(where, slot) for slot in slot_indices(where, _slot_count(env))
                   if slot not in SHORT_SLOTS)
    except RuntimeError:  # no home folder
        return 0


def nested(env: Mapping[str, str]) -> bool:
    """A run started by the turn's holder: it takes no ticket and drops none."""
    try:
        return _nested(env, folder(env))
    except RuntimeError:  # no home folder
        return False


def plan_notes(env: Mapping[str, str]) -> list[str]:
    """--plan's turn lines, read only: slots held; tickets blocking by their written time (never a lock probe)."""
    taken, slots = held(env), _slot_count(env)
    if slots == 1:
        notes = ['test turn held by another run: a heavy run would wait for it'] if taken else []
    else:
        every = ': a heavy run would wait for one' if taken >= slots else ''
        notes = [f'test slots: {taken} of {slots} held{every}'] if taken else []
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
    """Started by a run that holds slots now: a slot whose info names its token is held (a holder that could not
    write its info: any slot held). Every info is read before any probe; only the token's own slots are probed. A
    stale token on free slots: not nested."""
    token = env.get(ENV)
    if not token:
        return False
    indices = slot_indices(where, 1)  # every slot ever held has its lock file
    own = [slot for slot in indices if token == UNLISTED or _info(where, slot).get('token') == token]
    return any(not _lock_free(where, slot) for slot in own)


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
        self.descriptors: list[tuple[int, int]] = []  # (slot, fd) held now; renamed from one descriptor on purpose
        self.token: str | None = None
        self.nested = False
        self.now_ns = now_ns                # the tickets' clock: wall time, the same in every run
        self.queue: Queue | None = None
        self.ticket: Ticket | None = None   # held while waiting; None once taken or left as a reservation
        self.taken: Ticket | None = None    # its file deleted on taking the slots; release tries once more
        self.key = ''  # the caller's worktree key (not --plan): its reservation goes unless take() owns the ticket
        self.where: Path | None = None      # the slots' folder, once tried
        self.slot_count = 1
        self.need: Need = ALL
        self.overlap: set[int] = set()      # other slots seen held while this run held its own
        self.taken_ns = 0                   # wall time this run took its slots: an info written since = a later run
        self.units_seen: dict[str, tuple[int, set[int]]] = {}  # unit -> (its start, wall ns; its overlap)
        self.info: dict[str, Any] = {}      # what this run's slot infos say; since_ns once its first unit starts
        self.memory_gated = False           # the last failed try was the memory check
        self.refused = ''                   # why the last try failed: 'order' (others first), 'slots', 'unit', 'memory'
        self.waited_for: dict[str, float] = {}  # seconds this wait spent on each of those
        self.waited_s = 0.0
        self.records: Path | None = None  # the record folder: take() writes its wait there (testing_waits)
        self.lane = ''                      # holds a small lane's slot: 'short' run (try_short), 'small' (a longer one)
        self.small: Need | None = None      # a queued run that may take a small lane too: its need there
        self.urgent = False                 # its ticket joins before the waiting tickets that are not (take_for)
        self.settled = ''                   # why it took need.settle's slots, not all it asked for; '': it did not
        self.queue_limit: float | None = None  # run --queue: seconds to wait for the turn in place of wait_limit

    def nap(self, seconds: float, sleep: Callable[[float], None]) -> None:
        """One sleep of a wait, counted to what the last try was refused for."""
        sleep(seconds)
        self.waited_for[self.refused] = self.waited_for.get(self.refused, 0.0) + seconds

    def child_env(self) -> dict[str, str]:
        return {ENV: self.token} if self.token and not self.nested else {}

    def try_take(self, where: Path, project: Path | str, expected: float = 0.0, need: Need = ALL,
                 slots: int | None = None) -> str | None:
        """None: the slots `need` asks for held by us now. '' is never returned: else who holds them. OSError: this
        folder cannot lock. `slots` None: the slot count this machine and environment give."""
        return self._try_slots(where, project, expected, need, _slot_count(os.environ) if slots is None else slots,
                               keep=True)

    def try_short(self, where: Path, project: Path | str, expected: float, need: Need, longer: bool = False
                  ) -> str | None:
        """A small lane's slot, never queued: None = held by us now; else who holds them, or why the other
        holders refuse (their memory, a shared unit). Counted like any slot. OSError: cannot lock. A machine of one
        normal slot has one lane. `longer`: never the first lane, the one kept for short runs."""
        if self.descriptors:
            raise AssertionError('this run holds slots already: release them first')
        self.memory_gated = False  # only this try's refusal names the pause reason
        slots = _slot_count(os.environ)
        lanes = SHORT_SLOTS[int(longer):min(slots, len(SHORT_SLOTS))]
        for mine in lanes:
            try:
                descriptor = _open(where, mine)
            except OSError:
                if mine == SHORT_SLOTS[0]:
                    raise
                continue  # cannot be made here: absent
            try:
                _lock(descriptor)
                break
            except OSError as err:
                os.close(descriptor)
                if err.errno not in HELD_ERRNOS:
                    raise
        else:
            self.refused = 'slots'
            ends_first = min((_info(where, slot) for slot in lanes), key=_free_order, default={})
            return f'small lanes: {_holder_text(ends_first, project)}'
        others = _still_held(where, [slot for slot in slot_indices(where, slots)
                                     if slot != mine and not _lock_free(where, slot)])
        try:
            refusal = self._refusal(where, project, need, slots, others)
        except BaseException:
            _free(descriptor)
            raise
        if refusal is not None:
            _free(descriptor)
            return refusal
        self._keep(where, project, expected, need, slots, [(mine, descriptor)])
        self.overlap |= set(others)
        self.lane = 'short'
        return None

    def _try_slots(self, where: Path, project: Path | str, expected: float, need: Need, slots: int,
                   keep: bool) -> str | None:
        """The whole need, else what it settles for (Need.settle): a run of a few units starts on one free slot
        rather than hold it empty until it has two. None or the refusal, as _try_need."""
        self.settled = ''
        refusal = self._try_need(where, project, expected, need, slots, keep)
        if refusal is None or need.settle is None:
            return refusal
        still = self._try_need(where, project, need.settle.seconds, settled(need), slots, keep)
        if still is None:
            self.settled = refusal
        return still

    def _try_need(self, where: Path, project: Path | str, expected: float, need: Need, slots: int,
                  keep: bool) -> str | None:
        """All or none, never blocking: None = the need fits now (held when `keep`, else every lock let go at once);
        else who holds what it waits for. A lock it cannot get is held by another: every slot it took goes, the next
        poll tries again; a refused lock free on a second probe (a probe's instant) gets one pass more, never a refusal
        on its last holder's stale info. A holder between its lock and its info write shows its last holder's info,
        judged by that once; the per-unit lock still stops a second run of one unit. A run of some slots whose share
        cannot all be opened here (a folder it cannot write) runs only alone, on the slots it can open."""
        if keep and self.descriptors:  # a second take would drop the held locks unreleased
            raise AssertionError('this run holds slots already: release them first')
        for last in (False, True):
            kept, others, refusal = self._pass(where, project, need, slots)
            if refusal is None or last or _still_held(where, others) == others:
                break
            _free_all(kept)
        if refusal is not None or not keep:
            _free_all(kept)
            return refusal
        self._keep(where, project, expected, need, slots, kept)
        self.overlap |= set(_still_held(where, others))  # a probe's instant lock seen in the take: no overlap
        return None

    def _pass(self, where: Path, project: Path | str, need: Need,
              slots: int) -> tuple[list[tuple[int, int]], list[int], str | None]:
        """One pass over the slot locks: (the locks kept, other slots held, the refusal or None)."""
        self.memory_gated = False
        indices = slot_indices(where, slots)
        whole = need.slots is None
        candidates = set(indices) - set(SHORT_SLOTS) if whole else set(range(slots))  # some slots: never a foreign one
        kept: list[tuple[int, int]] = []
        others: list[int] = []
        openable = 0
        try:
            for slot in indices:
                try:
                    descriptor = _open(where, slot)
                except OSError:
                    if slot == 0:
                        raise  # as before slots: the caller's unqueued fallback
                    continue  # cannot be made or opened here: absent, neither wanted nor counted
                wanted = slot in candidates
                openable += wanted
                try:
                    _lock(descriptor)
                except OSError as err:
                    os.close(descriptor)
                    if err.errno not in HELD_ERRNOS:
                        raise
                    others.append(slot)
                    continue
                if wanted and (whole or len(kept) < min(need.slots, slots)):
                    kept.append((slot, descriptor))
                else:
                    _free(descriptor)
            share = openable if whole else min(need.slots, slots)
            if len(kept) < min(share, openable) or (openable < share and others):
                self.refused = 'slots'
                return kept, others, _holder(where, project, others, slots)
            return kept, others, self._refusal(where, project, need, slots, others)
        except BaseException:  # the caller never sees the locks taken so far
            _free_all(kept)
            raise

    def _refusal(self, where: Path, project: Path | str, need: Need, slots: int, others: list[int]) -> str | None:
        """Enough slots free: whether the other holders let this run start beside them. An old-format holder (no
        slots list in its info: an old runner, or unreadable) holds every slot; a holder of the same record folder
        running one of this run's units waits for it (testing_copies.turn_names: which names are shared); else the memory
        check."""
        if not others:
            return None
        holder = _holder(where, project, others, slots)
        infos = {slot: _info(where, slot) for slot in others}
        if any(not isinstance(info.get('slots'), list) for info in infos.values()):
            self.refused = 'slots'
            return holder
        for info in infos.values():
            if (shared := _shared_unit(info, need.record_folder, need.units)) is not None:
                self.refused = 'unit'
                return f'{shared} running in another run: {holder}'
        free = testing_budget.read_memory()  # before what the holders hold: one ending in between counts as held
        short = testing_slots.memory_short(need.reserve_bytes, _holder_reserves(infos), lambda: free)
        if short is None:
            return None
        self.memory_gated, self.refused = True, 'memory'
        return f'{holder}, {short}'

    def _keep(self, where: Path, project: Path | str, expected: float, need: Need, slots: int,
              kept: list[tuple[int, int]]) -> None:
        self.descriptors, self.token, self.where = kept, secrets.token_hex(8), where
        self.need, self.slot_count, self.taken_ns = need, slots, time.time_ns()
        now = datetime.now()
        info: dict[str, Any] = {'token': self.token, 'project': str(project), 'since': now.strftime('%H:%M')}
        if expected > 0:  # the holder's own estimate (testing_lanes.turn_or_holder): waiters retry at the right moment
            until = now + timedelta(seconds=expected)
            # epoch: orders across midnight; not from `until`, an hour off when the clock changes in between
            info.update(until=until.strftime('%H:%M'), until_epoch_s=time.time() + expected)
        info.update(pid=os.getpid(), taken_s=self.taken_ns / SECOND_NS)  # what it holds now: _holder_reserves
        info.update(reserve_bytes=need.reserve_bytes, slots=[slot for slot, _ in kept],
                    record_folder=need.record_folder, units=list(need.units))
        self.info = info
        self._write_infos()

    def _write_infos(self, slots: list[tuple[int, int]] | None = None) -> None:
        if self.where is None:
            return
        for slot, _ in self.descriptors if slots is None else slots:
            try:
                info_path(self.where, slot).write_text(json.dumps(self.info), encoding='utf-8')
            except OSError:
                self.token = UNLISTED  # read-only folder: the locks stand, waiters see no holder details

    def others_held(self) -> list[int]:
        """Slots another run holds now (a probe each, let go at once). They join `overlap`, and so does every slot
        whose run started a unit since this run took its own (taken_since): one that came and went between two
        probes too. None held: []."""
        if self.where is None or not self.descriptors:
            return []
        found = _still_held(self.where, [slot for slot in self._other_slots() if not _lock_free(self.where, slot)])
        self.overlap |= set(found) | set(self.taken_since(self.taken_ns))
        return found

    def others_reserves(self) -> list[int]:
        """Memory reserves of the other runs holding slots now, one per holder (a short-lane run included): what a
        unit of this run must leave them beside its own."""
        if self.where is None:
            return []
        return _holder_reserves({slot: _info(self.where, slot) for slot in self.others_held()})

    def _other_slots(self) -> list[int]:
        own = {slot for slot, _ in self.descriptors}
        return [slot for slot in slot_indices(self.where, self.slot_count) if slot not in own] if self.where else []

    def taken_since(self, since_ns: int) -> list[int]:
        """Other slots whose run started its first unit at or after `since_ns` (wall ns), held now or let go: their
        infos' since_ns. Never a probe, a failed try, turn --wait, or a run that took slots and ran nothing (paused
        before its first unit, or all reused). None held: []."""
        if self.where is None or not self.descriptors:
            return []
        return [slot for slot in self._other_slots() if _since_ns(info := _info(self.where, slot)) >= since_ns
                and info.get('token') != self.token]  # a slot this run gave back names it until its next holder

    def unit_started(self, unit: str) -> None:
        """`unit` launches now: its overlap opens with the slots another run holds now. The first one writes this
        time (since_ns) into this run's slot infos: from then on this run is overlap for another, even once it ends."""
        if not self.descriptors:
            return
        start = time.time_ns()
        if 'since_ns' not in self.info:
            self.info['since_ns'] = start
            self._write_infos()
        self.units_seen[unit] = (start, set(self.others_held()))

    def unit_ended(self, unit: str) -> None:
        """After `unit` ran: its overlap adds the slots held now and those another run took while it ran."""
        if unit in self.units_seen:
            start, seen = self.units_seen[unit]
            seen |= set(self.others_held()) | set(self.taken_since(start))

    def reserve_place(self) -> bool:
        """A run that took its slots from the queue and pauses before its first heavy unit: its ticket stands again as
        a reservation (its need kept), ahead of every ticket that joined since. Call while the slots are still held:
        a newcomer never gets between. True: release leaves it; False: release still retries the delete."""
        if self.taken is None or self.queue is None:
            return False
        if not self.queue.restore(self.taken, self.now_ns()):
            return False
        self.taken = None
        return True

    def run_fields(self, unit: str | None = None) -> dict[str, Any]:
        """What a run line records of the slots: none held -> {}. `overlap`: the other slots held while `unit` ran
        (unit_started/unit_ended; the full command is one unit too); a line of no unit launched here (the full tier's
        summary over its targets): every one seen while this run held its own."""
        if not self.descriptors:
            return {}
        seen = self.units_seen.get(unit) if unit is not None else None
        overlap = seen[1] if seen is not None else self.overlap | set(self.taken_since(self.taken_ns))
        return {'slots': [slot for slot, _ in self.descriptors], 'overlap': sorted(overlap),
                'turn_wait_s': round(self.waited_s, 1), **({'lane': self.lane} if self.lane else {}),
                **({'settled': self.settled} if self.settled else {})}

    def poll(self, queue: Queue, key: str, now_ns: int, project: Path | str = '', expected: float = 0.0,
             need: Need = ALL, slots: int | None = None) -> str | None:
        """One step of a wait in queue order: join once, else touch the ticket; only the head tries the slots. A
        head by passing over an older ticket lets its slots go when that one no longer steps aside once they are held.
        None: held by us now, the ticket gone. Else who holds it, and this run's place. OSError: join or lock failed."""
        if self.ticket is None:
            self._join(queue, key, expected, now_ns, need, project)
        else:
            queue.refresh(self.ticket)
        ticket, where = self.ticket, queue.tickets.parent
        # They import this module: imported when called.
        from testing_aside import steps_aside  # noqa: PLC0415
        from testing_give_back import somebody_waits  # noqa: PLC0415
        count_slots = _slot_count(os.environ) if slots is None else slots
        if self.small is not None and self._try_small(where, project, expected, count_slots):
            self.taken = ticket
            self._leave(keep=False, now_ns=now_ns)
            return None
        head, place, count = queue.order(ticket, steps_aside(where, ticket, count_slots))
        if head is not ticket:  # never touch a slot lock out of turn: a probe at the release instant could take it
            ahead = place - 1   # turn.info names the last holder only: it may be gone, the head next
            runs = 'run' if ahead == 1 else 'runs'
            self.refused = 'order'
            return f'{ahead} {runs} queued ahead, last holder {_holder(where, project)}, place {place} of {count}'
        shared = need.settle is not None and somebody_waits(where, need, count_slots, ticket)
        holder = self.try_take(where, project, need.settle.seconds if shared else expected,
                               settled(need) if shared else need, slots)
        if holder is None and shared:
            self.settled = 'other runs wait'
        if holder is None and place > 1:
            mine = [slot for slot, _ in self.descriptors]
            aside = steps_aside(where, ticket, count_slots, mine, self.need.reserve_bytes)
            if queue.order(ticket, aside)[0] is not ticket:
                self._let_go()
                holder, self.refused = 'an older run goes first', 'order'
        if holder is None:
            self.taken = ticket
            self._leave(keep=False, now_ns=now_ns)
            return None
        return f'{holder}, place {place} of {count}'

    def _try_small(self, where: Path, project: Path | str, expected: float, slots: int) -> bool:
        """A long run that gains nothing from a normal slot's workers takes a small lane while every normal slot is
        held by test runs: with one free it goes in the queue's order; never beside a `hold` (no units, its memory
        unknown). It may take memory a run before it waits for."""
        if any(_lock_free(where, slot) or not _info(where, slot).get('units') for slot in range(slots)):
            return False
        if self.try_short(where, project, expected, self.small, longer=True) is not None:
            self.memory_gated = False  # the queue's own answer names the wait
            return False
        self.lane = 'small'
        return True

    def give_back(self, keep: int) -> None:
        """Down to `keep` slots, the share need.settle asks for, while the run goes on: the others and their memory go
        to the run that waits."""
        going, self.descriptors = self.descriptors[keep:], self.descriptors[:keep]
        self.need, self.settled = settled(self.need), 'gave a slot back to a waiting run'
        self.info.update(slots=[slot for slot, _ in self.descriptors], reserve_bytes=self.need.reserve_bytes)
        for name in ('until', 'until_epoch_s'):  # expected on every slot: too early now
            self.info.pop(name, None)
        for slots in (self.descriptors, going):  # a let-go slot's info is read until its next holder writes its own
            self._write_infos(slots)
        _free_all(going)

    def take(self, env: Mapping[str, str], project: Path | str, limit: float, say: Callable[[str], None],
             expected: float = 0.0, clock: Callable[[], float] = time.monotonic,
             sleep: Callable[[float], None] = time.sleep, key: str = '', need: Need = ALL) -> str | None:
        """None: go ahead (held, nested, or unqueued after a note). Else who still holds it after `limit` seconds;
        with a key, in queue order, and the ticket then kept as a reservation (', reserved'). No key: unqueued.
        Nested (started by a holder of any slot): no lock, no ticket. A wait of a second or more leaves a line in
        self.records, however it ends."""
        if self.descriptors:  # before joining: a second take would queue a ticket it can never use
            raise AssertionError('this run holds slots already: release them first')
        started_ns, started, got = self.now_ns(), clock(), False
        self.waited_for = {}
        try:
            holder = self._take(env, project, limit, say, expected, clock, sleep, key, need)
            got = holder is None
            return holder
        finally:
            record_wait(self.records, started_ns, clock() - started, got, self.waited_for, need)

    def _take(self, env: Mapping[str, str], project: Path | str, limit: float, say: Callable[[str], None],
              expected: float, clock: Callable[[], float], sleep: Callable[[float], None], key: str,
              need: Need) -> str | None:
        self.key = ''  # from here this call owns the ticket: release must not drop a reservation it leaves
        try:
            where = folder(env)
            if _nested(env, where):
                self.nested = True
                return None
            slots = _slot_count(env)
            queue, readable, unqueued = (Queue(where, self.now_ns, sleep) if key else None), None, ''
            started_ns = self.now_ns()
            need = _settle_in_time(need, 0.0)
            settle = need.settle
            if queue is not None:
                try:  # ticket first, then the listing: no window between looking and joining
                    self._join(queue, key, expected, started_ns, need, project)
                except OSError as err:  # order lost, the slot locks still hold; tickets it can read still go first
                    queue, readable = None, queue
                    unqueued = f'test turn queue unavailable ({err}): running unqueued'
            # hold --wait-seconds as long as --queue's wait is one too
            queued = limit >= QUEUE_MINUTES * 60 and queue is not None and not hard_limited()
            longest = max(limit, QUEUE_LONGEST_MINUTES * 60.0) if queued else limit
            started, told = clock(), False
            while True:
                need = _settle_in_time(need, clock() - started)
                if self.ticket is not None:
                    self.ticket.settle = need.settle
                self.memory_gated = False  # only this try's refusal names the pause reason, never an earlier one's
                if queue is not None:
                    holder = self.poll(queue, key, self.now_ns(), project, expected, need, slots)
                elif readable is not None and _older_waiting(readable, started_ns):
                    holder, self.refused = f'{_holder(where, project)}, older runs waiting first', 'order'
                else:
                    holder = self.try_take(where, project, expected, need, slots)
                if unqueued:  # said after the first try; a lock error in it skips this: its note is the only one
                    say(unqueued)
                    unqueued = ''
                self.waited_s = waited = clock() - started
                if holder is None:
                    return None
                moved = max(_last_taken_ns(where, slots) - started_ns, 0) / SECOND_NS if longest > limit else 0.0
                left = min(limit + moved, longest) - waited
                if left <= 0:
                    if queue is None:
                        return holder
                    if self.ticket is not None:
                        self.ticket.settle = settle  # the next try starts its wait anew
                    self._leave(keep=True, now_ns=self.now_ns())
                    return f'{holder}, reserved'
                if not told:
                    deadline = datetime.now() + timedelta(seconds=left)
                    more = f', longer while the queue moves, {longest:.0f} s at most' if longest > limit else ''
                    say(f'waiting for another test run ({holder}), up to {limit:.0f} s (until {deadline:%H:%M:%S})'
                        + more)
                    told = True
                self.nap(min(POLL_SECONDS, left), sleep)
        except (OSError, RuntimeError) as err:  # RuntimeError: no home folder
            self._leave(keep=False, now_ns=self.now_ns())  # running unqueued: a held ticket would block the rest
            say(f'cannot take the test turn ({err}): running without waiting for other runs')
            return None

    def _let_go(self) -> None:
        """Slots taken and given back before anything ran."""
        held, self.descriptors = self.descriptors, []
        _free_all(held)
        self.token, self.settled, self.info, self.overlap = None, '', {}, set()

    def _join(self, queue: Queue, key: str, expected: float, now_ns: int, need: Need = ALL,
              project: Path | str = '') -> None:
        self.ticket, self.queue = queue.join(key, expected, need, self.urgent, str(project)), queue
        with suppress(OSError):  # best effort: an error here must not pass for a failed join
            queue.clean(now_ns)  # litter of runs long gone

    def _leave(self, keep: bool, now_ns: int) -> None:
        """keep: a reservation, release then does nothing. Else the ticket is deleted."""
        if self.ticket is not None and self.queue is not None:
            self.queue.leave(self.ticket, keep, now_ns)
        self.ticket = None

    def release(self) -> None:
        self._leave(keep=False, now_ns=self.now_ns())  # a wait cut short: its ticket goes
        if self.taken is not None:
            with suppress(OSError):  # gone already, or a reader's handle still refuses the delete
                os.remove(self.taken.path)
            self.taken = None
        held, self.descriptors = self.descriptors, []
        _free_all(held)
        self.drop_reservation()  # a run that returned before asking for the turn leaves no orphan

    def drop_reservation(self) -> None:
        """No ticket taken: the reservation this run's worktree left goes, once."""
        if self.key:
            drop_reservation(self.key)  # the module function
            self.key = ''

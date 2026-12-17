"""pi local setup --fit (j374 spec D1, D2): the largest context up to the asked -c that fits this machine's one NVIDIA
card, fixed at setup (never sized per run). Here: the one reader of pi/local-limits.json (diskFloorGb for fetch, the
fit's four keys); the start command's context argument; the pure rule fit_context (loads through an injected `load`);
run_fit, its trial loads on unsaved provider objects through the real acquire and stop_server. Footprint of a load =
card used with the server up - used just before that load. Every non-success stops a trial server still up; the
caller holds server.lock for the whole fit and writes nothing until it succeeds. Seams SLEEP, MONOTONIC, NOW.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import sessions_busy
from sessions_base import Refusal
from sessions_gpu import GpuBusy, GpuUnreachable, Waiter, blocking_holder, holder_text, job_open, server_of
from sessions_pi_local import LocalProvider, provider_checksum
from sessions_pi_server import (RAM_SPARE_GB, MachineBusy, NotLoaded, NotReady, OutOfMemory, acquire, live_servers,
                                stop_server)
from sessions_pi_server_stop import _pidfile, server_json, woken_of

LIMITS_FILE = Path(__file__).resolve().parent / 'pi' / 'local-limits.json'
LIMIT_RULES = {
    'diskFloorGb': 'a number of GB, 0 or more; pi local fetch checks the disk with it',
    'vramReserveGb': 'a number of GiB above 0: card memory the server may not take',
    'othersVramMaxGb': 'a number of GiB above 0: video memory other programs may hold while a fit measures',
    'contextFloor': 'a whole number of tokens above 0, a multiple of contextStep: the least context --fit accepts',
    'contextStep': 'a whole number of tokens above 0: --fit sizes the context in these steps',
    'unifiedShare': 'a number above 0, at most 1: the share of RAM a unified GPU may take, checked before a download',
    'kvFactor': 'a number of 1 or more: model file size times this = weights, buffers and runtime before a download',
    'contextGbPer32k': 'a number of GiB above 0: context memory per 32768 tokens, estimated before a download',
    'smokeSeconds': 'a number of seconds above 0: the one total deadline of the pi smoke chat request',
    'smokeMaxTokens': 'a whole number of tokens above 0: the most the pi smoke request lets the model write',
}
WHOLE_KEYS = ('contextFloor', 'contextStep', 'smokeMaxTokens')


def _in_range(key: str, value: float) -> bool:
    if key == 'diskFloorGb':
        return value >= 0
    if key == 'unifiedShare':
        return 0 < value <= 1
    if key == 'kvFactor':
        return value >= 1
    return value > 0
CONTEXT_FLAGS = ('-c', '--ctx-size')  # llama.cpp
SLOT_FLAGS = ('-np', '--parallel')  # llama.cpp splits -c over its slots
WHOLE = re.compile(r'[0-9]+')
SETTLE_SECONDS, SETTLE_PAUSE_SECONDS, SETTLE_GB = 30.0, 1.0, 0.5  # after each stop: card back within SETTLE_GB
SLEEP = time.sleep
MONOTONIC = time.monotonic


def _now() -> datetime:
    return datetime.now(timezone.utc)


NOW = _now  # a fresh stamp per load: a fit can take minutes

LIMITS_UNUSABLE = '{path} gives no usable {key} ({detail}): schema 1, {rule}.'
FIT_NO_CONTEXT = ('--fit sizes the context the start command gives: it needs exactly one -c N or --ctx-size N (or -c=N, '
                  '--ctx-size=N), N a whole number of at least {floor} tokens. Add it, then run again.')
FIT_PARALLEL = ('--fit needs one slot: the start command gives {flag} {value}, and llama.cpp splits the context over its '
                'slots. Use --parallel 1, then run again.')
FIT_GPU_BUSY = ('Other programs hold {used:.2f} GiB of video memory (more than othersVramMaxGb, {limit:g} GiB), so --fit '
                'cannot measure the server: close programs that use the graphics card, then run again. Nothing was '
                'set up.')
FIT_GPU_HELD = ('GPU held by {kind}: {holder}, so --fit cannot measure the card now: run again once it ends (sessions.py '
                'gpu shows the holds). Nothing was set up.')
FIT_NONE = ('This machine cannot run {model} with {floor} context and {reserve:g} GiB of video memory left: use an API '
            'model. Nothing was set up.')
FIT_START_FAILED = ('{failure}\n--fit cannot size the context: the server did not start at the least context ({floor}) '
                    "for a reason other than memory. Fix what its log names (the model file, the runner's files, a "
                    'start flag), then run again. Nothing was set up.')
FIT_NOT_ON_CARD = ('The server took {footprint:.2f} GiB of video memory at {context} context, under half its model file '
                   '({model}, {size:g} GiB): it did not load onto the graphics card (a runner without its CUDA files '
                   "runs on the processor). Check the runner's CUDA files, then run again. Nothing was set up.")
FIT_NO_MEMORY = ('This machine cannot run {model} with {context} context and {spare:g} GiB of memory left ({free:.1f} GiB '
                 'available with it up): close programs, or use an API model. Nothing was set up.')
FIT_UNSTABLE = ('Video memory did not come back within {seconds:g} s of stopping a trial load ({used:.2f} GiB in use, '
                '{before:.2f} GiB before it), so --fit cannot measure: close programs that use the graphics card, then '
                'run again. Nothing was set up.')
FIT_NO_READER = ('--fit skipped: no video memory reader here (it reads one NVIDIA card with nvidia-smi), so the context '
                 'stays {asked}; setup goes on and measures once. If the server runs out of memory, give a smaller -c '
                 'by hand and run setup again.')
FIT_MULTI_GPU = ('--fit skipped: this machine has {cards} graphics cards and --fit measures one, so the context stays '
                 '{asked}; setup goes on and measures once. If the server runs out of memory, give a smaller -c by '
                 'hand and run setup again.')
FIT_READER_LOST = 'The video memory reader (nvidia-smi) stopped answering for one card during --fit: run again.'
FIT_DONE = 'Fit {name}: context {context} (asked {asked}); server {footprint:.2f} GiB of {total:.2f} GiB, {left:.2f} GiB ' \
           'left (reserve {reserve:g} GiB)'
FIT_SMALLER = '; smaller than asked: {asked} needs about {more:.1f} GiB more'


# -- limits -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FitLimits:
    vram_reserve_gb: float  # server budget = card total - this; differs from VRAM_SPARE_GB (the run-time start check)
    others_vram_max_gb: float
    context_floor: int
    context_step: int


def _unusable(key: str, detail: object) -> Refusal:
    return Refusal(LIMITS_UNUSABLE.format(path=LIMITS_FILE, key=key, detail=detail, rule=LIMIT_RULES[key]))


def local_limit(key: str) -> float:
    """One value of pi/local-limits.json (schema 1), the one place each lives, checked by its rule (LIMIT_RULES);
    Refusal naming `key` when the file or the value cannot be used. Only `key` is checked: a bad fit value never
    stops pi local fetch."""
    try:
        data: Any = json.loads(LIMITS_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise _unusable(key, error) from None
    value = data.get(key) if isinstance(data, dict) and data.get('schema') == 1 else None
    if (not isinstance(value, (int, float)) or isinstance(value, bool)
            or (key in WHOLE_KEYS and not isinstance(value, int)) or not math.isfinite(value)
            or not _in_range(key, value)):
        raise _unusable(key, f'{key} {value!r}')
    return value


def fit_limits() -> FitLimits:
    step, floor = int(local_limit('contextStep')), int(local_limit('contextFloor'))
    if floor % step:
        raise _unusable('contextFloor', f'contextFloor {floor} is not a multiple of contextStep {step}')
    return FitLimits(float(local_limit('vramReserveGb')), float(local_limit('othersVramMaxGb')), floor, step)


# -- the start command's context ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ContextArgument:
    index: int  # the start item holding the size
    prefix: str  # '' when the size is an item of its own; '-c=' or '--ctx-size=' when joined
    asked: int


def _flag_values(start: Sequence[str], flags: Sequence[str]) -> list[tuple[int, str, str]]:
    """(index of the value, prefix, value) per use of `flags` after the program: `-c N` or `-c=N`; a flag last
    without its value gives ''."""
    found = []
    for index in range(1, len(start)):
        item = start[index]
        if item in flags:
            found.append((index + 1, '', start[index + 1] if index + 1 < len(start) else ''))
            continue
        joined = next((flag + '=' for flag in flags if item.startswith(flag + '=')), None)
        if joined is not None:
            found.append((index, joined, item[len(joined):]))
    return found


def context_argument(start: Sequence[str], floor: int) -> ContextArgument:
    """The one context the start command gives (D1): Refusal(FIT_NO_CONTEXT) unless exactly one -c / --ctx-size with
    a whole number >= `floor`; Refusal(FIT_PARALLEL) for --parallel / -np other than 1 (more slots split the context;
    -1 may read as automatic slots in newer llama.cpp builds; T1 review M-6)."""
    found = _flag_values(start, CONTEXT_FLAGS)
    if len(found) != 1 or not WHOLE.fullmatch(found[0][2]) or int(found[0][2]) < floor:
        raise Refusal(FIT_NO_CONTEXT.format(floor=floor))
    for index, prefix, value in _flag_values(start, SLOT_FLAGS):
        if not WHOLE.fullmatch(value) or int(value) != 1:
            raise Refusal(FIT_PARALLEL.format(flag=prefix.rstrip('=') or start[index - 1], value=value or '(no value)'))
    index, prefix, value = found[0]
    return ContextArgument(index, prefix, int(value))


def with_context(start: Sequence[str], argument: ContextArgument, size: int) -> tuple[str, ...]:
    """`start` with its context set to `size`, in the flag spelling it had."""
    items = list(start)
    items[argument.index] = f'{argument.prefix}{size}'
    return tuple(items)


# -- the rule ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Fitted:
    context: int
    footprint: float  # GiB the server took at `context`
    slope: float | None  # GiB per token from two loads; None without a usable one


class Unsettled(Exception):
    """A trial stop did not give its video memory back within SETTLE_SECONDS: no later load is trusted."""

    def __init__(self, size: int, footprint: float | None, used: float = 0.0, before: float = 0.0) -> None:
        super().__init__(f'{size}: {used} GiB in use, {before} before')
        self.size, self.footprint, self.used, self.before = size, footprint, used, before


def fit_context(asked: int, floor: int, step: int, budget: float,
                load: Callable[[int], float | None]) -> Fitted | None:
    """D1 steps 2-5. `load(size)` -> the footprint (GiB) of a load at `size`, None when it did not load; verified =
    loaded with footprint <= `budget`. The asked size first; then the floor (not verified -> None: nothing fits); a
    slope from (floor, asked) when asked loaded, else from a load at twice the floor (only below asked); no slope or one
    <= 0 -> the largest verified size. Else the predicted size, floored to `step`, below asked, at least the floor,
    loaded unless verified; short -> two steps down once; else the largest verified. Unsettled from `load`: the largest
    verified size, re-raised when there is none."""
    seen: dict[int, float | None] = {}

    def verified() -> dict[int, float]:
        return {size: taken for size, taken in seen.items() if taken is not None and taken <= budget}

    def largest(slope: float | None) -> Fitted:
        size = max(verified())
        return Fitted(size, verified()[size], slope)

    def tried(size: int) -> float | None:
        seen[size] = load(size)
        return seen[size]

    try:
        at_asked = tried(asked)
        if asked in verified():
            return Fitted(asked, verified()[asked], None)
        if asked != floor:
            tried(floor)
        if floor not in verified():
            return None
        at_floor = verified()[floor]
        slope = None
        if at_asked is not None:
            slope = (at_asked - at_floor) / (asked - floor)
        elif 2 * floor < asked:
            at_double = tried(2 * floor)
            slope = None if at_double is None else (at_double - at_floor) / floor
        if slope is None or slope <= 0:
            return largest(None)
        below_asked = (asked - 1) // step * step
        size = max(floor, min(below_asked, int(floor + (budget - at_floor) / slope) // step * step))
        if size not in verified():
            tried(size)
        if size in verified():
            return Fitted(size, verified()[size], slope)
        lower = size - 2 * step
        if lower >= floor and lower > max(verified()):
            tried(lower)
        return largest(slope)
    except Unsettled as unsettled:
        seen[unsettled.size] = unsettled.footprint
        if not verified():
            raise
        return largest(None)


# -- the trial loads --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FitResult:
    context: int
    asked: int
    footprint: float  # GiB the server took at `context`
    total: float  # the card's GiB
    left: float  # GiB free on the card with the chosen load up (the desktop's share counted; T1 review M-1)
    reserve: float
    slope: float | None
    ram_gb: float | None  # available memory the chosen load took, GiB (None: no reader)

    def line(self, name: str) -> str:
        text = FIT_DONE.format(name=name, context=self.context, asked=self.asked, footprint=self.footprint,
                               total=self.total, left=self.left, reserve=self.reserve)
        if self.context < self.asked and self.slope is not None:
            text += FIT_SMALLER.format(asked=self.asked, more=(self.asked - self.context) * self.slope)
        return text + '.'


@dataclass(frozen=True)
class _Load:
    footprint: float | None
    before: float  # card used just before the load, GiB
    ram_before: float | None
    ram_up: float | None


def _card_used() -> float:
    cards = sessions_busy.gpu_cards()
    if not cards or len(cards) != 1:
        raise Refusal(FIT_READER_LOST)
    return cards[0][1]


def _held_elsewhere(env: Mapping[str, str], name: str, wake: Callable[[list[Waiter]], None]) -> None:
    """Before each card read (spec 2.2 D1, T1 review M-4): an engine step or another provider's server holding the
    GPU (a waiter a trial stop woke) -> MachineBusy (75), nothing written: the memory it takes is not this server's.
    Waiters the read's releases freed are woken."""
    try:
        holder, freed = blocking_holder(env, 'local', NOW(), [], [], job_open)
    except GpuBusy as busy:  # gpu.lock busy past its wait: a wait, as acquire treats it
        raise MachineBusy(str(busy)) from None
    except GpuUnreachable as error:
        raise Refusal(str(error)) from None
    wake(freed)
    if holder is None:
        holder = next((server for server in live_servers(env) if server_of(server) != name), None)
    if holder is not None:
        raise MachineBusy(FIT_GPU_HELD.format(kind=holder.kind, holder=holder_text(holder)))


def _settle(size: int, footprint: float | None, before: float, read: Callable[[], float],
            held: Callable[[], None]) -> None:
    """After a stop: card used (`read`) back within SETTLE_GB of the load's before-read, read every
    SETTLE_PAUSE_SECONDS up to SETTLE_SECONDS; else `held` (a GPU holder now is a wait) then Unsettled."""
    deadline = MONOTONIC() + SETTLE_SECONDS
    while True:
        used = read()
        if used <= before + SETTLE_GB:
            return
        if MONOTONIC() >= deadline:
            held()
            raise Unsettled(size, footprint, used, before)
        SLEEP(SETTLE_PAUSE_SECONDS)


def _trial(p: LocalProvider, argument: ContextArgument, size: int) -> LocalProvider:
    """The unsaved provider object of one trial load (D2): `p` with the trial context, no measure (its start check
    skips the memory halves), its own checksum."""
    trial = replace(p, start=with_context(p.start, argument, size), vram_gb=None, ram_gb=None, vram_measurable=False)
    return replace(trial, checksum=provider_checksum(trial))


def _stop_left(env: Mapping[str, str], p: LocalProvider, end_run: Callable[[str], None],
               wake: Callable[[list[Waiter]], None]) -> None:
    """A non-success: the trial server still up or starting is stopped (server.json and pidfile go, its GPU hold
    ends); a stop that fails is said, never raised over the first failure."""
    if not (server_json(env, p.name).exists() or _pidfile(env, p.name).exists()):
        return
    try:
        wake(stop_server(env, p.name, NOW(), end_run, unsaved=p))
    except (MachineBusy, Refusal) as error:
        wake(woken_of(error))
        print(error)


def run_fit(env: Mapping[str, str], p: LocalProvider, argument: ContextArgument, card_total: float, limits: FitLimits,
            model: str, model_gb: float | None, end_run: Callable[[str], None],
            wake: Callable[[list[Waiter]], None]) -> FitResult:
    """The trial loads of D1 under the caller's server.lock: before each card read, a GPU holder other than this fit
    -> MachineBusy (75); before each load, a fresh card read (other programs over othersVramMaxGb ->
    Refusal(FIT_GPU_BUSY)) and a fresh `now`; a start that ran out of memory, exited or was not ready did not load (not
    ready: tried once more at that size); busy, another server or an engine hold -> MachineBusy (75); a footprint
    under half the model file (`model_gb`) -> Refusal(FIT_NOT_ON_CARD). After each stop the card settles. Nothing
    fits -> Refusal(FIT_START_FAILED) when the floor did not load for a reason other than memory, else
    Refusal(FIT_NONE); memory left with the chosen size up under RAM_SPARE_GB -> Refusal(FIT_NO_MEMORY). Any
    non-success stops a trial server still up."""
    loads: dict[int, _Load] = {}
    failed: dict[int, Exception] = {}  # each size's last did-not-load (spec 2.2, T1 review I-1)
    current: list[LocalProvider] = []  # the trial whose server may be up

    def held() -> None:
        _held_elsewhere(env, p.name, wake)

    def read() -> float:
        held()
        return _card_used()

    def attempt(size: int) -> None:
        trial = _trial(p, argument, size)
        before = read()
        if before > limits.others_vram_max_gb:
            held()  # memory a GPU holder took is a wait (75), not other programs to close
            raise Refusal(FIT_GPU_BUSY.format(used=before, limit=limits.others_vram_max_gb))
        ram_before, now = sessions_busy.available_ram_gb(), NOW()
        current[:] = [trial]
        try:
            acquire(env, trial, None, 'hand', now, job_open)
        except (OutOfMemory, NotLoaded) as failure:  # did not load; acquire stopped what it started
            wake(woken_of(failure))
            failed[size], taken, ram_up = failure, None, None
        else:
            failed.pop(size, None)
            taken = round(max(0.0, read() - before), 2)
            ram_up = sessions_busy.available_ram_gb()
            wake(stop_server(env, p.name, now, end_run, unsaved=trial))
        current.clear()
        loads[size] = _Load(taken, before, ram_before, ram_up)
        if taken is not None and model_gb is not None and taken < model_gb / 2:  # spec 2.2: CPU fallback
            raise Refusal(FIT_NOT_ON_CARD.format(footprint=taken, context=size, model=model, size=model_gb))
        _settle(size, taken, before, read, held)

    def load(size: int) -> float | None:
        attempt(size)
        if isinstance(failed.get(size), NotReady):  # a cold first load may outlast healthSeconds: once more
            attempt(size)
        return loads[size].footprint

    try:
        fitted = fit_context(argument.asked, limits.context_floor, limits.context_step,
                             card_total - limits.vram_reserve_gb, load)
    except Unsettled as unsettled:
        raise Refusal(FIT_UNSTABLE.format(seconds=SETTLE_SECONDS, used=unsettled.used, before=unsettled.before)) \
            from None
    finally:
        if current:
            _stop_left(env, current[0], end_run, wake)
    if fitted is None:
        at_floor = failed.get(limits.context_floor)
        if isinstance(at_floor, NotLoaded):  # not memory: a setup error to fix, never "use an API model"
            raise Refusal(FIT_START_FAILED.format(failure=at_floor, floor=limits.context_floor))
        raise Refusal(FIT_NONE.format(model=model, floor=limits.context_floor, reserve=limits.vram_reserve_gb))
    chosen = loads[fitted.context]
    if chosen.ram_up is not None and chosen.ram_up < RAM_SPARE_GB:
        raise Refusal(FIT_NO_MEMORY.format(model=model, context=fitted.context, spare=RAM_SPARE_GB, free=chosen.ram_up))
    ram = None if chosen.ram_before is None or chosen.ram_up is None else \
        round(max(0.0, chosen.ram_before - chosen.ram_up), 1)
    left = card_total - chosen.before - fitted.footprint  # free with it up, the desktop's share counted (M-1)
    return FitResult(fitted.context, argument.asked, fitted.footprint, card_total, left, limits.vram_reserve_gb,
                     fitted.slope, ram)

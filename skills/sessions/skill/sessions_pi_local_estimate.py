"""Memory check before a model download: this machine's memory class and budget, the estimated need of a model file
at a context, the refusal text. Memory: NVIDIA cards through sessions_busy.gpu_cards (the reader --fit uses), else
the hardware capacity reader (seam CAPACITY). Limits only through sessions_pi_local_fit.local_limit
(pi/local-limits.json). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import sessions_busy
import sessions_pi_local_fit as fit
from sessions_base import Refusal

GIB = 1024 ** 3
STANDARD_CONTEXT = 131072  # decision 2026-12-07: 128K standard context
READER_FILE = 'sinter_capacity_read.py'
READER_NOT_FOUND = 'capacity reader not found'

MEMORY_SHORT = ('Does not fit: {name} needs ~{need:.2f} GiB at {context} context; {kind} memory allows {allow:.2f} GiB '
                '({how}).')
MEMORY_UNKNOWN = 'Memory unknown ({source}): give --memory-gb N, or stay Claude-only.'
MEMORY_GIVEN_KNOWN = 'Memory is measured ({kind} {gib:.1f} GiB, {source}): --memory-gb is only for unknown memory.'


@dataclass(frozen=True)
class Memory:
    kind: Literal['dedicated', 'unified', 'unknown', 'given']
    gib: float | None
    source: str
    fit_measures: bool  # --fit will size the context after the download: exactly one NVIDIA card read


# -- the capacity reader (hardware folder installed, mod workspace in the repo) -----------------------------------------


def reader_folder(here: Path | None = None) -> Path | None:
    """`<skill dir>/hardware` when installed (includes.json), else the repo's mod workspace (as sinter.py hardware).
    FL-7: the repo layout only beside the repo's sinter.py: installed, parents[2] is the user's home."""
    here = Path(__file__).resolve().parent if here is None else here
    repo = here.parents[2]
    workspace = repo / 'mods' / 'sinter-extension' / 'workspace' if (repo / 'sinter.py').is_file() else None
    for folder in (here / 'hardware', workspace):
        if folder is not None and (folder / READER_FILE).is_file():
            return folder
    return None


READER_MODULES = ('sinter_capacity_read', 'sinter_capacity')  # the reader and the rule module it imports by bare name


def _file_in(module: Any, folder: Path) -> bool:
    origin = getattr(module, '__file__', None)
    return isinstance(origin, str) and Path(origin).resolve().parent == folder.resolve()


def _reader_call(function: str, here: Path | None) -> Any:
    """`function()` of the capacity reader; None when neither layout holds it. sys.path restored either way."""
    folder = reader_folder(here)
    if folder is None:
        return None
    stale = {name: sys.modules.pop(name) for name in READER_MODULES
             if name in sys.modules and not _file_in(sys.modules[name], folder)}  # cached from another layout
    saved = list(sys.path)
    sys.path.insert(0, str(folder))
    try:
        import sinter_capacity_read  # type: ignore[import-not-found]  # on sys.path only here
        return getattr(sinter_capacity_read, function)()
    finally:
        sys.path[:] = saved
        sys.modules.update(stale)  # the other layout's modules stay as they were


def capacity_sample(here: Path | None = None) -> dict | None:
    """One sample of the capacity reader; None when neither layout holds it."""
    sample = _reader_call('sample', here)
    return sample if isinstance(sample, dict) else None


def disks_sample(here: Path | None = None) -> list[tuple[str, int, int]] | None:
    """The reader's fixed_disks(): (root, total MiB, free MiB) per fixed drive; None when unreadable or not found."""
    rows = _reader_call('fixed_disks', here)
    return rows if isinstance(rows, list) else None


CAPACITY: Callable[[], dict | None] = capacity_sample
DISKS: Callable[[], list[tuple[str, int, int]] | None] = disks_sample


# -- the machine's memory -----------------------------------------------------------------------------------------------


def machine_memory(cards: Sequence[tuple[float, float]] | None = None,
                   capacity: Mapping[str, Any] | None = None) -> Memory:
    """NVIDIA cards (largest; --fit measures only exactly one), else the capacity reader's class and capacityMiB."""
    cards = sessions_busy.gpu_cards() if cards is None else cards
    if cards:
        return Memory('dedicated', max(total for total, _used in cards), 'nvidia-smi', len(cards) == 1)
    if capacity is None:
        try:
            capacity = CAPACITY()
        except (ImportError, OSError, ValueError, RuntimeError) as error:
            return Memory('unknown', None, f'capacity reader failed: {type(error).__name__}', False)
        if capacity is None:
            return Memory('unknown', None, READER_NOT_FOUND, False)
    kind, mib = capacity.get('memory'), capacity.get('capacityMiB')
    if kind in ('dedicated', 'unified') and isinstance(mib, int) and not isinstance(mib, bool) and mib > 0:
        return Memory(kind, round(mib / 1024, 2), 'capacity reader', False)
    return Memory('unknown', None, 'capacity reader: no usable memory class', False)


def memory_given(measured: Memory, given_gib: float) -> Memory:
    """--memory-gb N stands in only where nothing measures (class unknown)."""
    if measured.kind != 'unknown':
        raise Refusal(MEMORY_GIVEN_KNOWN.format(kind=measured.kind, gib=measured.gib, source=measured.source))
    return Memory('given', given_gib, '--memory-gb', False)


def summary_line(memory: Memory) -> str:
    if memory.kind == 'given':
        return f'memory {memory.gib:g} GB: given, not measured'
    if memory.kind == 'unknown':
        return f'memory: unknown ({memory.source})'
    return f'memory {memory.gib:.1f} GiB: {memory.kind}, measured ({memory.source})'


# -- the estimate -------------------------------------------------------------------------------------------------------


def estimate_gib(file_bytes: int, context: int) -> float:
    """File GiB x kvFactor + contextGbPer32k per 32768 tokens of context."""
    return (file_bytes / GIB * fit.local_limit('kvFactor')
            + fit.local_limit('contextGbPer32k') * context / 32768)


def check_context(asked: int, memory: Memory) -> int:
    """contextFloor where --fit sizes the context after the download (never above the asked); else the asked."""
    return min(asked, int(fit.local_limit('contextFloor'))) if memory.fit_measures else asked


def _budget(memory: Memory) -> tuple[float, str]:
    gib = float(memory.gib or 0)
    if memory.kind == 'unified':
        share = fit.local_limit('unifiedShare')
        return gib * share, f'RAM {gib:.2f} GiB x unifiedShare {share:g}'
    reserve = fit.local_limit('vramReserveGb')
    if memory.kind == 'given':
        return gib - reserve, f'--memory-gb {gib:g} - vramReserveGb {reserve:g}'
    return gib - reserve, f'card {gib:.2f} GiB - vramReserveGb {reserve:g}'


def pre_download_refusal(name: str, file_bytes: int, asked: int, memory: Memory) -> str | None:
    """None when the file fits at the context check_context picks; else the refusal with its numbers."""
    if memory.kind == 'unknown':
        return MEMORY_UNKNOWN.format(source=memory.source)
    context = check_context(asked, memory)
    need = estimate_gib(file_bytes, context)
    allow, how = _budget(memory)
    if need <= allow:
        return None
    return MEMORY_SHORT.format(name=name, need=need, context=context, kind=memory.kind, allow=allow, how=how)

"""The same target in two worktrees at once: each run holds its own lock (locks/<unit>.lock, <unit>-copy2.lock ..) and
its temp folder carries that lock's name. Only where the map says its targets run side by side (`full.side_by_side`:
proven to keep to their own temp folder, port and data) and never an `alone` target or a one-command full tier: those
go one at a time on this machine. The same worktree never runs one target twice at once."""
from __future__ import annotations

import contextlib
import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import testing_turn
from testing_records import one_at_a_time

UNIT_COPIES = 5           # runs of one target at once: the normal slots, the small lanes, a light run
TAKE_LOCK = 'take.lock'   # look and take are one step, else two runs both find a copy free
TAKE_WAIT_SECONDS = 20    # above what one take needs, a delete-pending lock included


def shareable(config: Any, unit: str) -> bool:
    return bool(config.full.side_by_side) and unit != 'full' and not config.target(unit).alone


def turn_names(config: Any, units: Sequence[str], root: Path, ids: Mapping[str, str | None]) -> tuple[str, ...]:
    """The units as the test turn compares them: a name two runs both list waits. A shareable one names its worktree.
    One name more for the whole run's content: the same run from another worktree waits, then reuses its passes."""
    key = testing_turn.worktree_key(root)[:12]
    names = [f'{unit}@{key}' if shareable(config, unit) else unit for unit in units]
    if names and all(ids.get(unit) for unit in units):
        content = '\n'.join(sorted(f'{unit} {ids[unit]}' for unit in units))
        names.append(f'content {hashlib.sha256(content.encode()).hexdigest()[:16]}')
    return tuple(names)


def take(ctx: Any, unit: str, timeout: float) -> tuple[str | None, str]:
    """(None, the lock now held) or (who holds the target, '')."""
    tree = testing_turn.worktree_key(ctx.root)
    copies = range(2, UNIT_COPIES + 1) if shareable(ctx.config, unit) else ()
    names = [unit, *(f'{unit}-copy{number}' for number in copies)]
    with contextlib.suppress(OSError):  # a first run: no folder, no lock file in it
        ctx.folder.mkdir(parents=True, exist_ok=True)
    with one_at_a_time(ctx.folder / TAKE_LOCK, TAKE_WAIT_SECONDS) as mine:
        if mine is False:
            return 'another run is starting', ''
        holder = next((held for name in names
                       if (held := ctx.hooks._held_by_tree(ctx.folder, name, timeout, tree))), None)
        if holder is not None:
            return holder, ''
        for name in names:
            holder = ctx.hooks._take_lock(ctx.folder, name, timeout, tree)
            if holder is None:
                return None, name
    return holder, ''

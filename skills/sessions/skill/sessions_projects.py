"""Projects' rules (spec 2026-10-16-projects-design.md): progress by count, the date check, task-after-task holds.
Pure: rows come from sessions_store, the words go out through sessions.py."""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from datetime import date
from fractions import Fraction
from typing import Any, Protocol

import sessions_next

PHASES = ('analysis', 'design', 'build', 'rollout')
AT_RISK_GAP = 0.20  # at risk: the share of time gone exceeds the share of tasks done by more than this
NAME_MAX = 80
_NOT_COUNTED = ('dropped', 'merged')  # never done, never to be: out of the count


class Fields(Protocol):
    """A row read by column name: sqlite3.Row or a dict."""

    def __getitem__(self, key: str, /) -> Any: ...


def fold_name(name: str) -> str:
    """A project name as names compare (D5): the next lines' fold (R58)."""
    return sessions_next.folded(name)


@dataclasses.dataclass(frozen=True)
class Count:
    done: int
    counted: int


def is_counted(closed_how: str | None) -> bool:
    """A linked task counts unless it was dropped or merged (never done, never to be)."""
    return closed_how not in _NOT_COUNTED


def percent(count: Count) -> int | None:
    """Done over counted, rounded down; None with nothing counted ("no tasks yet")."""
    return count.done * 100 // count.counted if count.counted else None


def progress(rows: Iterable[Fields]) -> dict[int, tuple[Count, dict[str | None, Count]]]:
    """Each project's count, whole and per phase, from `project_counts` rows. Unweighted: a task is one."""
    found: dict[int, tuple[Count, dict[str | None, Count]]] = {}
    for row in rows:
        whole, phases = found.get(row['project'], (Count(0, 0), {}))
        if row['closed_how'] not in _NOT_COUNTED:
            done = row['n'] if row['closed_how'] == 'done' else 0
            whole = Count(whole.done + done, whole.counted + row['n'])
            phase = phases.get(row['phase'], Count(0, 0))
            phases = {**phases, row['phase']: Count(phase.done + done, phase.counted + row['n'])}
        found[row['project']] = (whole, phases)
    return found


@dataclasses.dataclass(frozen=True)
class DateCheck:
    state: str  # dropped | done | no tasks yet | no date | late | at risk | on track
    elapsed: int | None  # whole percent of the time from start to due gone, 0-100; None with no due date
    days_left: int | None  # to the due date; negative once past it


def date_check(start: date, due: date | None, today: date, count: Count, closed_how: str | None) -> DateCheck:
    """Elapsed time against the done share. Start == due (D1): no time gone before that day, all of it from it."""
    if due is None:
        gone = None
    elif due == start:
        gone = Fraction(int(today >= start))
    else:
        gone = min(max(Fraction((today - start).days, (due - start).days), Fraction(0)), Fraction(1))
    elapsed = None if gone is None else int(gone * 100)
    days_left = None if due is None else (due - today).days
    if closed_how in ('dropped', 'done'):
        state = closed_how
    elif not count.counted:
        state = 'no tasks yet'
    elif due is None or gone is None:
        state = 'no date'
    elif today > due:
        state = 'late'
    elif gone - Fraction(count.done, count.counted) > Fraction(str(AT_RISK_GAP)):
        state = 'at risk'
    else:
        state = 'on track'
    return DateCheck(state, elapsed, days_left)


def edge_map(edges: Iterable[Fields]) -> dict[int, list[int]]:
    """`after_edges` rows as job -> the jobs it comes after, for `cycle`. Open ends only: a job never reopens, so an
    edge with a closed end can close no loop."""
    found: dict[int, list[int]] = {}
    for row in edges:
        if row['job_closed_at'] is None and row['after_closed_at'] is None:
            found.setdefault(row['job'], []).append(row['after'])
    return found


def cycle(edges: Mapping[int, Iterable[int]], job: int, afters: Iterable[int]) -> list[int] | None:
    """The loop `job` after `afters` would close, as a path from `job` back to it; None when there is none. The
    job's own list is replaced (D7), so its old edges are not followed."""
    seen: set[int] = set()

    def walk(node: int, path: list[int]) -> list[int] | None:
        if node == job:
            return [*path, job]
        if node in seen:
            return None
        seen.add(node)
        for following in edges.get(node, ()):
            found = walk(following, [*path, node])
            if found:
                return found
        return None

    for after in afters:
        found = walk(after, [job])
        if found:
            return found
    return None


def held(edges: Iterable[Fields]) -> dict[int, list[Fields]]:
    """Each open job that comes after one or more open jobs -> those jobs' rows. A closed target holds nothing."""
    found: dict[int, list[Fields]] = {}
    for row in edges:
        if row['job_closed_at'] is None and row['after_closed_at'] is None:
            found.setdefault(row['job'], []).append(row)
    return found

"""The session-start line (spec C3): `knowledge.py budget --start-line`, the child every session-start hook spawns
under a hard deadline. One line, or nothing, when the project's rule files are over budget: ruling R2's kinds
(KB START_KINDS) priced live, reads, guides and start folders from the tree's cache entry (the last complete `budget`
run at this HEAD, knowledge_budget_cache). Part of knowledge.py.

Read set (spec C3 "Start child read set"): stat only on the cwd walk (place's find_top) and on the top's parents
(KB's `_no_memory_above`); opens through KB's confined reads only (`*.md` under `<top>/.claude/rules/`, the top's
CLAUDE.md family, the AGENTS.md fallback, their in-root imports) and place's small reads (`.git` file, commondir,
HEAD, the ref file, packed-refs, the cache file). Runs no subprocess (KB `items` with files=None calls no git); writes
nothing.

Deadline: live pricing runs in a daemon thread joined until the deadline; still running, or the clock past the
deadline when it returns -> the cache entry's items alone, `(as of <date>)`; no usable entry -> nothing. The thread
cannot preempt one long C-level call (a regex, a read) holding the GIL: the adapter's collect deadline, which kills
this child, is the hard bound. Cached values were validated by the cache reader; the whole line goes through place's
UNSAFE once more (live paths too).
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path

import knowledge_budget as budget
from knowledge_budget import Item, Limits, Verdict, read_group
from knowledge_budget_cache import CacheEntry, read_entry
from knowledge_budget_place import UNSAFE, find_top

NOTHING = ('', '')
CUT = '...'  # marks a path cut from the left
PATH_TAIL_MIN = 16  # a cut path keeps at least its last 16 characters: the file name, mostly
NOT_PRICED = 'reads not priced (no budget run at this commit)'
KNOWLEDGE = Path(__file__).absolute().with_name('knowledge.py')  # the running knowledge.py beside this module


def _ratio(item: Item) -> float:
    return item.size / item.limit if item.limit > 0 else float('inf')


def _rank(item: Item) -> tuple[float, str]:
    """Worst first: size/limit descending, ties by path."""
    return -_ratio(item), item.subject


def _from_cache(item: Item) -> bool:
    """Taken from the cache entry when live pricing ran: reads, guides and anything priced in a start folder."""
    return item.kind not in budget.START_KINDS or item.root != '.'


def _collapse(over: list[Item]) -> tuple[list[Item], int]:
    """(the items to rank: every non-read one and the worst read of each group, ranked; the count of read groups)."""
    worst: dict[tuple[str, tuple[str, ...]], Item] = {}
    for item in sorted((item for item in over if item.kind == 'read'), key=_rank):
        worst.setdefault(read_group(item), item)
    ranked = sorted([item for item in over if item.kind != 'read'] + list(worst.values()), key=_rank)
    return ranked, len(worst)


def line_key(items: Iterable[Item]) -> str:
    """Spec C1 `--json` key: sha256 of the sorted rule-file-level facts of the over items: `kind:subject` of each
    rule-file, always, index and guide item, each read group (root and sorted rule-file set). Sizes and the read files
    themselves stay out: a line more in a file, a new source file under a wide glob, or a partial run finding the same
    groups keeps the key. '' when nothing is over."""
    facts: set[str] = set()
    for item in items:
        if not item.over:
            continue
        if item.kind == 'read':
            facts.add('read:' + json.dumps(read_group(item)))
        else:
            facts.add(f'{item.kind}:{item.subject}')
    if not facts:
        return ''
    return hashlib.sha256(json.dumps(sorted(facts)).encode('utf-8')).hexdigest()


def _path(item: Item) -> str:
    """The path an item's text names ('' when it names none): cut from the left when the line runs long."""
    if item.kind == 'index':
        return ''
    if item.kind == 'always':
        return '' if item.root == '.' else item.root
    return item.subject


def _text(item: Item, path: str) -> str:
    """One item as the spec's C3 list words it; numbers from the item (its limit = the constant read now)."""
    limit = f'({item.limit_name} {item.limit:,})'
    if item.kind == 'rule-file':
        return f'{path} ~{item.size:,} tokens, one file {limit}'
    if item.kind == 'read':
        return f'reading {path} loads {len(item.rule_files)} rule files ~{item.size:,} {limit}'
    if item.kind == 'always':
        return f'{"project" if item.root == "." else path} always-loaded ~{item.size:,} {limit}'
    if item.kind == 'index':
        return f'{item.subject} index {item.size:,} lines {limit}'
    return f'{path} guide ~{item.size:,} tokens {limit}'


def _shown_path(path: str, keep: int | None) -> str:
    return path if keep is None else CUT + path[-keep:]


def _fit(shown: list[Item], render: Callable[[list[str]], str], chars: int) -> str | None:
    """The line with `shown`'s paths cut from the left, longest first, until it fits `chars`; None when cutting every
    path to PATH_TAIL_MIN is not enough."""
    paths = [_path(item) for item in shown]
    keeps: list[int | None] = [None] * len(paths)
    while True:
        line = render([_text(item, _shown_path(path, keep)) for item, path, keep in zip(shown, paths, keeps)])
        excess = len(line) - chars
        if excess <= 0:
            return line
        lengths = [len(_shown_path(path, keep)) for path, keep in zip(paths, keeps)]
        cuttable = [index for index, length in enumerate(lengths) if length > len(CUT) + PATH_TAIL_MIN]
        if not cuttable:
            return None
        index = max(cuttable, key=lambda position: (lengths[position], -position))
        keeps[index] = max(PATH_TAIL_MIN, lengths[index] - excess - len(CUT))


def compose(over: list[Item], tail: str, knowledge: str, *, worst: int, chars: int) -> str:
    """START_LINE for the over items: N counts every non-read item and each read group once; the worst `worst` named,
    then `+m more reads over` for read groups not named, then `tail` (the cache date part). Too long even with every
    path cut: fewer items named; one item still too long -> ''."""
    ranked, groups = _collapse(over)
    for count in range(min(worst, len(ranked)), 0, -1):
        shown = ranked[:count]
        more = groups - sum(1 for item in shown if item.kind == 'read')

        def render(texts: list[str], more: int = more) -> str:
            listed = '; '.join(texts) + (f'; +{more} more reads over' if more else '') + tail
            return budget.START_LINE.format(N=len(ranked), worst=listed, knowledge=knowledge)

        line = _fit(shown, render, chars)
        if line is not None:
            return UNSAFE.sub('?', line)
    return ''


def _date(entry: CacheEntry) -> str:
    return entry.written.astimezone(timezone.utc).date().isoformat()


def _live(top: Path, limit: Limits, deadline: float | None, clock: Callable[[], float]) -> tuple[Verdict | None, bool]:
    """(R2 verdict or None when pricing failed, past the deadline). With a deadline, pricing runs in a daemon thread
    joined until it: a slow disk or a huge rules folder never holds the line past it."""
    if deadline is None:
        return budget.items(top, budget.START_KINDS, None, limit=limit), False
    remaining = deadline - clock()
    if remaining <= 0:
        return None, True
    result: list[Verdict | None] = []

    def price() -> None:
        try:
            result.append(budget.items(top, budget.START_KINDS, None, limit=limit))
        except Exception:  # a broken project: nothing to say
            result.append(None)

    worker = threading.Thread(target=price, name='budget-start-line', daemon=True)
    worker.start()
    worker.join(remaining)
    if worker.is_alive() or clock() >= deadline:
        return None, True
    return (result[0] if result else None), False


def start_line(cwd: Path, home: Path, deadline_seconds: float | None, env: Mapping[str, str],
               clock: Callable[[], float] = time.monotonic, now: datetime | None = None, *,
               limit: Limits | None = None, worst: int | None = None, chars: int | None = None,
               max_days: int | None = None, knowledge: str | Path | None = None) -> tuple[str, str]:
    """(line, key) for the marked git top at or above `cwd`, or ('', ''): no marked top, nothing over, a project
    that cannot be priced, or past the deadline with no usable cache entry. `deadline_seconds` counts from this call
    on `clock`. `knowledge` (default: the knowledge.py beside this module) is named in the line, forward slashes.
    Keyword arguments default to KB's constants (tests pass their own). Never raises."""
    try:
        deadline = None if deadline_seconds is None else clock() + deadline_seconds
        top = find_top(cwd, home)
        if top is None:
            return NOTHING
        limit = limit or budget.limits()
        entry = read_entry(top, now or datetime.now(timezone.utc), env, max_days=max_days, limit=limit)
        verdict, late = _live(top, limit, deadline, clock)
        if late:
            if entry is None:
                return NOTHING
            over = [item for item in entry.items if item.over]
            tail = f' (as of {_date(entry)})'
        else:
            if verdict is None or verdict.unpriced:
                return NOTHING
            over = [item for item in verdict.items if item.over and item.kind in budget.START_KINDS]
            if entry is not None:
                over += [item for item in entry.items if item.over and _from_cache(item)]
            tail = f'; cached parts as of {_date(entry)}' if entry is not None else f'; {NOT_PRICED}'
        if not over:
            return NOTHING
        name = str(KNOWLEDGE if knowledge is None else knowledge).replace('\\', '/')
        line = compose(over, tail, name, worst=budget.START_WORST if worst is None else worst,
                       chars=budget.START_LINE_CHARS if chars is None else chars)
        return (line, line_key(over)) if line else NOTHING
    except Exception:  # the start line is a convenience: never an error at session start
        return NOTHING

"""Opened sessions on the board (j404): each entry's opener (`parent`, its conversation id) and opened state, and the
order that lists a child directly under its parent. A child nests while its parent's entry is listed (running or
not); parent not listed -> top level. A row past OPEN_START_MINUTES with no register (stale_opening) = 'did not
start': listed top level, never nested, until `forget` clears it.

Spec: docs/2026-12-09-j404-coordinator-opens-sessions-spec.md, Design, Nesting. sessions_board calls in (its line
budget); the reading is one read transaction on the project's database."""
from __future__ import annotations

import dataclasses
from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Generic, TypeVar

import sessions_store as store
from sessions_base import _clock
from sessions_opened_store import ID_START, OPEN_START_MINUTES, stale_opening

DID_NOT_START = 'did not start'
INDENT = '  '  # one nesting level on the text board
Item = TypeVar('Item')


@dataclasses.dataclass(frozen=True)
class BoardEntry(Generic[Item]):
    """One board entry (running, closed or did not start) by conversation id; `item` = what the board shows of it."""
    session_id: str
    parent: str | None
    opened: str | None  # 'opening' | 'running' | DID_NOT_START | None (never opened)
    item: Item


@dataclasses.dataclass(frozen=True)
class Unstarted:
    """An opened row that did not start and has no record: no other board entry lists it."""
    session_id: str
    name: str | None
    parent: str | None
    opened_at: str

    @property
    def shown(self) -> str:
        return self.name or self.session_id[:ID_START]


@dataclasses.dataclass(frozen=True)
class Openings:
    """The project's opened rows at one moment: by conversation id (parent, opened state), and those that did not
    start with no record."""
    by_id: Mapping[str, tuple[str | None, str | None]] = dataclasses.field(default_factory=dict)
    unstarted: Sequence[Unstarted] = ()
    in_tab: frozenset[str] = frozenset()  # route D's (opened_route 'vscode'): its VS Code terminal tab revives it

    def data(self, session_id: str) -> dict:
        """A board json entry's `parent` and `opened`."""
        parent, state = self.by_id.get(session_id, (None, None))
        return {'parent': parent, 'opened': state, **self.tab_data(session_id)}

    def tab_data(self, session_id: str) -> dict:
        """`terminalTab: true` on route D's sessions (the extension never reopens one in a Claude tab); else none."""
        return {'terminalTab': True} if session_id in self.in_tab else {}

    def entry(self, session_id: str, item: Item) -> BoardEntry[Item]:
        parent, state = self.by_id.get(session_id, (None, None))
        return BoardEntry(session_id, parent, state, item)


def read_openings(project: Path, now: datetime, running: Collection[str] = ()) -> Openings:
    """Every row with a parent or an opened state, its parent's row as that row's conversation id now. A stale
    opening whose conversation is in `running` (the directory's ids) is no 'did not start': it runs, unregistered
    (a first-run prompt; final review M1), listed once as its running entry."""
    from sessions_files import _reading  # sessions_files loads the store first: no cycle at import
    with _reading(project) as conn:
        if conn is None:
            return Openings()
        stale = set(stale_opening(conn, now))
        with store.classified(conn.path):
            rows = conn.execute(
                'SELECT child.id, child.conversation_id, child.name, child.has_file, child.opened_state, '
                'child.opened_at, child.opened_route, mother.conversation_id AS parent_id FROM sessions child '
                'LEFT JOIN sessions mother ON mother.id = child.parent '
                'WHERE child.opened_state IS NOT NULL OR child.parent IS NOT NULL ORDER BY child.id').fetchall()
    by_id: dict[str, tuple[str | None, str | None]] = {}
    unstarted: list[Unstarted] = []
    in_tab = frozenset(row['conversation_id'] for row in rows if row['opened_route'] == 'vscode')
    for row in rows:
        state = DID_NOT_START if row['id'] in stale and row['conversation_id'] not in running else row['opened_state']
        by_id[row['conversation_id']] = (row['parent_id'], state)
        if state == DID_NOT_START and not row['has_file']:
            unstarted.append(Unstarted(row['conversation_id'], row['name'], row['parent_id'], row['opened_at']))
    return Openings(by_id, unstarted, in_tab)


def nest(entries: Sequence[BoardEntry[Item]]) -> list[tuple[BoardEntry[Item], int]]:
    """Entries in board order with their depth: each top-level entry in its own order, its children (in theirs)
    directly after it, one level deeper. Top level: no parent, parent not listed, its own parent, DID_NOT_START,
    or caught in a parent loop."""
    listed = {entry.session_id for entry in entries}

    def parent_of(entry: BoardEntry[Item]) -> str | None:
        if entry.opened == DID_NOT_START or entry.parent == entry.session_id or entry.parent not in listed:
            return None
        return entry.parent

    children: dict[str, list[int]] = {}
    for index, entry in enumerate(entries):
        parent = parent_of(entry)
        if parent is not None:
            children.setdefault(parent, []).append(index)
    out: list[tuple[BoardEntry[Item], int]] = []
    placed: set[int] = set()

    def place(index: int, depth: int) -> None:
        if index in placed:
            return
        placed.add(index)
        out.append((entries[index], depth))
        for child in children.get(entries[index].session_id, []):
            place(child, depth + 1)

    for index, entry in enumerate(entries):
        if parent_of(entry) is None:
            place(index, 0)
    for index in range(len(entries)):  # a parent loop: no top-level entry reaches it
        place(index, 0)
    return out


def unstarted_lines(row: Unstarted, with_step: bool = True) -> list[str]:
    """The text board's lines for an opened session that did not start: its name quoted, then the command by its whole
    id (no pool here for a shorter safe key) on a line of its own (spec G4: no name in a command line). `with_step`
    False: no command, for a reader it is closed to."""
    shown = f'"{" ".join(row.name.split())}"' if row.name else row.session_id[:ID_START]
    said = f'{shown}: did not start (opened {_clock(row.opened_at)}, no register in {OPEN_START_MINUTES} min)'
    return [f'{said}:', f'{INDENT}sessions.py forget {row.session_id} clears it'] if with_step else [f'{said}.']


def nested_lines(openings: Openings, blocks: Iterable[tuple[str, list[str]]],
                 unstarted: Iterable[Unstarted] = (), with_steps: bool = True) -> list[str]:
    """Each block (conversation id, its board lines) and each unstarted row's line, nested: a child's lines directly
    after its parent's, INDENT deeper per level."""
    entries = [openings.entry(session_id, lines) for session_id, lines in blocks]
    entries += [BoardEntry(row.session_id, row.parent, DID_NOT_START, unstarted_lines(row, with_steps)) for row in unstarted]
    return [INDENT * depth + line for entry, depth in nest(entries) for line in entry.item]


def unstarted_data(row: Unstarted, space: str | None) -> dict:
    """A `notRunning` entry for an opened session that did not start: nothing open, queued or doing."""
    return {'name': row.name, 'id': row.session_id, 'open': 0, 'queued': 0, 'doing': None, 'space': space,
            'parent': row.parent, 'opened': DID_NOT_START}

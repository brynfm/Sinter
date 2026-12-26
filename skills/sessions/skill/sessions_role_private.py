"""What a Codex chat may read of a role's work: the one private-name check of a command, and what it holds back. Held
back is not shown, never a lock: the project's database stays readable in that chat's sandbox. Part of sessions.py, one
module per area."""
from __future__ import annotations

import copy
import dataclasses
import os
import re
import sqlite3
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path

import sessions_notes_store as notes_store
import sessions_role_work as work
import sessions_store as store
from sessions_base import MOVE_NOTE, MOVED_ORIGIN, Refusal
from sessions_directory import find_caller
from sessions_external import private_check, PRIVATE_NAMES
from sessions_role_own import FROM_CHAT
from sessions_role_outside import facts_shown, HELD_BACK, without_handoff
from sessions_sender_check import is_sender_title
from sessions_tagged import _pattern

LIST_MISSING = (f'The main tree has no {PRIVATE_NAMES}, so nobody can say which names are private here. The user makes '
                'that file, empty when there are none.')
LIST_UNREADABLE = (f'{PRIVATE_NAMES} cannot be read, so nobody can say which names are private here. The user repairs '
                   'it: plain UTF-8 text, empty when there are none.')
NO_LIST = '{role} goes to no Codex chat now. {why}'
NAME_IN_NOTE = ('The note text holds a name this project keeps private, and a Codex chat writes or reads this note: say it '
                'without the name. Nothing changed.')
NOBODY_ELSE = 'nobody can work on these until {role} is back with a Claude chat. '
HIDDEN_THERE = ('  not shown there, for a private name: {ids}: ' + NOBODY_ELSE
                + 'Not shown, but readable: that chat can open the database itself.')
HIDDEN_HERE = ('  not shown to you, for a private name: {ids}: ' + NOBODY_ELSE
               + 'Do not open the database to read them.')
OWN_WAY = 'the user looks at it, or takes the name out of the list. '
OWN_HIDDEN = ('  your own, not shown to you, for a private name: {ids}: ' + OWN_WAY
              + 'Do not open the database to read them.')
OWN_UNLISTED = '  your own, not shown to you: {ids}: another chat wrote there too. ' + LIST_MISSING
_MOVE_LINE = re.compile(f'{_pattern(MOVE_NOTE)}(?:{_pattern(MOVED_ORIGIN)})?')


class Numbered(str):
    """A line, and what is said in its place when it is not shown: numbers and this program's own words."""
    numbers: str

    def __new__(cls, text: str, numbers: str | None = None) -> Numbered:
        line = super().__new__(cls, text)
        line.numbers = str(text) if numbers is None else numbers
        return line


class Shown:
    """The loaded check of one command, over the lists of the main tree and of the caller's own tree. `unchecked`: why
    nothing can be checked; then every text is held back."""

    def __init__(self, conn: store.Connection | None, project: Path, folder: Path, needs_list: bool = True) -> None:
        self.conn = conn
        self.unchecked: str | None = None
        path = project / PRIVATE_NAMES
        # In Sinter's tool a link there is not followed, not even for this look; private_check then refuses it
        self._has_list = path.is_file() if store.HELD is None else os.path.lexists(path)
        try:
            self._is_private = private_check(*{project, folder})
        except Refusal:
            self.unchecked = LIST_UNREADABLE
        if needs_list:
            self.require_list()

    def require_list(self) -> None:
        """A list that is not there no longer counts as one that names nobody."""
        if self.unchecked is None and not self._has_list:
            self.unchecked = LIST_MISSING

    def on(self, conn: store.Connection) -> Shown:
        """The same check on another connection: the write's, after the plan's."""
        found = copy.copy(self)
        found.conn = conn
        return found

    @property
    def _store(self) -> store.Connection:
        assert self.conn is not None  # without one it reads text alone, no job and no note
        return self.conn

    def holds(self, text: str) -> bool:
        """Whether `text` is held back; one whose check fails is."""
        try:
            return self.unchecked is not None or self._is_private(text)
        except Exception:
            return True

    def line(self, text: str) -> str:
        """The text, or HELD_BACK; of a text over several lines, each line that can be shown."""
        return '\n'.join(self.lines([text]))

    def lines(self, texts: Iterable[str]) -> list[str]:
        if self.unchecked is not None:
            return [text.numbers if isinstance(text, Numbered) else HELD_BACK for text in texts]
        told = [text.numbers if isinstance(text, Numbered) and self.holds(text) else text for text in texts]
        kept = [HELD_BACK if self.holds(part) else part for text in told for part in text.split('\n')]
        broken = {at + step for at in range(len(kept) - 1) if self.holds(f'{kept[at]}\n{kept[at + 1]}') for step in (0, 1)}
        kept = [HELD_BACK if at in broken else part for at, part in enumerate(kept)]
        return [HELD_BACK] if self.holds('\n'.join(kept)) else kept  # a name over more than two lines

    def note(self, writer: str, facts: Mapping, text: str) -> tuple[str, dict, str]:
        """A role note, its facts by whole slots as `role show` gives them."""
        text = without_handoff(text)
        return self.line(writer), facts_shown(facts, self.holds), HELD_BACK if self.holds(text) else text

    def held_jobs(self, jobs: Iterable[int]) -> frozenset[int]:
        """The jobs with a private name in their title, text, history or notes, or whose title marks, or once marked, a
        private sender. The program's own move lines do not count: they name chats, never what the job is about, and
        every later move would leave the job hidden for good. Shown, such a line is judged like any other."""
        return frozenset(number for number in jobs if self._holds_job(number))

    def held_notes(self, notes: Iterable[int]) -> frozenset[int]:
        return frozenset(number for number in notes if self._holds_note(notes_store.note(self._store, number)))

    def _holds_job(self, number: int) -> bool:
        found = self._store.execute('SELECT title, text FROM jobs WHERE id = ?', (number,)).fetchone()
        return self._holds_words(found, store.history(self._store, number)) or any(
            map(self._holds_note, notes_store.notes_on_job(self._store, number)))

    def _holds_words(self, found: sqlite3.Row | None, past: Collection[sqlite3.Row]) -> bool:
        # past: a new title leaves the old one there
        return (found is None or any(is_sender_title(said) for said in (found['title'], *(row['note'] for row in past)))
                or any(map(self.holds, (found['title'], found['text'],
                                        *(row['note'] for row in past if not is_move_line(row))))))

    def _holds_note(self, found: sqlite3.Row | None) -> bool:
        return (found is None or is_sender_title(found['title'])
                or any(self.holds(found[field]) for field in ('title', 'text', 'origin_name')))

    def list_refusal(self, role: str) -> Numbered | None:
        """Why no Codex chat takes `role` now: nobody could tell what to hide from it."""
        return None if self.unchecked is None else Numbered(NO_LIST.format(role=role, why=self.unchecked))


class OwnShown(Shown):
    """The check of a chat's own jobs where the main tree has no list: shown is what the chat wrote itself, each history
    line its own or a fixed one of the program; others' words are held back. A list in the chat's own tree counts."""

    def __init__(self, reads: Shown, chats: Collection[str]) -> None:
        self.__dict__.update(reads.__dict__)
        self.unchecked = None
        self._leads = tuple(FROM_CHAT.format(chat=chat) for chat in chats)

    def _holds_job(self, number: int) -> bool:
        found = self._store.execute('SELECT title, text, origin_name, plan_file FROM jobs WHERE id = ?', (number,)).fetchone()
        past = store.history(self._store, number)
        return (found is None or any(found[field] for field in ('text', 'origin_name', 'plan_file'))
                or not all(map(self._is_its_line, past)) or self._holds_words(found, past))

    def _is_its_line(self, row: sqlite3.Row) -> bool:
        said = row['note'] or ''
        return said in ('', store.NEW_NOTE) or row['by'] == 'session' and said.startswith(self._leads) or (
            row['by'] == 'command' and said in (store.CURRENT_NOTE, store.MOVED_NOTE))

    def _holds_note(self, found: sqlite3.Row | None) -> bool:
        return True


def of_own(reads: Shown, chats: Collection[str]) -> Shown:
    """The check for the own jobs of the chat with these ids: `reads`, unless its list is missing. One that is there and
    cannot be read says that names exist: it holds back all."""
    return OwnShown(reads, chats) if reads.unchecked == LIST_MISSING else reads


def is_move_line(row: sqlite3.Row) -> bool:
    """A history row that is, whole, what a move writes. One a chat wrote in the same words is not."""
    said = row['note'] or ''
    return row['by'] == 'command' and said.splitlines() == [said] and _MOVE_LINE.fullmatch(said) is not None


def loaded(conn: store.Connection | None, root: Path, project: Path, env: Mapping[str, str],
           needs_list: bool = True, folder: Path | None = None) -> Shown:
    """`folder`: the caller's own tree where that is known; nobody is asked then."""
    return Shown(conn, project, folder or find_caller(root, env, need_records=False).root, needs_list)


def without_held(conn: store.Connection, move: work.WorkMove, there: Shown | None,
                 also: Collection[int] = ()) -> work.WorkMove:
    """`move` to a chat that reads by `there`: a job it cannot read never becomes its current one. `also`: jobs the move
    makes unreadable there."""
    if there is None or move.make_current is None:
        return move
    going = set(move.jobs) - there.on(conn).held_jobs(move.jobs) - set(also)
    return dataclasses.replace(move, make_current=work.next_current(conn, move.source, move.target, going))


def hidden_lines(move: work.WorkMove, there: Shown, is_reader: bool, also: Collection[int] = (),
                 to_come: Iterable[str] = ()) -> tuple[str, ...]:
    """What goes along and is not shown to the Codex chat that takes the role. `is_reader`: it is told so itself;
    `also`: as in without_held; `to_come`: unreadable jobs the move makes, not numbered yet."""
    ids = [*(f'j{number}' for number in sorted({*there.held_jobs(move.jobs), *also})), *to_come,
           *(f'n{number}' for number in sorted(there.held_notes(move.notes)))]
    said = HIDDEN_HERE if is_reader else HIDDEN_THERE
    return (Numbered(said.format(ids=', '.join(ids), role=move.role)),) if ids else ()

"""Sender labels on `queue` and `backlog add` (j478 task 5; spec P1, P3, R, unlabelled messages): the command glue
between the pure label module (sessions_route) and the notes and refused rows (sessions_notes_store). Only these two
commands call it (spec R); store functions, outside filings, end-waits notices and `job new` never do.

Checks run before the first write (a Refusal commits what was written before it: sessions_files._in_scope). The
one write before a refusal is an unlabelled message's refused row, kept on purpose. The pure checks run before the
target's and sender's rows are resolved (that may add an identity row, store.party); only into's job check, which
reads the target's row, refuses after."""
from __future__ import annotations

import argparse
import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TYPE_CHECKING, TypedDict

import sessions_fold as fold
import sessions_notes_store as notes_store
import sessions_repeat as repeat
import sessions_route as route
import sessions_store as store
from sessions_base import _line, Refusal, _one_line
from sessions_files import _own_key, SessionFile, _writing
from sessions_outside_rows import is_outside
from sessions_route import Label, LabelRefused, OwnJob

if TYPE_CHECKING:  # sessions_directory imports sessions_files: hints only, as sessions_files does
    from sessions_directory import Caller

EMPTY_TITLE = 'Not filed: empty title after the label.'
NOTE_TAKES_NO_PROJECT = 'Not filed: --project and --phase link a job; a note takes neither. Drop them, or file --work.'
_INTO = re.compile(r'[jJ]?(\d+)')


@dataclass(frozen=True)
class Labelled:
    label: Label | None  # None: refused, no label
    note: int | None  # the note filed (note or into); None for work, which the caller files as today
    refused: str | None  # NO_LABEL when the message carried no label (its refused row written)


@dataclass(frozen=True)
class Filing:
    """A labelled message and the rows it names, for the lines printed once it is filed."""
    labelled: Labelled
    target: int
    target_name: str
    sender: int | None
    text: str
    stamp: str
    replaces: tuple[int, ...] = ()  # --replaces (spec S): folded under the job once it exists
    replacer: int | None = None  # the row that asks: the sender (queue) or the receiver (backlog add)
    coordinator: bool = False
    name_of: Callable[[str], str] | None = None  # a conversation's name, for the fold lines

    @property
    def label(self) -> Label:
        assert self.labelled.label is not None  # a Filing is made only for a labelled message
        return self.labelled.label


class LabelFlags(TypedDict):
    """run_queue's and run_backlog's label keywords."""
    work: bool
    note: bool
    into: int | None


# -- the command line -----------------------------------------------------------------------------------------------

def into_job(text: str) -> int:
    """`--into j<N>` (or N) as the job's number."""
    found = _INTO.fullmatch(text.strip())
    if found is None:
        raise argparse.ArgumentTypeError(f'--into takes a job, j<N>; not {text}.')
    return int(found.group(1))


def add_label_flags(parser: argparse.ArgumentParser) -> None:
    """`--work`, `--note`, `--into j<N>`: one of them, or the message's first word (Work:, Note:, Into j<N>:)."""
    labels = parser.add_mutually_exclusive_group()
    labels.add_argument('--work', action='store_true', help='file it as work: a job (or start the title with Work:)')
    labels.add_argument('--note', action='store_true', help='file it as information: a note, never a job (or start '
                                                            'the title with Note:)')
    labels.add_argument('--into', type=into_job, metavar='j<N>', help="a note on the receiver's open job j<N> (or "
                                                                      'start the title with Into j<N>:)')


def flags_of(args: argparse.Namespace) -> LabelFlags:
    """The label flags a parsed command carries, as run_queue and run_backlog take them."""
    return {'work': getattr(args, 'work', False), 'note': getattr(args, 'note', False),
            'into': getattr(args, 'into', None)}


# -- the checks and the filing ------------------------------------------------------------------------------------

def _refuse_bare(title: str) -> None:
    number = route.bare_job_reference(title)
    if number is not None:
        raise LabelRefused(route.bare_reference_line(number))


def checked_label(*, target_name: str, origin: Literal['queued', 'handover'], title: str, work: bool, note: bool,
                  into: int | None, outside: bool, waiting: bool, linked: bool = False,
                  replaces: bool = False) -> Label | None:
    """The pure checks, no database: bare job reference (queue only; raw title, then the label-cut one) -> empty
    title -> label (None: no label) -> empty after the cut -> only_work -> --replaces -> a note's link. LabelRefused
    (or Refusal for an empty title) for every other refusal."""
    if origin == 'queued':
        _refuse_bare(title)
    if not _one_line(title):
        _line('--job', title)  # empty: refused as before labels (Refusal), nothing recorded; long ones are trimmed
    try:
        chosen = route.label(title, work=work, note=note, into=into)
    except LabelRefused as refusal:
        if not refusal.no_label:
            raise
        return None
    if origin == 'queued':
        _refuse_bare(chosen.title)
    if not _one_line(chosen.title):
        raise LabelRefused(EMPTY_TITLE)
    route.only_work(chosen, target_name, outside, waiting)
    if replaces and chosen.kind != 'work':
        raise LabelRefused(fold.REPLACES_WORK_ONLY)
    if chosen.kind != 'work' and linked:
        raise LabelRefused(NOTE_TAKES_NO_PROJECT)
    return chosen


def file_labelled(conn: store.Connection, *, target: int, target_name: str, sender: int | None, sender_name: str,
                  origin: Literal['queued', 'handover'], title: str, text: str, work: bool, note: bool,
                  into: int | None, outside: bool, waiting: bool, stamp: str, linked: bool = False,
                  replaces: bool = False) -> Labelled:
    """A message's label checked and, for a note or into, the note filed, in the open write transaction. Order:
    checked_label (no label: refused row, NO_LABEL returned) -> into's job -> file. LabelRefused for every other
    refusal, nothing written. Work: the caller files the job as today, with `label.title`. `linked`: --project or
    --phase given (a note takes none)."""
    chosen = checked_label(target_name=target_name, origin=origin, title=title, work=work, note=note, into=into,
                           outside=outside, waiting=waiting, linked=linked, replaces=replaces)
    if chosen is None:
        notes_store.add_refused(conn, target, sender, sender_name, title, text, stamp)
        return Labelled(None, None, route.NO_LABEL)
    if chosen.kind == 'work':
        return Labelled(chosen, None, None)
    if chosen.kind == 'into':
        found = store.job(conn, chosen.job) if chosen.job is not None else None
        if found is None or found['owner'] != target or found['closed_at'] is not None:
            raise LabelRefused(f'j{chosen.job} is not an open job of {target_name}.')
    reason = f'into j{chosen.job}' if chosen.kind == 'into' else 'label'
    number = notes_store.add_note(conn, target, chosen.title, text, reason, origin, stamp, origin_from=sender,
                                  origin_name=sender_name, job=chosen.job)
    return Labelled(chosen, number, None)


def _same_message(row: sqlite3.Row, chosen: Label, text: str) -> bool:
    """A refused row and a labelled resend carry the same message: the text as the refused row stored it (cut the
    same way), label word and follow-up prefix aside; both texts empty -> the titles."""
    _, stored = notes_store._cut(chosen.title, text)
    wanted = route.comparable(stored)
    if wanted or row['text']:
        return route.comparable(row['text']) == wanted
    return route.comparable(row['title']) == route.comparable(chosen.title)


def after_filed(conn: store.Connection, labelled: Labelled, filed: str, target: int, sender: int | None, text: str,
                stamp: str, filing: Filing | None = None) -> list[str]:
    """Once the job or note `filed` (`j<N>`, `n<id>`) exists: its warning lines (spec P1), and the newest unmatched
    refused row of this sender and target with the same message marked resent. The repeat flag (task 6) runs here
    for work; Task 9's replaces hooks in too."""
    chosen = labelled.label
    assert chosen is not None  # only a labelled message is filed
    own = [OwnJob(row['id'], row['title'] or '', row['text'] or '', row['origin_from'])
           for row in store.open_jobs(conn, target) if f"j{row['id']}" != filed]
    lines = ([route.unlabelled_warning(filed)] if chosen.unlabelled else []) + route.warnings(chosen, filed, text, own)
    if chosen.kind == 'work' and filed.startswith('j'):  # spec P2.4: a similar open job of the receiver: flagged
        if filing is not None and filing.replaces and filing.replacer is not None:  # spec S, before the flag
            lines += fold.apply_replaces(conn, int(filed[1:]), filing.replaces, filing.replacer, filing.coordinator,
                                         stamp, filing.name_of)
        flagged = repeat.flag_repeat(conn, int(filed[1:]), [target], stamp, sender,
                                     skip=fold.folded_ids(conn, int(filed[1:])))
        if flagged is not None:
            lines.append(flagged)
    for row in notes_store.unmatched_refused(conn, target, sender):
        if _same_message(row, chosen, text):
            notes_store.set_resent(conn, row['id'], int(filed[1:]), 'job' if filed.startswith('j') else 'note')
            break
    return lines


# -- the commands' side ---------------------------------------------------------------------------------------------

def waits_on(waits: Mapping[str, str], aliases: Mapping[str, str], sender_id: str, target_id: str) -> bool:
    """The sender waits on the target now (directory.waits: running sessions, keyed and valued by their ids now)."""
    return waits.get(aliases.get(sender_id, sender_id)) == aliases.get(target_id, target_id)


def own_row(conn: store.Connection, caller: Caller, mine: SessionFile | None) -> int:
    """The caller's row, made when it has none (sessions_files._own_key with make)."""
    key = _own_key(conn, caller, mine)
    assert key is not None  # make=True always gives a row
    return key


def label_message(root: Path, rows: Callable[[store.Connection], tuple[int, int | None]], *, target_id: str,
                  target_name: str, sender_name: str, origin: Literal['queued', 'handover'], title: str, text: str,
                  labels: Mapping[str, bool | int | None], waiting: bool, stamp: str, linked: bool = False,
                  replaces: Sequence[int] = (),
                  coordinator: bool = False, name_of: Callable[[str], str] | None = None,
                  guard: Callable[[store.Connection, Label], None] | None = None) -> Filing:
    """file_labelled in the command's write transaction, its refusals as the command's (exit 2). `rows`: the
    target's and sender's rows. The pure checks first (ledger M-T5-1): their refusal resolves no row. The unlabelled
    refusal leaves that block first, so its refused row is kept on every path (a direct call's own transaction too).
    `guard`: a caller's own refusal, by the label; asked for a labelled message only, before the first write."""
    work, note, into = bool(labels.get('work')), bool(labels.get('note')), labels.get('into')
    assert into is None or isinstance(into, int)
    try:
        chosen = checked_label(target_name=target_name, origin=origin, title=title, work=work, note=note, into=into,
                               outside=is_outside(target_id), waiting=waiting, linked=linked, replaces=bool(replaces))
    except LabelRefused as refused:
        raise Refusal(str(refused)) from None
    with _writing(root) as conn:
        if guard is not None and chosen is not None:
            guard(conn, chosen)
        target, sender = rows(conn)
        try:
            labelled = file_labelled(conn, target=target, target_name=target_name, sender=sender,
                                     sender_name=sender_name, origin=origin, title=title, text=text,
                                     work=work, note=note, into=into, outside=is_outside(target_id), waiting=waiting,
                                     stamp=stamp, linked=linked, replaces=bool(replaces))
            refusal = None
        except LabelRefused as refused:
            refusal = str(refused)
    if refusal is not None:  # into's job only: the rows resolved above stay (identity rows, never listed)
        raise Refusal(refusal)
    if labelled.refused is not None:
        raise Refusal(labelled.refused)
    return Filing(labelled, target, target_name, sender, text, stamp, tuple(replaces),
                  target if origin == 'handover' else sender, coordinator, name_of)


def warn(root: Path, filing: Filing, filed: str) -> None:
    """after_filed's lines, printed: the job or note `filed` exists now."""
    with _writing(root) as conn:
        lines = after_filed(conn, filing.labelled, filed, filing.target, filing.sender, filing.text, filing.stamp,
                            filing)
    for line in lines:
        print(line)


def note_filed(root: Path, filing: Filing) -> None:
    """A note or into filing's line, then its warnings."""
    number = filing.labelled.note
    assert number is not None  # note_filed follows a note's filing only
    with _writing(root) as conn:
        stored = notes_store.note(conn, number)
    title = stored['title'] if stored is not None else filing.label.title
    on = f' on j{filing.label.job}' if filing.label.kind == 'into' else ''
    print(f'Filed for {filing.target_name} as note n{number}{on}: {route.note_title(title)}')
    warn(root, filing, f'n{number}')

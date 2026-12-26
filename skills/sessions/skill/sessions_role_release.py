"""What the seat verbs do around a building role's move: plan it and list it, find it unchanged inside the write, take
the first move's snapshot, name what is unfinished, and keep in the note what the move leaves nowhere else. The move
itself is sessions_role_work's; the seat verbs (sessions_role_seat) own the transaction and call this module."""
from __future__ import annotations

import argparse
import contextlib
import os
import re
import shlex
import subprocess
import textwrap
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import git_start
import role_facts as facts
import role_note_text as note_text
import sessions_msg_store as msg_store
import sessions_push_rights as push_rights
import sessions_role_codex as codex
import sessions_role_shelf as shelf
import sessions_role_store as roles
import sessions_role_tasks as role_tasks
import sessions_role_work as work
import sessions_store as store
from outside_hook_core import ROLE_PATTERN
from sessions_ask_items import answer_verb, Ask
from sessions_base import DATABASE, Refusal
from sessions_directory import find_caller
from sessions_files import agents_running
from sessions_links import linked_folder
from sessions_own_folder import refuse_linked
from sessions_pi_board import pi_snapshot
from sessions_role_outside import HELD_BACK
from sessions_role_private import Numbered, Shown

SNAPSHOT_DAYS = 7
SNAPSHOT_STAMP = '%Y%m%dT%H%M%SZ'  # UTC, safe in a file name
SNAPSHOT_NAME = re.compile(rf'pre-role-(?:{ROLE_PATTERN.pattern})-'
                           r'(\d{8}T\d{6}Z)(?:-\d+)?\.db(?:(?:\.[0-9a-f]{8})?\.partial)?')
CHANGED = 'changed since you started: run again'
NOT_TARGET = '{member} is not a member of {role}'
MEMBERS = '. Its members: {members}'
SAME_NAME = '{count} members of {role} are called {name}: name one by its id, {members}'
WRITER = 'the role command'  # a note no chat wrote
NOTE_LINE = 280  # under role_note_text.NOTE_LINE_CHARS_MAX: no line of a question is cut
LESSONS = 'lessons not written down yet:'
LESSONS_ASKED = (f'The note has no line "{LESSONS}". What you learned and wrote nowhere: put it in the project\'s area '
                 'files, or in that line.')
ONE_ROLE = ('{chat} holds {held}, so it cannot take {role} too: one chat holds one role of this kind. '
            'First, in {chat}: sessions.py role release {held}')
TWO_SEATS = ('{chat} holds {role} and {others}. Say which of its open jobs stay for {others}: add --mine j1,j2, or '
             '--mine none when all go with {role}. Its open jobs: {jobs}.')
BAD_MINE = '--mine takes job ids, j1,j2, or none: {given}'
NOT_ITS_JOB = '{jobs} is no open job of {chat}: --mine names only those. Nothing changed.'
MINE_NOWHERE = '--mine names jobs of a chat, and nobody holds {role}: leave it out.'
ANSWERED = '{asks} is answered: read it first (sessions.py {verb}), then release.'
UNFINISHED = '{role} is not released, this is unfinished:'
UNCOUNTED = 'its agents could not be counted'
UNFINISHED_WAY = 'Finish it, or hand it over as it is with --unfinished: the note then names it.'
UNFINISHED_COUNT = 'Not released, {count} unfinished. ' + UNFINISHED_WAY
CONFIRM_NUMBER = 'To move it, run the same command again with --confirm {digest}'
COPY_MADE = ('A copy of the database from before this first move was made, for the user. Do not open it, nor the '
             'database itself.')
UNCLEARED = 'and {count} from outside the project, not cleared by the coordinator'
CONFIRM = ('First move of this role, so nothing is moved yet. From then on only Claude and Codex chats take this role, '
           'until a later version. If the list is right, run:')
BECAUSE = ('{chat} is closed and never handed {role} over. To take it with this work, run it again with '
           '--because "<why>".')
SEAT_ONLY = '{role}: only the seat would move, no work goes with it.'
SNAPSHOT_FAILED = 'No copy of the database could be made ({error}): nothing moved.'
NOT_MOVED = '{role} did not move, its work would not have arrived whole: {reason}. Nothing changed.'
FLAGS_REFUSED = ("{role}'s seat moves alone: --dry-run, --confirm, --unfinished and --mine are for roles whose work "
                 'moves along.')


@dataclass(frozen=True)
class Carry:
    """One move of a role's work, planned before the write and to be found unchanged inside it."""
    move: work.WorkMove
    keep: tuple[int, ...]  # --mine
    others: tuple[str, ...]  # other building roles the source holds: `keep` is theirs, never the chat's own
    first: bool  # the role's work never moved before
    lines: tuple[str, ...]
    there: Shown | None = None  # what the Codex chat that takes the role reads; None: no Codex chat takes it
    hidden: tuple[str, ...] = ()  # of `lines`: what goes along and is not shown there
    from_codex: str | None = None  # the Codex chat it leaves: its unfinished tasks go along
    ends_grants: bool = False  # it leaves a chat: the role's push grants stay with nobody


@dataclass
class Snapshot:
    path: Path | None
    moved: bool = False
    is_named: bool = True  # an outside chat never reads where the copy is


# -- the plan --------------------------------------------------------------------------------------------------------

def flags_refusal(args: argparse.Namespace) -> str | None:
    given = args.dry_run or args.mine or getattr(args, 'confirm', None) or getattr(args, 'unfinished', False)
    return FLAGS_REFUSED.format(role=args.role) if given and not work.is_building(args.role) else None


def member_named(conn: store.Connection, role: str, given: str | None) -> str | None:
    """--to as a member's id: an id as it is, else the active member whose chat has that name or message id. A role
    with powers takes ids alone. Refusal: no member of that name, or several."""
    if given is None or not work.is_building(role) or roles.member(conn, role, given) is not None:
        return given
    active = [found for found in roles.members(conn, role) if found.left_at is None]
    named = [found for found in active if found.chat_member == given.strip() or (row := work.row_of(found)) is not None
             and work.name_of(conn, row).casefold() == given.strip().casefold()]
    if len(named) == 1:
        return named[0].member_id
    shown = ', '.join(_told_apart(conn, found) for found in named or active)
    name = note_text.one_line(given)
    if named:
        raise Refusal(SAME_NAME.format(count=len(named), role=role, name=name, members=shown))
    raise Refusal(NOT_TARGET.format(member=name, role=role) + (MEMBERS.format(members=shown) if shown else ''))


def _told_apart(conn: store.Connection, member: roles.Member) -> str:
    gone = msg_store.CHAT_GONE if msg_store.chat_gone(conn, member.chat_member) else ''
    if work.row_of(member) is None:
        return member.member_id + (f' ({gone})' if gone else '')
    return f"{work.chat_name(conn, member.role, member.member_id)} ({member.member_id}{gone and ', ' + gone})"


def _named(conn: store.Connection, row: int, given: str | None) -> tuple[int, ...]:
    """--mine as job numbers, each an open job of `row`. Refusal otherwise."""
    if given is None or given.strip() == 'none':
        return ()
    parts = [part.strip() for part in given.split(',') if part.strip()]
    if not parts or not all(re.fullmatch(r'j?\d+', part) for part in parts):
        raise Refusal(BAD_MINE.format(given=note_text.one_line(given)))
    numbers = tuple(sorted({int(part.lstrip('j')) for part in parts}))
    if strange := set(numbers) - set(work.open_ids(conn, row)):
        raise Refusal(NOT_ITS_JOB.format(jobs=work.handles(strange), chat=work.name_of(conn, row)))
    return numbers


def _one_role(conn: store.Connection, role: str, row: int) -> None:
    if held := [name for name in work.building_seats(conn, row) if name != role]:
        raise Refusal(ONE_ROLE.format(chat=work.name_of(conn, row), held=held[0], role=role))


def second_role(conn: store.Connection, role: str, row: int) -> str | None:
    """_one_role's words, for the look inside the write: the chat may have taken another role since the read."""
    try:
        _one_role(conn, role, row)
    except Refusal as refused:
        return str(refused)
    return None


def _carry(conn: store.Connection, role: str, source: int, target: int, mine: str | None,
           reader: Shown | None = None, there: Shown | None = None) -> Carry:
    """`reader`: what an outside chat that is told this list may read."""
    is_chat = work.is_chat(conn, source)
    if mine is not None and not is_chat:
        raise Refusal(MINE_NOWHERE.format(role=role))
    others = tuple(name for name in work.building_seats(conn, source) if name != role)
    if others and mine is None:
        raise Refusal(TWO_SEATS.format(chat=work.name_of(conn, source), role=role, others=' and '.join(others),
                                       jobs=work.handles(work.open_ids(conn, source)) or 'none'))
    if mine is not None and not others and codex.is_codex_row(conn, source):
        raise Refusal(codex.NO_OWN_LIST.format(chat=work.name_of(conn, source), role=role))
    keep = _named(conn, source, mine)
    chat, seat = role_tasks.leaving_chat(conn, role, source), roles.binding(conn, role)
    move, going = role_tasks.planned(conn, work.planned_move(conn, role, source, target, keep), chat, there)
    hidden = role_tasks.hidden_lines(move, going, there, is_reader=reader is not None)
    ends_grants = is_chat or seat is not None and seat.holder is not None
    also = [*role_tasks.listed(going, is_told_titles=reader is None),
            *(push_rights.role_grants_end(conn, role) if ends_grants else [])]
    lines = (*_listed(conn, move, reader), *(Numbered(f'  {line}') for line in also), *hidden)
    return Carry(move, keep, others, work.shelf_row(conn, role) is None, lines, there, hidden, chat, ends_grants)


def for_release(conn: store.Connection, role: str, seat: roles.Binding, to: str | None, mine: str | None,
                reader: Shown | None = None, there: Shown | None = None) -> Carry | None:
    """The holder's work to the shelf; None: the seat alone moves (a role without work, from a holder without a row or
    to a tool that takes none). Refusal: why not."""
    source = work.row_of(roles.member(conn, role, seat.holder or '')) if work.is_building(role) else None
    if source is None:
        if work.carries_work(conn, role):  # never the seat alone: its work is on the shelf, and nobody would say so
            raise Refusal(codex.HOLDS_UNLINKED.format(member=seat.holder, role=role))
        return None
    target = roles.member(conn, role, to) if to else None
    joins = msg_store.membership(target.harness) if target is not None else None
    if target is not None and joins == msg_store.OWNER_JOIN:
        if refusal := codex.target_refusal(conn, target):
            raise Refusal(refusal)
    elif target is not None and joins != msg_store.SESSION:
        if work.carries_work(conn, role) or codex.is_codex_row(conn, source):
            raise Refusal(work.WORK_LATER.format(role=role, harness=target.harness.capitalize()))
        return None
    carry = _carry(conn, role, source, work.shelf_row(conn, role) or work.NO_SHELF_YET, mine, reader, there)
    _all_read(conn, carry.move)
    return carry


def for_claim(conn: store.Connection, role: str, row: int, mine: str | None,
              reader: Shown | None = None) -> Carry | None:
    """The shelf's work, or a gone holder's, to chat `row`; None: a first claim, nothing to move. `reader`: what the
    chat reads, when it is an outside one."""
    _one_role(conn, role, row)  # a Codex chat's other refusals: codex.claim_refusal, asked again in the write
    source = work.work_row(conn, role)
    if source is None or source == row:
        _named(conn, row, mine)
        return None
    if mine is not None and not [name for name in work.building_seats(conn, source) if name != role]:
        _named(conn, row, mine)  # the claimant's: they stay its own without being named
        mine = None
    return _carry(conn, role, source, row, mine, reader, reader)


def for_takeover(conn: store.Connection, role: str, to: str, mine: str | None,
                 there: Shown | None = None) -> Carry | None:
    """The holder's or the shelf's work to member `to`; None: the seat alone moves. Refusal: why not."""
    target = roles.member(conn, role, to)
    if target is None or target.left_at is not None and not codex.is_gone_with_work(conn, target):
        raise Refusal(NOT_TARGET.format(member=work.chat_name(conn, role, to), role=role))
    joins = msg_store.membership(target.harness)
    if joins == msg_store.OWNER_JOIN and target.session_row is None:
        raise Refusal(codex.not_linked(target))
    if joins not in work.HAS_A_ROW:
        if work.carries_work(conn, role):
            raise Refusal(work.WORK_LATER.format(role=role, harness=target.harness.capitalize()))
        return None
    if target.session_row is not None:
        _one_role(conn, role, target.session_row)
        if others := codex.others_work(conn, role, target.session_row, shelf.count_text):
            raise Refusal(others)
    source = work.work_row(conn, role)
    if target.session_row is None or source is None:
        return None
    return None if source == target.session_row else _carry(conn, role, source, target.session_row, mine, there=there)


def _all_read(conn: store.Connection, move: work.WorkMove) -> None:
    if move.answered:
        first = conn.execute('SELECT id, by FROM ask_answers WHERE session = ? AND id = ?',
                             (move.source, move.answered[0])).fetchone()
        verb = answer_verb(Ask(id=first['id'], run='', why='', at='', by=first['by'] or ''))
        raise Refusal(ANSWERED.format(asks=', '.join(f'a{number}' for number in move.answered), verb=verb))


def again(conn: store.Connection, carry: Carry, releasing: bool = False) -> work.WorkMove:
    """The move planned afresh inside the write, before anything is written. Refusal: no longer what was listed."""
    old = carry.move
    if work.is_chat(conn, old.target):
        _one_role(conn, old.role, old.target)
    fresh, _ = role_tasks.planned(conn, work.planned_move(conn, old.role, old.source, old.target, carry.keep),
                                  carry.from_codex, carry.there)
    if releasing:
        _all_read(conn, fresh)  # first: the answer changed the list too, and its name says more
    others = tuple(name for name in work.building_seats(conn, old.source) if name != old.role)
    if fresh.digest != old.digest or others != carry.others:
        raise Refusal(CHANGED)
    return fresh


# -- what a person reads ---------------------------------------------------------------------------------------------

def _asks(conn: store.Connection, row: int, numbers: Collection[int]) -> list[str]:
    """Each question whole, its options under it, as lines a note keeps uncut."""
    lines: list[str] = []
    for number in sorted(numbers):
        found = conn.execute('SELECT why, run, detail, at_pc, later, COALESCE(blocks, job) AS job FROM asks '
                             'WHERE session = ? AND id = ?', (row, number)).fetchone()
        said = f'a{number}' + (f" (j{found['job']})" if found['job'] else '') + f": {note_text.one_line(found['why'])}"
        said += f" [command: {note_text.one_line(found['run'])}]" if found['run'] else ''
        said += (' [at the PC]' if found['at_pc'] else '') + (' [can wait]' if found['later'] else '')
        lines += textwrap.wrap(said, NOTE_LINE, subsequent_indent='  ')
        for option in found['detail'].splitlines():
            lines += textwrap.wrap(note_text.one_line(option), NOTE_LINE, initial_indent='    ',
                                   subsequent_indent='      ')
    return lines


def _listed(conn: store.Connection, move: work.WorkMove, reader: Shown | None = None) -> list[str]:
    """The list to confirm: what goes, what stays."""
    held, held_notes = ((reader.held_jobs(move.jobs), reader.held_notes(move.notes)) if reader is not None
                        else (None, frozenset()))
    source = work.name_of(conn, move.source)
    lines = [f'Work of {move.role}, now with {source}' if work.is_chat(conn, move.source)
             else f'Work of {move.role}, waiting with the role (nobody holds it)']
    ending = work.ending_grants(conn, move)
    lines[0] = Numbered(f'{lines[0]} (list {move.digest}):',
                        f'To move: {moved_line({**asdict(move), **ending})} (list {move.digest})')
    lines += [f'  jobs that go: {len(move.jobs)}'] + [f'    {line}' for line in job_lines(conn, move.jobs, held)]
    for label, mark, numbers in (('notes', 'n', move.notes), ('project leads', 'p', move.leads),
                                 ('plan items, to be granted again', '', move.plan_items)):
        if numbers:
            hidden = held_notes if mark == 'n' else ()
            lines.append(f"  {label}: " + ', '.join(f'{mark}{number}' + (f' {HELD_BACK}' if number in hidden else '')
                                                   for number in numbers))
    if grant := role_tasks.grant_text(ending):
        lines.append(f'  {grant} ends')
    if move.questions:
        lines.append('  questions taken back, for the next holder to ask again (their text goes in the note):')
        lines += [f'    {line}' for line in _asks(conn, move.source, move.questions)]
    if move.answered:
        lines.append(f"  answered, stay with {source}: {', '.join(f'a{number}' for number in move.answered)}")
    lines += _wait_line(conn, move)
    if codex.is_codex_row(conn, move.source):
        lines.append(f'  {codex.HELPERS_UNCOUNTED}')
        done = role_tasks.done_there(conn, move.role, move.source)
        lines += [Numbered(f'  {role_tasks.DONE_THERE}: {done}')] if done else []
    if move.own:
        lines += [f'  jobs that stay with {source}: {len(move.own)}']
        lines += [f'    {line}' for line in job_lines(
            conn, move.own, None if reader is None else reader.held_jobs(move.own))]
    if work.is_chat(conn, move.target) and (theirs := work.open_ids(conn, move.target)):
        kept = set(theirs) & work.own_jobs(conn, move.target) if codex.is_codex_row(conn, move.target) else set(theirs)
        lines += [f'  already open with {work.name_of(conn, move.target)}, {stay}: {work.handles(jobs)}' for jobs, stay in (
            (set(theirs) - kept, f"{move.role}'s from then on"), (kept, 'stay its own')) if jobs]
    return lines


def job_lines(conn: store.Connection, jobs: Iterable[int], held: Collection[int] | None = None) -> list[str]:
    """`held`: given for an outside chat, the jobs it reads by number alone; work from outside the project that the
    coordinator has not cleared is only counted for it."""
    lines, uncleared = list[str](), 0
    for number in jobs:
        found = conn.execute("SELECT title, current, origin = 'external' AND cleared_at IS NULL AND cleared_by IS NULL "
                             'AS uncleared FROM jobs WHERE id = ?', (number,)).fetchone()
        if held is not None and found['uncleared']:
            uncleared += 1
            continue
        title = (HELD_BACK if held is not None and number in held else
                 textwrap.shorten(note_text.one_line(found['title']), 110, placeholder=' ...'))
        lines.append(f'j{number} {title}' + (' (in hand)' if found['current'] else ''))
    return lines + ([UNCLEARED.format(count=uncleared)] if uncleared else [])


def _wait_line(conn: store.Connection, move: work.WorkMove) -> list[str]:
    if not move.wait:
        return []
    ours = conn.execute('SELECT * FROM waits WHERE session = ?', (move.source,)).fetchone()
    theirs = conn.execute('SELECT * FROM waits WHERE session = ?', (move.target,)).fetchone()
    said = f"  its wait on {note_text.one_line(ours['on_name'])}"
    if work.is_on(conn, ours, move.target):
        return [f'{said}: ends, that chat takes the role']
    if theirs is None or work.is_on(conn, theirs, move.source):
        return [f'{said}: goes along']
    return [f"{said}: goes in the note only, {work.name_of(conn, move.target)} already waits on "
            f"{note_text.one_line(theirs['on_name'])} and keeps that"]


def moved_line(move: Mapping) -> str:
    """What went, by id, and that a grant ended, in one line: from the log's detail, or a move not made yet."""
    parts = [f"{len(move[key])} {word}{'' if len(move[key]) == 1 else 's'} "
             f"({', '.join(f'{mark}{n}' for n in move[key])})"
             for key, word, mark in (('jobs', 'job', 'j'), ('notes', 'note', 'n'), ('leads', 'project lead', 'p'),
                                     ('plan_items', 'plan item', '')) if move[key]]
    grant = role_tasks.grant_text(move)
    return (', '.join(parts) or 'no open jobs or notes') + (f', {grant} ends' if grant else '')


def run_again(args: argparse.Namespace, to: str | None, digest: str) -> str:
    """The exact line that confirms the list, `to` a member id."""
    words = ['role', 'release', args.role]
    for flag, value in (('--to', to), ('--text-file', args.text_file), ('--text', args.text),
                        ('--mine', args.mine)):
        words += [flag, value] if value is not None else []
    return '  sessions.py ' + shlex.join([*words, *(['--unfinished'] if args.unfinished else []), '--confirm', digest])


def lessons_line(text: str) -> list[str]:
    return [] if any(line.strip().lower().startswith(LESSONS) for line in text.splitlines()) else [LESSONS_ASKED]


def first_claim(conn: store.Connection, role: str, row: int, mine: str | None, write: bool) -> list[str]:
    """Nobody's work moves: the chat's open jobs are the role's from now on, but those it keeps."""
    kept = {*_named(conn, row, mine), *work.own_jobs(conn, row)}
    if write and mine is not None:
        work.set_own_jobs(conn, row, kept)
    open_jobs = work.open_ids(conn, row)
    going, staying = [n for n in open_jobs if n not in kept], [n for n in open_jobs if n in kept]
    lines = [f'First claim, no work moves. Your open jobs are {role}\'s from now on: '
             + (work.handles(going) or 'none, you have no other')]
    return lines + ([f'They stay your own: {work.handles(staying)}'] if staying else [])


# -- what is unfinished ----------------------------------------------------------------------------------------------

def readiness(project: Path, root: Path, env: Mapping[str, str], conn: store.Connection,
              move: work.WorkMove) -> list[str]:
    """One line per unfinished thing of the chat the work leaves: git first (slow), the store last, so its read lock
    holds up no writer."""
    lines = _git_unfinished(project, move.jobs) if (project / '.git').exists() else []
    if codex.is_codex_row(conn, move.source):  # no record counts its helpers: said in the list, never unfinished work
        return lines
    caller, pi = find_caller(root, env, need_records=False), pi_snapshot(env)
    ids, saved = work.ids_of(conn, move.source), store.agents_counts(conn)
    running = sum(agents_running(record, saved.get(record.session_id)) for record in caller.records
                  if record.session_id in ids)
    running += sum(pi.live(sid) for sid in ids)  # a Pi run is an agent of the chat that started it, as in a chat merge
    is_counted = caller.records_read and all(pi.live(sid, strict=True) == pi.live(sid) for sid in ids)
    return ([f'{running} agent{"" if running == 1 else "s"} of this chat still running'] if running else []) + (
        [] if is_counted else [UNCOUNTED]) + lines


def _git_unfinished(project: Path, jobs: Collection[int]) -> list[str]:
    lines: list[str] = []
    try:
        listed = facts._answer(facts._run, project, ['git', 'worktree', 'list', '--porcelain'])
    except facts.SlotFailed as failed:
        return [f'its worktrees could not be checked: {failed}']
    main = Path()
    for index, block in enumerate(listed.replace('\r\n', '\n').strip().split('\n\n')):
        fields = dict(line.partition(' ')[::2] for line in block.splitlines())
        tree = Path(fields.get('worktree', ''))
        main = main if index else tree  # git names the main tree first
        if not fields.get('worktree') or not tree.is_dir():
            continue
        if index > 0 and fields.get('branch') and not _names_one(fields['branch'], jobs):
            continue  # before git is asked there: a broken tree of another chat is no reason
        try:
            git_dir = Path(facts._answer(facts._run, tree, ['git', 'rev-parse', '--absolute-git-dir']).strip())
            branch = fields.get('branch') or _rebased(git_dir)  # a rebase detaches: git's list then names no branch
            if index > 0 and not _names_one(branch, jobs):
                continue
            if (operation := _operation(git_dir)) is not None:
                lines.append(f'a {operation} is open in {tree.as_posix()}')
            by_main = git_start.Tree(main, tree)  # another chat can write there
            if index > 0 and (dirty := facts.dirty_files(by_main))['count']:  # the first is the tree all chats share
                lines.append(files_line(dirty, tree.as_posix()))
            elif index > 0 and git_start.holds_another(by_main):  # nothing said of changes in there
                raise facts.SlotFailed('it holds a submodule, whose own changes are not seen from here')
        except (facts.SlotFailed, OSError, subprocess.TimeoutExpired) as failed:
            lines.append(f'{tree.as_posix()} could not be checked: {failed}. Look there yourself (git status); nothing '
                         'unfinished: release again with --unfinished')
    return lines


def _names_one(branch: str, jobs: Collection[int]) -> bool:
    return not {int(job[1:]) for job in facts.job_ids(branch)}.isdisjoint(jobs)


def _rebased(git_dir: Path) -> str:
    for folder in ('rebase-merge', 'rebase-apply'):
        with contextlib.suppress(OSError):
            return (git_dir / folder / 'head-name').read_text(encoding='utf-8').strip()
    return ''


def _operation(git_dir: Path) -> str | None:
    return next((said for name, said in (('rebase-merge', 'rebase'), ('rebase-apply', 'rebase'),
                                         ('MERGE_HEAD', 'merge'), ('CHERRY_PICK_HEAD', 'cherry-pick'),
                                         ('REVERT_HEAD', 'revert'))
                 if (git_dir / name).exists()), None)


def files_line(dirty: Mapping, tree: str) -> str:
    files = [note_text.one_line(name) for name in dirty['files']]
    more = f", +{dirty['count'] - len(files)} more" if dirty['count'] > len(files) else ''
    return f"{dirty['count']} uncommitted file{'' if dirty['count'] == 1 else 's'} in {tree}: {', '.join(files)}{more}"


def main_tree_line(found: object) -> list[str]:
    """The shared tree's uncommitted files: listed, never a reason to refuse."""
    return [files_line(found, 'the main tree, whoever they belong to')] \
        if isinstance(found, dict) and found.get('count') else []


# -- inside and around the write -------------------------------------------------------------------------------------

def scope_of(conn: store.Connection, carry: Carry, branches: tuple[str, ...]) -> facts.Scope:
    """Closed jobs only from a chat with this role alone: which role a closed one was for is stored nowhere."""
    move, own = carry.move, work.own_jobs(conn, carry.move.source)
    closed = set() if carry.others else {found['id'] for found in conn.execute(
        'SELECT id FROM jobs WHERE owner = ? AND closed_at IS NOT NULL', (move.source,)) if found['id'] not in own}
    return facts.Scope((move.source,), frozenset(closed | set(move.jobs)), branches)


def hand_over(conn: store.Connection, carry: Carry, move: work.WorkMove, revision: int, member: str,
              stamp: str) -> tuple[list[str], dict[str, str]]:
    """The work after its seat, in the same write, and its log row: the lines to print, and the note's own slots for
    what the move leaves nowhere else. WorkNotMoved must leave the write, so that all of it rolls back."""
    questions = _asks(conn, move.source, move.questions)
    said: list[str] = []
    if carry.keep and not carry.others:
        work.set_own_jobs(conn, move.source, work.own_jobs(conn, move.source) | set(carry.keep))
    if move.target != work.NO_SHELF_YET and work.is_chat(conn, move.target):
        before = work.open_ids(conn, move.target)
        fresh = set(before) - work.own_jobs(conn, move.target)
        if fresh and codex.is_codex_row(conn, move.target):
            said.append(f"Already open there, {move.role}'s from now on: {work.handles(fresh)}")
        elif fresh:
            work.set_own_jobs(conn, move.target, work.own_jobs(conn, move.target) | fresh)
            said.append(f"Not {move.role}'s, already open here: {work.handles(fresh)}. They stay with "
                        f'{work.name_of(conn, move.target)} when the role moves on')
    done = role_tasks.done_there(conn, move.role, move.source)
    detail = work.move_work(conn, move, stamp)
    also = (role_tasks.tasks_to_role(conn, carry.from_codex, move.role, detail['target'], move.jobs, stamp)
            if carry.from_codex is not None else [])
    also += push_rights.drop_role_grants(conn, move.role, stamp) if carry.ends_grants else []
    roles.log(conn, stamp, move.role, revision, member, work.WORK_MOVED, {**detail, **({'also': also} if also else {})})
    slots = {'moved': moved_line(detail)}
    if done:  # wrapped: a note's longer line is cut
        slots[role_tasks.DONE_THERE] = '\n'.join(textwrap.wrap(done, NOTE_LINE))
    if questions:
        slots['questions'] = '\n'.join(['taken back, ask again what is still open', *questions])
        said.append(f"Questions taken back, their text is in the note: {', '.join(f'a{n}' for n in move.questions)}")
    if move.answered:  # the user's answer is with the old chat: the new holder must know there is one
        slots['answered'] = f"left with {work.name_of(conn, move.source)}: {', '.join(f'a{n}' for n in move.answered)}"
        said.append(f"Answered, {slots['answered']}")
    if (dropped := detail['dropped_wait']) is not None:
        slots['wait'] = note_text.one_line(
            f"was waiting on {dropped['on']} for: {dropped['job']}; then: {dropped['then']}")
        said.append(f"Its wait on {note_text.one_line(dropped['on'])} is in the note only: a chat keeps one wait")
    if (stuck := detail['cleared_stuck']) is not None:
        slots['stuck'] = note_text.one_line(f"j{stuck['job']} was stuck on {stuck['on']}: {stuck['line']}")
    return [Numbered(f"With it: {slots['moved']}"), *(note_text.one_line(line) for line in detail['said']),
            *(Numbered(line) for line in also), *said], slots


def seat_left(conn: store.Connection, role: str, carry: Carry | None, holder: str | None, to: str | None,
              stamp: str | None) -> list[str]:
    """A building role's seat leaves `holder` without work: hand_over is never reached, so its push grants end here.
    The lines to print; `stamp` None: for the list before the move, nothing written."""
    if carry is not None or holder is None or holder == to or not work.is_building(role):
        return []
    ended = (push_rights.role_grants_end(conn, role) if stamp is None
             else push_rights.drop_role_grants(conn, role, stamp))
    return [Numbered(line) for line in ended]


def handoff_file(root: Path, ids: Iterable[str]) -> str | None:
    from sessions_adopt import handoff_folders  # call time: it sits above this part
    found = next((path for sid in ids for folder in handoff_folders(root, sid)
                  if (path := folder / 'handoff.md').is_file()), None)
    return found.as_posix() if found is not None else None


def taken_text(conn: store.Connection, move: work.WorkMove, because: str) -> str:
    """A closed chat's work taken without a handover: what the coordinator's note of the claim says of it."""
    name, old = work.name_of(conn, move.target), work.name_of(conn, move.source)
    return (f'{name} took {move.role} from {old}, which is closed and never handed it over. '
            f'Jobs: {work.handles(move.jobs)}. Why: {because}')


# -- the first move's snapshot ---------------------------------------------------------------------------------------

def moment(stamp: str) -> datetime:
    return datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%S%z')


def take_snapshot(project: Path, role: str, now: datetime) -> Path:
    """The whole database copied, on a connection of its own with no transaction open."""
    folder = (project / DATABASE).parent / 'backup'
    refuse_linked(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem, number = f'pre-role-{role}-{now.astimezone(timezone.utc).strftime(SNAPSHOT_STAMP)}', 1
    target = folder / f'{stem}.db'
    while True:  # the name taken first: of two chats at once, neither removes the other's copy
        try:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL))
            break
        except FileExistsError:
            number += 1
            target = folder / f'{stem}-{number}.db'
    try:
        conn = store.connect(project / DATABASE)
        try:
            store._copy(conn, target)
        finally:
            conn.close()
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


@contextlib.contextmanager
def snapshot(project: Path, role: str, now: datetime, needed: bool, to_outside: bool = False) -> Iterator[Snapshot]:
    """Entered before the write begins. Gone again unless the write committed with `moved` set."""
    try:
        shot = Snapshot(take_snapshot(project, role, now) if needed else None, is_named=not to_outside)
    except (OSError, store.StoreError) as error:
        raise Refusal(SNAPSHOT_FAILED.format(error=type(error).__name__ if to_outside else error)) from error
    kept = False
    try:
        yield shot
        kept = shot.moved
    finally:
        if shot.path is not None and not kept:
            with contextlib.suppress(OSError):
                if linked_folder(shot.path.parent) is None:
                    shot.path.unlink()


def snapshot_line(shot: Snapshot) -> list[str]:
    if shot.path is None:
        return []
    if not shot.is_named:
        return [Numbered(COPY_MADE)]
    return [f'Copy of the database from before this first move: {shot.path.as_posix()}, '
            f'{shot.path.stat().st_size / 1e6:.1f} MB, removed by itself after {SNAPSHOT_DAYS} days']


def drop_old_snapshots(project: Path, now: datetime) -> list[Path]:
    """Snapshots over SNAPSHOT_DAYS old by the stamp in their name; one that cannot go now goes a later time."""
    folder, gone = (project / DATABASE).parent / 'backup', []
    refuse_linked(folder)
    for path in sorted(folder.iterdir()) if folder.is_dir() else ():
        named = SNAPSHOT_NAME.fullmatch(path.name)
        if named is None:
            continue
        with contextlib.suppress(OSError, ValueError):
            taken = datetime.strptime(named.group(1), SNAPSHOT_STAMP).replace(tzinfo=timezone.utc)
            if now - taken > timedelta(days=SNAPSHOT_DAYS):
                path.unlink()
                gone.append(path)
    return gone

"""Acting on a session's own work (j478 F): a job's title changed (F3: the old title kept in history, `retitled from
"<old>"`, an edit that restarts the untouched clock; every retitle goes through here: `job --title`, an untitled job
named by --doing); close-ask on a closed session (F5: nothing to close, its asks named).

F1: the coordinator acts on another session's job (`job jN drop|done|--title|--owner|--unfold --for-owner`) only when
that session is long closed (not running, last active over CLOSED_LONG_DAYS ago) and the job never started; it names
the case and why; every action is undoable with the same flag (no age check) and the owner is told by a `notice`
note. It flags any open job of another session for its owner's triage (`--to-triage`): nothing closes or moves. F2:
`job jN --owner S` moves a job, history and notes with it (the owner; the coordinator only under F1). A Refusal keeps
the writes before it: every check here runs before the first write, party rows included."""
from __future__ import annotations

import dataclasses
import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path

import sessions_fold  # beside this script: an F1 close unfolds what it holds, its undo folds them back (j478 S)
import sessions_notes_store as notes_store  # beside this script: notes move with a job; the owner's notice
import sessions_role_own as role_own  # beside this script: a Codex chat's own jobs
import sessions_role_reopen as role_reopen  # beside this script: a job closed on a Codex chat's row
import sessions_role_standby as standby  # beside this script: no work for a chat whose role moved on
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_tagged  # beside this script: never started (ever_current), the coordinator's prefix
from sessions_base import (CLOSED_LONG_DAYS, CURRENT_NOTE, grant_job_ids, _line, MOVE_NOTE, MOVED_ORIGIN, _named,
                           Refusal, RETITLED, SHELF_PREFIX, _stamp, State, TO_TRIAGE_NOTE, Who)
from sessions_seat import project_seat
from sessions_directory import build_directory, Caller, Directory
from sessions_files import _own_key, SessionFile, _writing
from sessions_ask_items import Ask
from sessions_harness import session_word
from sessions_project_commands import _is_coordinator
from sessions_role_shelf import is_name_shared, named_chat
from sessions_sender_verbs import sender_line

# An ask about closing a session or tab (ledger M-T13-4, re-review C1): close, closes or closing anywhere, but never
# `gh pr close`, `gh issue close`, and never "closed" ("is it closed?" asks about something else).
CLOSE_ASK = re.compile(r'(?<!\bpr )(?<!\bissue )\bclos(?:e|es|ing)\b', re.IGNORECASE)
PREFIX = sessions_tagged.COORDINATOR_PREFIX  # F1: a history note the coordinator writes, classified by the rest
UNDO = sessions_tagged.UNDO_PREFIX  # F1: an undo's row; an undo matches only a forward act, so a redo is checked
BY = 'session'  # history's `by`: a session's command (the owner's, or the coordinator's with PREFIX)
BECAUSE = ('cancelled', 'landed', 'repeat')  # F1: the obvious cases; the coordinator's reading decides which
CLOSED_FOR = '{how}: {because}: {why}'  # an F1 close's history (with PREFIX): activity, as the owner's own close
REOPENED = 'reopened'  # an F1 undo's reopen (with PREFIX): activity, as the owner's own reopen
FOR_OWNER_PATH = 'coordinator --for-owner'  # unfold_all's path on an F1 close: its undo folds those back
# spec F1's refusals; the day count from CLOSED_LONG_DAYS. Spec G4: the name prose, each command on its own line
TELL_OR_FLAG = ('Tell the owner instead, or flag it:\n  sessions.py queue {named} --note "<what and why>"\n'
                '  sessions.py job j{number} --to-triage --why "<line>"')
CLOSED_LONG_REFUSAL = '{name} is open or was active within {days} days. ' + TELL_OR_FLAG
# a retitle's undo: the old title stays in the notice's quoted prose, never in the command (spec G4)
UNDO_TITLE = '--for-owner --title <the old title above>'
SHELF_REFUSAL = ('j{number} is with {name}: the chat that claims the role acts on it. Or flag it:\n'
                 '  sessions.py job j{number} --to-triage --why "<line>"')
CODEX_REFUSAL = ('j{number} is with {name}, a Codex chat: only that chat acts on it. Tell it: sessions.py msg send --to '
                 '{chat_id} --text "<what and why>". Or flag it:\n  sessions.py job j{number} --to-triage --why "<line>"')
STARTED_REFUSAL = 'j{number} {why}: only its owner acts on it. ' + TELL_OR_FLAG
COORDINATOR_ONLY = ("{flag} is the coordinator's: tell the job's owner instead: sessions.py queue <session> --note "
                    '"<what and why>".')
FOR_OWNER_WITH = ('--for-owner goes with job j<id> drop|done|reopen, --title, --owner, --unfold or --refold (an '
                  'undo), and --why "<line>".')
NOT_AN_UNDO = ('Not an undo of the coordinator\'s "{row}" (j{number}): an undo names its first session while the job '
               'is unchanged since. ')
SHARED = 'j{number} is in {where} with {others}: {who} first ({how}), then move j{number}.'  # {who}: SPLITS
SPLITS = ('the coordinator splits it', 'split it')  # said to the owner, to the coordinator (ledger M-T14-4)


def retitle(conn: store.Connection, number: int, title: str, stamp: str, by: str, prefix: str = '') -> bool:
    """Job `number` called `title`; its history row keeps the old one. `prefix`: a note written for another (the
    coordinator's, classified by the rest). The title it has already: nothing written (no clock restart), False."""
    found = store.job(conn, number)
    if found is None:
        raise ValueError(f'j{number}: no such job')
    if (found['title'] or '') == title:
        return False
    if found['origin'] == 'external' and sender_line(found['title']):
        raise Refusal(f'j{number} keeps its sender title to protect the outside message.')
    store.set_fields(conn, number, title=title)
    store.add_history(conn, number, found['stage'], stamp, by, prefix + RETITLED.format(old=found['title'] or ''))
    return True


def closed_text(who: Who, asks: Sequence[Ask]) -> str:
    """close-ask's answer for a closed session: no tab to close; each close ask left on its card (CLOSE_ASK: its
    question or command speaks of closing) is marked done by `ask --for` (the one command that clears it). Any
    other ask is its own matter: not named."""
    closing = [ask.id for ask in asks if CLOSE_ASK.search(ask.why) or CLOSE_ASK.search(ask.run)]
    return ' '.join([f'{who.name} is closed: nothing to close.',
                     *(f'A close ask on record: sessions.py ask --for {_named(who)} --done a{number}.'
                       for number in closing)])


# -- F2: move a job ---------------------------------------------------------------------------------------------------

def move_job(conn: store.Connection, number: int, into: int, stamp: str, into_name: str | None,
             from_name: str | None = None, prefix: str = '') -> None:
    """Job `number` becomes row `into`'s: store.reown_open_jobs for one job. Started (current or set aside): a
    CURRENT_NOTE row first, so it stays started once both clear; ranked after `into`'s next list; the old owner's
    set-aside job made current when it was current; `into_name` its queue name; its notes follow; origin next or
    handover becomes queued (the next write would drop it; no backlog payload holds it), the old origin in the
    history row `moved from <a> to <b>`."""
    found = store.job(conn, number)
    if found is None:
        raise ValueError(f'j{number}: no such job')
    if found['current'] or found['set_aside']:
        store.add_history(conn, number, found['stage'], stamp, 'command', CURRENT_NOTE)
    with store.classified(conn.path):
        conn.execute('UPDATE jobs SET current = 0, set_aside = NULL, next_rank = CASE WHEN next_rank IS NULL THEN NULL '
                     'ELSE (SELECT COALESCE(MAX(next_rank) + 1, 0) FROM jobs WHERE owner = ?) END, owner = ?, '
                     "owner_name = COALESCE(?, owner_name), origin = CASE WHEN origin IN ('next', 'handover') "
                     "THEN 'queued' ELSE origin END WHERE id = ?", (into, into, into_name, number))
        if found['current']:
            store._promote(conn, found['owner'], stamp)
    notes_store.move_job_notes(conn, number, into)
    moved = MOVE_NOTE.format(source=from_name or found['owner_id'][:8], target=into_name or '?') + (
        MOVED_ORIGIN.format(origin=found['origin']) if found['origin'] in ('next', 'handover') else '')
    store.add_history(conn, number, found['stage'], stamp, BY, prefix + moved)


# -- F1: the checks ---------------------------------------------------------------------------------------------------

def _last_active(directory: Directory, owner_id: str) -> date | None:
    entry = next((entry for entry in (*directory.dormant, *directory.old) if entry.session_id == owner_id), None)
    try:
        return date.fromisoformat(entry.last_active) if entry is not None else None
    except ValueError:  # 'unknown'
        return None


def owner_who(directory: Directory, owner_id: str) -> Who:
    """A job's owner as the board names it (a former id: the running session's), else its id's start."""
    current = directory.aliases.get(owner_id, owner_id)
    return Who(directory.display.get(current) or owner_id[:8], current)


def for_owner_refusal(directory: Directory, owner_id: str, job: sqlite3.Row, started: bool,
                      now: datetime) -> str | None:
    """Why the coordinator may not act on `job` for its owner (spec F1), or None. The owner (its key through the
    directory's aliases: a running session's former key reads running) not running and last active over
    CLOSED_LONG_DAYS ago (unknown: refused); the job intake, not current, not set aside, never `started`."""
    who = owner_who(directory, owner_id)
    if owner_id.startswith(SHELF_PREFIX):
        return SHELF_REFUSAL.format(name=who.name, number=job['id'])
    last = None if owner_id in directory.aliases else _last_active(directory, owner_id)
    if last is None or (now.astimezone().date() - last).days <= CLOSED_LONG_DAYS:
        return CLOSED_LONG_REFUSAL.format(name=who.name, named=_owner_word(directory, who), days=CLOSED_LONG_DAYS,
                                          number=job['id'])
    why = (f"is at {job['stage']}" if job['stage'] != 'intake' else 'is current' if job['current']
           else 'is set aside' if job['set_aside'] else 'was current' if started else None)
    return None if why is None else STARTED_REFUSAL.format(number=job['id'], why=why,
                                                           named=_owner_word(directory, who))


def _owner_word(directory: Directory, who: Who) -> str:
    """The owner in a command: its bare name, else its pool-aware id key (owner_who's id-start stand-in not taken). The
    id too where another chat goes by the name: an undo by it is refused."""
    is_shared = not who.session_id.startswith(SHELF_PREFIX) and is_name_shared(directory, who)
    return session_word(None if is_shared else directory.display.get(who.session_id), who.session_id, directory)


@dataclasses.dataclass(frozen=True)
class Change:
    """One `job j<N>` change for another session (F1) or a move (F2), its words checked."""
    number: int
    action: str | None = None  # drop | done | reopen
    title: str | None = None
    owner: str | None = None  # --owner: the session it moves to
    unfold: bool = False
    refold: bool = False
    because: str = ''
    why: str = ''
    for_owner: bool = False
    to_triage: bool = False


def asked_change(number: int | None, action: str | None, title: str | None, owner: str | None, unfold: bool,
                 refold: bool, for_owner: bool, to_triage: bool, because: str | None, why: str | None,
                 keep_current: bool) -> Change | None:
    """run_job's F1 and F2 words checked before anything is read: the change asked, or None (none of them given)."""
    if not (for_owner or to_triage or owner is not None or refold or because is not None):
        return None
    if because is not None and not (for_owner and action in ('drop', 'done')):
        raise Refusal('--because goes with job j<id> drop|done --for-owner: cancelled, landed or repeat.')
    if refold and not for_owner:
        raise Refusal("--refold undoes the coordinator's unfold: job j<id> --refold --for-owner --why \"<line>\".")
    if number is None:
        raise Refusal('Name the job: job j<id> ' + ('--to-triage' if to_triage else '--for-owner' if for_owner
                                                    else '--owner <session>') + ' ...')
    if to_triage:
        if for_owner or why is None:
            raise Refusal('--to-triage takes why, one line, and nothing else: job j<id> --to-triage --why "<line>".')
        return Change(number, why=_line('--why', why), to_triage=True)
    if for_owner:
        if keep_current or not (action in ('drop', 'done', 'reopen') or title is not None or owner is not None
                                or unfold or refold):
            raise Refusal(FOR_OWNER_WITH)
        if action in ('drop', 'done') and (because not in BECAUSE or why is None):
            raise Refusal(f'job j{number} {action} --for-owner takes --because cancelled|landed|repeat and --why '
                          '"<evidence line>" (landed: the commit or job; repeat: j<M>).')
        if why is None:
            raise Refusal('--for-owner takes --why "<line>": the owner reads it.')
    elif why is not None and action not in ('drop', 'keep'):  # --owner alone: a move of the caller's own job
        raise Refusal('--why is the reason for a drop, a keep, --for-owner or --to-triage: a move of your own job '
                      'takes none (job j<id> --owner <session>).')
    return Change(number, action, _line('--title', title) if title is not None else None, owner, unfold, refold,
                  because or '', _line('--why', why) if why is not None else '', for_owner)


# -- F1, F2: the command ----------------------------------------------------------------------------------------------

@dataclasses.dataclass
class _Acting:
    """Who acts and on what: the job, its owner, the caller's key (read; made at the first write)."""
    conn: store.Connection
    found: sqlite3.Row
    owner: Who
    stamp: str
    caller: Caller
    mine: SessionFile | None
    name: str  # the caller's
    holder: str | None  # the coordinator's session id, running or not
    is_ended: bool = False  # the own job of a Codex chat that left or was revoked: nobody there reads a note

    def key(self) -> int:
        made = _own_key(self.conn, self.caller, self.mine)
        assert made is not None  # make=True always gives a row
        return made

    def tell(self, line: str) -> str:
        """The owner's notice (origin `notice`); the line said."""
        if self.is_ended:
            return f'{self.owner.name} is no longer a member here: nobody is told.'
        is_own = role_own.is_own(self.conn, self.found)  # on its job, else a release takes the note along
        number = notes_store.add_note(self.conn, self.found['owner'], line, '', 'notice', 'notice', self.stamp,
                                      origin_from=self.key(), origin_name=self.name,
                                      job=self.found['id'] if is_own else None)
        return f'{self.owner.name} is told (n{number}).'


def run_owner_change(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, mine: SessionFile | None,
                     files: Mapping[str, SessionFile], change: Change,
                     state_of: Callable[[int, int | None], State]) -> int:
    """`job jN --to-triage`, `--for-owner`, `--owner S`: every check, then the writes, then what was done, said."""
    directory = build_directory(root, env, now, state_of, caller=caller)
    if (change.for_owner or change.to_triage) and not _is_coordinator(caller, state_of):
        raise Refusal(COORDINATOR_ONLY.format(flag='--to-triage' if change.to_triage else '--for-owner'))
    target = named_chat(directory, change.owner, shelf=True, files=files) if change.owner is not None else None
    name = directory.display.get(directory.aliases.get(caller.session_id, caller.session_id)) or caller.session_id[:8]
    seated = project_seat(caller.root)
    holder = seated.session_id if seated is not None else None
    holder = directory.aliases.get(holder, holder) if holder is not None else None
    with _writing(caller.root) as conn:
        found = store.job(conn, change.number)
        if found is None:
            raise Refusal(f'There is no j{change.number} (sessions.py jobs --all lists them).')
        acting = _Acting(conn, found, owner_who(directory, found['owner_id']), _stamp(now), caller, mine, name, holder,
                         role_own.is_ended_chats(conn, found))
        if change.to_triage:
            lines = _flag(acting, change)
        elif not change.for_owner:
            lines = _own_move(acting, directory, target)
        else:
            lines = _for_owner(acting, directory, change, target, now)
    for line in lines:
        print(line)
    return 0


def _flag(acting: _Acting, change: Change) -> list[str]:
    """`--to-triage`: a history row `coordinator: to triage: <why>` (admin: the untouched clock runs on), stage
    unchanged; live while newer than the owner's triage stamp (sessions_tagged.flags). Closes and moves nothing."""
    found, number = acting.found, change.number
    if found['closed_at'] is not None:
        raise Refusal(f'j{number} is closed: --to-triage flags an open job.')
    if found['owner'] == _own_key(acting.conn, acting.caller, acting.mine, make=False):
        raise Refusal(f"j{number} is your own: --to-triage flags another session's job.")
    store.add_history(acting.conn, number, found['stage'], acting.stamp, BY,
                      PREFIX + TO_TRIAGE_NOTE.format(why=change.why))
    told = acting.tell(f'coordinator flagged j{number} for triage: {change.why}.')
    return [f'j{number} flagged for triage: {change.why}. {told}']


def _movable(acting: _Acting, directory: Directory, target: Who | None) -> Who:
    """A move's target, checked: another session than the owner, never the coordinator or a chat whose role moved on;
    folds stay within one owner."""
    number = acting.found['id']
    assert target is not None  # resolved whenever --owner is given
    if target.session_id == acting.owner.session_id:
        raise Refusal(f'j{number} is with {target.role} already.' if target.role else
                      f'j{number} is {acting.owner.name}\'s already.')
    if acting.found['origin'] == 'external':
        raise Refusal(f'j{number} is outside work: it stays with the session it was sent to.')
    if target.session_id == acting.holder:
        raise Refusal('The coordinator does no project work: move it to the session that will do it.')
    standby.refuse_named(acting.conn, directory, target)
    held = sessions_fold.open_folds(acting.conn)
    if number in held:
        raise Refusal(f'j{number} is folded under j{held[number]}: unfold it first, then move it.')
    if number in held.values():
        raise Refusal(f'j{number} holds folded jobs: unfold them first, then move it (folds stay within one owner).')
    return target


def _own_move(acting: _Acting, directory: Directory, target: Who | None) -> list[str]:
    """`job jN --owner S` by its owner."""
    found = acting.found
    key = _own_key(acting.conn, acting.caller, acting.mine, make=False)
    if found['closed_at'] is not None or key is None or found['owner'] != key:
        raise Refusal(f"j{found['id']} is not an open job of yours: only its owner moves it (the coordinator: "
                      '--for-owner, for a long-closed owner).')
    target = _movable(acting, directory, target)
    replanned = _replanned(acting.conn, directory, found['id'], target, SPLITS[0])
    move_job(acting.conn, found['id'], store.party(acting.conn, target.session_id, target.name), acting.stamp,
             target.name, acting.owner.name)
    return [f"Moved j{found['id']} from {acting.owner.name} to {target.shown}: {found['title']}.",
            *replanned.write(acting.conn, acting.stamp)]


@dataclasses.dataclass(frozen=True)
class _Replanned:
    """The coordinator's record once a job moves (None: no plan item or grant names it elsewhere), what changed."""
    data: dict | None
    lines: list[str]

    def write(self, conn: store.Connection, stamp: str) -> list[str]:
        if self.data is not None:  # its queue left out: derived from the jobs, the move already in them
            store.write_coordinator(conn, {key: value for key, value in self.data.items() if key != 'queue'}, stamp)
        return self.lines


def _replanned(conn: store.Connection, directory: Directory, number: int, target: Who, who: str) -> _Replanned:
    """The day's plan items and grants naming job `number` under a session other than `target`, once it moves there
    (plan add names only a session's own jobs; advance grants an item as it stands): a pending or granted item moves
    to `target`, pending (advance grants it afresh); a grant is taken back. One naming another open job too:
    Refusal, split first (`who`: SPLITS, by who is told). Reads only."""
    data = store.read_coordinator(conn)
    if data is None:
        return _Replanned(None, [])

    def stale(session_id: str, tasks: str) -> bool:
        return number in grant_job_ids(tasks) and directory.aliases.get(session_id, session_id) != target.session_id

    def alone(tasks: str, where: str, how: Callable[[str, int], str]) -> None:
        others = sorted(other for other in grant_job_ids(tasks) - {number}
                        if (found := store.job(conn, other)) is not None and found['closed_at'] is None)
        if others:
            named = ', '.join(f'j{n}' for n in others)
            raise Refusal(SHARED.format(number=number, where=where, others=named, who=who,
                                        how=how(named, len(others))))
    record = next((row.record for row in directory.running if row.session_id == target.session_id), None)
    changed: dict = dict(data)
    lines: list[str] = []
    plan = list(data['plan']) if isinstance(data.get('plan'), list) else []
    for index, item in enumerate(plan):
        if (isinstance(item, dict) and item.get('state') in sessions_tagged.LIVE_PLAN
                and isinstance(item.get('sessionId'), str) and isinstance(item.get('tasks'), str)
                and stale(item['sessionId'], item['tasks'])):
            alone(item['tasks'], f"plan item {item.get('id')}",  # spec G4: a bare name, else its id key
                  lambda named, count: f"sessions.py plan drop {item.get('id')}, then sessions.py plan add "
                                       f"{session_word(item.get('name'), item['sessionId'], directory)} "
                                       f'--count {count} --tasks "{named}"')
            plan[index] = {**item, 'sessionId': target.session_id, 'name': target.name, 'state': 'pending',
                           'pid': record.pid if record is not None else None,
                           'procStart': str(record.proc_start) if record is not None and record.proc_start else None}
            changed['plan'] = plan
            lines.append(f"Plan item {item.get('id')} moved to {target.shown} with j{number}: pending.")
    grants = dict(data['grants']) if isinstance(data.get('grants'), dict) else {}
    for key, value in list(grants.items()):
        if isinstance(value, dict) and stale(key, str(value.get('tasks') or '')):
            name = value.get('name') or key[:8]
            take_back = f'sessions.py grant {session_word(str(name), key, directory)} --count 0'
            alone(str(value.get('tasks')), f'the grant to {name}', lambda named, count: take_back)
            del grants[key]
            changed['grants'] = grants
            lines.append(f'The grant to {name} for j{number} is taken back: j{number} moved to {target.shown}.')
    return _Replanned(changed if lines else None, lines)


def _forward(rows: Sequence[sqlite3.Row], pattern: re.Pattern) -> tuple[int, re.Match] | None:
    """The newest history row of a kind (`pattern` on its note, prefix or not) when it is the coordinator's forward
    act: its index and match; else None (none, another's, or an undo: an undo is never undone, a redo is a new act)."""
    for index in range(len(rows) - 1, -1, -1):
        note = rows[index]['note'] or ''
        match = pattern.fullmatch(sessions_tagged.bare_note(note))
        if match is not None:
            return (index, match) if note.startswith(PREFIX) and not note.startswith(UNDO) else None
    return None


def _untouched(found: sqlite3.Row, rows: Sequence[sqlite3.Row], index: int) -> bool:
    """Nothing since row `index` but the coordinator's own rows, and the job still unstarted (intake, not current,
    not set aside): an owner's later change blocks an undo, as --refold's (then F1's forward checks apply)."""
    return (found['stage'] == 'intake' and not found['current'] and not found['set_aside']
            and all((row['note'] or '').startswith(PREFIX) for row in rows[index + 1:]))


_CLOSED = re.compile(re.escape(CLOSED_FOR).replace(r'\{how\}', '(?:done|dropped)').replace(r'\{because\}', '.+')
                     .replace(r'\{why\}', '.+'))
_RETITLED = re.compile(re.escape(RETITLED).replace(r'\{old\}', '(.*)'))
_MOVED = re.compile(re.escape(MOVE_NOTE).replace(r'\{source\}', '(.+)').replace(r'\{target\}', '(.+)'))
_UNFOLDED = re.compile(re.escape(sessions_fold.UNFOLDED_FROM).replace(r'\{new\}', '([1-9][0-9]*)'))
_UNFOLDED_BY = re.compile(re.escape(sessions_fold.UNFOLDED_BY.format(new='{new}', path=FOR_OWNER_PATH))
                          .replace(r'\{new\}', '([1-9][0-9]*)'))


def _is_own_close(rows: Sequence[sqlite3.Row]) -> bool:
    note = (rows[-1]['note'] or '') if rows else ''
    return note.startswith(PREFIX) and _CLOSED.fullmatch(note[len(PREFIX):]) is not None


def _undoes(acting: _Acting, directory: Directory, change: Change, target: Who | None) -> bool:
    """The change undoes the coordinator's own action, the newest of its kind on the job: no age check (spec F1).
    reopen and --refold are undos only."""
    found, rows = acting.found, store.history(acting.conn, acting.found['id'])
    if change.action == 'reopen':
        if found['closed_at'] is None:
            raise Refusal(f"j{found['id']} is open: nothing to reopen.")
        if not _is_own_close(rows):
            raise Refusal(f"j{found['id']} was not closed by the coordinator: only its owner reopens it.")
        return True
    if change.refold:
        return True  # checked by _refold_target
    if change.title is not None:
        retitled = _forward(rows, _RETITLED)  # moved since (ledger M-T14-2): another owner's job, a new act
        return (retitled is not None and retitled[1].group(1) == change.title and _untouched(found, rows, retitled[0])
                and not any(_MOVED.fullmatch(sessions_tagged.bare_note(row['note'] or ''))
                            for row in rows[retitled[0] + 1:]))
    if change.owner is not None and target is not None:
        moved = _forward(rows, _MOVED)
        # History keeps names. One that two chats share, or a shelf's, may lead to another than the job came from;
        # an id says which chat is meant
        by_name = bool(target.role) or change.owner.strip().casefold() == target.name.casefold()
        if target.session_id.startswith(SHELF_PREFIX) or by_name and is_name_shared(directory, target):
            return False
        return (moved is not None and moved[1].group(1) == target.name
                and moved[1].group(2).split(' (was ', 1)[0] == acting.owner.name and _untouched(found, rows, moved[0]))
    return False


def _not_undone(acting: _Acting, directory: Directory, change: Change, target: Who | None) -> str:
    """A move refused as a new act while the coordinator's newest move stands: why it was no undo (a session renamed
    since, or the job changed since), before the refusal. A move to a third session, its source still a session of
    that name: no undo attempt, '' (ledger M-T14-3)."""
    rows = store.history(acting.conn, acting.found['id'])
    moved = _forward(rows, _MOVED) if change.owner is not None and target is not None else None
    if moved is None or target is None:
        return ''
    source = moved[1].group(1)
    if source != target.name and source in directory.display.values():
        return ''
    return NOT_AN_UNDO.format(row=sessions_tagged.bare_note(rows[moved[0]]['note']), number=acting.found['id'])


def _refold_target(acting: _Acting, number: int) -> int:
    """`--refold`: the job the coordinator unfolded it from (its own unfold, or its F1 close of that job), checked."""
    for found in reversed(store.history(acting.conn, number)):
        note = found['note'] or ''
        match = (_UNFOLDED.fullmatch(note[len(PREFIX):]) if note.startswith(PREFIX) else _UNFOLDED_BY.fullmatch(note))
        if match is not None:
            return int(match.group(1))
        if _UNFOLDED.fullmatch(note) or note.startswith('unfolded: '):
            break  # the newest unfold is another's
    raise Refusal(f'j{number} was not unfolded by the coordinator: nothing to fold back.')


def _fold_back(acting: _Acting, number: int, new: int) -> list[str]:
    """Job `number` folded under `new` again (sessions_fold's allowances, the coordinator's); refused: said."""
    made = store.job(acting.conn, new)
    found = store.job(acting.conn, number)
    held = sessions_fold.open_folds(acting.conn)
    key = _own_key(acting.conn, acting.caller, acting.mine, make=False) or 0
    ids = {acting.caller.session_id, acting.mine.session_id if acting.mine is not None else ''}

    def names(conversation: str) -> str:
        return acting.name if conversation in ids else conversation[:8]
    if made is None or made['closed_at'] is not None:
        why: str | None = f'j{new} is closed'
    else:
        why = sessions_fold._why_not(acting.conn, found, number, made, held, key, True, names)
    if why is not None:
        return [f'j{number} not folded back under j{new}: {why}.']
    return sessions_fold.apply_replaces(acting.conn, new, [number], acting.key(), True, acting.stamp, names)


def _notice(number: int, title: str, action: str, why: str, detail: str = '', because: str = '', undo: bool = False,
            undo_words: str = '') -> str:
    """The owner's notice: `coordinator: <action> j<N> "<title>"<detail>: [undo: ][<because>: ]<why>.` and, for an
    action (not an undo), how to undo it. Built by joining: a title's braces stay text."""
    parts = [f'coordinator: {action} j{number} "{title}"{detail}', *(['undo'] if undo else []),
             *([because] if because else []), why]
    return ': '.join(parts) + '.' + ('' if undo or not undo_words
                                     else f' Undo: sessions.py job j{number} {undo_words} --why "<line>".')


def _unfolded_by_close(conn: store.Connection, new: int) -> list[int]:
    """Open jobs an F1 close of `new` unfolded and nothing has touched since (their newest history row says so)."""
    with store.classified(conn.path):
        jobs = [found['job'] for found in conn.execute(
            "SELECT DISTINCT job FROM job_links WHERE other = ? AND kind = 'unfolds' ORDER BY job", (new,))]
    note = sessions_fold.UNFOLDED_BY.format(new=new, path=FOR_OWNER_PATH)
    return [number for number in jobs if (rows := store.history(conn, number)) and rows[-1]['note'] == note
            and notes_store.pair_state(conn, number, new) == 'unfolds']


def _reopened_for_a_role(acting: _Acting, change: Change) -> list[str]:
    """`reopen --for-owner` of a job closed while a Codex chat had it: the lines said. []: no such job."""
    conn, found, number = acting.conn, acting.found, change.number
    is_undo = _is_own_close(store.history(conn, number))
    opened = (None if is_undo and not role_reopen.is_left_behind(conn, found)
              else role_reopen.by_coordinator(conn, found, acting.stamp, acting.name, PREFIX))
    now_there = store.job(conn, number)
    if opened is None or now_there is None:
        return []
    holder, stage = opened
    told = dataclasses.replace(acting, found=now_there, owner=holder,
                               is_ended=role_own.is_ended_chats(conn, now_there)).tell(
        _notice(number, found['title'], 'reopened', change.why, undo=is_undo))
    return [f"Reopened j{number} at {stage}, with {holder.name}, not made current: {found['title']}.", told]


def _for_owner(acting: _Acting, directory: Directory, change: Change, target: Who | None,
               now: datetime) -> list[str]:
    """`--for-owner`: the checks (F1 or an undo), then the action, the owner's notice, the lines said."""
    conn, found, number, owner = acting.conn, acting.found, change.number, acting.owner
    if found['origin'] == 'external':
        raise Refusal(f'j{number} is outside work: the external commands act on it (sessions.py external drop).')
    if change.action == 'reopen' and (said := _reopened_for_a_role(acting, change)):
        return said
    undo = _undoes(acting, directory, change, target)
    is_freed = (acting.is_ended and change.title is None and not change.unfold and not change.refold
                and (change.action in ('drop', 'done') or change.owner is not None))
    if not undo:
        if found['closed_at'] is not None:
            raise Refusal(f'j{number} is closed: --for-owner acts on an open job (reopen undoes its own close).')
        refused = (None if is_freed else CODEX_REFUSAL.format(number=number, name=owner.name, chat_id=found['owner_id'])
                   if role_reopen.work.is_codex_row(conn, found['owner']) else
                   for_owner_refusal(directory, found['owner_id'], found, sessions_tagged.ever_current(conn, number),
                                     now))
        if refused is not None:
            raise Refusal(_not_undone(acting, directory, change, target) + refused)
    prefix = UNDO if undo and (change.title is not None or change.owner is not None) else PREFIX
    title, stamp = found['title'], acting.stamp
    if change.action in ('drop', 'done'):
        how = 'done' if change.action == 'done' else 'dropped'
        store.close_job(conn, number, how, stamp, BY, PREFIX + CLOSED_FOR.format(how=how, because=change.because,
                                                                                 why=change.why))
        unfolded = sessions_fold.unfold_all(conn, number, FOR_OWNER_PATH, stamp, acting.key())
        told = acting.tell(_notice(number, title, how, change.why, because=change.because,
                                   undo_words='reopen --for-owner'))
        return [f'Closed j{number} ({how}) for {owner.name}: {title}.',
                *(f'j{each} back in the queue (unfolded: j{number} closed by {FOR_OWNER_PATH}).' for each in unfolded),
                told]
    if change.action == 'reopen':
        again = _unfolded_by_close(conn, number)
        was = MOVED_ORIGIN.format(origin='next') if found['origin'] == 'next' else ''
        if was:  # F7's trap, F2's answer: not current, its list place gone, the owner's next list write would drop it
            with store.classified(conn.path):
                conn.execute("UPDATE jobs SET origin = 'queued' WHERE id = ?", (number,))
        stage = store.reopen_job(conn, number, stamp, BY, make_current=False, note=PREFIX + REOPENED + was)
        lines = sessions_fold.reopen_closed_with(conn, number, stamp, BY, acting.key())
        for each in again:
            lines += _fold_back(acting, each, number)
        lines += standby.reopened_lines(conn, number)
        told = acting.tell(_notice(number, title, 'reopened', change.why, undo=True))
        return [f'Reopened j{number} at {stage} for {owner.name}, not made current: {title}.', *lines, told]
    if change.title is not None:
        if found['closed_at'] is not None:
            raise Refusal(f'j{number} is closed: --title renames an open job.')
        if not retitle(conn, number, change.title, stamp, BY, prefix):
            return [f'j{number} is already called {change.title}: nothing changed.']
        told = acting.tell(_notice(number, title, 'retitled', change.why, f' to "{change.title}"', undo=undo,
                                   undo_words=UNDO_TITLE))
        return [f'j{number} is called {change.title} (was {title}) for {owner.name}.', told]
    if change.owner is not None:
        moving = _movable(acting, directory, target)
        if found['closed_at'] is not None:
            raise Refusal(f'j{number} is closed: --owner moves an open job.')
        replanned = _replanned(conn, directory, number, moving, SPLITS[1])
        move_job(conn, number, store.party(conn, moving.session_id, moving.name), stamp, moving.name, owner.name,
                 prefix)
        told = acting.tell(_notice(number, title, 'moved', change.why, f' to {moving.shown}', undo=undo,
                                   undo_words=f'--for-owner --owner {_owner_word(directory, owner)}'))
        return [f'Moved j{number} from {owner.name} to {moving.shown} for {owner.name}: {title}.',
                *replanned.write(conn, stamp), told]
    if change.refold:
        new = _refold_target(acting, number)
        lines = _fold_back(acting, number, new)
        if not lines[0].startswith(f'j{number} folded under'):
            raise Refusal(lines[0])
        return [*lines, acting.tell(_notice(number, title, 'refolded', change.why, f' under j{new}', undo=True))]
    new = sessions_fold.open_folds(conn).get(number)  # --unfold
    if new is None:
        raise Refusal(f'j{number} is not folded: nothing to unfold (sessions.py jobs tags folded jobs).')
    notes_store.add_link(conn, number, new, 'unfolds', stamp, acting.key())
    store.add_history(conn, number, found['stage'], stamp, BY, PREFIX + sessions_fold.UNFOLDED_FROM.format(new=new))
    told = acting.tell(_notice(number, title, 'unfolded', change.why, f' from j{new}',
                               undo_words='--for-owner --refold'))
    return [f"j{number} unfolded from j{new}: back in {owner.name}'s queue.", told]

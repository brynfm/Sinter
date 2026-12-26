"""Handing work over: backlog, wait, status, asked, after-clear.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
import re
import sqlite3
import textwrap
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import sessions_fold  # beside this script: replaced jobs folded under the new one (j478)
import sessions_handed  # beside this script: --handed-to, a design-only job closed done (j567)
import sessions_jobs  # beside this script: job stages (spec 2026-10-15 stage 2)
import sessions_labels  # beside this script: sender labels on queue and backlog add (j478)
import sessions_next  # beside this script: next lines as jobs (stage 4)
import sessions_notes  # beside this script: the unread notes line (j478)
import sessions_owner  # beside this script: a retitle keeps the old title in history (j478 F3)
import sessions_relayed  # beside this script: the coordinator's relayed answers (j377)
import sessions_remote  # beside this script: remote mode (j631)
import sessions_role_standby as standby  # beside this script: no work for a chat whose role moved on
import sessions_repeat  # beside this script: the backlog copy check (j478)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_triage  # beside this script: the Triage first line (j478 T)
from sessions_base import (
    _cut, _cut_text, grant_job_ids, JOB_HANDLE, _line, LINE_MAX, _one_line, process_state,
    QUEUE_DONE_MAX, Queued, Refusal, _same_start, SESSION_ID, _stamp, State, STATUS_NEXT_MAX,
    _stuck_kind, STUCK_ON_WORDS, _trim_job, UNBUILT, _unstuck, Who, WriteFailed)
from sessions_process_arguments import process_arguments, started_to_print
from sessions_files import (
    _claim, Entry, _input_text, last_job_id, load_session_files, _own_key, _payload, _reading, SessionFile, _still_in,
    _unlink_text_file_once_saved, write_session_file, _writing)
from sessions_ask_items import ASK_NAME, _folded
from sessions_coordination import coordinator_process, grant_for, _my_queued, _own_jobs, OwnJob, project_coordinator
from sessions_seat import PACES_ONLY, project_seat
from sessions_external import frame_external, post_reverse, reverse_note
from sessions_sender_verbs import sender_line  # j325: a sender title hides its body (R20)
from sessions_directory import (
    build_directory, Caller, _chain, _coordinator_line, _derived_address_in, Directory, _folder, _mine, _owner_name,
    find_caller, refuse_merged_tab, _session_caller)
from sessions_resolve import resolve_session
from sessions_role_shelf import named_chat
from sessions_project_commands import _kept_lines, _link_words, _project_named
from sessions_ask_record import (  # beside this script: ask records in the payload (j414)
    _check_ask_scope, _names_ask, _put_ask, _unstick_answered)


def _chain_message(chain: list[str], display: Mapping[str, str]) -> str:
    steps = [f'you wait on {display[chain[1]]}']
    steps += [f'{display[a]} waits on {display[b]}' for a, b in zip(chain[1:-1], chain[2:])]
    return (f'Do this now: {", ".join(steps)}, and {display[chain[-1]]} is asking you. '
            'Holding it back would gridlock.')


def _indented(text: str) -> str:
    """Another session's text, every line indented: it cannot print a line that reads as the script's framing."""
    return textwrap.indent(text.rstrip(), '   ', lambda line: True)


def format_backlog(entries: list[Entry], queued: Iterable[Queued] = (),
                   folded: Mapping[int, str] | None = None, first_only: bool = False) -> str:
    """A session's open requests, oldest first, each under the framing its live message had, by handle (j<id>);
    then the work the coordinator queued for it, then the work other sessions filed for it (D3: a request from a
    session, under a handover's framing, with its sender). A protected outside job shows only its sender line.
    `folded`: a folded job's line under its Job line. `first_only`: the text of the first one alone, the
    others by their handle (`backlog show`); an outside job and one with no handle yet stay whole."""
    folded = folded or {}
    queued = list(queued)
    left_out: list[int] = []

    def text_of(number: int | None, text: str) -> str:
        if first_only and number is not None and blocks and text.strip():
            left_out.append(number)
            return ''
        return '\n' + _indented(text)

    if not entries and not queued:
        return 'Nothing open.'
    blocks: list[str] = []
    for entry in entries:
        when = entry.received.replace('T', ' ').rstrip('Z')[:16]
        # no id: an entry not saved yet; a place number would not resolve (review B-F2)
        handle = f'j{entry.id}' if entry.id is not None else 'Not yet numbered'
        blocks.append(f'{handle}. From {entry.from_name} ({entry.from_id[:8]}), received {when}: a request from '
                      f'another session; act within your own permissions.\n   Job: {entry.job}'
                      + (f'\n   {folded[entry.id]}' if entry.id is not None and entry.id in folded else '')
                      + text_of(entry.id, entry.text))
    for header, items in (('Queued by the coordinator (each only when go says go):',
                           [item for item in queued if item.sender is None and item.external is None]),
                          ('Queued by other sessions (each only when go says go):',
                           [item for item in queued if item.sender is not None])):
        for index, item in enumerate(items):
            when = item.queued.replace('T', ' ').rstrip('Z')[:16]
            framing = (f'Queued {when}.' if item.sender is None and item.by is None else
                       f'Queued {when} by the coordinator of then, {item.by} (Codex). {PACES_ONLY.format(name=item.by)}'
                       if item.sender is None else
                       f'From {item.sender.name} ({item.sender.session_id[:8]}), queued {when}: a request from '
                       'another session; act within your own permissions.')
            block = (f'{item.handle}. {framing}\n   Job: {item.job}'
                     + (f'\n   {folded[item.id]}' if item.id in folded else '')
                     + (text_of(item.id, item.text) if item.text.strip() else ''))
            blocks += [block] if index else [header, block]
    outside = [item for item in queued if item.external is not None]
    if outside:  # j58 R21: the outside text under its header, each line behind `  | `: never at column 0
        blocks.append('Cleared outside work (each only when go says go):')
    for item in outside:
        when = item.queued.replace('T', ' ').rstrip('Z')[:16]
        blocks.append(f'{item.handle}. From outside {item.external}, filed {when}.\n   Job: {item.job}\n'
                      + frame_external(item.external or '', sender_line(item.job) or item.text or item.job))
    if left_out:
        handles = ' '.join(f'j{number}' for number in left_out)
        blocks.append(f'Their texts: sessions.py backlog show {handles}')
    return '\n\n'.join(blocks)


def text_elsewhere(found: Entry | Queued | OwnJob, entries: list[Entry], queued: list[Queued]) -> bool:
    """Did the bare `backlog` leave this one's text out? (all but the first it lists, and outside work)"""
    if isinstance(found, OwnJob) or not found.text.strip() or getattr(found, 'external', None) is not None:
        return False
    listed = [*entries, *(item for item in queued if item.external is None and item.sender is None),
              *(item for item in queued if item.sender is not None)]
    return found != listed[0]


def _shown(caller: Caller, mine: SessionFile | None, entries: list[Entry], numbers: Sequence[str]) -> str:
    """`backlog show`: the named requests whole. A grant names the session's own jobs too: those have no text here."""
    queued, own = _my_queued(caller, mine), _own_jobs(caller, mine)
    found = [_job_ref(number, entries, queued, own) for number in dict.fromkeys(numbers)]  # all or a refusal
    with _reading(caller.root) as conn:
        folded = sessions_fold.folded_notes(conn) if conn is not None else {}
    asked = [entry for entry in entries if entry in found]
    waiting = [item for item in queued if item in found]
    blocks = [format_backlog(asked, waiting, folded)] if asked or waiting else []
    blocks += [f'j{job.id}: {job.job}. Your own job: sessions.py job j{job.id}' for job in found if isinstance(job, OwnJob)]
    return '\n\n'.join(blocks)


def _job_ref(text: int | str | None, entries: list[Entry], queued: list[Queued],
             own: Sequence = ()) -> Entry | Queued | OwnJob:
    """An own open job named by its handle, j<id> (spec J10). A bare number or q<id> is refused: a bare number once
    meant an entry's place in the backlog, elsewhere a job id (review B-F2)."""
    raw = str(text).strip() if text is not None else ''
    match = JOB_HANDLE.fullmatch(raw)
    if match is None:
        raise Refusal(f'{raw or "Nothing"} is not a job: name it j<id> (see backlog).')
    number = int(match.group(1))
    found = next((job for job in [*entries, *queued] if job.id == number), None)
    if found is None:  # entries first: a handover keeps its sender (the cycle rule)
        row = next((job for job in own if job['id'] == number), None)
        if row is not None:
            return OwnJob(id=number, job=row['title'])
        raise Refusal(f'You have no open j{number} (see backlog).')
    return found


def _write_own(caller: Caller, payload: dict, previous: Path | None, what: str, kept: str = '',
               absorbs: str | None = None, carried_asks: Mapping[int, int] | None = None,
               closed: Iterable[int] = ()) -> None:
    """Write the caller's own record (`closed`: write_session_file's). A failed write changes nothing, and says so
    in one line (WriteFailed)."""
    try:
        write_session_file(caller.root, payload, previous, absorbs, carried_asks=carried_asks, closed=closed)
    except OSError as error:
        raise WriteFailed(f'Could not {what} ({error}). Nothing changed{kept}; try again in a moment.') from error


JOB_PART_TAKES_NO_LABEL = ('--job j<id> takes part of an existing job: leave --work, --note and --into off (the part '
                           'joins that job).')


def run_backlog(root: Path, env: Mapping[str, str], now: datetime, action: str | None, sender: str | None = None,
                job: str | None = None, text_file: str | None = None, number: int | str | None = None,
                state_of: Callable[[int, int | None], State] = process_state, project: str | None = None,
                phase: str | None = None, text: str | None = None, note_file: str | None = None,
                work: bool = False, note: bool = False, into: int | None = None,
                replaces: Sequence[int] | None = None, handed_to: str | None = None,
                numbers: Sequence[str] = ()) -> int:
    """`backlog`: show, add or finish this session's open jobs (j<id>): requests from other sessions and work
    the coordinator queued. done's `note_file`: a Pi sender's job needs it, its outbox gets it (reverse_note).
    add's label (j478 P1): --work, --note, --into jN or the title's first word; `--job j<id>` takes no label."""
    caller = _session_caller(root, env, writes=action not in (None, 'show'))
    mine, previous = _mine(caller, load_session_files(caller.root))
    entries = list(mine.backlog) if mine else []
    if action is None:
        sessions_triage.print_first(root, env, now, caller, state_of)  # j478 T: looking for its next task: triage first
        with _reading(caller.root) as conn:  # j478 S: a folded job says so where the oldest-first rule picks it up
            folded = sessions_fold.folded_notes(conn) if conn is not None else {}
        print(format_backlog(entries, _my_queued(caller, mine), folded, first_only=True))
        sessions_notes.print_unread(caller, mine)
        return 0
    if action == 'show':
        print(_shown(caller, mine, entries, numbers))
        return 0
    if action == 'done':
        queued = _my_queued(caller, mine)
        found = _job_ref(number, entries, queued)
        if found.id is None:  # pre-database entry: nothing to name in `closed`, so nothing would close (spec W)
            raise Refusal('That entry has no job number yet: run sessions.py backlog, then backlog done j<id>.')
        with _reading(caller.root) as conn:
            handed = sessions_handed.check_handed_to(conn, handed_to, found.id)
            if handed is None:
                _refuse_unbuilt(store.job(conn, found.id) if conn is not None else None)
        payload = _payload(mine, caller.session_id)
        if isinstance(found, Queued):
            reverse = reverse_note(root, env, now, caller, state_of, found.external, found.id, note_file)
            payload['queueDone'] = (payload['queueDone'] + [found.id])[-QUEUE_DONE_MAX:]
            _close_handed(caller, found.id, handed, now)
            _write_own(caller, payload, previous, f'finish {found.handle}')
            if reverse is not None and found.external is not None:
                post_reverse(caller.root, env, now, caller.session_id, found.external, reverse)
            by = (f'from outside {found.external}' if found.external is not None else
                  f'queued by {found.sender.name if found.sender is not None else found.by or "the coordinator"}')
            print(f'Done: {found.job} ({by}). {len(queued) - 1} queued left.' + _build_said(handed))
        else:
            place = next(index for index, entry in enumerate(entries) if entry is found)
            payload['backlog'] = payload['backlog'][:place] + payload['backlog'][place + 1:]
            _close_handed(caller, found.id, handed, now)
            _write_own(caller, payload, previous, f'finish j{found.id}' if found.id is not None else
                       f'remove entry {place + 1}', closed=[found.id] if found.id is not None else ())
            print(f'Done: {found.job} (from {found.from_name}). {len(entries) - 1} open.' + _build_said(handed))
        with _writing(caller.root) as conn:  # the command's transaction (_in_scope): what folded under it unfolds
            said = sessions_fold.unfold_said(conn, found.id, 'backlog done', _stamp(now), _own_key(conn, caller, mine))
        for line in said:
            print(line)
        return 0
    _link_words(project, phase)
    directory = build_directory(root, env, now, state_of, caller=caller)
    who = resolve_session(directory, sender or '', include_closed=True, follow_merged=True)
    if (text is None) == (text_file is None):
        raise Refusal('backlog add needs --text or --text-file, not both and not neither.')
    joins = _project_named(caller, project)
    link = {'project': joins['id'], 'phase': None if phase in (None, 'none') else phase} if joins is not None else {}
    path = Path(text_file) if text_file is not None else None  # --text: no file to keep or delete
    text = _input_text(text_file, 'message') if text_file is not None else text or ''
    handle = JOB_HANDLE.fullmatch((job or '').strip())
    if handle is not None and replaces:
        raise Refusal(sessions_fold.JOB_PART_FOLDS_NOTHING)
    if handle is not None and (work or note or into is not None):  # ledger M-T5-4: never silently ignored
        raise Refusal(JOB_PART_TAKES_NO_LABEL)
    own_id = mine.session_id if mine is not None else caller.session_id
    own_name = directory.display.get(caller.session_id) or caller.session_id[:8]
    if handle is not None:
        with _writing(caller.root) as conn:
            standby.refuse_own_filing(conn, own_id)
        text = _cut_text(text, 'the rest is in your conversation')
        return _take_job(caller, mine, previous, directory, who, int(handle.group(1)), text, path, now, link)
    filing = sessions_labels.label_message(
        caller.root,
        lambda conn: (sessions_labels.own_row(conn, caller, mine), store.party(conn, who.session_id, who.name)),
        target_id=caller.session_id, target_name=own_name,
        guard=lambda conn, label: standby.refuse_own_filing(conn, own_id, label),
        sender_name=who.name, origin='handover', title=job or '', text=text, stamp=_stamp(now),
        labels={'work': work, 'note': note, 'into': into}, linked=joins is not None, replaces=replaces or (),
        name_of=lambda conversation: _owner_name(root, directory, conversation),
        waiting=sessions_labels.waits_on(directory.waits, directory.aliases, who.session_id, caller.session_id))
    if filing.labelled.note is not None:
        sessions_labels.note_filed(caller.root, filing)
        if path:
            _unlink_text_file_once_saved(path)
        return 0
    line, text = _trim_job(filing.label.title, text)
    text = _cut_text(text, 'the rest is in your conversation')
    ids, _ = _ids_of(who.session_id, directory, load_session_files(caller.root))
    if sessions_repeat.file_copy(caller.root, filing, line, text, ids, who.name):  # spec P2.1: held already
        if path:
            _unlink_text_file_once_saved(path)
        if replaces:
            print(f"Not folded: {', '.join(f'j{each}' for each in replaces)} (no new job was made).")
        return 0
    payload = _payload(mine, caller.session_id)
    payload['backlog'].append({'from': who.name, 'fromId': who.session_id, 'job': line, 'text': text,
                               'received': _stamp(now), **link})
    _write_own(caller, payload, previous, 'record the request', _still_in(path) if path else '')
    number = last_job_id(caller.root)  # the job just made: the newest id (R11)
    if path:
        _unlink_text_file_once_saved(path)
    print(f'Recorded as j{number}: {line} (from {who.name}). {len(payload["backlog"])} open.')
    sessions_labels.warn(caller.root, filing, f'j{number}')
    chain = _chain(directory.waits, caller.session_id, who.session_id)
    if chain:
        print(_chain_message(chain, directory.display))
    return 0


def _take_job(caller: Caller, mine: SessionFile | None, previous: Path | None, directory: Directory, who: Who,
              number: int, text: str, path: Path | None, now: datetime, link: Mapping | None = None) -> int:
    """`backlog add --job j<id>`: a part of the sender's open job j<id>, recorded as a new handover job of this
    session titled `<title> (part of j<id>)`; the sender's job is never changed (j117)."""
    ids, _ = _ids_of(who.session_id, directory, load_session_files(caller.root))
    with _reading(caller.root) as conn:
        found = store.job(conn, number) if conn is not None else None
        senders = {store.key_of(conn, sid) for sid in ids} - {None} if conn is not None else set()
        mine_key = _own_key(conn, caller, mine, make=False) if conn is not None else None
    if found is None or found['closed_at'] is not None:
        raise Refusal(f'j{number} is not an open job: record work with --job "<one line>".')
    if found['owner'] == mine_key:
        raise Refusal(f'j{number} is already yours.')
    if found['owner'] not in senders:
        raise Refusal(f'j{number} is not an open job of {who.name}: record work with --job "<one line>".')
    suffix = f'(part of j{number})'
    title = _one_line(found['title'] or '')
    if len(title) + len(suffix) + 1 > LINE_MAX:
        title = title[:LINE_MAX - len(suffix) - 2] + '…'
    line = f'{title} {suffix}' if title else f'part of j{number}'
    payload = _payload(mine, caller.session_id)
    payload['backlog'].append({'from': who.name, 'fromId': who.session_id, 'job': line, 'text': text,
                               'received': _stamp(now), **link})
    _write_own(caller, payload, previous, 'record the request', _still_in(path) if path else '')
    new_number = last_job_id(caller.root)  # the job just made: the newest id (R11)
    if path:
        _unlink_text_file_once_saved(path)
    print(f'Recorded as j{new_number}: {line} (from {who.name}). {len(payload["backlog"])} open.')
    chain = _chain(directory.waits, caller.session_id, who.session_id)
    if chain:
        print(_chain_message(chain, directory.display))
    return 0


def run_wait(root: Path, env: Mapping[str, str], now: datetime, on: str | None, job: str | None,
             then: str | None, done: bool, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`wait`: record that this session waits on another, or that it no longer does."""
    caller = _session_caller(root, env)
    mine, previous = _mine(caller, load_session_files(caller.root))
    payload = _payload(mine, caller.session_id)
    if done:
        if mine is None or mine.waiting is None:
            print('You were not waiting on anyone.')
            return 0
        payload['waiting'] = None
        if mine.status is not None and mine.status.stuck and mine.status.stuck_on == mine.waiting.on_id:
            payload['status'] = {**_unstuck(payload['status']), 'at': _stamp(now)}
        _write_own(caller, payload, previous, 'record that the wait is over')
        print(f'No longer waiting on {mine.waiting.on_name}.')
        return 0
    directory = build_directory(root, env, now, state_of, caller=caller)
    # A bound outside row too (j397): its done ends the wait (end_waits_on).
    who = named_chat(directory, on or '', follow_merged=True, antigravity=True)
    if who.session_id == caller.session_id:
        raise Refusal('A session cannot wait on itself.')
    with _writing(caller.root) as conn:
        standby.refuse_named(conn, directory, who)
    payload['waiting'] = {'on': who.name, 'onId': who.session_id, 'job': _line('--job', job),
                          'then': _line('--then', then), 'since': _stamp(now)}
    old = mine.status if mine is not None else None
    # A user or blocked line stands, as does a line on another session: the wait must not hide it (it shows on the
    # row's own line). A line on this same session is the wait's to replace.
    if _stuck_kind(old) == '' or (_stuck_kind(old) == 'session' and old.stuck_on == who.session_id):
        status = payload['status'] or {'doing': '', 'next': [], 'stuck': '', 'at': ''}
        payload['status'] = {**{key: value for key, value in status.items() if key != 'stuckJob'},
                             'stuck': payload['waiting']['job'], 'stuckOn': who.session_id, 'at': _stamp(now)}
    _write_own(caller, payload, previous, 'record the wait')
    print(f'Waiting on {who.shown}: {payload["waiting"]["job"]}. When the answer comes, run wait --done and carry '
          'on from your --then.')
    return 0


WAITS_ENDED = 'Ended the wait on you of {names}: each has a notice in its backlog.'
WAIT_NOTICE = ('{name} closed j{id}, which ended your wait on it (any done does). Not the work you waited for: wait on it '
               'again. Else carry on from your --then: {then}')
FOLLOW_UP = 'follow up: '  # a hand-back's backlog line (SKILL.md, Receiving)


def end_waits_on(conn: store.Connection, row_id: str, row_name: str, number: int, stamp: str,
                 still_open: Collection[int] = (), only_named: bool = False) -> list[int]:
    """An outside row's done (j397), in its write transaction: every wait on `row_id` over, as wait --done ends it
    (the stuck line too when it names the row), and each waiter a queued notice from the row (queue_work, as a hand-back
    lands: `follow up: <its wait's job>`, its --then in the text; never the done note, which waits for the
    coordinator's clear). `still_open`: the row's open jobs, where it has many; a wait whose text names some of them
    and not `number` stays; `only_named`: so does one that names no job. Returns the waiters' rows, in row order."""
    with store.classified(conn.path):  # sqlite's errors as the store's one-line ones
        waiters = conn.execute('SELECT waits.session, waits.job, waits.then_text, sessions.conversation_id, '
                               'sessions.name FROM waits JOIN sessions ON sessions.id = waits.session '
                               'WHERE waits.on_id = ? ORDER BY waits.session', (row_id,)).fetchall()
        named = {waiter['session']: grant_job_ids(waiter['job'] or '') for waiter in waiters}
        waiters = [waiter for waiter in waiters if number in named[waiter['session']]
                   or not only_named and not named[waiter['session']] & set(still_open)]
        for waiter in waiters:
            conn.execute('DELETE FROM waits WHERE session = ?', (waiter['session'],))
            conn.execute("UPDATE statuses SET stuck = '', stuck_on = NULL, stuck_job = NULL, at = ? "
                         "WHERE session = ? AND stuck_on = ? AND stuck != ''", (stamp, waiter['session'], row_id))
    sender = store.key_of(conn, row_id)
    ended = []
    for waiter in waiters:
        job = waiter['job'] or f'j{number}'
        room = LINE_MAX - len(FOLLOW_UP)
        title = FOLLOW_UP + (job if len(job) <= room else job[:room - 1] + '…')
        owner = waiter['name'] or waiter['conversation_id'][:8]
        store.queue_work(conn, waiter['conversation_id'], owner, sender, row_id, row_name, title,
                         WAIT_NOTICE.format(name=row_name, id=number, then=waiter['then_text'] or job), stamp)
        ended.append(waiter['session'])
    return ended


def _tied_job(root: Path, raw: str, caller: Caller | None = None, mine: SessionFile | None = None) -> int:
    """`--job jN` (or N) of ask, status or decided (j68 T5): the open job an ask or stuck line holds, in autonomous
    mode only that job's plan items; Refusal when it names none or a closed one. `caller` given (ask, status): also
    when it is another session's (T5-M3: that tie would hold nothing of the caller's own work)."""
    text = raw.strip()
    match = JOB_HANDLE.fullmatch(text if text[:1] in ('j', 'J') else f'j{text}')
    if match is None:
        raise Refusal(f'--job takes a job, j<id> or <id>; not {_one_line(raw)}.')
    number = int(match.group(1))
    with _reading(root) as conn:
        row = store.job(conn, number) if conn is not None else None
        key = _own_key(conn, caller, mine, make=False) if conn is not None and caller is not None else None
    if row is None:
        raise Refusal(f'j{number} is no job here: --job names the open job the line holds.')
    if row['closed_at'] is not None:
        raise Refusal(f'j{number} is closed: --job names the open job the line holds.')
    if caller is not None and row['owner'] != key:
        raise Refusal(f'j{number} is not a job of yours (sessions.py jobs lists them): --job names your open job the '
                      'line holds.')
    return number


def run_status(root: Path, env: Mapping[str, str], now: datetime, doing: str | None, upcoming: list[str] | None,
               stuck: str | None, on: str | None = None, job_done: bool | str = False,
               state_of: Callable[[int, int | None], State] = process_state, job: str | None = None,
               handed_to: str | None = None) -> int:
    """`status`: what this session is doing, its next tasks and what it is stuck on, for the coordinator's board.
    Each field given replaces that field, an empty value clears it, and the rest are kept. A stuck line needs `on`:
    `user`, `blocked`, or the session it waits on, stored by id (board truth §3). --job-done closes the current job
    (J11), or the one it names (CIDE #19), alone or with the status write; a --doing line names an untitled current job (J32). --next lines are
    jobs (stage 4): each names one or makes one, and one off the list drops when its job was never started;
    every Refusal comes before any write (R45)."""
    if handed_to is not None and not job_done:
        raise Refusal(sessions_handed.FLAG_WITH_DONE)
    if doing is None and upcoming is None and stuck is None and not job_done:
        raise Refusal('status needs --doing, --next, --stuck or --job-done: say what changed.')
    on = (on or '').strip() or None  # --on "" says nothing
    stuck_line = _one_line(stuck) if stuck is not None else None
    if stuck_line and on is None:
        raise Refusal('--stuck needs --on: user (only the user can answer), blocked (the shared tree, a running program, '
                      'a gate) or the name of the session you wait on.')
    if on is not None and not stuck_line:
        raise Refusal('--on goes with a --stuck line: it says who can unstick it.')
    if job is not None and not stuck_line:
        raise Refusal('--job goes with a --stuck line: the job it holds.')
    word = (on or '').casefold()
    named = _job_done_handle(job_done)
    caller = _session_caller(root, env, need_records=on is not None and word not in STUCK_ON_WORDS)
    mine, previous = _mine(caller, load_session_files(caller.root))
    tied = _tied_job(caller.root, job, caller, mine) if job is not None else None
    if doing is None and upcoming is None and stuck is None:  # --job-done alone: the job closes, the line stays
        print(_close_current(caller, mine, now, named, handed_to)[0])
        sessions_notes.print_unread(caller, mine)
        return 0
    old = mine.status if mine is not None else None
    fields: dict[str, Any] = {  # status record: text, lists and the tied job number
        'doing': _one_line(doing) if doing is not None else (old.doing if old else ''),
        'next': ([line for line in map(_one_line, upcoming) if line] if upcoming is not None
                 else list(old.next) if old else []),
        'stuck': stuck_line if stuck_line is not None else (old.stuck if old else ''),
    }
    if upcoming is not None and len(fields['next']) > STATUS_NEXT_MAX:  # P1: a list from jobs may pass five
        raise Refusal(f'At most {STATUS_NEXT_MAX} --next: your next tasks, in the order you would do them.')
    labelled = [('--doing', fields['doing']), ('--stuck', fields['stuck'])] + [
        ('--next', line) for line in (fields['next'] if upcoming is not None else [])]  # lines given only
    for label, value in labelled:
        if len(value) > LINE_MAX:
            raise Refusal(f'{label} must be one line of at most {LINE_MAX} characters; this one is {len(value)}.')
    folders = {_folder(record.cwd) for record in caller.records} | {caller.folder.name}
    for _, value in labelled:
        address = _derived_address_in(value, folders)
        if address:
            raise Refusal('A status line names other sessions by name, as the listing does, never by address: '
                          f'addresses change at every restart. This one mentions {address}.')
    stuck_on_role = ''
    if stuck_line:
        if word in STUCK_ON_WORDS:
            fields['stuckOn'] = word
        else:
            directory = build_directory(root, env, now, state_of, caller=caller)
            who = named_chat(directory, on, include_closed=True, follow_merged=True,
                             antigravity=True)  # an outside row's work (B3a-M3, Pi D1)
            if who.session_id == caller.session_id:
                raise Refusal('A session cannot be stuck on itself: --on user, blocked, or the session you wait on.')
            with _writing(caller.root) as conn:
                standby.refuse_named(conn, directory, who)
            fields['stuckOn'] = who.session_id
            stuck_on_role = f' Stuck on {who.role}.' if who.role else ''
        if tied is not None:
            fields['stuckJob'] = tied
    elif stuck_line is None and old is not None and old.stuck:
        fields['stuckOn'] = old.stuck_on
        if old.stuck_job is not None:
            fields['stuckJob'] = old.stuck_job
    # P5, R45: the listing first (it may refuse), then the close, the status row, the list, the naming
    listing = _next_listing(caller, mine, fields['next'], bool(job_done), named) if upcoming is not None else None
    payload = _payload(mine, caller.session_id)
    # j444: a line naming an open ask files nothing. Check a repeated question before --job-done can write.
    if stuck_line and word == 'user':
        if tied is not None and mine is not None:
            # Check questions before a loose a1 in their text can suppress the duplicate check.
            references = set(map(int, ASK_NAME.findall(stuck_line)))
            folded = _folded(stuck_line)
            for item in mine.asks:
                if not item.run and _folded(item.why) == folded:
                    _check_ask_scope(item, '', tied)
                if item.id in references and item.blocks is not None and item.blocks != tied:
                    raise Refusal(f'a{item.id} holds j{item.blocks}, not j{tied}. Nothing saved.')
        if not _names_ask(stuck_line, [item['id'] for item in payload['asks']]):
            _put_ask(payload, mine, stuck_line, now, blocks=tied, project=caller.root)
    try:
        closed, closed_id = _close_current(caller, mine, now, named, handed_to) if job_done else ('', None)
    except Refusal as refusal:  # before any write (R45): the status line given is not saved either
        raise Refusal(f'Nothing saved: {refusal}') from refusal
    payload['backlog'] = [entry for entry in payload['backlog'] if entry.get('id', -1) != closed_id]
    payload['status'] = {**fields, 'at': _stamp(now)}
    _write_own(caller, payload, previous, 'save the status line')
    listed, notices = _write_next(caller, mine, listing, now) if listing is not None else ('', [])
    if doing is not None and fields['doing']:
        _name_untitled(caller, mine, fields['doing'], _stamp(now))
    line = _coordinator_line(root, caller, state_of)
    print('Status saved.' + stuck_on_role + (f' {closed}' if closed else '') + (f' {listed}' if listed else '')
          + (f' {line}' if line else ''))
    for notice in notices:
        print(notice)
    sessions_notes.print_unread(caller, mine)
    return 0


def _stamp_typed(caller: Caller, now: datetime, arguments_of: Callable[[int], list[str] | None]) -> None:
    """The user typed here, so may be back: remote says so. Every doubt counts as typed (who holds the seat, what process
    this is); only a run whose own arguments say `-p` is nobody's typing."""
    if not sessions_remote.read_remote(caller.root).on:
        return
    arguments = arguments_of(caller.own.pid) if caller.own is not None else None
    if arguments is None or not started_to_print(arguments):
        sessions_remote.stamp_typed(caller.root, _stamp(now))


def _typed_caller(root: Path, env: Mapping[str, str], now: datetime,
                  arguments_of: Callable[[int], list[str] | None]) -> Caller:
    """`_session_caller` for a typed prompt, stamped first in a write of its own: a refusal undoes the command's, and
    leaves the user as much at the PC."""
    try:
        caller = _session_caller(root, env, writes=False)
    except Refusal:
        unsure = find_caller(root, env, need_records=False)
        if unsure.set_up:
            _stamp_typed(unsure, now, arguments_of)
        raise
    _stamp_typed(caller, now, arguments_of)
    _claim(caller.root)  # as _session_caller for a command that writes
    refuse_merged_tab(root, caller)
    return caller


def run_spoke(root: Path, env: Mapping[str, str], now: datetime, typed: bool = False,
              state_of: Callable[[int, int | None], State] = process_state,
              arguments_of: Callable[[int], list[str] | None] = process_arguments) -> int:
    """`spoke` (j289), run by the mod when the user prompts this session: it then holds a place at once for
    ACTIVE_MINUTES. Its own turns and state changes never do: a session idle after its Done held a place ten more
    minutes, and the hand-over that followed was refused. `typed` (j631 D7): the user typed it, so is at the PC:
    remote goes off, unless this is the coordinator (the phone types there) or a headless run: its record's kind,
    else its `-p` (a run a session starts reads `interactive`). Arguments unreadable: kept on, and stamped
    (`_typed_caller`): the coordinator decides nothing for a user who may be back."""
    caller = _typed_caller(root, env, now, arguments_of) if typed else _session_caller(root, env)
    mine, previous = _mine(caller, load_session_files(caller.root))
    payload = _payload(mine, caller.session_id)
    payload['spokenAt'] = _stamp(now)
    if typed or not sessions_remote.in_force(caller, state_of):  # remote: the phone has not seen the turns' asks
        turns = [item for item in payload['asks'] if item.get('turn')]  # j444: the prompt answers turns' questions
        payload['asks'] = [item for item in payload['asks'] if not item.get('turn')]
        _unstick_answered(payload, (item['why'] for item in turns))
    _write_own(caller, payload, previous, 'note that the user spoke')
    coordinator = project_coordinator(caller.root) if typed else None
    if coordinator is not None and coordinator_process(caller, coordinator, state_of) is True:
        # j377 G10: the user is at the coordinator window; the next board shows the lines as seen. Proven by
        # process (j260 D1): a forged CLAUDE_PID, an unreadable chain or no own record yet leaves them unseen.
        sessions_relayed.mark_typed_quietly(caller.root, _stamp(now))
        sessions_remote.mark_away_typed(caller.root)
    if typed and caller.own is not None and caller.own.kind == 'interactive' and sessions_remote.read_remote(
            caller.root).on:
        coordinator = project_coordinator(caller.root)
        arguments = arguments_of(caller.own.pid)
        if (coordinator is not None and sessions_remote.is_holder(caller, coordinator, state_of) is False
                and arguments is not None and not started_to_print(arguments)):
            if sessions_remote.switch_off_if_on(caller.root):  # read and write in one transaction (m3)
                print('Remote off: the user typed in this session.')
    return 0


def run_after_clear(root: Path, env: Mapping[str, str], text: str) -> int:
    """`after-clear`, Claude Code's SessionEnd hook on reason clear (the user, 2026-10-18): stamps the
    conversation's file with the process that goes on, so the conversation after the /clear carries it over
    (`_continued`). Registration alone stamps a file's process, and a VS Code restart resumes each conversation in a
    new one. Never a session's own command; silent; anything off (not a clear, no file, not set up, bad input)
    leaves all alone. j676 T1 C1 a: stamps only the caller's own proven conversation (`ending` == its proven id):
    a foreign `ending` would plant a /clear link to another session's id. Unproven or moved on -> no stamp."""
    try:
        payload = json.loads(text)
    except ValueError:
        return 0
    if not isinstance(payload, dict) or payload.get('reason', 'clear') != 'clear':
        return 0
    ending = payload.get('session_id')
    if not isinstance(ending, str) or not SESSION_ID.fullmatch(ending):
        return 0
    try:
        caller = _session_caller(root, env)  # records unreadable or foreign: a Refusal too
    except Refusal:
        return 0
    if ending != caller.session_id:  # T1 C1 a: never another session's file (fail closed)
        return 0
    own, file = caller.own, load_session_files(caller.root).get(ending)
    if own is None or own.proc_start is None or file is None or (
            file.pid == own.pid and file.proc_start is not None and _same_start(file.proc_start, own.proc_start)):
        return 0
    stamped = {**_payload(file, ending), 'pid': own.pid, 'procStart': str(own.proc_start)}
    _write_own(caller, stamped, None, 'stamp the cleared conversation with its process')
    return 0


def run_asked(root: Path, env: Mapping[str, str], now: datetime, question: str, answered: bool = False,
              dialog: bool = False) -> int:
    """`asked` (j54), run by the coordinator mod: a main-loop turn that ended on a question to the user, or a question
    tool's dialog (`dialog`, j152: marked, only the PC answers it), is a turn's ask (j444), in Needs you whatever turns
    follow until the user's next prompt (`spoke`) or `--answered` (that dialog answered). Files nothing when the
    session's own ask already holds the question (`_filed_since_spoken`). Never a session's own command."""
    line = _one_line(question)
    if len(line) > LINE_MAX:
        line = line[:LINE_MAX - 1] + '…'
    if not line:
        raise Refusal('asked needs the question.')
    caller = _session_caller(root, env, need_records=False)
    mine, previous = _mine(caller, load_session_files(caller.root))
    payload = _payload(mine, caller.session_id)
    if answered:
        before = len(payload['asks'])
        payload['asks'] = [item for item in payload['asks'] if not (item.get('turn') and item['why'] == line)]
        status = payload.get('status')
        if len(payload['asks']) == before and not (status and status.get('stuck') == line):
            print('Nothing to clear.')
            return 0
        _unstick_answered(payload, [line])  # a stuck line this command set before asks held its questions
        _write_own(caller, payload, previous, 'mark the question answered')
        print('Answered.')
        return 0
    address = _derived_address_in(line, {_folder(record.cwd) for record in caller.records} | {caller.folder.name})
    if address:
        raise Refusal('A question names other sessions by name, as the listing does, never by address: '
                      f'addresses change at every restart. This one mentions {address}.')
    filed = None if dialog else _filed_since_spoken(payload, mine, now, line)
    if filed is not None:
        print(f'Already on the board as a{filed["id"]} ("{_one_line(filed["why"])}"): the closing question is taken '
              'for that one and not filed again.')
        return 0
    number = _put_ask(payload, mine, line, now, turn=True, dialog=dialog, project=caller.root)
    _write_own(caller, payload, previous, 'record the question')
    print(f'Asked the user, as a{number}: {line}')
    return 0


SAME_TURN_MINUTES = 20  # an own ask this recent, since the user's last prompt, is taken as filed in the closing turn


# Said by any question whatever it is about. None that turns one round or names an option (not, on, off, in, now, a):
# in doubt it is filed, as a duplicate on the board costs less than a lost question.
QUESTION_WORDS = frozenset(
    'an and any are as at be can could did do does for had has have i is it its let may me might must my of or our '
    'shall she should so some that the their them then there these they this those to too us use used want was we were '
    'what which will with would yes you your'.split())


def _telling_words(question: str) -> set[str]:
    """The words, numbers and single letters (map A) that say what a question is about."""
    return set(re.findall(r'[^\W_]+', question.casefold())) - QUESTION_WORDS


def _same_question(filed: str, closing: str) -> bool:
    """`closing` asks nothing `filed` does not: a longer one may hold a second question, which would be lost."""
    said = _telling_words(closing)
    return _folded(filed) == _folded(closing) or bool(said) and said <= _telling_words(filed)


def _filed_since_spoken(payload: dict, mine: SessionFile | None, now: datetime, question: str) -> dict | None:
    """The newest open, unanswered ask the session filed itself (`ask --why`, no command) in this turn that is
    `question` in other words: since the user last prompted it and within SAME_TURN_MINUTES. The capture then files
    nothing (duplicate pairs on the board). A different question, or a later turn's, is filed."""
    answered = {item.id for item in mine.asks if item.answer} if mine is not None else set()
    since = max(payload.get('spokenAt') or '', _stamp(now - timedelta(minutes=SAME_TURN_MINUTES)))
    own = [item for item in payload['asks'] if not item.get('turn') and not item.get('run')
           and item['id'] not in answered and (item.get('at') or '') >= since]
    return next((item for item in reversed(own) if _same_question(item['why'], question)), None)


def _next_listing(caller: Caller, mine: SessionFile | None, lines: list[str],
                  closing_current: bool, named: int | None = None) -> sessions_next.Listing:
    """--next resolved before anything is written (R45), against the caller's open jobs, the job --job-done
    closes (its current one, or the one named) counted closed."""
    with _reading(caller.root) as conn:
        key = _own_key(conn, caller, mine, make=False) if conn is not None else None
        jobs = list(store.open_jobs(conn, key)) if key is not None else []
    closing = named if named is not None else (
        next((job['id'] for job in jobs if job['current']), None) if closing_current else None)
    try:
        return sessions_next.resolve(lines, jobs, closing, job_mentions=True)
    except sessions_next.NextRefused as error:
        raise Refusal(str(error)) from error


def _cleared_jobs(caller: Caller) -> frozenset[int]:
    """Jobs the caller's grant names (`grant S --tasks j27`): a next-list rewrite never drops one (CIDE #10)."""
    seated = project_seat(caller.root)
    grant = grant_for(seated.record, caller.session_id, caller.own) if seated is not None else None
    if grant is None:
        return frozenset()
    return grant_job_ids(grant.tasks)


def _write_next(caller: Caller, mine: SessionFile | None, listing: sessions_next.Listing,
                now: datetime) -> tuple[str, list[str]]:
    """The next list written (stage 4); what the session is told: each listed job's handle, new ones marked, the
    current job left off; then one line per job off the list, dropped or kept (CIDE #10: never silent)."""
    cleared = _cleared_jobs(caller)
    with _writing(caller.root) as conn:
        listed, new, dropped, kept = store.set_next_list(conn, _own_key(conn, caller, mine),
                                                         zip(listing.ids, listing.titles), _stamp(now), 'session',
                                                         held=cleared)
        notices = [f"Dropped j{number} ({store.job(conn, number)['title']}): not in your new --next."
                   for number in dropped]
        notices += [f'Kept j{number} (cleared): not in your new --next; drop it with job j{number} drop.'
                    for number in kept if number in cleared]
        notices += _kept_lines(conn, [number for number in kept if number not in cleared])
        notices += sessions_repeat.flag_churn(conn, new, dropped, _stamp(now), _own_key(conn, caller, mine))
    said = ['Next: ' + (', '.join(f'j{n}' + (' (new)' if n in new else '') for n in listed) or 'nothing') + '.']
    said += [f'j{number} is your current job: left off.' for number in listing.left_off]
    said += list(listing.said)
    return ' '.join(said), notices


def _close_handed(caller: Caller, number: int, handed: sqlite3.Row | None, now: datetime) -> None:
    """`backlog done --handed-to`: the job closed with its note before the record write, which then finds it
    closed. One transaction (_in_scope): a failed record write rolls the close back too."""
    if handed is not None:
        with _writing(caller.root) as conn:
            sessions_handed.close_done(conn, number, handed, _stamp(now))


def _build_said(handed: sqlite3.Row | None) -> str:
    return sessions_handed.BUILD_SAID.format(target=handed['id']) if handed is not None else ''


def _refuse_unbuilt(found: sqlite3.Row | None) -> None:
    """A job at spec or plan is not done: its plan has not run. j108: one closed on writing its plan left the board
    showing nothing while the plan waited for its grant."""
    if found is not None and found['stage'] in UNBUILT:
        number = found['id']
        raise Refusal(f"j{number} is at {found['stage']}: designed, not built, so not done. Leave it open; the board "
                      f"shows it waiting. Given up: `job j{number} drop`. Built after all: `job j{number} --stage "
                      f"build`, then done. Design delivered, build in another job: add --handed-to j<M>.")


def _job_done_handle(job_done: bool | str) -> int | None:
    """--job-done's job: None for the current one, else the j<id> it names (CIDE #19)."""
    if isinstance(job_done, bool):
        return None
    match = JOB_HANDLE.fullmatch(job_done.strip())
    if match is None:
        raise Refusal(f'--job-done takes a job, j<id>, or nothing for your current job; not {_one_line(job_done)}.')
    return int(match.group(1))


def _close_current(caller: Caller, mine: SessionFile | None, now: datetime,
                   named: int | None = None, handed_to: str | None = None) -> tuple[str, int | None]:
    """The current job closed done (`status --job-done`, J11), or the one named; what that said, and the id closed
    (None: none). A named job
    already closed is said, never another closed in its place (CIDE #19: `backlog done B` made A current, and a
    bare --job-done meant for B closed A), and the line's other fields are saved. Refused while a command waits on the
    user (CIDE #17): the task stays current until their step is done, so the step stays on the board. A question
    does not hold it (j441): a decision handed to the user stays in Needs you after the job."""
    commands = [item for item in mine.asks if item.run] if mine is not None else []
    if commands:
        first = commands[0]
        raise Refusal(f'a{first.id} waits on the user ({_cut(first.run)}): the task stays current until they say it '
                      f'is done. Then sessions.py ask --done {first.id}, then --job-done.')
    with _writing(caller.root) as conn:
        key = _own_key(conn, caller, mine)
        found = store.current_job(conn, key) if named is None else store.job(conn, named)
        if named is not None and (found is None or found['owner'] != key):
            raise Refusal(f'j{named} is not a job of yours (sessions.py jobs lists them): nothing closed.')
        handed = sessions_handed.check_handed_to(conn, handed_to, found['id'] if found is not None else 0)
        if found is None:  # a bad --handed-to is refused whatever the close then does
            return 'No current job to close.', None
        if found['closed_at'] is not None:
            current = store.current_job(conn, found['owner'])
            on = f"your current job is j{current['id']}" if current is not None else 'you have no current job'
            return f"j{named} was already closed ({found['closed_how']}): {found['title']}; {on}: nothing closed.", None
        if handed is None:
            _refuse_unbuilt(found)
            store.close_job(conn, found['id'], 'done', _stamp(now), 'session')
        else:
            sessions_handed.close_done(conn, found['id'], handed, _stamp(now))
        unfolded = sessions_fold.unfold_said(conn, found['id'], 'status --job-done', _stamp(now), key)
        after = store.current_job(conn, key)
        unfolded += sessions_fold.pickup(conn, after['id']) if after is not None else []  # the set-aside job back
    return (f"Closed j{found['id']}: {found['title']}." + (f" Current: j{after['id']}." if after is not None else '')
            + _build_said(handed) + ''.join(f' {line}' for line in unfolded),
            found['id'])


def _name_untitled(caller: Caller, mine: SessionFile | None, doing: str, stamp: str) -> None:
    """An untitled current job (a workflow skill run with no arguments) takes the session's --doing line (J32)."""
    with _writing(caller.root) as conn:
        found = store.current_job(conn, _own_key(conn, caller, mine))
        if found is not None and sessions_jobs.UNTITLED.fullmatch(found['title']):
            key = sessions_next.folded(doing)
            if any(job['next_rank'] is not None and sessions_next.folded(job['title']) == key
                   for job in store.open_jobs(conn, found['owner'])):
                return  # R53: that title is a listed job's; this job waits for another --doing
            sessions_owner.retitle(conn, found['id'], doing, stamp, 'session')


def _queued_handle(text: str) -> int:
    """A queued job's id, named j<id>; q<id> is refused (review B-F2)."""
    raw = text.strip()
    match = JOB_HANDLE.fullmatch(raw)
    if match is None:
        raise Refusal(f'{raw} is not a queued job: name it j<id> (see queue SESSION).')
    return int(match.group(1))


def _ids_of(session_id: str, directory: Directory,
            files: Mapping[str, SessionFile]) -> tuple[list[str], tuple[int, ...]]:
    """Every id a session has gone by, and the queue ids it finished: what finds its queued work."""
    file = directory.files.get(session_id) or files.get(session_id)
    if file is None:
        return [session_id], ()
    return [session_id, file.session_id, *file.former_ids], file.queue_done

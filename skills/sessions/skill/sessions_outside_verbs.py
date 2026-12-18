"""sessions_outside's working verbs (status, inbox, go, done, send): each needs the name join gave; facts from the project
database only (D9). Split from sessions_outside.py (file size); run_verb dispatches here. Part of sessions.py, one module
per area."""
from __future__ import annotations
import contextlib
import dataclasses
import re
import sqlite3
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from pathlib import Path
import sessions_directory
import sessions_fold
import sessions_go
import sessions_handover
import sessions_outside_rows as outside_rows
import sessions_sender_verbs as sender_verbs
import sessions_store as store
from sessions_base import AG_PREFIX, AGREEMENT, config_root, LINE_MAX, NOT_SET_UP, process_state, Refusal, \
    _stamp, State, STUCK_ON_WORDS, TEXT_MAX, _unstuck
from sessions_coordination import Coordinator, Grant, grant_for, _pause_text, project_coordinator
from sessions_day import past_share
from sessions_external import (BLANK, file_sent, frame_outbox, _holds_private, NAME_FULL, NO_COORDINATOR, _one_line,
                               OPEN_PER_DB, OPEN_PER_NAME, PRIVATE, PROJECT_FULL, _shown_outside, TOO_LONG,
                               UNREGISTERED, valid_name)
from sessions_files import (_claim, _input_text, load_session_files, _payload, project_root, _reading, SessionFile,
                            Start, _writing)
from sessions_mode import SHARE_SPENT
from sessions_park import Park, park_of
from sessions_store import Connection, sanitize, title_of
from sessions_when import when_text
from sessions_outside import (BARE_PREFIX, BLANK_LINE, CLOSED, Harness, NOTE_FILED, NO_NEWS, OutsideCaller, STATUS_NEEDS, STATUS_SAVED, WAITS, _own_payload, command_prefix)  # noqa: F401


# -- the working verbs: each needs the name join gave; facts from the project database only (D9) ---------------------

JOB_HANDLE = re.compile(r'j?([1-9][0-9]{0,8})')


@dataclasses.dataclass(frozen=True)
class _Pacing:
    """What go's rules read once per command for this row, besides each job's own facts."""
    project: Path
    coordinator: Coordinator | None
    file: SessionFile | None
    grant: Grant | None
    share_spent: int | None
    park: Park | None

    @property
    def starts(self) -> tuple[Start, ...]:
        return tuple(self.file.starts) if self.file is not None else ()


def _pacing(caller: OutsideCaller, now: datetime) -> _Pacing:
    coordinator = project_coordinator(caller.project)
    file = load_session_files(caller.project).get(caller.row_id)
    grant = grant_for(coordinator, caller.row_id, None) if coordinator is not None else None  # no record: by id only
    return _Pacing(caller.project, coordinator, file, grant,
                   past_share(caller.project, now) if grant is not None else None,
                   park_of(coordinator, caller.row_id, file, now))


def _facts(conn: Connection, pacing: _Pacing, number: int, key: int | None) -> sessions_go.GoFacts:
    """go_facts with record facts at their defaults: no waiting sender, the coordinator taken as running."""
    def name_of(conversation: str) -> str:
        owner = store.key_of(conn, conversation)
        return owner_name(conn, pacing.project, owner) if owner is not None else conversation[:8]

    pi = pacing.file is not None and outside_rows.harness_of(pacing.file.session_id) == outside_rows.PI
    return sessions_go.go_facts(conn, pacing.coordinator, pacing.starts, pacing.grant, number, key,
                                pacing.share_spent, pacing.park, name_of, pi=pi)


def owner_name(conn: Connection, project: Path, owner_id: int) -> str:
    """A sessions row's name as the outside session may see it (R32, _shown_outside): its id's first 8 characters
    when blank or holding a private name. The database only: no directory."""
    with store.classified(conn.path):
        found = conn.execute('SELECT name, conversation_id FROM sessions WHERE id = ?', (owner_id,)).fetchone()
    if found is None:
        return f'#{owner_id}'
    return _shown_outside(project, _one_line(found['name'] or ''), found['conversation_id'])


def _joined(caller: OutsideCaller, harness: Harness) -> str:
    if caller.name is None:
        raise Refusal(harness.texts.not_joined)
    return caller.name


def _prefix(harness: Harness) -> str:
    return command_prefix(harness.prefix_file) or BARE_PREFIX


def _job_number(given: str, harness: Harness) -> int:
    found = JOB_HANDLE.fullmatch(given.strip())
    if found is None:
        raise Refusal(harness.texts.bad_job.format(given=_one_line(given) or 'Nothing'))
    return int(found.group(1))


def _own_job(conn: Connection, key: int | None, number: int, name: str, harness: Harness) -> sqlite3.Row:
    """Job `number`, open and this row's; else not_yours."""
    found = store.job(conn, number) if key is not None else None
    if found is None or found['closed_at'] is not None or found['owner'] != key:
        raise Refusal(harness.texts.not_yours.format(id=number, name=name))
    return found


def run_status(caller: OutsideCaller, now: datetime, doing: str | None, stuck: str | None, on: str | None,
               harness: Harness) -> int:
    """`status`: this session's status line, each text cleaned to one line of at most LINE_MAX. --doing alone clears
    the stuck line; --stuck alone keeps doing; --on (only with --stuck; default user): user, blocked, or one session
    the database names."""
    _joined(caller, harness)
    if doing is None and stuck is None:
        raise Refusal(STATUS_NEEDS)
    if on is not None and stuck is None:
        raise Refusal(harness.texts.on_needs_stuck)
    doing_line = _status_line('--doing', doing) if doing is not None else None
    stuck_line = _status_line('--stuck', stuck) if stuck is not None else None
    stamp = _stamp(now)
    with _writing(caller.project) as conn:
        # Read whole in this write transaction: the own payload goes back whole with only its status changed, so
        # nothing another writer set is lost; _stuck_on reads the other rows
        payloads = store.read_sessions(conn)
        own = _own_payload(payloads, caller.row_id) or _payload(None, caller.row_id)
        status = own.get('status') or {'doing': '', 'next': [], 'stuck': '', 'at': ''}
        if stuck_line is None:
            status = _unstuck(status)
        else:
            status = {**{key: value for key, value in status.items() if key != 'stuckJob'}, 'stuck': stuck_line,
                      'stuckOn': _stuck_on(payloads, caller.row_id, on, harness)}
        if doing_line is not None:
            status = {**status, 'doing': doing_line}
        store.write_session(conn, {**own, 'status': {**status, 'at': stamp}, 'updatedAt': stamp}, stamp)
    print(STATUS_SAVED)
    return 0


def _status_line(label: str, text: str) -> str:
    line = _one_line(text)[:LINE_MAX].rstrip()
    if not line:
        raise Refusal(BLANK_LINE.format(label=label))
    return line


def _stuck_on(payloads: list[dict], own: str, on: str | None, harness: Harness) -> str:
    """--on as the status keeps it: user or blocked, else the one other row of that name's conversation id."""
    word = (on or 'user').strip()
    if word.casefold() in STUCK_ON_WORDS:
        return word.casefold()
    found = [payload['sessionId'] for payload in payloads if payload['sessionId'] != own
             and isinstance(payload.get('name'), str) and payload['name'].casefold() == word.casefold()]
    if len(found) != 1:
        raise Refusal(harness.texts.unknown_on.format(on=_one_line(word) or 'Nothing'))
    return found[0]


def run_inbox(caller: OutsideCaller, now: datetime, peek: bool, harness: Harness) -> int:
    """`inbox`: replies sent to this session's name (read once; --peek leaves them unread), then its open jobs, each
    with go's answer on it (cleared: its go line) and its title and text framed under its sender (else the
    coordinator)."""
    name = _joined(caller, harness)
    prefix, pacing = _prefix(harness), _pacing(caller, now)
    lines: list[str] = []
    with (_reading(caller.project) if peek else _writing(caller.project)) as conn:
        if conn is None:
            raise Refusal(harness.texts.not_joined)
        messages = store.unread_outbox(conn, name)
        lines += [frame_outbox(message['from_name'], message['text']) for message in messages]
        key = store.key_of(conn, caller.row_id)
        boss = store.key_of(conn, pacing.coordinator.holder) if pacing.coordinator is not None else None
        for job in store.open_jobs(conn, key) if key is not None else []:
            line = job['title'] or f"j{job['id']}"
            decision = sessions_go.go_decision(_facts(conn, pacing, job['id'], key), line, now)
            sender = job['origin_from'] if job['origin_from'] is not None else boss
            lines += [f"j{job['id']}: {_job_state(decision, job['id'], prefix, harness)}",
                      frame_outbox(owner_name(conn, pacing.project, sender) if sender is not None
                                   else 'the coordinator', line + (f"\n{job['text']}" if job['text'] else ''))]
        if not peek:  # last: a refusal above marks nothing read
            store.mark_read(conn, [message['id'] for message in messages], _stamp(now))
    print('\n'.join(lines) if lines else NO_NEWS.format(name=name))
    return 0


def _job_state(decision: sessions_go.GoDecision, number: int, prefix: str, harness: Harness) -> str:
    if decision.kind == 'started':
        return 'started today: carry on'
    if decision.code == 0:
        return f'cleared: {prefix} {harness.verb} go --entry j{number}'
    return harness.texts.not_now.format(prefix=prefix, id=number) if decision.kind in ('dropped', 'held') else WAITS


def run_go(caller: OutsideCaller, now: datetime, entry: str, harness: Harness,
           env: Mapping[str, str] | None = None) -> int:
    """A Go makes the job current. Pi records its id alongside the title. A STOP spends no grant."""
    name, number, prefix = _joined(caller, harness), _job_number(entry, harness), _prefix(harness)
    stop, recheck = None, None
    if harness.paid_spend is not None:
        # A Pi billing check may wait on a subprocess. Validate first, then claim and recheck after it.
        with _reading(caller.project) as conn:
            if conn is None:
                raise Refusal(harness.texts.not_joined)
            _own_job(conn, store.key_of(conn, caller.row_id), number, name, harness)
        stop, recheck = harness.paid_spend(caller, now, env)
        _claim(caller.project)
    pacing = _pacing(caller, now)
    with _reading(caller.project) as conn:
        if conn is None or (harness.paid_spend is not None and (pacing.file is None or pacing.file.name != name)):
            raise Refusal(harness.texts.not_joined)
        key = store.key_of(conn, caller.row_id)
        line = _own_job(conn, key, number, name, harness)['title'] or f'j{number}'
        facts = dataclasses.replace(_facts(conn, pacing, number, key), paid_spend=stop)
    decision = sessions_go.go_decision(facts, line, now)
    if decision.code != 0:
        print(_stop_text(decision, facts, prefix, harness, now))
        return decision.code
    stamp = _stamp(now)
    day = facts.coordinator.day if facts.coordinator is not None else None
    picked: list[str] = []  # pickup (ledger M-T9-4): as a Claude row's go, a job made current lists its folds
    with contextlib.ExitStack() as locks, _writing(caller.project) as conn:
        own = _own_payload(store.read_sessions(conn), caller.row_id) or _payload(None, caller.row_id)
        status = own.get('status') or {'doing': '', 'next': [], 'stuck': '', 'at': ''}
        if recheck is not None and decision.kind != 'started' and (reason := recheck(locks)):
            print(reason)
            return sessions_go.STOP
        if decision.kind == 'cleared' and facts.grant is not None and day is not None:
            start = {'day': day.id, 'task': line, 'at': stamp, 'by': 'grant', 'grant': facts.grant.granted,
                     **({'piJob': number} if harness.key == outside_rows.PI else {})}
            starts = sessions_go.retained_starts(own.get('starts') or [], start)
            store.write_session(conn, {**own, 'starts': starts, 'status': {**_unstuck(status), 'doing': line,
                                                                          'at': stamp}, 'updatedAt': stamp}, stamp)
        elif status.get('stuck'):  # resumed: no longer stuck
            store.write_session(conn, {**own, 'status': {**_unstuck(status), 'at': stamp}, 'updatedAt': stamp}, stamp)
        found = store.job(conn, number)
        if found is not None and found['closed_at'] is None and found['owner'] == key:
            store.make_current(conn, number, stamp)
            picked = sessions_fold.pickup(conn, number)
    print(_go_text(decision, _one_line(line), prefix, harness))
    for each in picked:
        print(each)
    if harness.own_tree:
        import sessions_pi_tree as pi_tree  # call time: it sits above this part
        role = name[len(harness.name_prefix):]
        tree = pi_tree.tree_of(caller.project, role)
        rebase = pi_tree.rebase_line(caller.project, role, tree) if tree is not None else None
        if rebase is not None:
            print(rebase)
    return 0


def _go_text(decision: sessions_go.GoDecision, line: str, prefix: str, harness: Harness) -> str:
    if decision.kind == 'cleared':
        template = prefix.replace('{', '{{').replace('}', '}}')  # cleared_text formats its next line
        return 'Go: ' + sessions_go.cleared_text(decision, f'{template} {harness.verb} go --entry j{{}}')
    if decision.kind == 'started':
        return f'Go (already started: {line}).'
    return sessions_go.PLAIN.get(decision.kind, 'Go.')


def _stop_text(decision: sessions_go.GoDecision, facts: sessions_go.GoFacts, prefix: str, harness: Harness,
               now: datetime) -> str:
    """A STOP in this harness's words: its own command lines, no Claude verb."""
    kind, number, later, verb = decision.kind, facts.number, harness.texts.later, harness.verb
    day = facts.coordinator.day if facts.coordinator is not None else None
    if kind == 'dropped':
        return (f'STOP: j{number} is in p{facts.project}, dropped. Ask the user what becomes of it ({prefix} {verb} '
                'status --stuck T --on user); start nothing on it.')
    if kind == 'held':
        targets = ', '.join('unavailable job' if after is None else f'j{after} ({_one_line(owner)}, {stage})'
                            for after, owner, stage in facts.holds)
        return f'STOP: j{number} comes after {targets}, still open. Start another job; only the user can say otherwise.'
    if kind == 'parked' and facts.park is not None:
        park = facts.park
        return (f'Not cleared: parked since {when_text(_stamp(park.since), now)} ({_one_line(park.reason)}), by {park.by}. '
                f'{later}')
    if kind == 'paused' and day is not None:
        return f'{_pause_text(day, now)}: start nothing new. {later}'
    if kind == 'share_spent':
        return SHARE_SPENT.format(share=facts.share_spent)
    if kind == 'paid_spend' and facts.paid_spend is not None:
        return facts.paid_spend
    if kind == 'other_job' and decision.named:
        handles = ', '.join(f'j{job}' for job in decision.named)
        return (f'Not cleared: your grant is for {handles}, not j{number}: {prefix} {verb} go --entry '
                f'j{decision.named[0]}.')
    if kind == 'used_up_current' and facts.current is not None:
        started, title = facts.current
        return (f'Batch used up. j{started} ({_one_line(title)}), your current job, started today and is still open: '
                f'carry on with it ({prefix} {verb} go --entry j{started} spends nothing). Else {later[0].lower()}'
                f'{later[1:]}')
    if kind == 'used_up':
        return f'Batch used up: the coordinator sees it on the board. {later}'
    if kind == 'day_not_open':
        return f'Not cleared: no day is open. {later}'
    return harness.texts.not_cleared  # no_grant (coordinator_gone is a record-only rule: never here)


def run_done(caller: OutsideCaller, now: datetime, job: str, note_file: str | None, harness: Harness) -> int:
    """`done j<id> [--note-file F]`: close this session's own job once started (a start under its title or handle).
    The note, checked before any write (cleaned, not blank, at most TEXT_MAX, no private name, the outside caps),
    goes to the job's sender (else the coordinator) as outside work, uncleared. Clearance left: the next cleared
    job's go line."""
    name = _joined(caller, harness)
    number, prefix, pacing = _job_number(job, harness), _prefix(harness), _pacing(caller, now)
    note = _note_text(caller.project, note_file) if note_file is not None else None
    stamp = _stamp(now)
    role, tip, target = name[len(harness.name_prefix):], None, None
    if harness.own_tree:  # git is read before the transaction (spec D7)
        import sessions_pi_tree as pi_tree  # call time: it sits above this part
        tip = pi_tree.branch_tip(caller.project, role)
        target = pi_tree.target_of(caller.project) if tip is None else None
    with _writing(caller.project) as conn:
        key = store.key_of(conn, caller.row_id)
        found = _own_job(conn, key, number, name, harness)
        title = (found['title'] or '').strip()
        if not found['current'] and found['set_aside'] is None and not sessions_go.outside_started(
                conn, found['owner'], pacing.starts, number, title, harness.key == outside_rows.PI):
            raise Refusal(harness.texts.not_started.format(id=number, prefix=prefix))  # go sets a job current or aside
        lines = [CLOSED.format(id=number, title=_one_line(title) or f'j{number}')]
        if note is not None:
            owner = _note_owner(conn, pacing.coordinator, name, found['origin_from'])
            shown = owner_name(conn, caller.project, owner)
            note_title = sender_verbs.judge_named(store.conversation_of(conn, owner), now, note)  # j325 N3, I3
            filed = store.file_external(conn, owner, name, note_title, note, stamp)
            lines.append(NOTE_FILED.format(id=filed, owner=shown))
        _clear_doing(conn, caller.row_id, title or f'j{number}', stamp)  # B3b-N2: go's doing line, a handle when blank
        if harness.own_tree:
            lines.append(_tip_line(conn, number, role, tip, target, stamp))
        store.close_job(conn, number, 'done', stamp, 'session')
        lines += sessions_fold.unfold_said(conn, number, 'outside done', stamp, key)  # spec S: no job done
        ended = sessions_handover.end_waits_on(conn, caller.row_id, name, number, stamp)
        if ended:
            names = ', '.join(owner_name(conn, caller.project, waiter) for waiter in ended)
            lines.append(sessions_handover.WAITS_ENDED.format(names=names))
        following = _next_cleared(conn, pacing, key, now) if key is not None else None
    if following is not None:
        lines.append(harness.texts.next_cleared.format(left=following[0], prefix=prefix, id=following[1]))
    print('\n'.join(lines))
    return 0


def _tip_line(conn: Connection, number: int, role: str, tip: str | None, target: str | None, stamp: str) -> str:
    """Pi done: the branch tip (the sha the coordinator lands) as the job's `committed` fact unless it is already the
    job's last one; nothing beyond the target -> say so (spec D7 G9)."""
    import sessions_pi_tree as pi_tree  # call time: it sits above this part
    if tip is None:
        return pi_tree.TIP_NONE.format(role=role, target=target or 'the target branch')
    last = store.job_facts(conn, [number]).get(number, {}).get('committed', {}).get('last')
    if tip == last:
        return pi_tree.TIP_KNOWN.format(role=role, short=tip[:12], id=number)
    store.add_job_fact(conn, number, 'committed', tip, stamp)
    return pi_tree.TIP_RECORDED.format(role=role, short=tip[:12], id=number)


def _clear_doing(conn: Connection, row: str, title: str, stamp: str) -> None:
    """The doing line cleared when it names the job closing (before the close; the payload read back whole)."""
    own = _own_payload(store.read_sessions(conn), row)
    status = own.get('status') if own is not None else None
    if own is None or not status or not title or (status.get('doing') or '').strip().casefold() != title.casefold():
        return
    store.write_session(conn, {**own, 'status': {**status, 'doing': '', 'at': stamp}, 'updatedAt': stamp}, stamp)


def _note_text(project: Path, note_file: str) -> str:
    note = sanitize(_input_text(note_file, 'note'))
    sender_verbs.store_ready()  # j325 Q7: the store view before done's write transaction
    if not note.strip():
        raise Refusal(BLANK)
    if len(note) > TEXT_MAX:
        raise Refusal(TOO_LONG.format(length=len(note), most=TEXT_MAX))
    if _holds_private(project, note):
        raise Refusal(PRIVATE)
    return note


def _note_owner(conn: Connection, coordinator: Coordinator | None, name: str, sender: int | None) -> int:
    """Who the note is filed for: the job's sender, else the coordinator; refused (before any write) past send's
    caps, or once the name is off the outside list."""
    if name not in store.externals(conn):
        raise Refusal(UNREGISTERED.format(name=name))
    if store.open_external_count(conn, name) >= OPEN_PER_NAME:
        raise Refusal(NAME_FULL.format(name=name, most=OPEN_PER_NAME))
    if store.open_external_count(conn, None) >= OPEN_PER_DB:
        raise Refusal(PROJECT_FULL.format(most=OPEN_PER_DB))
    if sender is not None:
        return sender
    if coordinator is None:
        raise Refusal(NO_COORDINATOR)
    return store.party(conn, coordinator.holder, None)


def _next_cleared(conn: Connection, pacing: _Pacing, key: int, now: datetime) -> tuple[int, int] | None:
    """After a done: the clearance left and the first job go would clear now, this row's and open, in the grant's
    order (else the row's open jobs'); None when none."""
    named = sessions_go._granted_jobs(pacing.grant) if pacing.grant is not None else []
    jobs = [store.job(conn, number) for number in named] if named else list(store.open_jobs(conn, key))
    for found in jobs:
        if found is None or found['closed_at'] is not None or found['owner'] != key:
            continue
        decision = sessions_go.go_decision(_facts(conn, pacing, found['id'], key), found['title'] or f"j{found['id']}",
                                           now)
        if decision.kind == 'cleared':
            return decision.left, found['id']
    return None


def run_send(caller: OutsideCaller, env: Mapping[str, str], now: datetime, to: str, text_file: str, harness: Harness,
             state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`send --to <target> --text-file F` (Pi spec D3 [I7]): j58's send under this row's name (file_sent): a job for a
    running or parked Claude session or a bound outside row, uncleared until the coordinator clears it, under the
    caps; the coordinator refused. Claude's records read from the env's config folder, the project the caller's."""
    name = _joined(caller, harness)
    outside_env = {key: value for key, value in env.items() if key != 'CLAUDE_PID'}  # no record of its own
    found = sessions_directory.find_caller(config_root(outside_env), outside_env)
    claude = dataclasses.replace(found, folder=caller.project, root=caller.project)
    coordinator = project_coordinator(caller.project)
    if coordinator is None:
        raise Refusal(NO_COORDINATOR)
    return file_sent(config_root(outside_env), outside_env, now, claude, coordinator, name, to, None, text_file,
                     state_of)


MOVED = frozenset(['JOB_HANDLE', '_Pacing', '_clear_doing', '_facts', '_go_text', '_job_number', '_job_state', '_joined', '_next_cleared', '_note_owner', '_note_text', '_own_job', '_pacing', '_prefix', '_status_line', '_stop_text', '_stuck_on', '_tip_line', 'owner_name', 'run_done', 'run_go', 'run_inbox', 'run_send', 'run_status'])  # sessions_outside.__getattr__ resolves these

"""merge --undo, its second half: which jobs, notes, questions, project leads and role places of a merged chat go back,
which stay with the target and by which command they still move; then both halves put back in order, and the proof.
decide() reads only. put_back() runs in the caller's write transaction and commits nothing: any failure it returns
means roll back. Part of sessions.py, one module per area."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import role_note_text as note_text
import sessions_merge_back as back
import sessions_notes_store as notes_store
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from sessions_merge_between import _MERGE_LEAD, find_unknown, Unknown
from sessions_merge_fold import _queue_done
from sessions_merge_words import BY_ROLE, noted_as, REOPEN, Words
from sessions_tagged import MERGE_BACK

Key = int | tuple[int, int]  # a job's, note's or project's number; a question: (source row, its number in the copy)

ROLE_WORK, GIVEN, FOLDED, WITH_JOB, NOT_TOLD_APART, OWN = (
    'role work', 'given since', 'folded', 'with its job', 'alike', "the target's own")
IS_ROLE_WORK = "it is {role}'s work, which stays with the role"
WAS_GIVEN = 'it was moved since the merge: {note}'
IS_FOLDED = 'it is folded together with {others}, which would not go along'
HANGS_ON = 'it belongs to j{number}, which does not go back'
LEAD_GIVEN = 'the lead was given since the merge: {change}'
MOVED_WITH_ROLE = "it was moved with {role}'s work since the merge"
OWN_NOTE = "{holder}'s own from before the merge, on j{number}, which goes back to {chat}"
ALIKE = 'questions of the same text cannot be told apart: {numbers}'
ANSWER_STAYS = 'its question stays'
RUN_IT_THERE = "j{number}, which goes back, is {target}'s current job: run it in {target}"
LEAD_BACK = 'lead back from {target} (merge {number} undone)'
HOLDS_IT, KEPT_FOR_IT = 'it holds the role', 'the role is kept for it'
JOINED_SINCE, UNKNOWN_THEN = 'it joined or claimed since the merge', 'whether it was a member before is not on record'

LOST = '{kind} {number}: no longer in the database'
NOT_SHARED_OUT = '{kind} {number}: in {count} of the four groups'
WRONG_CHAT = '{kind} {number}: with row {row}, planned for row {planned}'
UNPLANNED = '{kind} {number}: there now with row {row}, in no plan'
NOTE_UNSAID = 'note {number}: with row {row} on j{job}, which goes back, and in no list'
NAMED_APART = 'job {number}: queue name {name}, planned {planned}'
NOTE_APART = 'note {number}: with row {row}, its job j{job} with row {owner}'
FOLD_APART = 'j{old} is folded under j{new}, a job of another chat'
STILL_MERGED = 'merge {number} still holds the chat {short_id}'
PLACE_NOT_BACK = "role {role}: the place of row {row} is not back"

_OWNERS = {'job': 'SELECT id, owner FROM jobs', 'note': 'SELECT id, owner FROM notes',
           'project': 'SELECT id, lead FROM projects'}
_MEMBERS = ('from_member', 'to_member', 'collected_by')

State = dict[str, dict[Any, Any]]  # per kind: each row's key -> the chat it names


@dataclass(frozen=True)
class Stay:
    kind: str  # ROLE_WORK ... OWN
    reason: str
    way_out: str  # the commands that still move it


@dataclass(frozen=True)
class Group:
    """Each number the copy has of one kind, in one of four places."""
    back: Mapping[Key, int] = field(default_factory=dict)  # -> the source row it goes to
    stays: Mapping[Key, Stay] = field(default_factory=dict)
    elsewhere: Mapping[Key, str] = field(default_factory=dict)  # -> who has it now
    gone: tuple[Key, ...] = ()


@dataclass(frozen=True)
class ClosedSince:
    how: str
    said: str  # its last history note
    way_out: str | None  # None: such a job is never opened again


@dataclass(frozen=True)
class MadeJob:
    """The job a note that goes back was made into since, when it is not that note's chat's."""
    job: int
    holder: str


@dataclass(frozen=True)
class Place:
    """One role place put back as the copy has it, left ones too."""
    member: roles.Member  # a source's, its process left out
    target: str | None  # what becomes of the target's place: ENDS, KEPT; None: it had none, or left already
    reason: str = ''


ENDS, KEPT = 'ends', 'kept'


@dataclass(frozen=True)
class Decided:
    jobs: Group
    notes: Group
    questions: Group
    leads: Group
    question_numbers: Mapping[tuple[int, int], int]  # a question that goes back -> its number now, which it keeps
    held_answers: Mapping[back.Key, str]  # relayed_answers rows whose question stays
    later_notes: Mapping[int, int]  # not in the copy, on a job that goes back -> the source row
    later_stays: Mapping[int, Stay]  # such a note that a role's work took along since: it stays
    own_notes: Mapping[int, Stay]  # the target's own in the copy, on a job that goes back
    made_jobs: Mapping[int, MadeJob]  # by note
    role_jobs: Mapping[str, tuple[int, ...]]  # a role the target took since -> its jobs that go back
    closed_since: Mapping[int, ClosedSince]  # jobs that go back closed, open at the merge
    places: tuple[Place, ...]
    queue_names: Mapping[int, str | None]  # open jobs that stay under the merge's new name -> their name again
    current: int | None  # the target's current job when it goes back
    run_it_there: str | None  # the refusal then, for another chat's command while the target runs
    stuck_job: int | None  # the target's stuck line hangs on this job, which goes back
    unknown: Unknown


@dataclass(frozen=True)
class PutBack:
    failures: tuple[str, ...]  # any: roll back
    rows: back.RowsBack
    turned: back.TurnedBack
    records: back.RecordsBack
    left: tuple[back.Left, ...]  # this half's: question log rows and places that stay as they are


# -- what goes back --------------------------------------------------------------------------------------------------

def decide(conn: store.Connection, before: back.Before, target: int, taken: Collection[str] = (),
           called: str | None = None) -> Decided:
    """What put_back will do and leave, from the copy and the live rows. A row goes back only when the copy names a
    source, the live store `target`, and nothing shows it was moved since; what hangs on a job follows its job.
    `taken`: as put_row_back's, for the names in the ways out. `called`: the target's title."""
    words = Words(conn, before, target, taken)
    with store.classified(conn.path):
        live = {row['id']: row for row in conn.execute(
            'SELECT id, owner, title, origin, closed_at, closed_how, current, project FROM jobs')}
        jobs = _jobs(conn, before, target, words, live)
        notes, later, later_stays = _notes(conn, before, target, words, live, jobs)
        questions, numbers, held = _questions(conn, before, target, words, live, jobs)
        leads = _leads(conn, before, target, words, live, jobs)
        current = next((number for number in jobs.back if isinstance(number, int) and live[number]['current']), None)
        unknown = find_unknown(conn, before, target, {*later, *later_stays})
        stuck = conn.execute("SELECT stuck_job FROM statuses WHERE session = ? AND stuck != ''", (target,)).fetchone()
        return Decided(
            jobs, notes, questions, leads, numbers, held, later, later_stays,
            _own_notes(conn, before, target, words, jobs, unknown.rows.get(('notes', 'owner'), ())),
            _made_jobs(conn, before, words, live, jobs, dict((*notes.back.items(), *later.items()))),
            _role_jobs(conn, before, target, live, jobs),
            _closed_since(conn, before, live, jobs), _places(conn, before, target),
            _queue_names(conn, before, target, jobs, called), current,
            None if current is None else RUN_IT_THERE.format(number=current, target=words.holder),
            stuck['stuck_job'] if stuck is not None and stuck['stuck_job'] in jobs.back else None,
            unknown)


def _held_then(before: back.Before, rows: Collection[int]) -> dict[int, list[str]]:
    """Each of `rows` that held a building role at the merge -> its roles."""
    found: dict[int, list[str]] = {}
    for role, seat in before.seats.items():
        row = next((row for row in rows if seat.holder == str(row)), None)
        if row is not None and work.is_building(role):
            found.setdefault(row, []).append(role)
    return found


def _fold_pairs(conn: store.Connection) -> list[tuple[int, int]]:
    """Every open job folded under an open one: (old, new)."""
    holding = conn.execute("SELECT DISTINCT link.other AS id FROM job_links AS link JOIN jobs ON jobs.id = link.other "
                           "WHERE link.kind = 'folds' AND jobs.closed_at IS NULL ORDER BY link.other").fetchall()
    return [(old, new['id']) for new in holding for old in notes_store.folded_under(conn, new['id'])]


def _together(pairs: Iterable[tuple[int, int]]) -> dict[int, frozenset[int]]:
    """Each folded job -> every job its folds reach, over any number of steps."""
    found: dict[int, frozenset[int]] = {}
    for pair in pairs:
        joined = frozenset(pair).union(*(found.get(number, frozenset()) for number in pair))
        found.update(dict.fromkeys(joined, joined))
    return found


def _handles(jobs: Iterable[int]) -> str:
    return ', '.join(f'j{number}' for number in sorted(jobs))


def _jobs(conn: store.Connection, before: back.Before, target: int, words: Words, live: Mapping[int, sqlite3.Row]
          ) -> Group:
    """A role's work is open work: a job closed before the merge stays whose it was through a change of the role's chat,
    so it goes back unless opened again since."""
    given, held = back.moved_since(conn, before), _held_then(before, before.rows)
    goes: dict[Key, int] = {}
    stays: dict[Key, Stay] = {}
    elsewhere: dict[Key, str] = {}
    for number, was in before.jobs.items():
        now = live.get(number)
        if now is None:
            continue
        if now['owner'] != target:
            elsewhere[number] = work.name_of(conn, now['owner'])
        elif was.owner in held and number not in before.own_jobs.get(was.owner, ()) and (
                was.closed_at is None or now['closed_at'] is None):
            now_held = [role for role in held[was.owner] if role in work.building_seats(conn, target)]
            role = (now_held or held[was.owner])[0]
            stays[number] = Stay(ROLE_WORK, IS_ROLE_WORK.format(role=role), words.job(now, was.owner, role))
        elif number in given:
            stays[number] = Stay(GIVEN, WAS_GIVEN.format(note=note_text.one_line(given[number])),
                                 words.job(now, was.owner))
        else:
            goes[number] = was.owner
    pairs, free = _fold_pairs(conn), dict(goes)
    for number, joined in _together(pairs).items():
        # closing one side closes the other: never under two chats
        if number in free and len({free.get(each) for each in joined}) > 1:
            source = goes.pop(number)
            stays[number] = Stay(FOLDED, IS_FOLDED.format(others=_handles(joined - {number})),
                                 words.job(live[number], source, folds=[pair for pair in pairs if number in pair]))
    return Group(goes, stays, elsewhere, tuple(number for number in before.jobs if number not in live))


def _with_job(job: int, live: Mapping[int, sqlite3.Row], source: int, words: Words) -> Stay:
    return Stay(WITH_JOB, HANGS_ON.format(number=job), words.job(live[job], source) if job in live else '')


def _role_moves(conn: store.Connection, before: back.Before) -> dict[int, str]:
    """Notes a role's work took along since the merge -> the role: their own rows do not show it. A copy without a
    role log: every line there is was written since."""
    return {number: row['role'] for row in conn.execute(
        'SELECT role, detail FROM role_log WHERE action = ? AND rowid > ?', (work.WORK_MOVED, before.role_log_end))
        for number in json.loads(row['detail']).get('notes') or ()}


def _notes(conn: store.Connection, before: back.Before, target: int, words: Words, live: Mapping[int, sqlite3.Row],
           jobs: Group) -> tuple[Group, dict[int, int], dict[int, Stay]]:
    rows = {row['id']: row for row in conn.execute('SELECT id, owner, job FROM notes')}
    with_role = _role_moves(conn, before)

    def moved(number: int, source: int) -> Stay:
        role = with_role[number]
        return Stay(ROLE_WORK, MOVED_WITH_ROLE.format(role=role),
                    BY_ROLE.format(holder=words.holder, role=role, chat=words.chat(source)))

    goes: dict[Key, int] = {}
    stays: dict[Key, Stay] = {}
    elsewhere: dict[Key, str] = {}
    for number, was in before.notes.items():
        now = rows.get(number)
        if now is None:
            continue
        job = now['job']
        if now['owner'] != target:
            elsewhere[number] = work.name_of(conn, now['owner'])
        elif number in with_role:
            stays[number] = moved(number, was.owner)
        elif job in jobs.back:
            goes[number] = was.owner  # not the job's: a role's release moves a closed job's unread note alone
        elif job is not None and (job in before.jobs or job != was.job):
            stays[number] = _with_job(job, live, was.owner, words)
        else:
            goes[number] = was.owner
    later = {number: jobs.back[now['job']] for number, now in rows.items()
             if number not in before.holders[('notes', 'owner')] and now['owner'] == target and now['job'] in jobs.back}
    return (Group(goes, stays, elsewhere, tuple(number for number in before.notes if number not in rows)),
            {number: source for number, source in later.items() if number not in with_role},
            {number: moved(number, source) for number, source in later.items() if number in with_role})


def _own_notes(conn: store.Connection, before: back.Before, target: int, words: Words, jobs: Group,
               unknown: Collection[int]) -> dict[int, Stay]:
    """By the rule they stay, and leave a note of one chat on a job of another: said, never silent."""
    then, own = before.holders[('notes', 'owner')], {row for row in (before.target, target) if row is not None}
    found = {}
    for row in conn.execute('SELECT id, job, promoted FROM notes WHERE owner = ? ORDER BY id', (target,)):
        number, job = row['id'], row['job']
        if job in jobs.back and then.get(number) in own and number not in unknown:
            found[number] = Stay(OWN, OWN_NOTE.format(holder=words.holder, number=job, chat=words.shown(jobs.back[job])),
                                 words.note(number) if row['promoted'] is None else '')
    return found


def _made_jobs(conn: store.Connection, before: back.Before, words: Words, live: Mapping[int, sqlite3.Row],
               jobs: Group, returned: Mapping[Key, int]) -> dict[int, MadeJob]:
    found, owners = {}, before.holders[('jobs', 'owner')]
    for row in conn.execute('SELECT id, promoted FROM notes WHERE promoted IS NOT NULL ORDER BY id'):
        note, made = row['id'], row['promoted']
        # another chat's in the copy already: the undo changes nothing there
        if note in returned and made in live and owners.get(made, returned[note]) == returned[note]:
            holder = jobs.back.get(made, live[made]['owner'])
            if holder != returned[note]:
                found[note] = MadeJob(made, words.chat(holder) if holder in before.rows else words.name(holder))
    return found


def _questions(conn: store.Connection, before: back.Before, target: int, words: Words,
               live: Mapping[int, sqlite3.Row], jobs: Group
               ) -> tuple[Group, dict[tuple[int, int], int], dict[back.Key, str]]:
    """Found by their text: an adoption and a later merge give them other numbers. A number of its own tells one of
    several apart: none is ever used again. Such a row is no other question's, unless two of the copy claim it: then
    neither has it. The target's own in the copy is no candidate."""
    asks: dict[back.Question, list[sqlite3.Row]] = {}
    for row in conn.execute('SELECT session, id, at, run, why, COALESCE(blocks, job) AS job FROM asks ORDER BY id'):
        text = row['at'], row['run'], row['why']
        if row['session'] != target or (row['id'], text) not in before.target_asks:
            asks.setdefault(text, []).append(row)
    exact: dict[Key, sqlite3.Row] = {}
    for was in before.questions:
        expected = before.ask_maps.get(was.owner, {}).get(was.number, was.number)
        exact.update({(was.owner, was.number): row for row in asks.get(was.text, [])
                      if row['session'] == target and row['id'] == expected})
    claims = Counter(row['id'] for row in exact.values())
    exact = {key: row for key, row in exact.items() if claims[row['id']] == 1}
    matched = {(row['session'], row['id']) for row in exact.values()}
    alike = Counter(was.text for was in before.questions if (was.owner, was.number) not in exact)
    goes: dict[Key, int] = {}
    stays: dict[Key, Stay] = {}
    elsewhere: dict[Key, str] = {}
    gone: list[Key] = []
    numbers: dict[tuple[int, int], int] = {}
    kept: set[int] = set()  # live numbers of the questions that stay
    for was in before.questions:
        key = (was.owner, was.number)
        found = [exact[key]] if key in exact else [
            row for row in asks.get(was.text, []) if (row['session'], row['id']) not in matched]
        here = [row for row in found if row['session'] == target]
        if not here:
            if found and was.text not in before.twins:
                elsewhere[key] = work.name_of(conn, found[0]['session'])
            else:
                gone.append(key)
            continue
        if key not in exact and (len(here) > 1 or alike[was.text] > 1 or was.text in before.twins):
            said = ALIKE.format(numbers=', '.join(f"a{row['id']}" for row in here))
            stays[key] = Stay(NOT_TOLD_APART, said, words.question(here[0]['id'], was.owner, was.text not in before.twins))
            kept.update(row['id'] for row in here)
            continue
        now = here[0]
        job, then = now['job'], was.blocks if was.blocks is not None else was.job
        if job is not None and job not in jobs.back and (job in before.jobs or job != then):
            stays[key] = Stay(WITH_JOB, HANGS_ON.format(number=job), words.question(now['id'], was.owner))
            kept.add(now['id'])
        else:
            goes[key], numbers[key] = was.owner, now['id']
    answers = before.references[('relayed_answers', 'session')]
    held: dict[back.Key, str] = {(row['id'],): ANSWER_STAYS for row in conn.execute(
        'SELECT id, ask_id FROM relayed_answers WHERE session = ?', (target,))
        if (row['id'],) in answers and row['ask_id'] in kept}
    return Group(goes, stays, elsewhere, tuple(gone)), numbers, held


def _leads(conn: store.Connection, before: back.Before, target: int, words: Words, live: Mapping[int, sqlite3.Row],
           jobs: Group) -> Group:
    projects = {row['id']: row for row in conn.execute('SELECT id, lead, closed_at FROM projects')}
    undone = {before.at, *(record.at for record in store.merge_records(conn) if not record.sources)}
    goes: dict[Key, int] = {}
    stays: dict[Key, Stay] = {}
    elsewhere: dict[Key, str] = {}
    for number, was in before.leads.items():
        now = projects.get(number)
        if now is None:
            continue
        if now['lead'] != target:
            elsewhere[number] = work.name_of(conn, now['lead']) if now['lead'] is not None else 'nobody'
            continue
        given = [row['change'] for row in conn.execute(
            "SELECT rowid AS number, at, change FROM project_history WHERE project = ? AND (change LIKE 'lead % -> %' "
            "OR change LIKE 'lead moved from %') ORDER BY rowid", (number,)) if row['number'] not in was.history
            and not (_MERGE_LEAD.fullmatch(row['change']) and row['at'] in undone)]
        tied = [job for job in jobs.stays if isinstance(job, int) and live[job]['project'] == number]
        if given:
            reason = LEAD_GIVEN.format(change=note_text.one_line(given[-1]))
            stays[number] = Stay(GIVEN, reason, words.lead(number, was.lead))
        elif tied and now['closed_at'] is None:
            stays[number] = Stay(WITH_JOB, HANGS_ON.format(number=tied[0]), words.lead(number, was.lead))
        else:
            goes[number] = was.lead
    return Group(goes, stays, elsewhere, tuple(number for number in before.leads if number not in projects))


def _parties(before: back.Before) -> frozenset[int]:
    return before.rows | (frozenset() if before.target is None else {before.target})


def _queue_names(conn: store.Connection, before: back.Before, target: int, jobs: Group, called: str | None
                 ) -> dict[int, str | None]:
    """The merge renamed them all; undone, its name is nobody's or a merged chat's."""
    mine = conn.execute('SELECT name, conversation_id FROM sessions WHERE id = ?', (target,)).fetchone()
    held = [called, mine['name'], *(record.new_name for record in back.open_records(conn)
                                    if record.target == target and record.id != before.merge)]
    if before.new_name.strip().casefold() in {name.strip().casefold() for name in held if name}:
        return {}  # it is really called so
    now = called or mine['name'] or mine['conversation_id'][:8]
    found = {row['id']: before.queue_names.get(row['id'], now) for row in conn.execute(
        'SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL AND owner_name = ? ORDER BY id',
        (target, before.new_name)) if row['id'] not in jobs.back}
    return {number: name for number, name in found.items() if name != before.new_name}


def _role_jobs(conn: store.Connection, before: back.Before, target: int, live: Mapping[int, sqlite3.Row],
               jobs: Group) -> dict[str, tuple[int, ...]]:
    then = {role for held in _held_then(before, _parties(before)).values() for role in held}
    own = work.own_jobs(conn, target)
    counted = tuple(number for number in jobs.back if isinstance(number, int) and live[number]['closed_at'] is None
                    and number not in own)
    return {role: counted for role in work.building_seats(conn, target) if role not in then and counted}


def _closed_since(conn: store.Connection, before: back.Before, live: Mapping[int, sqlite3.Row], jobs: Group
                  ) -> dict[int, ClosedSince]:
    found = {}
    for number in jobs.back:
        assert isinstance(number, int)
        now = live[number]
        if before.jobs[number].closed_at is None and now['closed_at'] is not None:
            last = conn.execute('SELECT note FROM job_history WHERE job = ? ORDER BY rowid DESC LIMIT 1',
                                (number,)).fetchone()
            never = now['origin'] == 'external' and now['closed_how'] == 'dropped'
            found[number] = ClosedSince(now['closed_how'], last['note'] if last is not None else '',
                                        None if never else REOPEN.format(number=number))
    return found


def _places(conn: store.Connection, before: back.Before, target: int) -> tuple[Place, ...]:
    """Every place the copy has of a source. The target's place in that role ends when the merge alone gave it one:
    waiting for a role it never joined, it would get no new work."""
    then = {member.role: member for member in before.members if member.member_id == str(before.target)}
    places = []
    for member in before.members:
        if member.member_id not in {str(row) for row in before.rows}:
            continue
        mine, seat = roles.member(conn, member.role, str(target)), roles.binding(conn, member.role)
        had = then.get(member.role)
        came = None if had is not None and had.left_at is None else conn.execute(
            "SELECT 1 FROM role_log WHERE role = ? AND member_id = ? AND rowid > ? AND action IN ('join', 'claim', "
            "'takeover')", (member.role, str(target), before.role_log_end)).fetchone()
        effect: str | None = ENDS
        reason = ''
        if mine is None or mine.left_at is not None or (had is not None and had.left_at is None):
            effect = None
        elif before.target is None:
            effect, reason = KEPT, UNKNOWN_THEN
        elif seat is not None and str(target) in (seat.holder, seat.reserved_for):
            effect, reason = KEPT, HOLDS_IT if seat.holder == str(target) else KEPT_FOR_IT
        elif came is not None:
            effect, reason = KEPT, JOINED_SINCE
        places.append(Place(member, effect, reason))
    return tuple(places)


# -- putting it back -------------------------------------------------------------------------------------------------

def put_back(conn: store.Connection, before: back.Before, decided: Decided, record: store.MergeRecord, target: int,
             stamp: str, by: str, snapshot: str, taken: Collection[str] = ()) -> PutBack:
    """Both halves, in the caller's write transaction. `decided`: made in this same transaction. `by`, `snapshot`,
    `taken`: as put_records_back and put_row_back take them. UndoRefused: refusals(); any line in `failures`: the
    proof failed. After either the caller rolls back."""
    with store.classified(conn.path):
        then, names = _state(conn), _names(conn)
    rows = back.put_row_back(conn, before, record, target, stamp, taken)
    turned = back.turn_back(conn, before, target, {('relayed_answers', 'session'): decided.held_answers})
    with store.classified(conn.path):
        _put_jobs_back(conn, before, decided, target, stamp, rows.names)
        for job, name in decided.queue_names.items():
            conn.execute('UPDATE jobs SET owner_name = ? WHERE id = ? AND owner = ?', (name, job, target))
        _put_leads_back(conn, before, decided, target, stamp)
        for number, source in (*decided.notes.back.items(), *decided.later_notes.items()):
            conn.execute('UPDATE notes SET owner = ? WHERE id = ? AND owner = ?', (source, number, target))
        left = _put_questions_back(conn, before, decided, target)
        _put_places_back(conn, before, decided, target, stamp)
        _put_own_jobs_back(conn, before, decided, target)
    records = back.put_records_back(conn, before, record, target, stamp, by, snapshot)
    with store.classified(conn.path):
        failures = _proof(conn, before, decided, _planned(then, before, decided, turned, target), target)
        planned = {**names, **decided.queue_names}
        failures += [NAMED_APART.format(number=number, name=name, planned=planned.get(number))
                     for number, name in _names(conn).items() if number not in decided.jobs.back and name != planned.get(number)]
    return PutBack(tuple(failures), rows, turned, records, tuple(left))


def _put_jobs_back(conn: store.Connection, before: back.Before, decided: Decided, target: int, stamp: str,
                   names: Mapping[int, str | None]) -> None:
    """Open jobs keep their order in the next list, from 0; none is current, and nothing takes the current one's place.
    A closed job gets no history row: its last one says what it closed with, and a reopen reads that."""
    if decided.current is not None:
        store._set_current_aside(conn, target, stamp)
    came_from = noted_as(conn, before, target)
    ranks: Counter[int] = Counter()
    rows = [row for row in conn.execute(
        'SELECT id, stage, next_rank, closed_at, owner_name FROM jobs WHERE owner = ? '
        'ORDER BY next_rank IS NULL, next_rank, id', (target,)).fetchall() if row['id'] in decided.jobs.back]
    for row in rows:
        source, was = decided.jobs.back[row['id']], before.jobs[row['id']]
        rank = ranks[source] if row['next_rank'] is not None else None
        ranks[source] += rank is not None
        queue_name = row['owner_name']
        if queue_name is not None and was.closed_at is None:  # the merge renamed the open ones
            chat = next(each for each in before.sources if each.row == source)
            queue_name = (was.owner_name or names[source]) if names[source] else chat.conversation_id[:8]
        conn.execute('UPDATE jobs SET owner = ?, next_rank = ?, owner_name = ? WHERE id = ?',
                     (source, rank, queue_name, row['id']))
        if row['closed_at'] is None:
            store.add_history(conn, row['id'], row['stage'], stamp, 'command',
                              MERGE_BACK.format(target=came_from, number=before.merge))
    # a job listed as finished closes again at the target's next write
    done = _queue_done(conn.execute('SELECT queue_done FROM sessions WHERE id = ?', (target,)).fetchone()['queue_done'])
    if set(done) & set(decided.jobs.back):
        conn.execute('UPDATE sessions SET queue_done = ? WHERE id = ?',
                     (json.dumps([number for number in done if number not in decided.jobs.back]), target))


def _put_leads_back(conn: store.Connection, before: back.Before, decided: Decided, target: int, stamp: str) -> None:
    change = LEAD_BACK.format(target=noted_as(conn, before, target), number=before.merge)
    for project, source in decided.leads.back.items():
        assert isinstance(project, int)
        store.change_project(conn, project, stamp, 'command', change, lead=source)


def _put_questions_back(conn: store.Connection, before: back.Before, decided: Decided, target: int) -> list[back.Left]:
    """Under their numbers now, with an answer not read yet, the answers relayed since and their line in the log."""
    for (source, _), number in decided.question_numbers.items():
        why = conn.execute('SELECT why FROM asks WHERE session = ? AND id = ?', (target, number)).fetchone()['why']
        for table in ('asks', 'ask_answers'):
            conn.execute(f'UPDATE {table} SET session = ? WHERE session = ? AND id = ?', (source, target, number))
        conn.execute('UPDATE relayed_answers SET session = ? WHERE session = ? AND ask_id = ? AND question = ? AND '
                     'at >= ?', (source, target, number, why, before.at))
        conn.execute('UPDATE sessions SET ask_last = MAX(ask_last, ?) WHERE id = ?', (number, source))
    left = []
    for was in before.asked:
        key = (was.owner, was.number)
        if key in decided.questions.stays:
            continue
        number = decided.question_numbers.get(key) or before.ask_maps.get(was.owner, {}).get(was.number, was.number)
        # an adoption leaves the log under the row the target had then
        places = (target, *(() if before.target is None or store.conversation_of(conn, before.target) is not None
                            else (before.target,)))
        is_back = any(conn.execute('UPDATE OR IGNORE ask_log SET session = ? WHERE session = ? AND id = ? AND at = ? '
                                   'AND run = ? AND why = ?', (was.owner, place, number, *was.text)).rowcount
                      for place in places)
        if not is_back and conn.execute('SELECT 1 FROM ask_log WHERE session = ? AND at = ? AND run = ? AND why = ?',
                                        (was.owner, *was.text)).fetchone() is None:
            left.append(back.Left('ask_log', 'session', key, was.owner, back.GONE))
    return left


def _put_places_back(conn: store.Connection, before: back.Before, decided: Decided, target: int, stamp: str) -> None:
    """The seat, whom it is kept for, its fence and revision: never written."""
    then = {member.role: member for member in before.members if member.member_id == str(before.target)}
    for place in decided.places:
        member, role = place.member, place.member.role
        roles.add_member(conn, roles.Member(role, member.member_id, member.session_row, member.harness, None, None,
                                            member.label, member.joined_at, member.joined_how, None, member.chat_member))
        if member.left_at is not None:
            roles.set_left(conn, role, member.member_id, member.left_at)
        seat, had = roles.binding(conn, role), then.get(role)
        revision = seat.revision if seat is not None else 0
        roles.log(conn, stamp, role, revision, member.member_id, 'merge undone',
                  {'merge': before.merge, 'from': str(target), 'to': member.member_id})
        # the merge kept the row that joined first: a source's join and label stand in the target's
        if had is not None and had.joined_at != member.joined_at:
            conn.execute('UPDATE role_members SET joined_at = ?, joined_how = ?, label = CASE label WHEN ? THEN ? ELSE '
                         'label END WHERE role = ? AND member_id = ? AND joined_at = ?',
                         (had.joined_at, had.joined_how, member.label, had.label, role, str(target), member.joined_at))
        mine = roles.member(conn, role, str(target))
        if place.target == ENDS and mine is not None and mine.left_at is None:  # two sources of one role: once
            roles.set_left(conn, role, str(target), had.left_at if had is not None and had.left_at else stamp)
            roles.log(conn, stamp, role, revision, str(target), 'leave',
                      {'by': 'merge undone', 'from': str(target), 'to': member.member_id})


def _put_own_jobs_back(conn: store.Connection, before: back.Before, decided: Decided, target: int) -> None:
    """A source's list as in the copy, with what the merge itself put on it to keep it out of another party's role."""
    own = work.own_jobs(conn, target)
    if own.intersection(decided.jobs.back):
        work.set_own_jobs(conn, target, {number for number in own if number not in decided.jobs.back})
    held = _held_then(before, _parties(before))
    for source in before.rows:
        listed = set(before.own_jobs.get(source, ()))
        if held and source not in held:
            listed |= {number for number, was in before.jobs.items() if was.owner == source and was.closed_at is None}
        listed -= set(before.jobs).difference(decided.jobs.back)
        if listed:
            work.set_own_jobs(conn, source, listed)


# -- the proof -------------------------------------------------------------------------------------------------------

def _state(conn: store.Connection) -> State:
    """Whose each row is, of every kind the undo moves by its plan."""
    found: State = {kind: {row[0]: row[1] for row in conn.execute(query)} for kind, query in _OWNERS.items()}
    found['question'] = {(row[0], row[1]): row[0] for row in conn.execute('SELECT session, id FROM asks')}
    for column in _MEMBERS:
        found[f'message {column}'] = {row[0]: row[1] for row in conn.execute(f'SELECT id, {column} FROM messages')}
    return found


def _names(conn: store.Connection) -> dict[int, str | None]:
    return {row['id']: row['owner_name'] for row in conn.execute('SELECT id, owner_name FROM jobs')}


def _planned(then: State, before: back.Before, decided: Decided, turned: back.TurnedBack, target: int) -> State:
    """The state before the undo with what was decided put on it: every other row stays whose it was."""
    planned = {kind: dict(rows) for kind, rows in then.items()}
    for kind, group in (('job', decided.jobs), ('note', decided.notes), ('project', decided.leads)):
        planned[kind].update({**dict.fromkeys(group.stays, target), **group.back})
    planned['note'].update({**dict.fromkeys(decided.own_notes, target), **decided.later_notes})
    for (source, _), number in decided.question_numbers.items():
        planned['question'].pop((target, number), None)
        planned['question'][(source, number)] = source
    stays = {(left.table, left.column, left.key) for left in turned.left}
    for column in _MEMBERS:
        planned[f'message {column}'].update({
            key[0]: str(was.source) for key, was in before.references.get(('messages', column), {}).items()
            if ('messages', column, key) not in stays})
    return planned


def _proof(conn: store.Connection, before: back.Before, decided: Decided, planned: State, target: int
           ) -> list[str]:
    after = _state(conn)
    lines = [line for kind, rows in planned.items() for line in _differences(kind, rows, after[kind])]
    lines += _shared_out('job', decided.jobs, before.jobs) + _shared_out('note', decided.notes, before.notes)
    lines += _shared_out('project', decided.leads, before.leads)
    lines += _shared_out('question', decided.questions, [(was.owner, was.number) for was in before.questions])
    lines += [LOST.format(kind=kind, number=number) for kind, group in (('job', decided.jobs), ('note', decided.notes))
              for number in group.gone]
    owners, note_owners = after['job'], before.holders[('notes', 'owner')]
    with_role = {number for stays in (decided.notes.stays, decided.later_stays) for number, stay in stays.items()
                 if stay.kind == ROLE_WORK}
    own = {row for row in (before.target, target) if row is not None}
    said = {*decided.own_notes, *decided.unknown.rows.get(('notes', 'owner'), ())}
    for note in conn.execute('SELECT id, owner, job FROM notes WHERE job IS NOT NULL ORDER BY id'):
        job = before.jobs.get(note['job'])
        if note['job'] in decided.jobs.back and note['owner'] == target and note_owners.get(note['id']) in own and (
                note['id'] not in said):
            lines.append(NOTE_UNSAID.format(number=note['id'], row=target, job=note['job']))
        if job is None or note['id'] in with_role or note_owners.get(note['id'], job.owner) != job.owner:
            continue  # apart from its job by a role's work since, or in the copy already
        if (job.id in decided.jobs.back and note['owner'] == target) or (
                job.id in decided.jobs.stays and note['owner'] in before.rows):
            lines.append(NOTE_APART.format(number=note['id'], row=note['owner'], job=job.id, owner=owners.get(job.id)))
    lines += [FOLD_APART.format(old=old, new=new) for old, new in _fold_pairs(conn)
              if owners[old] != owners[new] and before.rows & {owners[old], owners[new]}]
    ids = {sid for source in before.sources for sid in (source.conversation_id, *source.former_ids)}
    lines += [STILL_MERGED.format(number=record.id, short_id=sid[:8]) for record in back.open_records(conn)
              for source in record.sources for sid in source['ids'] if sid in ids]
    return lines + [PLACE_NOT_BACK.format(role=place.member.role, row=place.member.member_id)
                    for place in decided.places if (now := roles.member(conn, place.member.role, place.member.member_id))
                    is None or now.left_at != place.member.left_at]


def _differences(kind: str, planned: Mapping[Key, object], now: Mapping[Key, object]) -> list[str]:
    return [LOST.format(kind=kind, number=key) if key not in now else
            UNPLANNED.format(kind=kind, number=key, row=now[key]) if key not in planned else
            WRONG_CHAT.format(kind=kind, number=key, row=now[key], planned=planned[key])
            for key in dict.fromkeys((*planned, *now))
            if key not in now or key not in planned or now[key] != planned[key]]


def _shared_out(kind: str, group: Group, then: Iterable[Key]) -> list[str]:
    """Each number of the copy in one group alone, and no other number."""
    known, places = set(then), Counter([*group.back, *group.stays, *group.elsewhere, *group.gone])
    return [NOT_SHARED_OUT.format(kind=kind, number=number, count=places[number])
            for number in {*known, *places} if places[number] != 1 or number not in known]

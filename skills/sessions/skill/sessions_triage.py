"""Each session triages its own list (j478 spec T): `triage` lists it (tagged and flagged first), `triage close` closes
exactly the ids its session names, `triage done` stamps; the Triage first line for go, grant, jobs and backlog. Code
stamps and puts triage first when due; it never wakes, sends, queues, picks or closes on its own (owner rules Q5, Q6).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path

import sessions_fold  # beside this script: folded jobs listed under their job, closed with it (j478 S)
import sessions_handover  # beside this script: done's unbuilt check; a module import (handover imports this one)
import sessions_notes_store as notes_store  # beside this script: possible-repeat flags for --hints (j478 P2.4)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_tagged  # beside this script: tag and flag readers (j478 B, F1)
from sessions_base import (_age, JOB_HANDLE, _line, process_state, Refusal, _stamp, State, TRIAGE_DUE_DAYS,
                           TRIAGE_NOTE)
from sessions_coordination import Coordinator, CoordinatorRecord
from sessions_seat import project_seat
from sessions_directory import build_directory, Caller, Directory, _session_caller
from sessions_files import load_session_files, _reading, _writing
from sessions_sender_verbs import sender_line
from sessions_setup import _git
from sessions_stale import JOB_SUBJECT, STALE_GIT_SECONDS
from sessions_workload import _ids_of, session_work, triage_due, triage_stamp

TRIAGE_FIRST = ('Triage first: read your list (sessions.py triage), close what is done or not needed (sessions.py '
                'triage close ...), then sessions.py triage done. Then run go again.')
TEXT_LINES = 3  # spec T: a job's block shows this many lines of its text, enough to judge it
CLOSE_HINT = 'Close: sessions.py triage close j<N>,j<M> --why "<line>" [--done]. Then: sessions.py triage done.'


# -- due: put first, never woken ---------------------------------------------------------------------------------------

def _due_last(project: Path, directory: Directory, coordinator: CoordinatorRecord, holder: str | None, session_id: str,
              now: datetime) -> str | None:
    """The session's last triage date ('never' when none) when its triage is due; None when not. The coordinator
    itself (`holder`) never triages here (the board shows it no line, go answers it first). Reads only."""
    ids = _ids_of(directory, session_id)
    if holder in ids or any(row.coordinator for row in directory.running if row.session_id == session_id):
        return None
    work = session_work(project, directory, coordinator, now).get(session_id)
    if work is None or not triage_due(coordinator, ids, work, now):
        return None
    stamp = triage_stamp(coordinator.data, ids)
    return stamp[0] if stamp is not None else 'never'


def caller_due(root: Path, env: Mapping[str, str], now: datetime, caller: Caller,
               state_of: Callable[[int, int | None], State] = process_state) -> bool:
    """The caller's own triage is due (go, jobs, backlog). No coordinator: never. Reads only."""
    seated = project_seat(caller.root)
    if seated is None or not caller.session_id:
        return False
    directory = build_directory(root, env, now, state_of, caller=caller)
    session_id = directory.aliases.get(caller.session_id, caller.session_id)
    return _due_last(caller.root, directory, seated.record, seated.session_id, session_id, now) is not None


def print_first(root: Path, env: Mapping[str, str], now: datetime, caller: Caller,
                state_of: Callable[[int, int | None], State] = process_state) -> None:
    """`jobs` and `backlog` (a session looking for its next task): TRIAGE_FIRST at the top while due."""
    if caller_due(root, env, now, caller, state_of):
        print(TRIAGE_FIRST)


def grant_line(project: Path, directory: Directory, coordinator: CoordinatorRecord, session_id: str, name: str,
               now: datetime) -> None:
    """`grant` to a session whose triage is due: its first task, for the coordinator to pass on in the handover it
    sends anyway (no queue entry, no message of its own)."""
    holder = coordinator.holder if isinstance(coordinator, Coordinator) else None
    last = _due_last(project, directory, coordinator, holder, session_id, now)
    if last is not None:
        print(f"{name}'s first task: triage its own list (last {last}).")


# -- triage: the session's own list ------------------------------------------------------------------------------------

def own_keys(conn: store.Connection, directory: Directory, session_id: str) -> list[int]:
    """The session's rows under every id it has had, its own first (as session_work reads them): what triage lists
    and closes, and `job jN reopen` takes back."""
    keys: list[int] = []
    for conversation in [session_id, *sorted(_ids_of(directory, session_id) - {session_id})]:
        key = store.key_of(conn, conversation)
        if key is not None and key not in keys:
            keys.append(key)
    return keys


def _changed(conn: store.Connection, numbers: Sequence[int]) -> dict[int, str]:
    """Each job's newest history row's stamp: its last change."""
    if not numbers:
        return {}
    marks = ', '.join('?' * len(numbers))
    with store.classified(conn.path):
        return {row['job']: row['at'] for row in conn.execute(
            f'SELECT job, at FROM job_history WHERE job IN ({marks}) ORDER BY rowid', list(numbers))}


def _text_lines(text: str | None) -> list[str]:
    return [' '.join(line.split()) for line in (text or '').splitlines() if line.strip()][:TEXT_LINES]


def _text_shown(row) -> list[str]:
    """A job's first text lines; an outside job's under EXTERNAL_HEADER, each behind BODY_PREFIX (j58, task 12
    review I1: a forged `work landed:` line stays the sender's)."""
    if row['origin'] == 'external' and sender_line(row['title']):
        return []  # j325: the heading already shows the sender line, even after release
    lines = _text_lines(row['text'])
    if row['origin'] != 'external' or not lines:
        return lines
    from sessions_external import frame_external  # lazy: it imports sessions_day, which imports this module
    return frame_external(row['origin_name'] or '', '\n'.join(lines)).split('\n')


def landed(repo: Path, numbers: Iterable[int], now: datetime) -> dict[int, str]:
    """--hints' `work landed` evidence: each job's newest commit (any branch) whose subject ends `(jN)`, as `jobs
    --stale` finds them (sessions_stale: JOB_SUBJECT, STALE_GIT_SECONDS), in one git call. None found, no git, or
    git past its time: no evidence."""
    wanted = set(numbers)
    said = _git(repo, 'log', '--all', '--format=%ct%x09%h%x09%s', '-E', '--grep=\\(j[0-9]+\\)$',
                timeout=STALE_GIT_SECONDS) if wanted else None
    found: dict[int, str] = {}
    for line in (said or '').splitlines():
        stamp, _, rest = line.partition('\t')
        short, _, subject = rest.partition('\t')
        named = JOB_SUBJECT.search(subject)
        number = int(named.group(1)) if named is not None else None
        if number in wanted and number not in found and stamp.isdigit():
            moment = datetime.fromtimestamp(int(stamp)).astimezone()
            found[number] = f'commit {short} "{subject}", {_age(_stamp(moment), now)} ago'
    return found


def run_triage_list(root: Path, env: Mapping[str, str], now: datetime, hints: bool,
                    state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`triage [--hints]`: the caller's tagged (`untouched <D> days`, B) and flagged (`flagged: <why>`, F1) jobs
    first, then every open job of its in `jobs` order, one block each: its line, its text's first TEXT_LINES lines,
    the jobs folded under it. Picks and ranks nothing. --hints adds, per job, only `work landed: <evidence>` and
    `possible repeat of j<M>`. Outside work's text framed (j58), so no line of it passes for one of these. Reads
    only."""
    caller = _session_caller(root, env, writes=False)
    seated = project_seat(caller.root)
    coordinator = seated.record if seated is not None else None
    directory = build_directory(root, env, now, state_of, caller=caller)
    session_id = directory.aliases.get(caller.session_id, caller.session_id)
    work = session_work(caller.root, directory, coordinator, now).get(session_id)
    stamp = triage_stamp(coordinator.data, _ids_of(directory, session_id)) if coordinator is not None else None
    with _reading(caller.root) as conn:
        if conn is None:
            print('No open jobs: nothing to triage.')
            return 0
        rows = [row for key in own_keys(conn, directory, session_id) for row in store.open_jobs(conn, key)]
        numbers = [row['id'] for row in rows]
        untouched = sessions_tagged.last_activity(conn, work.tagged if work is not None else ())
        flagged = sessions_tagged.flags(conn, numbers, stamp[1] if stamp is not None else None)
        folds = sessions_fold.open_folds(conn)
        changed = _changed(conn, numbers)
        folded = {number: sessions_fold.folded_lines(conn, number) for number in numbers}
        repeats = notes_store.repeat_pairs(conn) if hints else {}
    if not rows:
        print('No open jobs: nothing to triage.')
        return 0
    evidence = landed(caller.root, numbers, now) if hints else {}
    titles = {row['id']: ' '.join((row['title'] or '').split()) for row in rows}
    lines = []
    first = [number for number in numbers if number in untouched or number in flagged]
    if first:
        lines.append('To triage first:')
        for number in first:
            said = ([f'untouched {(now - untouched[number]).days} days'] if number in untouched else []) + (
                [f'flagged: {flagged[number]}'] if number in flagged else [])
            lines.append(f'j{number} {titles[number]}: {"; ".join(said)}')
    lines.append('Your open jobs:')
    for row in rows:
        number = row['id']
        if folds.get(number) in titles:
            continue  # listed under the job it folds under
        lines.append(f"j{number} {titles[number]} [{row['stage']}] -- "
                     f"{_age(changed.get(number, row['created_at']), now)} since last change")
        lines += [f'  {line}' for line in _text_shown(row) + folded[number]]
        lines += [f'  work landed: {evidence[number]}'] if number in evidence else []
        lines += [f'  possible repeat of j{other}' for other in repeats.get(number, [])]
    lines.append(CLOSE_HINT)
    print('\n'.join(lines))
    return 0


# -- triage close: exactly the ids named -------------------------------------------------------------------------------

def _named(words: Sequence[str]) -> list[int]:
    """`j1,j5 j9` (or `j1, j5`) -> [1, 5, 9], each once, in order; anything else refused, as is no id at all."""
    found: list[int] = []
    for part in filter(None, (part.strip() for part in ','.join(words).split(','))):
        match = JOB_HANDLE.fullmatch(part)
        if match is None:
            raise Refusal(f'triage close names your jobs, j<N>,j<M>: {part} is not one. Nothing closed.')
        if int(match.group(1)) not in found:
            found.append(int(match.group(1)))
    if not found:
        raise Refusal('triage close names your jobs, j<N>,j<M>: none named. Nothing closed.')
    return found


def run_triage_close(root: Path, env: Mapping[str, str], now: datetime, words: Sequence[str], why: str | None,
                     done: bool, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`triage close j1,j5 --why "<line>" [--done]`: closes exactly those jobs (dropped, or done), each an open job
    of the caller's; one history row each, `triage: <why>`. Every check runs before the first write (a Refusal keeps
    the writes made before it): another session's id, or a closed or unknown one, refuses the call, nothing closed;
    so does outside work without --done (a dropped one never reopens, j58 R27). Jobs folded under a closed job are
    said first, then closed with it (j478 S). Every job closed here reopens: `job jN reopen`."""
    if not words:
        raise Refusal('triage close names your jobs: sessions.py triage close j<N>,j<M> --why "<line>" [--done].')
    named = _named(words)
    if why is None or not why.strip():
        raise Refusal('triage close needs --why "<line>": the reason stays in each job\'s history. Nothing closed.')
    note = TRIAGE_NOTE.format(why=_line('--why', why))
    how = 'done' if done else 'dropped'
    caller = _session_caller(root, env, writes=True)
    directory = build_directory(root, env, now, state_of, caller=caller)
    session_id = directory.aliases.get(caller.session_id, caller.session_id)
    stamp = _stamp(now)
    with _writing(caller.root) as conn:
        keys = own_keys(conn, directory, session_id)
        found = {}
        for number in named:
            job = store.job(conn, number)
            if job is None or job['closed_at'] is not None or job['owner'] not in keys:
                raise Refusal(f'j{number} is not an open job of yours (sessions.py triage lists them): nothing closed.')
            if job['origin'] == 'external' and not done:  # j58 R27: a dropped outside job never reopens
                raise Refusal(f'j{number} is outside work: a drop never reopens, so the coordinator drops it '
                              f'(sessions.py external drop j{number}); --done if its work landed. Nothing closed.')
            if done:
                sessions_handover._refuse_unbuilt(job)
            found[number] = job
        current = {job['id'] for key in keys if (job := store.current_job(conn, key)) is not None}
        folds = sessions_fold.open_folds(conn)
        said = {number: sessions_fold.folded_lines(conn, number) for number in named}  # before any close
        closed: dict[int, list[str]] = {}
        for number in sorted(named, key=lambda number: folds.get(number) not in found):  # a named folded job first:
            together = sessions_fold.close_folded(conn, number, how, stamp, 'session')  # its own triage row
            store.close_job(conn, number, how, stamp, 'session', note)
            closed[number] = [*said[number], f"Closed j{number} ({how}): {found[number]['title']}.",
                              *sessions_fold.closed_lines(conn, number, together)]
        print('\n'.join(line for number in named for line in closed[number]))  # said in the order named
        promoted = [job for key in keys if (job := store.current_job(conn, key)) is not None and job['id'] not in current]
        for job in promoted:  # a closed current job's place went to a set-aside one (J12)
            print('\n'.join([f"Current: j{job['id']} {job['title']}.", *sessions_fold.pickup(conn, job['id'])]))
    print('Undo any: sessions.py job j<N> reopen.')
    return 0


# -- triage done: the stamp --------------------------------------------------------------------------------------------

def run_triage_done(root: Path, env: Mapping[str, str], now: datetime) -> int:
    """`triage done`: stamps `{date, at, count}` in the coordinator's data (`triage[conversationId]`); triage is due
    again after TRIAGE_DUE_DAYS, or sooner when a job is tagged or flagged after it. Refused for a caller that is no
    session of this project, and in a project with no coordinator (the stamp has no home)."""
    caller = _session_caller(root, env, need_records=False)
    seated = project_seat(caller.root)
    if seated is None:
        raise Refusal('This project has no coordinator: the triage stamp lives in its record, so nothing was written.')
    directory = build_directory(root, env, now, caller=caller)
    session_id = directory.aliases.get(caller.session_id, caller.session_id)
    work = session_work(caller.root, directory, seated.record, now).get(session_id)
    if work is None or not {session_id, caller.session_id} & set(load_session_files(caller.root)):
        raise Refusal('This session is not registered in this project: register it first (sessions.py register).')
    today = now.astimezone().date().isoformat()
    with _writing(caller.root) as conn:
        written = store.set_triage_stamp(conn, session_id, work.open_jobs, today, _stamp(now))
    if not written:
        raise Refusal('This project has no coordinator record: nothing was written.')
    following = (now + timedelta(days=TRIAGE_DUE_DAYS)).astimezone().date().isoformat()
    print(f'Triage stamped for {today}: {work.open_jobs} open jobs. Triage is next due {following} (every '
          f'{TRIAGE_DUE_DAYS} days), sooner if a job of yours is tagged or flagged.')
    return 0

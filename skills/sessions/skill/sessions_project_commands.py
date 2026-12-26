"""project, projects and gates: the commands over sessions_projects.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from pathlib import Path

import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_role_standby as standby  # beside this script: no work for a chat whose role moved on
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (
    JOB_HANDLE, _line, LINE_MAX, LINK_BY, LINK_PHASE, LINK_PHASE_SET, LINK_PROJECT, _one_line, _parse_stamp,
    process_state, Record, Refusal, _stamp, State, _text_line, Who)
from sessions_files import load_session_files, _own_key, project_gates, _reading, SessionFile, _writing
from sessions_coordination import (
    coordinator_process, holder_record, project_coordinator, say_unavailable, _today_start)
from sessions_seat import project_seat
from sessions_directory import build_directory, Caller, Directory, _mine, _owner_name, _session_caller
from sessions_resolve import resolve_session


def _namer(root: Path, directory: Directory) -> Callable[[str], tuple[str, str]]:
    """A session id -> (its current id, its name): aliases followed, each name looked up once."""
    names: dict[str, str] = {}

    def named(session_id: str) -> tuple[str, str]:
        current = directory.aliases.get(session_id, session_id)
        if current not in names:
            names[current] = _owner_name(root, directory, current)
        return current, names[current]
    return named


def _project_data(row, counts: Mapping, day: date, named: Callable[[str], tuple[str, str]],
                  history: Iterable) -> dict:
    """A project as data: the board's object (board.ts BoardProject; key order kept) and `project --json`'s base."""
    whole, phases, check = _project_view(row, counts, day)
    return {
        'id': row['id'], 'handle': f"p{row['id']}", 'name': row['name'],
        'lead': None if row['lead_id'] is None else dict(zip(('id', 'name'), named(row['lead_id']))),
        'start': row['start'], 'due': row['due'], 'dueWhy': row['due_why'], 'state': check.state,
        'percent': sessions_projects.percent(whole), 'done': whole.done, 'counted': whole.counted,
        'elapsed': check.elapsed, 'daysLeft': check.days_left,
        'phases': [{'phase': phase, 'done': phases[phase].done, 'counted': phases[phase].counted}
                   for phase in (*sessions_projects.PHASES, None) if phase in phases],
        'closedAt': row['closed_at'], 'closedHow': row['closed_how'], 'docs': row['docs'], 'rank': row['rank'],
        'history': [{'at': item['at'], 'by': item['by'], 'change': item['change']} for item in history]}


# -- projects (spec 2026-10-16-projects-design.md): a delivery date, tasks across sessions, progress by count -------

PROJECT_HANDLE = re.compile(r'p([1-9][0-9]{0,8})')
PROJECT_ACTIONS = ('done', 'drop', 'reopen')
DATE_TEXT = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
PROJECT_USAGE = ('project takes new "<name>", or p<id> [done | drop | reopen], with --name, --due and --why, '
                 '--start, --lead, --docs, --rank, --note or --anyway.')
PROJECT_JSON_USAGE = '--json takes nothing else: project p<id> --json, or projects --json [--all].'
PROJECT_DOCS_MAX = 260
PROJECT_RANK = re.compile(r'-?[0-9]{1,18}')  # SQLite's 64 bits hold it
PROJECT_NOTE_MAX = 200
# History rows the script writes itself: a --note never reads as one (analysis and design spec).
PROJECT_NOTE_RESERVED = ('new', 'done', 'dropped', 'reopened')
PROJECT_NOTE_RESERVED_STARTS = ('due ', 'lead ', 'name ', 'start ', 'docs ', 'rank ')
PROJECT_HISTORY_SHOWN = 5
PROJECT_HISTORY_BOARD = 10


def _date(label: str, text: str) -> date:
    """A local date, YYYY-MM-DD; anything else refused."""
    text = text.strip()
    if DATE_TEXT.fullmatch(text):
        with contextlib.suppress(ValueError):
            return date.fromisoformat(text)
    raise Refusal(f'{label} is a date, YYYY-MM-DD, like 2026-12-01: {text} is not one.')


def _project_name(text: str) -> str:
    line = _one_line(text)
    if not 1 <= len(line) <= sessions_projects.NAME_MAX:
        raise Refusal(f'A project name is 1-{sessions_projects.NAME_MAX} characters on one line; this one is '
                      f'{len(line)}.')
    return line


def _role_holder(caller: Caller, state_of: Callable[[int, int | None], State]) -> Record | None:
    coordinator = project_coordinator(caller.root)
    return holder_record(coordinator, caller.records, state_of) if coordinator is not None else None


def _is_coordinator(caller: Caller, state_of: Callable[[int, int | None], State]) -> bool:
    """The role holder's process, proven by its chain (spec D1); chain unreadable: by environment, said once."""
    coordinator = project_coordinator(caller.root)
    found = coordinator_process(caller, coordinator, state_of) if coordinator is not None else False
    if found is None:
        say_unavailable()
    return found is not False


def _project_row(conn: store.Connection | None, number: int) -> sqlite3.Row:
    found = store.project(conn, number) if conn is not None else None
    if found is None:
        raise Refusal(f'There is no p{number} (sessions.py projects --all lists them).')
    return found


def _open_project(conn: store.Connection, number: int) -> sqlite3.Row:
    found = _project_row(conn, number)
    if found['closed_at'] is not None:
        raise Refusal(f"p{number} is {found['closed_how']}: reopen it first (project p{number} reopen).")
    return found


def _refuse_project_name(conn: store.Connection, name: str, but: int | None = None, advice: str | None = None) -> None:
    """A name an open project holds, folded (D5), is refused; `advice` replaces what the refusal says to do."""
    key = sessions_projects.fold_name(name)
    taken = next((row for row in store.projects(conn, True, '') if row['closed_at'] is None and row['id'] != but
                  and sessions_projects.fold_name(row['name']) == key), None)
    if taken is not None:
        raise Refusal(f"p{taken['id']} is already called {taken['name']}: "
                      + (advice or f"name this one apart, or use p{taken['id']}."))


def _project_view(row, counts: Mapping, today: date) -> tuple[sessions_projects.Count, dict,
                                                               sessions_projects.DateCheck]:
    whole, phases = counts.get(row['id'], (sessions_projects.Count(0, 0), {}))
    due = date.fromisoformat(row['due']) if row['due'] else None
    return whole, phases, sessions_projects.date_check(date.fromisoformat(row['start']), due, today, whole,
                                                       row['closed_how'])


def _project_order(row) -> tuple:
    """By due date, none last, then name (D6)."""
    return row['due'] is None, row['due'] or '', sessions_projects.fold_name(row['name']), row['id']


def _ranked_order(row) -> tuple:
    """`projects`: by rank, none last, then _project_order."""
    return (row['rank'] is None, row['rank'] or 0, *_project_order(row))


def _project_text_line(row, whole: sessions_projects.Count, check: sessions_projects.DateCheck,
                       lead: str | None) -> str:
    """A project on the coordinator's text board: `p1 Secrets management 33% (1/3) at risk, due 2026-12-01 (ISO
    audit), lead guns`."""
    share = sessions_projects.percent(whole)
    words = [f"p{row['id']} {row['name']}"] + ([f'{share}% ({whole.done}/{whole.counted})'] if share is not None
                                                else []) + [check.state]
    due = f", due {row['due']}" + (f" ({row['due_why']})" if row['due_why'] else '') if row['due'] else ''
    return ' '.join(words) + due + (f', lead {lead}' if lead else ', no lead')


def _link_facts(conn: store.Connection) -> tuple[dict[int, sqlite3.Row], dict[int, list]]:
    """Every project by id, and each held job's open targets: what a job line's tags need, in one read."""
    return ({row['id']: row for row in store.projects(conn, True, '')},
            sessions_projects.held(store.after_edges(conn, for_display=True)))


def _link_tags(row, projects: Mapping[int, sqlite3.Row], held: Mapping[int, list]) -> list[str]:
    """A job line's project tag (`p1 design`, `p1 (dropped) design`) and its hold (`held: after j2`)."""
    tags = []
    if row['project'] is not None:
        found = projects.get(row['project'])
        closed = f" ({found['closed_how']})" if found is not None and found['closed_how'] else ''
        tags.append(f"p{row['project']}{closed}" + (f" {row['phase']}" if row['phase'] else ''))
    if row['id'] in held:
        tags.append('held: after ' + ', '.join('unavailable job' if edge['after'] is None else f"j{edge['after']}"
                                                for edge in held[row['id']]))
    return tags


def _project_line(row, whole: sessions_projects.Count, check: sessions_projects.DateCheck, lead: str | None) -> str:
    """One project as `projects` lists it: handle, name, rank, percent with counts, state, due with reason, lead."""
    parts = [f"p{row['id']}", row['name']]
    if row['rank'] is not None:
        parts.append(f"rank {row['rank']}")
    share = sessions_projects.percent(whole)
    if share is not None:
        parts.append(f'{share}% ({whole.done}/{whole.counted})')
    parts.append(check.state)
    if row['due']:
        parts.append(f"due {row['due']}" + (f" ({row['due_why']})" if row['due_why'] else ''))
    parts.append(f'lead {lead}' if lead else 'no lead')
    return '  '.join(parts)


def _days(days_left: int) -> str:
    if days_left == 0:
        return 'due today'
    count = abs(days_left)
    return f"{count} day{'' if count == 1 else 's'} {'left' if days_left > 0 else 'late'}"


def _project_lines(conn: store.Connection, row, now: datetime, root: Path, directory: Directory) -> list[str]:
    """`project p<id>`: header, the numbers, phase counts, tasks by session with holds, the last history rows."""
    number = row['id']
    whole, phases, check = _project_view(row, sessions_projects.progress(store.project_counts(conn)),
                                         _today_start(now).date())
    lead = _owner_name(root, directory, row['lead_id']) if row['lead_id'] else None
    lines = [f"p{number} {row['name']}: {f'lead {lead}' if lead else 'no lead'}, started {row['start']}, "
             + (f"rank {row['rank']}, " if row['rank'] is not None else '') + f'{check.state}.']
    lines += [f"Docs: {row['docs']}"] if row['docs'] else []
    share = sessions_projects.percent(whole)
    numbers = [f'{share}% done ({whole.done} of {whole.counted})' if share is not None else 'no tasks yet']
    if check.elapsed is not None:
        numbers.append(f'{check.elapsed}% of time gone')
    numbers.append(f"due {row['due']}" + (f" ({row['due_why']})" if row['due_why'] else '') if row['due']
                   else 'no due date yet')
    if check.days_left is not None:
        numbers.append(_days(check.days_left))
    lines.append(' · '.join(numbers))
    if set(phases) - {None}:
        shown = [f'{phase} {phases[phase].done}/{phases[phase].counted}' for phase in sessions_projects.PHASES
                 if phase in phases]
        if None in phases:
            shown.append(f'other {phases[None].done}/{phases[None].counted}')
        lines.append('Phases: ' + ' · '.join(shown))
    held = sessions_projects.held(store.after_edges(conn, for_display=True))
    groups: dict[str, list[str]] = {}
    for job in store.project_jobs(conn, number):
        line = (f"  j{job['id']}  {job['phase'] or 'other'}  {job['closed_how'] or job['stage']}  "
                f"{job['title'] or '(no title)'}")
        if job['id'] in held:
            line += ' · held: after ' + ', '.join(
                'unavailable job' if edge['after'] is None else
                f"j{edge['after']} ({_owner_name(root, directory, edge['after_owner_id'])}, {edge['after_stage']})"
                for edge in held[job['id']])
        groups.setdefault(_owner_name(root, directory, job['owner_id']), []).append(line)
    for owner, owned in groups.items():
        lines += [f'{owner}:', *owned]
    if not groups:
        lines.append(f'No tasks yet: link one with job j<id> --project p{number}.')
    lines.append('History:')
    for item in store.project_history(conn, number, PROJECT_HISTORY_SHOWN):
        moment = _parse_stamp(item['at'])
        lines.append(f"  {moment.astimezone().strftime('%Y-%m-%d %H:%M') if moment else item['at']}  "
                     f"{item['change']} ({item['by']})")
    return lines


def _may_change_project(row, key: int | None, coordinator: bool, root: Path, directory: Directory) -> None:
    """Project rows: its lead or the coordinator; a project whose lead was forgotten, any session (spec "Who may
    write")."""
    if coordinator or row['lead'] is None or (key is not None and row['lead'] == key):
        return
    lead = _owner_name(root, directory, row['lead_id']) if row['lead_id'] else 'its lead'
    raise Refusal(f"p{row['id']} is led by {lead}: only {lead} or the coordinator changes it.")


def _lead_of(conn, root: Path, env: Mapping[str, str], now: datetime, caller: Caller, text: str,
             state_of: Callable[[int, int | None], State]) -> Who:
    """`--lead`: a session of this project, never the coordinator (it does no project work: P3) or another chat whose
    role moved on (the caller naming itself: as without --lead)."""
    directory, files = build_directory(root, env, now, state_of, caller=caller), load_session_files(caller.root)
    who = resolve_session(directory, text, files=files)
    holder, seated = _role_holder(caller, state_of), project_seat(caller.root)
    if (holder is not None and who.session_id == holder.session_id) or (
            seated is not None and who.session_id == seated.seat.chat):
        raise Refusal('The coordinator does no project work: the lead is another session.')
    if directory.aliases.get(who.session_id, who.session_id) != directory.aliases.get(caller.session_id,
                                                                                      caller.session_id):
        standby.refuse_named(conn, directory, who, files)
    return who


def run_project(root: Path, env: Mapping[str, str], now: datetime, words: Iterable[str], name: str | None = None,
                due: str | None = None, why: str | None = None, start: str | None = None, lead: str | None = None,
                anyway: bool = False, docs: str | None = None, note: str | None = None, as_json: bool = False,
                state_of: Callable[[int, int | None], State] = process_state, rank: str | None = None) -> int:
    """`project`: new "<name>" (the caller leads; the coordinator names --lead); p<id> shows one; p<id> with flags
    changes it (--note: one history line, written last; --rank alone: any session); p<id> done | drop | reopen;
    p<id> --json, the facts as data (reports, tracker pushes). Every Refusal comes before any write."""
    words = list(words)
    if as_json:  # read-only: refused before anything is read when an action or a change rides along
        changes = (name, due, why, start, lead, docs, note, rank)
        match = PROJECT_HANDLE.fullmatch(words[0]) if len(words) == 1 else None
        if match is None or anyway or any(value is not None for value in changes):
            raise Refusal(PROJECT_JSON_USAGE)
        return _project_json(root, env, now, int(match.group(1)), state_of)
    if words[:1] == ['new']:
        if len(words) != 2 or name is not None or anyway or note is not None or rank is not None:
            raise Refusal(PROJECT_USAGE)
        return _new_project(root, env, now, words[1], due, why, start, lead, state_of, docs)
    match = PROJECT_HANDLE.fullmatch(words[0]) if words else None
    if match is None or len(words) > 2 or words[1:] and words[1] not in PROJECT_ACTIONS:
        raise Refusal(PROJECT_USAGE)
    number, action = int(match.group(1)), (words[1] if len(words) == 2 else None)
    if anyway and action != 'done':
        raise Refusal(f'--anyway goes with done: project p{number} done --anyway.')
    flags = [label for label, value in (('--name', name), ('--due', due), ('--why', why), ('--start', start),
                                        ('--lead', lead), ('--docs', docs), ('--note', note), ('--rank', rank))
             if value is not None]
    if action is not None and flags and not (action == 'reopen' and flags == ['--name']):
        raise Refusal(f'project p{number} {action} takes no other change'
                      + (' but --name' if action == 'reopen' else '') + f': {", ".join(flags)} given.')
    if action is None and not flags:
        caller = _session_caller(root, env, writes=False)
        with _reading(caller.root) as conn:
            row = _project_row(conn, number)
            assert conn is not None
            lines = _project_lines(conn, row, now, root, build_directory(root, env, now, state_of, caller=caller))
        print('\n'.join(lines))
        return 0
    if action is not None:
        return _close_project(root, env, now, number, action, anyway, state_of, name)
    return _change_project(root, env, now, number, name, due, why, start, lead, state_of, docs, note, rank)


def _project_json(root: Path, env: Mapping[str, str], now: datetime, number: int,
                  state_of: Callable[[int, int | None], State]) -> int:
    """`project p<id> --json`: the board's project object with its whole history, `createdAt` and every linked task
    with its whole order (closed targets and targets outside the project too)."""
    caller = _session_caller(root, env, writes=False)
    with _reading(caller.root) as conn:
        row = _project_row(conn, number)
        assert conn is not None
        counts = sessions_projects.progress(store.project_counts(conn))
        history, jobs, edges = store.project_history(conn, number), store.project_jobs(conn, number), \
            store.after_edges(conn, for_display=True)
    named = _namer(root, build_directory(root, env, now, state_of, caller=caller))
    held = sessions_projects.held(edges)
    after: dict[int, list[dict]] = {}
    for edge in edges:
        if edge['after'] is None:
            continue
        after.setdefault(edge['job'], []).append({
            'handle': f"j{edge['after']}", 'title': edge['after_title'] or '', 'owner': named(edge['after_owner_id'])[1],
            'stage': edge['after_stage'], 'open': edge['after_closed_at'] is None})
    data = _project_data(row, counts, _today_start(now).date(), named, history)
    data['createdAt'] = row['created_at']
    data['tasks'] = [{
        'id': job['id'], 'handle': f"j{job['id']}", 'title': job['title'] or '',
        'owner': dict(zip(('id', 'name'), named(job['owner_id']))), 'phase': job['phase'], 'stage': job['stage'],
        'createdAt': job['created_at'], 'closedAt': job['closed_at'], 'closedHow': job['closed_how'],
        'counted': sessions_projects.is_counted(job['closed_how']), 'held': job['id'] in held,
        'after': after.get(job['id'], [])} for job in jobs]
    print(json.dumps(data))
    return 0


def _docs_value(docs: str) -> str | None:
    """--docs: a folder as given (one line), or None for `none`."""
    return None if docs.strip() == 'none' else _text_line('--docs', docs, PROJECT_DOCS_MAX)


def _rank_value(rank: str) -> int | None:
    """--rank: a whole number, or None for `none`."""
    word = rank.strip()
    if word == 'none':
        return None
    if PROJECT_RANK.fullmatch(word) is None:
        raise Refusal(f'--rank is a whole number or none: {rank!r} given.')
    return int(word)


def _note_text(note: str) -> str:
    """--note: one line for the history; never one that reads as a change the script records itself."""
    line = _text_line('--note', note, PROJECT_NOTE_MAX)
    folded = line.lower()
    if folded in PROJECT_NOTE_RESERVED or folded.startswith(PROJECT_NOTE_RESERVED_STARTS):
        raise Refusal(f'--note "{line}" reads as a change the script records itself: start the note with another '
                      'word.')
    return line


def _due_flags(due: str | None, why: str | None) -> tuple[bool, date | None, str]:
    """--due and --why, checked: (given, the date or None for none, the reason)."""
    if why is not None and due is None:
        raise Refusal('--why goes with --due: give the date with its reason; a reason alone: --note "<line>".')
    if due is None:
        return False, None, ''
    if why is None:
        raise Refusal('--due needs --why: the reason for that date (an audit, a delivery).')
    return True, None if due.strip() == 'none' else _date('--due', due), _line('--why', why)


def _new_project(root: Path, env: Mapping[str, str], now: datetime, text: str, due: str | None, why: str | None,
                 start: str | None, lead: str | None, state_of: Callable[[int, int | None], State],
                 docs: str | None = None) -> int:
    name = _project_name(text)
    folder = _docs_value(docs) if docs is not None else None
    _, due_date, reason = _due_flags(due, why) if due is not None else (False, None, '')
    purpose = _line('--why', why) if due is None and why is not None else ''  # why the project, no date yet
    start_date = _date('--start', start) if start is not None else _today_start(now).date()
    if due_date is not None and due_date < start_date:
        raise Refusal(f'The due date {due_date} is before the start {start_date}.')
    caller = _session_caller(root, env)
    files = load_session_files(caller.root)
    mine, _ = _mine(caller, files)
    with _writing(caller.root) as conn:
        _refuse_project_name(conn, name)
        if lead is None and _is_coordinator(caller, state_of):
            raise Refusal('The coordinator does no project work: name its lead, project new "<name>" --lead '
                          '<session>.')
        who = _lead_of(conn, root, env, now, caller, lead, state_of) if lead is not None else None
        key = store.party(conn, who.session_id, who.name) if who is not None else _own_key(conn, caller, mine)
        lead_name = who.name if who is not None else _owner_name(
            root, build_directory(root, env, now, state_of, caller=caller), caller.session_id)
        number = store.new_project(conn, name, key, start_date.isoformat(),
                                   due_date.isoformat() if due_date is not None else None, reason, _stamp(now),
                                   'session', docs=folder)
        if purpose:
            store.change_project(conn, number, _stamp(now), 'session', f'why: {purpose}')
    print(f'p{number} {name}: lead {lead_name}, '
          + (f'due {due_date} ({reason}).' if due_date is not None else 'no due date yet.'))
    return 0


def _change_project(root: Path, env: Mapping[str, str], now: datetime, number: int, name: str | None,
                    due: str | None, why: str | None, start: str | None, lead: str | None,
                    state_of: Callable[[int, int | None], State], docs: str | None = None,
                    note: str | None = None, rank: str | None = None) -> int:
    new_name = _project_name(name) if name is not None else None
    folder = _docs_value(docs) if docs is not None else None
    new_rank = _rank_value(rank) if rank is not None else None
    rank_alone = rank is not None and all(value is None for value in (name, due, why, start, lead, docs, note))
    note_line = _note_text(note) if note is not None else None
    due_given, due_date, reason = _due_flags(due, why)
    start_date = _date('--start', start) if start is not None else None
    caller = _session_caller(root, env)
    mine, _ = _mine(caller, load_session_files(caller.root))
    with _writing(caller.root) as conn:
        row = _open_project(conn, number)
        directory = build_directory(root, env, now, state_of, caller=caller)
        if not rank_alone:  # rank alone: any session; its history row names who
            _may_change_project(row, _own_key(conn, caller, mine, make=False), _is_coordinator(caller, state_of), root,
                                directory)
        changes: list[tuple[str, dict]] = []
        if new_name is not None and new_name != row['name']:
            _refuse_project_name(conn, new_name, but=number)
            changes.append((f"name {row['name']} -> {new_name}", {'name': new_name}))
        if start_date is not None and start_date.isoformat() != row['start']:
            changes.append((f"start {row['start']} -> {start_date}", {'start': start_date.isoformat()}))
        if due_given:
            changes.append((f"due {row['due'] or 'none'} -> {due_date or 'none'} ({reason})",
                            {'due': due_date.isoformat() if due_date is not None else None, 'due_why': reason}))
        final_start = start_date or date.fromisoformat(row['start'])
        final_due = due_date if due_given else (date.fromisoformat(row['due']) if row['due'] else None)
        if final_due is not None and final_due < final_start:
            raise Refusal(f'The due date {final_due} is before the start {final_start}.')
        who = _lead_of(conn, root, env, now, caller, lead, state_of) if lead is not None else None
        before = _owner_name(root, directory, row['lead_id']) if row['lead_id'] else 'none'
        key = store.party(conn, who.session_id, who.name) if who is not None else None  # after every refusal
        if who is not None and key != row['lead']:  # by row: an id from before a /clear is the same session
            changes.append((f'lead {before} -> {who.name}', {'lead': key}))
        if docs is not None and folder != row['docs']:
            changes.append((f"docs {row['docs'] or 'none'} -> {folder or 'none'}", {'docs': folder}))
        if rank is not None and new_rank != row['rank']:
            changes.append((f"rank {'none' if new_rank is None else new_rank} by "
                            f'{_owner_name(root, directory, caller.session_id)}', {'rank': new_rank}))
        if note_line is not None:
            changes.append((note_line, {}))  # last: the note says what the changes above were for
        for change, fields in changes:
            store.change_project(conn, number, _stamp(now), 'session', change, **fields)
    print('\n'.join(f'p{number}: {change}.' for change, _ in changes) or f'p{number}: no change.')
    return 0


def _close_project(root: Path, env: Mapping[str, str], now: datetime, number: int, action: str, anyway: bool,
                   state_of: Callable[[int, int | None], State], name: str | None = None) -> int:
    """done | drop | reopen; `name`: reopen under it, when an open project took the old one."""
    new_name = _project_name(name) if name is not None else None
    caller = _session_caller(root, env)
    mine, _ = _mine(caller, load_session_files(caller.root))
    with _writing(caller.root) as conn:
        row = _project_row(conn, number)
        _may_change_project(row, _own_key(conn, caller, mine, make=False), _is_coordinator(caller, state_of), root,
                            build_directory(root, env, now, state_of, caller=caller))
        if action == 'reopen':
            if row['closed_at'] is None:
                raise Refusal(f'p{number} is open.')
            _refuse_project_name(conn, new_name or row['name'], but=number, advice=None if new_name else (
                f'reopen this one under another name, project p{number} reopen --name "<name>".'))
            store.change_project(conn, number, _stamp(now), 'session', 'reopened', closed_at=None, closed_how=None)
            if new_name is not None and new_name != row['name']:
                store.change_project(conn, number, _stamp(now), 'session', f"name {row['name']} -> {new_name}",
                                     name=new_name)
            print(f"p{number} {new_name or row['name']} is open again.")
            return 0
        if row['closed_at'] is not None:
            raise Refusal(f"p{number} is already {row['closed_how']}.")
        how = 'done' if action == 'done' else 'dropped'
        still = [job['id'] for job in store.project_jobs(conn, number) if job['closed_at'] is None]
        if how == 'done' and still and not anyway:
            raise Refusal(f"p{number} has {len(still)} open task{'s' if len(still) > 1 else ''} "
                          f"({', '.join(f'j{job}' for job in still)}): finish or unlink them, or project p{number} "
                          'done --anyway (they stay open and linked).')
        store.change_project(conn, number, _stamp(now), 'session', how, closed_at=_stamp(now), closed_how=how)
    print(f"p{number} {row['name']} is {how}.")
    return 0


def run_projects(root: Path, env: Mapping[str, str], now: datetime, everything: bool = False,
                 as_json: bool = False) -> int:
    """`projects`: open ones (and any closed today, or still linked by an open task), one line each, by rank (none
    last), then due date (none last), then name (D6); --all: every one; --json: the board's project objects, in that
    order."""
    caller = _session_caller(root, env, writes=False)
    today = _today_start(now)
    with _reading(caller.root) as conn:
        rows = store.projects(conn, everything, _stamp(today)) if conn is not None else []
        counts = sessions_projects.progress(store.project_counts(conn)) if conn is not None and rows else {}
        histories = {row['id']: store.project_history(conn, row['id'], PROJECT_HISTORY_BOARD)
                     for row in rows} if as_json and conn is not None else {}
    if as_json and not rows:
        print('[]')
        return 0
    if as_json:
        named = _namer(root, build_directory(root, env, now, caller=caller))
        print(json.dumps([_project_data(row, counts, today.date(), named, histories[row['id']])
                          for row in sorted(rows, key=_ranked_order)]))
        return 0
    if not rows:
        print('No projects.')
        return 0
    directory = build_directory(root, env, now, caller=caller)
    lines = []
    for row in sorted(rows, key=_ranked_order):
        whole, _, check = _project_view(row, counts, today.date())
        lines.append(_project_line(row, whole, check,
                                   _owner_name(root, directory, row['lead_id']) if row['lead_id'] else None))
    print('\n'.join(lines))
    return 0


def _link_words(project: str | None, phase: str | None, phase_alone: bool = False) -> None:
    """--project and --phase as words, before anything is read; `phase_alone`: --phase may change a linked job's
    phase by itself (job), else it goes with --project (backlog add, queue)."""
    if phase is not None and phase not in (*sessions_projects.PHASES, 'none'):
        raise Refusal(f'--phase is one of {", ".join(sessions_projects.PHASES)}, or none.')
    if project is not None and project != 'none' and not PROJECT_HANDLE.fullmatch(project):
        raise Refusal("--project is a project's handle, p<id>, or none.")
    if phase not in (None, 'none') and (project == 'none' or project is None and not phase_alone):
        raise Refusal('--phase goes with a project: --project p<id> --phase <phase>.')


def _project_named(caller: Caller, project: str | None) -> sqlite3.Row | None:
    """The open project a handover or a queued job joins (None: no link); checked before anything is written."""
    if project is None or project == 'none':
        return None
    with _reading(caller.root) as conn:
        return _open_project(conn, int(project[1:])) if conn is not None else _project_row(None, int(project[1:]))


def _linked_line(number: int, joins, phase: str | None) -> str:
    return f"j{number} is in p{joins['id']} {joins['name']}, " + (f'phase {phase}.' if phase else 'no phase.')


def _kept_lines(conn: store.Connection, kept: Iterable[int]) -> list[str]:
    """`j12 kept: j14 comes after it.`: a job an automatic drop left open (P4)."""
    edges = store.after_edges(conn)
    lines = []
    for number in kept:
        holders = [f"j{row['job']}" if store.job(conn, row['job']) is not None else 'unavailable job'
                   for row in edges if row['after'] == number and row['job_closed_at'] is None]
        lines.append(f"j{number} kept: {', '.join(holders)} {'comes' if len(holders) == 1 else 'come'} after it.")
    return lines


def _after_targets(values: list[str]) -> list[int]:
    """`--after`: handles, repeated or comma lists, or none alone (D7); in order, each once."""
    words = [word.strip() for value in values for word in value.split(',') if word.strip()]
    if not words:
        raise Refusal('--after was empty: give jobs by handle, j<id>, or none to clear the list.')
    if 'none' in words:
        if len(words) > 1:
            raise Refusal('--after none goes alone: it clears the list.')
        return []
    found: list[int] = []
    for word in words:
        match = JOB_HANDLE.fullmatch(word)
        if match is None:
            raise Refusal(f'--after takes jobs by handle, j<id>, or none: {word} is not one.')
        if int(match.group(1)) not in found:
            found.append(int(match.group(1)))
    return found


def _link_change(found, new_project: int | None, new_phase: str | None) -> str:
    """A link's history words: the project when it moved; the phase with its old value when it had one."""
    words = []
    if new_project != found['project']:
        moved = (found['project'], new_project)
        words.append(LINK_PROJECT.format(old=f'p{moved[0]}' if moved[0] else 'none',
                                         new=f'p{moved[1]}' if moved[1] else 'none'))
    if found['phase'] != new_phase and (found['phase'] or new_project == found['project']):
        words.append(LINK_PHASE.format(old=found['phase'] or 'none', new=new_phase or 'none'))
    elif new_phase:
        words.append(LINK_PHASE_SET.format(phase=new_phase))
    return ', '.join(words)


def _job_links(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, mine: SessionFile | None,
               handle: int | None, project: str | None, phase: str | None, after: list[int] | None,
               state_of: Callable[[int, int | None], State]) -> int:
    """`job --project` on an open job: any session; history names who; the same project keeps its phase. `--phase`,
    also with --project, `--after`, a closed job's link (P2): by the job's owner, the lead of its project (or of the
    project it joins), or the coordinator (spec "Who may write")."""
    with _writing(caller.root) as conn:
        key = _own_key(conn, caller, mine, make=False)
        if handle is None:
            found = store.current_job(conn, key) if key is not None else None
            if found is None:
                raise Refusal('You have no current job: name one by its handle (sessions.py jobs lists yours).')
        else:
            found = store.job(conn, handle)
            if found is None:
                raise Refusal(f'There is no j{handle} (sessions.py jobs --all lists them).')
        number = found['id']
        leads: list = []  # the projects whose lead may make this change
        if after is not None:
            if found['closed_at'] is not None and after:
                raise Refusal(f'j{number} is closed: it waits on nothing.')
            for target in after:
                row = store.job(conn, target)
                if row is None:
                    raise Refusal(f'There is no j{target} (sessions.py jobs --all lists them).')
                if target == number:
                    raise Refusal(f'j{number} cannot come after itself.')
                if row['closed_at'] is not None:
                    raise Refusal(f"j{target} is closed ({row['closed_how']}): nothing to wait for.")
            loop = sessions_projects.cycle(sessions_projects.edge_map(store.after_edges(conn)), number, after)
            if loop is not None:
                raise Refusal(f"j{number} after {', '.join(f'j{target}' for target in after)} would loop: "
                              + ' -> '.join(f'j{step}' for step in loop) + '.')
            if found['project'] is not None:
                leads.append(_project_row(conn, found['project']))
            what = 'sets what it comes after'
        elif project is not None:
            joins = None if project == 'none' else _open_project(conn, int(project[1:]))
            leads += [row for row in (joins, store.project(conn, found['project']) if found['project'] else None)
                      if row is not None]
            leads = list({row['id']: row for row in leads}.values())  # the same project again: its lead named once
            what = 'links it' if phase is None else 'sets its phase'
        else:
            if found['project'] is None:
                raise Refusal(f'j{number} is in no project: --project p<id> --phase {phase}.')
            joins = _open_project(conn, found['project'])
            leads.append(joins)
            what = 'sets its phase'
        open_link = after is None and project is not None and phase is None and found['closed_at'] is None
        if not open_link and found['owner'] != key \
                and not any(row['lead'] is not None and row['lead'] == key for row in leads) \
                and not _is_coordinator(caller, state_of):
            directory = build_directory(root, env, now, state_of, caller=caller)
            owner = _owner_name(root, directory, found['owner_id'])
            named = ''.join(f", p{row['id']}'s lead ({_owner_name(root, directory, row['lead_id'])})"
                            for row in leads if row['lead_id'])
            raise Refusal(f"j{number} is {owner}'s: only {owner}{named} or the coordinator {what}.")
        if after is not None:
            store.set_after(conn, number, after)
            print(f"j{number} comes after {', '.join(f'j{target}' for target in after) or 'nothing'}.")
            return 0
        if project is not None:
            new_project = joins['id'] if joins is not None else None
            if phase is None:  # a bare link: the same project keeps its phase, another one starts with none
                new_phase = found['phase'] if new_project == found['project'] else None
            else:
                new_phase = None if phase == 'none' else phase
            if (new_project, new_phase) == (found['project'], found['phase']):
                store.link_job(conn, number, new_project, new_phase)
            else:
                who = _owner_name(root, build_directory(root, env, now, state_of, caller=caller), caller.session_id)
                store.link_job(conn, number, new_project, new_phase, _stamp(now),
                               LINK_BY.format(change=_link_change(found, new_project, new_phase), who=who))
        else:
            new_phase = None if phase == 'none' else phase
            store.link_job(conn, number, found['project'], new_phase)
    print(f'j{number} is in no project.' if joins is None else _linked_line(number, joins, new_phase))
    return 0


def run_gates(root: Path, env: Mapping[str, str], now: datetime, patterns: list[str] | None = None,
              clear: bool = False) -> int:
    """`gates`: this project's gate patterns (Python regular expressions, tested against a shell command's words:
    R20), listed, replaced (--set, repeated) or cleared. Set on the user's word."""
    if patterns is not None and clear:
        raise Refusal('--set or --clear, not both.')
    caller = _session_caller(root, env, need_records=False, writes=patterns is not None or clear)
    if patterns is None and not clear:
        listed = project_gates(caller.root)
        print('Gate patterns: none.' if not listed else '\n'.join(
            ['Gate patterns (a command matching one moves its session\'s current job to gates):']
            + [f'  {pattern}' for pattern in listed]))
        return 0
    kept = []
    for pattern in patterns or []:
        text = pattern.strip()
        if not 1 <= len(text) <= LINE_MAX:
            raise Refusal(f'A gate pattern is 1-{LINE_MAX} characters.')
        try:
            re.compile(text)
        except re.error as error:
            raise Refusal(f'{text} is not a regular expression ({error}).') from error
        kept.append(text)
    with _writing(caller.root) as conn:
        store.set_setting(conn, 'gates', kept)
    print(f'Gate patterns: {len(kept)} saved.' if kept else 'Gate patterns cleared.')
    return 0

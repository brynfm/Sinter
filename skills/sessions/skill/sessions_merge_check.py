"""merge --check (j219, spec 2026-11-30 M8, M10): every merge record checked on the committed database: its orphans,
the target's open counts now beside the parties' at the merge, a rename still pending, retired names left in files,
each source's stored note, wait, doing, stuck line and set-aside jobs; then running merged conversations, spaces with
no session, records whose target has no row (T3-M4) and retired names whose record is unreadable (T1-M7): listed
only. Reads only: no write transaction, no file written.
Exit 1 on an orphan or a running merged conversation. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import sessions_role_work as work
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import config_root, process_state, Refusal
from sessions_transcript import find_transcript, read_title
from sessions_files import _reading
from sessions_agreement import project_spaces
from sessions_directory import build_directory, Directory, _session_caller
from sessions_merge_back import open_records
from sessions_merge_proof import db_proof, live_names, _open_counts
from sessions_merge_fold import MOVED, noted_name
from sessions_merge_files import scan_mentions

NO_MERGES = 'no merge recorded'
HEADER = 'merge {id} at {at}: {names} into {new}'
UNDONE = 'merge {id} at {at}: undone {undone}'
FILES_STAND = '  {count} still as the merge left {them}: sessions.py merge --undo {id} lists the changes to make by hand'
NOT_LOOKED_AT = '  its files were not looked at: {why}'
NO_ORPHANS = '  orphans: none'
ORPHAN = '  orphan: {line}'
COUNTS = '  open now (at the merge): {counts}'
RENAME = '  rename pending: the title is {title}: /rename {new}'
UNTITLED = '  rename pending: no title yet: /rename {new}'
STORED = '  {source}: {what}: {text}'
RUNNING = 'running merged conversation {short}: {note}'
EMPTIED = 'space {space}: no session left'
LEFTOVER = 'merge {id}: target row {target} has no session: record left over (names {names}); listed only'
UNREADABLE = 'merge {id}: record unreadable (names {names}); listed only'
CLEAN = 'check: clean'
SUMMARY = 'check: {orphans}, {running}'


def _plural(count: int, word: str) -> str:
    return f'{count} {word}{"" if count == 1 else "s"}'


def _source_name(source: Mapping) -> str:
    """The source as the fold's history notes name it: the name the fold stored, else the fold's rule on the record's
    names (a record from before `noted`; its row gone)."""
    return noted_name((source.get('noted'), source.get('name'), source.get('registered')), source.get('ids') or ())


def _counts_line(conn: store.Connection, record: store.MergeRecord) -> str:
    """The target's open jobs by origin and asks now, the parties' sum at the merge beside each."""
    then: dict[str, int] = {}
    for party in record.counts.values():
        for key, number in (party.items() if isinstance(party, Mapping) else ()):
            if isinstance(number, int) and not isinstance(number, bool):
                then[key] = then.get(key, 0) + number
    now = _open_counts(conn, record.target)
    keys = sorted(set(then) | set(now), key=lambda key: (key == 'asks', key))
    return COUNTS.format(counts=', '.join(
        f"{'asks' if key == 'asks' else f'{key} jobs'} {now.get(key, 0)} ({then.get(key, 0)})" for key in keys))


def _set_aside(conn: store.Connection, record: store.MergeRecord, name: str) -> list[int]:
    """Open jobs the merge moved from this source and set aside, still set aside (none resumed since)."""
    return [row[0] for row in conn.execute(
        'SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL AND current = 0 AND set_aside = ? AND EXISTS '
        '(SELECT 1 FROM job_history WHERE job = jobs.id AND at = ? AND note = ?) ORDER BY id',
        (record.target, record.at, record.at, MOVED.format(source=name)))]


def _stored_lines(conn: store.Connection, record: store.MergeRecord) -> list[str]:
    """Each source's state the target did not take (spec M3, M8: the first prompt reads them here). Set-aside jobs
    once per name: sources sharing one (two unnamed) share its history notes (T10 review m1)."""
    lines: list[str] = []
    seen: set[str] = set()
    for source in record.sources:
        name = _source_name(source)
        wait = source.get('wait')
        found: list[tuple[str, object]] = [('note', source.get('note')), ('doing', source.get('doing'))]
        if isinstance(wait, Mapping):
            found.append(('wait', f"on {wait.get('on')}: {wait.get('job')}; then {wait.get('then')}"))
        stuck_job = source.get('stuck_job')
        found.append(('stuck', f"{source.get('stuck')}{f' (j{stuck_job})' if stuck_job else ''}"
                      if source.get('stuck') else None))
        aside = [] if name in seen else _set_aside(conn, record, name)
        seen.add(name)
        found += [('set aside', ', '.join(f'j{number}' for number in aside) if aside else None),
                  ('handoff note', source.get('handoff'))]
        lines += [STORED.format(source=name, what=what, text=text) for what, text in found
                  if isinstance(text, str) and text]
    return lines


def _rename_line(config: Path, conn: store.Connection, record: store.MergeRecord) -> list[str]:
    """`rename pending` until the target's title equals the merge's new name."""
    conversation = store.conversation_of(conn, record.target)
    transcript = find_transcript(config, conversation) if conversation else None
    title = read_title(transcript, conversation) if transcript and conversation else None
    if title == record.new_name:
        return []
    return [RENAME.format(title=title, new=record.new_name) if title else UNTITLED.format(new=record.new_name)]


def _record_lines(config: Path, project: Path, conn: store.Connection, record: store.MergeRecord, live: set[str],
                  newest: bool) -> tuple[list[str], list[str]]:
    """One record's block and its orphan lines."""
    names = record.names or [_source_name(source) for source in record.sources]
    orphans = db_proof(conn, record, None, live=live)
    lines = [HEADER.format(id=record.id, at=record.at, names=', '.join(names), new=record.new_name)]
    lines += [ORPHAN.format(line=line) for line in orphans] or [NO_ORPHANS]
    lines.append(_counts_line(conn, record))
    lines += _rename_line(config, conn, record) if newest else []
    held = {name.strip().casefold() for name in live} | work.building_names(conn, record.names)
    left = [name for name in record.names if name.strip().casefold() not in held]  # a live session's or a role's name
    lines += [f'  {line}' for line in scan_mentions(project, left, record.new_name)] if left else []
    return lines + _stored_lines(conn, record), orphans


def _files_standing(project: Path, record: store.MergeRecord) -> list[str]:
    """The undo writes no file: those nobody has put back."""
    from sessions_merge_undo_text import files_of  # call time: it imports merge's apply, which imports this file
    if not record.snapshot:
        return []
    try:
        count = files_of(project, record).as_left
    except Refusal as refused:
        return [NOT_LOOKED_AT.format(why=refused)]
    return [FILES_STAND.format(count=_plural(count, 'file'), them='it' if count == 1 else 'them', id=record.id)] if count else []


def _unreadable_lines(conn: store.Connection, records: list[store.MergeRecord]) -> list[str]:
    """Retired names whose merge no reader takes (a damaged or hand-edited `merges` row, or none): listed only
    (T1-M7). They still resolve to their target; the export leaves them out."""
    readable = {record.id for record in records}
    held: dict[int, list[str]] = {}
    with store.classified(conn.path):
        for row in conn.execute('SELECT merge_id, name FROM merged_sessions ORDER BY rowid'):
            if row['merge_id'] not in readable:
                held.setdefault(row['merge_id'], []).append(row['name'])
    return [UNREADABLE.format(id=number, names=', '.join(names)) for number, names in held.items()]


def _running_lines(directory: Directory) -> list[str]:
    return [RUNNING.format(short=row.session_id[:8], note=row.note) for row in directory.running if row.merged_into]


def run_merge_check(root: Path, env: Mapping[str, str], now: datetime) -> int:
    """`merge --check`: every merge record, oldest first. Exit 1 on an orphan or a running merged conversation. Each
    orphan line counted once over the records, as the board's (merge_orphan_count; T10 review m2)."""
    caller = _session_caller(root, env, writes=False)
    config = config_root(env)
    directory = build_directory(config, env, now, state_of=process_state, caller=caller)
    live = live_names(directory)
    lines: list[str] = []
    orphans: set[str] = set()
    with _reading(caller.root) as conn:
        records = [] if conn is None or not store._has_merges(conn) else store.merge_records(conn)
        unreadable = [] if conn is None or not store._has_merges(conn) else _unreadable_lines(conn, records)
        if conn is None or not (records or unreadable):
            print(NO_MERGES)
            return 0
        standing = open_records(conn)
        for record in records:
            if not record.sources:
                said = record.counts.get('undone')
                lines.append(UNDONE.format(id=record.id, at=record.at, undone=said.get('at') if isinstance(
                    said, Mapping) else 'before'))
                lines += _files_standing(caller.root, record)
        newest = {record.target: record.id for record in standing}  # an older merge's new name may be renamed since
        for record in standing:
            if store.conversation_of(conn, record.target, kept=True) is None:  # forgotten: left over (Minor 7)
                continue
            block, found = _record_lines(config, caller.root, conn, record, live, newest[record.target] == record.id)
            lines += block
            orphans.update(found)
        lines += [LEFTOVER.format(id=record.id, target=record.target, names=', '.join(record.names) or 'none')
                  for record in standing if store.conversation_of(conn, record.target, kept=True) is None]
        lines += unreadable
    running = _running_lines(directory)
    lines += running
    lines += [EMPTIED.format(space=space.name) + (f" (folders {', '.join(space.folders)})" if space.folders else '')
              for space in project_spaces(caller.root).spaces if not space.sessions]
    lines.append(SUMMARY.format(orphans=_plural(len(orphans), 'orphan'),
                                running=_plural(len(running), 'running merged conversation'))
                 if orphans or running else CLEAN)
    print('\n'.join(lines))
    return 1 if orphans or running else 0

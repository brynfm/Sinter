"""merge's planner (j219, spec 2026-11-30 M1-M4, M7, M10, Rev 2.1 rulings): the refusals, reference lines, counts,
retired names, merged note, file plan and plan id of folding closed sessions into the calling one. Reads only: apply
recomputes the plan inside its write transaction and compares the id. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_role_standby as standby
import sessions_role_work as work
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (
    config_root, NOTE_MAX, process_state, _real, Record, Refusal, Who)
from sessions_transcript import find_transcript, read_title
from sessions_files import _reading, load_session_files, SessionFile
from sessions_ask_items import asks_on_user
from sessions_coordination import Coordinator, CoordinatorRecord, grant_for, holder_record, plan_items
from sessions_seat import project_seat
from sessions_directory import build_directory, Caller, Directory, MERGED_TAB, _mine
from sessions_resolve import resolve_session, _retired
from sessions_park import parks
from sessions_adopt import handoff_folders
from sessions_board import _agents_running
from sessions_pi_board import PiSnapshot, pi_snapshot
from sessions_land_state import LandError, read_record
from sessions_merge_files import _distinct, FilePlan, plan_files, _scope, SourceNames
from sessions_merge_names import same_name_lines

CLOSE_FIRST = 'close {name} first'
HOLDS_GRANT = '{name} holds a grant: let it finish or ask the coordinator to drop it'
PARKED = '{name} is parked'
AGENTS = '{name} has agents running'
COORDINATOR = ('{name} holds the coordinator role: run the merge from another window, or move the role first '
               '(register --coordinator)')
STUCK_HELD = '{name} holds {job} as stuck: clear it, or merge into a session without a stuck line'
IN_BATCH = '{repository} has an open plan batch: land or close it first'
NAME_TAKEN = '{new} is the name of another session'
NAME_NEEDED = 'the target has no title: --name NEW'
NO_RECORD = 'this session has no record yet: register first (register --note ...)'
NOTE_NEEDED = 'a source has a note: --note TEXT covering every part'
NOTE_LONG = 'merged note is {length} characters with its suffix, over 300'
SOURCE_IS_TARGET = '{name} is this session'
MERGED_ELSEWHERE = '{name} was merged into {target}'
MIXED = '{name} is already merged: run the merge again without it'
RERUN_NAME = 'already merged under {new}: run it again without --name'
NO_SOURCE_RECORD = '{name} has no record in this project to merge'  # unreachable while records live in the database
DISSOLVED = 'wait on {name} dissolved: its work is yours'  # fold_source prints the same lines (task 8)
ASKS_KEPT = '{source}: asks {count} carried ({open} open), ids kept: {ids}'  # open: no answer recorded (j238 fix 4)
RENUMBERED = '{source}: ask {old} renumbered {new} (the target holds an ask {old})'


@dataclasses.dataclass
class SourcePlan:
    who: Who
    session_id: int  # its sessions row
    record: dict  # its merge record entry: store's `sources[*]` (ids, old_id, name, registered, note, wait, ...)
    carry_wait: bool = False  # its wait is the one the target takes (`_wait_lines`): fold_source's carry_wait


@dataclasses.dataclass
class MergePlan:
    caller: Caller
    target_id: int  # the target's sessions row; 0 when it has none (NO_RECORD)
    target_name: str
    new_name: str
    sources: list[SourcePlan]
    already_merged: list[str]  # `--from` names merged into the target before: the re-run path, files only
    refusals: list[str]
    reference_lines: list[str]  # spec M3's table as it applies: what moves, is set aside, dissolved, stored
    counts: dict  # sessions row (str) -> {origin: open jobs, ..., 'asks': n}, every party (spec M10)
    names: list[str]  # retired names to record (spec M7)
    note: str  # the target's note after the merge (spec M4)
    files: FilePlan
    plan_id: str
    space: str | None = None  # `--space` as given: part of the plan id
    tabs: list[Who] = dataclasses.field(default_factory=list)  # every source resolved, running or closed, as
    # `--from` gave them: the dry run's tabs (a running one is refused CLOSE_FIRST, so never in `sources`)
    same_names: list[str] = dataclasses.field(default_factory=list)  # printed only, never in the plan id: a chat of
    # another tool may join between the dry run and the apply


@dataclasses.dataclass(frozen=True)
class _Party:
    """The target or a live source, as the checks read it."""
    name: str
    row: int
    ids: tuple[str, ...]  # every conversation id it answers to: now, before a /clear, of sessions merged into it
    file: SessionFile
    record: Record | None  # its running process's record; a closed source has none (no agents: board's rule)


def plan_id_of(plan: MergePlan) -> str:
    """The plan's id: sha256, first 12 hex, over everything apply would do (spec R6): a change since the dry run
    changes it."""
    data = {'target': plan.target_id, 'new': plan.new_name, 'sources': sorted(s.session_id for s in plan.sources),
            'names': plan.names, 'space': plan.space, 'note': plan.note, 'reference': plan.reference_lines,
            'counts': plan.counts,
            'files': [[_board_relative(plan.caller.root, change.path),
                       hashlib.sha256(change.before.encode('utf-8')).hexdigest(), change.after]
                      for change in plan.files.changes]}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:12]


def _board_relative(root: Path, path: Path) -> str:
    """`path` under the board root, so another spelling of the root (a drive letter's case) keeps the plan id (final
    review Minor 6); a path outside it whole."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _shown(directory: Directory, session_id: str) -> str:
    return directory.display.get(directory.aliases.get(session_id, session_id), session_id[:8])


def _ids(directory: Directory, own: Iterable[str]) -> tuple[str, ...]:
    """A party's own ids, then those of every session merged into it (the records' ids)."""
    mine = list(dict.fromkeys(sid for sid in own if sid))
    return tuple(dict.fromkeys([*mine, *(sid for sid, into in directory.merged.ids.items() if into in mine)]))


def _carried(directory: Directory, files: Mapping[str, SessionFile], skip: set[str]) -> set[str]:
    """Names (casefold) a session with a file goes by, `skip`'s ids left out: its shown name and its registered one."""
    names: set[str] = set()
    for sid, file in files.items():
        if sid not in skip and sid not in directory.merged.ids:
            names.update(name.casefold() for name in (_shown(directory, sid), file.name or '') if name)
    return names


def _resolve_sources(directory: Directory, files: Mapping[str, SessionFile], texts: Iterable[str],
                     target_ids: tuple[str, ...], refusals: list[str],
                     resolved: list[Who]) -> tuple[list[Who], list[str], bool]:
    """The live sources `--from` names, once each; the names already merged into the target, once each (spec M1,
    R7); and whether any `--from` was not a retired name, refused or not (MIXED weighs it). A retired name first,
    else the structural resolver (no merged fallback). `resolved` gains each source found, running or not."""
    live: dict[str, Who] = {}
    merged: list[str] = []
    other = False
    for text in texts:
        retired = _retired(directory, text.strip(), files)
        if retired is not None:
            name, into = retired
            if directory.aliases.get(into, into) in target_ids or into in target_ids:
                merged.append(name)
            else:
                refusals.append(MERGED_ELSEWHERE.format(name=name, target=_shown(directory, into)))
            continue
        other = True
        try:
            who = resolve_session(directory, text, include_closed=True, files=files)
        except Refusal as refusal:
            refusals.append(str(refusal))
            continue
        if who.session_id in target_ids or directory.aliases.get(who.session_id) in target_ids:
            refusals.append(SOURCE_IS_TARGET.format(name=who.name))
            continue
        if all(seen.session_id != who.session_id for seen in resolved):
            resolved.append(who)
        if directory.aliases.get(who.session_id) is not None:  # adopt's running test (adopt:74)
            refusals.append(CLOSE_FIRST.format(name=who.name))
        else:
            live.setdefault(who.session_id, who)
    return list(live.values()), _distinct(merged), other


def _party_refusals(party: _Party, coordinator: CoordinatorRecord | None, agents: Mapping[str, tuple[int, str]],
                    now: datetime, pi: PiSnapshot) -> list[str]:
    """Grant, park, coordinator role (each on every id of the party, spec R17, R24), agents running."""
    out: list[str] = []
    record = party.record
    if coordinator is not None:
        if any(grant.session_id in party.ids for grant in coordinator.grants) or (
                record is not None and grant_for(coordinator, record.session_id, record) is not None):
            out.append(HOLDS_GRANT.format(name=party.name))
        if any(key in party.ids for key in parks(coordinator, now)):
            out.append(PARKED.format(name=party.name))
        if isinstance(coordinator, Coordinator) and (coordinator.holder in party.ids or (
                record is not None and holder_record(coordinator, (record,)))):
            out.append(COORDINATOR.format(name=party.name))
    if any(_agents_running(record, agents.get(sid)) or pi.live(sid, strict=True) for sid in party.ids):  # Pi run too
        out.append(AGENTS.format(name=party.name))
    return out


def _stuck_holds(target: _Party, sources: list[_Party], refusals: list[str]) -> list[str]:
    """Sources whose stuck hold is carried (spec R15): only while the target has no stuck line, one at most. A hold
    on a party is dissolved (spec M3): it takes no carry slot (T8 review I2)."""
    taken = target.file.status is not None and bool(target.file.status.stuck)
    party_ids = {sid for party in (target, *sources) for sid in party.ids}
    carried: list[str] = []
    for source in sources:
        status = source.file.status
        if status is None or not status.stuck or status.stuck_job is None or status.stuck_on in party_ids:
            continue
        if taken:
            refusals.append(STUCK_HELD.format(name=source.name, job=f'j{status.stuck_job}'))
        else:
            carried.append(source.name)
            taken = True
    return carried


def _git_common(root: Path) -> Path | None:
    """A repository's git common dir, read without git: its `.git` folder, else what its `.git` file names (a linked
    worktree's commondir, else that folder: a submodule's). None: no `.git` there. Raises OSError or ValueError for
    a `.git` that leads to no folder."""
    marker = root / '.git'
    if marker.is_dir():
        return marker
    if not marker.exists():
        return None
    line = marker.read_text(encoding='utf-8').strip()
    if not line.startswith('gitdir:'):
        raise ValueError(f'{marker.as_posix()} names no git folder')
    admin = root / line.removeprefix('gitdir:').strip()
    pointer = admin / 'commondir'
    common = Path(os.path.normpath(admin / pointer.read_text(encoding='utf-8').strip())) if pointer.is_file() else admin
    if not common.is_dir():
        raise FileNotFoundError(f'{marker.as_posix()} leads to no folder: {common.as_posix()}')
    return common


def _open_batches(project: Path) -> list[str]:
    """IN_BATCH per repository in scope (board root, inner repositories) with an open batch, once per git folder (a
    linked worktree shares its repository's). Fails closed (review m4): a `.git` or record that cannot be read counts
    as open (Rev 2.1: batch records hold no session, so any open one refuses)."""
    out: list[str] = []
    seen: set[str] = set()
    for root in _scope(project):
        try:
            common = _git_common(root)
            if common is None or _real(common) in seen:
                continue
            seen.add(_real(common))
            found = read_record(common) is not None
        except (OSError, ValueError, LandError):  # UnicodeDecodeError is a ValueError
            found = True
        if found:
            out.append(IN_BATCH.format(repository=root.as_posix()))
    return out


def _named_only(names: Iterable[str], ids: Iterable[str]) -> list[str]:
    """`names` less any that is the start of one of `ids` (casefold): an untitled session shows so, and an id's start is
    never a name (T1-M5, T8 m9, final review I1). The one filter for retired names, the files and the note."""
    starts = {sid[:8].casefold() for sid in ids if sid}
    return [name for name in names if name.strip().casefold() not in starts]


def merged_note(base: str | None, names: list[str]) -> str:
    """The target's note after the merge (spec M4): `base` with ` (was A, B)` unless it holds that already; `base`
    alone for no names."""
    if not names:
        return (base or '').strip()
    suffix = f'(was {", ".join(names)})'
    text = (base or '').strip()
    if suffix in text:
        return text
    return f'{text} {suffix}' if text else suffix


def _counts(conn: store.Connection, rows: Iterable[int]) -> dict:
    """Per party: open jobs (`closed_at IS NULL`) by origin, and open asks (spec M10)."""
    counts: dict[str, dict[str, int]] = {}
    with store.classified(conn.path):
        for row in rows:
            found = {item['origin']: item['n'] for item in conn.execute(
                'SELECT origin, COUNT(*) AS n FROM jobs WHERE owner = ? AND closed_at IS NULL GROUP BY origin '
                'ORDER BY origin', (row,))}
            found['asks'] = conn.execute('SELECT COUNT(*) FROM asks WHERE session = ?', (row,)).fetchone()[0]
            counts[str(row)] = found
    return counts


def _handoff(config: Path, ids: Iterable[str]) -> str | None:
    paths = (folder / 'handoff.md' for sid in ids for folder in handoff_folders(config, sid))
    return next((path.as_posix() for path in paths if path.is_file()), None)


def _extra(conn: store.Connection, row: int) -> tuple[dict | None, bool]:
    """A sessions row's extra fields (stored in the record, spec M3) and whether its key flag is on."""
    with store.classified(conn.path):
        found = conn.execute('SELECT extra, key_flag FROM sessions WHERE id = ?', (row,)).fetchone()
    try:
        extra = json.loads(found['extra']) if found is not None and found['extra'] else None
    except ValueError:
        extra = None
    return (extra if isinstance(extra, dict) else None), found is not None and found['key_flag'] == 1


def _source_record(config: Path, source: _Party, extra: dict | None) -> dict:
    """The merge record's entry for a source (store `sources[*]`); `ask_map` filled by the fold on a real clash."""
    status, wait = source.file.status, source.file.waiting
    own = [source.file.session_id, *source.file.former_ids]
    return {'ids': own, 'old_id': source.row, 'name': source.name, 'registered': source.file.name,
            'note': source.file.note,
            'wait': None if wait is None else {'on': wait.on_name, 'onId': wait.on_id, 'job': wait.job,
                                               'then': wait.then, 'since': wait.since},
            'doing': status.doing if status else '', 'stuck': status.stuck if status else '',
            'stuck_job': status.stuck_job if status else None, 'extra': extra, 'ask_map': {},
            'handoff': _handoff(config, own)}


def _row_names(conn: store.Connection, directory: Directory) -> dict[int, str]:
    with store.classified(conn.path):
        rows = conn.execute('SELECT id, conversation_id, name FROM sessions').fetchall()
    return {row['id']: directory.display.get(directory.aliases.get(row['conversation_id'], row['conversation_id']))
            or row['name'] or row['conversation_id'][:8] for row in rows}  # display lacks a merged leftover (m5)


def _wait_lines(conn: store.Connection, target: _Party, sources: list[_Party], new_name: str,
                others: Mapping[int, str]) -> tuple[list[str], int | None]:
    """Waits and stuck lines (spec M3, R14, R15): between parties dissolved, the target named NEW as the fold names
    it (T8-m12); a non-party's on a source -> NEW; a source's own on a non-party carried when the target has none,
    else stored. Also the row of the source whose wait is carried, None for none: the one decision apply folds by
    (`fold_source`'s carry_wait, T8 review I1)."""
    rows = {party.row: party for party in (target, *sources)}
    by_id = {sid: party for party in rows.values() for sid in party.ids}
    lines: list[str] = []
    carried = target.file.waiting is not None
    carried_row: int | None = None
    with store.classified(conn.path):
        waits = conn.execute('SELECT session, on_session, on_id, on_name FROM waits ORDER BY session').fetchall()
        stuck = conn.execute("SELECT session, stuck_on FROM statuses WHERE stuck != '' AND stuck_on IS NOT NULL "
                             'ORDER BY session').fetchall()
    for wait in waits:
        waiter, on = rows.get(wait['session']), rows.get(wait['on_session']) or by_id.get(wait['on_id'])
        if waiter is not None and on is not None and waiter is not on:
            lines.append(DISSOLVED.format(name=new_name if on is target else on.name))
        elif waiter is None and on is not None and on is not target:
            lines.append(f"{others.get(wait['session'], '?')}'s wait on {on.name} -> {new_name}")
        elif waiter is not None and waiter is not target and on is None:
            lines.append(f"{waiter.name}'s wait on {wait['on_name']}: "
                         f"{'stored in the record' if carried else 'carried'}")
            carried_row = carried_row if carried else waiter.row
            carried = True
    for line in stuck:
        holder, on = rows.get(line['session']), by_id.get(line['stuck_on'])
        if holder is not None and on is not None and holder is not on:
            lines.append(DISSOLVED.format(name=new_name if on is target else on.name))
        elif holder is None and on is not None and on is not target:
            lines.append(f"{others.get(line['session'], '?')}'s stuck line on {on.name} -> {new_name}")
    return lines, carried_row


def _reference_lines(conn: store.Connection, directory: Directory, coordinator: CoordinatorRecord | None,
                     target: _Party, sources: list[_Party], new_name: str, stuck_carried: list[str],
                     flags: Mapping[int, bool]) -> tuple[list[str], int | None]:
    """Spec M3's reference table as this merge applies it, in a fixed order (the plan id covers it); and the row of
    the source whose wait is carried (`_wait_lines`)."""
    lines: list[str] = []
    parties = {party.row: party for party in (target, *sources)}
    marks = ', '.join('?' * len(parties))
    taken = {item.id for item in target.file.asks}
    last = store.last_ask_id(conn)
    with store.classified(conn.path):
        for source in sources:
            jobs = conn.execute('SELECT id, current, closed_at FROM jobs WHERE owner = ? ORDER BY id',
                                (source.row,)).fetchall()
            open_ids = [f"j{job['id']}" for job in jobs if job['closed_at'] is None]
            lines.append(f'{source.name} -> {new_name}: open jobs {", ".join(open_ids) or "none"}; closed jobs left '
                         f'as history: {len(jobs) - len(open_ids)}')
            lines += [f"{source.name}: current job j{job['id']} set aside" for job in jobs
                      if job['current'] and job['closed_at'] is None]
            asks = sorted(item.id for item in source.file.asks)  # as fold_source counts, in this order (T8 m5)
            kept = [number for number in asks if number not in taken]
            renumbered = [(old, last + place) for place, old in enumerate([n for n in asks if n in taken], 1)]
            last += len(renumbered)
            taken.update(kept, (new for _, new in renumbered))
            if kept:
                waiting = {item.id for item in asks_on_user(source.file.asks)}
                lines.append(ASKS_KEPT.format(source=source.name, count=len(kept), ids=', '.join(map(str, kept)),
                                              open=sum(number in waiting for number in kept)))
            lines += [RENUMBERED.format(source=source.name, old=old, new=new) for old, new in renumbered]
            status = source.file.status
            if status is not None and (status.doing or status.stuck):
                lines.append(f'{source.name}: doing and stuck lines stored in the record')
            if source.name in stuck_carried and status is not None:
                lines.append(f'{source.name}: its stuck hold on j{status.stuck_job} carried')
            if flags.get(source.row) and not flags.get(target.row):
                lines.append(f'{source.name}: key flag carried')
            lines += [f"project {project['name']}: lead {source.name} -> {new_name}" for project in conn.execute(
                'SELECT name FROM projects WHERE lead = ? ORDER BY id', (source.row,))]
        handovers = conn.execute(f'SELECT id, owner, origin_from FROM jobs WHERE closed_at IS NULL AND owner IN '
                                 f'({marks}) AND origin_from IN ({marks}) AND origin_from != owner ORDER BY id',
                                 (*parties, *parties)).fetchall()
    lines += [f"j{job['id']}: handover from {parties[job['origin_from']].name} to {parties[job['owner']].name} kept"
              for job in handovers]
    waits, carried = _wait_lines(conn, target, sources, new_name, _row_names(conn, directory))
    lines += waits
    by_id = {sid: source for source in sources for sid in source.ids}
    lines += [f"plan item {item['id']} of {by_id[item['sessionId']].name} -> {new_name}"
              for item in (plan_items(coordinator.data) if coordinator is not None else ())
              if item['sessionId'] in by_id]
    return lines, carried


def _recorded(source: dict) -> list[str]:
    return [text for text in (source.get('name'), source.get('registered')) if isinstance(text, str)]


def _record_names(records: list[store.MergeRecord], text: str, retired: Mapping[str, object]) -> SourceNames:
    """An already merged source's names and ids (re-run path), from the newest of the target's `records` holding it:
    by a recorded name, else by the start of one of its ids. In none: `text` alone when it is a retired name; the
    start of an id is never a name (review m1)."""
    fold = text.strip().casefold()
    sources = [source for record in reversed(records) for source in record.sources]
    found = next((source for source in sources if fold in {name.casefold() for name in _recorded(source)}), None)
    if found is None and len(fold) >= 8:  # the resolver's least id start (`_retired`)
        found = next((source for source in sources if any(
            isinstance(sid, str) and sid.casefold().startswith(fold) for sid in source.get('ids') or ())), None)
    if found is None:
        return SourceNames((text,) if fold in retired else (), ())
    return SourceNames(tuple(_distinct(_recorded(found))), tuple(found.get('ids') or ()))


def _left_names(directory: Directory, files: Mapping[str, SessionFile], skip: set[str], sources: list[SourceNames],
                new_name: str) -> tuple[list[SourceNames], list[str]]:
    """Each source's names less those a session with a file carries, `skip`'s ids aside (spec R12: such a name is
    that session's), and the retired names to record: those less NEW. Both paths, the file planner and the record
    alike (review I1, m1). The file planner keeps NEW: its lines already hold it, and the receiving space is the
    target's only while NEW counts as a source's name (`_merged_spaces`)."""
    carried = _carried(directory, files, skip)
    left = [dataclasses.replace(source, names=tuple(name for name in _distinct(source.names)
                                                    if name.casefold() not in carried)) for source in sources]
    names = _distinct(name for source in left for name in source.names)
    return left, [name for name in names if name.casefold() != new_name.casefold()]


def plan_merge(caller: Caller, env: Mapping[str, str], now: datetime, sources: list[str], new_name: str | None,
               note: str | None, space: str | None, directory: Directory | None = None) -> MergePlan:
    """Every change merging `sources` into the caller would make, and every refusal standing against it (spec M1-M4,
    M7, M10). Reads only. Inside a claimed write transaction it reads that transaction's rows. ValueError on no
    source: the parser requires `--from` (task 6), so none is a caller's mistake, never a user's (review m3).
    `directory`: one the caller read and shows beside the plan (the dry run's tabs), else read here."""
    if not sources:
        raise ValueError('plan_merge needs at least one source')
    config = config_root(env)
    if directory is None:
        directory = build_directory(config, env, now, state_of=process_state, caller=caller)
    files = load_session_files(caller.root)
    seated = project_seat(caller.root)
    coordinator = seated.record if seated is not None else None
    plan = MergePlan(caller=caller, target_id=0, target_name='', new_name=(new_name or '').strip(), sources=[],
                     already_merged=[], refusals=[], reference_lines=[], counts={}, names=[], note='',
                     files=FilePlan([], [], [], []), plan_id='', space=space)
    mine, _ = _mine(caller, files)
    tab = directory.merged.ids.get(caller.session_id) or (directory.merged.ids.get(mine.session_id) if mine else None)
    source_names: list[SourceNames] = []
    with _reading(caller.root) as conn:
        row = store.key_of(conn, mine.session_id) if conn is not None and mine is not None else None
        if tab is not None or conn is None or mine is None or row is None:
            plan.refusals.append(MERGED_TAB.format(target=_shown(directory, tab)) if tab is not None else NO_RECORD)
            plan.plan_id = plan_id_of(plan)
            return plan
        transcript = find_transcript(config, caller.session_id)
        title = read_title(transcript, caller.session_id) if transcript else None
        target = _Party(title or mine.name or caller.session_id[:8], row,
                        _ids(directory, [caller.session_id, mine.session_id, *mine.former_ids]), mine, caller.own)
        plan.target_id, plan.target_name = row, target.name
        live, plan.already_merged, other = _resolve_sources(directory, files, sources, target.ids, plan.refusals,
                                                              plan.tabs)
        parties: list[_Party] = []
        for who in live:
            file, found = files.get(who.session_id), store.key_of(conn, who.session_id)
            if file is None or found is None:
                plan.refusals.append(NO_SOURCE_RECORD.format(name=who.name))
                continue
            parties.append(_Party(who.name, found, _ids(directory, [file.session_id, *file.former_ids]), file, None))
        if other and plan.already_merged:  # whatever else refuses: one round names every name to drop (m2)
            plan.refusals += [MIXED.format(name=name) for name in plan.already_merged]
        if plan.already_merged and not live:  # the re-run path (Rev 2.1): files only, names from the records
            from sessions_merge_back import open_records  # call time: it imports the fold, which imports this file
            records = [record for record in open_records(conn) if record.target == row]
            recorded = records[-1].new_name if records else ''
            if recorded and plan.new_name and plan.new_name.casefold() != recorded.casefold():
                plan.refusals.append(RERUN_NAME.format(new=recorded))  # files only: the record's name (Minor 4)
            plan.new_name = recorded or plan.new_name or title or ''
            source_names = [_record_names(records, text, directory.merged.names) for text in plan.already_merged]
            plan.note = mine.note or ''
        else:
            plan.new_name = plan.new_name or title or ''
            carried = _check(plan, conn, directory, files, coordinator, target, parties, note, now, env)
            plan.sources = [SourcePlan(Who(party.name, party.file.session_id), party.row,
                                       _source_record(config, party, _extra(conn, party.row)[0]),
                                       party.row == carried)
                            for party in parties]
            source_names = [SourceNames((party.name, party.file.name or ''), tuple(source.record['ids']))
                            for party, source in zip(parties, plan.sources)]
        ids = [*target.ids, *(sid for source in source_names for sid in source.ids)]
        source_names = [dataclasses.replace(source, names=tuple(_named_only(source.names, ids)))
                        for source in source_names]
        source_names, plan.names = _left_names(directory, files, {sid for party in parties for sid in party.ids},
                                               source_names, plan.new_name)
        target_name = next(iter(_named_only([target.name], ids)), '')  # the dry run still shows the id's start
        role_names = work.building_names(conn, [target_name, plan.new_name, *(name for source in source_names
                                                                              for name in source.names)])
    plan.refusals += _open_batches(caller.root)
    if plan.new_name:
        plan.files = plan_files(caller.root, config, target_name, source_names, plan.new_name, space, role_names)
        plan.refusals += plan.files.refusals
    plan.plan_id = plan_id_of(plan)
    return plan


def _check(plan: MergePlan, conn: store.Connection, directory: Directory, files: Mapping[str, SessionFile],
           coordinator: CoordinatorRecord | None, target: _Party, sources: list[_Party], note: str | None,
           now: datetime, env: Mapping[str, str]) -> int | None:
    """The live path: NEW, every party's refusals, the note, counts and reference lines. Returns the row of the
    source whose wait is carried, None for none."""
    source_ids = {sid for source in sources for sid in source.ids}
    if not plan.new_name:
        plan.refusals.append(NAME_NEEDED)
    elif plan.new_name.casefold() in _carried(directory, files, source_ids | set(target.ids)):
        plan.refusals.append(NAME_TAKEN.format(new=plan.new_name))
    with store.classified(conn.path):
        agents = store.agents_counts(conn)
    pi = pi_snapshot(env)  # j240: the Pi runs, read once for the plan
    for party in (target, *sources):
        plan.refusals += _party_refusals(party, coordinator, agents, now, pi)
    parties = (target, *sources)
    if (two_roles := work.join_refusal(conn, [party.row for party in parties],
                                       [party.row for party in parties if party.record is None])) is not None:
        plan.refusals.append(two_roles)
    if (moved_on := standby.join_refusal(conn, target.row, [source.row for source in sources])) is not None:
        plan.refusals.append(moved_on)
    asked = parties if moved_on is None else sources  # the target's own refusal is said already
    if (mixed := standby.other_tool_refusal(conn, [party.row for party in asked])) is not None:
        plan.refusals.append(mixed)
    stuck_carried = _stuck_holds(target, sources, plan.refusals)
    if note is None and any(source.file.note for source in sources):
        plan.refusals.append(NOTE_NEEDED)
    plan.note = merged_note(note if note is not None else target.file.note,
                            _named_only([source.name for source in sources], [*target.ids, *source_ids]))
    if len(plan.note) > NOTE_MAX:
        plan.refusals.append(NOTE_LONG.format(length=len(plan.note)))
    plan.counts = _counts(conn, [target.row, *(source.row for source in sources)])
    flags = {party.row: _extra(conn, party.row)[1] for party in (target, *sources)}
    plan.reference_lines, carried = _reference_lines(conn, directory, coordinator, target, sources, plan.new_name,
                                                     stuck_carried, flags)
    moving = [(source.row, source.name) for source in sources]
    plan.reference_lines += standby.membership_lines(conn, target.row, moving, plan.new_name)
    plan.same_names = same_name_lines(conn, [*(party.name for party in parties), plan.new_name])
    return carried

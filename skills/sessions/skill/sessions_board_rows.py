"""The rows of the text board that both its pages print: each session's, by space and opener, and the places held idle.
Part of sessions.py, one module per area."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import datetime
from pathlib import Path

import sessions_notes  # beside this script: unread notes per session
from sessions_advance import not_offered, place_holders
from sessions_agreement import _agreement_owner, project_spaces, space_of
from sessions_ask_items import asks_on_user
from sessions_background import is_working
from sessions_base import _age, BOARD_NEXT_MAX, _plural, Record, _stamp
from sessions_board_activity import _asks_of, _stale, _stuck_on_user, _unchecked, quiet_since
from sessions_board_text import (_ask_has_stuck, ask_of_the_user, _board_details, _board_state, _doing_with_handle,
    _queued_text, _repeats_wait, _stuck_line, _with_handles)
from sessions_coordination import CoordinatorRecord, _queued_of
from sessions_day import _clearance_of
from sessions_directory import Caller, Directory, Dormant, outside_stand_ins, Row
from sessions_files import SessionFile
from sessions_harness import session_word
from sessions_listing import former_names
from sessions_nesting import nested_lines, read_openings
from sessions_park import park_of
from sessions_reopen import reopen_failed, reopen_reasons
from sessions_role_standby import chat_roles
from sessions_when import when_text
from sessions_workload import NO_WORK, open_me, open_me_text, ready_text, reopen_failed_text, Work


def board_rows(directory: Directory, holder: Record | None) -> list[Row]:
    """The running sessions with a row of their own: not a Claude coordinator, which is the header, nor an empty tab."""
    return [row for row in directory.running
            if (holder is None or row.session_id != holder.session_id) and not row.empty]


def session_rows(root: Path, project: Path, directory: Directory, files: Mapping[str, SessionFile],
                 coordinator: CoordinatorRecord | None, holder: Record | None, works: Mapping[str, Work],
                 now: datetime, rows: Collection[Row], unseen: Collection[Row] = (),
                 closing: Collection[str] = (), with_steps: bool = True) -> list[str]:
    """Every session's lines, running (`rows`) and closed, by space, a child under its opener. `closing`: the ids marked
    `auto close`. `with_steps`: name the commands that clear a lost one, a Claude coordinator's alone, and give each
    ask as the user reads it; else as ask_of_the_user."""
    lines: list[str] = []
    owner = _agreement_owner(project)
    failed = reopen_failed(project, now)
    refused = reopen_reasons(root, project, now)  # a lapsed claim with none says so
    unread = sessions_notes.unread_counts(project, directory, files)  # never work, never ready
    gone = [(entry, block) for entry in directory.dormant
            if (block := sessions_notes.closed_block(entry.name or entry.short_id, _board_gone_lines(
                entry, coordinator, files, works.get(entry.session_id, NO_WORK), entry.session_id in failed,
                refused.get(entry.session_id), with_steps), unread.get(entry.session_id, 0)))]
    gone += [(entry, block) for entry in directory.old  # notes on every closed session, as closedBars (M-T7-6)
             if (block := sessions_notes.closed_block(entry.name or entry.short_id, [],
                                                      unread.get(entry.session_id, 0)))]
    openings = read_openings(project, now, directory.aliases)  # a child's lines directly under its parent's
    spaces, roles_of = project_spaces(project), chat_roles(project, directory.files)
    unoffered = not_offered(coordinator, directory, holder.pid if holder is not None else None, project,
                            now, works) if coordinator is not None else {}
    shown = {row.session_id: _board_row_lines(row, coordinator, directory.files.get(row.session_id), now, owner,
                                              directory, works.get(row.session_id, NO_WORK), row.session_id in closing,
                                              unoffered.get(row.session_id), row in unseen, with_steps)
             + sessions_notes.board_lines(unread.get(row.session_id, 0)) for row in rows}
    if not spaces.spaces:
        lines += nested_lines(openings, [(row.session_id, shown[row.session_id]) for row in rows]
                              + [(entry.session_id, block) for entry, block in gone], openings.unstarted,
                              with_steps)
    else:  # each space in the agreement's order, then the sessions in none
        for label in [space.name for space in spaces.spaces] + [None]:
            members = [row for row in rows if space_of(spaces, row.name, roles_of(row.session_id)) == label]
            closed = [(entry.session_id, block) for entry, block in gone
                      if space_of(spaces, entry.name, roles_of(entry.session_id)) == label]
            unstarted = [row for row in openings.unstarted if space_of(spaces, row.name) == label]
            if not members and not closed and not unstarted:
                continue
            unknown = sum(1 for row in members if _unchecked(row))  # T2: neither busy nor idle
            busy = sum(1 for row in members if is_working(row) and not _unchecked(row))
            waiting = sum(1 for row in members if _asks_of(directory.files.get(row.session_id))
                          or row.status.startswith('waiting')  # unknown too: its record may hold a prompt
                          or _stuck_on_user(directory.files.get(row.session_id)))
            counts = ([f'{busy} busy'] if busy else []) + ([f'{unknown} unknown'] if unknown else []) + (
                [f'{waiting} wait{"s" if waiting == 1 else ""} on the user'] if waiting else [])
            lines.append(f'[{label or "No space"}] {len(members)} running'
                         + (': ' + ', '.join(counts) if counts else ''))
            lines += nested_lines(openings, [(row.session_id, shown[row.session_id]) for row in members] + closed,
                                  unstarted, with_steps)
    return lines


def idle_place_lines(coordinator: CoordinatorRecord, directory: Directory, holder: Record | None, caller: Caller,
                     now: datetime, env: Mapping[str, str] | None, files: Mapping[str, SessionFile],
                     works: Mapping[str, Work]) -> list[str]:
    """A place held idle while another waits for one, and the release that frees it."""
    lines: list[str] = []
    by_id = {row.session_id: row for row in [*directory.running, *outside_stand_ins(directory)]}  # B3a-M4, Pi D7
    for session_id, idle in place_holders(coordinator, directory, holder, caller, now, env, files,
                                          works).items():
        holder_row = by_id[session_id]  # name in prose above; the command a bare name, else its id key
        lines += [f'{holder_row.name or holder_row.short_id} cleared and idle {idle} min, holding a place; this '
                  f'frees it:', f'  grant {session_word(holder_row.name, session_id, directory, files)} --count 0']
    return lines


def _board_row_lines(row: Row, coordinator: CoordinatorRecord | None, file: SessionFile | None, now: datetime,
                     owner: str, directory: Directory, work: Work, closing: bool = False,
                     unoffered: str | None = None, unseen: bool = False, with_steps: bool = True) -> list[str]:
    """A running session on the board: its state, ready count (`N ready[, passed over Nh]`: the coordinator's order;
    `, not offered: <why>`: advance's reason it would not offer that work), `auto close`
    (`closing`) and status line, next tasks, park, clearance, stuck line and details. `with_steps`:
    session_rows'."""
    lines = []
    status = file.status if file is not None else None
    name = (row.name or row.short_id) + former_names(directory, row.session_id)  # `(was A, B)`
    state = _board_state(row, now, unseen, quiet_since(row, now, directory.saved_agents.get(row.session_id),
                                                       directory.pi.live(row.session_id)))
    ready = f'; {ready_text(work)}' if work.ready else ''  # in the parentheses: a long doing is cut, never this
    if work.ready and unoffered is not None and unoffered not in ('busy', 'cleared', 'parked') \
            and not unoffered.startswith('waiting'):  # the row shows these already
        ready += f', not offered: {unoffered}'
    ready += f'; {work.to_triage} to triage' if work.to_triage else ''
    ready += '; auto close' if closing else ''
    if status is None:
        lines.append(f'{name} ({state}; no status{ready})')
    else:
        stale = ', may be out of date' if _stale(row, status, now) else ''
        doing = status.doing or 'nothing'
        if status.doing and file is not None and file.current_job is not None:
            doing = _doing_with_handle(status.doing, file.current_job)  # R48: a granted handle stays in sight
        lines.append(f'{name} ({state}; status {_age(status.at, now)} old{stale}{ready}): {doing}')
        if status.next:
            lines.append('  next: ' + '; '.join(_with_handles(status, file)[:BOARD_NEXT_MAX]))
    park = park_of(coordinator, row.session_id, file, now)
    if park is not None:
        until = f', until {when_text(_stamp(park.until), now)}' if park.until is not None else ''
        lines.append(f'  parked: {park.reason} (by {park.by} since {when_text(_stamp(park.since), now)}{until})')
    grant, left = _clearance_of(coordinator, row, file) if coordinator is not None else (None, 0)
    if grant is not None:
        lines.append(f'  cleared: {left} of {grant.count} left ({grant.tasks})')
    if status is not None and status.stuck and not _repeats_wait(status, file) \
            and not _ask_has_stuck(status, file.asks if file is not None else ()):
        lines.append(_stuck_line(status, owner, directory, file.asks if file is not None else ()))
    return lines + _board_details(file, _queued_of(coordinator, row.session_id, file), with_steps)


def _board_gone_lines(entry: Dormant, coordinator: CoordinatorRecord | None, files: Mapping[str, SessionFile],
                      work: Work, did_not_start: bool = False, why: str | None = None,
                      with_steps: bool = True) -> list[str]:
    """A closed session on the board: its transcript gone -> its line as before
    (`recover-prompt` brings it back); ready work -> `open me`; work, none ready -> a quiet `closed, N held`; no work
    -> no line. Unanswered asks under it as `asks you` (they wait on the user: never open me). `why`: the
    extension's reason a reopen did not start: its did-not-start line from the first refusal. `with_steps`:
    session_rows'."""
    file = files.get(entry.session_id)
    if file is None:
        return []
    asks = [f'  asks you: {item.why}' if with_steps else ask_of_the_user(item) for item in asks_on_user(file.asks)]
    if entry.transcript_gone:
        lost = 'transcript gone' + (': recover-prompt' if with_steps else '')
        if work.to_triage or work.folded:
            # No per-title fold map here. open_jobs includes tags, excludes folds and answered asks.
            counts = [f'{work.to_triage} to triage'] if work.to_triage else []
            if work.folded:
                counts.append(f'{work.folded} folded')
            lines = [f'not running: {entry.name or entry.short_id}', f'  {lost}',
                     '  ' + ', '.join(counts)]
            if work.open_jobs > work.to_triage:
                lines.append('  ' + _plural(work.open_jobs - work.to_triage, 'other job'))
            if file.status is not None:
                lines.append(f'  status: {file.status.doing or "nothing"}')
            return lines + asks
        queued = _queued_of(coordinator, entry.session_id, file)
        parts = ([lost]
                 + ([f'{len(file.backlog)} open: ' + '; '.join(item.job for item in file.backlog)]
                    if file.backlog else [])
                 + ([f'{len(queued)} queued: ' + '; '.join(map(_queued_text, queued))] if queued else [])
                 + ([f'status: {file.status.doing or "nothing"}'] if file.status is not None else []))
        return [f'not running: {entry.name or entry.short_id} ({"; ".join(parts)})'] + asks
    name = entry.name or entry.short_id
    shown = f'{name} (coordinator)' if entry.coordinator else name
    if open_me(work, entry.transcript_gone):
        return [reopen_failed_text(name, why) if did_not_start or why
                else open_me_text(name, work, entry.coordinator)] + asks
    if work.work or work.to_triage:  # tagged jobs alone: `closed, N to triage`, never open me
        parts = [_kept_text(work)] if work.work else []
        parts += [f'{work.to_triage} to triage'] if work.to_triage else []
        return [f'{shown}: closed, ' + ', '.join(parts)] + asks
    return [f'{shown}: closed'] + asks if asks else []


def _kept_text(work: Work) -> str:
    """Why a closed chat with work is no `open me`: on standby nothing holds its own jobs, a person opens the chat."""
    if work.parked:
        return 'parked'
    if not work.standby:
        return f'{work.work} held'
    own = work.open_jobs - work.to_triage
    return 'on standby' + (f", {_plural(own, 'job')} of its own" if own else '')

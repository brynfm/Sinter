"""The board (text and JSON), close-ask.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import json
import math
import os
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_gh_closed  # beside this script: asks for closed GitHub issues clear (j189)
import sessions_machine  # beside this script: the machine record and warning (j497)
import sessions_msg_trust  # beside this script: the Codex trust switch's line (j686)
import sessions_notes  # beside this script: unread notes per session, refused messages (j478)
import sessions_owner  # beside this script: close-ask on a closed session (j478 F5)
from sessions_when import when_text  # beside this script: a park or pause stamp's date when not today (j478 F4)
import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_relayed  # beside this script: the coordinator's relayed answers, kept until seen (j377 G10)
import sessions_role_lines  # j529 D4: each role's seat, members and how they continue it
import sessions_halt  # beside this script: the user's stop, pause or wrap-up (j765)
from sessions_hosting import brief_lines as hosting_lines  # j780: the brief's platform lines
from sessions_place_full import brief_line as place_full_line  # j791: the brief's place-full measurement
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_user_view  # S2 D5: the user's view needs a walk with no harness on it
from sessions_base import (
    ACTIVE_MINUTES, _age, ASK_NOW_SLACK, ASKS_NUDGE, ASKS_WALK, BOARD_CLOSED_MAX, BOARD_LINE_MAX, BOARD_NEXT_MAX, CHEAP_CONTEXT, CLEARED_STUCK_HOURS, _clock,
    CLOSE_FILE, CLOSE_IDLE_MINUTES, FILES_DIR, OPENED_FILE, REOPEN_WAIT_MINUTES, USER_QUIET_MINUTES,
    _cut, FRESH_START_SECONDS, HANDOVER_STUCK_HOURS, HERE_PART_MAX, NOT_RUNNING_DAYS, NOT_SET_UP, notebook_line, STUCK_OVERDUE_TIMES, WAIT_STUCK_HOURS,
    _parse_moment, _parse_stamp, _plural, _text, grant_job_ids, LINE_MAX,
    process_state, Queued, Record, Refusal, ROADMAP_DATA_FILE, ROADMAP_FOLDER,
    STALE_GAP_MINUTES, STALE_MINUTES, _stamp, State, _stuck_kind, WARM_MINUTES)
from sessions_files import (
    agents_running as _agents_running, load_session_files, project_agents, project_gates, project_limits, project_usage,
    _reading, SessionFile, Status, write_atomic)
from sessions_ask_items import (
    answered_stuck, Ask, ask_repeats_stuck, asks_on_user, DIALOG_MARK, group_asks, stuck_on_user)
from sessions_agreement import _agreement_owner, project_spaces, space_of
from sessions_coordination import (_budget, _budget_data, Coordinator, grant_for, holder_record,
    holder_running, plan_items, plan_line, _spent_text, project_coordinator, _queued_of, _today_start, _tomorrow)
from sessions_background import is_working
from sessions_directory import (build_directory, Caller, _coordinator_instructions, Directory, Dormant,
    find_caller, _holder_name, outside_stand_ins, _owner_name, Row)
from sessions_listing import _columns, former_names
from sessions_harness import session_word
from sessions_resolve import resolve_session
from sessions_merge_proof import BOARD_ORPHANS, board_orphans
from sessions_merge_suggest import brief_line as merge_brief_line
from sessions_ready import candidates_line  # j387 R13: the coordinator's brief
from sessions_project_commands import (_link_facts, _link_tags, _namer, _project_data, PROJECT_HISTORY_BOARD,
    _project_order, _project_text_line, _project_view)
from sessions_external import _one_line, BOARD_MORE, board_line, BOARD_SHOWN, frame_external
from sessions_work import _job_line, _job_progress, _job_sender, _job_title, _job_waiting, sender_line
from sessions_stale import _reached_finish, stale_jobs
from sessions_jobs import fact_tags
from sessions_progress import PlanProgress
from sessions_setup import read_settings
from sessions_mode import ATTENDED, read_day_start, read_mode
from sessions_claude_md import mode_label
from sessions_accounts import accounts_path, board_entries, load as load_accounts
from sessions_level import add_levels
from sessions_other_usage import board_other_tools
from sessions_state import env_value, state_dir
from sessions_fable import board_guard, board_marks
from sessions_pace import places_now
from sessions_park import Park, park_of
from sessions_spend import spend_advice
from sessions_raised import raised_data, start_refresh_when_due
from sessions_sinter_update import update_notice
from sessions_remote import _name as _asker_name, read_remote
import sessions_tokens  # the token view's summary (j743): read from its store, never a scan
from sessions_nesting import nested_lines, read_openings, unstarted_data  # j404: opened sessions under their parent
from sessions_pi_board import PiSnapshot, pi_snapshot
from sessions_outside_rows import AG_HEADING, ag_cells, ag_item
from sessions_chat_view import as_json as chat_as_json, chat_views
from sessions_board_outside import codex_items, codex_members, codex_places, pi_block, pi_items, pi_roles, pi_tip_lines
from sessions_day import (machine_counts, outside_places, _clearance_of, past_share, _place, _place_name, _releases,
                          _spoken, _started_today, weighted_used, _working)
from sessions_reopen import _dashboard_json, reopen_failed, reopen_pending, reopen_reasons
from sessions_advance import _hand_releases, not_offered, place_holders, plan_not_running, _room
from sessions_seen import read_seen
from sessions_workload import (NO_WORK, _ids_of, open_me, open_me_text, ready_text, reopen_failed_text, session_work,
                               top_data, triage_due, triage_stamp, triage_text, Work)

# Re-export the moved names for existing board callers, including the roadmap and exports.
import sessions_board_jobs
from sessions_board_jobs import BOARD_STAGES, _publishable_job
from sessions_board_activity import (_warm_deadline, _unchecked, _stale, _stuck_on_name, GRANT_HANDLE, StuckWork,
    _stuck_job_view, _stuck_work, _stuck_on_user, _asks_of, _file_status, _closed_on_board, finished_unseen, CloseFacts,
    _ms, _whole_ms, close_facts_of, coordinator_opened, used_lately, close_by_coordinator, _minutes_since,
    _day_done_and_running)
from sessions_board_views import (_queued_data, _closed_triage, _BoardTitles, _shown_asks, _shown_of, _same_as,
    _ask_summary, _ask_nudge, _asks_data, _wait_data, AUTO_WINDOW_TOKENS, _context_cap, _tokens_summary, _typed,
    _strings, _tests_view, _refuse_constant, _roadmap_at, _names_of, _passed_data, _park_data)
from sessions_board_text import (_board_state, _doing_with_handle, _board_standing, _board_details, _queued_text,
    _day_line, _stuck_line, _ask_has_stuck, _repeats_wait, _outside_lines, _stuck_mark, _stuck_lines, _triage_lines,
    _with_handles, _old_gone_line, _questions_lines, _here_part, _here_line)


def _sees_outside(caller: Caller, holder: Record | None) -> bool:
    """Who the board shows uncleared outside work to (j58 T5): the coordinator, who clears it, and the user (S2 D5:
    no session in the env and no harness on the process walk: a terminal, the dashboard). An ordinary session sees
    none: not its work until cleared. A non-Claude harness's caller none, whatever session id its env carries."""
    if caller.session_unproven:  # j676: an env id not bound to the process above is neither the user nor a session
        return False
    walk = sessions_user_view.process_walk()
    if sessions_user_view.non_claude_walk(walk):
        return False
    if not caller.session_id:
        return sessions_user_view.is_user_view(caller.session_id, walk)
    return holder is not None and caller.own is not None and holder.pid == caller.own.pid


def _outside_waiting(root: Path, project: Path, directory: Directory) -> tuple[list[dict], int]:
    """Uncleared open outside jobs, oldest first: the first BOARD_SHOWN as board --json's `outside` (title cleaned,
    unescaped), and how many more."""
    with _reading(project) as conn:
        rows = store.uncleared_externals(conn) if conn is not None else []
    shown = [{'id': row['id'], 'name': _one_line(row['origin_name'] or '') or 'unnamed',
              'session': _one_line(_owner_name(root, directory, row['owner_id']) or row['session_name'] or '')
              or 'a session', 'title': store.title_of(row['title'] or '')} for row in rows[:BOARD_SHOWN]]
    return shown, max(0, len(rows) - BOARD_SHOWN)


# Look up the reader here so callers can supply one transaction for all three job views.
def _board_job_rows(project: Path, now: datetime, directory: Directory) -> tuple[list, list[str]]:
    return sessions_board_jobs.board_job_rows(project, now, directory, _reading)


def format_board(root: Path, caller: Caller, directory: Directory, files: Mapping[str, SessionFile],
                 now: datetime, state_of: Callable[[int, int | None], State] = process_state,
                 brief: bool = False, env: Mapping[str, str] | None = None,
                 relayed: list[sessions_relayed.RelayedAnswer] | None = None) -> str:
    """One compact page about the caller's project for its coordinator: each session's state, status line, open
    requests (their job lines, never their text) and wait. The coordinator's own row is the header, with its own
    stuck line, requests and wait under it. Every line is cut at BOARD_LINE_MAX characters but the header's
    first lines, which may carry a long path. `brief` (j55 D4): the same rows and gone lines; the stuck work and
    the projects at risk as one count line each (none when 0), merge candidates the same for the coordinator
    (j235); no empty-tab line, no Jobs block."""
    coordinator = project_coordinator(caller.root)
    holder = holder_record(coordinator, caller.records, state_of) if coordinator is not None else None
    if coordinator is None:
        who = 'no coordinator'
    else:
        running = holder_running(coordinator, caller.records, state_of)
        who = (f'coordinator {_holder_name(root, coordinator, caller.records)} '
               f'({"running" if running else "not running"})')
    notice = update_notice(os.environ if env is None else env)  # top line, brief too: an update waits
    lines = [notice['line']] if notice is not None else []
    lines.append(f'{caller.root.name or caller.root}: {who}. {now.astimezone().strftime("%Y-%m-%d %H:%M")}.')
    from sessions_trust_check import board_store_lines
    lines.extend(board_store_lines(os.environ if env is None else env, project=caller.root))
    mode = mode_label(caller.root)
    if mode != ATTENDED:  # attended: the header as before (j68 D2)
        day = coordinator.day if coordinator is not None else None
        lines.append(f'mode: {mode} · day: {"auto" if day is not None and day.open and day.auto else "normal"}')
    is_coordinator = holder is not None and caller.own is not None and holder.pid == caller.own.pid
    if is_coordinator:
        lines.append(f'You are the coordinator: your instructions are {_coordinator_instructions()}')
        lines += [line for line in [notebook_line(caller.root)] if line]
    if coordinator is not None:
        lines.append(_day_line(coordinator, directory, holder, files, now, caller.root, env)
                     + (' Remote: on.' if read_remote(caller.root).on else ''))
    machine = _machine(os.environ if env is None else env, caller.root,
                       *machine_counts(coordinator, directory, holder, now), now)
    lines += [machine['line']] if machine is not None else []  # j497: after the Day line
    halt = sessions_halt.current(caller.root)  # j765: a held send leaves this line
    lines += [sessions_halt.held_line(halt)] if halt is not None else []
    head = len(lines)  # these are read whole (a cut path is useless); every line after them is cut
    plan = plan_line(coordinator.data) if coordinator is not None else None
    if plan:  # the day's plan (j549 D5), cut to fit as the lines below
        lines.append(plan)
    owner = _agreement_owner(caller.root)
    job_rows, pi_commits = _board_job_rows(caller.root, now, directory)
    stuck = _stuck_work(coordinator, directory, files, {row['id']: _stuck_job_view(row) for row in job_rows}, now)
    if holder is not None:
        own = directory.files.get(holder.session_id)
        if own is not None and own.status is not None and own.status.stuck and not _repeats_wait(own.status, own) \
                and not _ask_has_stuck(own.status, own.asks):
            lines.append(_stuck_line(own.status, owner, directory, own.asks))
        lines += _board_details(own)
    lines.append('')
    lines += _questions_lines(_ask_summary(directory, _shown_asks(directory), now), now)  # j171 D4: above its rows
    if _sees_outside(caller, holder):  # j58 T5: outside work waiting for the coordinator's clear or drop
        lines += _outside_lines(*_outside_waiting(root, caller.root, directory))
    rows = [row for row in directory.running
            if (holder is None or row.session_id != holder.session_id) and not row.empty]
    empty = sum(1 for row in directory.running if row.empty)
    works = session_work(caller.root, directory, coordinator, now, files)
    failed = reopen_failed(caller.root, now)
    refused = reopen_reasons(root, caller.root, now)  # j427; j445: a lapsed claim with none says so
    unread = sessions_notes.unread_counts(caller.root, directory, files)  # j478: never work, never ready
    gone = [(entry, block) for entry in directory.dormant
            if (block := sessions_notes.closed_block(entry.name or entry.short_id, _board_gone_lines(
                entry, coordinator, files, works.get(entry.session_id, NO_WORK), entry.session_id in failed,
                refused.get(entry.session_id)), unread.get(entry.session_id, 0)))]
    gone += [(entry, block) for entry in directory.old  # notes on every closed session, as closedBars (M-T7-6)
             if (block := sessions_notes.closed_block(entry.name or entry.short_id, [],
                                                      unread.get(entry.session_id, 0)))]
    openings = read_openings(caller.root, now, directory.aliases)  # j404: a child's lines directly under its parent's
    folded = _old_gone_line(directory)  # one line however many: the coordinator reads this board each wake
    spaces = project_spaces(caller.root)
    agents = directory.saved_agents
    pi = directory.pi  # j240: the Pi runs, read once for this board
    facts = close_facts_of(caller.root)
    closing = {row.session_id for row in rows if close_by_coordinator(
        row, directory.files.get(row.session_id), can_close(row, coordinator, directory, files,
                                                            works.get(row.session_id, NO_WORK).keeps_open, now, agents,
                                                            pi),
        facts, now)}  # j169 R3: the `auto close` mark
    unoffered = not_offered(coordinator, directory, holder.pid if holder is not None else None, caller.root,
                            now, works) if coordinator is not None else {}  # j191
    unseen = [row for row in rows if finished_unseen(row, directory.files.get(row.session_id), facts.seen, now)]  # j209
    shown = {row.session_id: _board_row_lines(row, coordinator, directory.files.get(row.session_id), now, owner,
                                              directory, works.get(row.session_id, NO_WORK), row.session_id in closing,
                                              unoffered.get(row.session_id), row in unseen)
             + sessions_notes.board_lines(unread.get(row.session_id, 0)) for row in rows}
    if not spaces.spaces:
        lines += nested_lines(openings, [(row.session_id, shown[row.session_id]) for row in rows]
                              + [(entry.session_id, block) for entry, block in gone], openings.unstarted)
    else:  # each space in the agreement's order, then the sessions in none (spec §3)
        for label in [space.name for space in spaces.spaces] + [None]:
            members = [row for row in rows if space_of(spaces, row.name) == label]
            closed = [(entry.session_id, block) for entry, block in gone if space_of(spaces, entry.name) == label]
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
                                  unstarted)
    if directory.antigravity:  # spec D2: the third class, under the sessions
        held = outside_places(coordinator, directory, now)
        lines.append(AG_HEADING.format(count=len(directory.antigravity)))
        lines += _columns([ag_cells(row, held.get(row.session_id)) for row in directory.antigravity])
    if directory.pi_sessions:  # Pi spec D1: under the Antigravity rows; every Pi chat, its role or `Pi seat` after its model
        with _reading(caller.root) as role_conn:
            role_of = pi_roles(role_conn)
        lines += pi_block(directory.pi_sessions, outside_places(coordinator, directory, now), role_of)
        lines += pi_commits
    if unseen:  # j209 U4: one line under the sessions
        lines.append(f'{len(unseen)} finished, not seen: ' + ', '.join(row.name or row.short_id for row in unseen))
    if folded:
        lines.append(folded)
    if empty and not brief:  # nothing typed since opened or /clear: no row, one line (board truth §6)
        lines.append(f'{empty} empty Claude tab{"s" if empty > 1 else ""} (nothing typed since opened or cleared): '
                     f'use or close {"them" if empty > 1 else "it"}.')
    if coordinator is not None:  # j78: a place held idle while another waits for one; the release that frees it
        by_id = {row.session_id: row for row in [*directory.running, *outside_stand_ins(directory)]}  # B3a-M4, Pi D7
        for session_id, idle in place_holders(coordinator, directory, holder, caller, now, env, files,
                                                  works).items():
            holder_row = by_id[session_id]  # spec G4: name in prose above; the command a bare name, else its id key
            lines += [f'{holder_row.name or holder_row.short_id} cleared and idle {idle} min, holding a place; this '
                      f'frees it:', f'  grant {session_word(holder_row.name, session_id, directory, files)} --count 0']
    for row in rows:  # j161: no work, idle long enough: its tab can go (one click in the views, Part 3)
        record = row.record
        if record is not None and record.status_updated_at is not None and can_close(
                row, coordinator, directory, files, works.get(row.session_id, NO_WORK).keeps_open, now, agents, pi):
            idle = int((now - record.status_updated_at).total_seconds() // 60)
            lines.append(f'can close: {row.name or row.short_id} (nothing queued, idle {idle} min)')
    lines += _triage_lines(coordinator, directory, rows, works, now)
    lines += pi.board_lines(caller.session_id, now, caller.root)  # j240: the pi line, the caller's unreviewed runs
    stale = len(stale_jobs(caller.root, directory, files, now, commits=False))  # j161 4c: brief too
    if stale:
        lines.append(f'{_plural(stale, "job")} look{"s" if stale == 1 else ""} finished: jobs --stale')
    orphans = board_orphans(caller.root, directory)  # j219 M10: only when a merge left one
    lines += [BOARD_ORPHANS.format(count=orphans)] if orphans else []
    if relayed is None:  # j377 G10: brief too, for the user to spot a stray; run_board passes the rows it stamps
        relayed = _relayed_for(caller, directory, now)
    newest = sessions_relayed.newest(relayed)  # own name: `shown` above holds another type
    more = [f'  +{len(relayed) - len(newest)} more (board --json)'] if len(newest) < len(relayed) else []
    lines += ['Relayed answers:', *(f'  {sessions_relayed.relay_line(item, BOARD_LINE_MAX - 2)}'
                                    for item in newest), *more] if relayed else []
    lines += sessions_msg_trust.board_lines(caller.root)  # S2 j686: only while on
    if _sees_outside(caller, holder):  # j478: refused unlabelled messages, the coordinator's (and the user's)
        lines += sessions_notes.refused_lines(sessions_notes.refused_rows(root, caller.root, directory, now))
    if brief:
        at_risk = _projects_at_risk(caller.root, now)
        overdue = sum(item.overdue for item in stuck)
        lines += ([f'Stuck work: {len(stuck)}' + (f', {overdue} overdue' if overdue else '') + ' (board)'] if stuck else []) + (
            [f'Projects at risk: {at_risk} (board)'] if at_risk else [])
        if is_coordinator:  # j235: the coordinator's alone (review M3); none without candidates
            lines += [line for line in [merge_brief_line(caller.root, now), candidates_line(caller.root), place_full_line(caller.root, now)] if line] + hosting_lines(caller.root, directory, now)
        return '\n'.join(lines[:head] + [_cut(line) for line in lines[head:]])
    lines += _stuck_lines(stuck)
    lines += _board_jobs_lines(root, caller.root, directory, files, now, job_rows)
    return '\n'.join(lines[:head] + [_cut(line) for line in lines[head:]])


def _projects_at_risk(project: Path, now: datetime) -> int:
    """How many open projects are at risk or late (coordinator.md: tell the user), for the brief board."""
    with _reading(project) as conn:
        if conn is None:
            return 0
        rows = [row for row in store.projects(conn, False, _stamp(_today_start(now))) if row['closed_at'] is None]
        counts = sessions_projects.progress(store.project_counts(conn)) if rows else {}
    return sum(1 for row in rows if _project_view(row, counts, _today_start(now).date())[2].state in ('at risk', 'late'))


def _board_row_lines(row: Row, coordinator: Coordinator | None, file: SessionFile | None, now: datetime,
                     owner: str, directory: Directory, work: Work, closing: bool = False,
                     unoffered: str | None = None, unseen: bool = False) -> list[str]:
    """A running session on the board: its state, ready count (`N ready[, passed over Nh]`: the coordinator's order,
    final review I1 I2; `, not offered: <why>`: advance's reason it would not offer that work, j191), `auto close`
    (`closing`: j169 D9) and status line, next tasks, park, clearance, stuck line and details."""
    lines = []
    status = file.status if file is not None else None
    name = (row.name or row.short_id) + former_names(directory, row.session_id)  # j219: `(was A, B)`
    state = _board_state(row, now, unseen)
    ready = f'; {ready_text(work)}' if work.ready else ''  # in the parentheses: a long doing is cut, never this
    if work.ready and unoffered is not None and unoffered not in ('busy', 'cleared', 'parked') \
            and not unoffered.startswith('waiting'):  # the row shows these already
        ready += f', not offered: {unoffered}'
    ready += f'; {work.to_triage} to triage' if work.to_triage else ''  # j478 B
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
    return lines + _board_details(file, _queued_of(coordinator, row.session_id, file))


def _board_gone_lines(entry: Dormant, coordinator: Coordinator | None, files: Mapping[str, SessionFile],
                      work: Work, did_not_start: bool = False, why: str | None = None) -> list[str]:
    """A closed session on the board (j161 spec Part 1): its transcript gone -> its line as before (GitHub #43:
    `recover-prompt` brings it back); ready work -> `open me`; work, none ready -> a quiet `closed, N held`; no work
    -> no line. Unanswered asks under it as `asks you` (they wait on the user: never open me). `why`: the
    extension's reason a reopen did not start (j427): its did-not-start line from the first refusal."""
    file = files.get(entry.session_id)
    if file is None:
        return []
    if entry.transcript_gone:
        if work.to_triage or work.folded:
            # No per-title fold map here. open_jobs includes tags, excludes folds and answered asks.
            counts = [f'{work.to_triage} to triage'] if work.to_triage else []
            if work.folded:
                counts.append(f'{work.folded} folded')
            lines = [f'not running: {entry.name or entry.short_id}', '  transcript gone: recover-prompt',
                     '  ' + ', '.join(counts)]
            if work.open_jobs > work.to_triage:
                lines.append('  ' + _plural(work.open_jobs - work.to_triage, 'other job'))
            if file.status is not None:
                lines.append(f'  status: {file.status.doing or "nothing"}')
            return lines
        queued = _queued_of(coordinator, entry.session_id, file)
        parts = (['transcript gone: recover-prompt']
                 + ([f'{len(file.backlog)} open: ' + '; '.join(item.job for item in file.backlog)]
                    if file.backlog else [])
                 + ([f'{len(queued)} queued: ' + '; '.join(map(_queued_text, queued))] if queued else [])
                 + ([f'status: {file.status.doing or "nothing"}'] if file.status is not None else []))
        return [f'not running: {entry.name or entry.short_id} ({"; ".join(parts)})']
    name = entry.name or entry.short_id
    asks = [f'  asks you: {item.why}' for item in asks_on_user(file.asks)]
    shown = f'{name} (coordinator)' if entry.coordinator else name
    if open_me(work, entry.transcript_gone):
        return [reopen_failed_text(name, why) if did_not_start or why
                else open_me_text(name, work, entry.coordinator)] + asks
    if work.work or work.to_triage:  # j478 B: tagged jobs alone: `closed, N to triage`, never open me
        parts = [('parked' if work.parked else f'{work.work} held')] if work.work else []
        parts += [f'{work.to_triage} to triage'] if work.to_triage else []
        return [f'{shown}: closed, ' + ', '.join(parts)] + asks
    return [f'{shown}: closed'] + asks if asks else []


def can_close(row: Row, coordinator: Coordinator | None, directory: Directory, files: Mapping[str, SessionFile],
              work: int, now: datetime, agents: Mapping[str, tuple[int, str]], pi: PiSnapshot | None = None) -> bool:
    """A running session whose tab can close (j161 spec Part 1, ruling R5): not the coordinator, no work, no grant,
    idle CLOSE_IDLE_MINUTES+ (as place_holders reads idle: so not busy), no agent running (`agents`: project_agents;
    an idle main loop with agents at work is working, final review I3), no other running session waits on it, not
    parked, no unanswered ask. Unverified and empty rows: never."""
    record = row.record
    if (record is None or row.empty or row.coordinator or row.merged_into is not None
            or row.status.endswith(', unverified') or work):
        return False  # a merged source's tab: its row says to close it; never a retired name in can close (R9)
    if _agents_running(record, agents.get(row.session_id)) or (pi or pi_snapshot()).live(row.session_id):  # Pi run = agent
        return False
    if record.status != 'idle' or row.background or record.status_updated_at is None or (
            now - record.status_updated_at < timedelta(minutes=CLOSE_IDLE_MINUTES)):
        return False  # j291: idle on its own background run is working
    file = directory.files.get(row.session_id) or files.get(row.session_id)
    return ((coordinator is None or grant_for(coordinator, row.session_id, record) is None)
            and row.session_id not in directory.waits.values()
            and park_of(coordinator, row.session_id, file, now) is None
            and not asks_on_user(file.asks if file is not None else ()))


def _board_jobs_lines(root: Path, project: Path, directory: Directory, files: Mapping[str, SessionFile],
                      now: datetime, rows: Sequence) -> list[str]:
    return sessions_board_jobs.board_jobs_lines(root, project, directory, files, now, rows, _reading)


def _board_jobs(root: Path, project: Path, directory: Directory, files: Mapping[str, SessionFile],
                now: datetime) -> tuple[list[dict] | None, list[dict]]:
    return sessions_board_jobs.board_jobs_data(root, project, directory, files, now, _reading)


def _graph_facts(row: Row | None, now: datetime, agents: Mapping[str, tuple[int, str]] | None = None,
                 pi: PiSnapshot | None = None) -> dict:
    """What a bar in the board's graph is drawn from: a session's, and the coordinator's (j381); a closed one's none.
    `agents`: each session's saved count (`project_agents`); one saved before its process started counts none (a
    reload restarts the session and its mod, and its agents died with the old process)."""
    record = row.record if row is not None else None
    busy = row is not None and is_working(row)  # j291: its background run too; warmth reads the record alone
    deadline = _warm_deadline(row) if row is not None else None
    return {'isBusy': busy, 'cold': row.warmth.cold if row is not None else False,
            'warmUntil': _stamp(deadline) if deadline is not None else None,
            'context': row.warmth.context if row is not None else None,
            'idleMinutes': None if busy or record is None else _minutes_since(record.status_updated_at, now),
            'agents': _agents_running(record, (agents or {}).get(row.session_id) if row is not None else None)
            + ((pi or pi_snapshot()).live(row.session_id) if row is not None else 0),  # closed: no row, none shown
            'background': list(row.background_lines) if row is not None else [],  # j475: its background tasks
            'backgroundRunning': sum(1 for line in row.background_lines if line['state'] == 'running')
            if row is not None else 0}


def _tests_status(claude: Path, project: Path) -> dict | None:
    """The project's test status (j752 D7): the status.json under the record base ($SINTER_TESTS_DIR, else
    {claude}/sinter/tests) whose `root` is this project; read only. An unreadable or malformed record is skipped, so
    the board always answers: None when no readable one matches."""
    try:
        base = Path(env_value(os.environ, 'TESTS_DIR') or state_dir(claude) / 'tests')
        want = os.path.normcase(os.path.realpath(project))
        paths = sorted(base.glob('*/status.json'))
    except Exception:
        return None
    for path in paths:
        try:
            status = json.loads(path.read_text(encoding='utf-8'), parse_constant=_refuse_constant)
            if os.path.normcase(os.path.realpath(status['root'])) != want:
                continue
            return _tests_view(status)
        except Exception:
            continue
    return None


def _machine(env: Mapping[str, str], project: Path, at_once: int | None, held: int, now: datetime) -> dict | None:
    """j497: every board writes this project's machine record (the tick runs the board each cycle); the machine
    line when over or when several projects report, else None."""
    seen = sessions_machine.refresh(env, project, at_once=at_once, held=held, now=now)
    return {'line': seen[1], 'over': seen[0].over} if seen is not None and seen[1] is not None else None


def board_data(root: Path, caller: Caller, directory: Directory, files: Mapping[str, SessionFile], now: datetime,
               state_of: Callable[[int, int | None], State] = process_state,
               env: Mapping[str, str] | None = None,
               relayed: list[sessions_relayed.RelayedAnswer] | None = None) -> dict:
    """The board as data, for the coordinator mod (`board --json`): format_board's facts, raw (stamps, minutes,
    flags), never a request's text in `sessions` (open jobs and today's carry theirs: the page shows it on a click,
    spec stage 3, R42). The coordinator is described apart and left out of `sessions`."""
    coordinator = project_coordinator(caller.root)
    holder = holder_record(coordinator, caller.records, state_of) if coordinator is not None else None
    you = next((row for row in directory.running if row.is_you), None)
    facts = close_facts_of(caller.root)  # j169 R3: closeByCoordinator; facts.seen: finishedUnseen (j209)
    data: dict = {
        'generatedAt': _stamp(now), 'project': str(caller.root), 'projectName': caller.root.name or str(caller.root),
        'caller': {'name': you.name if you is not None else None, 'id': caller.session_id or None,
                   'isCoordinator': holder is not None and caller.own is not None and holder.pid == caller.own.pid},
        'coordinator': None, 'day': None, 'sessions': [], 'emptyTabs': [], 'notRunning': [], 'closedBars': [],
        'budget': None,
        'usage': None, 'accounts': [], 'jobs': [], 'projects': [], 'contextCap': _context_cap(root),
        'warmMinutes': WARM_MINUTES, 'lineMax': BOARD_LINE_MAX,  # j161: the text board's cut, for the page's open-me text
        'closeIdleMinutes': CLOSE_IDLE_MINUTES,  # j161 4c: the mod's finished-not-closed wait, no TS copy
        'userQuietMinutes': USER_QUIET_MINUTES,  # j169 final I1: the mod's wait before re-asking a refused close
        # j161 Part 2: the mod's reopen choice reads these, no TS copy. reopening: the fresh ask holding a place
        # (reopen_pending); planNotRunning: pending or granted plan items whose session is not running (advance's
        # plan_not_running: a granted one closed by a restart reopens first in its turn, j433), in order.
        'reopenWaitMinutes': REOPEN_WAIT_MINUTES, 'reopening': None, 'planNotRunning': [],
        'today': {'date': now.astimezone().date().isoformat(), 'endsAt': _stamp(_tomorrow(now))},
        'remote': read_remote(caller.root).on,  # the switch (j631); in force only while the coordinator runs
        'halt': sessions_halt.halt_data(sessions_halt.current(caller.root)),  # j765: the mod holds its sends on it
        # j68 D6: the mod rolls the day only in mode autonomous; `project` stays the path
        'projectMode': {'mode': read_mode(caller.root), 'dayStart': read_day_start(caller.root),
                        'label': mode_label(caller.root)}}
    spaces = project_spaces(caller.root)
    shown = _shown_asks(directory)  # j171: grouped once for the whole board
    same_as = _same_as(directory, shown)
    data['askSummary'] = _ask_summary(directory, shown, now)
    # j58 T5 (R6): uncleared outside work for the coordinator's and the user's board; an ordinary session's: none
    data['outside'], data['outsideMore'] = (_outside_waiting(root, caller.root, directory)
                                            if _sees_outside(caller, holder) else ([], 0))
    data['spaces'] = [{'name': space.name, 'purpose': space.purpose, 'sessions': list(space.sessions),
                       'folders': list(space.folders)} for space in spaces.spaces]
    # The mod's beat counts a change to Claude Code's `<pid>.json` only for these processes: this project's, running.
    data['pids'] = sorted({row.record.pid for row in directory.running if row.record is not None})
    data['usage'] = project_usage(caller.root)
    data['tokens'] = _tokens_summary(root, now)
    pi = directory.pi  # j240: the Pi runs, read once for this board
    data['pi'] = pi.summary(now)  # None without models.json
    data['tests'] = _tests_status(root, caller.root)
    data['roadmapAt'] = _roadmap_at(caller.root)
    chats = chat_views(root, os.environ if env is None else env, now, state_of, directory)  # j614 S6 T1: every chat
    joins: dict[str, str] = {}  # T3: chat row -> its role member id; members carry their chat's state
    data.update(sessions_role_lines.board_roles(root, caller, directory, now, state_of, os.environ if env is None else env,
                                                chats, joins))
    # j276 D8: tracked and prompted accounts; j497 D5: the switch advice, on seven days with no budget as the side bar
    registry = load_accounts(accounts_path(env))
    week_days = _budget(coordinator.data.get('budget')).week_days if coordinator is not None else 7
    data['accounts'] = board_entries(registry, now, {anchor: dataclasses.asdict(item) for anchor, item in
                                                     spend_advice(registry, now, week_days).items()})
    data['otherTools'] = board_other_tools(os.environ if env is None else env, now)  # j707: indication only, never holds
    add_levels(data, os.environ if env is None else env, registry)
    data['fableGuard'] = board_guard(os.environ if env is None else env, now)  # j116 D8: the attended verdict
    data['sinter_update'] = update_notice(os.environ if env is None else env)  # the dashboard's line and button
    # j108 D3: the marker of each key session (autonomous project); {} otherwise
    marks = board_marks(caller.root, os.environ if env is None else env, now, caller.records, state_of)
    limits = project_limits(caller.root)
    agents = directory.saved_agents
    data['gates'] = project_gates(caller.root)
    jobs, data['projects'] = _board_jobs(root, caller.root, directory, files, now)
    titles = _BoardTitles(jobs, coordinator)
    data['jobs'] = jobs or []
    data['stuck'] = [item.data() for item in _stuck_work(coordinator, directory, files,
                                                         {job['id']: job for job in data['jobs']}, now)]
    # Sinter's own board only, else empty; every board reader passes here, the mod's and `--publish`'s (j1)
    start_refresh_when_due(root, caller.root, now)
    data['raised'] = raised_data(root, caller.root, [job for job in data['jobs'] if not job['closedAt']])
    works = session_work(caller.root, directory, coordinator, now, files)  # j161: work, ready, open me, can close
    unread = sessions_notes.unread_counts(caller.root, directory, files)  # j478: notesUnread, never work or ready
    data['refused'] = (sessions_notes.refused_rows(root, caller.root, directory, now)  # j478: the last day's
                       if _sees_outside(caller, holder) else [])
    failed = reopen_failed(caller.root, now)  # j161 Part 2: the mod's record of reopens that did not start today
    refused = reopen_reasons(root, caller.root, now)  # j427: the extension's reason (j445: or none given); bar's beside reopenFailed
    openings = read_openings(caller.root, now, directory.aliases)  # j404: each entry's parent and opened state
    data['staleJobs'] = len(stale_jobs(caller.root, directory, files, now, commits=False))  # j161 4c, mod: no copy
    if orphans := board_orphans(caller.root, directory):  # j219 M10: the key only when a merge left one
        data['mergeOrphans'] = orphans
    if relayed is None:  # j377 G10: run_board passes the rows it stamps; publish reads them here
        relayed = _relayed_for(caller, directory, now)
    if relayed:  # the key only when any
        data['relayedAnswers'] = [sessions_relayed.relay_data(item) for item in relayed]
    working: set[str] = set()
    holds_place: dict[str, int] = {}
    releases: dict[str, datetime] = {}
    release_holds: dict[str, datetime] = {}  # j191: the releases that still keep a session from ready
    unoffered: dict[str, str] = {}  # j191: why advance would not offer a session work (absent: it would)
    if coordinator is not None:
        own = directory.files.get(holder.session_id) if holder is not None else None
        data['coordinator'] = {
            'name': _holder_name(root, coordinator, caller.records),
            'id': holder.session_id if holder is not None else coordinator.holder,
            'running': holder_running(coordinator, caller.records, state_of),
            'fableMark': marks.get(holder.session_id if holder is not None else coordinator.holder),
            'state': holder.status if holder is not None else None,
            'stuck': own.status.stuck if own is not None and own.status is not None else '',
            'stuckKind': _stuck_kind(_file_status(own)),
            'stuckAnswered': answered_stuck(_file_status(own), own.asks if own is not None else ()),  # j142, j145
            'open': titles.requests(own), 'waitsOn': _wait_data(own, directory), 'asks': _asks_data(own, holder, now, same_as),
            'notesUnread': unread.get(holder.session_id if holder is not None else coordinator.holder, 0),
            **_graph_facts(next((row for row in directory.running
                                 if holder is not None and row.session_id == holder.session_id), None), now, agents, pi)}
        working = {row.session_id for row in _working(coordinator, directory, holder, now)}
        data['reopening'] = reopen_pending(directory, now)
        reopen_plan = plan_not_running(plan_items(coordinator.data), directory, files, works, include_held=True)
        data['planNotRunning'] = [item for item in reopen_plan if 'hold' not in item]
        if len(reopen_plan) != len(data['planNotRunning']):
            data['reopenPlan'] = reopen_plan  # j483: include holds in order. Older readers see only ready jobs.
        holds_place = place_holders(coordinator, directory, holder, caller, now, env, files, works)
        releases = _releases(coordinator)
        release_holds = _hand_releases(coordinator, now)
        unoffered = not_offered(coordinator, directory, holder.pid if holder is not None else None, caller.root, now,
                                works)
        day = coordinator.day
        if day is not None:
            places, why = places_now(day, coordinator, caller.root, now, env) if day.open else (day.at_once, None)
            data['day'] = {'open': day.open, 'mode': 'auto' if day.auto else 'normal', 'since': day.id,
                           'closed': day.closed or None, 'atOnce': day.at_once, 'total': day.total,
                           'pace': day.pace, 'atOnceNow': places, 'paceNote': why,
                           'working': len(working) if day.open else 0, 'started': _started_today(day, files.values()),
                           'running': _day_done_and_running(coordinator, directory, holder, now, files)[1]
                           if day.open else 0,
                           'pausedUntil': day.paused_until if day.paused_at(now) else None,
                           'pauseReason': day.pause_reason if day.paused_at(now) else None}
            # j161 Part 2: advance's _room (the week's share, the day's total) as the mod's reopen reads it
            spent_share = past_share(caller.root, now) if day.open else None
            data['day'].update({'shareSpent': spent_share,
                                'room': day.open and _room(day, coordinator, directory, files, spent_share)})
        ledger = _budget(coordinator.data.get('budget'))  # defaults before any reading: the page's controls show
        used = weighted_used(ledger, load_accounts(accounts_path(env)), now)  # j276 D6: weighted as read
        plain = {key: value for key, value in _budget_data(ledger).items()
                 if key not in ('accounts', 'spentReported')}  # the per-account days stay in the ledger
        data['budget'] = {**plain, 'budget': ledger.share,
                          'usedToday': used if ledger.date == data['today']['date'] else 0.0}
    day_open = coordinator is not None and coordinator.day is not None and coordinator.day.open
    data['machine'] = _machine(os.environ if env is None else env, caller.root,  # j497: record written every board
                               *machine_counts(coordinator, directory, holder, now, len(working) if day_open else None),
                               now)
    held = outside_places(coordinator, directory, now)  # spec D2 [I1]: beside sessions[], never in it
    data['antigravity'] = [ag_item(row, held.get(row.session_id)) for row in directory.antigravity]
    with _reading(caller.root) as conn:  # j636 S1d: Codex role members, shown only
        # Pi spec D1 [m5]: AG keys + model, costToday + the role held (null: a Pi seat)
        data['piSessions'] = pi_items(directory.pi_sessions, held, pi_roles(conn))
        data['codexSessions'] = codex_items(*codex_members(conn))
    data['codexPlaces'] = codex_places(directory)  # j774 R3: a Codex chat's task place, beside codexSessions[]
    gone = {view.row for view in chats if not view.open}  # j614 S6 FR1: a chat whose process is gone never shows busy
    for item in (*data['antigravity'], *data['piSessions']):
        if item['id'] in gone:
            item['busy'] = False
    for row in directory.running:
        if holder is not None and row.session_id == holder.session_id:
            continue
        if row.empty:
            opened = row.record.status_updated_at if row.record is not None else None
            data['emptyTabs'].append({'id': row.session_id, 'shortId': row.short_id,
                                      'openedAt': _stamp(opened) if opened is not None else None})
            continue
        record, file = row.record, directory.files.get(row.session_id)
        status = file.status if file is not None else None
        grant, left = _clearance_of(coordinator, row, file) if coordinator is not None else (None, 0)
        released = releases.get(row.session_id)
        place = _place(coordinator, row, directory, now) if coordinator is not None and record is not None else None
        spoken = _spoken(file, now)
        park = park_of(coordinator, row.session_id, file, now)
        work = works.get(row.session_id, NO_WORK)
        closable = can_close(row, coordinator, directory, files, work.keeps_open, now, agents, pi)
        started = record.started_at if record is not None else None
        data['sessions'].append({
            'name': row.name, 'id': row.session_id, 'shortId': row.short_id,
            'state': record.status if record is not None else row.status,
            'waitingFor': record.waiting_for if record is not None else None,
            'unverified': row.status.endswith(', unverified'), **_graph_facts(row, now, agents, pi),
            'limitedUntil': limits.get(row.session_id),
            'releasedAt': _stamp(released) if released is not None else None,
            'releaseHolds': row.session_id in release_holds, 'notReady': unoffered.get(row.session_id),
            'status': None if status is None else {
                'doing': status.doing, **titles.upcoming(file),
                'currentJob': file.current_job, 'stuck': status.stuck,
                'stuckKind': _stuck_kind(status),
                # j142; stuckKind stays: '' reads as the user's
                'stuckAnswered': answered_stuck(status, file.asks if file is not None else ()),
                'stuckOn': _stuck_on_name(directory, status.stuck_on) if _stuck_kind(status) == 'session' else None,
                'stuckJob': status.stuck_job, 'at': status.at, 'ageMinutes': _minutes_since(_parse_stamp(status.at), now),
                'stale': _stale(row, status, now)},
            'cleared': None if grant is None else {'left': left, 'count': grant.count, 'tasks': grant.tasks,
                                                   'grantedAt': grant.granted,
                                                   'jobs': sorted(grant_job_ids(grant.tasks))},
            'open': titles.requests(file), 'waitsOn': _wait_data(file, directory),
            'asks': _asks_data(file, record, now, same_as),
            'queued': titles.queue(_queued_of(coordinator, row.session_id, file), directory),
            'countsAsWorking': row.session_id in working, 'place': place if row.session_id in working else None,
            'spokenAt': _stamp(spoken) if spoken is not None else None, 'space': space_of(spaces, row.name),
            'park': _park_data(park) if park is not None else None, 'holdsPlace': row.session_id in holds_place,
            'fableMark': marks.get(row.session_id), 'work': work.work, 'ready': work.ready, **_passed_data(work),
            'toTriage': work.to_triage,
            'canClose': closable, 'startedAt': _ms(started) if started is not None else None,  # j169 R2, R3
            'closeByCoordinator': close_by_coordinator(row, file, closable, facts, now),
            'triage': triage_due(coordinator, _ids_of(directory, row.session_id), work, now),
            'finishedUnseen': finished_unseen(row, file, facts.seen, now),  # j209 U4
            'notesUnread': unread.get(row.session_id, 0),
            **openings.data(row.session_id)})  # j404: parent's conversation id, opened state
    for entry in _closed_on_board(directory):
        file = files.get(entry.session_id)
        work = works.get(entry.session_id, NO_WORK)
        if file is None or (not work.work and not work.to_triage and not entry.transcript_gone):  # j161 [I3]
            continue
        queued = titles.queue(_queued_of(coordinator, entry.session_id, file), directory)
        requests = titles.requests(file)
        data['notRunning'].append({**({'reopenFailed': True} if entry.session_id in failed else {}),
                                   **({'reopenWhy': refused[entry.session_id]} if entry.session_id in refused else {}),
                                   'name': entry.name, 'id': entry.session_id, 'open': len(requests),
                                   'queued': len(queued),
                                   'doing': file.status.doing if file.status is not None else None,
                                   'space': space_of(spaces, entry.name),
                                   # its tasks, kept on the board while it is closed (board truth §8)
                                   **titles.upcoming(file),
                                   'currentJob': file.current_job if file.status is not None else None,
                                   'requests': requests, 'queuedJobs': queued,
                                   'openMe': open_me(work, entry.transcript_gone), 'work': work.work,
                                   'ready': work.ready, 'toTriage': work.to_triage, **titles.top(work),
                                   **_passed_data(work),
                                   'notesUnread': unread.get(entry.session_id, 0),
                                   'triage': _closed_triage(coordinator, directory, entry, work, now),
                                   **({'coordinator': True} if entry.coordinator else {}),
                                   **({'transcriptGone': True} if entry.transcript_gone else {}),
                                   **openings.data(entry.session_id)})
    data['notRunning'] += [unstarted_data(row, space_of(spaces, row.name)) for row in openings.unstarted]  # j404
    # j161 d125: the graph draws every registered closed session; the lists keep reading notRunning
    for entry in (*directory.dormant, *directory.old):
        if entry.session_id in directory.aliases:
            continue  # a running session's former id: counted under it (review M1)
        work = works.get(entry.session_id, NO_WORK)
        data['closedBars'].append({**({'reopenFailed': True, **({'reopenWhy': refused[entry.session_id]}
                                                              if entry.session_id in refused else {})}
                                      if entry.session_id in failed else {}),
                                   'id': entry.session_id, 'name': entry.name, 'space': space_of(spaces, entry.name),
                                   'work': work.work, 'ready': work.ready, 'toTriage': work.to_triage,
                                   'notesUnread': unread.get(entry.session_id, 0),
                                   'openMe': open_me(work, entry.transcript_gone), **titles.top(work),
                                   'triage': _closed_triage(coordinator, directory, entry, work, now),
                                   **openings.tab_data(entry.session_id),  # j404
                                   **({'coordinator': True} if entry.coordinator else {}),
                                   **({'transcriptGone': True} if entry.transcript_gone else {})})  # j167: drawn lost
    data['chats'] = [{**chat_as_json(view), 'member': joins.get(view.row)} for view in chats]  # S6 T1, T3
    return data


def run_board(root: Path, env: Mapping[str, str], now: datetime,
              state_of: Callable[[int, int | None], State] = process_state, as_json: bool = False,
              brief: bool = False) -> int:
    """`board`: what every session in this project is doing, on one page, for the coordinator; with `--json`, the
    same as data for the coordinator mod (ASCII, so a piped cp1252 stdout never fails); with `--brief`, the page
    without its Jobs block (j55 D4). It clears only the asks for GitHub issues now closed (j189); any session, or a
    subagent, may run it."""
    if as_json:
        print(json.dumps(board_json(root, env, now, state_of)))
        return 0
    caller, directory, files, relayed = _board_inputs(root, env, now, state_of)
    print(format_board(root, caller, directory, files, now, state_of, brief=brief, env=env, relayed=relayed))
    if relayed:  # The text shows the newest only (M3); marked after printing, never failing it.
        sessions_relayed.mark_shown_quietly(caller.root, _stamp(now), sessions_relayed.newest(relayed))
    return 0


def board_json(root: Path, env: Mapping[str, str], now: datetime,
               state_of: Callable[[int, int | None], State] = process_state) -> dict:
    """`board --json`'s answer, as data (tick's board part too); the relayed answers in it marked shown."""
    caller, directory, files, relayed = _board_inputs(root, env, now, state_of)
    data = board_data(root, caller, directory, files, now, state_of, env, relayed=relayed)
    if relayed:
        sessions_relayed.mark_shown_quietly(caller.root, _stamp(now), relayed)  # the rows in the data only (M2)
    return data


def _board_inputs(root: Path, env: Mapping[str, str], now: datetime, state_of: Callable[[int, int | None], State]):
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    if sessions_gh_closed.clear_closed_quietly(root, env, now, caller, files):  # j189: asks for closed issues clear
        directory, files = build_directory(root, env, now, state_of, caller=caller), load_session_files(caller.root)
    return caller, directory, files, _relayed_for(caller, directory, now)  # j377 G10: read once, stamp only those


def _relayed_for(caller: Caller, directory: Directory, now: datetime) -> list[sessions_relayed.RelayedAnswer]:
    """The relayed answers this caller's board carries; S2 D5: none for a caller neither the user nor a Claude session
    (a Codex chat, any non-Claude harness, an unreadable walk with no session id), whatever its env says."""
    walk = sessions_user_view.process_walk()
    if caller.session_unproven or (not sessions_user_view.is_user_view(caller.session_id, walk) and (
            not caller.session_id or sessions_user_view.non_claude_walk(walk))):  # j676: unproven = neither
        return []
    return sessions_relayed.relayed_of(caller.root, now, _names_of(directory))


def run_close_ask(root: Path, env: Mapping[str, str], now: datetime, session: str,
                  state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`close-ask` (j169 D5): ask the claude-board extension to close a session's tab, only while the board marks it
    `closeByCoordinator`: CLOSE_FILE {id, at}, written whole (temp + replace). The mod and a no-mod coordinator both call it; the
    tab itself is the extension's (it re-checks on a fresh board)."""
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    directory = build_directory(root, env, now, state_of, caller=caller)
    who = resolve_session(directory, session, include_closed=True)  # j478 F5: a closed one is told, not unknown
    files = load_session_files(caller.root)
    data = board_data(root, caller, directory, files, now, state_of, env)
    if data['coordinator'] is not None and data['coordinator']['id'] == who.session_id:
        raise Refusal(f'{who.name} is the coordinator: never closed by close-ask.')
    if all(row.session_id != who.session_id for row in directory.running):
        closed = files.get(who.session_id)
        raise Refusal(sessions_owner.closed_text(who, closed.asks if closed is not None else ()))
    row = next((item for item in data['sessions'] if item['id'] == who.session_id), None)
    if row is None or not row['closeByCoordinator']:
        # the first failing check in close_by_coordinator's order (final review M3)
        facts = close_facts_of(caller.root)
        running = next((item for item in directory.running if item.session_id == who.session_id), None)
        started = running.record.started_at if running is not None and running.record is not None else None
        why = ('it is not a session on the board' if row is None
               else 'it cannot close now (work, agents, a grant, an ask, or idle too briefly)' if not row['canClose']
               else 'it has a stuck line or a question open' if row['waitingFor'] or (row['status'] or {}).get('stuck')
               else 'the coordinator did not reopen it' if not coordinator_opened(facts, who.session_id, started)
               else f'the user looked at it in the last {USER_QUIET_MINUTES} minutes')
        raise Refusal(f'{who.name} is not marked auto close: {why}.')
    stamp = now.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    write_atomic(caller.root / FILES_DIR / 'dashboard' / CLOSE_FILE, json.dumps({'id': who.session_id, 'at': stamp}))
    print(f'Asked to close {who.name}.')
    return 0

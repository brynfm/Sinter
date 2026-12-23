"""Board JSON fragments and optional summaries for board and here."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from sessions_base import (
    ASK_NOW_SLACK, ASKS_NUDGE, ASKS_WALK, _parse_moment, _text, LINE_MAX, Queued, Record, ROADMAP_DATA_FILE,
    ROADMAP_FOLDER, _stamp)
from sessions_files import SessionFile
from sessions_ask_items import Ask, asks_on_user, group_asks
from sessions_coordination import Coordinator
from sessions_directory import Directory, Dormant
from sessions_setup import read_settings
from sessions_park import Park
from sessions_remote import _name as _asker_name
import sessions_tokens
from sessions_workload import top_data, Work


def _queued_data(item: Queued, directory: Directory) -> dict:
    """A queued job as board --json carries it; `sender` (the filing session: its id now, its name now) only when a
    session filed it, so the coordinator's own items read as before."""
    data: dict = {'id': item.id, 'job': item.job, 'queued': item.queued}
    if item.sender is not None:
        current = directory.aliases.get(item.sender.session_id, item.sender.session_id)
        data['sender'] = {'id': current, 'name': directory.display.get(current) or item.sender.name}
    if item.external is not None:  # j58 R21, R25: its outside name marks it; its body never rides the board
        data['from'] = item.external
    return data


def _closed_triage(coordinator: Coordinator | None, directory: Directory, entry: Dormant, work: Work,
                   now: datetime) -> bool:
    """The `triage` flag of a closed entry in the board JSON: false (j478 T: a closed session is never due)."""
    return False


class _BoardTitles:
    """One source for repeated titles across separate reads. Only pre-database files have no jobs table."""

    def __init__(self, jobs: list[dict] | None, coordinator: Coordinator | None):
        self.legacy = jobs is None
        self.legacy_queue = self.legacy and coordinator is not None and coordinator.legacy_queue
        self.rows = {job['id']: job for job in jobs or [] if job['closedAt'] is None}

    def requests(self, file: SessionFile | None) -> list[dict]:
        out = []
        for entry in (file.backlog if file is not None else ()):
            if not self.legacy or entry.id is not None:
                job = self.rows.get(entry.id) if entry.id is not None else None
                if not job or job['origin'] != 'handover' or _text(job['title']) != entry.job:
                    continue
            out.append({'from': entry.from_name, 'job': entry.job, 'received': entry.received})
        return out

    def queue(self, items: list[Queued], directory: Directory) -> list[dict]:
        out = []
        for item in items:
            if not self.legacy_queue or item.external is not None:
                job = self.rows.get(item.id)
                if not job or job['origin'] != ('external' if item.external is not None else 'queued') or (
                        _text(job['title'])[:LINE_MAX] != item.job):
                    continue
            out.append(_queued_data(item, directory))
        return out

    def upcoming(self, file: SessionFile | None) -> dict:
        if file is None or file.status is None:
            return {'next': [], 'nextJobs': []}
        if self.legacy and not file.next_jobs:
            return {'next': list(file.status.next), 'nextJobs': []}
        pairs = [(n, line) for n, line in zip(file.next_jobs, file.status.next)
                 if n in self.rows and _text(self.rows[n]['title'] or f'j{n}')[:LINE_MAX] == line]
        return {'next': [line for _, line in pairs], 'nextJobs': [n for n, _ in pairs]}

    def top(self, work: Work) -> dict:
        if work.top is not None:
            job = self.rows.get(work.top)
            if not job or job['title'] != work.title:
                return {}
        return top_data(work)


def _shown_asks(directory: Directory) -> list[list[tuple[SessionFile, Ask]]]:
    """j171 D3, D4: the asks on the board that wait on the user, as the user's items: running sessions only, answered
    ones left out (the page's openAsksOf), grouped once by the one rule (`group_asks`)."""
    found = [(file, ask) for row in directory.running if not row.empty
             for file in [directory.files.get(row.session_id)] if file is not None for ask in asks_on_user(file.asks)]
    return group_asks(found)


def _shown_of(group: list[tuple[SessionFile, Ask]]) -> tuple[SessionFile, Ask]:
    """j171 D3: a group's shown ask = its oldest neither `later` nor at-PC, else its oldest. Guards: decide.ts toasts
    and wakes only non-sameAs asks, so a blocking member must be the shown one to reach the phone."""
    return group[0]  # group_asks puts it first


def _same_as(directory: Directory, groups: list[list[tuple[SessionFile, Ask]]]) -> dict[tuple[str, int], str]:
    """j171 D3: each member but its group's shown ask (`_shown_of`) -> `NAME aN` of the shown ask."""
    out = {}
    for group in groups:
        shown_file, shown_ask = _shown_of(group)
        for file, ask in group:
            if ask is not shown_ask:
                out[(file.session_id, ask.id)] = f'{_asker_name(directory, shown_file)} a{shown_ask.id}'
    return out


def _ask_summary(directory: Directory, groups: list[list[tuple[SessionFile, Ask]]], now: datetime) -> dict:
    """j171 D4 `askSummary`: the user's items open (a group once, later ones in), those asked on `now`'s local day
    (by the group's shown ask), the oldest item, and the text board's nudge line (j385: the page copies it)."""
    firsts = [_shown_of(group) for group in groups]
    today = now.astimezone().date()
    moments = [_parse_moment(ask.at) for _, ask in firsts]
    oldest = min(firsts, key=lambda item: (item[1].at, item[1].id), default=None)
    return {'open': len(firsts), 'newToday': sum(1 for moment in moments
                                                 if moment is not None and moment.astimezone().date() == today),
            'oldest': None if oldest is None else {'name': _asker_name(directory, oldest[0]), 'id': oldest[1].id,
                                                   'at': oldest[1].at},
            'nudge': _ask_nudge(len(firsts))}


def _ask_nudge(open_count: int) -> str | None:
    """j385: no cap on asks, so from ASKS_NUDGE open a review nudge; past ASKS_WALK, a walk-through offer."""
    if open_count > ASKS_WALK:
        return (f'Past {ASKS_WALK}: the coordinator offers the user a chat walk-through (all at once, or the '
                f'{ASKS_NUDGE} oldest first).')
    if open_count >= ASKS_NUDGE:
        return 'Review them: ask --done the answered ones.'
    return None


def _asks_data(file: SessionFile | None, record: Record | None, now: datetime,
               same_as: Mapping[tuple[str, int], str] | None = None) -> list[dict]:
    """A session's asks (j441): a command or, `run` empty, a question; `now` for a turn's question its session has
    taken no turn since: the prompt is waiting on the user's reply now (j444), not only something still owed.
    j171: `later` only when set; `sameAs` (`same_as`, from `_same_as`) only on another running session's duplicate."""
    changed = record.status_updated_at if record is not None and record.status != 'busy' else None
    out = []
    for item in file.asks if file is not None else ():
        at = _parse_moment(item.at)
        waiting = item.turn and changed is not None and at is not None and at >= changed - ASK_NOW_SLACK
        out.append({'id': item.id, 'run': item.run, 'why': item.why, 'at': item.at, 'job': item.job, 'blocks': item.blocks,
                    'turn': item.turn, 'dialog': item.dialog, 'now': waiting, 'detail': item.detail, 'atPc': item.at_pc,
                    'answered': bool(item.answer)})
        if item.later:
            out[-1]['later'] = True
        same = (same_as or {}).get((file.session_id, item.id)) if file is not None else None
        if same is not None:
            out[-1]['sameAs'] = same
    return out


def _wait_data(file: SessionFile | None, directory: Directory) -> dict | None:
    """What a session waits on: `id`, the waited-on session's id now (a /clear followed), and `cold`, whether it runs
    cold (the coordinator never counts: a message to it always goes) -- the coordinator decides on a cold one's waiter."""
    wait = file.waiting if file is not None else None
    if wait is None:
        return None
    current = directory.aliases.get(wait.on_id, wait.on_id)
    row = next((row for row in directory.running if row.session_id == current), None)
    return {'name': wait.on_name, 'job': wait.job, 'since': wait.since, 'id': current,
            'cold': row is not None and row.warmth.cold and not row.coordinator}


# Claude Code's `"auto"` window: 400k (2.1.336 prompt "Autocompact now defaults to 400k", 2026-12-05). Graph fill only.
AUTO_WINDOW_TOKENS = 400_000


def _context_cap(root: Path) -> int | None:
    """The context size a session compacts at (j382): `modelSettings.opus.autoCompactWindow` (sessions run opus; j255:
    Sinter sets its window there) over the top-level one, as Claude Code reads them. None when unset, unreadable or odd."""
    _, settings, _ = read_settings(root)
    if not isinstance(settings, dict):
        return None
    per_model = settings.get('modelSettings')
    opus = per_model.get('opus') if isinstance(per_model, dict) else None
    value = opus.get('autoCompactWindow') if isinstance(opus, dict) else None
    value = settings.get('autoCompactWindow') if value is None else value
    if value == 'auto':
        return AUTO_WINDOW_TOKENS
    return value if type(value) is int and value > 0 else None


def _tokens_summary(root: Path, now: datetime) -> dict | None:
    """The token view's summary for the board (j743): the store read, never scanned or written; any error -> None,
    so the board always answers (a scan writing it never holds a reader: WAL)."""
    try:
        return sessions_tokens.summary(root, now)
    except Exception:
        return None


def _typed(value: object, kind: type | tuple[type, ...], nullable: bool = False) -> object:
    """`value` when it is of `kind` (bool never counts as a number), else ValueError: a record the page cannot draw."""
    if value is None and nullable:
        return None
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise ValueError(f'{value!r} is not {kind}')
    return value


def _strings(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f'{value!r} is not a list of strings')
    return value


def _tests_view(status: dict) -> dict:
    """status.json (testing.py, plan Shared interfaces) as the board's TestsStatus (board.ts); a missing key or a
    wrong type raises. Minutes = seconds / 60 to 0.1."""
    last, flags = status['last_full'], status['flags']
    full = None if last is None else {
        'at': _typed(last['time'], str), 'passed': _typed(last['passed'], bool),
        'minutes': round(float(_typed(last['seconds'], (int, float))) / 60, 1)}  # type: ignore[arg-type]
    return {'root': _typed(status['root'], str), 'updated': _typed(status['updated'], str),
            'budgetMinutes': _typed(status['budget_minutes'], (int, float), nullable=True), 'lastFull': full,
            'checked': _typed(status['checked'], str, nullable=True),
            'flags': {'overBudget': _strings(flags['over_budget']), 'slower': _strings(flags['slower']),
                      'fellBack': _typed(flags['fell_back'], int), 'fellBackTop': _strings(flags['fell_back_top']),
                      'checkDue': _typed(flags['check_due'], bool)}}


def _refuse_constant(name: str) -> object:
    """json.loads hook: NaN and Infinity in a record would make the board's JSON invalid for JSON.parse."""
    raise ValueError(f'{name} in a test record')


def _roadmap_at(project: Path) -> str | None:
    """When `sessions.py roadmap` last wrote the page's data: the data file's mtime; None with no readable file."""
    try:
        written = (project / ROADMAP_FOLDER / ROADMAP_DATA_FILE).stat().st_mtime
        return _stamp(datetime.fromtimestamp(written, timezone.utc))
    except OSError:
        return None


def _names_of(directory: Directory) -> dict[str, str]:
    """Conversation id -> the name the board shows, for the relayed-answers lines (j377 G10)."""
    return {row.session_id: row.name for row in (*directory.running, *directory.dormant, *directory.old) if row.name}


def _passed_data(work: Work) -> dict:
    """`passedOver` (hours) of a running or closed entry in the board JSON: only once aged (final review I2)."""
    return {'passedOver': work.passed_over} if work.passed_over is not None else {}


def _park_data(park: Park) -> dict:
    """A park as board.ts's Park reads it: stamps as `releasedAt`."""
    return {'by': park.by, 'since': _stamp(park.since), 'until': _stamp(park.until) if park.until is not None else None,
            'reason': park.reason}


def _here_data(board: dict, line: str) -> dict:
    """This session's part of the board (the mod's Here type): its row, or the coordinator's part for the
    coordinator; its open jobs and those closed today, each with its history; the day."""
    me = board['caller']['id']
    coordinating = board['caller']['isCoordinator']
    return {'at': board['generatedAt'], 'line': line, 'name': board['caller']['name'], 'isCoordinator': coordinating,
            'session': next((row for row in board['sessions'] if row['id'] == me), None),
            'coordinator': board['coordinator'] if coordinating else None,
            'jobs': [job for job in board.get('jobs') or []
                     if job['owner']['id'] == me and (job['closedAt'] is None or job['closedToday'])],
            'day': board['day'], 'remote': board.get('remote', False), 'level': board.get('level'),
            'pids': board.get('pids', [])}  # the pane's timed read counts only these `<pid>.json` changes

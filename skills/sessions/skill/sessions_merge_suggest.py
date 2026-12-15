"""merge --suggest (j235): merge candidates for the coordinator, from the project's database. Pairs trading many
handovers in the window; sessions idle for days. Evidence numbers on each line; reads only, never applies, never
messages. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import command_word, core_role_of, _parse_moment
from sessions_files import _reading
from sessions_coordination import project_coordinator
from sessions_directory import _session_caller
from sessions_harness import short_id

SUGGEST_WINDOW_DAYS = 14  # handovers counted over this many days, back from now
SUGGEST_HANDOVERS = 5  # a pair with this many in the window, both ways together: a candidate
SUGGEST_IDLE_DAYS = 7  # no activity this many days: a candidate
SUGGEST_SHOWN = 10  # lines printed; the rest as MORE

PAIR = '{a} <-> {b}: handovers {ab} / {ba} in {window} d: {command}'
IDLE = '{name}: idle {days} d{queued}: {command}'
QUEUED = ', {count} job{s} queued'
COMMAND = 'in {target}: merge --from {source}'  # target: prose; source: a session word (spec G4), never its name
NO_PARTNER = 'merge into a related session or close'
MORE = '+{count} more'
NONE = 'No merge candidates.'
BRIEF_LINE = 'Merge candidates: {count}: merge --suggest'


@dataclasses.dataclass
class _Party:
    """A live session that may be listed: never the coordinator, never a core role."""
    key: int
    name: str
    session_id: str  # its conversation id: the command's key when the name is no bare word
    last: datetime | None = None  # its newest activity: status, start, handover sent or received, stage of its job
    queued: int = 0  # open jobs it owns
    traffic: int = 0  # handovers sent and received in the window, with anyone
    updated: datetime | None = None  # its row's last write: the activity when none of the four kinds is known

    def newer(self, moment: datetime | None) -> None:
        if moment is not None and (self.last is None or moment > self.last):
            self.last = moment


def _core_role(name: str | None, extra: str | None) -> bool:
    """R12: its `register --role` tag (the row's extra JSON), else its name's suffix; a session named coordinator too
    (the holder itself is skipped by id)."""
    try:
        data = json.loads(extra) if extra else {}
    except ValueError:
        data = {}
    role = data.get('role') if isinstance(data, dict) else None
    named = (name or '').strip().casefold()
    return bool(core_role_of(name, role if isinstance(role, str) else '')) or named == 'coordinator'


def _parties(conn: store.Connection, holder: str | None) -> dict[int, _Party]:
    """Live sessions (merged rows are gone, forgotten ones have no file), less the coordinator and core roles."""
    held = {row['session'] for row in conn.execute('SELECT session FROM former_ids WHERE conversation_id = ?',
                                                   (holder,))} if holder else set()
    parties: dict[int, _Party] = {}
    for row in conn.execute('SELECT id, conversation_id, name, updated_at, extra FROM sessions WHERE has_file = 1'):
        if row['conversation_id'] == holder or row['id'] in held or _core_role(row['name'], row['extra']):
            continue
        parties[row['id']] = _Party(row['id'], row['name'] or row['conversation_id'][:8], row['conversation_id'],
                                    updated=_parse_moment(row['updated_at']))
    return parties


def _activity(conn: store.Connection, parties: Mapping[int, _Party]) -> None:
    """Each party's newest activity and open jobs. Stamps parsed here, never compared as text (formats vary)."""
    def seen(rows: Iterable[sqlite3.Row]) -> None:
        for row in rows:
            if row[0] in parties:
                parties[row[0]].newer(_parse_moment(row[1]))
    seen(conn.execute('SELECT session, at FROM statuses'))
    seen(conn.execute('SELECT session, at FROM starts'))
    seen(conn.execute('SELECT jobs.owner, job_history.at FROM job_history JOIN jobs ON jobs.id = job_history.job'))
    for row in conn.execute('SELECT owner, COUNT(*) FROM jobs WHERE closed_at IS NULL GROUP BY owner'):
        if row[0] in parties:
            parties[row[0]].queued = row[1]


def _handovers(conn: store.Connection, parties: Mapping[int, _Party],
               since: datetime) -> tuple[Counter[tuple[int, int]], Counter[tuple[int, int]]]:
    """Handovers between two parties, (sender, receiver) -> count: in the window (pair lines), and of all time (an
    idle session's partner: idle means no recent handover, review I1). Each party's window traffic and newest
    activity from every handover it sent or received."""
    sent: Counter[tuple[int, int]] = Counter()
    ever: Counter[tuple[int, int]] = Counter()
    for row in conn.execute("SELECT origin_from, owner, created_at FROM jobs WHERE origin = 'handover'"):
        sender, receiver, moment = row[0], row[1], _parse_moment(row[2])
        ends = [parties[key] for key in {sender, receiver} if key in parties]
        for party in ends:
            party.newer(moment)
        between = sender != receiver and sender in parties and receiver in parties
        if between:
            ever[(sender, receiver)] += 1
        if moment is None or moment < since:
            continue
        for party in ends:
            party.traffic += 1
        if between:
            sent[(sender, receiver)] += 1
    return sent, ever


def _rank(party: _Party) -> tuple[int, float, str]:
    """Busier first: more traffic, then newer activity, then name order (ties go to the name first in order)."""
    return -party.traffic, -party.last.timestamp() if party.last is not None else float('inf'), party.name.casefold()


def candidates(conn: store.Connection, now: datetime, holder: str | None) -> list[str]:
    """Every candidate line, uncapped: pairs (most handovers first), then idle sessions (longest first). A session
    in a pair line is not repeated as idle. `holder`: the coordinator's conversation id, never listed."""
    parties = _parties(conn, holder)
    _activity(conn, parties)
    sent, ever = _handovers(conn, parties, now - timedelta(days=SUGGEST_WINDOW_DAYS))
    for party in parties.values():
        party.last = party.last or party.updated
    totals: Counter[tuple[int, int]] = Counter()
    for (sender, receiver), count in sent.items():
        totals[(min(sender, receiver), max(sender, receiver))] += count
    pairs = sorted(((total, pair) for pair, total in totals.items() if total >= SUGGEST_HANDOVERS),
                   key=lambda item: (-item[0], *sorted(parties[key].name.casefold() for key in item[1])))
    pool = [row[0] for row in conn.execute('SELECT conversation_id FROM sessions')]

    def word(party: _Party) -> str:  # `--from`'s argument: bare name, else its id key
        return command_word(party.name, short_id(party.session_id, pool), pool)
    lines: list[str] = []
    paired: set[int] = set()
    for _, (one, other) in pairs:
        target, source = sorted((parties[one], parties[other]), key=_rank)
        first, second = sorted((parties[one], parties[other]), key=lambda party: party.name.casefold())
        lines.append(PAIR.format(a=first.name, b=second.name, ab=sent[(first.key, second.key)],
                                 ba=sent[(second.key, first.key)], window=SUGGEST_WINDOW_DAYS,
                                 command=COMMAND.format(target=target.name, source=word(source))))
        paired.update((one, other))
    idle = [(int((now - party.last).total_seconds() // 86400), party) for party in parties.values()
            if party.key not in paired and party.last is not None]
    for days, party in sorted((item for item in idle if item[0] >= SUGGEST_IDLE_DAYS),
                              key=lambda item: (-item[0], item[1].name.casefold())):
        partners = [(ever[(party.key, key)] + ever[(key, party.key)], parties[key]) for key in parties
                    if key != party.key]
        partners = [item for item in partners if item[0]]
        partner = min(partners, key=lambda item: (-item[0], *_rank(item[1])))[1] if partners else None
        queued = QUEUED.format(count=party.queued, s='' if party.queued == 1 else 's') if party.queued else ''
        lines.append(IDLE.format(name=party.name, days=days, queued=queued, command=NO_PARTNER if partner is None
                                 else COMMAND.format(target=partner.name, source=word(party))))
    return lines


def suggestion_lines(project: Path, now: datetime) -> list[str]:
    """The project's candidate lines, uncapped; none when it has no database yet."""
    coordinator = project_coordinator(project)
    with _reading(project) as conn:
        return [] if conn is None else candidates(conn, now, coordinator.holder if coordinator is not None else None)


def shown(lines: list[str]) -> list[str]:
    """The lines as printed: the first SUGGEST_SHOWN, then `+K more`; none -> NONE."""
    if not lines:
        return [NONE]
    rest = len(lines) - SUGGEST_SHOWN
    return lines[:SUGGEST_SHOWN] + ([MORE.format(count=rest)] if rest > 0 else [])


def brief_line(project: Path, now: datetime) -> str | None:
    """The coordinator brief's one line when any candidate exists, else None."""
    found = suggestion_lines(project, now)
    return BRIEF_LINE.format(count=len(found)) if found else None


def run_merge_suggest(root: Path, env: Mapping[str, str], now: datetime) -> int:
    """`merge --suggest`: the calling project's candidates. Reads only; exit 0."""
    caller = _session_caller(root, env, writes=False)
    print('\n'.join(shown(suggestion_lines(caller.root, now))))
    return 0

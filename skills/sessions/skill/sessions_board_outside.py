"""Pi sessions on the board (Pi sessions spec D1): the text block under the Antigravity one and `board --json`
`piSessions[]` items; Codex role members' `codexSessions[]` items (j636 spec S1d). Part of sessions.py, one module per
area; sessions_board calls these, nothing else."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

import harness_table
import sessions_role_store as roles
import sessions_store as store
from sessions_listing import _columns
from sessions_external import valid_name
from sessions_outside_rows import ag_item, harness_of, model_quoted, OutsideRow, PI, PI_HARNESS, PI_HEADING, pi_cells


PI_TIPS_SHOWN = 3  # The coordinator reads the brief every wake. Full hashes stay in board --json.


def pi_tip_lines(conn: store.Connection, sessions: list[OutsideRow], jobs: Sequence, today: str, tomorrow: str) -> list[str]:
    """G9: commits on jobs finished today by still-bound Pi rows. Never a verdict on landing."""
    names = {r.session_id: r.name for r in sessions if harness_of(r.session_id) == PI
             and valid_name(r.name) and r.name.startswith(PI_HARNESS)}
    if not names:
        return []
    done = [j for j in jobs if j['owner_id'] in names and j['closed_how'] == 'done'
            and j['closed_at'] and today <= j['closed_at'] < tomorrow]
    if not done:
        return []
    facts = store.job_facts(conn, [j['id'] for j in done])
    tips: dict[tuple[str, str], int] = {}
    for job in sorted(done, key=lambda j: (j['closed_at'], j['id']), reverse=True):
        sha = facts.get(job['id'], {}).get('committed', {}).get('last')
        if isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{40}', sha):
            tips.setdefault((names[job['owner_id']], sha), job['id'])
    lines = [f'Pi job done today  j{number}  {name}  committed {sha[:12]}'
             for (name, sha), number in list(tips.items())[:PI_TIPS_SHOWN]]
    if len(tips) > len(lines):
        lines.append(f'  +{len(tips) - len(lines)} more Pi commits (board --json)')
    return lines


def pi_block(rows: list[OutsideRow], held: Mapping[str, str | None]) -> list[str]:
    """The board's Pi sessions block: heading, one row each; `held`: why a row holds a place, by row id."""
    return [PI_HEADING.format(count=len(rows))] + _columns([pi_cells(row, held.get(row.session_id)) for row in rows])


def pi_item(row: OutsideRow, place: str | None) -> dict:
    """board --json `piSessions[]` (spec D1 [m5]): an `antigravity[]` item's keys + `model`, `costToday` (USD today;
    the month's cost counts toward the provider's cap, in the `pi` line), `noExtension` (Pi spec D5: refused for a
    missing extension mark since its last start); `model` marked as outside text, as `status` is (B-M1)."""
    return {**ag_item(row, place), 'model': model_quoted(row), 'costToday': row.cost_today,
            'noExtension': row.no_extension}


def pi_items(rows: list[OutsideRow], held: Mapping[str, str | None]) -> list[dict]:
    return [pi_item(row, held.get(row.session_id)) for row in rows]


def codex_items(members: Sequence[roles.Member], holders: Mapping[str, str | None]) -> list[dict]:
    """board --json `codexSessions[]` (j636 spec S1d): one item per Codex role member not left; `antigravity[]`'s keys
    + `holder`. Codex has no hooks in slice 1: never seen, never busy. `holders`: each role's seat holder, by role.
    One item per member id, its roles joined in `status` (the terminal board's projection refuses a repeated id)."""
    owner_joined = {name for name in harness_table.names() if harness_table.get(name).membership == 'owner-join'}
    by_id: dict[str, list[roles.Member]] = {}
    for row in members:
        if row.harness in owner_joined and row.left_at is None:
            by_id.setdefault(row.member_id, []).append(row)
    items = []
    for member_id, rows in by_id.items():
        held = [holders.get(row.role) == member_id for row in rows]
        items.append({'name': next((row.label for row in rows if row.label), f'codex:{rows[0].role}'), 'id': member_id,
                      'status': ', '.join(f"{'holder' if hold else 'member'} of {row.role}"
                                          for row, hold in zip(rows, held)),
                      'seenAt': None, 'busy': False, 'quietSeconds': None, 'open': 0, 'place': None,
                      'holder': any(held)})
    return items


def codex_members(conn: store.Connection | None) -> tuple[list[roles.Member], dict[str, str | None]]:
    """Every role's members and seat holders, for `codex_items`; none without a database."""
    if conn is None:
        return [], {}
    with store.classified(conn.path):
        names = [name for (name,) in conn.execute('SELECT DISTINCT role FROM role_members ORDER BY role')]
    holders = {name: seat.holder for name in names if (seat := roles.binding(conn, name)) is not None}
    return [row for name in names for row in roles.members(conn, name)], holders

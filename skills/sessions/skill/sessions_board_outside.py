"""Pi sessions on the board (Pi sessions spec D1): the text block under the Antigravity one and `board --json`
`piSessions[]` items. Part of sessions.py, one module per area; sessions_board calls these, nothing else."""

from __future__ import annotations

from collections.abc import Mapping

from sessions_directory import _columns
from sessions_outside_rows import ag_item, model_quoted, OutsideRow, PI_HEADING, pi_cells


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

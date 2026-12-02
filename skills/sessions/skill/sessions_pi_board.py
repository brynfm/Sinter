"""Pi runs on the board and in agent counts (spec D2 ownership, D7 board, j240). A live run counts as a running agent of
the session that dispatched it: merge and retire refuse that session while it lives. The board's one `pi` line, the
`pi` key of the board JSON, the dispatcher's unreviewed runs. Reads only, never raises: a board without Pi state, or
with an unreadable one, shows nothing. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from sessions_pi_state import ENDED_STATES, MODELS_FILE, load_models, provider_spend, read_ledger, runs, state_dir

MONEY = '${usd:.2f}'
UNREVIEWED = 'pi: {runs} done, not reviewed: pi verdict RUN accepted|rejected, then pi land RUN or pi clean RUN.'


def _today(stamp: object, now: datetime) -> bool:
    if not isinstance(stamp, str):
        return False
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    if moment.tzinfo is None:
        return False
    return moment.astimezone().date() == now.astimezone().date()


def pi_summary(state: Path, now: datetime) -> dict[str, Any] | None:
    """The board's Pi facts; None when there is no models.json, or the state cannot be read."""
    try:
        if not (state / MODELS_FILE).is_file():
            return None
        models = load_models(state)
        views = runs(state)
        providers = sorted({*models.budgets, *(entry.provider for entry in models.entries.values())})
        spend = [{'provider': provider, 'usd': round(provider_spend(state, provider, now), 6),
                  'budget': budget.monthly_usd if (budget := models.budgets.get(provider)) is not None else None}
                 for provider in providers]
    except Exception:  # the board always answers
        return None
    ended = [view for view in views if not view.live and view.record.get('state') in ENDED_STATES
             and _today(view.record.get('ended'), now)]
    return {'running': [{'run': view.run, 'model': view.record.get('model'), 'job': view.record.get('job')}
                        for view in views if view.live],
            'doneToday': sum(1 for view in ended if view.record.get('state') == 'done'),
            'failedToday': sum(1 for view in ended if view.record.get('state') != 'done'),
            'spend': spend}


def pi_line(summary: Mapping[str, Any]) -> str:
    """`pi: 1 running (j7-1 haiku), 2 done, 0 failed today; anthropic $1.20 of $20.00`."""
    running = summary['running']
    names = ', '.join(f"{item['run']} {item['model']}" for item in running)
    money = '; '.join(f"{item['provider']} " + MONEY.format(usd=item['usd'])
                      + (' of ' + MONEY.format(usd=item['budget']) if item['budget'] is not None else '')
                      for item in summary['spend'])
    return (f"pi: {len(running)} running" + (f' ({names})' if names else '')
            + f", {summary['doneToday']} done, {summary['failedToday']} failed today" + (f'; {money}' if money else ''))


def _state(state: Path | None) -> Path:
    return state if state is not None else state_dir(os.environ)


def live_for(session_id: str, state: Path | None = None) -> int:
    """How many live Pi runs this session dispatched: each counts as a running agent of it. 0 on any error."""
    try:
        return sum(1 for view in runs(_state(state)) if view.live and view.record.get('dispatcher') == session_id)
    except Exception:
        return 0


def unreviewed_for(session_id: str, state: Path | None = None) -> list[str]:
    """Run ids this session dispatched that ended `done` with no verdict line in the ledger (not failed ones)."""
    try:
        where = _state(state)
        judged = {line.get('run') for line in read_ledger(where) if line.get('kind') == 'verdict'}
        return [view.run for view in runs(where) if not view.live and view.record.get('state') == 'done'
                and view.record.get('dispatcher') == session_id and view.run not in judged]
    except Exception:
        return []


def board_lines(session_id: str, now: datetime, env: Mapping[str, str] | None = None) -> list[str]:
    """The board's Pi lines: the summary line, and the caller's unreviewed runs. Empty without models.json."""
    where = state_dir(os.environ if env is None else env)
    summary = pi_summary(where, now)
    if summary is None:
        return []
    waiting = unreviewed_for(session_id, where) if session_id else []
    return [pi_line(summary)] + ([UNREVIEWED.format(runs=', '.join(waiting))] if waiting else [])


def board_summary(now: datetime, env: Mapping[str, str] | None = None) -> dict[str, Any] | None:
    return pi_summary(state_dir(os.environ if env is None else env), now)

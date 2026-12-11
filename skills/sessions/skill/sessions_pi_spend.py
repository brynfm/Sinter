"""Pi paid spend (j402 spec D1, D2): one month total per provider = workers (the ledger, provider_spend) + Pi sessions
(their state files, outside_hook_cost.sessions_month); its level against the provider's monthly cap; the level file
the Pi hook reads (<pi state>/SPEND_LEVEL_FILE), thresholds in USD so the hook needs no constants. Part of sessions.py,
one module per area (j207)."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TYPE_CHECKING

import outside_hook_core as core
import outside_hook_cost as cost
from sessions_base import Refusal
from sessions_pi_state import _month, _write_atomic, load_models, provider_spend, RunView

if TYPE_CHECKING:
    from sessions_outside import OutsideCaller

WARN_AT = 0.80  # of the cap: warn
WIND_DOWN_AT = 0.90  # of the cap: wind down (no new paid work)

REFUSAL_TEXT = ('{provider} paid spend {total:.2f} of {cap:.2f} USD this month (workers {workers:.2f}, Pi sessions '
                '{sessions:.2f}{pct}){reason}: no new paid work. The user raises the cap (`pi models budget`; the '
                'board once it has the control) or it resets on {reset}.')
RUN_COULD_PASS = '; one more run at its per-run cap {max_run:.2f} could pass the cap'  # REFUSAL_TEXT's {reason}


@dataclass(frozen=True)
class Spend:
    workers: float
    sessions: float
    total: float


def month_key(now: datetime) -> str:
    """The local calendar month (sessions_pi_state._month, its zone) as core.COST_MONTH_FORMAT text: one key for the
    ledger part, the sessions part and the level file."""
    return '%04d-%02d' % _month(now)


def sessions_by_provider(state: Path, now: datetime) -> dict[str, float]:
    """Pi sessions' USD by provider this month: one read of every session state file."""
    return cost.sessions_month(state / core.SESSIONS_FOLDER, month_key(now))


def month_spend(state: Path, provider: str, now: datetime, views: list[RunView] | None = None,
                lines: list[dict[str, Any]] | None = None, sessions: dict[str, float] | None = None) -> Spend:
    """A provider's month total. `views`, `lines`, `sessions` (runs, read_ledger, sessions_by_provider): a caller
    totalling many providers reads them once. Cost booked `unknown` counts toward every provider (overstate, never
    hide), once only for `unknown` itself."""
    workers = provider_spend(state, provider, now, views, lines)
    found = sessions_by_provider(state, now) if sessions is None else sessions
    spent = found.get(provider, 0.0) + (found.get(cost.UNKNOWN_PROVIDER, 0.0)
                                        if provider != cost.UNKNOWN_PROVIDER else 0.0)
    return Spend(workers, spent, workers + spent)


def level(total: float, cap: float | None) -> str:
    """'none' (no cap) | 'ok' | 'warn' | 'wind-down' | 'spent'; cap 0 is spent."""
    if cap is None:
        return 'none'
    return cost.usd_level(total, cap, WARN_AT * cap, WIND_DOWN_AT * cap)


def _reset_day(now: datetime) -> str:
    """First day of the next local month, YYYY-MM-DD."""
    year, month = _month(now)
    year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return f'{year:04d}-{month:02d}-01'


def refusal_text(provider: str, spend: Spend, cap: float, now: datetime, max_run: float | None = None) -> str:
    """Why a worker start or resume is refused; cap 0 shows no percent. `max_run`: refused below wind-down because
    one more run at that per-run cap could pass the cap (RUN_COULD_PASS)."""
    pct = cost.percent(spend.total, cap)
    return REFUSAL_TEXT.format(provider=provider, total=spend.total, cap=cap, workers=spend.workers,
                               sessions=spend.sessions, pct='' if pct is None else f'; {pct}%',
                               reason='' if max_run is None else RUN_COULD_PASS.format(max_run=max_run),
                               reset=_reset_day(now))


def provider_level(state: Path, provider: str, now: datetime) -> tuple[str, Spend, float | None]:
    """(level, month spend, cap) for one provider; a damaged models.json raises its Refusal. Uncapped (local ones
    always): ('none', zero spend, None), no spend read (M2: a transient read error never stops such a row)."""
    budget = load_models(state).budgets.get(provider)
    cap = budget.monthly_usd if budget is not None else None
    if cap is None:
        return 'none', Spend(0.0, 0.0, 0.0), None
    spend = month_spend(state, provider, now)
    return level(spend.total, cap), spend, cap


def _stored(path: Path, month: str) -> dict[str, Any]:
    """The level file's providers for `month`; missing, damaged or another month -> {}."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    providers = data.get('providers') if isinstance(data, dict) and data.get('month') == month else None
    return providers if isinstance(providers, dict) else {}


def refresh_levels(state: Path, now: datetime, spends: dict[str, tuple[Spend, float | None]] | None = None) -> None:
    """Rewrite the level file for this month's capped providers (spends: {provider: (Spend, cap)} a caller already
    computed, holding EVERY capped provider: one left out drops from the file, so the Pi hook gives its sessions no
    line (T1-m2); None -> read here). A stored workersUsd is kept when month and capUsd match and it is not below the new
    one (month spend only grows); written only when the result differs. Never raises: on any failure the file is left
    as it was. No lock: a racing writer can regress workersUsd until the next runner refresh (accepted, spec D2)."""
    try:
        month = month_key(now)
        if spends is None:
            budgets = load_models(state).budgets
            capped = {provider: budget.monthly_usd for provider, budget in budgets.items()
                      if budget.monthly_usd is not None}
            sessions = sessions_by_provider(state, now) if capped else {}
            spends = {provider: (month_spend(state, provider, now, sessions=sessions), cap)
                      for provider, cap in capped.items()}
        path = state / core.SPEND_LEVEL_FILE
        stored = _stored(path, month)
        merged: dict[str, dict[str, float]] = {}
        for provider, (spend, cap) in sorted(spends.items()):
            if cap is None:
                continue
            entry = {'workersUsd': spend.workers, 'capUsd': cap, 'warnUsd': WARN_AT * cap,
                     'windDownUsd': WIND_DOWN_AT * cap}
            old = stored.get(provider)
            kept = old.get('workersUsd') if isinstance(old, dict) and old.get('capUsd') == cap else None
            if isinstance(kept, (int, float)) and not isinstance(kept, bool) and math.isfinite(kept) \
                    and kept >= spend.workers:
                entry['workersUsd'] = kept
            merged[provider] = entry
        if merged != stored:
            _write_atomic(path, json.dumps({'month': month, 'providers': merged}, indent=2) + '\n')
    except Exception:  # noqa: BLE001 -- a level file is advisory; its callers (go, run, board, runner) never fail on it
        return


GATE_LEVELS = ('wind-down', 'spent')  # no new paid work at these: go answers STOP, pi run and resume refuse


def go_gate(caller: OutsideCaller, now: datetime) -> str | None:
    """Pi go's paid-spend stop (j402 D4), sessions_outside.Harness.paid_spend: the wind-down text when the row's
    provider is at wind-down or spent; None when it may start. Row state missing or no `model`: None. There but not a
    JSON object: the first capped provider (by name) at those levels answers. Local or uncapped provider: None
    (level none). Damaged models.json: its MODELS_DAMAGED text. Refreshes the level file."""
    state: Path | None = caller.state  # an own-tree harness's {pi_state}
    if state is None:
        return None
    try:
        data = json.loads(core.state_file(state, caller.row_id).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        data = None
    try:
        if isinstance(data, dict):
            model = data.get(core.KEY_MODEL)
            if not isinstance(model, str) or not model:
                return None
            providers = [model.split('/', 1)[0]]
        else:
            providers = sorted(provider for provider, budget in load_models(state).budgets.items()
                               if budget.monthly_usd is not None)
        for provider in providers:
            found, spend, cap = provider_level(state, provider, now)
            if found in GATE_LEVELS and cap is not None:
                return cost.wind_down_text(provider, spend.total, cap)
        return None
    except Refusal as refused:  # models.json damaged: no new paid work until it is fixed
        return str(refused)
    finally:
        refresh_levels(state, now)

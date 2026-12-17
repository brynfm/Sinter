"""Pi paid spend (j402 spec D1, D2): one month total per provider = workers (the ledger, provider_spend) + Pi sessions
(their state files, outside_hook_cost.sessions_month); its level against the provider's monthly cap; the level file
the Pi hook reads (<pi state>/SPEND_LEVEL_FILE), thresholds in USD so the hook needs no constants. Part of sessions.py,
one module per area (j207)."""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from typing import Any, TYPE_CHECKING

import outside_hook_core as core
import outside_hook_cost as cost
import outside_hook_plan as plans
import outside_hook_process as process
from sessions_base import Refusal
from sessions_pi_state import PROVIDER, RUN, Models, RunView, _month, _write_atomic, load_models, provider_spend, runs

if TYPE_CHECKING:
    from sessions_outside import OutsideCaller

WARN_AT = 0.80  # of the cap: warn
WIND_DOWN_AT = 0.90  # of the cap: wind down (no new paid work)

REFUSAL_TEXT = ('{provider} paid spend {total:.2f} of {cap:.2f} USD this month (workers {workers:.2f}, Pi sessions '
                '{sessions:.2f}{pct}){reason}: no new paid work. The cap resets on {reset}. '
                'Only the user can raise it with sessions.py pi models budget {provider} --monthly-usd N.')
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


PLAN_LINE = ('ChatGPT plan ({provider}): {tokens5h:,} tokens 5 h, {tokens7d:,} 7 d '
             '(+ {cacheRead5h:,} / {cacheRead7d:,} cache reads), {workerRuns7d:,} runs 7 d')


def plan_line(item: Mapping[str, Any]) -> str:
    """The same plan pace and reset on the text board and in pi models."""
    text = PLAN_LINE.format(**item)
    mark = item['out']
    if mark is None:
        return text
    if mark['until'] is None:
        return text + f", out until cleared (after access returns, run sessions.py pi models plan-clear {item['provider']})"
    return text + ', out until ' + mark['until'][:-1].replace('T', ' ') + ' UTC'


def plan_usage(state: Path, now: datetime, models: Models, lines: list[dict[str, Any]], *,
               windows: dict[str, dict[str, int]] | None = None) -> list[dict[str, Any]]:
    """Session token estimates and distinct worker starts. A run contributes no session tokens or dollars."""
    if windows is None:
        windows = cost.plan_windows(state / core.SESSIONS_FOLDER, now)
    configured = {entry.provider for entry in models.entries.values() if entry.billing == 'plan'}
    workers: dict[str, set[str]] = {provider: set() for provider in cost.PLAN_PROVIDERS}
    current = now.astimezone(timezone.utc)
    for line in lines:
        if line.get('kind') != 'start' or line.get('billing') != 'plan':
            continue
        provider, run, stamp = line.get('provider'), line.get('run'), line.get('at')
        if provider not in cost.PLAN_PROVIDERS or not isinstance(run, str) or not RUN.fullmatch(run):
            continue
        if not isinstance(stamp, str):
            continue
        try:
            started = datetime.fromisoformat(stamp)
            if started.tzinfo is not None and timedelta() <= current - started <= timedelta(days=7):
                workers[provider].add(run)
        except (ValueError, OverflowError):
            continue
    result = []
    for provider in cost.PLAN_PROVIDERS:
        mark = plans.plan_out(state, provider, now)
        if provider in configured or provider in windows or workers[provider] or mark:
            result.append({'provider': provider, **windows.get(provider, cost.empty_window()),
                           'workerRuns7d': len(workers[provider]), 'out': mark})
    return result


def display_usage(state: Path, now: datetime, models: Models, lines: list[dict[str, Any]],
                  views: list[RunView] | None = None
                  ) -> tuple[dict[str, tuple[Spend, float | None]], list[dict[str, Any]]]:
    """Keep key spend and every monthly cap visible, even where a provider also has a plan entry."""
    sessions, windows = cost.session_totals(state / core.SESSIONS_FOLDER, month_key(now), now)
    plan = plan_usage(state, now, models, lines, windows=windows)
    providers = {*models.budgets, *(entry.provider for entry in models.entries.values()), *sessions}
    plan_only = {item['provider'] for item in plan} - {
        entry.provider for entry in models.entries.values() if entry.billing == 'key'}
    # A plan provider may still have key charges after its model entry and budget have been removed.
    providers.update(plan_only)
    if views is None and providers:
        views = runs(state)
    spends = {}
    for provider in sorted(providers):
        budget = models.budgets.get(provider)
        cap = budget.monthly_usd if budget else None
        found = month_spend(state, provider, now, views, lines, sessions)
        # Unknown dollars count against every cap, but alone do not establish key use by a plan provider.
        if provider in plan_only and cap is None and (budget is None or budget.max_run_usd is None) \
                and not found.workers and not sessions.get(provider):
            continue
        spends[provider] = found, cap
    return spends, plan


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


# R-C1: a lost owner, a quit twin's leftover entry, a pre-receipt extension: only a session start clears them
SESSION_START_HINT = 'If it repeats: type /reload in Pi while it is idle, or restart Pi.'
BILLING_CHANGED = ('Pi billing changed or could not be verified. No new job. Retry go after the session refreshes. '
                   + SESSION_START_HINT)
GATE_FAILED = 'Pi paid spend could not be checked: no new paid work until it can (run sessions.py pi models).'
ROW_BUSY = 'Pi session state is busy for a moment. No new job yet. Retry go.'  # R-M1: a hook or billing verb's ms
# First sentence: index.ts SELECTION_REFUSED (test-pinned) drops a receipt a shell saw refused
SELECTION_CHANGED = ('Pi cannot confirm the current model. No new job. Retry go in a fresh Pi shell tool call '
                     'with the current Sinter extension. ' + SESSION_START_HINT)


def _live_owner(record: object, env: Mapping[str, str] | None) -> bool:
    """A shell can outlive Pi. Match its PID, namespace and exact creation stamp, including after any probe."""
    pid = process.pid_from_text((env or {}).get(core.PI_PID_ENV))
    if not isinstance(record, dict) or pid is None or type(record.get(core.PROCESS_PID)) is not int:
        return False
    start, view = record.get(core.PROCESS_START), record.get(core.PROCESS_VIEW)
    if record[core.PROCESS_PID] != pid or type(start) is not int or not isinstance(view, str):
        return False
    try:
        # Check the exact creation stamp separately. Passing it to process_state would also run ps twice on macOS.
        return (process.same_view(view, process.pid_view()) and process.process_state(pid, None) is process.State.RUNNING
                and process.process_creation_time(pid) == start)
    except Exception:  # noqa: BLE001 -- a failed identity lookup cannot authorise a new job
        return False


def _selection(caller: OutsideCaller, env: Mapping[str, str] | None, data: dict[str, Any],
               now: datetime) -> dict[str, Any] | None:
    """A shell can only name a revision. The successful extension observation supplies its route and scope."""
    token = (env or {}).get('SINTER_PI_SELECTION', '')
    if (caller.state is None or not caller.mark or not caller.name or not re.fullmatch('[0-9a-f]{32}', token)
            or caller.row_id != core.row_id(caller.conversation, core.PI_PREFIX)
            or data.get(core.KEY_EXTENSION_MARK) != core.mark_digest(caller.mark)
            or core.KEY_ENDED_AT in data or core.KEY_SUCCESSOR in data):
        return None
    bound = data.get(core.KEY_BOUND)
    if (not isinstance(bound, dict) or bound.get(core.BOUND_NAME) != caller.name
            or not isinstance(bound.get(core.BOUND_TREE), str) or not bound[core.BOUND_TREE]
            or not isinstance(data.get(core.KEY_PROJECT), str) or Path(data[core.KEY_PROJECT]) != caller.project):
        return None
    generation = cost.selection_generation(data)
    if generation is None or not _live_owner(data[core.KEY_PROCESSES][0], env):
        return None
    # Revocation uses the extension's open handle, independent of the row lock. Read after the last OS lookup.
    row = cost.read_selection(core.state_file(caller.state, caller.row_id))
    if (row is None or row.get('generation') != generation or row.get('row') != caller.row_id
            or row.get('project') != data[core.KEY_PROJECT] or row.get('bound') != bound
            or row.get('mark') != data[core.KEY_EXTENSION_MARK] or row.get('process') != data[core.KEY_PROCESSES][0]):
        return None
    model = row.get('model')
    if not isinstance(model, str) or row.get('revision') != cost.selection_revision(token, model, generation):
        return None
    provider, _, name = model.partition('/')
    if not PROVIDER.fullmatch(provider) or not cost.model_text(provider, name):
        return None
    try:
        seen = datetime.fromisoformat(row['at'])
        # CLI time is captured before project discovery. The same host's monotonic clock includes that work.
        tick = row['tick']
        if (type(tick) not in (float, int) or not 0 <= cost.selection_tick() - tick <= cost.BILLING_HEARTBEAT_S
                or not timedelta() <= now - seen <= timedelta(seconds=cost.BILLING_HEARTBEAT_S)):
            return None
    except (KeyError, ValueError, TypeError, OverflowError):
        return None
    return row


@dataclass(frozen=True)
class _Evidence:
    selected: dict[str, Any] | None  # None: no receipt, the unknown route (R-I2)
    cursor: object
    history: object
    exempt: bool

    @classmethod
    def of(cls, data: dict[str, Any], selected: dict[str, Any], exempt: bool = False) -> _Evidence:
        provider = selected['model'].partition('/')[0]
        billing = data.get(core.KEY_BILLING)
        return cls(selected, data.get(core.KEY_MODEL), billing.get(provider) if isinstance(billing, dict) else None,
                   exempt)


def prepare_go(caller: OutsideCaller, now: datetime, env: Mapping[str, str] | None
               ) -> tuple[str | None, Callable[[ExitStack], str | None]]:
    """Any external probe finishes before claiming the project. Never wait for a row writer under that claim."""
    started = monotonic()
    evidence: list[_Evidence] = []
    try:
        stop = go_gate(caller, now, env, evidence)
    except Exception:  # noqa: BLE001 -- an unchecked spend starts no new work
        stop = GATE_FAILED

    def recheck(locks: ExitStack) -> str | None:
        state = caller.state
        if state is None or not evidence:
            return BILLING_CHANGED
        previous = evidence[-1]
        if previous.selected is None:  # R-I2: no receipt at the gate: the unknown route again
            try:
                return SELECTION_CHANGED if _capped_at_gate(state, now + timedelta(seconds=monotonic() - started)) \
                    else None
            except Exception:  # noqa: BLE001 -- budget or usage no longer verifiable
                return GATE_FAILED
        model = previous.selected['model']
        provider = model.partition('/')[0]
        if not previous.exempt:
            try:
                current = now + timedelta(seconds=monotonic() - started)
                found, spend, cap = provider_level(state, provider, current)
                if found in GATE_LEVELS and cap is not None:
                    return cost.wind_down_text(provider, spend.total, cap)
            except Exception:  # noqa: BLE001 -- budget or usage no longer verifiable
                return GATE_FAILED
        path = core.state_file(state, caller.row_id)
        try:
            # The observation writer and billing completions use the same lock. Keep it through the start.
            locks.enter_context(core.locked(core.lock_file(path), core.LOCK_WAIT_S))
            data = json.loads(path.read_text(encoding='utf-8'))
        except core.LockBusy:
            return ROW_BUSY
        except (OSError, ValueError, RecursionError):
            return BILLING_CHANGED
        if not isinstance(data, dict):
            return BILLING_CHANGED
        current = now + timedelta(seconds=monotonic() - started)
        route = {**data, core.KEY_MODEL: model}  # never write a selection over the accounting cursor
        plan = plans.plan_provider(route, current, include_idle=True)
        if plan is not None:
            notice = plans.plan_notice(state, plan, current)
            if notice is not None:
                return notice[1]
        if _Evidence.of(data, previous.selected, previous.exempt) != previous:
            return BILLING_CHANGED
        if previous.exempt and plans.plan_provider(route, current) != provider:
            return BILLING_CHANGED
        current = now + timedelta(seconds=monotonic() - started)
        if _selection(caller, env, data, current) != previous.selected:
            return SELECTION_CHANGED
        return None

    return stop, recheck


def go_gate(caller: OutsideCaller, now: datetime, env: Mapping[str, str] | None = None,
            evidence: list[_Evidence] | None = None) -> str | None:
    """Check one route. A read-only diagnostic can inspect the last recorded model. prepare_go always supplies an
    evidence list: a current selection routes even a local or uncapped job. No selection (R-I2: any receipt fault) ->
    the unknown route: the transcript's plan-limit notice, then every capped provider at a gate level holds new work
    (no plan exemption); below every cap the job goes."""
    state = caller.state
    if state is None:
        return SELECTION_CHANGED if evidence is not None else None
    path = core.state_file(state, caller.row_id)
    model = None
    selected = None
    try:
        if evidence is None:
            data = json.loads(path.read_text(encoding='utf-8'))
        else:
            with core.locked(core.lock_file(path), core.LOCK_WAIT_S):
                data = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(data, dict):
                    selected = _selection(caller, env, data, now)
            if selected is not None:
                evidence.append(_Evidence.of(data, selected))
                data = {**data, core.KEY_MODEL: selected['model']}
    except core.LockBusy:  # R-M1: held for ms by a hook event or the billing verb
        return ROW_BUSY
    except FileNotFoundError:
        if evidence is None:
            return None
        data = None
    except (OSError, ValueError, RecursionError):
        data = None
    try:
        if evidence is not None and selected is None:
            evidence.append(_Evidence(None, None, None, False))
            plan = plans.plan_provider(data, now, include_idle=True) if isinstance(data, dict) else None
            notice = plans.plan_notice(state, plan, now) if plan is not None else None
            if notice is not None:
                return notice[1]
            return SELECTION_CHANGED if _capped_at_gate(state, now) else None
        if isinstance(data, dict):
            model = data.get(core.KEY_MODEL)
            if not isinstance(model, str) or not model:
                return None
            plan = plans.plan_provider(data, now, include_idle=True)
            if plan is not None:
                notice = plans.plan_notice(state, plan, now)
                if notice is not None:
                    return notice[1]
            providers = [model.split('/', 1)[0]]
        else:
            providers = _capped(state)
        for provider in providers:
            found, spend, cap = provider_level(state, provider, now)
            if found in GATE_LEVELS and cap is not None:
                if isinstance(model, str) and plans.plan_provider(data, now) == provider:
                    import sessions_pi_billing as billing  # call time: the billing verb sits above spend
                    written = billing.confirm_plan(path, provider, model, now, os.environ if env is None else env,
                                                   selected=selected)
                    if written is not None:
                        if evidence is not None and selected is not None:
                            if written.get(core.KEY_MODEL) != evidence[0].cursor:
                                return BILLING_CHANGED
                            evidence.append(_Evidence.of(written, selected, exempt=True))
                        notice = plans.plan_notice(state, provider, now)
                        return notice[1] if notice else None
                return cost.wind_down_text(provider, spend.total, cap)
        return None
    except Refusal as refused:  # models.json damaged: no new paid work until it is fixed
        return str(refused)
    finally:
        refresh_levels(state, now)


def _capped(state: Path) -> list[str]:
    """Every provider with a monthly USD cap: the unknown route's providers."""
    return sorted(provider for provider, budget in load_models(state).budgets.items() if budget.monthly_usd is not None)


def _capped_at_gate(state: Path, now: datetime) -> bool:
    """R-I2: a route no receipt names may be any capped provider's, a plan's too: no plan exemption."""
    for provider in _capped(state):
        found, _, cap = provider_level(state, provider, now)
        if found in GATE_LEVELS and cap is not None:
            return True
    return False

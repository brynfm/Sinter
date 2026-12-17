"""j484 plan gates beside the cost parser (F-M5: split from outside_hook_cost.py, which books the usage): whether a
Pi session row bills its provider's ChatGPT plan now (`latest_kind`, `plan_provider`: the hook's spend lines, `go`, the
billing verb), and the plan-limit hold, `<pi state>/plan-state.json` marks (`plan_out`, `plan_notice`, `mark_plan_out`,
`clear_plan_out`; spec "Plan tracking"). Stdlib plus outside_hook_core and outside_hook_cost only: the hook loads it
from its own folder."""
from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import outside_hook_core as core
from outside_hook_cost import BILLING_HEARTBEAT_S, BILLING_KEPT, PLAN_PROVIDERS, model_text, pending_probes
from outside_hook_cost import _moment, _probes  # the parser's own time and probe-history readers: one rule


def latest_kind(billing: object, provider: str, now: datetime | None = None, *, include_idle: bool = False) -> str:
    """The newest probe's kind in `billing[provider]`: 'plan' | 'key' | 'unknown'; none or damaged -> 'none'."""
    probes = _probes(billing.get(provider)) if isinstance(billing, dict) else []
    if not probes or len(probes) > BILLING_KEPT or (probes[-1][1] == 'plan' and provider not in PLAN_PROVIDERS):
        return 'none'
    stamp, kind = probes[-1]
    if now is not None and kind == 'plan':  # a dollar exemption needs fresh, unambiguous evidence
        if stamp > now or (not include_idle and (now - stamp).total_seconds() > BILLING_HEARTBEAT_S):
            return 'none'
        if any(other != 'plan' for moment, other in probes if moment == stamp):
            return 'none'
    return kind


# -- j484 D5: a provider's actual ChatGPT plan limit, separate from API dollar caps --

PLAN_OUT_TEXT = ('{provider} is at its ChatGPT plan limit until {until}. No new plan job. '
                 'After access returns, run `sessions.py pi models plan-clear {provider}` from your terminal.')
_PLAN_UNREADABLE = ('Cannot check the {provider} ChatGPT plan limit. No new plan job. '
                    'Check plan-state.json. After access returns, retry `sessions.py pi models plan-clear {provider}` '
                    'from your terminal.')


def plan_provider(data: Mapping[str, Any], now: datetime, *, include_idle: bool = False) -> str | None:
    """After an idle gap still enforce a reported plan limit, but never waive a dollar cap on old evidence."""
    model = data.get(core.KEY_MODEL)
    if not isinstance(model, str):
        return None
    provider, _, name = model.partition('/')
    if provider not in PLAN_PROVIDERS or model_text(provider, name) is None:
        return None
    # A pending refresh cannot waive a dollar stop. Keep the known plan for plan-limit warnings and stops.
    if not include_idle and pending_probes(data.get(core.KEY_BILLING), provider) != {}:
        return None
    kind = latest_kind(data.get(core.KEY_BILLING), provider, now, include_idle=include_idle)
    return provider if kind == 'plan' else None


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError('duplicate plan state field')
    return data


def _plan_state(path: Path) -> dict[str, Any] | None:
    """Missing = no marks. An unreadable document must never be replaced with an empty one."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique_fields)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _plan_time(value: object) -> datetime:
    """Validate the stored UTC timestamp before using it in a decision, notification key or message."""
    if isinstance(value, str) and value.endswith(('Z', '+00:00')) and 'T' in value:
        moment = _moment(value)
        if moment is not None:
            return moment
    raise ValueError('invalid plan timestamp')


def _plan_stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def _plan_mark(value: object) -> tuple[datetime, datetime | None]:
    if not isinstance(value, dict) or 'until' not in value:
        raise ValueError('invalid plan mark')
    since = _plan_time(value.get('since'))
    until = None if value['until'] is None else _plan_time(value['until'])
    if until is not None and until <= since:
        raise ValueError('invalid plan reset')
    return since, until


def _active_mark(folder: Path, provider: str, now: datetime) -> dict[str, str | None] | None:
    if provider not in PLAN_PROVIDERS:
        return None
    data = _plan_state(folder / core.PLAN_STATE_FILE)
    if data is None:
        raise ValueError('unreadable plan state')
    if provider not in data:
        return None
    since, until = _plan_mark(data[provider])
    if until is not None and now >= until:
        return None
    return {'since': _plan_stamp(since), 'until': _plan_stamp(until) if until is not None else None}


def plan_out(folder: Path, provider: str, now: datetime) -> dict[str, str | None] | None:
    """Only a valid, unexpired mark for display. Job gates use plan_notice to distinguish read failures."""
    try:
        return _active_mark(folder, provider, now)
    except ValueError:
        return None


def plan_notice(folder: Path, provider: str, now: datetime) -> tuple[str, str] | None:
    """Notification key and stop text shared by the hook, go and worker starts. Unknown state blocks new plan jobs."""
    try:
        mark = _active_mark(folder, provider, now)
    except ValueError:
        return f'plan-state:{provider}:unreadable', _PLAN_UNREADABLE.format(provider=provider)
    if mark is None:
        return None
    until = mark['until']
    reset = until[:-1].replace('T', ' ') + ' UTC' if until is not None else 'cleared'
    return f"plan-out:{provider}:{mark['since']}", PLAN_OUT_TEXT.format(provider=provider, until=reset)


def mark_plan_out(folder: Path, provider: str, until: datetime | None, now: datetime) -> bool:
    """Only a reported reset or explicit manual clear ends a mark. An older report cannot replace a newer one.
    False = not recorded, a busy lock included (F-M7: a hook caller keeps the rest of its answer)."""
    try:
        return _mark(folder, provider, until, now)
    except core.LockBusy:
        return False


def _mark(folder: Path, provider: str, until: datetime | None, now: datetime) -> bool:
    if provider not in PLAN_PROVIDERS or now.tzinfo is None or (until is not None and until.tzinfo is None):
        return False
    path = folder / core.PLAN_STATE_FILE
    with core.locked(core.lock_file(path)):
        data = _plan_state(path)
        if data is None:
            return False
        try:
            mark = {'since': _plan_stamp(now), 'until': _plan_stamp(until) if until is not None else None}
            since, reset = _plan_mark(mark)
            if provider in data:
                previous, end = _plan_mark(data[provider])
                if previous > since:
                    return False
                if previous == since and (end is None or (reset is not None and end >= reset)):
                    return True  # simultaneous reports: keep the longer limit, indefinite strongest
        except (OverflowError, ValueError):
            return False
        return core.write_atomic(path, {**data, provider: mark})


def clear_plan_out(folder: Path, provider: str) -> bool:
    """Idempotent and local only. Read under the writers' lock so a concurrent mark on another provider survives."""
    if provider not in PLAN_PROVIDERS:
        return False
    path = folder / core.PLAN_STATE_FILE
    with core.locked(core.lock_file(path)):
        data = _plan_state(path)
        if data is None:
            return False
        if provider not in data:
            return True
        del data[provider]
        return core.write_atomic(path, data)

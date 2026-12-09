"""Outside sessions' cost parser (Pi sessions spec D8; plan R8): a Pi session file's spend, entry by entry. Split out
of outside_hook_core.py (j362 T9, ruling T9-a: the core passed its soft line limit); the state file's cost keys stay
there. Users: the Pi hook (idle counts cost and the model), sessions_pi_runner (one cost parser, R8).

Stdlib plus outside_hook_core only, never imports a sessions module: the Pi hook loads both files from one folder
(Pi's agent folder) or the folder above pi/ (repo, Claude install), `python -I`."""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable, Mapping
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any

import outside_hook_core as core

COST_READ_MAX = 8 * 1024 * 1024  # bytes parsed per call: a long file is caught up over later calls (hook budget)
SESSION_HEADER_MAX = 65536  # bytes of a session file's first line read (sessions_pi_caller.PI_HEADER_MAX)
UNKNOWN_PROVIDER = 'unknown'  # a cost whose message names no provider (a tool result's subagents)
MODEL_MAX = 80  # T2a-M1: `model` is outside-written text: provider/id, this long at most, of these shapes only
_MODEL_PART = re.compile(r'[A-Za-z0-9_.:@+-]+')  # a provider
_MODEL_ID = re.compile(r'[A-Za-z0-9_.:@+/-]+')  # an id: '/' too (gateways: openrouter's anthropic/...; final review I2)

# -- spend levels (j402 D2): thresholds in USD come from the level file; the fractions live in sessions_pi_spend only --
WIND_DOWN_TEXT = ("Pi paid spend at {pct}% of {provider}'s cap: finish your current step, commit, then stop: "
                  "no further step, no new job.")
SPENT_ZERO_TEXT = ("Pi paid spend has reached {provider}'s cap: finish your current step, commit, then stop: "
                   "no further step, no new job.")  # cap 0: no percent
WARN_TEXT = "Sinter: Pi paid spend {pct}% of {provider}'s cap this month (workers + sessions)."


def usd(value: object) -> float:
    """A cost: Pi's {total, ...} or a subagent's plain number; anything else, negative or not finite -> 0."""
    if isinstance(value, dict):
        value = value.get('total')
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return 0.0
    return float(value)


def subagent_usages(message: Mapping[str, Any]) -> list[object]:
    """Usage of each subagent result a tool reports (Pi's subagent example: details.results[].usage)."""
    details = message.get('details')
    results = details.get('results') if isinstance(details, dict) else None
    return [result.get('usage') for result in results if isinstance(result, dict)] if isinstance(results, list) else []


def entry_cost(entry: object) -> float:
    """USD one session-file entry adds: an assistant message's usage; a tool result's own usage and its subagents'
    (overstated, never hidden); anything else 0."""
    message = entry.get('message') if isinstance(entry, dict) and entry.get('type') == 'message' else None
    if not isinstance(message, dict) or message.get('role') not in ('assistant', 'toolResult'):
        return 0.0
    usages = [message.get('usage')] + (subagent_usages(message) if message.get('role') == 'toolResult' else [])
    return sum(usd(usage.get('cost')) for usage in usages if isinstance(usage, dict))


def model_text(provider: object, model: object) -> str | None:
    """`provider/model` when provider is _MODEL_PART text, model _MODEL_ID text and the whole at most MODEL_MAX long;
    else None. The provider = the text before the first '/'."""
    if not (isinstance(provider, str) and _MODEL_PART.fullmatch(provider) and isinstance(model, str)
            and _MODEL_ID.fullmatch(model)):
        return None
    text = f'{provider}/{model}'
    return text if len(text) <= MODEL_MAX else None


def entry_model(entry: object) -> tuple[object, object] | None:
    """(provider, model) an entry names: an assistant message's, a model_change's; None for any other entry."""
    if isinstance(entry, dict) and entry.get('type') == 'model_change':
        return entry.get('provider'), entry.get('modelId')
    message = entry.get('message') if isinstance(entry, dict) and entry.get('type') == 'message' else None
    return (message.get('provider'), message.get('model')) if isinstance(message, dict) \
        and message.get('role') == 'assistant' else None


def cost_update(state: object, file: str | os.PathLike[str], *, zone: tzinfo | None = None,
                seen: Callable[[object], None] | None = None) -> dict[str, Any]:
    """A state's `cost` ({COST_OFFSET, COST_BY_DAY, COST_BY_MONTH_PROVIDER}) after the entries `file` gained since its
    offset: USD by `zone`'s calendar day (None: this machine's) and by month and provider. Only entries not before
    the header's timestamp count (a fork's copied history never twice); a file shorter than the offset, or a damaged
    state -> parsed from 0, totals reset (R2-m9); a last line without its newline waits (m5); COST_READ_MAX bytes a
    call. `seen`: each whole entry parsed. Unreadable file -> the state as read."""
    kept = state if isinstance(state, dict) else {}
    offset = kept.get(core.COST_OFFSET)
    by_day, by_month = kept.get(core.COST_BY_DAY), kept.get(core.COST_BY_MONTH_PROVIDER)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0 or not _amounts(by_day) \
            or not isinstance(by_month, dict) or not all(_amounts(spent) for spent in by_month.values()):
        offset, by_day, by_month = 0, {}, {}
    days = dict(by_day) if isinstance(by_day, dict) else {}  # _amounts checked: the isinstance is for mypy
    months = {month: dict(spent) for month, spent in by_month.items() if isinstance(spent, dict)} \
        if isinstance(by_month, dict) else {}
    try:
        with open(file, 'rb') as stream:
            if os.fstat(stream.fileno()).st_size < offset:
                offset, days, months = 0, {}, {}
            header = _json_line(stream.readline(SESSION_HEADER_MAX))
            start = _moment(header.get('timestamp')) if isinstance(header, dict) else None
            stream.seek(offset)
            read = 0
            while read < COST_READ_MAX:
                line = stream.readline()
                if not line.endswith(b'\n'):
                    break
                read, offset = read + len(line), offset + len(line)
                entry = _json_line(line)
                if seen is not None and isinstance(entry, dict):
                    seen(entry)
                when, spent = _moment(entry.get('timestamp')) if isinstance(entry, dict) else None, entry_cost(entry)
                if when is None or spent <= 0 or (start is not None and when < start):
                    continue
                local = when.astimezone(zone)
                day, month = local.strftime(core.COST_DAY_FORMAT), local.strftime(core.COST_MONTH_FORMAT)
                found = entry_model(entry)
                provider = found[0] if found and isinstance(found[0], str) and _MODEL_PART.fullmatch(found[0]) \
                    and len(found[0]) <= MODEL_MAX else UNKNOWN_PROVIDER
                days[day] = days.get(day, 0.0) + spent
                months.setdefault(month, {})[provider] = months.get(month, {}).get(provider, 0.0) + spent
    except OSError:
        pass
    return {core.COST_OFFSET: offset, core.COST_BY_DAY: days, core.COST_BY_MONTH_PROVIDER: months}


def sessions_month(folder: Path, month: str) -> dict[str, float]:
    """USD by provider in `month` (COST_MONTH_FORMAT) over every Pi session's state file in `folder` (j402 D1): counts
    toward the provider's cap. Sanitised here (no sessions_store in the hook): a provider key of _MODEL_PART only, at
    most MODEL_MAX long; a value finite and not below 0; a damaged file or value skipped."""
    totals: dict[str, float] = {}
    for path in sorted(folder.glob(f'{core.PI_PREFIX}*.json')) if folder.is_dir() else ():
        try:
            data = json.loads(path.read_text(encoding='utf-8')) if core.ROW_ID.fullmatch(path.stem) else None
        except (OSError, ValueError, RecursionError):  # M6: one deeply nested file skipped, never every line
            continue
        kept = data.get(core.KEY_COST) if isinstance(data, dict) else None
        by_month = kept.get(core.COST_BY_MONTH_PROVIDER) if isinstance(kept, dict) else None
        spent = by_month.get(month) if isinstance(by_month, dict) else None
        for provider, value in spent.items() if isinstance(spent, dict) else ():
            if isinstance(provider, str) and len(provider) <= MODEL_MAX and _MODEL_PART.fullmatch(provider) \
                    and _amounts({provider: value}):
                totals[provider] = totals.get(provider, 0.0) + float(value)
    return dict(sorted(totals.items()))


def usd_level(total: float, cap: float, warn_usd: float, wind_down_usd: float) -> str:
    """'spent' | 'wind-down' | 'warn' | 'ok' for a month total against a cap and its USD thresholds."""
    if total >= cap:
        return 'spent'
    if total >= wind_down_usd:
        return 'wind-down'
    return 'warn' if total >= warn_usd else 'ok'


def percent(total: float, cap: float) -> int | None:
    """Shown percent: floored, nudged so a threshold times cap reads as the threshold; None at cap 0."""
    return math.floor(100 * total / cap + 1e-9) if cap else None


def wind_down_text(provider: str, total: float, cap: float) -> str:
    """Wind-down and spent alike (spent at cap > 0 shows its percent); cap 0 -> SPENT_ZERO_TEXT."""
    pct = percent(total, cap)
    if pct is None:
        return SPENT_ZERO_TEXT.format(provider=provider)
    return WIND_DOWN_TEXT.format(pct=pct, provider=provider)


def warn_text(provider: str, total: float, cap: float) -> str:
    """Cap 0 is never at warn (always spent): SPENT_ZERO_TEXT then, never a None percent."""
    pct = percent(total, cap)
    return SPENT_ZERO_TEXT.format(provider=provider) if pct is None else WARN_TEXT.format(pct=pct, provider=provider)


def _amounts(found: object) -> bool:
    """A kept total: {key: finite number not below 0}; else damaged (M1: one bad value froze every later idle)."""
    return isinstance(found, dict) and all(not isinstance(value, bool) and isinstance(value, (int, float))
                                           and math.isfinite(value) and value >= 0 for value in found.values())


def _json_line(line: bytes) -> object:
    try:
        return json.loads(line.decode('utf-8'))
    except ValueError:  # UnicodeDecodeError and JSONDecodeError both
        return None


def _moment(text: object) -> datetime | None:
    """A session file's ISO timestamp (Pi: 2026-12-01T10:00:00.000Z), aware; no zone given -> UTC."""
    if not isinstance(text, str):
        return None
    try:
        moment = datetime.fromisoformat(text[:-1] + '+00:00' if text.endswith('Z') else text)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)

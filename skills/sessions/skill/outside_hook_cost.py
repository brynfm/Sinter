"""Outside sessions' cost parser (Pi sessions spec D8; plan R8): a Pi session file's spend, entry by entry. Split out
of outside_hook_core.py (j362 T9, ruling T9-a: the core passed its soft line limit); the state file's cost keys stay
there. Users: the Pi hook (idle counts cost and the model), sessions_pi_runner (one cost parser, R8).

Stdlib plus outside_hook_core only, never imports a sessions module: the Pi hook loads both files from one folder
(Pi's agent folder) or the folder above pi/ (repo, Claude install), `python -I`."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from time import monotonic as selection_tick
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, BinaryIO, NamedTuple

import outside_hook_core as core

COST_READ_MAX = 8 * 1024 * 1024  # bytes parsed per call: a long file is caught up over later calls (hook budget)
SESSION_HEADER_MAX = 65536  # bytes of a session file's first line read (sessions_pi_caller.PI_HEADER_MAX)
UNKNOWN_PROVIDER = 'unknown'  # a cost whose message names no provider (a tool result's subagents)
MODEL_MAX = 80  # T2a-M1: `model` is outside-written text: provider/id, this long at most, of these shapes only
_MODEL_PART = re.compile(r'[A-Za-z0-9_.:@+-]+')  # a provider
_MODEL_ID = re.compile(r'[A-Za-z0-9_.:@+/-]+')  # an id: '/' too (gateways: openrouter's anthropic/...; final review I2)

# -- j484 D5: plan entries booked as tokens, apart from dollars; held while their bracket is open (R2) --
HELD_MOST = 4096  # set-aside lines a state keeps: past it the oldest books key
BILLING_HEARTBEAT_S = 60  # board.ts BILLING_HEARTBEAT_MS; no periodic probe while idle
HOLD_MIN_S = 60  # 2 * sessions_pi_billing.BILLING_PROBE_SECONDS (test-pinned: this module cannot import it)
PLAN_PROVIDERS = ('openai', 'openai-codex')  # sessions_pi_state.PLAN_PROVIDERS (test-pinned, stdlib only)
BILLING_KINDS = ('plan', 'key', 'unknown')  # sessions_pi_billing.KINDS (test-pinned): a probe's kind
PLAN_TOKENS = ('input', 'output', 'cacheRead', 'cacheWrite')  # a plan bucket's counts, its PLAN_COST beside them
PLAN_COST = 'cost'  # Pi's catalog estimate, never counted as USD
_PLAN_HOUR = re.compile('[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}')  # core.PLAN_HOUR_FORMAT's text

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
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not _finite(value) or value <= 0:
        return 0.0
    return float(value)


def subagent_usages(message: Mapping[str, Any]) -> list[object]:
    """Usage of each subagent result a tool reports (Pi's subagent example: details.results[].usage)."""
    return [result.get('usage') for result in _subagent_results(message)]


def _subagent_results(message: Mapping[str, Any]) -> list[dict[str, Any]]:
    details = message.get('details')
    results = details.get('results') if isinstance(details, dict) else None
    return [result for result in results if isinstance(result, dict)] if isinstance(results, list) else []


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


def selection_generation(data: Mapping[str, Any]) -> str | None:
    """Only one Pi start owns admission. A late heartbeat may repair the general mark but cannot take ownership."""
    owner = data.get(core.KEY_SELECTION_OWNER)
    processes = data.get(core.KEY_PROCESSES)
    if (not isinstance(owner, dict) or owner.get('mark') != data.get(core.KEY_EXTENSION_MARK)
            or not isinstance(processes, list) or len(processes) != 1 or not isinstance(processes[0], dict)):
        return None
    value = owner.get('generation')
    return value if isinstance(value, str) and re.fullmatch('[a-f0-9]{32}', value) else None


def selection_revision(token: str, model: str, generation: str) -> str:
    """Bind a shell's opaque token to the exact observed model and start. Also checked by the Pi extension."""
    return core.mark_digest(f'{token}:{model}:{generation}')


def read_selection(path: Path) -> dict[str, Any] | None:
    """A short-lived Pi shell observation beside the state file. It is never a cost or login record."""
    try:
        with path.with_suffix('.selection').open('rb') as f:
            raw = f.read(16385)
        if len(raw) <= 16384:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
    except (OSError, ValueError, RecursionError):
        pass
    return None


def entry_model(entry: object) -> tuple[object, object] | None:
    """(provider, model) an entry names: an assistant message's, a model_change's; None for any other entry."""
    if isinstance(entry, dict) and entry.get('type') == 'model_change':
        return entry.get('provider'), entry.get('modelId')
    message = entry.get('message') if isinstance(entry, dict) and entry.get('type') == 'message' else None
    return (message.get('provider'), message.get('model')) if isinstance(message, dict) \
        and message.get('role') == 'assistant' else None


def entry_kind(history: object, when: datetime, started: datetime | None = None, *,
               pending: tuple[datetime, ...] = (), since: datetime | None = None) -> str:
    """j484 D5: 'plan' | 'key' | 'held' for an entry appended at `when` whose request started at `started` (None:
    `when`; R15), from its provider's probe history ([[stamp, kind], ...]). Plan only when the last probe at or before
    the start is plan, every probe after it up to `when` is plan and the first probe after `when` is plan; no probe
    after `when` yet -> held; else key. No history, or any item damaged -> key (M9)."""
    probes = _probes(history)
    begin = when if started is None or started > when else started
    # Reservations can move either boundary inward. If even this tightest interval contains a known
    # non-plan observation (including a tie), no pending answer could make the request plan-billed.
    times = [moment for moment, _ in probes] + list(pending)
    opening = max((t for t in times if t <= begin), default=None)
    closing = min((t for t in times if t > when), default=None)
    late = since is not None and closing is not None and (closing - since).total_seconds() >= HOLD_MIN_S
    if opening is None or late:
        return 'key'
    if any(kind != 'plan' for moment, kind in probes
           if moment >= opening and (closing is None or moment <= closing)):
        return 'key'
    return 'held' if closing is None or any(opening <= t <= closing for t in pending) else 'plan'


BILLING_KEPT = 16  # the live history, separate from the bounded prefix kept for replay
PENDING_MOST = 16
EVIDENCE_MOST = 32  # per plan provider, independent of the number of held lines


def pending_probes(billing: object, provider: str) -> dict[str, datetime] | None:
    """Reserved @ names cannot be provider names. A missing map is empty, a malformed one is indeterminate."""
    key = '@' + provider
    if not isinstance(billing, dict) or key not in billing:
        return {}
    found = billing[key]
    if not isinstance(found, dict) or not 0 < len(found) <= PENDING_MOST:
        return None
    pending = {}
    for token, slot in found.items():
        stamp = slot[0] if isinstance(slot, list) and len(slot) == 3 else slot
        moment = _moment(stamp)
        if not isinstance(token, str) or not re.fullmatch('[0-9a-f]{32}', token) \
                or moment is None or stamp != _stamp(moment):
            return None
        pending[token] = moment
    return pending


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


def _probes(history: object) -> list[tuple[datetime, str]]:
    """A probe history's (moment, kind) pairs in time order (ties: as listed); [] when absent or any item damaged."""
    if not isinstance(history, list):
        return []
    probes = []
    for item in history:
        moment = _moment(item[0]) if isinstance(item, list) and len(item) == 2 else None
        if moment is None or item[1] not in BILLING_KINDS:
            return []
        probes.append((moment, str(item[1])))
    return sorted(probes, key=lambda probe: probe[0])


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
    """Only a reported reset or explicit manual clear ends a mark. An older report cannot replace a newer one."""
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


def cost_update(state: object, file: str | os.PathLike[str], *, zone: tzinfo | None = None,
                seen: Callable[[object], None] | None = None, billing: object = None, current: str | None = None,
                now: datetime | None = None, final: bool = False, read_max: int | None = None) -> dict[str, Any]:
    """A state's `cost` after the entries `file` gained since its offset. Key entries: USD by `zone`'s calendar day
    (None: this machine's) and by month and provider. j484 D5: `billing` = the row's probe histories (None: every
    entry key, as before); a plan-bracketed entry books its tokens per provider per UTC hour
    (COST_PLAN_BY_PROVIDER, never USD, pruned past PLAN_KEEP_HOURS before `now`); an open bracket's line is held (R2,
    _Ledger) and judged again by each later call. Provider: the entry's own; a tool result's = `current` (the state's
    model's, then each entry naming one). Only entries not before the header's timestamp count (a fork's copied
    history never twice); a file shorter than the offset, or a damaged state -> parsed from 0, totals reset (R2-m9);
    a last line without its newline waits (m5); at shutdown the header, held lines and new lines share
    the `read_max` byte limit (default COST_READ_MAX). `seen`: each whole entry once, excluding held re-reads.
    Unreadable file -> the state as read, buckets pruned."""
    ledger = _Ledger(state, zone, billing, now if now is not None else datetime.now(timezone.utc), final)
    limit = COST_READ_MAX if read_max is None else max(0, read_max)
    try:
        with open(file, 'rb') as stream:
            if os.fstat(stream.fileno()).st_size < ledger.offset:
                ledger.reset()
            header_line = stream.readline(min(SESSION_HEADER_MAX, limit) if final else SESSION_HEADER_MAX)
            header = _json_line(header_line)
            start = _moment(header.get('timestamp')) if isinstance(header, dict) else None
            read = len(header_line) if final else 0
            read += ledger.reread(stream, limit - read, start)
            if not ledger.offset and isinstance(state, dict) and state.get(core.COST_OFFSET):
                current = None  # rebuilding from the header, never inherit a later model
            if final and not ledger.offset and header_line.endswith(b'\n') and isinstance(header, dict) \
                    and header.get('type') == 'session':
                # The header already used part of the shutdown budget. Consume it once, including on a rebuild.
                ledger.offset = len(header_line)
                if seen is not None:
                    seen(header)
            stream.seek(ledger.offset)
            while read < limit:
                # At shutdown leave a line that won't fit for a resume. A normal pass must always make progress.
                line = stream.readline(limit - read if final else -1)
                if not line.endswith(b'\n'):
                    break
                at = ledger.offset
                read, ledger.offset = read + len(line), ledger.offset + len(line)
                entry = _json_line(line)
                if not isinstance(entry, dict):
                    continue
                if seen is not None:
                    seen(entry)
                found = entry_model(entry)
                if found is not None:
                    current = _provider(found[0])
                when = _moment(entry.get('timestamp'))
                if when is not None and (start is None or when >= start):
                    ledger.judge(entry, when, current, at)
    except OSError:
        pass
    ledger.overflow()
    return ledger.state()


class _Held(NamedTuple):
    at: int
    provider: str
    since: datetime
    parts: tuple[int, ...] | None  # tool only: unpaid result indexes (-1 for the tool's own usage)


def evidence_digest(state: dict[str, Any], evidence: dict[str, Any]) -> str:
    """Detect detached evidence, including a lost offset or a change to unpaid tool parts."""
    bound = [state.get(key) for key in (core.COST_OFFSET, core.COST_HELD_CALL_AT, core.COST_HELD)]
    return hashlib.sha256(json.dumps([bound, evidence], sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def held_evidence(state: dict[str, Any]) -> dict[str, Any] | None:
    if core.COST_HELD_EVIDENCE not in state:
        return {}  # legacy offsets replay from the live history
    saved = state[core.COST_HELD_EVIDENCE]
    if not isinstance(saved, list) or len(saved) != 2 or not isinstance(saved[1], dict):
        return None
    digest, evidence = saved
    offset = state.get(core.COST_OFFSET)
    for provider, history in evidence.items():
        if provider not in PLAN_PROVIDERS or not isinstance(history, list) or len(history) > EVIDENCE_MOST:
            return None
        for item in history:
            if not isinstance(item, list) or not _probes([item[:2]]):
                return None
            if len(item) == 2:
                continue
            if len(item) == 4 and type(item[3]) is int and item[3] == 0 and item[1] == 'plan':
                item = item[:3]  # scoped confirmation at the coverage boundary
            if len(item) != 3 or type(item[2]) is not int or not (
                    (item[1] == 'plan' and type(offset) is int and 0 < item[2] <= offset)
                    or (item[1] == 'unknown' and item[2] == 0)):
                return None
    return dict(evidence) if digest == evidence_digest(state, evidence) else None


def _applicable(history: list[Any], at: int) -> list[Any]:
    """Expired scopes disappear, but a coverage boundary must survive for later offsets."""
    kept = []
    for item in history:
        if len(item) == 2 or at < item[2]:
            kept.append(item)
        elif item[-1] == 0:
            kept.append([item[0], 'unknown', 0])
    return kept


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec='milliseconds')


class _Ledger:
    """One pass over a session. Only unresolved usage is held. Age starts at the call that first saw each line,
    even if the transcript clock runs ahead. Overflow uses the amounts already parsed, never another file read."""

    offset: int
    days: dict[str, float]
    months: dict[str, dict[str, float]]
    plan: dict[str, dict[str, dict[str, float]]]
    held: list[_Held]
    fallback: list[tuple[float, datetime, str]]
    evidence: dict[str, Any]

    def __init__(self, state: object, zone: tzinfo | None, billing: object, now: datetime, final: bool) -> None:
        self.zone, self.billing, self.now, self.final = zone, billing, now, final
        self.reset()
        kept = state if isinstance(state, dict) else {}
        offset = kept.get(core.COST_OFFSET)
        by_day, by_month = kept.get(core.COST_BY_DAY), kept.get(core.COST_BY_MONTH_PROVIDER)
        plan = kept.get(core.COST_PLAN_BY_PROVIDER, {})
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return
        if core.COST_HELD_CALL_AT in kept and not kept.get(core.COST_HELD):
            return  # a hold lost its offsets: rebuild, or the saved cursor would skip the unpaid usage
        held = _holds(kept.get(core.COST_HELD, []), offset, _moment(kept.get(core.COST_HELD_CALL_AT)))
        if held is None or not isinstance(by_day, dict) or not _amounts(by_day) or not isinstance(by_month, dict) \
                or not all(_amounts(spent) for spent in by_month.values()) or not isinstance(plan, dict) or not _plan_ok(plan):
            return
        evidence = held_evidence(kept)
        if evidence is None or (evidence and not held):
            self.billing = None  # damaged coverage: rebuild conservatively, never skip a lost offset
            return
        self.evidence = evidence
        self.offset, self.days, self.held = offset, dict(by_day), held
        self.months = {month: dict(spent) for month, spent in by_month.items()}
        self.plan = {provider: {hour: dict(bucket) for hour, bucket in hours.items()}
                     for provider, hours in plan.items()}

    def reset(self) -> None:
        self.offset, self.days, self.months, self.plan, self.held, self.fallback = 0, {}, {}, {}, [], []
        self.evidence = {}

    def reread(self, stream: BinaryIO, limit: int, start: datetime | None) -> int:
        """Only shutdown shares its byte budget with held lines. Rebuild on a bad position or inconsistent message."""
        read = 0
        pending, self.held = self.held, []
        for index, held in enumerate(pending):
            if self.final and read >= limit:
                self.held.extend(pending[index:])
                break
            try:
                stream.seek(held.at - 1)
                boundary = stream.read(1)
                line = stream.readline(limit - read - 1 if self.final else -1)
            except OSError:
                self.held.extend(pending[index:])
                raise
            if self.final:
                read += 1 + len(line)
                if read == limit and not line.endswith(b'\n'):
                    self.held.extend(pending[index:])
                    break
            entry = _whole_entry(line)
            when = _moment(entry.get('timestamp')) if entry is not None else None
            if boundary != b'\n' or held.at + len(line) > self.offset or entry is None or when is None \
                    or (start is not None and when < start) or not _matches(entry, held):
                self.reset()
                break
            self.judge(entry, when, held.provider, held.at, held)
        active = {h.provider for h in self.held}
        self.evidence = {p: h for p, h in self.evidence.items() if p in active}
        return read

    def judge(self, entry: Mapping[str, Any], when: datetime, provider: str | None, at: int,
              held: _Held | None = None) -> None:
        message = entry.get('message') if entry.get('type') == 'message' else None
        if not isinstance(message, dict) or message.get('role') not in ('assistant', 'toolResult'):
            return
        tool = message['role'] == 'toolResult'
        payer = UNKNOWN_PROVIDER if tool else provider or UNKNOWN_PROVIDER
        if provider is None or provider not in PLAN_PROVIDERS:
            self._usd(entry_cost(entry), when, payer)
            return
        history = self.billing.get(provider) if isinstance(self.billing, dict) else None
        pending = pending_probes(self.billing, provider)
        archive = None
        if pending is None or (history is not None and (not isinstance(history, list)
                              or len(history) > BILLING_KEPT or not _probes(history))):
            pending, history = {}, []
        elif held and provider in self.evidence and history:
            archive = _applicable(self.evidence[provider], at)
        waiting = tuple(pending.values())
        deadline_from = held.since if held else None
        since = deadline_from or self.now
        release = self.final or (self.now - since).total_seconds() >= HOLD_MIN_S
        unpaid = []
        amount = 0.0
        results = _subagent_results(message) if tool else []
        parts = held.parts if held and held.parts is not None else range(-1, len(results))
        for index in parts:
            source = message if index == -1 else results[index]
            usage = source.get('usage')
            if not isinstance(usage, dict):
                continue
            assistants = _assistants(source) if index != -1 else ([] if tool else [message])
            same = index == -1 or (assistants and all(reply.get('provider') == provider for reply in assistants))
            kind = _request_kind(history, when, assistants, waiting, deadline_from, archive) if same else 'key'
            spent = usd(usage.get('cost'))
            if kind == 'plan':
                self._tokens(usage, when, provider, spent)
            elif kind == 'held' and not release:
                unpaid.append(index)
                amount += spent
            else:
                self._usd(spent, when, payer)
        if unpaid:
            self.held.append(_Held(at, provider, since, tuple(unpaid) if tool else None))
            self.fallback.append((amount, when, payer))

    def overflow(self) -> None:
        """The oldest excess lines book key. Only their still-unpaid parts contribute."""
        excess = len(self.held) - HELD_MOST
        if excess > 0:
            for charge in self.fallback[:excess]:
                self._usd(*charge)
            del self.held[:excess]

    def _tokens(self, usage: dict, when: datetime, provider: str, spent: float) -> None:
        hour = when.astimezone(timezone.utc).strftime(core.PLAN_HOUR_FORMAT)
        bucket = self.plan.setdefault(provider, {}).setdefault(hour, {})
        for name in PLAN_TOKENS:
            bucket[name] = bucket.get(name, 0) + _count(usage.get(name))
        bucket[PLAN_COST] = bucket.get(PLAN_COST, 0.0) + spent

    def _usd(self, spent: float, when: datetime, provider: str) -> None:
        if spent <= 0:
            return
        try:
            local = when.astimezone(self.zone)
        except (OverflowError, OSError, ValueError):  # outside the local calendar's range
            return
        day, month = local.strftime(core.COST_DAY_FORMAT), local.strftime(core.COST_MONTH_FORMAT)
        self.days[day] = self.days.get(day, 0.0) + spent
        self.months.setdefault(month, {})[provider] = self.months.get(month, {}).get(provider, 0.0) + spent

    def state(self) -> dict[str, Any]:
        hour = self.now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        cutoff = (hour - timedelta(hours=core.PLAN_KEEP_HOURS)).strftime(core.PLAN_HOUR_FORMAT)
        plan = {provider: kept for provider, hours in self.plan.items()
                if (kept := {name: bucket for name, bucket in hours.items() if name >= cutoff})}
        result: dict[str, Any] = {core.COST_OFFSET: self.offset, core.COST_BY_DAY: self.days,
                                  core.COST_BY_MONTH_PROVIDER: self.months}
        if plan:
            result[core.COST_PLAN_BY_PROVIDER] = plan
        if self.held:
            oldest = self.held[0].since
            result[core.COST_HELD_CALL_AT] = _stamp(oldest)
            lines = []
            for item in self.held:
                line: list[Any] = [item.at, item.provider]
                if item.since != oldest or item.parts is not None:
                    line.append(_stamp(item.since))
                if item.parts is not None:
                    line.append(list(item.parts))
                lines.append(line)
            result[core.COST_HELD] = lines
            first = {h.provider: h.at for h in reversed(self.held)}
            evidence = {p: _applicable(h, first[p]) for p, h in self.evidence.items() if p in first}
            if evidence:
                result[core.COST_HELD_EVIDENCE] = [evidence_digest(result, evidence), evidence]
        return result


def sessions_month(folder: Path, month: str) -> dict[str, float]:
    """USD by provider in `month` (COST_MONTH_FORMAT) over every Pi session's state file in `folder` (j402 D1): counts
    toward the provider's cap. Sanitised here (no sessions_store in the hook): a provider key of _MODEL_PART only, at
    most MODEL_MAX long; a value finite and not below 0; a damaged file or value skipped."""
    return session_totals(folder, month, None)[0]


def plan_windows(folder: Path, now: datetime) -> dict[str, dict[str, int]]:
    """Estimated Pi session tokens over the current UTC hour and the preceding 4 or 167 hours."""
    return session_totals(folder, None, now)[1]


def empty_window() -> dict[str, int]:
    return {'tokens5h': 0, 'tokens7d': 0, 'cacheRead5h': 0, 'cacheRead7d': 0}


def _add_windows(windows: dict[str, dict[str, int]], plan: object, current: datetime) -> None:
    if not isinstance(plan, dict):
        return
    for provider in PLAN_PROVIDERS:
        hours = plan.get(provider)
        if not isinstance(hours, dict):
            continue
        for hour, bucket in hours.items():
            if not isinstance(bucket, dict) or not _PLAN_HOUR.fullmatch(hour):
                continue
            moment = _moment(hour)
            if moment is None or not timedelta() <= current - moment < timedelta(days=7):
                continue
            tokens = sum(int(_count(bucket.get(key))) for key in ('input', 'output', 'cacheWrite'))
            reads = int(_count(bucket.get('cacheRead')))
            if not (tokens or reads):
                continue
            if provider not in windows:
                windows[provider] = empty_window()
            counts = windows[provider]
            counts['tokens7d'] += tokens
            counts['cacheRead7d'] += reads
            if current - moment < timedelta(hours=5):
                counts['tokens5h'] += tokens
                counts['cacheRead5h'] += reads


def session_totals(folder: Path, month: str | None, now: datetime | None
                   ) -> tuple[dict[str, float], dict[str, dict[str, int]]]:
    """One pass for both displays. The dollar gate requests only the month and never parses plan buckets."""
    totals: dict[str, float] = {}
    windows: dict[str, dict[str, int]] = {}
    current = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0) if now else None
    for path in sorted(folder.glob(f'{core.PI_PREFIX}*.json')) if folder.is_dir() else ():
        try:
            data = json.loads(path.read_text(encoding='utf-8')) if core.ROW_ID.fullmatch(path.stem) else None
        except (OSError, ValueError, RecursionError):  # M6: one deeply nested file skipped, never every line
            continue
        kept = data.get(core.KEY_COST) if isinstance(data, dict) else None
        if not isinstance(kept, dict):
            continue
        if current is not None:
            _add_windows(windows, kept.get(core.COST_PLAN_BY_PROVIDER), current)
        if month is None:
            continue
        by_month = kept.get(core.COST_BY_MONTH_PROVIDER)
        spent = by_month.get(month) if isinstance(by_month, dict) else None
        for provider, value in spent.items() if isinstance(spent, dict) else ():
            if isinstance(provider, str) and len(provider) <= MODEL_MAX and _MODEL_PART.fullmatch(provider) \
                    and _amounts({provider: value}):
                totals[provider] = totals.get(provider, 0.0) + float(value)
    return dict(sorted(totals.items())), windows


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
                                           and _finite(value) and value >= 0 for value in found.values())


def _plan_ok(found: Mapping[object, object]) -> bool:
    """Kept plan buckets: {provider: {PLAN_HOUR_FORMAT hour: {name: finite number not below 0}}}; else damaged."""
    fields = {*PLAN_TOKENS, PLAN_COST}
    return all(provider in PLAN_PROVIDERS and isinstance(hours, dict)
               and all(isinstance(hour, str) and _PLAN_HOUR.fullmatch(hour) and _moment(hour) is not None
                       and isinstance(bucket, dict) and bucket.keys() == fields and _amounts(bucket)
                       for hour, bucket in hours.items()) for provider, hours in found.items())


def _holds(found: object, offset: int, oldest: datetime | None) -> list[_Held] | None:
    """Decode ordered holds. Same-age assistants need only [offset, provider]. Tools also carry unpaid indexes."""
    if not isinstance(found, list) or len(found) > HELD_MOST:
        return None
    held: list[_Held] = []
    for item in found:
        if not isinstance(item, list) or len(item) not in (2, 3, 4) or oldest is None:
            return None
        at, provider = item[:2]
        since = _moment(item[2]) if len(item) >= 3 else oldest
        if type(at) is not int or not (held[-1].at if held else 0) < at < offset or provider not in PLAN_PROVIDERS \
                or since is None or (not held and since != oldest):
            return None
        parts = None
        if len(item) == 4:
            indexes = item[3]
            if not isinstance(indexes, list) or not indexes or any(type(i) is not int or i < -1 for i in indexes) \
                    or indexes != sorted(set(indexes)):
                return None
            parts = tuple(indexes)
        held.append(_Held(at, provider, since, parts))
    return held


def _matches(entry: dict[str, Any], held: _Held) -> bool:
    """A replay must still identify billable usage of the same provider. A mismatch invalidates all totals."""
    message = entry.get('message') if entry.get('type') == 'message' else None
    if not isinstance(message, dict):
        return False
    if held.parts is None:
        return message.get('role') == 'assistant' and message.get('provider') == held.provider \
            and isinstance(message.get('usage'), dict)
    if message.get('role') != 'toolResult':
        return False
    results = _subagent_results(message)
    for index in held.parts:
        if index == -1:
            if not isinstance(message.get('usage'), dict):
                return False
        else:
            if index >= len(results) or not isinstance(results[index].get('usage'), dict):
                return False
            assistants = _assistants(results[index])
            if not assistants or any(reply.get('provider') != held.provider for reply in assistants):
                return False
    return True


def _provider(value: object) -> str | None:
    """A provider as named: _MODEL_PART text at most MODEL_MAX long; else None."""
    return value if isinstance(value, str) and _MODEL_PART.fullmatch(value) and len(value) <= MODEL_MAX else None


def _assistants(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    messages = result.get('messages')
    return [m for m in messages if isinstance(m, dict) and m.get('role') == 'assistant'] \
        if isinstance(messages, list) else []


def _replay_window(history: list[Any], archive: list[Any], begin: datetime, when: datetime) -> list[Any]:
    """Use an independently covering live suffix, or join it to the retained prefix at a proven overlap."""
    live = _probes(history)
    if archive and live[0][0] <= begin:
        return history + [item[:2] for item in archive if len(item) >= 3 and item[1] == 'plan']
    prefix = []
    joined = False
    for item in archive:
        if item[-1] != 0:
            prefix.append(item[:2])
            continue
        boundary = _moment(item[0])
        overlap = boundary is not None and live[0][0] <= boundary <= live[-1][0]
        # A scoped confirmation closes earlier requests even when the next observation is beyond a gap.
        if item[1] == 'plan' and boundary is not None and (overlap or when < boundary):
            prefix.append(item[:2])
        elif not overlap:
            prefix.append([item[0], 'unknown'])
        if not overlap:
            break
        joined = True
    return prefix + history if joined else prefix


def _request_kind(history: object, when: datetime, assistants: list[dict[str, Any]],
                  pending: tuple[datetime, ...], since: datetime | None, archive: list[Any] | None = None) -> str:
    """R15 includes nested requests. A combined subagent charge needs plan coverage from its earliest start."""
    begin = when
    for message in assistants:
        if 'timestamp' not in message:
            continue
        value = message['timestamp']
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return 'key'
        try:
            started = datetime.fromtimestamp(value / 1000, timezone.utc)
        except (OverflowError, OSError, ValueError):
            return 'key'
        if started > when:
            return 'key'
        begin = min(begin, started)
    if archive is not None and isinstance(history, list):
        history = _replay_window(history, archive, begin, when)
    return entry_kind(history, when, begin, pending=pending, since=since)


def _finite(value: int | float) -> bool:
    try:
        return math.isfinite(value)
    except OverflowError:  # a JSON integer outside the range of a float
        return False


def _count(value: object) -> float:
    """A token count: a finite number not below 0; anything else 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not _finite(value) or value < 0:
        return 0
    return value


def _whole_entry(line: bytes) -> dict[str, Any] | None:
    entry = _json_line(line) if line.endswith(b'\n') else None
    return entry if isinstance(entry, dict) else None


def _json_line(line: bytes) -> object:
    try:
        return json.loads(line.decode('utf-8'))
    except (ValueError, RecursionError):  # invalid UTF-8, invalid JSON or excessive nesting
        return None


def _moment(text: object) -> datetime | None:
    """A session file's ISO timestamp (Pi: 2026-12-01T10:00:00.000Z), aware; no zone given -> UTC."""
    if not isinstance(text, str):
        return None
    try:
        moment = datetime.fromisoformat(text[:-1] + '+00:00' if text.endswith('Z') else text)
        return moment.astimezone(timezone.utc) if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError):  # an ISO offset can put the UTC instant outside years 1..9999
        return None

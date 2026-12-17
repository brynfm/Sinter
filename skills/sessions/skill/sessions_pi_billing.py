"""`pi session billing --provider P` (j484 spec D4): how an interactive Pi session's provider bills, recorded for the
hook's cost pass. Sinter's extension calls it (async, never blocking a turn). Kind: a PROVIDER_ENV variable of P set
in this env -> `key` (Pi bills that key; ANTHROPIC_OAUTH_TOKEN adds CLAUDE_POLICY_LINE); P outside PLAN_PROVIDERS and
anthropic -> `key`, Pi not started (R14); else `pi auth check --provider P --json --no-refresh` (BILLING_PROBE,
BILLING_PROBE_SECONDS, R4): ready + oauth on a plan provider -> `plan`, ready + oauth on anthropic -> `key` +
CLAUDE_POLICY_LINE, ready + api_key -> `key`, anything else -> `unknown` (never plan: fail closed). Under the state
lock append `[stamp, kind]` to `billing[P]`, keeping the last BILLING_KEPT by stamp (injected UTC ms, R5). A late
reservation cannot precede settled evidence. Only negative results can use the next logical millisecond. Skipped
writes report `recorded: false`, exit 0. Pi caller gate and refusals as the lease verb. Output: one JSON line
`{provider, kind, recorded, line, key}`. Part of sessions.py (j207)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import subprocess
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import outside_hook_core as core
import outside_hook_cost as cost
import outside_hook_plan as plans
from sessions_base import Refusal
from sessions_outside_rows import STATE_LOCK_WAIT_S
from sessions_pi_models import HOME_PROVIDER, PROVIDER_ENV, _auth_answer, _probe_pi
from sessions_pi_state import PLAN_PROVIDERS, PROVIDER, Budget, Models
from sessions_store import sanitize

BILLING_PROBE_SECONDS = 30  # R4: below the extension's spawn timeout, so a hung Pi still records unknown
BILLING_KEPT = cost.BILLING_KEPT  # per provider: the newest kept
KINDS = ('plan', 'key', 'unknown')
NAME_SHOWN_MOST = 64
CLAUDE_POLICY_LINE = ("Pi logs in to anthropic by a Claude subscription login: Sinter keeps Claude logins out of Pi "
                      "workers, and this session's anthropic use counts as anthropic dollars. To bill an API key "
                      'instead: /login anthropic with an API key.')
CLAUDE_OAUTH_KEY = 'billing:anthropic:oauth'
CLAUDE_OAUTH_ENV = 'ANTHROPIC_OAUTH_TOKEN'  # a PROVIDER_ENV['anthropic'] name: a Claude subscription token
BAD_PROVIDER = ("{provider!r} is not a provider name Pi prints (lowercase letters, digits, '.', '_', '-'): pass the "
                'provider of the model as `pi --list-models` shows it: pi session billing --provider PROVIDER.')


def default_probe(argv: list[str]) -> tuple[int, str]:
    """Pi run once, BILLING_PROBE_SECONDS at most (a timeout or OSError answers exit 127)."""
    return _probe_pi(argv, timeout=BILLING_PROBE_SECONDS)


BILLING_PROBE: Callable[[list[str]], tuple[int, str]] = default_probe  # the seam tests replace (conftest I3)


def api_billed(provider: str, models: Models, billing: str = 'key') -> bool:
    """A Pi worker's provider bills per token (D1): a zero cost with tokens = catalog miss. A local one never spends
    (D5), nor a plan login (j484 D3)."""
    return billing != 'plan' and provider not in models.local


def run_budget(budget: Budget, billing: str) -> Budget:
    """The caps a worker run applies: a plan run bills no dollars (j484 D3), so its count caps alone."""
    return dataclasses.replace(budget, monthly_usd=None, max_run_usd=None) if billing == 'plan' else budget


def run_billing(env: Mapping[str, str], now: datetime, provider: str) -> int:
    """Probe P's billing, record it, print `{provider, kind, recorded, line, key}`; key `billing:<P>:<kind>`, or
    CLAUDE_OAUTH_KEY with the policy line (the extension shows a key once per session). Refusal before any probe or
    write: not a Pi caller (the lease verb's texts), a provider name outside sessions_pi_state.PROVIDER."""
    from sessions_pi_lease import _session  # call time: its import chain sets process env; the runner imports this
    session = _session(env)
    if not PROVIDER.fullmatch(provider):
        raise Refusal(BAD_PROVIDER.format(provider=sanitize(provider)[:NAME_SHOWN_MOST]))
    stamp = now.astimezone(timezone.utc).isoformat(timespec='milliseconds')  # before the probe (R5)
    path = core.state_file(core.pi_state_dir(env), core.row_id(session, core.PI_PREFIX))
    token = _reserve(path, provider, stamp) if provider in PLAN_PROVIDERS else None
    # The command reports the observed kind even on a busy or unreadable row. Never commit an unregistered result.
    kind, line = probe_kind(env, provider)
    recorded = (provider not in PLAN_PROVIDERS or token is not None) and \
        _save(path, provider, stamp, kind, token=token) is not None
    key = CLAUDE_OAUTH_KEY if line == CLAUDE_POLICY_LINE else f'billing:{provider}:{kind}'
    print(json.dumps({'provider': provider, 'kind': kind, 'recorded': recorded, 'line': line, 'key': key}))
    return 0


def probe_kind(env: Mapping[str, str], provider: str) -> tuple[str, str | None]:
    """(kind, policy line or None) for `provider`, as the module docstring orders it."""
    names = [name for name in PROVIDER_ENV.get(provider, ()) if env.get(name)]
    if names:  # ruling T5-M2: a Claude OAuth token in the env is a Claude login: key + the policy line
        return 'key', CLAUDE_POLICY_LINE if CLAUDE_OAUTH_ENV in names else None
    if provider not in PLAN_PROVIDERS and provider != HOME_PROVIDER:
        return 'key', None
    try:
        code, out = BILLING_PROBE(['auth', 'check', '--provider', provider, '--json', '--no-refresh'])
    except (OSError, subprocess.SubprocessError):
        return 'unknown', None
    answer = _auth_answer(out, provider, code)
    if answer.get('status') != 'ready':
        return 'unknown', None
    auth_type = answer.get('authType')
    if auth_type == 'api_key':
        return 'key', None
    if auth_type != 'oauth':
        return 'unknown', None
    if provider in PLAN_PROVIDERS:
        return 'plan', None
    return 'key', CLAUDE_POLICY_LINE


def confirm_plan(path: Path, provider: str, model: str, now: datetime, env: Mapping[str, str], *,
                 selected: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Only at dollar wind-down. A previous probe may have lost the row lock, leaving a stale plan on disk.
    Recheck before granting the exemption and require a successful write on the same, still affirmative row."""
    stamp = now.astimezone(timezone.utc).isoformat(timespec='milliseconds')
    token = _reserve(path, provider, stamp)
    if token is None:
        return None
    kind, _ = probe_kind(env, provider)
    written = _save(path, provider, stamp, kind, (model, now), token, selected=selected)
    return written if kind == 'plan' else None


def _reserve(path: Path, provider: str, stamp: str) -> str | None:
    """One independent slot per observation, including equal timestamps. Never hold the lock across a probe."""
    token = uuid.uuid4().hex
    return token if _save(path, provider, stamp, None, token=token) is not None else None


def _save(path: Path, provider: str, stamp: str, kind: str | None,
          expected: tuple[str, datetime] | None = None, token: str | None = None, *,
          selected: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Return the exact state committed under the writer lock. A subsequent read may see a different probe."""
    try:
        with core.locked(core.lock_file(path), STATE_LOCK_WAIT_S):
            return _record(path, provider, stamp, kind, expected, token, selected=selected)
    except core.LockBusy:
        return None


def _record(path: Path, provider: str, stamp: str, kind: str | None,
            expected: tuple[str, datetime] | None = None, token: str | None = None, *,
            selected: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Under the state lock: `[stamp, kind]` into billing[provider], sorted by stamp, last BILLING_KEPT; malformed
    entries of that provider dropped, everything else kept. File missing -> made; damaged or not an object -> None,
    nothing written."""
    try:
        data: Any = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    found = data.get(core.KEY_BILLING)
    billing = dict(found) if isinstance(found, dict) else {}
    data[core.KEY_BILLING] = billing
    backdated_plan = False
    limit = None
    if token is not None:
        pending = cost.pending_probes(billing, provider)
        if pending is None:
            return None
        key, moment = '@' + provider, datetime.fromisoformat(stamp)
        slots = billing.get(key, {})
        if kind is None:
            for old, start in list(pending.items()):
                if (moment - start).total_seconds() >= cost.HOLD_MIN_S:
                    del pending[old], slots[old]
                    _append(data, provider, start.isoformat(timespec='milliseconds'), 'unknown')
            if len(pending) >= cost.PENDING_MOST or token in pending:
                return None
            # Once the hook has booked usage, a new reservation cannot be inserted into a closed
            # interval. Order it at the next representable millisecond after published evidence.
            # Other in-flight reservations are *not* a floor: simultaneous probes can still tie.
            state = data.get(core.KEY_COST)
            if isinstance(state, dict) and (state.get(core.COST_BY_DAY) or state.get(core.COST_PLAN_BY_PROVIDER)):
                probes = cost._probes(billing.get(provider))
                if probes and moment <= probes[-1][0]:
                    try:
                        moment = probes[-1][0] + timedelta(milliseconds=1)
                    except OverflowError:
                        return None
            slots[token] = _slot(state, provider, token, cost._stamp(moment))
        else:
            published = pending.pop(token, None)
            if published is None or published < moment:
                return None  # expired, replaced, lost or never registered
            slot = slots.pop(token)
            if isinstance(slot, list) and slot == _bound(provider, token, stamp, slot[1]):
                limit = slot[1]
            if published > moment:
                # Release the slot but do not renew or erase plan evidence at a logical timestamp.
                backdated_plan = kind == 'plan'
                stamp = published.isoformat(timespec='milliseconds')
        if slots:
            billing[key] = slots
        else:
            billing.pop(key, None)
    eligible, superseded = True, False
    if expected is not None:
        model, now = expected
        same = data.get(core.KEY_MODEL) == model
        if selected is not None:
            # The transcript may still be on the previous provider. Only the captured revision can authorize go.
            generation = cost.selection_generation(data)
            same = (generation is not None and generation == selected.get('generation')
                    and selected.get('process') == data[core.KEY_PROCESSES][0]
                    and selected.get('model') == model and cost.read_selection(path) == selected
                    and data.get(core.KEY_EXTENSION_MARK) == selected.get('mark')
                    and data.get(core.KEY_PROJECT) == selected.get('project')
                    and data.get(core.KEY_BOUND) == selected.get('bound')
                    and core.KEY_ENDED_AT not in data and core.KEY_SUCCESSOR not in data)
        eligible = same and plans.latest_kind(billing, provider, now) == 'plan'
        # A newer observation wins the gate, but an earlier registered answer can still close a request.
        probes = cost._probes(billing.get(provider))
        superseded = same and bool(probes) and probes[-1][0] > datetime.fromisoformat(stamp)
    if kind is not None and not backdated_plan:
        if eligible or superseded or kind != 'plan':
            _append(data, provider, stamp, kind)
        elif limit is not None:
            _retain(data, provider, stamp, kind, limit=limit)
    if not core.write_atomic(path, data) or backdated_plan:
        return None
    if expected is not None:
        route = data if selected is None else {**data, core.KEY_MODEL: expected[0]}
        if not eligible or plans.plan_provider(route, expected[1]) != provider:
            return None
    return data


def _bound(provider: str, token: str, stamp: str, offset: object) -> list[Any] | None:
    """Bind the exclusive cursor to this reservation. A legacy stamp or damaged slot grants no scoped coverage."""
    if type(offset) is not int or not 0 < offset < 2 ** 63:
        return None
    digest = hashlib.sha256(f'{provider}:{token}:{stamp}:{offset}'.encode()).hexdigest()
    return [stamp, offset, digest]


def _slot(state: object, provider: str, token: str, stamp: str) -> str | list[Any]:
    if isinstance(state, dict) and cost.held_evidence(state) is not None:
        offset = state.get(core.COST_OFFSET)
        if type(offset) is int:
            held = cost._holds(state.get(core.COST_HELD), offset, cost._moment(state.get(core.COST_HELD_CALL_AT)))
            if held and any(h.provider == provider for h in held):
                return _bound(provider, token, stamp, offset) or stamp
    return stamp


def _append(data: dict[str, Any], provider: str, stamp: str, kind: str) -> None:
    _retain(data, provider, stamp, kind)
    billing = data[core.KEY_BILLING]
    seen = billing.get(provider)
    history = [[entry[0], entry[1]] for entry in seen if _entry_ok(entry)] if isinstance(seen, list) else []
    history.append([stamp, kind])
    history.sort(key=_history_order)
    billing[provider] = history[-BILLING_KEPT:]


def _retain(data: dict[str, Any], provider: str, stamp: str, kind: str, *, limit: int | None = None) -> None:
    """Preserve evidence before trimming live history. A rejected confirmation covers only existing holds."""
    state = data.get(core.KEY_COST)
    if provider not in PLAN_PROVIDERS or not isinstance(state, dict):
        return
    held = state.get(core.COST_HELD)
    offset = state.get(core.COST_OFFSET)
    if type(offset) is not int or (limit is not None and limit > offset):
        return
    if not isinstance(held, list) or not any(isinstance(h, list) and len(h) >= 2 and h[1] == provider
                                            and type(h[0]) is int and h[0] < (limit or offset) for h in held):
        return
    evidence = cost.held_evidence(state)
    if evidence is None:
        return  # the hook must rebuild
    # Keep the original prefix only for unresolved lines. Coalesce ties against plan. If the prefix fills,
    # preserve all earlier closed brackets and put an unknown boundary at the start of the unprovable tail.
    seen = data[core.KEY_BILLING].get(provider)
    original = evidence.get(provider, seen)
    by_time: dict[str, list[Any]] = {}
    if (seen is None and provider not in evidence and limit is None) or (
            original and isinstance(seen, list) and len(seen) <= BILLING_KEPT and cost._probes(seen)):
        answer = [stamp, kind, limit] if limit is not None else [stamp, kind]
        for item in [*(original or []), answer]:
            moment = cost._moment(item[0])
            if moment is None:
                return
            when = cost._stamp(moment)
            prior = by_time.get(when)
            # A real negative supersedes even an overflow marker. Plans prefer the widest valid scope.
            if prior is None or (prior[-1] == 0 and item[1] != 'plan') or (
                    prior[1] == 'plan' and (len(item) == 2 or (len(prior) >= 3 and item[2] > prior[2]))):
                by_time[when] = [when, *item[1:]]
                if prior and prior[-1] == 0 and item[1] == 'plan':
                    by_time[when] = _boundary(by_time[when])
    kept = [by_time[t] for t in sorted(by_time)[:cost.EVIDENCE_MOST]]
    if len(by_time) > len(kept) and kept[-1][1] == 'plan':
        kept[-1] = _boundary(kept[-1])
    evidence[provider] = kept
    state[core.COST_HELD_EVIDENCE] = [cost.evidence_digest(state, evidence), evidence]


def _boundary(plan: list[Any]) -> list[Any]:
    """A trailing zero ends coverage. Keep a scoped plan and its cursor: live history cannot reconstruct them."""
    return [*plan[:3], 0] if len(plan) >= 3 else [plan[0], 'unknown', 0]


def _history_order(entry: list[str]) -> tuple[str, bool]:
    """Trim plan observations first at a tied instant, preserving contradictory evidence at the cutoff."""
    moment = cost._moment(entry[0])
    return (moment.isoformat() if moment else entry[0], entry[1] != 'plan')


def _entry_ok(entry: object) -> bool:
    """A kept item: [stamp that parses, kind]; any other dropped alone (ruling T5-M1: never kept as a string)."""
    return (isinstance(entry, list) and len(entry) == 2 and cost._moment(entry[0]) is not None
            and entry[1] in KINDS)

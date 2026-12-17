"""Model fingerprint (spec D1 "model change behind a destination", j248 S1 T17, R10, R11): what a local server really
serves, observed per model-list entry. Two namespaces, `probe:<fingerprint hash>` and `reply:<model field>`, each its
own seen-set: first value = baseline; a value already seen never resets; a new one resets the entry's track record
(ledger line `{kind: fingerprint, model, to}`) and lowers its tiers to TIERS[0] at most (never grants), one board
note. More than flapK changes in flapWindowHours (per namespace) -> `unstable` (tiers at most TIERS[0], no TIER_UP)
until `pi models set NAME --tiers` clears it. A server reporting nothing distinguishing: only failure_flag
(failed-run rate jump) can tell. Settings live in {pi_state}/fingerprints.json `settings`, written on first use.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from sessions_base import Refusal
from sessions_pi_local import LocalProvider
from sessions_pi_state import (TIERS, _write_atomic, append_ledger, load_models, models_lock, read_ledger,
                               save_models)
from sessions_store import sanitize

FINGERPRINTS_FILE = 'fingerprints.json'
FIRST_USE_SETTINGS = {'flapK': 3, 'flapWindowHours': 24, 'failWindowRuns': 10, 'failRateJump': 0.3}  # R11: written
# once into the file; read from it ever after
NAMESPACES = ('probe', 'reply')
PROBE_SECONDS = 2.0  # Global Constraints: one probe, all its GETs, bounded to 2 s
HASH_HEX = 16
VALUE_SHOWN_MOST = 80
VALUE_STORED_MOST = 200  # a server's `model` field: sanitised and cut before it is stored or ledgered
SEEN_MOST = 50  # per seen-set, most recent kept: a dropped value seen again reads `new` (lower-only reset: fail-safe)
MONOTONIC = time.monotonic

FINGERPRINTS_DAMAGED = ('{path} cannot be read ({detail}): fix it, or move it aside to start every model fingerprint '
                        'again from a baseline.')
RESET_NOTE = ('{entry}: the model behind it changed ({value}): its track record starts again, tiers now {tiers}. '
              'Raise them with pi models set {entry} --tiers ... once it has earned them.')
UNSTABLE_NOTE = ('{entry}: the model behind it changed {count} times in {hours} h: unstable. Tiers at most '
                 '{lowest}, no TIER_UP, until pi models set {entry} --tiers ... from your terminal.')
ALIAS_UNSURE = ('{provider} (always-on) serves {served}, not {alias}: the run goes on with {alias}. If it fails, '
                'rerun pi local setup {provider} --alias <the id to use>.')
FAILURE_FLAG = ('{entry}: {recent:.0%} of its last {runs} runs failed, {before:.0%} of the {runs} before: the model '
                'behind it may have changed (its server reports nothing that tells models apart).')

Observation = Literal['same', 'seen', 'new', 'unstable']
HttpGet = Callable[[str, str | None, float], tuple[int, bytes]]


@dataclass(frozen=True)
class Fingerprint:
    served: tuple[str, ...]
    detail: tuple[tuple[str, str], ...]


def fingerprint_hash(fp: Fingerprint) -> str:
    text = json.dumps({'served': list(fp.served), 'detail': [list(pair) for pair in fp.detail]}, sort_keys=True)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:HASH_HEX]


def lowest_only(tiers: tuple[str, ...]) -> tuple[str, ...]:
    """Tiers lowered to those that are TIERS[0]: lower only, never grants."""
    return tuple(tier for tier in tiers if tier == TIERS[0])


def _utc(moment: datetime) -> datetime:
    """A naive time counts as UTC; an aware one is moved to UTC."""
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


# -- the probe -------------------------------------------------------------------------------------------------------


def _json(http_get: HttpGet, url: str, key: str | None, deadline: float) -> Any:
    """The body of a 200 answer as JSON, asked with the time left to `deadline`; none left, no answer, other status,
    not JSON -> None."""
    left = deadline - MONOTONIC()
    if left <= 0:
        return None
    try:
        status, body = http_get(url, key, left)
    except OSError:
        return None
    if status != 200:
        return None
    try:
        return json.loads(body.decode('utf-8'))
    except ValueError:  # UnicodeDecodeError too
        return None


def probe(base_url: str, key: str | None, http_get: HttpGet) -> Fingerprint | None:
    """GET {base_url}/models (the worker's route: the caller's http_get) -> served ids + what tells models apart:
    llama.cpp (`owned_by` llamacpp) /props `model_path`, vLLM `root`, else Ollama /api/tags digest. One deadline,
    PROBE_SECONDS, across every GET. Nothing distinguishing, or no answer -> None."""
    deadline = MONOTONIC() + PROBE_SECONDS
    data = _json(http_get, base_url.rstrip('/') + '/models', key, deadline)
    items = [item for item in (data.get('data') if isinstance(data, dict) else None) or []
             if isinstance(item, dict) and isinstance(item.get('id'), str)]
    if not items:
        return None
    parts = urlsplit(base_url)
    origin = f'{parts.scheme}://{parts.netloc}'
    detail: list[tuple[str, str]] = [(f'root:{item["id"]}', item['root']) for item in items
                                     if isinstance(item.get('root'), str)]
    llama = any(item.get('owned_by') == 'llamacpp' for item in items)
    if llama:
        props = _json(http_get, origin + '/props', key, deadline)
        if isinstance(props, dict) and isinstance(props.get('model_path'), str):
            detail.append(('model_path', props['model_path']))
    if not detail and not llama:
        tags = _json(http_get, origin + '/api/tags', key, deadline)
        served = {item['id'] for item in items}
        detail = [(f'digest:{model["name"]}', model['digest'])
                  for model in (tags.get('models') if isinstance(tags, dict) else None) or []
                  if isinstance(model, dict) and model.get('name') in served and isinstance(model.get('digest'), str)]
    if not detail:
        return None
    return Fingerprint(tuple(sorted(item['id'] for item in items)), tuple(sorted(detail)))


# -- the record ------------------------------------------------------------------------------------------------------


def _valid_settings(settings: object) -> bool:
    if not isinstance(settings, dict):
        return False
    whole = [settings.get(name) for name in ('flapK', 'failWindowRuns')]
    hours, jump = settings.get('flapWindowHours'), settings.get('failRateJump')
    return (all(isinstance(value, int) and not isinstance(value, bool) and value >= 1 for value in whole)
            and isinstance(hours, (int, float)) and not isinstance(hours, bool) and hours > 0
            and isinstance(jump, (int, float)) and not isinstance(jump, bool) and 0 < jump <= 1)


def _stamp_ok(stamp: object) -> bool:
    try:
        datetime.fromisoformat(str(stamp))
    except ValueError:
        return False
    return isinstance(stamp, str)


def _valid_track(track: object) -> bool:
    return (isinstance(track, dict) and isinstance(track.get('seen'), list)
            and all(isinstance(value, str) for value in track['seen'])
            and (track.get('current') is None or isinstance(track.get('current'), str))
            and isinstance(track.get('changes'), list) and all(_stamp_ok(stamp) for stamp in track['changes']))


def _valid_record(record: object) -> bool:
    return (isinstance(record, dict) and isinstance(record.get('unstable', False), bool)
            and all(_valid_track(record[namespace]) for namespace in NAMESPACES if namespace in record))


def _load(state: Path) -> dict[str, Any]:
    """fingerprints.json; none yet -> empty, settings filled in (the caller writes it). Damaged in any part ->
    Refusal: a lost seen-set would hide the next change behind a fresh baseline."""
    path = state / FINGERPRINTS_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        data = {}
    except ValueError as error:
        raise Refusal(FINGERPRINTS_DAMAGED.format(path=path, detail=error)) from None
    if not isinstance(data, dict) or not isinstance(data.setdefault('entries', {}), dict) \
            or not isinstance(data.setdefault('notes', []), list) \
            or not all(isinstance(note, str) for note in data['notes']):
        raise Refusal(FINGERPRINTS_DAMAGED.format(path=path, detail='not {"settings", "entries", "notes"}'))
    broken = sorted(str(name) for name, record in data['entries'].items() if not _valid_record(record))
    if broken:
        raise Refusal(FINGERPRINTS_DAMAGED.format(path=path, detail=f'entries {", ".join(broken)}'))
    settings = data.get('settings', {})
    data['settings'] = {**FIRST_USE_SETTINGS, **settings} if isinstance(settings, dict) else settings
    if not _valid_settings(data['settings']):
        raise Refusal(FINGERPRINTS_DAMAGED.format(path=path, detail=f'settings {data["settings"]}'))
    return data


def _save(state: Path, data: Mapping[str, Any]) -> None:
    _write_atomic(state / FINGERPRINTS_FILE, json.dumps(data, indent=2) + '\n')


def _lower(state: Path, entry: str) -> str:
    """The entry's tiers -> lowest_only (caller holds models_lock). Its tiers as text."""
    models = load_models(state)
    current = models.entries.get(entry)
    if current is None:
        return 'none'
    lowered = lowest_only(current.tiers)
    if lowered != current.tiers:
        save_models(state, replace(models, entries={**models.entries, entry: replace(current, tiers=lowered)}))
    return ','.join(lowered) or 'none'


def observe(state: Path, entry: str, value: str, now: datetime) -> Observation:
    """One observed value for `entry` (R10): `same` (current, or the baseline), `seen` (back to a value seen before:
    no reset), `new` (reset + note), `unstable` (a change while flapping: more than flapK in flapWindowHours)."""
    value, now = sanitize(value)[:VALUE_STORED_MOST], _utc(now)  # sanitised first: control-only is empty
    namespace = value.split(':', 1)[0]
    if namespace not in NAMESPACES or value == f'{namespace}:':
        raise ValueError(f'a fingerprint value is probe:<hash> or reply:<model>, not {value!r}')
    with models_lock(state, now):
        data = _load(state)
        record = data['entries'].setdefault(entry, {})
        track = record.setdefault(namespace, {'seen': [], 'current': None, 'changes': []})
        if not track['seen'] or track['current'] == value:
            if not track['seen']:
                track['seen'], track['current'] = [value], value
                _save(state, data)
            return 'same'
        settings = data['settings']
        since = now - timedelta(hours=settings['flapWindowHours'])
        changes = [stamp for stamp in track['changes'] if _utc(datetime.fromisoformat(stamp)) > since]
        track['changes'] = (changes + [now.isoformat()])[-(settings['flapK'] + 1):]  # more than K is all that counts
        result: Observation = 'seen' if value in track['seen'] else 'new'
        track['current'] = value
        track['seen'] = ([known for known in track['seen'] if known != value] + [value])[-SEEN_MOST:]
        if result == 'new':
            append_ledger(state, {'kind': 'fingerprint', 'model': entry, 'to': value})
        if record.get('unstable') or len(track['changes']) > settings['flapK']:
            _lower(state, entry)
            if not record.get('unstable'):
                data['notes'].append(UNSTABLE_NOTE.format(entry=entry, count=len(track['changes']),
                                                          hours=settings['flapWindowHours'], lowest=TIERS[0]))
            record['unstable'], result = True, 'unstable'
        elif result == 'new':
            data['notes'].append(RESET_NOTE.format(entry=entry, value=value[:VALUE_SHOWN_MOST],
                                                   tiers=_lower(state, entry)))
        _save(state, data)
        return result


def notes(state: Path, now: datetime, take: bool = True) -> list[str]:
    """Board notes not yet shown: `take` (the text board) returns each once; else (the board JSON) left pending."""
    if not (state / FINGERPRINTS_FILE).exists():
        return []
    if not take:
        return list(_load(state)['notes'])
    with models_lock(state, _utc(now)):
        data = _load(state)
        pending, data['notes'] = list(data['notes']), []
        if pending:
            _save(state, data)
    return pending


def unstable_entries(state: Path) -> set[str]:
    """Entries flagged unstable (no TIER_UP; tiers at most TIERS[0]); no file -> none. Reads only; damaged ->
    Refusal, so a caller checks it before writing anything."""
    if not (state / FINGERPRINTS_FILE).exists():
        return set()
    return {name for name, record in _load(state)['entries'].items() if record.get('unstable')}


def clear_unstable(state: Path, entry: str, now: datetime) -> None:
    """`pi models set NAME --tiers` (terminal): the user's tiers stand; flapping counts from zero."""
    if entry not in unstable_entries(state):
        return
    with models_lock(state, _utc(now)):
        data = _load(state)
        record = data['entries'][entry]
        record['unstable'] = False
        for namespace in NAMESPACES:
            if namespace in record:
                record[namespace]['changes'] = []
        _save(state, data)


def failure_flag(state: Path, entry: str, now: datetime) -> str | None:
    """The entry's failed-run rate over its last failWindowRuns ended runs, against the failWindowRuns before: up by
    failRateJump or more -> a flag line. Fewer than two whole windows -> None."""
    with models_lock(state, _utc(now)):
        data = _load(state)
        if not (state / FINGERPRINTS_FILE).exists():
            _save(state, data)  # R11: settings written on first use
    runs, jump = data['settings']['failWindowRuns'], data['settings']['failRateJump']
    seen: set[object] = set()
    failed: list[bool] = []
    for line in read_ledger(state):
        if line.get('kind') == 'end' and line.get('model') == entry and line.get('run') not in seen:
            seen.add(line.get('run'))
            failed.append(line.get('status') == 'failed')
    if len(failed) < 2 * runs:
        return None
    recent, before = sum(failed[-runs:]) / runs, sum(failed[-2 * runs:-runs]) / runs
    if recent - before < jump - 1e-9:
        return None
    return FAILURE_FLAG.format(entry=entry, recent=recent, before=before, runs=runs)


# -- worker-run hooks (T18): sessions_pi_run_local after its verify step, the runner at each reply -------------------


def _observe_provider(state: Path, provider: str, fp: Fingerprint, now: datetime,
                      before: Fingerprint | None = None) -> None:
    """`fp` observed for every entry on `provider` (one server behind them all). `before` (the alias moved): an entry
    with no probe baseline yet gets it first, so the move counts as a change."""
    for entry in sorted(name for name, item in load_models(state).entries.items() if item.provider == provider):
        if before is not None and not _load(state)['entries'].get(entry, {}).get('probe', {}).get('seen'):
            observe(state, entry, f'probe:{fingerprint_hash(before)}', now)
        observe(state, entry, f'probe:{fingerprint_hash(fp)}', now)


def at_verify(state: Path, local: LocalProvider, key: str | None, http_get: HttpGet, now: datetime) -> None:
    """On-demand, its server verified by acquire (a served id other than the alias refused there, j272 D2 step 4)."""
    fp = probe(local.base_url, key, http_get)
    if fp is not None:
        _observe_provider(state, local.name, fp, now)


def at_adopt(state: Path, local: LocalProvider, key: str | None, http_get: HttpGet, now: datetime) -> None:
    """`pi local setup` of an always-on server (j299 spec D2: recorded at adopt): what it serves now observed for each
    entry on it, a first value the baseline (`same`: no reset, no note). No entry on it yet: nothing probed (the first
    run's health check sets the baseline)."""
    if any(item.provider == local.name for item in load_models(state).entries.values()):
        at_verify(state, local, key, http_get, now)


def at_health(state: Path, local: LocalProvider, key: str | None, served: list[str], http_get: HttpGet,
              now: datetime) -> None:
    """Always-on, its models route up (spec D1 per mode: the fingerprint flow wins, the run carries on): alias not
    served, one id served -> follow_alias (the provider records' writer); several or none -> said, nothing changed.
    The served ids stand for the fingerprint when the alias moved and the server tells nothing more."""
    moved = False
    if local.alias not in served:
        if len(served) == 1:
            from sessions_pi_local_cli import follow_alias  # lazy: that part imports run_local, which imports this
            moved = follow_alias(state, local, served[0], _utc(now))
        else:
            print(ALIAS_UNSURE.format(provider=local.name, served=', '.join(served) or 'no model', alias=local.alias))
    fp = probe(local.base_url, key, http_get) or (Fingerprint(tuple(served), ()) if moved else None)
    if fp is not None:
        _observe_provider(state, local.name, fp, now, Fingerprint((local.alias,), ()) if moved else None)


def reply_model(event: Mapping[str, Any]) -> str | None:
    """The model an assistant message_end answered with: Pi's `responseModel` (the server's id, set only when it
    differs from the configured one: T18 probe, Pi 1.9.1), else `model` (configured); any other event -> None.
    stopReason error/aborted -> None: Pi's catch path, often before any chunk (configured id, no responseModel): no
    server answer, so never a reset or a flap."""
    message = event.get('message')
    if event.get('type') != 'message_end' or not isinstance(message, dict) or message.get('role') != 'assistant' \
            or message.get('stopReason') in ('error', 'aborted'):
        return None
    return next((value for value in (message.get('responseModel'), message.get('model'))
                 if isinstance(value, str) and value.strip()), None)


def observe_reply(state: Path, entry: object, event: Mapping[str, Any], last: str | None,
                  now: datetime | None = None) -> str | None:
    """Runner hook at feed's caller: a reply model other than `last` (this run's last observed) -> observe
    `reply:<model>` for the run's entry. Returns the model last observed; a record that cannot be written (damaged,
    lock busy) keeps `last`, so the next reply tries again: a run never fails on it."""
    model = reply_model(event)
    if model is None or model == last or not isinstance(entry, str):
        return last
    try:
        observe(state, entry, f'reply:{model}', datetime.now(timezone.utc) if now is None else now)
    except (Refusal, OSError, ValueError):
        return last
    return model

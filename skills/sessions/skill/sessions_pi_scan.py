"""`pi scan`: read-only machine scan for local-model onboarding. GPU and memory class (main's readers and
class rule), RAM, fixed disks, Pi (version, login status per PROVIDER_ENV provider, its model list), Pi's models.json
providers (apiKey/headers never leave the reader; auth.json never opened), local servers on 127.0.0.1 ports from
pi/local-servers.json, Sinter's own local providers (server.json, never probed) and trust identities. Writes
{pi_state}/scan.json; a reader that fails gives null, named under `unknown`. Exit 0 always.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import sessions_busy
import sessions_pi_local
import sessions_pi_local_estimate as estimate
import sessions_pi_models
import sessions_pi_server
from sessions_base import Refusal
from sessions_pi_runner import PI_LEAST, pi_version_meets
from sessions_pi_server_stop import _read_file, server_json
from sessions_pi_state import _write_atomic, load_models, state_dir
from sessions_store import sanitize

SCHEMA = 1
SERVERS_FILE = Path(__file__).resolve().parent / 'pi' / 'local-servers.json'
SCAN_FILE = 'scan.json'
LOOPBACK = '127.0.0.1'
IDS_MOST, ID_LENGTH_MOST = 64, 200
RUNNER_SHAPE = re.compile(r'[a-z0-9.-]{1,32}')
PATH_SHAPE = re.compile(r'/[A-Za-z0-9._/-]{0,100}')
READ_ERRORS = (OSError, ValueError, TypeError, KeyError, RuntimeError, ImportError, RecursionError, Refusal)
UNPROVEN = 'unproven: setup checks'
UNRECOGNISED, KEY_NEEDED = 'unrecognised', 'key-needed'
GIB_MIB = 1024

PI_COMMAND: Callable[[], list[str] | None] = sessions_pi_models.pi_command  # seam: tests never read the real PATH


@dataclass(frozen=True)
class ServerFound:
    url: str
    runner: str
    models: list[str]
    keyless: bool | None  # True: Ollama /api/tags answered keyless; None: UNPROVEN; False: needs a key
    recognised: str  # 'ollama', 'openai-models', KEY_NEEDED, UNRECOGNISED

    @property
    def adoptable(self) -> bool:
        return self.recognised != UNRECOGNISED


def _ids(values: Collection[object]) -> list[str]:
    """At most IDS_MOST ids, each printable, 1..ID_LENGTH_MOST chars; others dropped."""
    kept = [value for value in values if isinstance(value, str) and 0 < len(value) <= ID_LENGTH_MOST
            and value.isprintable()]
    return kept[:IDS_MOST]


def recognise(answer: bytes) -> str:
    """A model listing's shape: 'openai-models' (data[].id), 'ollama' (models[].name), else UNRECOGNISED."""
    try:
        data = json.loads(answer.decode('utf-8'))
    except (ValueError, RecursionError):
        return UNRECOGNISED
    if not isinstance(data, dict):
        return UNRECOGNISED
    for field, key, kind in (('data', 'id', 'openai-models'), ('models', 'name', 'ollama')):
        items = data.get(field)
        if isinstance(items, list) and all(isinstance(item, dict) and isinstance(item.get(key), str) for item in items):
            return kind
    return UNRECOGNISED


def probe_server(port: int, path: str, runner: str,
                 http_get: Callable[[str, str | None, float], tuple[int, bytes]] | None = None) -> ServerFound | None:
    """One GET to http://127.0.0.1:<port><path>, no key; None when nothing answers."""
    if type(port) is not int or not 0 < port < 65536 or not PATH_SHAPE.fullmatch(path):
        raise ValueError(f'not a loopback probe: port {port!r} path {path!r}')
    url = f'http://{LOOPBACK}:{port}{path}'
    try:
        status, body = (http_get or sessions_pi_server.HTTP_GET)(url, None, sessions_pi_server.PROBE_SECONDS)
    except OSError:
        return None
    if status in (401, 403):
        return ServerFound(url, runner, [], False, KEY_NEEDED)
    kind = recognise(body) if status == 200 else UNRECOGNISED
    if kind == UNRECOGNISED:
        return ServerFound(url, runner, [], None, UNRECOGNISED)
    data = json.loads(body.decode('utf-8'))
    ids = [item['id'] for item in data['data']] if kind == 'openai-models' else [item['name'] for item in data['models']]
    return ServerFound(url, runner, _ids(ids), True if kind == 'ollama' and path == '/api/tags' else None, kind)


def server_list(path: Path | None = None) -> list[tuple[str, int, str]]:
    """(runner, port, path) per local-servers.json row; ValueError on a bad file."""
    data = json.loads((path or SERVERS_FILE).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('schema') != 1 or not isinstance(data.get('servers'), list):
        raise ValueError('local-servers.json: not schema 1 with a servers list')
    rows = []
    for item in data['servers']:
        fields = item if isinstance(item, dict) else {}
        runner, port, route = fields.get('runner'), fields.get('port'), fields.get('path')
        if not (isinstance(runner, str) and RUNNER_SHAPE.fullmatch(runner) and type(port) is int and 0 < port < 65536
                and isinstance(route, str) and PATH_SHAPE.fullmatch(route)):
            raise ValueError('local-servers.json: a row is not {runner, port, path}')
        rows.append((runner, port, route))
    return rows


def _shown_url(url: object) -> str | None:
    """A URL without user, password, query or fragment."""
    if not isinstance(url, str):
        return None
    shown = sessions_pi_local._without_userinfo(url).split('?')[0].split('#')[0]
    return shown[:ID_LENGTH_MOST] if shown.isprintable() else None


def pi_providers_summary(agent_dir: Path, own: Collection[str] = ()) -> list[dict[str, Any]] | None:
    """Pi's models.json providers: name, baseUrl, api, model ids, `sinter` (a Sinter local provider of that name).
    apiKey and headers never leave here; auth.json is never opened. [] without the file; None when unreadable."""
    try:
        data = json.loads((agent_dir / sessions_pi_local.PI_MODELS_FILE).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError):
        return None
    providers = data.get('providers') if isinstance(data, dict) else None
    if not isinstance(providers, dict):
        return None
    rows = []
    for name, item in sorted(providers.items())[:IDS_MOST]:
        if not isinstance(item, dict) or not _ids([name]):
            continue
        models = item.get('models')
        ids = [model.get('id') for model in models if isinstance(model, dict)] if isinstance(models, list) else []
        api = item.get('api')
        rows.append({'name': name, 'baseUrl': _shown_url(item.get('baseUrl')),
                     'api': api if _ids([api]) else None, 'models': _ids(ids), 'sinter': name in own})
    return rows


def _read(reader: Callable[[], Any]) -> tuple[Any, str | None]:
    try:
        return reader(), None
    except READ_ERRORS as error:
        return None, f'reader failed: {type(error).__name__}'


def _gib(mib: object) -> float | None:
    return round(mib / GIB_MIB, 2) if type(mib) is int else None


def _machine(unknown: dict[str, str]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    cards, cards_why = _read(lambda: sessions_busy.gpu_cards())
    sample, sample_why = _read(lambda: estimate.CAPACITY())
    shown: list[dict[str, Any]] | None
    if cards:
        memory = estimate.machine_memory(cards=cards)
        shown = [{'vendor': 'nvidia', 'totalGib': total, 'freeGib': round(total - used, 2)} for total, used in cards]
    elif isinstance(sample, dict):
        memory = estimate.machine_memory(cards=[], capacity=sample)
        gpus = sample.get('gpus')
        shown = [{'vendor': gpu.get('vendor'), 'totalGib': _gib(gpu.get('totalMiB')), 'freeGib': _gib(gpu.get('freeMiB'))}
                 for gpu in gpus if isinstance(gpu, dict)] if isinstance(gpus, list) else None
    else:
        memory, shown = None, None
    gpu = None
    if memory is None:
        unknown['gpu'] = f'nvidia-smi: {cards_why or "no card"}; capacity: {sample_why or estimate.READER_NOT_FOUND}'
    else:
        gpu = {'cards': shown, 'memory': {'kind': memory.kind, 'gib': memory.gib, 'source': memory.source}}
    ram = None
    if isinstance(sample, dict) and _gib(sample.get('ramMiB')) is not None:
        ram = {'totalGib': _gib(sample.get('ramMiB')), 'freeGib': _gib(sample.get('freeMiB'))}
    else:
        unknown['ram'] = f'capacity: {sample_why or estimate.READER_NOT_FOUND}'
    return gpu, ram


def _disks(unknown: dict[str, str]) -> list[dict[str, Any]] | None:
    rows, why = _read(lambda: estimate.DISKS())
    if not isinstance(rows, list):
        unknown['disks'] = why or 'fixed_disks: unreadable'
        return None
    return [{'root': root, 'totalGib': _gib(total), 'freeGib': _gib(free)} for root, total, free in rows]


def _auth_status(provider: str) -> dict[str, str | None]:
    """Status only (`pi auth check --no-refresh`): never a secret."""
    code, out = sessions_pi_models.PI_PROBE(['auth', 'check', '--provider', provider, '--json', '--no-refresh'])
    answer = sessions_pi_models._auth_answer(out, provider, code)
    status, auth_type = answer.get('status'), answer.get('authType')
    return {'status': sanitize(str(status or f'exit {code}'))[:60],
            'authType': sanitize(auth_type)[:30] if isinstance(auth_type, str) else None}


def _pi_models(unknown: dict[str, str]) -> list[str] | None:
    code, out = sessions_pi_models.PI_PROBE(['-ne', '--list-models'])
    if code != 0:
        unknown['pi.models'] = f'list-models exit {code}'
        return None
    rows = [line.split() for line in out.splitlines()]
    return _ids([f'{words[0]}/{words[1]}' for words in rows if len(words) >= 2 and words[0].lower() != 'provider'])


def _pi(unknown: dict[str, str]) -> dict[str, Any]:
    least = '.'.join(map(str, PI_LEAST))
    command = PI_COMMAND()
    version = sessions_pi_models.pi_package_version(Path(command[1])) if command else None
    if command and version is None:
        unknown['pi.version'] = 'no Pi package.json found'
    found = version is not None and pi_version_meets(version)
    providers = {name: _auth_status(name) for name in sorted(sessions_pi_models.PROVIDER_ENV)} if found else None
    return {'found': found, 'onPath': bool(command), 'version': _ids([version])[0] if _ids([version]) else None,
            'least': least, 'providers': providers, 'models': _pi_models(unknown) if found else None}


def _sinter_local(env: Mapping[str, str]) -> tuple[list[dict[str, Any]], set[int]]:
    rows, ports = [], set()
    for name, provider in sorted(load_models(state_dir(env)).local.items()):
        record = _read_file(server_json(env, name))
        started = record.get('startedBy') if record else None
        rows.append({'name': name, 'mode': provider.mode, 'baseUrl': _shown_url(provider.base_url),
                     'alias': provider.alias, 'server': {'recorded': bool(record),
                                                         'startedBy': started if isinstance(started, str) else None}})
        if sessions_pi_local.is_loopback(provider.base_url):
            parts = urlsplit(provider.base_url)
            ports.add(parts.port or (443 if parts.scheme == 'https' else 80))
    return rows, ports


def _servers(own_ports: Collection[int]) -> list[dict[str, Any]]:
    found = []
    for runner, port, route in server_list():
        if port in own_ports:  # Sinter's own provider: read from server.json, never probed
            continue
        server = probe_server(port, route, runner)
        if server is not None:
            found.append({**asdict(server), 'adoptable': server.adoptable})
    return found


def _identities(env: Mapping[str, str]) -> list[dict[str, Any]]:
    import outside_hook_privacy as privacy
    import sessions_trust_cli as trust_cli  # deferred: large
    view = privacy.current_store(trust_cli.floor.PLATFORM)
    destinations, failed = trust_cli._destinations(env)
    rows: list[dict[str, Any]] = []
    for label, fields, _plan in destinations:
        try:
            identity = privacy.identity_of(fields)
        except privacy.ResolveRefused:
            rows.append({'name': label, 'identity': None, 'trust': None})
            continue
        rows.append({'name': label, 'identity': identity[:12], 'trust': view.trust_for_identity(identity)})
    return rows + [{'name': label, 'identity': None, 'trust': None} for label, _why in failed if label]


def scan(env: Mapping[str, str], now: datetime) -> dict[str, Any]:
    unknown: dict[str, str] = {}
    gpu, ram = _machine(unknown)
    disks = _disks(unknown)
    pi, why = _read(lambda: _pi(unknown))
    if why:
        unknown['pi'] = why
    local, why = _read(lambda: _sinter_local(env))
    if why:
        unknown['sinter.local'] = why
    if local is None:  # Sinter's own ports are unknown: probing would list its keyed servers as foreign ones
        servers = None
        unknown['servers'] = 'own providers unreadable'
    else:
        servers, why = _read(lambda: _servers(local[1]))
        if why:
            unknown['servers'] = why
    own = {row['name'] for row in local[0]} if local else set()
    pi_providers = pi_providers_summary(sessions_pi_local.PI_AGENT_DIR, own)  # read at call time: tests redirect it
    if pi_providers is None:
        unknown['sinter.piProviders'] = "Pi's models.json unreadable"
    identities, why = _read(lambda: _identities(env))
    if why:
        unknown['sinter.identities'] = why
    return {'schema': SCHEMA, 'at': now.isoformat(timespec='seconds'), 'platform': sys.platform, 'gpu': gpu,
            'ram': ram, 'disks': disks, 'pi': pi, 'servers': servers,
            'sinter': {'local': local[0] if local else None, 'piProviders': pi_providers, 'identities': identities},
            'unknown': unknown}


def summary_lines(data: Mapping[str, Any]) -> list[str]:
    lines = [f'pi scan {data["at"]} ({data["platform"]})']
    gpu = data.get('gpu')
    if gpu:
        memory = gpu['memory']
        lines.append(estimate.summary_line(estimate.Memory(memory['kind'], memory['gib'], memory['source'], False)))
        lines += [f'gpu: {card["vendor"]} {card["totalGib"]} GiB' for card in gpu.get('cards') or []]
    if data.get('ram'):
        lines.append(f'ram: {data["ram"]["totalGib"]} GiB, {data["ram"]["freeGib"]} free')
    lines += [f'disk {disk["root"]}: {disk["freeGib"]} GiB free of {disk["totalGib"]}' for disk in data.get('disks') or []]
    pi = data.get('pi')
    if pi:
        state = 'found' if pi['found'] else f'not usable (needs {pi["least"]} or a later {PI_LEAST[0]}.x)'
        lines.append(f'pi {pi["version"] or ("version unknown" if pi.get("onPath") else "not on PATH")}: {state}')
        for name, login in (pi.get('providers') or {}).items():
            lines.append(f'pi login {name}: {login["status"]}' + (f' ({login["authType"]})' if login['authType'] else ''))
        if pi.get('models') is not None:
            lines.append(f'pi models: {len(pi["models"])} listed')
    for server in data.get('servers') or []:
        key = {True: 'keyless', None: f'key {UNPROVEN}', False: 'needs a key'}[server['keyless']]
        state = f'{len(server["models"])} models, {key}' if server['adoptable'] else 'unrecognised answer: not adoptable'
        lines.append(f'server {server["runner"]} {server["url"]}: {state}')
    sinter = data.get('sinter') or {}
    for row in sinter.get('local') or []:
        lines.append(f'sinter local {row["name"]} ({row["mode"]}): server ' + ('recorded' if row['server']['recorded']
                                                                              else 'not running'))
    for row in sinter.get('piProviders') or []:
        lines.append(f'pi provider {row["name"]}: {len(row["models"])} models' + (' (Sinter)' if row['sinter'] else ''))
    for row in sinter.get('identities') or []:
        lines.append(f'trust {row["name"]} {row["identity"] or "-"}: {row["trust"] or "not resolved"}')
    lines += [f'unknown: {name} ({why})' for name, why in data.get('unknown', {}).items()]
    return lines


def run_scan(env: Mapping[str, str], now: datetime, as_json: bool) -> int:
    data = scan(env, now)
    path = state_dir(env) / SCAN_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(path, json.dumps(data, indent=2) + '\n')
    except OSError as error:
        print(f'scan.json not written: {type(error).__name__}', file=sys.stderr)
    print(json.dumps(data, indent=2) if as_json else '\n'.join([*summary_lines(data), f'written: {path}']))
    return 0

"""pi local (j272 Task 5, spec D1-D4): setup (terminal only: the provider record in Sinter's models.json `local`, its
key file, its provider in Pi's models.json merging only its own, an optional measuring load, --fit: the context sized
to the card by trial loads, sessions_pi_local_fit, j374), start / stop / status by hand (D2), fetch
(sessions_pi_local_fetch). Every verb but fetch first stops orphans and drops dead leases (D2c). follow_alias: the
provider records' other writer (an always-on alias that moved, T18). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import secrets
import stat
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

import sessions_busy
import sessions_pi_lease as pi_lease
import sessions_pi_local
import sessions_pi_server
from sessions_base import Refusal
from sessions_directory import _terminal_only
from sessions_gpu import Waiter, job_not_closed, job_open, wake_lines
from sessions_pi_fingerprint import at_adopt
from sessions_pi_job import KILL_SECONDS, kill_tree
from sessions_pi_local import (KEY_NAME_CLASH, KEYLESS_ON_DEMAND, MODES, PI_MODELS_FILE, PROVIDER_CHANGED,
                               LocalProvider, _without_userinfo, is_loopback, key_env_name, key_path, name_refusal,
                               provider_checksum, read_key, start_refusal, url_refusal, write_key)
from sessions_pi_land import stopper_ids
from sessions_pi_local_estimate import Memory, machine_memory, memory_given, summary_line
from sessions_pi_local_fetch import run_fetch
from sessions_pi_local_fit import (FIT_MULTI_GPU, FIT_NO_READER, ContextArgument, FitLimits, FitResult, context_argument,
                                   fit_limits, run_fit, with_context)
from sessions_pi_local_template import gguf_chat_template, later_system_fixed, template_path
from sessions_pi_manifest import artefact_name_refusal, write_uses
from sessions_pi_run_local import project_of
from sessions_pi_server import (BUSY_NOW, KEYED_ROUTE, MODELS_ROUTE, NOT_LOCAL, MachineBusy, _get, _lock_wait, _origin,
                                 acquire, reconcile_local, server_lock, status_lines, stop_server)
from sessions_pi_server_stop import _pidfile, _read_file, server_json, server_names, woken_of
from sessions_pi_state import (Models, _write_atomic, end_run_forced, load_models, models_lock, models_text, save_models,
                               state_dir)
from sessions_sender_verbs import GIB as GIB_SHAPE  # this module's GIB is the unit

DEFAULT_HEALTH_SECONDS = 120
DEFAULT_STOP_GRACE_SECONDS = 10
KEY_FILE_MARK = '{keyFile}'  # in a start argument: the provider's key file path, filled in by setup
LOCAL_STOPPED = 'local model stopped'
NEW_FILE_MODE = 0o600  # Pi's models.json when setup creates it: it may come to hold another provider's literal key
KILL_RUNNER = kill_tree
SLEEP = time.sleep
MONOTONIC = time.monotonic

NO_START = 'An on-demand provider needs its start command: --start JSON or --start-file FILE (a JSON list).'
START_ALWAYS_ON = ('always-on: Sinter never starts that server, so --start, --start-file, --memory-gb, --measure and '
                   '--fit do not apply.')
KEYLESS_API_KEY = 'sinter-keyless'  # R26: Pi's apiKey for a keyless server: a literal, no key variable
KEYLESS_BUT_KEYED = '{url} asks for a key: adopt it with --key-prompt, not --keyless.'
KEYLESS_NOT_LOOPBACK = ('--keyless is for a server on this machine only (127.0.0.0/8 or ::1): {url} takes a key '
                        '(--key-file).')
KEYLESS_WITH_KEY = '--keyless and --key-file together: a keyless server takes no key. Give one of them.'
ESTIMATE_ONLY = 'memory: estimate only, not measured'  # R7: where --fit cannot measure
BAD_MEMORY_GB = '--memory-gb {value!r}: a number of GiB above 0, such as 16 or 31.5.'
BASELINE_NOT_RECORDED = '{name}: its model fingerprint was not recorded ({detail}): its first run records it.'
BAD_START = 'The start command must be a JSON list of arguments, the program first.'
NO_KEY = 'always-on needs --key-file FILE: a file holding the key the server takes.'
BAD_KEY = 'The key in {path} must be one line of printable characters without spaces.'
BAD_PI_FILE = '--pi-file {path}: {why}.'
ZERO_COST = {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0}  # spec D4: each local model's cost in Pi
PI_NOT_FILE = "{path} is not a regular file: setup never overwrites it. Move it away, then run again."
PI_DAMAGED = "{path} cannot be read ({detail}): fix it or move it away; setup never overwrites it."
PI_NOT_OURS = ("{path} has a provider {name} Sinter did not set up: setup never replaces it. Choose another name, or "
               "remove that provider from the file first.")
ALIAS_FOLLOWED = ("{provider} (always-on) now serves {new}, not {old}: its alias, Pi's model id and the entries "
                  'naming it ({entries}) follow it; the fingerprint decides their tiers.')
SERVER_UP = 'The local model server of {name} is up or starting: run pi local stop {name} first.'
NO_SUCH = 'No local provider {name} (pi local status lists them).'
RUN_NOT_ENDED = 'Pi run {run} on this server did not end after its kill: the server stays up.'
NONE_UP = 'No local model server is up.'
MEASURE_DROPPED = ('{name}: its start command or baseUrl changed, so its vramGb and ramGb went: the memory check is off '
                   'until setup runs again with --measure.')
VRAM_FLOOR = ('{name}: the measured video memory drop ({measured} GB) was below its model file ({size} GB): the file '
              'size was recorded.')
MEASURE_CHANGED = ('{name} changed while measuring (another pi local setup): not recorded. Measure again with '
                   'pi local setup ... --measure.')
MODEL_FLAGS = ('-m', '--model')  # llama.cpp: the model file argument
TEMPLATE_FLAGS = ('--chat-template', '--chat-template-file')  # a start naming its own template keeps it (j359)
TEMPLATE_WRITTEN = 'Chat template: {path} (the model\'s own, later system turns allowed: Claude Code sends them).'
TEMPLATE_UNWRITTEN = 'Chat template {path} cannot be written ({detail}): setup stopped, nothing changed.'
TEMPLATE_NOT_RESTORED = 'Chat template {path} could not be put back as it was ({detail}): run setup again.'
GIB = 1024 ** 3  # free_vram_gb's unit


def add_local_parser(verbs: argparse._SubParsersAction) -> None:
    local = verbs.add_parser('local', help='local model servers: setup, fetch, start, stop, status')
    local_verbs = local.add_subparsers(dest='local_verb', required=True)
    setup = local_verbs.add_parser('setup', help="a local provider (the user's terminal)")
    setup.add_argument('name')
    setup.add_argument('--mode', required=True, choices=MODES)
    setup.add_argument('--alias', required=True, help='the model id the server serves')
    setup.add_argument('--base-url', required=True)
    given = setup.add_mutually_exclusive_group()
    given.add_argument('--start', help='on-demand: the start command, a JSON list; {keyFile} = the key file path')
    given.add_argument('--start-file', help='the same, from a file')
    setup.add_argument('--key-file', help="a file holding the server's key (always-on; on-demand: else generated)")
    setup.add_argument('--pi-file', help="Pi's provider fields, a JSON object as Pi's models.json holds one")
    setup.add_argument('--private-ok', action='store_true', help='http to a private address is meant')
    setup.add_argument('--keyless', action='store_true', help='always-on, on this machine: the server takes no key')
    setup.add_argument('--memory-gb', help='GiB of memory, only where nothing here measures it')
    setup.add_argument('--measure', action='store_true', help='start once, record its video memory and memory use')
    setup.add_argument('--fit', action='store_true', help="the largest context up to the start command's -c that fits "
                       "this machine's graphics card, found by trial loads; implies --measure")
    setup.add_argument('--health-seconds', type=int, default=DEFAULT_HEALTH_SECONDS)
    setup.add_argument('--stop-grace-seconds', type=int, default=DEFAULT_STOP_GRACE_SECONDS)
    fetch = local_verbs.add_parser('fetch', help='one file over https, sha256 checked')
    fetch.add_argument('--url', required=True)
    fetch.add_argument('--sha256', required=True)
    fetch.add_argument('--unzip-to', help='unzip into this folder under <localRoot> (a runner)')
    fetch.add_argument('--to', help='a drive or folder for a model file')
    fetch.add_argument('--name', help='the artefact this fetch installs: its own folder and manifest')
    fetch.add_argument('--size', help='bytes the proposal saw: a different size now refuses')
    fetch.add_argument('--companion-url', help="a runner build's second zip (with --name), unzipped beside it")
    fetch.add_argument('--companion-sha256')
    fetch.add_argument('--companion-size', help='bytes the proposal saw for the companion zip')
    fetch.add_argument('--context', help='model file: the context its memory check assumes (default: standard)')
    fetch.add_argument('--memory-gb', help='model file: GiB of memory, only where nothing here measures it')
    fetch.add_argument('--yes', action='store_true', help='no question: the size was shown and agreed')
    start = local_verbs.add_parser('start', help="start a provider's server by hand")
    start.add_argument('name')
    start.add_argument('--force', action='store_true', help="the user's terminal: start over a GPU engine hold")
    stop = local_verbs.add_parser('stop', help='stop a server (every one without a name); its runs end first')
    stop.add_argument('name', nargs='?')
    local_verbs.add_parser('status', help='local providers and their servers')
    remove = local_verbs.add_parser('remove', help="uninstall what Sinter installed for an entry or an unused artefact "
                                                   "(the user's terminal; paths and sizes shown before the yes)")
    remove.add_argument('name', nargs='?')
    remove.add_argument('--drop-identity', action='store_true', help="also drop the entry's trust identity")
    remove.add_argument('--artefact', help='an artefact no entry uses')


def run_local(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    verb = args.local_verb
    if verb == 'fetch':
        _terminal_only(env)  # d332: fetch holds the owner's terminal, never a session's
        return run_fetch(env, now, args)
    if verb in ('setup', 'remove'):
        _terminal_only(env)
    if verb == 'start' and args.force:
        _terminal_only(env)
    caller: frozenset[str] | None = None
    if verb == 'stop':
        if args.name is not None and not _known(env, args.name):  # C1: before any path is built from it
            raise Refusal(NO_SUCH.format(name=args.name))
        caller = stopper_ids(root, env)  # I1: None = the user's terminal
    project = project_of(root, env)  # ruling T6-a: wake lines name a same-project waiter by it
    _wake(reconcile_local(env, now, job_not_closed), project)
    if verb == 'setup':
        return _setup(project, env, now, args)
    if verb == 'start':
        return _start(project, env, now, args.name, args.force)
    if verb == 'stop':
        return _stop(project, env, now, args.name, caller)
    if verb == 'remove':
        import sessions_pi_remove  # call time: it imports this module's import chain (propose rules)
        return sessions_pi_remove.run_remove(project, env, now, args)
    return _status(env, now)


def _wake(waiters: list[Waiter], project: Path) -> None:
    for line in wake_lines(waiters, project):
        print(line)


# -- setup ------------------------------------------------------------------------------------------------------------


def _read_start(args: argparse.Namespace) -> list[str] | None:
    """--start or --start-file's JSON list (the CLI's reading; setup_from takes the list); None when neither."""
    if not (args.start or args.start_file):
        return None
    try:
        text = Path(args.start_file).read_text(encoding='utf-8') if args.start_file else args.start
        argv = json.loads(text)
    except (OSError, ValueError) as error:
        raise Refusal(f'{BAD_START} ({error})') from None
    if not isinstance(argv, list) or not all(isinstance(item, str) for item in argv):
        raise Refusal(BAD_START)
    return argv


def _read_pi_fields(args: argparse.Namespace) -> dict[str, Any] | None:
    """--pi-file's JSON object (the CLI's reading); None without the flag."""
    if not args.pi_file:
        return None
    try:
        fields = json.loads(Path(args.pi_file).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise Refusal(BAD_PI_FILE.format(path=args.pi_file, why=error)) from None
    if not isinstance(fields, dict):
        raise Refusal(BAD_PI_FILE.format(path=args.pi_file, why='not a JSON object'))
    return fields


def _start_argv(start: Sequence[str], key: Path) -> tuple[str, ...]:
    if not all(isinstance(item, str) for item in start):
        raise Refusal(BAD_START)
    argv = [item.replace(KEY_FILE_MARK, str(key)) for item in start]
    refusal = start_refusal(argv)
    if refusal is not None:
        raise Refusal(refusal)
    return tuple(argv)


def _given_key(path: str) -> str:
    try:
        value = Path(path).read_text(encoding='utf-8').strip()
    except OSError as error:
        raise Refusal(f'{path} cannot be read ({error.strerror}).') from None
    if not value or not all('!' <= char <= '~' for char in value):
        raise Refusal(BAD_KEY.format(path=path))
    return value


def _pi_entry(args: argparse.Namespace, name: str, given: Mapping[str, Any] | None) -> dict[str, Any]:
    """Pi's provider object: the given fields (Pi's own shape) or the least one, with setup's baseUrl and apiKey (a
    keyless server: the literal KEYLESS_API_KEY, R26)."""
    own = {'baseUrl': args.base_url, 'apiKey': KEYLESS_API_KEY if args.keyless else '$' + key_env_name(name)}
    fields: Any = given if given is not None else {'api': 'openai-completions', 'authHeader': True,
                                                   'models': [{'id': args.alias}]}
    why = None
    if not isinstance(fields, dict):
        why = 'not a JSON object'
    elif any(key in fields and fields[key] != value for key, value in own.items()):
        why = f'baseUrl and apiKey are setup\'s own (apiKey = "{own["apiKey"]}": the key never goes in a file)'
    elif not isinstance(fields.get('models'), list) or not any(
            isinstance(model, dict) and model.get('id') == args.alias for model in fields['models']):
        why = f'models must be a list holding a model with id {args.alias} (the alias)'
    elif not all(_no_cost(model) for model in fields['models']):
        why = "a local model costs 0 (cost is setup's own): leave cost out, or give it 0"
    if why is not None:
        raise Refusal(BAD_PI_FILE.format(path=args.pi_file or 'the Pi provider fields', why=why))
    models = [{**model, 'cost': dict(ZERO_COST)} if isinstance(model, dict) else model for model in fields['models']]
    return {**fields, 'models': models, **own}


def _no_cost(model: Any) -> bool:
    cost = model.get('cost', {}) if isinstance(model, dict) else {}
    return isinstance(cost, dict) and all(value == 0 and not isinstance(value, bool) for value in cost.values())


def _pi_models() -> tuple[Path, dict[str, Any], int]:
    """Pi's models.json the shipped runner's workers read (PI_AGENT_DIR), its data and the mode its rewrite keeps
    (I2; NEW_FILE_MODE for a new one); a path that is not a regular file, or text that is not a JSON object, refuses:
    never overwritten."""
    path = sessions_pi_local.PI_AGENT_DIR / PI_MODELS_FILE
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return path, {}, NEW_FILE_MODE
    if not stat.S_ISREG(mode):
        raise Refusal(PI_NOT_FILE.format(path=path))
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('providers', {}), dict):
            raise ValueError('not an object with a providers object')
    except (OSError, ValueError) as error:
        raise Refusal(PI_DAMAGED.format(path=path, detail=error)) from None
    return path, data, stat.S_IMODE(mode)


class _SetupFiles(NamedTuple):
    pi_path: Path
    pi_data: dict[str, Any]
    pi_mode: int
    state: Path
    models: Models


def _setup_files(env: Mapping[str, str], p: LocalProvider) -> _SetupFiles:
    """Pi's models.json and Sinter's models.json as they are now, setup's refusals checked with `p` in them (nothing
    written): a hand-written Pi provider of the name (M2), a key variable clash, its server up (OS4), a USD budget for
    the name (I1)."""
    pi_path, pi_data, pi_mode = _pi_models()
    state = state_dir(env)
    models = load_models(state)
    name = p.name
    if name in pi_data.get('providers', {}) and name not in models.local:  # M2: a hand-written provider stays
        raise Refusal(PI_NOT_OURS.format(path=pi_path, name=name))
    for other in models.local:
        if other != name and key_env_name(other) == key_env_name(name):
            raise Refusal(KEY_NAME_CLASH.format(name=name, other=other, variable=key_env_name(name)))
    if _read_file(server_json(env, name)) is not None or _pidfile(env, name).exists():
        raise Refusal(SERVER_UP.format(name=name))  # OS4
    models_text(state, replace(models, local={**models.local, name: p}))  # I1: refused before any write
    return _SetupFiles(pi_path, pi_data, pi_mode, state, models)


def _save_setup(env: Mapping[str, str], now: datetime, p: LocalProvider, entry: dict[str, Any], key: Path,
                secret: str) -> None:
    """Both models files reread under models_lock (j423), setup's refusals checked again on them, then the key and
    both files written: another writer's change meanwhile is kept, only `p` merged in."""
    with models_lock(state_dir(env), now):
        files = _setup_files(env, p)
        if not p.keyless:  # R26: no key file for a keyless server
            write_key(key, secret)
        pi_data = {**files.pi_data, 'providers': {**files.pi_data.get('providers', {}), p.name: entry}}
        _write_atomic(files.pi_path, json.dumps(pi_data, indent=2) + '\n', mode=files.pi_mode)
        save_models(files.state, replace(files.models, local={**files.models.local, p.name: p}))
        dropped = False  # FL-9: a keyed setup's secret goes (derived path only), after both writes (RR-2)
        if p.keyless and key.is_file():
            with contextlib.suppress(OSError):
                key.unlink()
                dropped = True
    keyed = f'Key: {key} (Pi reads it as ${key_env_name(p.name)}).'
    keyless = f'Keyless: Pi sends {KEYLESS_API_KEY}.' + (f' Its old key file {key} was removed.' if dropped else '')
    print(f'Local provider {p.name} set up: {p.mode}, {p.base_url}, serves {p.alias}. '
          f'{keyless if p.keyless else keyed} Pi provider written to {files.pi_path}.')


def follow_alias(state: Path, local: LocalProvider, new: str, now: datetime) -> bool:
    """An always-on server now serving `new`, not its alias (fingerprint at_health, T18): the model id setup wrote in
    Pi's models.json -> `new` (already `new` after a crash between the writes: kept), then Sinter's local record and
    every entry naming <provider>/<old alias>, both under models_lock as _save_setup. Pi's file naming neither id ->
    Refusal(PROVIDER_CHANGED). Another writer changed the alias meanwhile -> False, nothing written."""
    old, name = local.alias, local.name
    with models_lock(state, now):
        models = load_models(state)
        current = models.local.get(name)
        if current is None or current.alias != old:
            return False
        pi_path, pi_data, pi_mode = _pi_models()
        provider = pi_data.get('providers', {}).get(name)
        listed = provider.get('models') if isinstance(provider, dict) else None
        ids = [model.get('id') for model in listed if isinstance(model, dict)] if isinstance(listed, list) else []
        if old not in ids and new not in ids:
            raise Refusal(PROVIDER_CHANGED.format(name=name))
        if new not in ids:
            renamed = [{**model, 'id': new} if isinstance(model, dict) and model.get('id') == old else model
                       for model in listed or []]
            _write_atomic(pi_path, json.dumps({**pi_data, 'providers': {
                **pi_data['providers'], name: {**provider, 'models': renamed}}}, indent=2) + '\n', mode=pi_mode)
        moved = {entry: replace(item, model=f'{name}/{new}') for entry, item in models.entries.items()
                 if item.model == f'{name}/{old}'}
        save_models(state, replace(models, entries={**models.entries, **moved},
                                   local={**models.local, name: replace(current, alias=new)}))
    print(ALIAS_FOLLOWED.format(provider=name, new=new, old=old, entries=', '.join(sorted(moved)) or 'none'))
    return True


def _setup(project: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """The CLI's setup: --start / --start-file and --pi-file read here, the rest setup_from's. FL-4: the name, URL and
    mode refusals first, before either file is read (setup_from checks again on the content)."""
    refusal = _setup_refusal(args, [] if (args.start or args.start_file) else None, ())
    if refusal is not None:
        raise Refusal(refusal)
    return setup_from(project, env, now, args, _read_start(args), _read_pi_fields(args))


def _setup_refusal(args: argparse.Namespace, start: list[str] | None, uses: tuple[str, ...]) -> str | None:
    """setup's refusals before anything is read or written; the name first (T2-R1)."""
    refusal = name_refusal(args.name) or next(filter(None, map(artefact_name_refusal, uses)), None)
    if refusal is None:
        refusal = url_refusal(args.base_url, args.private_ok)
    on_demand, always_on = args.mode == 'on-demand', args.mode == 'always-on'
    if refusal is None and on_demand and not is_loopback(args.base_url):
        refusal = NOT_LOCAL.format(provider=args.name, url=_without_userinfo(args.base_url))
    if refusal is None and always_on and (start is not None or args.measure or args.fit or args.memory_gb):
        refusal = START_ALWAYS_ON
    if refusal is None and on_demand and start is None:
        refusal = NO_START
    if refusal is None and args.keyless:  # R26: an always-on loopback server, no key file given
        refusal = (KEYLESS_ON_DEMAND if not always_on else KEYLESS_WITH_KEY if args.key_file else None
                   if is_loopback(args.base_url) else KEYLESS_NOT_LOOPBACK.format(url=_without_userinfo(args.base_url)))
    if refusal is None and always_on and not args.key_file and not args.keyless:
        refusal = NO_KEY
    return refusal


def _given_memory(text: str | None) -> Memory | None:
    """--memory-gb (R27): only where nothing measures the memory (MEMORY_GIVEN_KNOWN otherwise)."""
    if text is None:
        return None
    if not GIB_SHAPE(text) or float(text) <= 0:  # FL-8: the sender gate's own shape, one place
        raise Refusal(BAD_MEMORY_GB.format(value=text))
    return memory_given(machine_memory(), float(text))


def setup_from(project: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace,
               start: list[str] | None, pi_provider: dict[str, Any] | None, uses: tuple[str, ...] = ()) -> int:
    """pi local setup from given content (M2): `start` (the JSON list, {keyFile} not filled in) and `pi_provider`
    (Pi's provider fields) as given, never reread from --start-file / --pi-file (pi apply passes a proposal's).
    `uses` (R19): the artefacts the entry runs, written once it is set up; () keeps an earlier list. Keyless: one
    keyed-route request without a key first (R26). An always-on server's fingerprint is the baseline (at_adopt)."""
    refusal = _setup_refusal(args, start, uses)
    if refusal is not None:
        raise Refusal(refusal)
    name, memory = args.name, _given_memory(args.memory_gb)
    routes = (_origin(args.base_url) + KEYED_ROUTE, args.base_url.rstrip('/') + MODELS_ROUTE)  # FL-2: vLLM keys /v1
    if args.keyless and any(_get(route, None)[0] in (401, 403) for route in routes):  # outside every lock
        raise Refusal(KEYLESS_BUT_KEYED.format(url=_without_userinfo(args.base_url)))
    key = key_path(env, name)
    start_argv = _start_argv(start, key) if args.mode == 'on-demand' and start is not None else ()
    limits = fit_limits() if args.fit else None  # j374 D1: limits and -c refused before any card read or write
    argument = context_argument(start_argv, limits.context_floor) if limits is not None else None
    template = _chat_template(env, name, start_argv) if args.mode == 'on-demand' else None
    if template is not None:  # in the start before its checksum: spawn and ownership use the start verbatim
        start_argv = (*start_argv, '--chat-template-file', template[0])
    secret = '' if args.keyless else _given_key(args.key_file) if args.key_file else secrets.token_hex(32)
    entry = _pi_entry(args, name, pi_provider)
    p = LocalProvider(name=name, mode=args.mode, base_url=args.base_url, alias=args.alias, key_file=str(key),
                      start=start_argv, health_seconds=max(1, args.health_seconds),
                      stop_grace_seconds=max(0, args.stop_grace_seconds), vram_gb=None, ram_gb=None,
                      vram_measurable=False, private_ok=args.private_ok, checksum='', keyless=args.keyless)
    p = replace(p, checksum=provider_checksum(p))
    files = _setup_files(env, p)
    if uses:  # FL-5: before the provider is saved, on every path: a list naming a provider not set up protects more
        write_uses(env, name, uses)
    if limits is not None and argument is not None:
        cards = sessions_busy.gpu_cards()
        if cards is not None and len(cards) == 1:
            return _setup_fit(project, env, now, p, entry, key, secret, limits, argument, cards[0][0], template)
        print((FIT_MULTI_GPU if cards else FIT_NO_READER).format(cards=len(cards or []), asked=argument.asked))
        print(ESTIMATE_ONLY)
        memory = memory or machine_memory(cards or [])
    if memory is not None:
        print(summary_line(memory))
    earlier = files.models.local.get(name)
    measured = earlier is not None and (earlier.vram_gb is not None or earlier.ram_gb is not None)
    if measured and earlier is not None and earlier.checksum == p.checksum:  # final review M5: same server, same load
        p = replace(p, vram_gb=earlier.vram_gb, ram_gb=earlier.ram_gb, vram_measurable=earlier.vram_measurable)
    template_before = _write_template(template)
    try:
        _save_setup(env, now, p, entry, key, secret)
    except BaseException:  # review I1: the earlier provider's start may name this file
        _restore_template(template, template_before)
        raise
    _template_line(template)
    if p.mode == 'always-on':
        try:
            at_adopt(state_dir(env), p, read_key(p, env), sessions_pi_server.HTTP_GET, now)
        except (OSError, Refusal) as error:  # FL-6: set up already; the baseline only waits for the first run
            print(BASELINE_NOT_RECORDED.format(name=name, detail=error))
    if args.measure or args.fit:
        return _measure(project, env, now, p)
    if measured and p.vram_gb is None and p.ram_gb is None:
        print(MEASURE_DROPPED.format(name=name))
    return 0


def _setup_fit(project: Path, env: Mapping[str, str], now: datetime, p: LocalProvider, entry: dict[str, Any],
               key: Path, secret: str, limits: FitLimits, argument: ContextArgument, total: float,
               template: tuple[str, str] | None = None) -> int:
    """--fit (j374 D1, D2), all under server.lock: busy -> 75, nothing written; the key written first when absent (a
    trial load needs it), removed again on any non-success (refusal, 75, error, Ctrl-C); the trial loads (run_fit stops
    a trial server left up); then both models files read afresh, checked and written with the fitted -c."""
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(server_lock(env, p.name, now, _lock_wait(p)))
        except Refusal as held:  # another start or stop outlasts the bounded wait: a wait (M6)
            print(held)
            return sessions_busy.MACHINE_BUSY
        made = done = wrote = False
        template_before: bytes | None = None
        try:
            if _read_file(server_json(env, p.name), locked=True) is not None or _pidfile(env, p.name).exists():
                raise Refusal(SERVER_UP.format(name=p.name))  # started since the check above
            reasons = sessions_busy.busy_reasons(env)
            if reasons:
                print(BUSY_NOW.format(reasons='; '.join(reasons)))
                return sessions_busy.MACHINE_BUSY
            template_before, wrote = _write_template(template), True  # before the trial load: its start names the file
            if not key.exists():
                write_key(key, secret)
                made = True
            named = _model_file(p.start)
            result = run_fit(env, p, argument, total, limits, Path(named).name if named else p.alias,
                             _model_file_gb(p.start), _end_run(state_dir(env), now),
                             lambda waiters: _wake(waiters, project))
            fitted = _fitted(p, argument, result)
            _save_setup(env, now, fitted, _sized_entry(entry, result.context), key, secret)
            done = True
            _template_line(template)
            print(result.line(p.name))
            return 0
        except MachineBusy as busy:
            _wake(woken_of(busy), project)
            print(busy)
            return sessions_busy.MACHINE_BUSY
        except Refusal as refused:
            _wake(woken_of(refused), project)
            raise
        finally:
            if made and not done:
                key.unlink(missing_ok=True)
            if wrote and not done:  # review I1: as it was, as the key
                _restore_template(template, template_before)


def _fitted(p: LocalProvider, argument: ContextArgument, result: FitResult) -> LocalProvider:
    """The provider the fit chose: its -c the fitted size (same spelling), vramGb the chosen load's footprint (GiB, 0.1)
    at least its model file (F6), ramGb the memory it took."""
    start = with_context(p.start, argument, result.context)
    vram = round(result.footprint, 1)
    floor = _model_file_gb(start)
    if floor is not None and vram < floor:
        print(VRAM_FLOOR.format(name=p.name, measured=vram, size=floor))
        vram = floor
    fitted = replace(p, start=start, vram_gb=vram, ram_gb=result.ram_gb, vram_measurable=True)
    return replace(fitted, checksum=provider_checksum(fitted))


def _sized_entry(entry: dict[str, Any], context: int) -> dict[str, Any]:
    """Pi's provider with each model's contextWindow at most the fitted size (D2): absent or larger -> `context`."""
    def sized(model: Any) -> Any:
        window = model.get('contextWindow') if isinstance(model, dict) else None
        if not isinstance(model, dict) or (isinstance(window, (int, float)) and not isinstance(window, bool)
                                           and window <= context):
            return model
        return {**model, 'contextWindow': context}
    return {**entry, 'models': [sized(model) for model in entry['models']]}


def _gib_rounded_up(size: int) -> float:
    return (size * 10 + GIB - 1) // GIB / 10


def _chat_template(env: Mapping[str, str], name: str, start: Sequence[str]) -> tuple[str, str] | None:
    """(absolute path, text) of the model's own template with later system turns allowed (j359), when `start` holds
    --jinja and no template flag, its model file reads as GGUF and the fix is known; else None (start unchanged)."""
    joined = tuple(f'{flag}=' for flag in TEMPLATE_FLAGS)
    if '--jinja' not in start or any(item in TEMPLATE_FLAGS or item.startswith(joined) for item in start):
        return None
    model = _model_file(start)
    original = gguf_chat_template(Path(model)) if model else None
    fixed = later_system_fixed(original) if original is not None else None
    return None if fixed is None else (os.path.abspath(template_path(env, name)), fixed)


def _write_template(template: tuple[str, str] | None) -> bytes | None:
    """The template file by temp + replace; returns its earlier bytes (None: absent) for _restore_template. A failure
    refuses setup before anything else is written."""
    if template is None:
        return None
    path, text = template
    try:
        earlier = Path(path).read_bytes() if os.path.lexists(path) else None
        _write_atomic(Path(path), text)
    except OSError as error:
        raise Refusal(TEMPLATE_UNWRITTEN.format(path=path, detail=error.strerror or error)) from None
    return earlier


def _restore_template(template: tuple[str, str] | None, earlier: bytes | None) -> None:
    """The template file back as it was before setup wrote it (absent -> removed); a failure is said, never raised."""
    if template is None:
        return
    path = Path(template[0])
    try:
        if earlier is None:
            path.unlink(missing_ok=True)
        else:
            temp = path.with_name(f'{path.name}.{os.getpid()}.back')
            temp.write_bytes(earlier)
            os.replace(temp, path)
    except OSError as error:
        print(TEMPLATE_NOT_RESTORED.format(path=path, detail=error.strerror or error))


def _template_line(template: tuple[str, str] | None) -> None:
    """The Chat template line, once setup saved the provider whose start names the file."""
    if template is not None:
        print(TEMPLATE_WRITTEN.format(path=template[0]))


def _model_file(start: Sequence[str]) -> str | None:
    return next((value for flag, value in zip(start, start[1:]) if flag in MODEL_FLAGS), None)


def _model_file_gb(start: Sequence[str]) -> float | None:
    """The size of the file `start` names with -m / --model, GiB rounded up to 0.1; None without one or no such file."""
    named = _model_file(start)
    try:
        found = os.stat(named) if named else None
    except OSError:
        return None
    return _gib_rounded_up(found.st_size) if found is not None and stat.S_ISREG(found.st_mode) else None


def _measure(project: Path, env: Mapping[str, str], now: datetime, p: LocalProvider) -> int:
    """One start by hand: free video memory and memory before and after the load, recorded as vramGb / ramGb.
    vramGb at least the model file's size: the drop under-reads when other programs free theirs meanwhile (WDDM)."""
    vram_before, ram_before = sessions_busy.free_vram_gb(), sessions_busy.available_ram_gb()
    try:
        acquire(env, p, None, 'hand', now, job_open)
        vram_after, ram_after = sessions_busy.free_vram_gb(), sessions_busy.available_ram_gb()
        _wake(stop_server(env, p.name, now, _end_run(state_dir(env), now)), project)
    except (MachineBusy, Refusal) as error:
        _wake(woken_of(error), project)
        print(f'{error}\nNot measured: the provider is set up without vramGb and ramGb.')
        return sessions_busy.MACHINE_BUSY if isinstance(error, MachineBusy) else 2

    def delta(before: float | None, after: float | None) -> float | None:
        return None if before is None or after is None else round(max(0.0, before - after), 1)

    vram, ram = delta(vram_before, vram_after), delta(ram_before, ram_after)
    floor = _model_file_gb(p.start)
    if vram is not None and floor is not None and vram < floor:
        print(VRAM_FLOOR.format(name=p.name, measured=vram, size=floor))
        vram = floor
    state = state_dir(env)
    measured = replace(p, vram_gb=vram, ram_gb=ram, vram_measurable=vram_before is not None)
    with models_lock(state, now):  # reloaded under it: only this provider's record changes (j423)
        models = load_models(state)
        if models.local.get(p.name) != p:  # another setup rewrote it meanwhile: this measure is of the old one
            print(MEASURE_CHANGED.format(name=p.name))
            return 2
        save_models(state, replace(models, local={**models.local, p.name: measured}))
    print(f'Measured {p.name}: video memory {vram} GB, memory {ram} GB.' if vram is not None else
          f'Measured {p.name}: memory {ram} GB. No video memory reader here: the video memory check is skipped.')
    return 0


# -- start, stop, status ----------------------------------------------------------------------------------------------


def _provider(env: Mapping[str, str], name: str) -> LocalProvider:
    found = load_models(state_dir(env)).local.get(name)
    if found is None:
        raise Refusal(NO_SUCH.format(name=name))
    return found


def _start(project: Path, env: Mapping[str, str], now: datetime, name: str, force: bool) -> int:
    p = _provider(env, name)
    try:
        acquire(env, p, None, 'hand', now, job_open, force=force)
    except MachineBusy as busy:
        _wake(woken_of(busy), project)
        print(busy)
        return sessions_busy.MACHINE_BUSY
    except Refusal as refusal:
        _wake(woken_of(refusal), project)
        raise
    print(f'Local model {name} up (started by hand): {p.base_url}, serves {p.alias}. Stop: pi local stop {name}.')
    return 0


def _end_run(state: Path, now: datetime) -> Callable[[str], None]:
    """A run on a server being stopped ends through `pi stop --force`'s path (end_run_forced): its runner's tree
    killed, then the record ends failed `local model stopped` (D2)."""
    def end(run: str) -> None:
        if not end_run_forced(state, run, now, 'failed', LOCAL_STOPPED, KILL_RUNNER, KILL_SECONDS, sleep=SLEEP,
                              monotonic=MONOTONIC):
            raise Refusal(RUN_NOT_ENDED.format(run=run))
    return end


def _known(env: Mapping[str, str], name: str) -> bool:
    """C1: a name `pi local stop` may build server paths from: a local provider, or a server file's provider name."""
    return name in load_models(state_dir(env)).local or name in server_names(env)


def _stop(project: Path, env: Mapping[str, str], now: datetime, name: str | None, caller: frozenset[str] | None) -> int:
    """Each named server, else every one; `caller` (stopper_ids): a session's ids, refused per server while another
    session's live lease is on it (I1, ruling T5-d); None = the user's terminal. Exit 2 when any was refused. A live
    Pi session's lease (D6): a bare stop keeps that server (KEPT; a session's KEPT_FOR_SESSION: naming it is refused
    to it; skipped before any run ends, decided again under server.lock); named, the user's terminal stops it
    (CUT_OFF names the Pi sessions), a session is refused."""
    names = [name] if name else server_names(env)
    if not names:
        print(NONE_UP)
        return 0
    code = 0
    for each in names:
        rows = pi_lease.leased_rows(env, each)  # lock-free: advice; stop_server decides under server.lock
        try:
            if rows and name is None:
                raise pi_lease.SessionLeaseKept(rows)
            woken = stop_server(env, each, now, _end_run(state_dir(env), now), caller, job_not_closed,
                                spare_session_leases=name is None)
        except pi_lease.SessionLeaseKept as kept:
            text = pi_lease.KEPT if caller is None else pi_lease.KEPT_FOR_SESSION
            print(text.format(name=each, row=', '.join(kept.rows)))
            continue
        except (MachineBusy, Refusal) as error:  # NotOurs too: its record went; never killed
            _wake(woken_of(error), project)
            print(error)
            code = 2 if isinstance(error, Refusal) else code or sessions_busy.MACHINE_BUSY
            continue
        print(f'Local model {each} stopped.')
        if rows and caller is None:
            print(pi_lease.CUT_OFF.format(name=each, row=', '.join(rows)))
        _wake(woken, project)
    return code


def _status(env: Mapping[str, str], now: datetime) -> int:
    for name, p in sorted(load_models(state_dir(env)).local.items()):
        measured = f', vramGb {p.vram_gb}, ramGb {p.ram_gb}' if p.vram_gb is not None or p.ram_gb is not None else ''
        print(f'Local provider {name}: {p.mode}, {p.base_url}, serves {p.alias}{measured}')
    lines = status_lines(env, now)
    print('\n'.join(lines) if lines else NONE_UP)
    return 0

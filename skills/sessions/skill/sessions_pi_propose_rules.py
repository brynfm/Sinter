"""pi propose's content rules (j299 T7): what a proposal may carry. R30: no control or format character in any
string, non-ASCII printed escaped. R2: an install-model start command runs a file of the runner artefact's manifest,
loads one file of the model artefact's, listens on loopback at the proposal's port, one slot, `--api-key-file` only
{keyFile}, every other flag on pi/llama-server-flags.json (T0), no download flag, no positional item; both files as
fetched (size, sha256). R5: artefacts installed, never pending (d336). R3: Pi provider fields with no key, header or
baseUrl. Used at propose and again at load (R23). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
import math
import os
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from sessions_base import Refusal
from sessions_pi_local_cli import KEY_FILE_MARK
from sessions_pi_manifest import (KIND_CLASH, InstalledFile, Manifest, artefact_name_refusal, file_digest,
                                  placement_refusal, read_artefact)
from sessions_trust_change import REFUSED_CATEGORIES  # R30: S1's set (Cc, Cf, Zl, Zp, Co, Cs)

FLAGS_FILE = Path(__file__).resolve().parent / 'pi' / 'llama-server-flags.json'  # T0: from the pinned --help
DOWNLOAD_FLAGS = frozenset({'-hf', '--hf-repo', '-hff', '--hf-file', '-hfr', '-hfd', '-hfv', '-hffv', '--hf-repo-v',
                            '--hf-file-v', '-mu', '--model-url', '-dr', '--docker-repo', '-hft', '--hf-token',
                            '-hfrd', '--hf-repo-draft', '-mmu', '--mmproj-url'})
MODEL_FLAGS = ('-m', '--model')
CONTEXT_FLAGS = ('-c', '--ctx-size')
SLOT_FLAGS = ('-np', '--parallel')
LOOPBACK_HOSTS = ('127.0.0.1', '::1')
RULED = frozenset({*MODEL_FLAGS, *CONTEXT_FLAGS, *SLOT_FLAGS, '--host', '--port', '--api-key-file'})
PI_FILE_KEYS = frozenset({'api', 'authHeader', 'models'})
PI_MODEL_KEYS = frozenset({'id', 'name', 'reasoning', 'input', 'contextWindow', 'maxTokens', 'compat', 'cost'})
PI_NEVER = frozenset({'apiKey', 'headers', 'baseUrl'})  # R3: keys and headers never in a file; baseUrl is setup's

BAD_CHARACTER = ('{where}: character U+{code:04X} ({category}) is refused in a proposal: it could fake a terminal line '
                 '(R30).')
BAD_START_FILE = '--start-file {path}: {why}.'
BAD_PI_FILE = '--pi-file {path}: {why}.'
PI_FILE_KEY = ('--pi-file: {key} is not a field a proposal may set ({allowed}); keys, headers and baseUrl never go in '
               'a file (R3).')
MANIFEST_MISSING = 'Artefact {artefact} has no manifest: propose its fetch first (pi propose fetch --name {artefact}).'
MANIFEST_PENDING = ("Artefact {artefact}'s fetch has not finished (its manifest is pending): apply that fetch first, "
                    'then propose again.')
ARTEFACT_KIND = 'Artefact {artefact} is a {kind} artefact: {flag} names a {wanted} one.'
NOT_AS_FETCHED = '{path} is not as fetched ({detail}): fetch it again, then propose again.'
START_FLAG_REFUSED = ('The start command gives {flag}: not a flag a proposal may carry (pi/llama-server-flags.json: '
                      'in-memory serving flags only, never a path, URL, address, listener, file or download).')
START_DOWNLOAD = 'The start command gives {flag}: a download flag. A proposal fetches only through pi propose fetch.'
START_POSITIONAL = 'The start command holds {value!r} where a flag belongs: after the program, only flags and values.'
START_NO_VALUE = 'The start command gives {flag} without its value.'
START_SWITCH_VALUE = 'The start command gives {flag} a value: it takes none.'
START_JOINED = 'The start command gives {flag}=VALUE: give {flag} and its value as two items.'
START_EMPTY ='The start command is empty: the runner file first, then its flags.'
RUNNER_NOT_RECORDED = "The start command runs {path}: not a file the runner artefact's manifest records."
MODEL_NOT_RECORDED = "The start command loads {path}: not a file the model artefact's manifest records."
START_NOT_FULL = ('The start command names {path}: a full path only (the server starts in another folder, where a '
                  'relative path names another file).')
MODEL_ONE ="The start command needs exactly one -m / --model: the model artefact's file."
HOST_REFUSED = 'The start command gives --host {value}: only 127.0.0.1 or ::1 (this machine).'
PORT_MISSING = "The start command needs --port {port} once: the proposal's port."
PORT_MISMATCH = "The start command gives --port {value}, not the proposal's {port}."
KEY_FILE_REFUSED = '--api-key-file takes exactly {mark} (setup fills in the key file): {value!r} given.'
KEY_MARK_ELSEWHERE = '{mark} goes only as the value of --api-key-file: {flag} holds it.'
PARALLEL_REFUSED = '{flag} {value}: one slot only (--parallel 1): llama.cpp splits the context over its slots.'
CONTEXT_ONE = 'The start command gives -c / --ctx-size more than once.'
FLAGS_UNUSABLE = '{path} cannot be read as the start flag allowlist ({detail}): nothing proposed.'


# -- text (R30) ---------------------------------------------------------------------------------------------------------


def text_refusal(where: str, value: object) -> str | None:
    """The first refused character (Cc, Cf, Zl, Zp, Co, Cs) in any string of `value` (lists, objects, keys too)."""
    if isinstance(value, str):
        for character in value:
            category = unicodedata.category(character)
            if category in REFUSED_CATEGORIES:
                return BAD_CHARACTER.format(where=where, code=ord(character), category=category)
        return None
    if isinstance(value, Mapping):
        items: list[object] = [item for pair in value.items() for item in pair]
        return next(filter(None, (text_refusal(where, item) for item in items)), None)
    if isinstance(value, (list, tuple)):
        return next(filter(None, (text_refusal(where, item) for item in value)), None)
    return None


def shown(text: str) -> str:
    """R30: printed with every non-ASCII and every refused (control, format, separator) character escaped."""
    escaped = ''.join(ascii(character)[1:-1] if unicodedata.category(character) in REFUSED_CATEGORIES else character
                      for character in text)
    return escaped.encode('ascii', 'backslashreplace').decode('ascii')


# -- the start command (R2) ---------------------------------------------------------------------------------------------


def allowed_flags(path: Path = FLAGS_FILE) -> dict[str, bool]:
    """Every allowlisted name and alias -> whether it takes a value; Refusal when the file cannot be used."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        flags = {name: entry['value'] for key, entry in data['flags'].items() for name in (key, *entry['aliases'])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise Refusal(FLAGS_UNUSABLE.format(path=path, detail=error)) from None
    if data.get('schema') != 1 or not all(isinstance(name, str) and isinstance(takes, bool)
                                          for name, takes in flags.items()):
        raise Refusal(FLAGS_UNUSABLE.format(path=path, detail='schema 1, names with value true or false'))
    return flags


class StartRefused(Exception):
    pass


class StartFlag(NamedTuple):
    name: str
    value: str | None
    position: int  # the item holding the value (the flag's own item when joined by =)
    prefix: str  # 'NAME=' when joined, else ''


def start_flags(argv: Sequence[str], flags: Mapping[str, bool]) -> list[StartFlag]:
    """The start command after its program, read as llama-server reads it: a value-taking flag takes the next item
    whatever it is; `--flag=value` split at the first `=`. Raises StartRefused for a positional item, a flag missing
    its value, a switch given one, a RULED flag joined by `=`, a download flag or a name off the allowlist (RULED
    values are judged after)."""
    found, index = [], 1
    while index < len(argv):
        token = argv[index]
        if not token.startswith('-') or token == '-':
            raise StartRefused(START_POSITIONAL.format(value=token))
        name, joined, value = token.partition('=')
        if name in DOWNLOAD_FLAGS:
            raise StartRefused(START_DOWNLOAD.format(flag=name))
        takes = True if name in RULED else flags.get(name)
        if takes is None:
            raise StartRefused(START_FLAG_REFUSED.format(flag=name))
        if joined and not takes:
            raise StartRefused(START_SWITCH_VALUE.format(flag=name))
        if joined and name in RULED:  # T7-11: setup reads a ruled flag's value from the next item only
            raise StartRefused(START_JOINED.format(flag=name))
        if joined:
            found.append(StartFlag(name, value, index, name + '='))
        elif takes:
            if index + 1 >= len(argv):
                raise StartRefused(START_NO_VALUE.format(flag=name))
            index += 1
            found.append(StartFlag(name, argv[index], index, ''))
        else:
            found.append(StartFlag(name, None, index, ''))
        index += 1
    return found


def same_path(one: str, other: str) -> bool:
    return os.path.normcase(os.path.abspath(one)) == os.path.normcase(os.path.abspath(other))


def _ruled_refusal(item: StartFlag, model_files: Sequence[InstalledFile], port: int) -> str | None:
    value = item.value or ''
    if KEY_FILE_MARK in value and item.name != '--api-key-file':
        return KEY_MARK_ELSEWHERE.format(mark=KEY_FILE_MARK, flag=item.name)
    if item.name in MODEL_FLAGS and not os.path.isabs(value):
        return START_NOT_FULL.format(path=value)
    if item.name in MODEL_FLAGS and not any(same_path(value, each.path) for each in model_files):
        return MODEL_NOT_RECORDED.format(path=value)
    if item.name == '--host' and value not in LOOPBACK_HOSTS:
        return HOST_REFUSED.format(value=value)
    if item.name == '--port' and value != str(port):
        return PORT_MISMATCH.format(value=value, port=port)
    if item.name == '--api-key-file' and value != KEY_FILE_MARK:
        return KEY_FILE_REFUSED.format(mark=KEY_FILE_MARK, value=value)
    if item.name in SLOT_FLAGS and value != '1':
        return PARALLEL_REFUSED.format(flag=item.name, value=value)
    return None


def install_argv_refusal(argv: Sequence[str], runner_files: Sequence[InstalledFile],
                         model_files: Sequence[InstalledFile], port: int, flags: Mapping[str, bool]) -> str | None:
    """R2: None when `argv` may start an install-model server: argv[0] a file of the runner artefact's manifest, one
    -m / --model a file of the model artefact's, --port the proposal's once, --host loopback or absent, --parallel 1,
    --api-key-file only {keyFile}, every other flag on the allowlist, no download flag, no positional item. Size and
    sha256 on disk: as_fetched."""
    if not argv:
        return START_EMPTY
    if not os.path.isabs(argv[0]):
        return START_NOT_FULL.format(path=argv[0])
    if not any(same_path(argv[0], each.path) for each in runner_files):
        return RUNNER_NOT_RECORDED.format(path=argv[0])
    try:
        found = start_flags(argv, flags)
    except StartRefused as refused:
        return str(refused)
    for item in found:
        refusal = _ruled_refusal(item, model_files, port)
        if refusal is not None:
            return refusal
    if sum(item.name in MODEL_FLAGS for item in found) != 1:
        return MODEL_ONE
    if sum(item.name == '--port' for item in found) != 1:
        return PORT_MISSING.format(port=port)
    if sum(item.name in CONTEXT_FLAGS for item in found) > 1:
        return CONTEXT_ONE
    return None


def with_context(argv: Sequence[str], context: int, flags: Mapping[str, bool]) -> list[str]:
    """`argv` with its one -c set to `context` in its own spelling; none -> `-c N` added at the end."""
    items = list(argv)
    given = [item for item in start_flags(items, flags) if item.name in CONTEXT_FLAGS]
    if not given:
        return [*items, '-c', str(context)]
    items[given[0].position] = f'{given[0].prefix}{context}'
    return items


def as_fetched(item: InstalledFile) -> None:
    """R2: the file as its manifest records it (size, then sha256), else Refusal."""
    try:
        size = os.stat(item.path).st_size
        digest = file_digest(item.path) if size == item.size else ''
    except OSError as error:
        raise Refusal(NOT_AS_FETCHED.format(path=item.path, detail=error.strerror or error)) from None
    if size != item.size:
        raise Refusal(NOT_AS_FETCHED.format(path=item.path, detail=f'{size:,} bytes, not {item.size:,}'))
    if digest != item.sha256:
        raise Refusal(NOT_AS_FETCHED.format(path=item.path, detail='its sha256 differs'))


def installed_manifest(env: Mapping[str, str], artefact: str, kind: str, flag: str) -> Manifest:
    """R5: the artefact's manifest, installed and of `kind`, every file in its R4 folder (placement_refusal) and of
    `kind`: else MANIFEST_MISSING, MANIFEST_PENDING (d336), ARTEFACT_KIND, the placement refusal or KIND_CLASH."""
    refusal = artefact_name_refusal(artefact)
    if refusal is not None:
        raise Refusal(refusal)
    manifest = read_artefact(env, artefact)
    if manifest is None:
        raise Refusal(MANIFEST_MISSING.format(artefact=artefact))
    if manifest.state != 'installed':
        raise Refusal(MANIFEST_PENDING.format(artefact=artefact))
    if manifest.kind != kind:
        raise Refusal(ARTEFACT_KIND.format(artefact=artefact, kind=manifest.kind, flag=flag, wanted=kind))
    for item in manifest.files:  # T7-1: no guard on manifests since 2026-12-17: placement re-checked on every read
        refusal = placement_refusal(env, artefact, item.path, item.kind)
        if refusal is None and item.kind != kind:
            refusal = KIND_CLASH.format(artefact=artefact, recorded=kind, kind=item.kind)
        if refusal is not None:
            raise Refusal(refusal)
    return manifest


# -- embedded files -----------------------------------------------------------------------------------------------------


def start_list(value: object, path: str) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(item, str) and item for item in value):
        raise Refusal(BAD_START_FILE.format(path=path, why='a JSON list of arguments, the runner file first'))
    return value


def pi_fields(value: object, path: str) -> dict[str, Any]:
    """R3 + allowlist: Pi provider fields with no key, header or baseUrl anywhere; top level and each model only
    their known fields."""
    if not isinstance(value, dict) or not isinstance(value.get('models'), list):
        raise Refusal(BAD_PI_FILE.format(path=path, why='a JSON object with a models list'))
    _pi_keys(value, PI_FILE_KEYS)
    for model in value['models']:
        if not isinstance(model, dict):
            raise Refusal(BAD_PI_FILE.format(path=path, why='each model a JSON object'))
        _pi_keys(model, PI_MODEL_KEYS)
    return value


def _pi_keys(value: dict[str, Any], allowed: frozenset[str]) -> None:
    for key in value:
        if key not in allowed:
            raise Refusal(PI_FILE_KEY.format(key=key, allowed=', '.join(sorted(allowed))))
    pending: list[object] = list(value.values())
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            never = PI_NEVER & set(item)
            if never:
                raise Refusal(PI_FILE_KEY.format(key=min(never), allowed=', '.join(sorted(allowed))))
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def no_constant(name: str) -> object:
    """json.loads parse_constant: NaN and Infinity are no JSON numbers (Pi's parser rejects them)."""
    raise ValueError(f'{name} is not a JSON number')


def finite_float(text: str) -> float:
    """json.loads parse_float: 1e999 parses to inf with no parse_constant call (RR7-1); refused as NaN is."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f'{text} is not a finite number')
    return value


def loads_strict(text: str) -> Any:
    """JSON with numbers Pi's parser reads: no NaN, Infinity or overflowing literal."""
    return json.loads(text, parse_constant=no_constant, parse_float=finite_float)


def _in_pi_folder(path: str) -> bool:
    """Under Pi's agent folder (links resolved), or the very file auth.json is by (st_dev, st_ino): a hard link
    elsewhere (RR7-2). Only stat is taken of auth.json, never its text."""
    import sessions_pi_local  # read at call time: tests point PI_AGENT_DIR at a temp folder
    agent = os.path.normcase(os.path.realpath(sessions_pi_local.PI_AGENT_DIR))
    real = os.path.normcase(os.path.realpath(path))
    if real == agent or real.startswith(agent.rstrip(os.sep) + os.sep):
        return True
    try:
        return os.path.samefile(path, os.path.join(agent, 'auth.json'))
    except OSError:  # either absent: not the same file
        return False


def read_files(start_file: str, pi_file: str) -> dict[str, Any]:
    """install-model: the start list and Pi fields read once, at propose; embedded, never re-read (spec R3-m4). A path
    in Pi's own folder (auth.json) is never opened."""
    texts = {}
    for key, path, bad in (('start', start_file, BAD_START_FILE), ('pi', pi_file, BAD_PI_FILE)):
        if _in_pi_folder(path):
            raise Refusal(bad.format(path=path, why="a file in Pi's own folder is never read (its keys live there)"))
        try:
            texts[key] = loads_strict(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise Refusal(bad.format(path=path, why=error)) from None
    return texts

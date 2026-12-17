"""Artefact manifests (j299 R19, d336): what one `pi local fetch --name A` placed, in
<localRoot>/installed/artefacts/<A>.json {kind, state, owned, files}, and which artefacts a local entry uses, in
<localRoot>/installed/entries/<N>.json {uses}. Read and write only: the deletion rules are T9's (I4). A file is
recorded only where fetch places it (R4, I3: `placement_refusal`) and by its real path. `state` pending = written
before the download, installed = sha256 checked and in place; `owned` = fetch placed it (a file found there already
is used, never owned). Every name read from a file is checked before a path is built from it (M1).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, cast

from sessions_base import Refusal
from sessions_pi_local import DEVICE_LIST, is_local_name, local_root
from sessions_pi_state import _write_atomic, pi_file_lock

INSTALLED_FOLDER = 'installed'
ARTEFACTS_FOLDER = 'artefacts'
ENTRIES_FOLDER = 'entries'
LOCK_FILE = 'installed.lock'
LOCK_WAIT_SECONDS = 10.0  # another fetch or setup writing a manifest: waited, then MANIFEST_BUSY
SINTER_MODELS = 'sinter-models'  # R4: <drive>\sinter-models\<A>\ or <full folder>/sinter-models/<A>/
KINDS = ('runner', 'model')
STATES = ('pending', 'installed')
DIGEST = re.compile(r'[0-9a-f]{64}')
CHUNK_BYTES = 1 << 20
REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT: a junction or link on Windows

BAD_ARTEFACT_NAME = ('{name} is not an artefact name: lowercase letters, digits, . _ -, starting with a letter or '
                     f'digit, not ending in a dot, and not a Windows device name ({DEVICE_LIST}).')
BAD_KIND = '{kind!r} is not an artefact kind: one of ' + ', '.join(KINDS) + '.'
PLACEMENT_OUTSIDE = ('{path} is not where Sinter places {kind} files of {artefact} ({where}): not recorded.')
PLACEMENT_NOT_REAL = '{path} is not its real path ({real}): Sinter records only real paths.'
PLACEMENT_LINKED = '{path} goes through a link or junction ({link}): Sinter records only real paths.'
MANIFEST_DAMAGED = ('{path} cannot be read as an artefact manifest ({detail}): Sinter changes and deletes nothing it '
                    'names until it is fixed or moved away.')
USES_DAMAGED = ('{path} cannot be read as an entry\'s artefact list ({detail}): Sinter deletes no artefact until it '
                'is fixed or moved away.')
NO_MANIFEST = 'Artefact {artefact} has no manifest: fetch it with pi local fetch --name {artefact} first.'
KIND_CLASH = 'Artefact {artefact} is a {recorded} artefact, not a {kind} one: name this fetch otherwise.'
MANIFEST_BUSY = ('Another pi command is writing an artefact manifest ({holder}): run again when it ends. Its lock: '
                 '{path}.')
WHERE = {'runner': '<localRoot>/runners/{artefact}/',
         'model': '<localRoot>/models/{artefact}/, <drive>/sinter-models/{artefact}/ or <folder>/sinter-models/'
                  '{artefact}/'}

Kind = Literal['runner', 'model']
State = Literal['pending', 'installed']


@dataclass(frozen=True)
class InstalledFile:
    path: str  # absolute, real (placement_refusal checked it)
    size: int
    sha256: str  # pinned: the fetch's --sha256 (a runner zip's members: as unzipped)
    kind: Kind


@dataclass(frozen=True)
class Manifest:
    artefact: str
    kind: Kind
    state: State
    owned: bool
    files: tuple[InstalledFile, ...]


# -- names and paths --------------------------------------------------------------------------------------------------


def artefact_name_refusal(name: str) -> str | None:
    """Why `name` cannot name an artefact, else None: a local name (NAME, no device name), checked before any path is
    built from it. No clash rule with provider names: artefacts and providers live in separate folders."""
    usable = isinstance(name, str) and is_local_name(name)  # is_local_name refuses the trailing dot Windows drops
    return None if usable else BAD_ARTEFACT_NAME.format(name=repr(name))


def _installed(env: Mapping[str, str]) -> Path:
    return local_root(env) / INSTALLED_FOLDER


def artefact_path(env: Mapping[str, str], artefact: str) -> Path:
    refusal = artefact_name_refusal(artefact)
    if refusal is not None:
        raise ValueError(refusal)
    return _installed(env) / ARTEFACTS_FOLDER / f'{artefact}.json'


def entry_uses_path(env: Mapping[str, str], entry: str) -> Path:
    if not isinstance(entry, str) or not is_local_name(entry):
        raise ValueError(f'{entry!r} is not a local entry name')
    return _installed(env) / ENTRIES_FOLDER / f'{entry}.json'


def file_digest(path: str | os.PathLike[str]) -> str:
    """The file's sha256, hex."""
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(CHUNK_BYTES), b''):
            digest.update(chunk)
    return digest.hexdigest()


# -- placement (R4, I3) -----------------------------------------------------------------------------------------------


def _key(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(path))


def _same_name(name: str, wanted: str) -> bool:
    return name.casefold() == wanted.casefold() if sys.platform == 'win32' else name == wanted


def _linked(path: str) -> str | None:
    """The first existing component of `path` that is a link, junction or other reparse point; None when none is."""
    parts = Path(path).parts
    for count in range(1, len(parts) + 1):
        prefix = os.path.join(*parts[:count])
        try:
            found = os.lstat(prefix)
        except OSError:
            return None  # the rest does not exist yet: nothing below can be a link today
        if stat.S_ISLNK(found.st_mode) or getattr(found, 'st_file_attributes', 0) & REPARSE_POINT:
            return prefix
    return None


def artefact_folder(env: Mapping[str, str], artefact: str, path: str, kind: str) -> Path | None:
    """`<base>/<A>` above `path`, nearest first, base the kind's R4 base; None when no folder above is. <localRoot> by
    its real path (F-9: fetch records real paths, so a linked config folder still places them)."""
    root = Path(os.path.realpath(local_root(env)))
    for folder in Path(os.path.abspath(path)).parents:
        if not _same_name(folder.name, artefact):
            continue
        base = folder.parent
        if kind == 'runner' and _key(base) == _key(root / 'runners'):
            return folder
        if kind == 'model' and (_key(base) == _key(root / 'models') or _same_name(base.name, SINTER_MODELS)):
            return folder
    return None


def placement_refusal(env: Mapping[str, str], artefact: str, path: str | os.PathLike[str], kind: str) -> str | None:
    """None when fetch may record `path` for `artefact`: absolute, no `..`, under its R4 folder (runner:
    <localRoot>/runners/<A>/; model: <localRoot>/models/<A>/ or any <drive or folder>/sinter-models/<A>/), its real
    path the same as written, no link or junction on any existing component. A path not there yet is judged on what
    exists of it."""
    refusal = artefact_name_refusal(artefact)
    if refusal is not None:
        return refusal
    if kind not in KINDS:
        return BAD_KIND.format(kind=kind)
    text = os.fspath(path)
    outside = PLACEMENT_OUTSIDE.format(path=text, kind=kind, artefact=artefact,
                                       where=WHERE[kind].format(artefact=artefact))
    if not os.path.isabs(text) or '..' in Path(text).parts:
        return outside
    lexical = os.path.abspath(text)
    real = os.path.realpath(lexical)
    if os.path.normcase(real) != os.path.normcase(lexical):
        return PLACEMENT_NOT_REAL.format(path=text, real=real)
    link = _linked(lexical)
    if link is not None:
        return PLACEMENT_LINKED.format(path=text, link=link)
    return None if artefact_folder(env, artefact, lexical, kind) is not None else outside


# -- manifests --------------------------------------------------------------------------------------------------------


def _file_from(item: object) -> InstalledFile:
    if not isinstance(item, dict):
        raise ValueError('a file is not an object')
    path, size, digest, kind = item.get('path'), item.get('size'), item.get('sha256'), item.get('kind')
    if not isinstance(path, str) or not os.path.isabs(path):
        raise ValueError('a file path is not a full path')
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise ValueError(f'{path}: size is not a whole number of bytes')
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ValueError(f'{path}: sha256 is not 64 lowercase hex digits')
    if kind not in KINDS:
        raise ValueError(f'{path}: kind is not one of {", ".join(KINDS)}')
    return InstalledFile(path, size, digest, cast(Kind, kind))


def _manifest_from(artefact: str, data: object) -> Manifest:
    if not isinstance(data, dict):
        raise ValueError('not an object')
    kind, files = data.get('kind'), data.get('files')
    if kind not in KINDS:
        raise ValueError(f'kind is not one of {", ".join(KINDS)}')
    if not isinstance(files, list):
        raise ValueError('files is not a list')
    state = data.get('state')  # d336: anything but installed reads as pending (never more than proven)
    return Manifest(artefact, cast(Kind, kind), 'installed' if state == 'installed' else 'pending',
                    data.get('owned') is True, tuple(_file_from(item) for item in files))


def _manifest_text(manifest: Manifest) -> str:
    files = [{'path': item.path, 'size': item.size, 'sha256': item.sha256, 'kind': item.kind}
             for item in manifest.files]
    return json.dumps({'kind': manifest.kind, 'state': manifest.state, 'owned': manifest.owned, 'files': files},
                      indent=2) + '\n'


def read_artefact(env: Mapping[str, str], artefact: str) -> Manifest | None:
    """The artefact's manifest; None when it has none; Refusal(MANIFEST_DAMAGED) when it cannot be read."""
    path = artefact_path(env, artefact)
    try:
        text = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Refusal(MANIFEST_DAMAGED.format(path=path, detail=error.strerror or error)) from None
    try:
        return _manifest_from(artefact, json.loads(text))
    except ValueError as error:
        raise Refusal(MANIFEST_DAMAGED.format(path=path, detail=error)) from None


def all_artefacts(env: Mapping[str, str]) -> list[str]:
    """Every artefact with a manifest, by name; a file whose name is no artefact name is skipped (never a path)."""
    folder = _installed(env) / ARTEFACTS_FOLDER
    try:
        names = sorted(path.stem for path in folder.glob('*.json'))
    except OSError:
        return []
    return [name for name in names if artefact_name_refusal(name) is None]


def _lock(env: Mapping[str, str]) -> AbstractContextManager[None]:
    return pi_file_lock(_installed(env) / LOCK_FILE, datetime.now(timezone.utc), MANIFEST_BUSY, LOCK_WAIT_SECONDS)


def _checked(env: Mapping[str, str], artefact: str, kind: str, files: Iterable[InstalledFile]) -> list[InstalledFile]:
    """Every file placed where R4 puts the artefact's kind (placement_refusal), each of that kind: else Refusal."""
    refusal = artefact_name_refusal(artefact) or (BAD_KIND.format(kind=kind) if kind not in KINDS else None)
    if refusal is not None:
        raise Refusal(refusal)
    checked = []
    for item in files:
        refusal = placement_refusal(env, artefact, item.path, item.kind)
        if refusal is None and item.kind != kind:
            refusal = KIND_CLASH.format(artefact=artefact, recorded=kind, kind=item.kind)
        if refusal is not None:
            raise Refusal(refusal)
        checked.append(replace(item, path=os.path.abspath(item.path)))
    return checked


def write_pending(env: Mapping[str, str], artefact: str, kind: str, files: Sequence[InstalledFile]) -> None:
    """Before any download (d336): the files fetch will place (names, pinned sha256, real paths), state pending, not
    owned. Replaces an earlier manifest of the name (the fetch's own rerun)."""
    checked = _checked(env, artefact, kind, files)
    path = artefact_path(env, artefact)
    with _lock(env):
        _write_atomic(path, _manifest_text(Manifest(artefact, cast(Kind, kind), 'pending', False, tuple(checked))))


def add_files(env: Mapping[str, str], artefact: str, kind: str, files: Sequence[InstalledFile]) -> None:
    """`files` into the artefact's manifest (a path recorded already: replaced), under the manifests' lock, written
    whole by temp + replace; no manifest yet -> a pending, not-owned one. Refused, nothing written: a file outside its
    placement, or a kind other than the manifest's."""
    checked = _checked(env, artefact, kind, files)
    path = artefact_path(env, artefact)
    with _lock(env):
        current = read_artefact(env, artefact) or Manifest(artefact, cast(Kind, kind), 'pending', False, ())
        if current.kind != kind:
            raise Refusal(KIND_CLASH.format(artefact=artefact, recorded=current.kind, kind=kind))
        new = {_key(item.path) for item in checked}
        kept = tuple(item for item in current.files if _key(item.path) not in new)
        _write_atomic(path, _manifest_text(replace(current, files=kept + tuple(checked))))


def mark_installed(env: Mapping[str, str], artefact: str, owned: bool) -> None:
    """sha256 checked and every file in place (d336): state installed; `owned` True when fetch placed them, False
    when they were there already (used, never deleted by Sinter)."""
    path = artefact_path(env, artefact)
    with _lock(env):
        current = read_artefact(env, artefact)
        if current is None:
            raise Refusal(NO_MANIFEST.format(artefact=artefact))
        _write_atomic(path, _manifest_text(replace(current, state='installed', owned=owned)))


def write_found(env: Mapping[str, str], artefact: str, kind: str, files: Sequence[InstalledFile]) -> None:
    """Files found in place, sha256 checked, with no manifest (d336, T6): one write, installed and not owned. Never a
    pending step first: a rerun reads pending + file in place as fetch's own interrupted run (owned)."""
    checked = _checked(env, artefact, kind, files)
    path = artefact_path(env, artefact)
    with _lock(env):
        if read_artefact(env, artefact) is not None:  # written since the caller looked: never replaced by found files
            raise Refusal(MANIFEST_BUSY.format(holder='another pi local fetch', path=path))
        _write_atomic(path, _manifest_text(Manifest(artefact, cast(Kind, kind), 'installed', False, tuple(checked))))


# -- entry uses -------------------------------------------------------------------------------------------------------


def read_uses(env: Mapping[str, str], entry: str) -> tuple[str, ...]:
    """The artefacts local entry `entry` uses; () when it records none. A list that is not one, or a name in it that
    is no artefact name (`..`, a drive, a device) -> Refusal(USES_DAMAGED): never a path built from it."""
    path = entry_uses_path(env, entry)
    try:
        text = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return ()
    except OSError as error:
        raise Refusal(USES_DAMAGED.format(path=path, detail=error.strerror or error)) from None
    try:
        data = json.loads(text)
        uses = data.get('uses') if isinstance(data, dict) else None
        if not isinstance(uses, list):
            raise ValueError('uses is not a list')
        bad = next((name for name in uses if artefact_name_refusal(name) is not None), None)
        if bad is not None:
            raise ValueError(f'{bad!r} is not an artefact name')
    except ValueError as error:
        raise Refusal(USES_DAMAGED.format(path=path, detail=error)) from None
    return tuple(uses)


def write_uses(env: Mapping[str, str], entry: str, uses: Sequence[str]) -> None:
    """The artefacts `entry` uses (each name checked: ValueError), written whole under the manifests' lock."""
    path = entry_uses_path(env, entry)
    for name in uses:
        refusal = artefact_name_refusal(name)
        if refusal is not None:
            raise ValueError(refusal)
    with _lock(env):
        _write_atomic(path, json.dumps({'uses': list(dict.fromkeys(uses))}, indent=2) + '\n')


def users_of(env: Mapping[str, str], artefact: str) -> list[str]:
    """Every local entry whose uses list `artefact`. A uses file under a name no entry can have, or one that cannot be
    read -> Refusal (a caller about to delete deletes nothing)."""
    artefact_path(env, artefact)  # the name checked
    folder = _installed(env) / ENTRIES_FOLDER
    try:
        names = sorted(path.stem for path in folder.glob('*.json'))
    except OSError:
        return []
    users = []
    for name in names:
        if not is_local_name(name):
            raise Refusal(USES_DAMAGED.format(path=folder / f'{name}.json', detail='not a local entry name'))
        if artefact in read_uses(env, name):
            users.append(name)
    return users

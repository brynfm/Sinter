"""pi local fetch --name A (j299 T6; R4, R4a, R19, lead d336): where an artefact's files go, the runner + companion zip
pair, and its manifest. Ownership is proof fetch placed the file: a `pending` manifest before any download, `installed`
once sha256 checked and in place (owned); a file found in place with no manifest is used, never owned; a pending
manifest + its file in place = this fetch's own interrupted run, completed as owned. `runners/<A>` with no manifest is
never taken over (even empty). The download steps are sessions_pi_local_fetch's (its seams). Part of sessions.py, one
module per area (j207)."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

import sessions_pi_local_fetch as fetch  # cycle by design: names read at call time only
import sessions_pi_manifest as manifests
from sessions_base import Refusal
from sessions_pi_manifest import SINTER_MODELS, InstalledFile, Manifest

RUNNERS_FOLDER = 'runners'
RUNNER_PROBE = 'llama-server'  # any file name: placement of runners/<A>/ judged before the network (T6-5)

NAME_UNZIP_TO = ('--name {artefact}: a runner build unzips into runners/{artefact} only; --unzip-to {folder!r} is not '
                 'that.')
FOLDER_USED = ('{folder} holds files this fetch did not place ({names}): an artefact\'s folder holds its own file '
               'only. Move them away or choose another --name.')
ELSEWHERE = ('Artefact {artefact} records other files ({paths}): one --name names one artefact; choose another name or '
             'remove it first.')
RUNNER_NOT_OURS = ('{folder} is there and no manifest says Sinter fetched it: Sinter never takes over a runner folder '
                   '(even an empty one). Move it away or choose another --name.')
FOUND_NOT_OWNED = ('{name} is here already, sha256 checked: {path}. Recorded as artefact {artefact}, used, not owned: '
                   'Sinter did not place it and never deletes it.')
COMPLETED = '{name} is in place, sha256 checked: artefact {artefact}\'s interrupted fetch completed ({path}).'
PENDING_OTHER = ('Artefact {artefact}\'s pending fetch pinned another file than {path} (its sha256 or size differs): '
                 'run it again with the pinned --sha256, or move {path} away and run again.')
INSTALLED_OTHER = ('Artefact {artefact} records another file than {path} (its sha256 differs): one --name names one '
                   'artefact; choose another name or remove it first.')
PART_NOT_OURS = ('{path} is there and no pending fetch of artefact {artefact} with this --sha256 made it (a stray '
                 'file, or a stopped fetch given another --sha256): Sinter never resumes into nor deletes it. Move it '
                 'away, then run again.')
HERE_ALREADY = '{name} is here already, sha256 checked: {path} (artefact {artefact}, {owned}).'
RUNNER_HERE = 'Artefact {artefact} is installed already, every file as recorded: {folder}.'
RUNNER_COMPLETED = 'Artefact {artefact}\'s interrupted fetch completed: every file as recorded in {folder}.'


def _folded(name: str) -> str:
    return name.casefold() if sys.platform == 'win32' else name


def _key(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(path))


def target(root: Path, request: fetch.Request) -> fetch.Target:
    """R4 placement, before any seam: a model into `<base>/<A>/` (base = <localRoot>/models, <drive>/sinter-models or
    <full folder>/sinter-models; a folder already named sinter-models used as is), base resolved once to its real
    path (Q2b); a runner's zips into <localRoot>/downloads, unzipped into <localRoot>/runners/<A>."""
    artefact = request.artefact
    assert artefact is not None
    if request.model:
        base = root / 'models' if request.to is None else fetch.to_folder(request.to)
        if request.to is not None and _folded(base.name) != _folded(SINTER_MODELS):
            base = base / SINTER_MODELS
        return fetch.Target(Path(os.path.realpath(base)) / artefact, None)
    if request.to is not None:
        raise Refusal(fetch.TO_NOT_MODELS)
    if request.unzip_to is not None and request.unzip_to.replace('\\', '/').split('/') != [RUNNERS_FOLDER, artefact]:
        raise Refusal(NAME_UNZIP_TO.format(artefact=artefact, folder=request.unzip_to))
    return fetch.Target(root / 'downloads', root / RUNNERS_FOLDER / artefact)


def fetch_named(env: Mapping[str, str], request: fetch.Request, where: fetch.Target, floor: float) -> int:
    """Under the file locks: the manifest read first (damaged -> refused), its kind matching this fetch's."""
    artefact = request.artefact
    assert artefact is not None
    manifest = manifests.read_artefact(env, artefact)
    kind = 'model' if request.model else 'runner'
    if manifest is not None and manifest.kind != kind:
        raise Refusal(manifests.KIND_CLASH.format(artefact=artefact, recorded=manifest.kind, kind=kind))
    if request.model:
        return _model(env, request, artefact, where.folder, manifest, floor)
    assert where.unzip_to is not None
    return _runner(env, request, artefact, where, manifest, floor)


# -- a model file ------------------------------------------------------------------------------------------------------


def _foreign(folder: Path, allowed: Iterable[str]) -> list[str]:
    """What `folder` holds besides plain files named in `allowed` (the fetch's file and its .part)."""
    if not folder.exists() and not folder.is_symlink():
        return []
    if not folder.is_dir() or folder.is_symlink():
        return [folder.name]
    names = {_folded(name) for name in allowed}
    return sorted(entry.name for entry in folder.iterdir()
                  if _folded(entry.name) not in names or entry.is_symlink() or not entry.is_file())


def _model(env: Mapping[str, str], request: fetch.Request, artefact: str, folder: Path, manifest: Manifest | None,
           floor: float) -> int:
    source = request.source
    final = folder / source.name
    refusal = manifests.placement_refusal(env, artefact, final, 'model')
    if refusal is not None:
        raise Refusal(refusal)
    others = _foreign(folder, (source.name, f'{source.name}.part'))
    if others:
        raise Refusal(FOLDER_USED.format(folder=folder, names=', '.join(others)))
    elsewhere = [item.path for item in (manifest.files if manifest else ()) if _key(item.path) != _key(final)]
    if elsewhere:
        raise Refusal(ELSEWHERE.format(artefact=artefact, paths=', '.join(elsewhere)))
    if final.exists():
        return _model_here(env, source, artefact, final, manifest)
    part = folder / f'{source.name}.part'
    if (part.exists() or part.is_symlink()) and not (manifest is not None and manifest.state == 'pending'
                                                     and _pins(manifest, final, source.sha256)):
        raise Refusal(PART_NOT_OURS.format(path=part, artefact=artefact))  # T6-3: never resumed into, nor deleted
    size = fetch.remote_size(source)
    fetch._check_room(folder, source.name, size - fetch.part_size(folder / f'{source.name}.part', size), floor)
    memory = fetch.memory_check(request, source.name, size)
    shown = fetch.TAKER.format(name=source.name, size=size / fetch.GB, size_bytes=size, folder=folder) + memory
    if not fetch.confirmed(request.yes, shown):
        return 1
    manifests.write_pending(env, artefact, 'model', [InstalledFile(str(final), size, source.sha256, 'model')])
    fetch.fetch_checked(source, folder, size)
    manifests.mark_installed(env, artefact, owned=True)
    print(f'Fetched {shown} sha256 checked: {final} (artefact {artefact})')
    return 0


def _pins(manifest: Manifest, final: Path, sha256: str, size: int | None = None) -> bool:
    """The manifest records exactly this one file: its path, this sha256 (and size, when given)."""
    if len(manifest.files) != 1:
        return False
    item = manifest.files[0]
    return _key(item.path) == _key(final) and item.sha256 == sha256 and (size is None or item.size == size)


def _model_here(env: Mapping[str, str], source: fetch.Source, artefact: str, final: Path,
                manifest: Manifest | None) -> int:
    """The file in place already, sha256 checked: no manifest -> used, not owned (one write, never pending); pending
    pinning exactly this file (path, size, sha256) -> this fetch's own interrupted run, completed as owned (T6-1:
    fetch renames only a file matching its pin into place); installed with this sha256 -> as recorded; else
    refused."""
    if fetch._sha256(final) != source.sha256:
        raise Refusal(fetch.OTHER_FILE.format(path=final))
    size = final.stat().st_size
    if manifest is None:
        manifests.write_found(env, artefact, 'model', [InstalledFile(str(final), size, source.sha256, 'model')])
        print(FOUND_NOT_OWNED.format(name=source.name, path=final, artefact=artefact))
    elif manifest.state == 'pending':
        if not _pins(manifest, final, source.sha256, size):
            raise Refusal(PENDING_OTHER.format(artefact=artefact, path=final))
        manifests.mark_installed(env, artefact, owned=True)
        print(COMPLETED.format(name=source.name, artefact=artefact, path=final))
    else:
        if not _pins(manifest, final, source.sha256):
            raise Refusal(INSTALLED_OTHER.format(artefact=artefact, path=final))
        owned = 'owned' if manifest.owned else 'used, not owned'
        print(HERE_ALREADY.format(name=source.name, path=final, artefact=artefact, owned=owned))
    return 0


# -- a runner build: one zip, or two (R4a) -----------------------------------------------------------------------------


def _complete(manifest: Manifest, folder: Path) -> bool:
    """`folder` holds exactly the manifest's files, each with its recorded size and sha256."""
    if not manifest.files or folder.is_symlink() or not folder.is_dir():
        return False
    present = {_key(path) for path in folder.rglob('*') if path.is_file() or path.is_symlink()}
    if present != {_key(item.path) for item in manifest.files}:
        return False
    return all(not Path(item.path).is_symlink() and os.path.getsize(item.path) == item.size
               and manifests.file_digest(item.path) == item.sha256 for item in manifest.files)


def _runner(env: Mapping[str, str], request: fetch.Request, artefact: str, where: fetch.Target,
            manifest: Manifest | None, floor: float) -> int:
    assert where.unzip_to is not None
    folder: Path = where.unzip_to
    downloads = where.folder
    refusal = manifests.placement_refusal(env, artefact, folder / RUNNER_PROBE, 'runner')  # T6-5: before any download
    if refusal is not None:
        raise Refusal(refusal)
    if folder.exists() or folder.is_symlink():
        if manifest is None:  # d336: never taken over, even empty
            raise Refusal(RUNNER_NOT_OURS.format(folder=folder))
        if not _complete(manifest, folder):
            raise Refusal(fetch.UNZIP_EXISTS.format(folder=folder))  # main's rule (M6) kept
        if manifest.state == 'pending':
            manifests.mark_installed(env, artefact, owned=True)
            print(RUNNER_COMPLETED.format(artefact=artefact, folder=folder))
        else:
            print(RUNNER_HERE.format(artefact=artefact, folder=folder))
        return 0
    wanted: list[tuple[fetch.Source, int]] = []  # (zip, its size) still to download
    for source in request.sources:
        final = downloads / source.name
        if final.exists():  # kept by an earlier run (no room to unzip, a refused second zip)
            if fetch._sha256(final) != source.sha256:
                raise Refusal(fetch.OTHER_FILE.format(path=final))
            continue
        wanted.append((source, fetch.remote_size(source)))
    need = sum(size - fetch.part_size(downloads / f'{source.name}.part', size) for source, size in wanted)
    names = ' + '.join(source.name for source in request.sources)
    fetch._check_room(downloads, names, need, floor)
    if wanted:
        total = sum(size for _, size in wanted)
        shown = fetch.TAKER.format(name=' + '.join(source.name for source, _ in wanted), size=total / fetch.GB,
                                   size_bytes=total, folder=folder)
        if not fetch.confirmed(request.yes, shown):
            return 1
    manifests.write_pending(env, artefact, 'runner', [])  # member names known once unzipped (before the rename)
    for source, size in wanted:
        fetch.fetch_checked(source, downloads, size)  # each sha256 checked; nothing unzipped unless both pass

    def record(partial: Path) -> None:
        files = [InstalledFile(str(folder / path.relative_to(partial)), path.stat().st_size,
                               manifests.file_digest(path), 'runner')
                 for path in sorted(partial.rglob('*')) if path.is_file()]
        manifests.add_files(env, artefact, 'runner', files)

    count = fetch._unzip([(downloads / source.name, source.name) for source in request.sources], folder, floor,
                         record)
    manifests.mark_installed(env, artefact, owned=True)
    print(f'Fetched {names}, sha256 checked, and unzipped {count} files into {folder} (artefact {artefact})')
    return 0

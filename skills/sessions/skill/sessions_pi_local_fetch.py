"""pi local fetch (j272 Task 5, rulings T5-a, T5-b; onboarding spec D4): one file per call, in this command (no
background process). Hard limits: busy first (exit 75), https only (redirects too), size shown and a yes (terminal, or
--yes), free disk on the target >= what is left to fetch + diskFloorGb (pi/local-limits.json only), a partial download
resumed by HTTP Range and hashed whole, sha256 checked (a mismatch deletes), zip-slip refused. --to places model files
only; --unzip-to unzips under <localRoot>. j299 T6: a model file's memory checked before the yes (R7, R27), --size
pins the proposal's size; --name A (placement, runner + companion zip, manifest): sessions_pi_local_fetch_named.
Seams: URL_SIZE, URL_OPEN, FREE_BYTES, IS_TERMINAL, ASK. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import math
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

import sessions_busy
import sessions_pi_local_estimate as estimate
import sessions_pi_local_fetch_named as named  # cycle by design: each reads the other's names only at call time
from sessions_base import Refusal
from sessions_pi_local import _has_control, _without_userinfo, device_name, local_root
from sessions_pi_local_fit import local_limit
from sessions_pi_manifest import artefact_name_refusal
from sessions_pi_state import pi_file_lock

GB = 1 << 30
CHUNK_BYTES = 1 << 20
READ_SECONDS = 60  # one socket read; a stalled download fails and resumes on the next call
USER_AGENT = 'sinter-pi-local-fetch'
FILE_NAME = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9._+-]*[A-Za-z0-9_+-])?')  # no trailing dot: Windows drops it (M5)
MODEL_SUFFIXES = ('.gguf', '.safetensors', '.bin')  # --to places these only (M6): never a program
NETWORK = (OSError, http.client.HTTPException, ValueError)  # URLError, HTTPError, timeouts, TLS: all OSError
SINTER_FOLDERS = ('keys', 'logs', 'servers', 'downloads', 'models', 'templates', 'installed')  # --unzip-to never (M5)
DRIVE = re.compile(r'[A-Za-z]:[\\/]?')
BYTES_TEXT = re.compile(r'[0-9]{1,15}')  # sessions_sender_verbs.BYTES's shape (--size, --companion-size)
GIB_TEXT = re.compile(r'[0-9]{1,4}(?:\.[0-9]{1,2})?')  # sessions_sender_verbs.GIB's shape (--memory-gb)
CONTEXT_TEXT = re.compile(r'[0-9]{1,9}')  # sessions_sender_verbs.NUMBER's digits (--context)

NOT_HTTPS = '{url} is not an https URL of a file: pi local fetch fetches over https only.'
BAD_DIGEST = '{flag} takes the 64 hex digits of the file sha256.'
BAD_NUMBER = '{flag} {value!r}: {what}.'
SIZE_CHANGED = ('{name} is {found:,} bytes now, not the {given:,} bytes proposed: not fetched; propose it again to see '
                'what changed.')
MEMORY_MODELS_ONLY = '--context and --memory-gb check a model file ({suffixes}) before its download: {name} is not one.'
COMPANION_PAIR = '--companion-url and --companion-sha256 go together (--companion-size with them).'
COMPANION_NEEDS = ('--companion-url adds a second zip to a runner build: it needs --name and a zip (a .zip file or '
                   '--unzip-to).')
COMPANION_SAME = 'The companion zip has the runner zip\'s file name ({name}): two different files needed.'
NAME_KIND = ('--name {artefact}: {name} is neither a model file ({suffixes}) nor a zip (.zip, or --unzip-to): not '
             'fetched.')
BAD_FILE_NAME = 'The URL names no usable file ({name!r}): letters, digits, . _ + -, not a Windows device name.'
BAD_FOLDER = '--unzip-to {folder!r}: a folder under <localRoot>, plain names only, none of {reserved}.'
TO_NOT_MODELS = '--to places model files only: runner zips (--unzip-to) stay under <localRoot>.'
TO_NOT_ABSOLUTE = '--to {to!r}: a drive (D:) or a full folder path.'
BUSY = 'Machine busy: {reasons}. Not fetched: run again when it is free.'
NO_SIZE = 'The server does not say how big {name} is: Sinter cannot check the disk, so it does not fetch it.'
NO_ROOM = ('{folder} has {free:.2f} GB free; {name} needs {need:.2f} GB and diskFloorGb {floor} GB stays free. '
           'Free some room or choose another place (--to).')
TAKER = '{name}: {size:.2f} GB ({size_bytes:,} bytes) to {folder}.'
NEEDS_YES = '{shown} No terminal to ask: run it again with --yes.'
NOT_FETCHED = 'Not fetched.'
OTHER_FILE = '{path} is there already and is another file (its sha256 differs): move it away, then run again.'
STOPPED = ('The download of {name} stopped at {done:,} of {size:,} bytes ({detail}): run the same pi local fetch '
           'again to resume.')
TOO_LONG = 'The server sent more than the {size:,} bytes it announced for {name}: nothing kept.'
MISMATCH = 'The sha256 of {name} is {found}, not {wanted}: the file was deleted.'
FETCH_BUSY = 'Another pi local fetch fetches this file ({holder}): run again when it ends. Its lock: {path}.'
ARTEFACT_BUSY = ('Another pi local fetch installs artefact {artefact} ({holder}): run again when it ends. Its lock: '
                 '{path}.')
ZIP_UNSAFE = ('The zip {name} holds {member!r}, a path outside {folder} or one Windows cannot write (.., a full path, '
              'a drive, :, a device name): nothing unzipped, the zip deleted.')
ZIP_NAME_CLASH = ('The zips {names} both hold a file named {member!r}: one runner build cannot take both (R4a). '
                  'Nothing unzipped, the zips deleted.')
ZIP_BAD = 'The zip {name} cannot be unzipped ({detail}): nothing unzipped, the zip deleted.'
ZIP_STOPPED = 'Unzipping {name} stopped ({detail}): nothing unzipped.'  # + ZIP_KEPT: a local cause, the zip whole
REDIRECT_NOT_HTTPS = 'redirected to a URL that is not https'
REDIRECTED = 'The server of {name} redirected to a URL that is not https: not fetched (https only).'
SIZE_FAILED = 'The size of {name} could not be read ({detail}): not fetched; run again later.'
NO_DISK = 'The free space of {folder} cannot be read ({detail}): is that drive there? Not fetched.'
UNZIP_EXISTS = '{folder} holds files already: each runner build unzips into its own new folder (--unzip-to).'
TO_MODELS_ONLY = '--to places model files only ({suffixes}): {name} is not one.'
ZIP_KEPT = ' The zip stays in {path}: the same pi local fetch unzips it once there is room.'


def _free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if urlsplit(newurl).scheme != 'https':
            raise urllib.error.URLError(REDIRECT_NOT_HTTPS)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _number(text: object) -> int | None:
    return int(text) if isinstance(text, str) and re.fullmatch('[0-9]+', text) else None  # ASCII digits only (M8)


def _url_size(url: str) -> int | None:
    """Content-Length of a HEAD; HEAD refused (HTTPError) or without a plain length: one GET of byte 0, the total
    from Content-Range (Range ignored: its Content-Length). Any other failure, a refused redirect too, raises."""
    opener = urllib.request.build_opener(_HttpsOnly)
    try:
        with opener.open(urllib.request.Request(url, method='HEAD', headers={'User-Agent': USER_AGENT}),
                         timeout=READ_SECONDS) as response:
            size = _number(response.headers.get('Content-Length'))
    except urllib.error.HTTPError:
        size = None
    if size is not None:
        return size
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Range': 'bytes=0-0'})
    with opener.open(request, timeout=READ_SECONDS) as response:
        if response.status != 206:
            return _number(response.headers.get('Content-Length'))
        found = re.fullmatch('bytes [0-9]+-[0-9]+/([0-9]+)', response.headers.get('Content-Range') or '')
        return int(found.group(1)) if found else None


def _url_open(url: str, offset: int) -> tuple[int, int, Iterable[bytes]]:
    """(status, the byte the body starts at, its chunks): 206 from `offset` when the server honours Range, else 200
    from 0."""
    headers = {'User-Agent': USER_AGENT, **({'Range': f'bytes={offset}-'} if offset else {})}
    response = urllib.request.build_opener(_HttpsOnly).open(urllib.request.Request(url, headers=headers),
                                                            timeout=READ_SECONDS)
    found = re.match('bytes ([0-9]+)-', response.headers.get('Content-Range') or '')
    start = int(found.group(1)) if response.status == 206 and found else 0

    def chunks() -> Iterator[bytes]:
        with response:
            while block := response.read(CHUNK_BYTES):
                yield block

    return response.status, start, chunks()


URL_SIZE = _url_size
URL_OPEN = _url_open
FREE_BYTES = _free_bytes
IS_TERMINAL = sys.stdin.isatty if sys.stdin is not None else (lambda: False)
ASK = input


def disk_floor_gb() -> float:
    """diskFloorGb from pi/local-limits.json through the shared reader (sessions_pi_local_fit.local_limit); Refusal
    when missing or not usable."""
    return float(local_limit('diskFloorGb'))


def drive_root(letter: str) -> Path:
    """A drive's root folder (D -> D:\\)."""
    return Path(letter + ':' + os.sep)


DRIVE_ROOT = drive_root  # seam (j299 M9): tests point every drive at a temp folder


def to_folder(to: str, platform: str = sys.platform) -> Path:
    """--to: a drive (D:, Windows only, M7) -> <drive>/sinter-models (never the drive's root); else a full folder
    path, used as is."""
    if platform == 'win32' and DRIVE.fullmatch(to):
        return DRIVE_ROOT(to[0]) / 'sinter-models'
    if not os.path.isabs(to):
        raise Refusal(TO_NOT_ABSOLUTE.format(to=to))
    return Path(to)


def _file_name(url: str) -> str:
    shown = _without_userinfo(url)
    parts = urlsplit(url) if not _has_control(url) else None
    if parts is None or parts.scheme != 'https' or not parts.hostname or '@' in parts.netloc:
        raise Refusal(NOT_HTTPS.format(url=repr(shown) if parts is None else shown))
    name = unquote(PurePosixPath(parts.path).name)
    if not FILE_NAME.fullmatch(name) or device_name(name):
        raise Refusal(BAD_FILE_NAME.format(name=name))
    return name


def _unzip_folder(folder: str) -> Path:
    parts = folder.replace('\\', '/').split('/')
    if not folder or any(not FILE_NAME.fullmatch(part) or device_name(part) for part in parts) \
            or parts[0].rstrip('. ').casefold() in SINTER_FOLDERS:
        raise Refusal(BAD_FOLDER.format(folder=folder, reserved=', '.join(SINTER_FOLDERS)))
    return Path(*parts)


@dataclass(frozen=True)
class Source:
    """One file a fetch takes: its URL, file name (from the URL), pinned sha256, and the proposal's size (--size)."""
    url: str
    name: str
    sha256: str
    size: int | None


@dataclass(frozen=True)
class Request:
    """The fetch's flags, every one checked before a path is built or a seam called (M8)."""
    artefact: str | None
    source: Source
    companion: Source | None  # R4a: a runner build's second zip (cudart)
    unzip_to: str | None
    to: str | None
    model: bool  # a model file (MODEL_SUFFIXES), not unzipped: memory-checked before the yes
    context: int
    memory_gb: float | None
    yes: bool

    @property
    def sources(self) -> tuple[Source, ...]:
        return (self.source,) if self.companion is None else (self.source, self.companion)


@dataclass(frozen=True)
class Target:
    folder: Path  # where the fetched files land: a model's folder, or <localRoot>/downloads for zips
    unzip_to: Path | None


def _digest(flag: str, text: str) -> str:
    wanted = text.lower()
    if not re.fullmatch(r'[0-9a-f]{64}', wanted):
        raise Refusal(BAD_DIGEST.format(flag=flag))
    return wanted


def _whole(flag: str, text: str | None, shape: re.Pattern[str], what: str, least: int) -> int | None:
    if text is None:
        return None
    if not shape.fullmatch(text) or int(text) < least:
        raise Refusal(BAD_NUMBER.format(flag=flag, value=text, what=what))
    return int(text)


def _memory_gb(text: str | None) -> float | None:
    if text is None:
        return None
    if not GIB_TEXT.fullmatch(text) or float(text) <= 0:
        raise Refusal(BAD_NUMBER.format(flag='--memory-gb', value=text, what='a number of GiB above 0, such as 16'))
    return float(text)


def _request(args: argparse.Namespace) -> Request:
    """The flags checked: the artefact name first (M8), then each file's URL and digest, the pair and memory rules."""
    artefact: str | None = args.name
    if artefact is not None and (refusal := artefact_name_refusal(artefact)) is not None:
        raise Refusal(refusal)
    sizes = 'a whole number of bytes (up to 15 digits)'
    source = Source(args.url, _file_name(args.url), _digest('--sha256', args.sha256),
                    _whole('--size', args.size, BYTES_TEXT, sizes, 0))
    companion = None
    if args.companion_url is not None or args.companion_sha256 is not None or args.companion_size is not None:
        if args.companion_url is None or args.companion_sha256 is None:
            raise Refusal(COMPANION_PAIR)
        companion = Source(args.companion_url, _file_name(args.companion_url),
                           _digest('--companion-sha256', args.companion_sha256),
                           _whole('--companion-size', args.companion_size, BYTES_TEXT, sizes, 0))
    lower = source.name.lower()
    is_zip = args.unzip_to is not None or (artefact is not None and lower.endswith('.zip'))
    model = not is_zip and lower.endswith(MODEL_SUFFIXES)
    suffixes = ', '.join(MODEL_SUFFIXES)
    if artefact is not None and not is_zip and not model:
        raise Refusal(NAME_KIND.format(artefact=artefact, name=source.name, suffixes=suffixes))
    if companion is not None:
        if artefact is None or not is_zip:
            raise Refusal(COMPANION_NEEDS)
        if companion.name.casefold() == source.name.casefold():
            raise Refusal(COMPANION_SAME.format(name=companion.name))
    if not model and (args.context is not None or args.memory_gb is not None):
        raise Refusal(MEMORY_MODELS_ONLY.format(suffixes=suffixes, name=source.name))
    context = _whole('--context', args.context, CONTEXT_TEXT, 'a number of tokens above 0', 1)
    return Request(artefact, source, companion, args.unzip_to, args.to, model,
                   estimate.STANDARD_CONTEXT if context is None else context, _memory_gb(args.memory_gb), args.yes)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        while block := handle.read(CHUNK_BYTES):
            digest.update(block)
    return digest.hexdigest()


def _existing(path: Path) -> Path:
    while not path.exists() and path.parent != path:
        path = path.parent
    return path


def _check_room(folder: Path, name: str, need: int, floor: float) -> None:
    try:
        free = FREE_BYTES(_existing(folder))
    except OSError as error:
        raise Refusal(NO_DISK.format(folder=folder, detail=_line(error))) from None
    if free < need + math.ceil(floor * GB):
        raise Refusal(NO_ROOM.format(folder=folder, free=free / GB, name=name, need=need / GB, floor=floor))


def _line(error: BaseException) -> str:
    return ' '.join(str(error).split())[:200] or type(error).__name__


def _network_refusal(name: str, error: BaseException, text: str, **fields: object) -> Refusal:
    """I3: a network failure as one line; a refused redirect its own."""
    if isinstance(error, urllib.error.URLError) and getattr(error, 'reason', None) == REDIRECT_NOT_HTTPS:
        return Refusal(REDIRECTED.format(name=name))
    return Refusal(text.format(name=name, detail=_line(error), **fields))


class _TooLong(Exception):
    """The body ran past its announced size (ledger T5-N2: never a stray ValueError of the read)."""


def _download(url: str, name: str, part: Path, size: int) -> None:
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        have = 0
    if have == size:
        return
    try:
        status, start, chunks = URL_OPEN(url, have)
    except NETWORK as error:
        raise _network_refusal(name, error, STOPPED, done=have, size=size) from None
    if status not in (200, 206) or start not in (0, have):
        raise Refusal(STOPPED.format(name=name, done=have, size=size, detail=f'HTTP {status}'))
    done = start
    try:
        with open(part, 'r+b' if start else 'wb') as handle:
            handle.seek(start)
            handle.truncate()
            for block in chunks:
                done += len(block)
                if done > size:
                    raise _TooLong(name)
                handle.write(block)
    except _TooLong:
        part.unlink(missing_ok=True)
        raise Refusal(TOO_LONG.format(size=size, name=name)) from None
    except NETWORK as error:  # the .part stays: the same fetch resumes it
        raise _network_refusal(name, error, STOPPED, done=done, size=size) from None
    if done != size:
        raise Refusal(STOPPED.format(name=name, done=done, size=size, detail='the connection ended early'))


def _member_path(folder: Path, member: str) -> Path | None:
    """Where a zip member goes under `folder`; None for a path outside it or one Windows cannot write."""
    parts = member.replace('\\', '/').split('/')
    if member.startswith(('/', '\\')) or ':' in member or any(part == '..' or device_name(part) for part in parts):
        return None
    target = folder.joinpath(*[part for part in parts if part not in ('', '.')])
    base, full = os.path.normcase(os.path.abspath(folder)), os.path.normcase(os.path.abspath(target))
    return target if full.startswith(base + os.sep) else None


def _name_clash(listed: Sequence[Sequence[zipfile.ZipInfo]]) -> str | None:
    """A name two zips both claim, else None (R4a ZIP_NAME_CLASH): a file name (member basename, case-folded) in
    both, or a file of one where the other has a folder (T6-4: else the unzip stops on the collision every run)."""
    seen: dict[str, int] = {}
    files: list[set[str]] = []
    folders: list[set[str]] = []
    for index, members in enumerate(listed):
        files.append(set())
        folders.append(set())
        for member in members:
            parts = [part.casefold() for part in member.filename.replace('\\', '/').split('/') if part not in ('', '.')]
            if not parts:
                continue
            leading = parts if member.is_dir() else parts[:-1]
            folders[index].update('/'.join(leading[:count]) for count in range(1, len(leading) + 1))
            if member.is_dir():
                continue
            files[index].add('/'.join(parts))
            if seen.setdefault(parts[-1], index) != index:
                return parts[-1]
    for index, names in enumerate(files):
        for other, places in enumerate(folders):
            clash = sorted(names & places) if other != index else []
            if clash:
                return clash[0]
    return None


def _unzip(archives: Sequence[tuple[Path, str]], folder: Path, floor: float,
           staged: Callable[[Path], None] | None = None) -> int:
    """Every zip into one `.<folder>.partial` beside `folder` (FILE_NAME starts alphanumeric: only Sinter names it),
    rebuilt each call, renamed to `folder` once whole (M4): a stopped unzip leaves no half runner. `staged(partial)`
    runs once every file is there, before the rename (fetch --name records them). The zips go once unzipped; one
    unsafe or unreadable goes alone; a name in two zips: both go. No room, an OSError (disk full: a local cause, ledger
    T5-N1) or a refusal of `staged` keeps them for the next call."""
    partial, names = folder.with_name(f'.{folder.name}.partial'), ' + '.join(name for _, name in archives)
    doomed: list[Path] = []
    current, count = archives[0], 0
    try:
        with contextlib.ExitStack() as held:
            plans = []
            for current in archives:
                opened = held.enter_context(zipfile.ZipFile(current[0]))
                targets = [(member, _member_path(partial, member.filename)) for member in opened.infolist()]
                unsafe = next((member.filename for member, target in targets if target is None), None)
                if unsafe is not None:
                    doomed = [current[0]]
                    raise Refusal(ZIP_UNSAFE.format(name=current[1], member=unsafe, folder=folder))
                plans.append((opened, targets))
            clash = _name_clash([[member for member, _ in targets] for _, targets in plans])
            if clash is not None:
                doomed = [archive for archive, _ in archives]
                raise Refusal(ZIP_NAME_CLASH.format(names=names, member=clash))
            try:
                _check_room(folder, names, sum(member.file_size for _, targets in plans for member, _ in targets),
                            floor)
            except Refusal as no_room:
                raise Refusal(str(no_room) + ZIP_KEPT.format(path=', '.join(str(path) for path, _ in archives))) \
                    from None
            shutil.rmtree(partial, ignore_errors=True)  # a stopped unzip's leftover
            for current, (opened, targets) in zip(archives, plans):
                for member, target in targets:
                    assert target is not None
                    if member.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with opened.open(member) as source, open(target, 'wb') as sink:
                        shutil.copyfileobj(source, sink, CHUNK_BYTES)
                    count += 1
        partial.mkdir(exist_ok=True)  # a zip of no files: still its folder
        if staged is not None:
            staged(partial)
        with contextlib.suppress(FileNotFoundError):
            folder.rmdir()  # empty (run_fetch refused one with files)
        os.replace(partial, folder)
        doomed = [archive for archive, _ in archives]
    except OSError as error:
        kept = ', '.join(str(path) for path, _ in archives)
        raise Refusal(ZIP_STOPPED.format(name=names, detail=_line(error)) + ZIP_KEPT.format(path=kept)) from None
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError, EOFError, zlib.error) as error:
        doomed = [current[0]]
        raise Refusal(ZIP_BAD.format(name=current[1], detail=_line(error))) from None
    finally:
        shutil.rmtree(partial, ignore_errors=True)
        for archive in doomed:
            archive.unlink(missing_ok=True)
    return count


def run_fetch(env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`pi local fetch --url URL --sha256 HEX [--name A] [--unzip-to SUBDIR] [--to DRIVE_OR_DIR] [--size N]
    [--companion-url U --companion-sha256 H [--companion-size N]] [--context N] [--memory-gb N] [--yes]`.
    Terminal-only: run_local checks the caller first (d332)."""
    request = _request(args)
    root = local_root(env)
    target = named.target(root, request) if request.artefact is not None else _target(root, request)
    floor = disk_floor_gb()
    reasons = sessions_busy.busy_reasons(env)
    if reasons:
        print(BUSY.format(reasons='; '.join(reasons)))
        return sessions_busy.MACHINE_BUSY
    with contextlib.ExitStack() as held:
        try:
            if request.artefact is not None:  # T6-2: one fetch per artefact, pending to installed (name checked)
                text = ARTEFACT_BUSY.replace('{artefact}', request.artefact)
                held.enter_context(pi_file_lock(root / 'downloads' / 'artefacts' / f'{request.artefact}.lock', now,
                                                text, 0.0))
            for source in request.sources:  # one fetch per target file (lock by file name), both zips of a pair
                held.enter_context(pi_file_lock(root / 'downloads' / f'{source.name}.lock', now, FETCH_BUSY, 0.0))
        except Refusal as busy:  # M3: a wait, as every wait
            print(busy)
            return sessions_busy.MACHINE_BUSY
        if request.artefact is not None:
            return named.fetch_named(env, request, target, floor)
        return _fetch_locked(request, target, floor)


def _target(root: Path, request: Request) -> Target:
    """Without --name (j272): --unzip-to under <localRoot>, the zip through downloads; else models or --to."""
    if request.unzip_to is not None:
        if request.to is not None:
            raise Refusal(TO_NOT_MODELS)
        return Target(root / 'downloads', root / _unzip_folder(request.unzip_to))
    name = request.source.name
    if request.to is not None and not name.lower().endswith(MODEL_SUFFIXES):
        raise Refusal(TO_MODELS_ONLY.format(suffixes=', '.join(MODEL_SUFFIXES), name=name))
    return Target(to_folder(request.to) if request.to is not None else root / 'models', None)


def remote_size(source: Source) -> int:
    """The size the server announces; refused when it says none or differs from the proposal's (--size)."""
    try:
        size = URL_SIZE(source.url)
    except NETWORK as error:
        raise _network_refusal(source.name, error, SIZE_FAILED) from None
    if size is None:
        raise Refusal(NO_SIZE.format(name=source.name))
    if source.size is not None and size != source.size:
        raise Refusal(SIZE_CHANGED.format(name=source.name, found=size, given=source.size))
    return size


def part_size(part: Path, size: int) -> int:
    return min(part.stat().st_size if part.exists() else 0, size)


def memory_check(request: Request, name: str, size: int) -> str:
    """R7, R27: a model file's estimated need against this machine's memory (or --memory-gb where nothing measures
    it), before the yes; refused with the numbers. Returns the memory's summary line, shown with the size (one line:
    a failure after it stays one line, I3)."""
    memory = estimate.machine_memory()
    if request.memory_gb is not None:
        memory = estimate.memory_given(memory, request.memory_gb)
    refusal = estimate.pre_download_refusal(name, size, request.context, memory)
    if refusal is not None:
        raise Refusal(refusal)
    return f' {estimate.summary_line(memory)}.'


def confirmed(yes: bool, shown: str) -> bool:
    """The owner's yes: --yes, else asked in the terminal (none: refused, naming --yes)."""
    if yes:
        return True
    if not IS_TERMINAL():
        raise Refusal(NEEDS_YES.format(shown=shown))
    if ASK(shown + ' Fetch it? [y/N] ').strip().lower() in ('y', 'yes'):
        return True
    print(NOT_FETCHED)
    return False


def fetch_checked(source: Source, folder: Path, size: int) -> Path:
    """Download (resumed from `<name>.part`), sha256 checked whole (a mismatch deletes), renamed into place."""
    final, part = folder / source.name, folder / f'{source.name}.part'
    folder.mkdir(parents=True, exist_ok=True)
    _download(source.url, source.name, part, size)
    found = _sha256(part)
    if found != source.sha256:
        part.unlink(missing_ok=True)
        raise Refusal(MISMATCH.format(name=source.name, found=found, wanted=source.sha256))
    os.replace(part, final)
    return final


def _fetch_locked(request: Request, target: Target, floor: float) -> int:
    source, folder, unzip_to = request.source, target.folder, target.unzip_to
    name, final = source.name, folder / source.name
    if unzip_to is not None and unzip_to.exists() and (not unzip_to.is_dir() or any(unzip_to.iterdir())):
        raise Refusal(UNZIP_EXISTS.format(folder=unzip_to))  # M6
    if final.exists():
        if _sha256(final) != source.sha256:
            raise Refusal(OTHER_FILE.format(path=final))
        if unzip_to is not None:  # a zip kept when there was no room to unzip it
            count = _unzip([(final, name)], unzip_to, floor)
            print(f'Unzipped {name} (here already, sha256 checked): {count} files into {unzip_to}')
            return 0
        print(f'{name} is here already, sha256 checked: {final}')
        return 0
    size = remote_size(source)
    _check_room(folder, name, size - part_size(folder / f'{name}.part', size), floor)
    memory = memory_check(request, name, size) if request.model else ''
    shown = TAKER.format(name=name, size=size / GB, size_bytes=size, folder=unzip_to or folder) + memory
    if not confirmed(request.yes, shown):
        return 1
    fetch_checked(source, folder, size)
    if unzip_to is None:
        print(f'Fetched {shown} sha256 checked: {final}')
        return 0
    count = _unzip([(final, name)], unzip_to, floor)
    print(f'Fetched {name}, sha256 checked, and unzipped {count} files into {unzip_to}')
    return 0

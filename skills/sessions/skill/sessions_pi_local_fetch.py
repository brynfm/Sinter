"""pi local fetch (j272 Task 5, rulings T5-a, T5-b; onboarding spec D4): one file per call, in this command (no
background process). Hard limits: busy first (exit 75), https only (redirects too), size shown and a yes (terminal, or
--yes), free disk on the target >= what is left to fetch + diskFloorGb (pi/local-limits.json only), a partial download
resumed by HTTP Range and hashed whole, sha256 checked (a mismatch deletes), zip-slip refused. --to places model files
only; --unzip-to unzips under <localRoot>. Seams: URL_SIZE, URL_OPEN, FREE_BYTES, IS_TERMINAL, ASK.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import json
import math
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

import sessions_busy
from sessions_base import Refusal
from sessions_pi_local import _has_control, _without_userinfo, device_name, local_root
from sessions_pi_state import pi_file_lock

LIMITS_FILE = Path(__file__).resolve().parent / 'pi' / 'local-limits.json'
GB = 1 << 30
CHUNK_BYTES = 1 << 20
READ_SECONDS = 60  # one socket read; a stalled download fails and resumes on the next call
USER_AGENT = 'sinter-pi-local-fetch'
FILE_NAME = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9._+-]*[A-Za-z0-9_+-])?')  # no trailing dot: Windows drops it (M5)
MODEL_SUFFIXES = ('.gguf', '.safetensors', '.bin')  # --to places these only (M6): never a program
NETWORK = (OSError, http.client.HTTPException, ValueError)  # URLError, HTTPError, timeouts, TLS: all OSError
SINTER_FOLDERS = ('keys', 'logs', 'servers', 'downloads', 'models')  # --unzip-to never writes into these
DRIVE = re.compile(r'[A-Za-z]:[\\/]?')

NOT_HTTPS = '{url} is not an https URL of a file: pi local fetch fetches over https only.'
BAD_DIGEST = '--sha256 takes the 64 hex digits of the file sha256.'
BAD_FILE_NAME = 'The URL names no usable file ({name!r}): letters, digits, . _ + -, not a Windows device name.'
BAD_FOLDER = '--unzip-to {folder!r}: a folder under <localRoot>, plain names only, none of {reserved}.'
TO_NOT_MODELS = '--to places model files only: runner zips (--unzip-to) stay under <localRoot>.'
TO_NOT_ABSOLUTE = '--to {to!r}: a drive (D:) or a full folder path.'
LIMITS_UNUSABLE = ('{path} gives no usable diskFloorGb ({detail}): schema 1, a number of GB, 0 or more. pi local '
                   'fetch checks the disk with it.')
BUSY = 'Machine busy: {reasons}. Not fetched: run again when it is free.'
NO_SIZE = 'The server does not say how big {name} is: Sinter cannot check the disk, so it does not fetch it.'
NO_ROOM = ('{folder} has {free:.2f} GB free; {name} needs {need:.2f} GB and diskFloorGb {floor} GB stays free. '
           'Free some room or choose another place (--to).')
TAKER = '{name}: {size:.2f} GB ({size_bytes:,} bytes) to {folder}.'
NEEDS_YES = TAKER + ' No terminal to ask: run it again with --yes.'
NOT_FETCHED = 'Not fetched.'
OTHER_FILE = '{path} is there already and is another file (its sha256 differs): move it away, then run again.'
STOPPED = ('The download of {name} stopped at {done:,} of {size:,} bytes ({detail}): run the same pi local fetch '
           'again to resume.')
TOO_LONG = 'The server sent more than the {size:,} bytes it announced for {name}: nothing kept.'
MISMATCH = 'The sha256 of {name} is {found}, not {wanted}: the file was deleted.'
FETCH_BUSY = 'Another pi local fetch fetches this file ({holder}): run again when it ends. Its lock: {path}.'
ZIP_UNSAFE = ('The zip {name} holds {member!r}, a path outside {folder} or one Windows cannot write (.., a full path, '
              'a drive, :, a device name): nothing unzipped, the zip deleted.')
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
    """diskFloorGb from pi/local-limits.json, the one place it lives; Refusal when missing or not usable."""
    try:
        data = json.loads(LIMITS_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise Refusal(LIMITS_UNUSABLE.format(path=LIMITS_FILE, detail=error)) from None
    value = data.get('diskFloorGb') if isinstance(data, dict) and data.get('schema') == 1 else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise Refusal(LIMITS_UNUSABLE.format(path=LIMITS_FILE, detail=f'diskFloorGb {value!r}'))
    return float(value)


def to_folder(to: str, platform: str = sys.platform) -> Path:
    """--to: a drive (D:, Windows only, M7) -> <drive>/sinter-models (never the drive's root); else a full folder
    path, used as is."""
    if platform == 'win32' and DRIVE.fullmatch(to):
        return Path(to[:2] + os.sep) / 'sinter-models'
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


def _unzip(archive: Path, name: str, folder: Path, floor: float) -> int:
    """Into `.<folder>.partial` beside it (FILE_NAME starts alphanumeric: only Sinter names it), renamed to `folder`
    once whole (M4): a stopped unzip leaves no half runner. The zip goes once unzipped or when unsafe or unreadable;
    no room, or an OSError (disk full: a local cause, ledger T5-N1), keeps it for the next call."""
    partial, keep = folder.with_name(f'.{folder.name}.partial'), False
    try:
        with zipfile.ZipFile(archive) as opened:
            members = opened.infolist()
            targets = [(member, _member_path(partial, member.filename)) for member in members]
            unsafe = next((member.filename for member, target in targets if target is None), None)
            if unsafe is not None:
                raise Refusal(ZIP_UNSAFE.format(name=name, member=unsafe, folder=folder))
            try:
                _check_room(folder, name, sum(member.file_size for member in members), floor)
            except Refusal as no_room:
                keep = True
                raise Refusal(str(no_room) + ZIP_KEPT.format(path=archive)) from None
            shutil.rmtree(partial, ignore_errors=True)  # a stopped unzip's leftover
            for member, target in targets:
                assert target is not None
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with opened.open(member) as source, open(target, 'wb') as sink:
                    shutil.copyfileobj(source, sink, CHUNK_BYTES)
        partial.mkdir(exist_ok=True)  # a zip of no files: still its folder
        with contextlib.suppress(FileNotFoundError):
            folder.rmdir()  # empty (run_fetch refused one with files)
        os.replace(partial, folder)
    except OSError as error:
        keep = True
        raise Refusal(ZIP_STOPPED.format(name=name, detail=_line(error)) + ZIP_KEPT.format(path=archive)) from None
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError, EOFError, zlib.error) as error:
        raise Refusal(ZIP_BAD.format(name=name, detail=_line(error))) from None
    finally:
        shutil.rmtree(partial, ignore_errors=True)
        if not keep:
            archive.unlink(missing_ok=True)
    return sum(1 for member in members if not member.is_dir())


def run_fetch(env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`pi local fetch --url URL --sha256 HEX [--unzip-to SUBDIR] [--to DRIVE_OR_DIR] [--yes]`."""
    name, wanted = _file_name(args.url), args.sha256.lower()
    if not re.fullmatch(r'[0-9a-f]{64}', wanted):
        raise Refusal(BAD_DIGEST)
    root = local_root(env)
    if args.unzip_to is not None:
        if args.to is not None:
            raise Refusal(TO_NOT_MODELS)
        unzip_to: Path | None = root / _unzip_folder(args.unzip_to)
        folder = root / 'downloads'
    else:
        unzip_to, folder = None, to_folder(args.to) if args.to is not None else root / 'models'
        if args.to is not None and not name.lower().endswith(MODEL_SUFFIXES):
            raise Refusal(TO_MODELS_ONLY.format(suffixes=', '.join(MODEL_SUFFIXES), name=name))
    floor = disk_floor_gb()
    reasons = sessions_busy.busy_reasons(env)
    if reasons:
        print(BUSY.format(reasons='; '.join(reasons)))
        return sessions_busy.MACHINE_BUSY
    final, part = folder / name, folder / f'{name}.part'
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(pi_file_lock(root / 'downloads' / f'{name}.lock', now, FETCH_BUSY, 0.0))
        except Refusal as busy:  # M3: a wait, as every wait
            print(busy)
            return sessions_busy.MACHINE_BUSY
        return _fetch_locked(args, name, wanted, folder, final, part, unzip_to, floor)


def _fetch_locked(args: argparse.Namespace, name: str, wanted: str, folder: Path, final: Path, part: Path,
                  unzip_to: Path | None, floor: float) -> int:
    if unzip_to is not None and unzip_to.exists() and (not unzip_to.is_dir() or any(unzip_to.iterdir())):
        raise Refusal(UNZIP_EXISTS.format(folder=unzip_to))  # M6
    if final.exists():
        if _sha256(final) != wanted:
            raise Refusal(OTHER_FILE.format(path=final))
        if unzip_to is not None:  # a zip kept when there was no room to unzip it
            count = _unzip(final, name, unzip_to, floor)
            print(f'Unzipped {name} (here already, sha256 checked): {count} files into {unzip_to}')
            return 0
        print(f'{name} is here already, sha256 checked: {final}')
        return 0
    try:
        size = URL_SIZE(args.url)
    except NETWORK as error:
        raise _network_refusal(name, error, SIZE_FAILED) from None
    if size is None:
        raise Refusal(NO_SIZE.format(name=name))
    have = part.stat().st_size if part.exists() else 0
    _check_room(folder, name, size - min(have, size), floor)
    shown = TAKER.format(name=name, size=size / GB, size_bytes=size, folder=unzip_to or folder)
    if not args.yes:
        if not IS_TERMINAL():
            raise Refusal(NEEDS_YES.format(name=name, size=size / GB, size_bytes=size, folder=unzip_to or folder))
        if ASK(shown + ' Fetch it? [y/N] ').strip().lower() not in ('y', 'yes'):
            print(NOT_FETCHED)
            return 1
    folder.mkdir(parents=True, exist_ok=True)
    _download(args.url, name, part, size)
    found = _sha256(part)
    if found != wanted:
        part.unlink(missing_ok=True)
        raise Refusal(MISMATCH.format(name=name, found=found, wanted=wanted))
    os.replace(part, final)
    if unzip_to is None:
        print(f'Fetched {shown} sha256 checked: {final}')
        return 0
    count = _unzip(final, name, unzip_to, floor)
    print(f'Fetched {name}, sha256 checked, and unzipped {count} files into {unzip_to}')
    return 0

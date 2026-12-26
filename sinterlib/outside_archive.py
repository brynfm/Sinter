"""One download and what is in it, read in memory: nothing is unpacked to disk, no size an archive claims is believed.

What is judged here must be what an install unpacks: a tar two programs could read differently is refused, a zip is
read as Python's zipfile does, which pip and Sinter's own install steps unpack with. Another program may read an odd
zip otherwise.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import io
import posixpath
import re
import stat
import threading
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from queue import Empty, SimpleQueue
from typing import Callable, Iterable
from urllib.parse import SplitResult, urlsplit

from sinterlib import outside_tar
from sinterlib.config import Refusal
from sinterlib.outside_names import SHOWN_NAME, _on_disk, refuse_unsafe, shown
from sinterlib.outside_scan import Tree

MAX_DOWNLOAD = 300_000_000  # bytes
MAX_UNPACKED = 600_000_000
MAX_FILES = 60_000
REQUEST_SECONDS = 60  # without a byte
DOWNLOAD_SECONDS = 600  # the whole answer, headers too: a slow drip ends as well
CHUNK = 1 << 16
USER_AGENT = 'package-check'
CENTRAL_ENTRY, LOCAL_ENTRY = b'PK\x01\x02', b'PK\x03\x04'
ENCRYPTED, UTF8_NAME = 0x1, 0x800
EXECUTABLE = 0o111
HARD_LINK = b'1'
TWICE = 'two entries of one name in the archive'
SHA512 = re.compile(r'sha512-([A-Za-z0-9+/]{86}==)')
SHA256 = re.compile(r'(?:sha256:)?([0-9a-fA-F]{64})')


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme.lower() != 'https':
            raise Refusal(f'could not reach {urlsplit(req.full_url).hostname}: sent on to an address without https')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def https_get(url: str) -> bytes:
    """The body, at most MAX_DOWNLOAD bytes; Refusal names the host, never what it answered."""
    address = urlsplit(url)
    if address.scheme != 'https' or not address.hostname or address.username is not None:
        raise Refusal('not an https address')
    answers: SimpleQueue = SimpleQueue()

    def download() -> None:
        try:
            answers.put(_body(url, address))
        except Exception as error:  # noqa: BLE001  raised below, in the caller's thread
            answers.put(error)
    # A thread of its own: a server that drips its headers holds `open` for hours, each byte inside the socket's limit.
    threading.Thread(target=download, daemon=True).start()
    try:
        found = answers.get(timeout=DOWNLOAD_SECONDS)
    except Empty:
        raise Refusal(f'a download from {address.hostname} took over {DOWNLOAD_SECONDS} s') from None
    if isinstance(found, Exception):
        raise found
    return found


def _body(url: str, address: SplitResult) -> bytes:
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    body, end = bytearray(), time.monotonic() + DOWNLOAD_SECONDS
    try:
        with urllib.request.build_opener(_HttpsOnly).open(request, timeout=REQUEST_SECONDS) as answer:
            while chunk := answer.read1(CHUNK):
                body += chunk
                if len(body) > MAX_DOWNLOAD:
                    raise Refusal(f'a download from {address.hostname} is over {MAX_DOWNLOAD // 1_000_000} MB')
                if time.monotonic() > end:
                    raise Refusal(f'a download from {address.hostname} took over {DOWNLOAD_SECONDS} s')
    except urllib.error.HTTPError as error:
        raise Refusal(f'could not reach {address.hostname}: HTTP {error.code}') from None
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise Refusal(f'could not reach {address.hostname}: {type(error).__name__}') from None
    return bytes(body)


def sha256_of(data: bytes) -> str:
    return 'sha256:' + hashlib.sha256(data).hexdigest()


def matches(data: bytes, expected: str) -> bool:
    """`expected`: npm's `sha512-<base64>`, `sha256:<hex>` or bare hex."""
    if found := SHA512.fullmatch(expected):
        return hashlib.sha512(data).digest() == base64.b64decode(found.group(1))
    if found := SHA256.fullmatch(expected):
        return hashlib.sha256(data).hexdigest() == found.group(1).lower()
    raise Refusal('no hash to check the download against')


def archive(data: bytes, expected: str, kind: str) -> Tree:
    """The files of a `zip` or `tgz` under the names it gives them; Refusal on a wrong hash, an unsafe name, a limit
    passed, or anything two readers could take differently."""
    if not matches(data, expected):
        raise Refusal('the download does not have the expected hash')
    try:
        return _zip(data) if kind == 'zip' else _tgz(data)
    except (zipfile.BadZipFile, zlib.error, binascii.Error, ValueError, RecursionError,
            OverflowError, NotImplementedError) as error:
        raise Refusal(f'not a readable {kind}: {type(error).__name__}') from None


def _zip(data: bytes) -> Tree:
    if data.count(CENTRAL_ENTRY) > MAX_FILES:  # before zipfile makes an object of each
        raise Refusal(f'over {MAX_FILES} files in one archive')
    with zipfile.ZipFile(io.BytesIO(data)) as opened:
        entries = opened.infolist()
    places: dict[str, Callable[[], bytes]] = {}
    hashes, links, targets, executable, left = {}, {}, {}, set(), MAX_UNPACKED
    # orig_filename: ZipInfo.filename has a backslash already turned and the rest after a NUL dropped.
    names = [entry.orig_filename for entry in entries]
    refuse_unsafe([name for name in names if not name.endswith('/')],
                  [name[:-1] for name in names if name.endswith('/')])
    for entry, name in zip(entries, names):
        if entry.filename != name:  # an extra field gives another one
            raise Refusal('an entry with two names in the archive')
        raw = _raw(data, entry)
        content = _inflated(raw, entry, left)
        left -= len(content)
        kind = stat.S_IFMT(entry.external_attr >> 16)
        if name.endswith('/'):
            if content:
                raise Refusal('a folder with content in the archive')
        elif kind not in (0, stat.S_IFREG):
            links[name], targets[name] = link_hash(kind, content), content.decode('utf-8', 'surrogateescape')
        else:
            hashes[name] = hashlib.sha256(content).hexdigest()
            places[name] = lambda raw=raw, entry=entry: _inflated(raw, entry, entry.file_size)
            if entry.external_attr >> 16 & EXECUTABLE:
                executable.add(name)
    return Tree(hashes, lambda name: places[name](), links, targets, frozenset(executable))


def link_hash(kind: object, target: bytes) -> str:
    """A link's hash: a symbolic and a hard link to one name are two things."""
    return hashlib.sha256(f'{kind}\0'.encode() + target).hexdigest()


def _raw(data: bytes, entry: zipfile.ZipInfo) -> memoryview:
    """The entry's packed bytes, once its own header agrees with the list at the archive's end."""
    start = entry.header_offset
    head = data[start:start + 30]
    if len(head) != 30 or head[:4] != LOCAL_ENTRY:
        raise Refusal('a damaged entry in the archive')
    name_end = start + 30 + int.from_bytes(head[26:28], 'little')
    name = entry.orig_filename.encode('utf-8' if entry.flag_bits & UTF8_NAME else 'cp437')
    body = name_end + int.from_bytes(head[28:30], 'little')
    if data[start + 30:name_end] != name or int.from_bytes(head[8:10], 'little') != entry.compress_type:
        raise Refusal('an entry with two names or kinds in the archive')
    if body + entry.compress_size > len(data):
        raise Refusal('an archive that is cut short')
    return memoryview(data)[body:body + entry.compress_size]


def _inflated(raw: memoryview, entry: zipfile.ZipInfo, left: int) -> bytes:
    """Stops one byte past the size the entry claims, or past what is `left`: neither claim nor bomb is followed."""
    if entry.flag_bits & ENCRYPTED or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise Refusal('an encrypted or oddly packed entry in the archive')
    if entry.file_size > left:
        raise Refusal(f'over {MAX_UNPACKED // 1_000_000} MB unpacked')
    if entry.compress_type == zipfile.ZIP_STORED:
        content, whole = bytes(raw), True
    else:
        packed = zlib.decompressobj(-zlib.MAX_WBITS)
        content = packed.decompress(raw, entry.file_size + 1)
        whole = packed.eof and not packed.unused_data
    if not whole or len(content) != entry.file_size or zlib.crc32(content) != entry.CRC:
        raise Refusal('an entry that is not what the archive says it is')
    return content


def _refuse_shared_places(files: Iterable[str], folders: Iterable[str]) -> None:
    """npm puts each entry without its first folder, whatever that is called: a folder there deletes a file, and a disk
    that ignores case puts the files of two folders in one."""
    held: dict[str, str] = {}
    placed = [name.partition('/')[2] for name in files]
    for path in (*(posixpath.dirname(name) for name in placed), *(name.partition('/')[2] for name in folders)):
        while path:
            if held.setdefault(_on_disk(path), path) != path:
                raise Refusal(f'{outside_tar.UNCLEAR}two folders equal but for case: {shown(path)[:SHOWN_NAME]}')
            path = posixpath.dirname(path)
    if both := next((name for name in placed if _on_disk(name) in held), None):
        raise Refusal(f'{outside_tar.UNCLEAR}a file and a folder in one place: {shown(both)[:SHOWN_NAME]}')


def _tgz(data: bytes) -> Tree:
    packed = zlib.decompressobj(16 + zlib.MAX_WBITS)
    raw = packed.decompress(data, MAX_UNPACKED + 1)
    if len(raw) > MAX_UNPACKED:
        raise Refusal(f'over {MAX_UNPACKED // 1_000_000} MB unpacked')
    if not packed.eof or packed.unused_data:
        raise Refusal('an archive that is cut short or holds a second one')
    files, folders, links, targets, hard, executable = {}, [], {}, {}, set(), set()
    for number, entry in enumerate(outside_tar.entries(raw), 1):
        name = entry.name
        if number > MAX_FILES:
            raise Refusal(f'over {MAX_FILES} files in one archive')
        if name in files and entry.kind == outside_tar.FILE or name in links and entry.kind in outside_tar.LINKS:
            raise Refusal(TWICE)
        if entry.kind == outside_tar.FOLDER:
            folders.append(name)
        elif entry.kind in outside_tar.LINKS:
            links[name] = link_hash(entry.kind, entry.target.encode('utf-8', 'surrogatepass'))
            targets[name] = entry.target
            if entry.kind == HARD_LINK:
                hard.add(name)
        else:
            files[name] = (entry.start, entry.start + entry.size)
            if entry.mode & EXECUTABLE:
                executable.add(name)
    refuse_unsafe([*files, *links], folders)
    _refuse_shared_places([*files, *links], folders)
    for name in hard:  # it names its file from the archive's root, a symbolic one from its own folder
        if targets[name] not in files:
            raise Refusal('a hard link to no file of the archive')
        targets[name] = posixpath.relpath(targets[name], posixpath.dirname(name) or '.')
    view = memoryview(raw)
    hashes = {name: hashlib.sha256(view[start:stop]).hexdigest() for name, (start, stop) in files.items()}
    return Tree(hashes, lambda name: bytes(view[slice(*files[name])]), links, targets, frozenset(executable))

"""A package's tar read header by header. Only what npm's own reader and any other take the same way passes: where two
readers could end up with other names or other bytes, the archive is refused."""
from __future__ import annotations

import re
from typing import Iterator, NamedTuple

from sinterlib.config import Refusal

BLOCK = 512
MAX_EXTENDED = 1 << 20  # npm passes over a longer one
FILE, FILES, FOLDER, LINKS = b'0', (b'0', b'\0'), b'5', (b'1', b'2')
EXTENDED, SHARED, LONG = b'x', b'g', {b'L': 'path', b'K': 'linkpath'}
MAGICS = (b'ustar\x0000', b'ustar  \0')
OCTAL = re.compile(rb' *([0-7]*)[ \0]*')
RECORD = re.compile(rb'([1-9][0-9]{0,6}) ([^=\n\0]+)=([^\n\0]*)\n')
OWN = ('path', 'linkpath', 'size')  # one entry's, never shared; npm writes the size beside a long name
KEYS = re.compile(r'path|linkpath|size|comment|charset|[acm]time|[ug]id|[ug]name|SCHILY\.(dev|ino|nlink|xattr\..+)|'
                  r'(LIBARCHIVE|NODETAR)\..+')
# npm passes over a header with a number it cannot hold, and reads that entry's content as entries.
NUMBERS = ((100, 8), (108, 8), (116, 8), (136, 12), (329, 8), (337, 8))
TIMES = ((476, 12), (488, 12))
UNCLEAR = 'an archive two programs could read differently: '


class Entry(NamedTuple):
    kind: bytes  # FILE, FOLDER or one of LINKS
    name: str
    target: str
    mode: int
    start: int
    size: int


def _refused(why: str) -> Refusal:
    return Refusal(UNCLEAR + why)


def _text(field: bytes) -> str:
    text, _, rest = field.partition(b'\0')
    if rest.strip(b'\0'):
        raise _refused('a name with more behind its end')
    return text.decode('utf-8', 'surrogateescape')


def _octal(field: bytes) -> int:
    found = OCTAL.fullmatch(field)
    if not found:
        raise _refused('a size or mode in an unusual form')
    return int(found.group(1) or b'0', 8)


def _header(head: bytes) -> tuple[bytes, str]:
    """(its kind, its name) once every field reads one way."""
    if head[257:265] not in MAGICS:
        raise _refused('a header of an old or unknown kind')
    summed = re.match(rb' *([0-7]{1,7})[ \0]', head[148:156])
    if not summed or int(summed.group(1), 8) != sum(head[:148]) + sum(head[156:]) + 8 * 32:
        raise _refused('a damaged header')
    is_short = not head[475]  # npm keeps two times behind a prefix of 130 bytes
    for start, length in (*NUMBERS, *(TIMES if is_short else ())):
        field = head[start:start + length]
        if field[0] >= 0x80 and (field[0] != 0x80 or int.from_bytes(field[1:], 'big') >= 1 << 53):
            raise _refused('a number out of range')
    name = _text(head[:100])
    if not name:  # npm decides whether it is a folder before it puts the prefix in front
        raise _refused('an entry without a name')
    if head[257:265] == MAGICS[1]:
        if any(head[345:]):
            raise _refused('a header of an old or unknown kind')
    elif prefix := _text(head[345:475 if is_short else 500]):
        name = f'{prefix}/{name}'
    return head[156:157], name


def _records(body: bytes, is_shared: bool) -> dict[str, str]:
    found: dict[str, str] = {}
    place = 0
    while place < len(body):
        record = RECORD.match(body, place)
        if not record or len(record.group()) != int(record.group(1)):
            raise _refused('an extended header that cannot be read')
        key = record.group(2).decode('utf-8', 'replace')
        if key in found or not KEYS.fullmatch(key) or is_shared and key in OWN:
            raise _refused('an extended header with a key twice, an unknown one or a shared name')
        found[key] = record.group(3).decode('utf-8', 'surrogateescape')
        place = record.end()
    return {key: found[key] for key in OWN if key in found}


def entries(raw: bytes) -> Iterator[Entry]:
    place, given, met = 0, {}, b''  # met: the kinds of extended header since the last entry
    while place < len(raw):
        head = raw[place:place + BLOCK]
        if not any(head):
            break
        if len(head) < BLOCK:
            raise Refusal('a damaged entry in the archive')
        kind, name = _header(head)
        size, start = _octal(head[124:136]), place + BLOCK
        place = start + -(-size // BLOCK) * BLOCK
        if start + size > len(raw):
            raise Refusal('a damaged entry in the archive')
        target = _text(head[157:257])
        if bool(target) != (kind in LINKS):
            raise _refused('a link without a target, or a target without a link')
        if kind in (EXTENDED, SHARED) or kind in LONG:
            if not name or size > MAX_EXTENDED or met and (kind in met or kind not in LONG or EXTENDED in met):
                raise _refused('extended headers in a row, or one too long')
            body = raw[start:start + size]
            if kind in LONG:
                given[LONG[kind]] = _text(body)
            else:
                given.update(_records(body, kind == SHARED))
            met += b'' if kind == SHARED else kind
            continue
        if kind not in (*FILES, FOLDER, *LINKS):
            raise Refusal('a device, pipe or file with holes in the archive')
        if 'linkpath' in given and kind not in LINKS:
            raise _refused('a link without a target, or a target without a link')
        if given.get('size', str(size)) != str(size):
            raise _refused('two sizes for one entry')
        # npm turns an extended header into text piece by piece: a letter cut in two makes it use the short name.
        if not given.get('path', '').isascii() and given['path'] != name:
            raise _refused('a long name with letters outside ASCII')
        name, target = given.get('path', name), given.get('linkpath', target)
        if kind in FILES:
            kind = FOLDER if name.endswith('/') else FILE
        if size and kind != FILE:
            raise _refused('a link or folder with content')
        name = name.removesuffix('/') if kind == FOLDER else name
        yield Entry(kind, name, target, _octal(head[100:108]), start, size)
        given, met = {}, b''
    if met:
        raise _refused('an extended header without an entry')
    if any(raw[place:]):
        raise Refusal('content after the end of the archive')

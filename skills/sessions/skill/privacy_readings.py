"""Readings of one blob's bytes for the privacy scanner (j277; spec D5): every text a name or key could hide in.
Stdlib only; privacy_scan re-exports `readings` and `line_readings` (callers import privacy_scan alone)."""
from __future__ import annotations

import gzip
import io
import re
import zipfile

UNPACK_LIMIT = 256 * 1024 * 1024  # bytes unpacked from one archive; past it -> not fully checked, no unbounded read
ZIP_MAGIC = (b'PK\x03\x04', b'PK\x05\x06')
GZIP_MAGIC = b'\x1f\x8b'
ARCHIVE_MAGIC = (*ZIP_MAGIC, GZIP_MAGIC)
UTF16_BOMS = (b'\xff\xfe', b'\xfe\xff')
PRINTABLE_RUN = re.compile(rb'[\x20-\x7e]{4,}')  # printable ASCII runs of a binary, as `strings` shows them
JSON_ESCAPE = re.compile(r'\\u([0-9a-fA-F]{4})')

Members = list[tuple[str, bytes | None]]  # (member name, bytes; None for a folder)


def readings(data: bytes) -> tuple[list[str], bool]:
    """Every text reading of `data`, and whether all of it was read. UTF-8 (undecodable bytes kept as surrogates);
    with a NUL or a UTF-16 BOM, UTF-16 LE and BE at both byte offsets; JSON `\\uXXXX` unescaped; a binary's printable
    runs, one a line; zip and gzip members one level down (names and contents, Office `docProps/*` included).
    False = a part went unread: corrupt, encrypted, unknown method, past UNPACK_LIMIT, an archive inside one."""
    found = _flat(data)
    complete = True
    if data.startswith(ARCHIVE_MAGIC):
        members, complete = _members(data)
        for name, content in members:
            found.append(name)
            if content is not None:
                found += _flat(content)
    return list(dict.fromkeys(text for text in found if text)), complete


def _flat(data: bytes) -> list[str]:
    text = data.decode('utf-8', 'surrogateescape')
    found = [text]
    if b'\x00' in data or data.startswith(UTF16_BOMS):
        for offset in (0, 1):  # a stray byte before the text shifts every code unit by one
            part = data[offset:len(data) - (len(data) - offset) % 2]
            found += [part.decode('utf-16-le', 'replace'), part.decode('utf-16-be', 'replace')]
    if '\\u' in text:
        found.append(_json_unescaped(text))
    if b'\x00' in data or not _utf8(data):
        found.append('\n'.join(run.decode('ascii') for run in PRINTABLE_RUN.findall(data)))
    return found


def _utf8(data: bytes) -> bool:
    try:
        data.decode('utf-8')
    except UnicodeDecodeError:
        return False
    return True


def _json_unescaped(text: str) -> str:
    """`\\uXXXX` -> its character; a surrogate pair joined; a lone surrogate -> U+FFFD."""
    joined = JSON_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text)
    return joined.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')


def _members(data: bytes) -> tuple[Members, bool]:
    """Archive members one level down, and False when any part went unread (never raises on content)."""
    members: Members = []
    budget = UNPACK_LIMIT
    try:
        if data.startswith(GZIP_MAGIC):
            content = gzip.GzipFile(fileobj=io.BytesIO(data)).read(budget + 1)
            members.append(('', content))
            budget -= len(content)
        else:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    if info.is_dir():
                        members.append((info.filename, None))
                        continue
                    with archive.open(info) as member:
                        content = member.read(budget + 1)
                    members.append((info.filename, content))
                    budget -= len(content)
                    if budget < 0:
                        break
    except Exception:  # any unpacking error (zlib.error, LZMAError, BadZipFile, ...): not fully checked
        return members, False
    nested = any(content is not None and content.startswith(ARCHIVE_MAGIC) for _, content in members)
    return members, budget >= 0 and not nested


def line_readings(line: str) -> list[str]:
    """One line as text, plus, when it holds NUL bytes, its UTF-16 LE and BE readings: git splits a UTF-16 file at
    the `\\n` byte, so a LE line after the first starts with the newline's `\\0`, a BE line ends with the next one's."""
    raw = line.encode('utf-8', 'surrogateescape')
    if b'\x00' not in raw:
        return [line]
    odd = len(raw) % 2 == 1
    little = raw[1:] if odd and raw.startswith(b'\x00') else raw
    big = raw[:-1] if odd and raw.endswith(b'\x00') else raw
    return [line, little.decode('utf-16-le', 'replace'), big.decode('utf-16-be', 'replace')]

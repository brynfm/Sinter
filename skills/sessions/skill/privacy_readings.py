"""Readings of one blob's bytes for the privacy scanner (j277; spec D5): every text a name or key could hide in.
Stdlib only; privacy_scan re-exports `readings` and `line_readings` (callers import privacy_scan alone)."""
from __future__ import annotations

import gzip
import io
import re
import zipfile

UNPACK_LIMIT = 256 * 1024 * 1024  # bytes unpacked from one archive; past it -> not fully checked, no unbounded read
SCAN_LIMIT = 4 * 1024 * 1024  # one blob or member past it: UTF-8 and printable runs only, not fully checked (~12 s per
#                               4 MB of random bytes with every reading, review M7)
ZIP_MAGIC = (b'PK\x03\x04', b'PK\x05\x06')
GZIP_MAGIC = b'\x1f\x8b'
ARCHIVE_MAGIC = (*ZIP_MAGIC, GZIP_MAGIC)
# never unpacked -> not fully checked: xz, 7z, zstd, rar, lz4 frame; bz2 by its whole header (BZIP2_HEADER)
COMPRESSED_MAGIC = (b'\xfd7zXZ\x00', b'7z\xbc\xaf\x27\x1c', b'\x28\xb5\x2f\xfd', b'Rar!', b'\x04\x22\x4d\x18')
# bz2: `BZh`, level digit, then a block's or the end of stream's magic; text starting `BZh` is text (S1 N3)
BZIP2_HEADER = re.compile(rb'BZh[1-9](?:1AY&SY|\x17rE8P\x90)')
PDF_MAGIC = b'%PDF-'
PDF_HEADER_WINDOW = 1024  # readers accept junk before the PDF header within this many bytes
UTF16_BOMS = (b'\xff\xfe', b'\xfe\xff')
UNICODE_SECOND_BYTE = bytes(range(0x11))  # a UTF-32 code unit's second-highest byte: 0..0x10
PRINTABLE_RUN = re.compile(rb'[\x20-\x7e]{4,}')  # printable ASCII runs of a binary, as `strings` shows them
JSON_ESCAPE = re.compile(r'\\u([0-9a-fA-F]{4})')

Members = list[tuple[str, bytes | None]]  # (member name, bytes; None for a folder)


def readings(data: bytes) -> tuple[list[str], bool]:
    """Every text reading of `data`, and whether all of it was read. UTF-8 (undecodable bytes kept as surrogates);
    with a NUL or a UTF-16 BOM, UTF-16 LE and BE at both byte offsets (UTF-32 where it has the shape); JSON
    `\\uXXXX` unescaped; a binary's printable runs, one a line; zip and gzip members one level down (names and
    contents, Office `docProps/*` included), a zip behind a prefix (self-extracting) too. False = a part went
    unread: corrupt, encrypted, unknown method, past UNPACK_LIMIT, past SCAN_LIMIT, an archive inside one, other
    compressed data (COMPRESSED_MAGIC, a PDF `/Filter`)."""
    found, complete = _texts(data)
    if data.startswith(ARCHIVE_MAGIC) or _prefixed_zip(data):
        opaque = _opaque(data)  # S1 N1: compressed data with a zip glued behind stays not fully checked
        members, complete = _members(data)  # an archive's own bytes are packed: its members decide, whatever its size
        complete = complete and not opaque
        for name, content in members:
            found.append(name)
            if content is not None:
                texts, read_whole = _texts(content)
                found += texts
                complete = complete and read_whole
    return list(dict.fromkeys(text for text in found if text)), complete


def _texts(data: bytes) -> tuple[list[str], bool]:
    """One blob's flat readings; past SCAN_LIMIT only UTF-8 and printable runs (False); compressed data -> False."""
    if len(data) > SCAN_LIMIT:
        found = [data.decode('utf-8', 'surrogateescape')]
        if b'\x00' in data or not _utf8(data):
            found.append(_printable_runs(data))
        return found, False
    return _flat(data), not _opaque(data)


def _opaque(data: bytes) -> bool:
    """Compressed data never unpacked here: a COMPRESSED_MAGIC or bz2 start, or a PDF holding a filtered stream."""
    return data.startswith(COMPRESSED_MAGIC) or BZIP2_HEADER.match(data) is not None \
        or (PDF_MAGIC in data[:PDF_HEADER_WINDOW] and b'/Filter' in data)


def _prefixed_zip(data: bytes) -> bool:
    """A zip not at offset 0 (self-extracting, or data glued before it) that zipfile still finds."""
    if data.startswith(ARCHIVE_MAGIC):
        return False
    try:
        return zipfile.is_zipfile(io.BytesIO(data))
    except Exception:  # never raises on content: an odd blob is just no zip
        return False


def _flat(data: bytes) -> list[str]:
    text = data.decode('utf-8', 'surrogateescape')
    found = [text]
    if b'\x00' in data or data.startswith(UTF16_BOMS):
        for offset in (0, 1):  # a stray byte before the text shifts every code unit by one
            part = data[offset:len(data) - (len(data) - offset) % 2]
            found += [part.decode('utf-16-le', 'replace'), part.decode('utf-16-be', 'replace')]
        found += _utf32_readings(data)
    if '\\u' in text:
        found.append(_json_unescaped(text))
    if b'\x00' in data or not _utf8(data):
        found.append(_printable_runs(data))
    return found


def _utf32_readings(data: bytes) -> list[str]:
    """final-b M2: UTF-32 LE and BE at each byte offset where the bytes have its shape: every code unit's top byte NUL,
    the next at most 0x10 (Unicode ends at U+10FFFF). A BOM fits it; ASCII text so = NULs fill 3 of every 4 bytes."""
    found = []
    for offset in range(4):  # git splits at the newline byte: a line starts or ends inside a code unit
        part = data[offset:len(data) - (len(data) - offset) % 4]
        if len(part) < 4:
            continue
        if not part[3::4].strip(b'\x00') and not part[2::4].translate(None, UNICODE_SECOND_BYTE):
            found.append(part.decode('utf-32-le', 'replace'))
        if not part[0::4].strip(b'\x00') and not part[1::4].translate(None, UNICODE_SECOND_BYTE):
            found.append(part.decode('utf-32-be', 'replace'))
    return found


def _printable_runs(data: bytes) -> str:
    return '\n'.join(run.decode('ascii') for run in PRINTABLE_RUN.findall(data))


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
    nested = any(content is not None and (content.startswith(ARCHIVE_MAGIC) or _prefixed_zip(content))
                 for _, content in members)
    return members, budget >= 0 and not nested


def line_readings(line: str) -> list[str]:
    """One line as text, plus, when it holds NUL bytes, its UTF-16 LE and BE readings (and UTF-32 where it has the
    shape): git splits a UTF-16 file at the `\\n` byte, so a LE line after the first starts with the newline's `\\0`, a BE
    line ends with the next one's."""
    raw = line.encode('utf-8', 'surrogateescape')
    if b'\x00' not in raw:
        return [line]
    odd = len(raw) % 2 == 1
    little = raw[1:] if odd and raw.startswith(b'\x00') else raw
    big = raw[:-1] if odd and raw.endswith(b'\x00') else raw
    return [line, little.decode('utf-16-le', 'replace'), big.decode('utf-16-be', 'replace'), *_utf32_readings(raw)]

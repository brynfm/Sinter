"""data: URIs and PNG text for publish's name check (publish_checks is the caller). In a text reading: each data: URI
span, its decoded bytes, and whether those bytes are one whole file of a known binary format to their last byte; only
then is the base64 text masked from the word scan (it carries no meaning there). PNG text chunks read whole, compressed
ones under caps. Stdlib only; never raises on content: anything odd -> not decoded, not whole, or not fully read."""
from __future__ import annotations

import base64
import binascii
import re
import struct
import zlib
from bisect import bisect_right
from dataclasses import dataclass
from urllib.parse import unquote_to_bytes

SPAN_LIMIT = 20 * 1024 * 1024  # decoded bytes per span; past it -> not decoded, raw text stays in the word scan
CHUNK_TEXT_LIMIT = 1024 * 1024  # inflated bytes per compressed PNG text chunk (zTXt, compressed iTXt)
FILE_TEXT_LIMIT = 8 * 1024 * 1024  # inflated PNG text bytes per file
WRAP_MIN = 60  # wrapped base64: inner line width at least this
INFLATE_STEP = 1024 * 1024
IMAGES = frozenset({'png', 'jpeg', 'gif', 'webp', 'ico'})  # whole_file formats that are images
PNG_MAGIC = b'\x89PNG\r\n\x1a\n'
TOKEN = r"[A-Za-z0-9!#$&^_.+\-]+"
HEADER = re.compile(rf"(?<![A-Za-z0-9+.\-])data:(?P<media>{TOKEN}/{TOKEN})?(?:;{TOKEN}=[^;,\s\"'<>]*)*"
                    r"(?P<base64>;base64)?,", re.IGNORECASE)
BASE64_RUN = re.compile(r'[A-Za-z0-9+/=]*')
URI_RUN = re.compile(r"[^\s\"'<>`]*")  # percent form: broad, it is only ever read in addition to the raw text
LINE_BREAK = re.compile(r'\r?\n')
NOT_BREAK = re.compile(r'[^\r\n]')


@dataclass(frozen=True)
class Span:
    line: int  # line of `data:` as str.splitlines numbers them
    start: int  # payload start index in the text
    end: int  # payload end (exclusive)
    media: str  # media type, lower case; '' when none
    base64: bool


@dataclass(frozen=True)
class Decoded:
    line: int
    data: bytes
    media: str
    whole: str | None  # format when one whole file of a known format to the last byte (base64 only); else None


def data_uri_spans(text: str) -> list[Span]:
    """Every `data:` URI: header, then the payload up to the first char outside its alphabet. A base64 payload crosses
    a line break only when wrapped (`_base64_end`); any other whitespace ends it."""
    spans: list[Span] = []
    starts: list[int] | None = None
    for header in HEADER.finditer(text):
        if starts is None:
            starts = _line_starts(text)
        start = header.end()
        is_base64 = header['base64'] is not None
        end = _base64_end(text, start) if is_base64 else URI_RUN.match(text, start).end()
        spans.append(Span(bisect_right(starts, header.start()), start, end, (header['media'] or '').lower(),
                          is_base64))
    return spans


def _line_starts(text: str) -> list[int]:
    starts, position = [], 0
    for piece in text.splitlines(keepends=True):
        starts.append(position)
        position += len(piece)
    return starts or [0]


def _base64_end(text: str, start: int) -> int:
    """End of a base64 payload. Crosses line breaks only for wrapped base64: after the first segment (no longer than
    the width, unpadded), whole lines of one width >= WRAP_MIN, unpadded, then a last line shorter or `=`-padded. No
    such shape -> the payload ends at the first whitespace (prose after it is never swallowed)."""
    first = BASE64_RUN.match(text, start).end()
    if '=' in text[start:first]:
        return first
    width = 0
    position = first
    while (line_break := LINE_BREAK.match(text, position)) is not None:
        line_start = line_break.end()
        line_end = BASE64_RUN.match(text, line_start).end()
        length = line_end - line_start
        padded = '=' in text[line_start:line_end]
        whole = LINE_BREAK.match(text, line_end) is not None
        if not width and length >= max(WRAP_MIN, first - start) and not padded and whole:
            width = length  # the first inner line sets the width
        elif not (width and length == width and not padded and whole):
            if width and 0 < length <= width and (length < width or padded):
                return line_end  # the last line
            break
        position = line_end
    return first


def decode(text: str, span: Span) -> bytes | None:
    """A span's bytes: base64 strictly (validate, padding) after removing its line breaks; the percent form unquoted
    (None when it holds no `%`: the raw text already reads the same). None past SPAN_LIMIT or on a bad payload."""
    payload = text[span.start:span.end]
    if not payload:
        return None
    if span.base64:
        compact = payload.replace('\r', '').replace('\n', '')
        if len(compact) // 4 * 3 > SPAN_LIMIT:
            return None
        try:
            return base64.b64decode(compact, validate=True)
        except (binascii.Error, ValueError):
            return None
    if '%' not in payload or len(payload) > SPAN_LIMIT:
        return None
    return unquote_to_bytes(payload.encode('utf-8', 'surrogateescape'))


def decoded_spans(text: str, inflate_limit: int) -> tuple[str, list[Decoded]]:
    """(the text with each whole-file base64 payload blanked: spaces, line breaks kept so line numbers hold; every
    decoded span). `inflate_limit`: bytes a gzip may inflate to when proving it whole."""
    spans = data_uri_spans(text)
    if not spans:
        return text, []
    pieces: list[str] = []
    decoded: list[Decoded] = []
    kept = 0
    for span in spans:
        data = decode(text, span)
        if data is None:
            continue
        whole = whole_file(data, inflate_limit) if span.base64 else None
        decoded.append(Decoded(span.line, data, span.media, whole))
        if whole is not None and span.start >= kept:
            pieces += [text[kept:span.start], NOT_BREAK.sub(' ', text[span.start:span.end])]
            kept = span.end
    pieces.append(text[kept:])
    return ''.join(pieces), decoded


def is_image(item: Decoded) -> bool:
    """A decoded span the metadata reading takes as an image: declared `image/*`, or a whole image file."""
    return item.media.startswith('image/') or item.whole in IMAGES


# -- one whole file to its last byte ---------------------------------------------------------------------------------

def whole_file(data: bytes, inflate_limit: int) -> str | None:
    """The format when `data` parses as exactly one file of a known binary format, ending at its last byte; else None
    (trailing bytes, odd structure, unknown)."""
    checks = ((PNG_MAGIC, 'png', _png), (b'\xff\xd8', 'jpeg', _jpeg), ((b'GIF87a', b'GIF89a'), 'gif', _gif),
              (b'RIFF', 'webp', _webp), (b'\x00\x00\x01\x00', 'ico', _ico), (b'wOFF', 'woff', _woff),
              (b'wOF2', 'woff2', _woff), ((b'PK\x03\x04', b'PK\x05\x06'), 'zip', _zip))
    try:
        for magic, name, check in checks:
            if data.startswith(magic):
                return name if check(data) else None
        if data.startswith(b'\x1f\x8b'):
            return 'gzip' if _gzip(data, inflate_limit) else None
    except (struct.error, IndexError, zlib.error):
        return None
    return None


def _png(data: bytes) -> bool:
    position = len(PNG_MAGIC)
    while position + 12 <= len(data):
        length, kind = struct.unpack_from('>I4s', data, position)
        position += 12 + length
        if position > len(data):
            return False
        if kind == b'IEND':
            return position == len(data)
    return False


def _jpeg(data: bytes) -> bool:
    """Marker walk from SOI; entropy-coded data after each SOS up to the next real marker; EOI at the last byte."""
    size, position = len(data), 2
    while position < size:
        if data[position] != 0xFF:
            return False
        while position < size and data[position] == 0xFF:  # fill bytes
            position += 1
        if position >= size:
            return False
        marker = data[position]
        position += 1
        if marker == 0xD9:
            return position == size
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            continue
        length = struct.unpack_from('>H', data, position)[0]
        if length < 2 or position + length > size:
            return False
        position += length
        if marker == 0xDA:
            position = _scan_end(data, position)
            if position < 0:
                return False
    return False


def _scan_end(data: bytes, position: int) -> int:
    """Index of the marker that ends entropy-coded data (stuffed FF00 and restarts skipped); -1 when none."""
    while True:
        found = data.find(b'\xff', position)
        if found < 0 or found + 1 >= len(data):
            return -1
        following = data[found + 1]
        if following == 0x00 or 0xD0 <= following <= 0xD7:
            position = found + 2
            continue
        return found


def _gif(data: bytes) -> bool:
    """Header, colour tables, blocks with their sub-blocks; trailer 3B at the last byte."""
    def table(flags: int) -> int:
        return 3 * 2 ** ((flags & 7) + 1) if flags & 0x80 else 0
    position = 13 + table(data[10])
    while position < len(data):
        block = data[position]
        if block == 0x3B:
            return position + 1 == len(data)
        if block == 0x21:
            position += 2
        elif block == 0x2C:
            position += 10 + table(data[position + 9]) + 1  # descriptor, local table, LZW code size
        else:
            return False
        while True:
            count = data[position]
            position += 1 + count
            if count == 0:
                break
    return False


def _webp(data: bytes) -> bool:
    if data[8:12] != b'WEBP' or struct.unpack_from('<I', data, 4)[0] + 8 != len(data):
        return False
    position = 12
    while position + 8 <= len(data):
        size = struct.unpack_from('<I', data, position + 4)[0]
        position += 8 + size + (size & 1)
    return position == len(data)


def _ico(data: bytes) -> bool:
    count = struct.unpack_from('<H', data, 4)[0]
    directory = 6 + 16 * count
    if not count or directory > len(data):
        return False
    ends = []
    for entry in range(6, directory, 16):
        size, offset = struct.unpack_from('<II', data, entry + 8)
        if offset < directory or offset + size > len(data):
            return False
        ends.append(offset + size)
    return max(ends) == len(data)


def _woff(data: bytes) -> bool:
    return struct.unpack_from('>I', data, 8)[0] == len(data)


def _zip(data: bytes) -> bool:
    """The end-of-central-directory record, its comment ending at the last byte."""
    position = len(data)
    floor = max(0, len(data) - 22 - 0xFFFF)
    while (position := data.rfind(b'PK\x05\x06', floor, position)) >= 0:
        if position + 22 <= len(data) and position + 22 + struct.unpack_from('<H', data, position + 20)[0] == len(data):
            return True
    return False


def _gzip(data: bytes, limit: int) -> bool:
    """One gzip member, inflated within `limit`, ending at the last byte (CRC and size checked by zlib)."""
    inflater = zlib.decompressobj(zlib.MAX_WBITS | 16)
    total = len(inflater.decompress(data, INFLATE_STEP))
    while not inflater.eof:
        if total > limit:
            return False
        chunk = inflater.decompress(inflater.unconsumed_tail, INFLATE_STEP)
        if not chunk and not inflater.unconsumed_tail:
            return False  # input ended before the member did
        total += len(chunk)
    return total <= limit and not inflater.unused_data


# -- PNG text --------------------------------------------------------------------------------------------------------

def png_text(data: bytes) -> tuple[list[str], bool]:
    """Keywords and texts of every tEXt (latin-1), zTXt and iTXt (UTF-8; compressed ones inflated under
    CHUNK_TEXT_LIMIT per chunk and FILE_TEXT_LIMIT per file), and whether all were read: False on a chunk length past
    the data (walk stops), an unknown compression, a bad stream or a cap. CRC not checked: a bad CRC still holds text."""
    texts: list[str] = []
    complete = True
    budget = [FILE_TEXT_LIMIT]
    position = len(PNG_MAGIC)
    while position + 8 <= len(data):
        length, kind = struct.unpack_from('>I4s', data, position)
        body = data[position + 8:position + 8 + length]
        position += 12 + length
        if position > len(data):
            return texts, False
        if kind == b'IEND':
            break
        if kind not in (b'tEXt', b'zTXt', b'iTXt'):
            continue
        keyword, _, rest = body.partition(b'\x00')
        texts.append(keyword.decode('latin-1'))
        if kind == b'tEXt':
            texts.append(rest.decode('latin-1'))
            continue
        if kind == b'zTXt':
            value = _inflate(rest[1:], budget) if rest[:1] == b'\x00' else None
            complete = complete and value is not None
            texts += [value.decode('latin-1')] if value is not None else []
            continue
        if len(rest) < 2:
            complete = False
            continue
        compressed, method = rest[0], rest[1]
        language, _, rest = rest[2:].partition(b'\x00')
        translated, _, value = rest.partition(b'\x00')
        texts += [language.decode('latin-1'), translated.decode('utf-8', 'replace')]
        if compressed:
            value = _inflate(value, budget) if method == 0 else None
            if value is None:
                complete = False
                continue
        texts.append(value.decode('utf-8', 'replace'))
    return texts, complete


def _inflate(compressed: bytes, budget: list[int]) -> bytes | None:
    """One zlib stream within the per-chunk cap and the file's remaining budget; None past either, or when bad."""
    cap = min(CHUNK_TEXT_LIMIT, budget[0])
    inflater = zlib.decompressobj()
    try:
        value = inflater.decompress(compressed, cap + 1)
    except zlib.error:
        return None
    if len(value) > cap or not inflater.eof:
        return None
    budget[0] -= len(value)
    return value

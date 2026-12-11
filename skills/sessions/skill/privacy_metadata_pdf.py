"""j277 Task 11 (spec D19): PDF metadata. Every literal and hex string outside streams (Info values direct, indirect
or in arrays, M5), labelled by the key right before it; object streams; XMP streams; attachments read as files (I2);
JPEG images (filter chains decoded first). Decoded filters: Flate, ASCIIHex, ASCII85; a stream of those kinds under
any other filter or a predictor, a JPEG 2000 image, encryption -> not fully checked. Page content, fonts and other
streams hold no metadata: not read. Strings: UTF-16 by BOM, else PDFDocEncoding (M3) and UTF-8."""
from __future__ import annotations

import base64
import re

from privacy_metadata_fields import (FIELDS, Found, Unread, decode_text, inflate, is_text, read_part, xmp)

STREAM = re.compile(rb'\bstream\r?\n')
# Comment, name, dictionary open, hex string open, literal open: the scan jumps over each string it reads (M2).
TOKEN = re.compile(rb'%[^\r\n]*|/([^\s/<>\[\]()%{}]*)|<<|<|\(')
LITERAL_SPECIAL = re.compile(rb'[()\\]')
OCTAL = re.compile(rb'[0-7]{1,3}')
FILTERS = re.compile(rb'/Filter\s*(\[[^\]\[<>]*\]|/\w+)')  # an array never read past `[`, `<`, `>` (N2: linear)
OBJECT = re.compile(rb'(?<!\d)\d+\s+\d+\s+obj\b')  # `<number> <generation> obj` (N3: never the word `object`)
SUBTYPE = re.compile(rb'/Subtype\s*/([^\s/<>\[\]()%{}]+)')
NOT_METADATA = frozenset({b'Image', b'Form', b'PS', b'Type1C', b'CIDFontType0C', b'OpenType'})  # pixels, page, fonts
NAME = re.compile(rb'/(\w+)')
ESCAPES = {ord('n'): 10, ord('r'): 13, ord('t'): 9, ord('b'): 8, ord('f'): 12}
DCT, JPX = (b'DCTDecode', b'DCT'), b'JPXDecode'
# PDFDocEncoding where it differs from Latin-1 (PDF 32000-1 Annex D); 0x7F, 0x9F, 0xAD undefined: left as read.
PDF_DOC = dict(zip([*range(0x18, 0x20), *range(0x80, 0x9F), 0xA0], [
    0x02D8, 0x02C7, 0x02C6, 0x02D9, 0x02DD, 0x02DB, 0x02DA, 0x02DC,  # 0x18-0x1F: accents
    0x2022, 0x2020, 0x2021, 0x2026, 0x2014, 0x2013, 0x0192, 0x2044,  # 0x80-0x87
    0x2039, 0x203A, 0x2212, 0x2030, 0x201E, 0x201C, 0x201D, 0x2018,  # 0x88-0x8F
    0x2019, 0x201A, 0x2122, 0xFB01, 0xFB02, 0x0141, 0x0152, 0x0160,  # 0x90-0x97: 0x95 L-stroke, 0x97 S-caron
    0x0178, 0x017D, 0x0131, 0x0142, 0x0153, 0x0161, 0x017E,  # 0x98-0x9E: 0x99 Z-caron
    0x20AC], strict=True))  # 0xA0: euro


def pdf(data: bytes, found: Found, depth: int) -> None:
    if re.search(rb'/Encrypt\b', data):
        found.unchecked('encrypted PDF')
    at = 0
    for match in STREAM.finditer(data):
        if match.start() < at:
            continue
        head_start = at
        for found_object in OBJECT.finditer(data, at, match.start()):
            head_start = found_object.start()
        head = data[head_start:match.start()]
        strings(data[at:match.start()], found)
        start = match.end()
        end, at = _stream_end(data, head, start)
        read_part(found, 'PDF stream', lambda: _stream(head, data[start:end], found, depth))
    strings(data[at:], found)


def _stream_end(data: bytes, head: bytes, start: int) -> tuple[int, int]:
    """(content end, index past `endstream`): a direct /Length when `endstream` follows it, else the next one."""
    direct = re.search(rb'/Length\s+(\d+)(?!\s+\d+\s+R)', head)
    if direct is not None:
        end = start + int(direct[1])
        tail = data[end:end + 20]
        gap = len(tail) - len(tail.lstrip())
        if tail[gap:].startswith(b'endstream'):
            return end, end + gap + len(b'endstream')
    end = data.find(b'endstream', start)
    if end < 0:
        raise Unread('PDF stream cut short')
    return end, end + len(b'endstream')


def _stream(head: bytes, content: bytes, found: Found, depth: int) -> None:
    filters = [name for match in FILTERS.finditer(head) for name in NAME.findall(match[1])]
    if filters and filters[-1] in DCT:
        found.check(_decode(content, filters[:-1], found), 'image', depth + 1)
        return
    if JPX in filters:
        found.unchecked('PDF image in JPEG 2000')
        return
    kind = _kind(head, found)
    if kind is None:
        return
    predictor = re.search(rb'/Predictor\s+(\d+)', head)
    if predictor is not None and int(predictor[1]) > 1:
        found.unchecked('PDF stream predictor')
        return
    body = _decode(content, filters, found)
    if kind == b'ObjStm':
        strings(body, found)
    elif kind == b'Metadata':
        xmp(body, found)
    else:  # an attachment: read as a file; its text matched too (inside the stream C2 cannot see it)
        if is_text(body):
            found.value('PDF attachment', decode_text(body))
        found.check(body, 'attachment', depth + 1)


def _kind(head: bytes, found: Found) -> bytes | None:
    """`ObjStm`, `Metadata` or `EmbeddedFile` (untyped too, N4: `/Subtype /XML` = XMP, a MIME `/Subtype` = attachment);
    None = page content, fonts, images, xref (no metadata, not read); any other `/Subtype` -> not fully checked."""
    typed = re.search(rb'/Type\s*/(ObjStm|Metadata|EmbeddedFile|XRef)\b', head)
    if typed is not None:
        return None if typed[1] == b'XRef' else typed[1]
    subtype = SUBTYPE.search(head)
    if subtype is None or subtype[1] in NOT_METADATA:
        return None
    if subtype[1] == b'XML':
        return b'Metadata'
    if b'#2F' in subtype[1].upper():  # `application#2Fpdf`: a MIME type, as embedded files carry
        return b'EmbeddedFile'
    found.unchecked('PDF stream of unknown kind')
    return None


def _decode(content: bytes, filters: list[bytes], found: Found) -> bytes:
    for name in filters:
        if name in (b'FlateDecode', b'Fl'):
            content = inflate(content, found)
        elif name in (b'ASCIIHexDecode', b'AHx'):
            digits = re.sub(rb'\s', b'', content.split(b'>', 1)[0])
            content = bytes.fromhex((digits + b'0' * (len(digits) % 2)).decode('ascii'))
        elif name in (b'ASCII85Decode', b'A85'):
            body = content.split(b'~>', 1)[0].strip()
            content = base64.a85decode(body.removeprefix(b'<~'), ignorechars=b' \t\n\r\x0b\x0c')
        else:
            raise Unread('PDF stream filter unknown')
    return content


def strings(part: bytes, found: Found) -> None:
    """Every literal and hex string in `part` (M5), labelled `PDF <key>` when an info key sits right before it, else
    `PDF string`. The scan resumes past each string read (M2: nested literals stay linear)."""
    at, key, key_end = 0, '', -1
    while (token := TOKEN.search(part, at)) is not None:
        at, text = token.end(), token[0]
        if text[:1] == b'/':
            key, key_end = token[1].decode('latin-1'), at
            continue
        if text != b'(' and text != b'<':  # dictionary open, comment
            key_end = -1
            continue
        found.budget.part()
        named = key if key_end >= 0 and not part[key_end:token.start()].strip() else ''
        key_end = -1
        label = f'PDF {named}' if named in FIELDS.pdf else 'PDF string'
        raw: bytes | None
        if text == b'(':
            raw, at = _literal(part, at)
        else:
            close = part.find(b'>', at)
            if close < 0:
                raise Unread('PDF string cut short')
            raw, at = _hex(part[at:close]), close + 1
        if raw is None:
            found.unchecked('PDF string not readable')
            continue
        for reading in _readings(raw):
            found.value(label, reading)


def _readings(raw: bytes) -> list[str]:
    if raw.startswith(b'\xfe\xff'):
        return [raw[2:].decode('utf-16-be', 'replace')]
    if raw.startswith(b'\xff\xfe'):  # off-spec, seen from some writers
        return [raw[2:].decode('utf-16-le', 'replace')]
    if raw.startswith(b'\xef\xbb\xbf'):
        return [raw[3:].decode('utf-8', 'replace')]
    texts = [raw.decode('latin-1').translate(PDF_DOC)]
    try:
        plain = raw.decode('utf-8')  # off-spec raw UTF-8, common from some writers
    except UnicodeDecodeError:
        return texts
    return texts if plain == texts[0] else texts + [plain]


def _literal(data: bytes, at: int) -> tuple[bytes, int]:
    """A literal string's bytes from just after its `(`, and the index past its `)`: nesting, escapes, octal."""
    out, depth = bytearray(), 1
    while (special := LITERAL_SPECIAL.search(data, at)) is not None:
        out += data[at:special.start()]
        at = special.start()
        if data[at] == 0x5C:  # backslash
            follow = data[at + 1:at + 2]
            if not follow:
                break
            if follow[0] in ESCAPES:
                out.append(ESCAPES[follow[0]])
                at += 2
            elif 0x30 <= follow[0] <= 0x37:
                digits = OCTAL.match(data, at + 1)
                assert digits is not None
                out.append(int(digits[0], 8) & 0xFF)
                at = digits.end()
            elif follow == b'\r':  # line continuation: CR or CR LF
                at += 3 if data[at + 2:at + 3] == b'\n' else 2
            elif follow == b'\n':
                at += 2
            else:
                out.append(follow[0])
                at += 2
            continue
        depth += 1 if data[at] == 0x28 else -1
        if depth == 0:
            return bytes(out), at + 1
        out.append(data[at])
        at += 1
    raise Unread('PDF string cut short')


def _hex(digits: bytes) -> bytes | None:
    """A hex string's bytes (odd count: last digit padded with 0); None when not hex."""
    digits = re.sub(rb'\s', b'', digits)
    try:
        return bytes.fromhex((digits + b'0' * (len(digits) % 2)).decode('ascii'))
    except ValueError:
        return None

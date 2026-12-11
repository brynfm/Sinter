"""j277 Task 11 (spec D19; plan P3, PF9): one blob's metadata at `publish --repo`. Refused: a location field (EXIF GPS,
XMP and IPTC location, FIELDS) with a value; any metadata value holding a listed name (D4: the publish Matcher, P16).
Read: JPEG (EXIF, XMP, IPTC, comment), PNG (tEXt, zTXt, iTXt, eXIf), PDF (key strings outside streams, object
streams, XMP streams, embedded JPEGs), Office zips (docProps/*, embedded media). Tool names and dates pass unless
named. Unknown binary, other archives, gzip, any part left unread (parse error, unknown filter, encryption, nesting)
-> not fully checked: refused unless allowed (`--allow-binary`, privacy.json `allow.binaries`). A location is cleared
only by `allow.binaries` (D19 "or allow": the config, behind --config-changed); a listed name never (D11).
Fail closed: a parse error inside a known format is never a pass. Stdlib only. A reason holds fixed labels and the
masked path: never a field's value, a file-supplied key or a list entry."""
from __future__ import annotations

import dataclasses
import io
import re
import struct
import sys
import zipfile
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from outside_hook_privacy import matches
from privacy_scan import Matcher, mask_path

LOCATION, NAME = 'location', 'private name'
READ_LIMIT = 64 * 1024 * 1024  # bytes unpacked per blob (inflate, zip members); past it -> not fully checked
JPEG, PNG, PDF = b'\xff\xd8\xff', b'\x89PNG\r\n\x1a\n', b'%PDF-'
ZIPS, GZIP = (b'PK\x03\x04', b'PK\x05\x06'), b'\x1f\x8b'
EXIF_HEAD, PHOTOSHOP_HEAD = b'Exif' + bytes(2), b'Photoshop 3.0' + bytes(1)
XMP_HEAD, XMP_EXTENSION = b'http://ns.adobe.com/xap/1.0/' + bytes(1), b'http://ns.adobe.com/xmp/extension/' + bytes(1)
TIFF_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}  # type -> bytes
TEXT_TYPES = (1, 2, 7)  # BYTE (XP* UTF-16), ASCII, UNDEFINED (UserComment)
RATIONAL_TYPES = (5, 10)
SUB_IFDS = {0x8769: 'exif', 0xA005: 'exif', 0x8825: 'gps'}  # pointer tag -> IFD kind
IPTC_RESOURCE = 0x0404


@dataclass(frozen=True)
class FieldTable:
    """D19 field table (plan P3): named fields read for listed names, and the fields counted as location."""
    exif: Mapping[int, str]  # tag -> label; other text tags read too, labelled by number
    gps_no_location: frozenset[int]  # GPS IFD tags holding no location; every other GPS tag with a value is one
    xmp_location: frozenset[str]  # XMP property local names
    iptc: Mapping[tuple[int, int], str]  # (record, dataset) -> label
    iptc_location: frozenset[tuple[int, int]]
    pdf: frozenset[str]  # info dict keys shown by name; other key strings read, shown as `PDF string`
    png: frozenset[str]  # text chunk keywords shown by name; others read, shown as `PNG text`
    docprops: frozenset[str]  # Office members shown by name; other docProps/* read, shown as `docProps`


FIELDS = FieldTable(
    exif={0x010D: 'DocumentName', 0x010E: 'ImageDescription', 0x010F: 'Make', 0x0110: 'Model', 0x0131: 'Software',
          0x0132: 'DateTime', 0x013B: 'Artist', 0x013C: 'HostComputer', 0x8298: 'Copyright', 0x9286: 'UserComment',
          0x9C9B: 'XPTitle', 0x9C9C: 'XPComment', 0x9C9D: 'XPAuthor', 0x9C9E: 'XPKeywords', 0x9C9F: 'XPSubject',
          0xA420: 'ImageUniqueID', 0xA430: 'CameraOwnerName', 0xA431: 'BodySerialNumber'},
    gps_no_location=frozenset({0x0000}),  # GPSVersionID
    xmp_location=frozenset({'GPSLatitude', 'GPSLongitude', 'GPSAltitude', 'GPSDestLatitude', 'GPSDestLongitude',
                            'GPSAreaInformation', 'City', 'State', 'Country', 'CountryCode', 'CountryName',
                            'ProvinceState', 'Sublocation', 'Location', 'LocationCreated', 'LocationShown',
                            'WorldRegion'}),
    iptc={(2, 26): 'Location', (2, 80): 'By-line', (2, 90): 'City', (2, 92): 'Sub-location',
          (2, 95): 'Province-State', (2, 100): 'Country-Code', (2, 101): 'Country', (2, 116): 'Copyright',
          (2, 120): 'Caption'},
    iptc_location=frozenset({(2, 26), (2, 90), (2, 92), (2, 95), (2, 100), (2, 101)}),
    pdf=frozenset({'Title', 'Author', 'Subject', 'Keywords', 'Creator', 'Producer', 'CreationDate', 'ModDate'}),
    png=frozenset({'Title', 'Author', 'Description', 'Copyright', 'Creation Time', 'Software', 'Disclaimer',
                   'Warning', 'Source', 'Comment'}),
    docprops=frozenset({'docProps/core.xml', 'docProps/app.xml', 'docProps/custom.xml'}),
)
_LOCAL = '|'.join(sorted(FIELDS.xmp_location))
XMP_ELEMENT = re.compile(rf'<(?:[\w.-]+:)?({_LOCAL})\b[^>]*?(?<!/)>(.*?)</(?:[\w.-]+:)?\1\s*>', re.DOTALL)
XMP_ATTRIBUTE = re.compile(rf'(?<=\s)(?:[\w.-]+:)?(?:{_LOCAL})\s*=\s*(["\'])(.*?)\1', re.DOTALL)
TAG = re.compile(r'<[^>]*>')
PDF_STREAM = re.compile(rb'\bstream\r?\n')
PDF_KEY_STRING = re.compile(rb'/([A-Za-z0-9#_.+-]+)\s*(\(|<(?!<))')
PDF_FILTERS = re.compile(rb'/Filter\s*(\[[^\]]*\]|/\w+)')
PDF_NAME = re.compile(rb'/(\w+)')
PDF_ESCAPES = {ord('n'): 10, ord('r'): 13, ord('t'): 9, ord('b'): 8, ord('f'): 12}


class Unread(Exception):
    """A part of a known format no check could read: not fully checked."""


@dataclass
class _Found:
    matcher: Matcher
    reasons: dict[tuple[str, str], None] = field(default_factory=dict)  # (label, kind), first seen first
    unread: list[str] = field(default_factory=list)
    prefix: str = ''  # `<member> ` inside an archive

    def value(self, label: str, text: str) -> None:
        if self.matcher.hits(text.replace('\x00', ' ')):
            self.reasons[(self.prefix + label, NAME)] = None

    def location(self, label: str) -> None:
        self.reasons[(self.prefix + label, LOCATION)] = None

    def unchecked(self, why: str) -> None:
        self.unread.append(why)

    def within(self, member: str) -> _Found:
        return dataclasses.replace(self, prefix=f'{self.prefix}{member} ')  # same reasons and unread objects


def refusals(path: str, data: bytes, matcher: Matcher, *, allowed: bool = False,
             location_allowed: bool = False) -> list[str]:
    """`<path>: metadata <label>: location|private name` per finding (location left out when `location_allowed`:
    allow.binaries), then `<path>: metadata not fully checked (<why>)` unless `allowed` (--allow-binary,
    allow.binaries, or already on the shared tip). Masked (D20)."""
    found = _Found(matcher)
    _check(data, found, 0)
    lines = [f'{path}: metadata {label}: {kind}' for label, kind in found.reasons
             if not (kind == LOCATION and location_allowed)]
    if found.unread and not allowed:
        lines.append(f'{path}: metadata not fully checked ({found.unread[0]}); allow with --allow-binary {path} or '
                     'privacy.json allow.binaries')
    return list(dict.fromkeys(mask_path(line, matcher) for line in lines))


def allowed(path: str, patterns: Sequence[str]) -> bool:
    """Is `path` covered by a privacy.json `allow.binaries` pattern (P10, as allow.paths)? A pattern that cannot be
    read allows nothing."""
    windows = sys.platform in ('win32', 'darwin')
    for pattern in patterns:
        try:
            if matches(pattern, path, windows):
                return True
        except (ValueError, re.error):
            continue
    return False


def _check(data: bytes, found: _Found, depth: int) -> None:
    readers = ((JPEG, 'JPEG', _jpeg), (PNG, 'PNG', _png), (PDF, 'PDF', _pdf), (ZIPS, 'archive', _zip))
    for magic, name, reader in readers:
        if data.startswith(magic):
            if depth > 1:
                found.unchecked('nested file')
                return
            try:
                reader(data, found, depth)
            except Exception as error:  # Unread, struct.error, zlib.error, zipfile errors...: fail closed
                found.unchecked(str(error) if isinstance(error, Unread) else f'{name} not readable')
            return
    if data.startswith(GZIP):
        found.unchecked('compressed')
    elif not _text(data):
        found.unchecked('unknown binary type')


def _text(data: bytes) -> bool:
    if data.startswith((b'\xff\xfe', b'\xfe\xff', b'\xef\xbb\xbf')):
        return True
    try:
        data.decode('utf-8')
    except UnicodeDecodeError:
        return False
    return b'\x00' not in data


def _readings(value: bytes) -> list[str]:
    """A raw value's text forms: Latin-1, UTF-8, and UTF-16 both ways when even (EXIF XP*, UserComment UNICODE)."""
    texts = [value.decode('latin-1'), value.decode('utf-8', 'replace')]
    if len(value) % 2 == 0:
        texts += [value.decode('utf-16-le', 'replace'), value.decode('utf-16-be', 'replace')]
    return texts


def _inflate(data: bytes) -> bytes:
    inflater = zlib.decompressobj()
    out = inflater.decompress(data, READ_LIMIT)
    if inflater.unconsumed_tail or not inflater.eof:
        raise Unread('compressed part past the read limit or cut short')
    return out


# -- JPEG, EXIF, IPTC, XMP -------------------------------------------------------------------------------------------

def _jpeg(data: bytes, found: _Found, depth: int) -> None:
    """Segments up to the first scan (image data follows; metadata sits before it)."""
    at = 2
    while True:
        if at + 2 > len(data) or data[at] != 0xFF:
            raise Unread('JPEG cut short')
        marker = data[at + 1]
        if marker == 0xFF:  # fill byte
            at += 1
            continue
        if marker in (0xDA, 0xD9):  # start of scan, end of image
            return
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            at += 2
            continue
        (length,) = struct.unpack('>H', data[at + 2:at + 4])
        if length < 2 or at + 2 + length > len(data):
            raise Unread('JPEG cut short')
        _segment(marker, data[at + 4:at + 2 + length], found)
        at += 2 + length


def _segment(marker: int, body: bytes, found: _Found) -> None:
    if marker == 0xE1 and body.startswith(EXIF_HEAD):
        _tiff(body[len(EXIF_HEAD):], found)
    elif marker == 0xE1 and body.startswith(XMP_HEAD):
        _xmp(body[len(XMP_HEAD):].decode('utf-8', 'replace'), found)
    elif marker == 0xE1 and body.startswith(XMP_EXTENSION):
        found.unchecked('extended XMP')  # chunks split values: never read as whole
    elif marker == 0xED and body.startswith(PHOTOSHOP_HEAD):
        _photoshop(body[len(PHOTOSHOP_HEAD):], found)
    elif marker == 0xFE:
        found.value('JPEG comment', body.decode('latin-1'))


def _tiff(tiff: bytes, found: _Found) -> None:
    """IFD0 and its chain, the EXIF, interop and GPS IFDs: GPS tags with a value = location; text tags read."""
    orders = {b'II': '<', b'MM': '>'}
    if tiff[:2] not in orders:
        raise Unread('EXIF not readable')
    order = orders[tiff[:2]]
    magic, first = struct.unpack(order + 'HI', tiff[2:8])
    if magic != 42:
        raise Unread('EXIF not readable')
    queue, seen = [(first, 'ifd')], set()
    while queue:
        offset, kind = queue.pop()
        if offset == 0 or offset in seen:
            continue
        if len(seen) > 64:
            raise Unread('EXIF not readable')
        seen.add(offset)
        (count,) = struct.unpack(order + 'H', tiff[offset:offset + 2])
        for index in range(count):
            at = offset + 2 + 12 * index
            tag, value_type, number = struct.unpack(order + 'HHI', tiff[at:at + 8])
            if value_type not in TIFF_SIZES:
                raise Unread('EXIF not readable')
            size = TIFF_SIZES[value_type] * number
            start = at + 8 if size <= 4 else struct.unpack(order + 'I', tiff[at + 8:at + 12])[0]
            value = tiff[start:start + size]
            if len(value) != size:
                raise Unread('EXIF not readable')
            if tag in SUB_IFDS and kind != 'gps':
                queue.append((struct.unpack(order + 'I', value[:4])[0], SUB_IFDS[tag]))
            elif kind == 'gps':
                if tag not in FIELDS.gps_no_location and _has_value(value, value_type, order):
                    found.location('EXIF GPS')
            elif value_type in TEXT_TYPES:
                label = FIELDS.exif.get(tag, f'EXIF tag {tag:#06x}')
                for text in _readings(value) + (_readings(value[8:]) if tag == 0x9286 else []):
                    found.value(label, text)
        if kind == 'ifd':
            next_at = offset + 2 + 12 * count
            queue.append((struct.unpack(order + 'I', tiff[next_at:next_at + 4])[0], 'ifd'))


def _has_value(value: bytes, value_type: int, order: str) -> bool:
    if value_type == 2:
        return bool(value.strip(b'\x00 '))
    if value_type in RATIONAL_TYPES:
        return any(struct.unpack(order + 'I', value[at:at + 4])[0] for at in range(0, len(value), 8))
    return any(value)


def _photoshop(data: bytes, found: _Found) -> None:
    """8BIM resources; 0x0404 = IPTC-IIM."""
    at = 0
    while at < len(data):
        if not data[at:].strip(b'\x00'):
            return
        if data[at:at + 4] != b'8BIM':
            raise Unread('Photoshop data not readable')
        (resource,) = struct.unpack('>H', data[at + 4:at + 6])
        name = data[at + 6]
        at += 6 + name + 1 + ((name + 1) % 2)
        (size,) = struct.unpack('>I', data[at:at + 4])
        body = data[at + 4:at + 4 + size]
        if len(body) != size:
            raise Unread('Photoshop data not readable')
        if resource == IPTC_RESOURCE:
            _iptc(body, found)
        at += 4 + size + size % 2


def _iptc(data: bytes, found: _Found) -> None:
    at = 0
    while at < len(data):
        if data[at] != 0x1C:
            if not data[at:].strip(b'\x00'):
                return
            raise Unread('IPTC not readable')
        record, dataset, length = data[at + 1], data[at + 2], struct.unpack('>H', data[at + 3:at + 5])[0]
        if length & 0x8000:
            raise Unread('IPTC extended field')
        value = data[at + 5:at + 5 + length]
        if len(value) != length:
            raise Unread('IPTC not readable')
        label = 'IPTC ' + FIELDS.iptc.get((record, dataset), f'{record}:{dataset}')
        if (record, dataset) in FIELDS.iptc_location and value.strip(b'\x00 '):
            found.location(label)
        for text in _readings(value)[:2]:
            found.value(label, text)
        at += 5 + length


def _xmp(text: str, found: _Found) -> None:
    found.value('XMP', text)
    values = [TAG.sub('', match[2]) for match in XMP_ELEMENT.finditer(text)]
    values += [match[2] for match in XMP_ATTRIBUTE.finditer(text)]
    if any(value.strip() for value in values):
        found.location('XMP')


# -- PNG -------------------------------------------------------------------------------------------------------------

def _png(data: bytes, found: _Found, depth: int) -> None:
    at = len(PNG)
    while at < len(data):
        length, kind = struct.unpack('>I4s', data[at:at + 8])
        body = data[at + 8:at + 8 + length]
        if len(body) != length or at + 12 + length > len(data):
            raise Unread('PNG cut short')
        at += 12 + length
        if kind == b'IEND':
            return
        if kind == b'tEXt':
            key, _, text = body.partition(b'\x00')
            _png_text(key, text.decode('latin-1'), found)
        elif kind == b'zTXt':
            key, _, rest = body.partition(b'\x00')
            if rest[:1] != b'\x00':
                raise Unread('PNG text compression unknown')
            _png_text(key, _inflate(rest[1:]).decode('latin-1'), found)
        elif kind == b'iTXt':
            key, _, rest = body.partition(b'\x00')
            flag, method = rest[0], rest[1]
            language, _, rest = rest[2:].partition(b'\x00')
            translated, _, text = rest.partition(b'\x00')
            if flag and method != 0:
                raise Unread('PNG text compression unknown')
            words = (_inflate(text) if flag else text).decode('utf-8', 'replace')
            _png_text(key, '\n'.join([language.decode('latin-1'), translated.decode('utf-8', 'replace'), words]),
                      found)
        elif kind == b'eXIf':
            _tiff(body, found)
    raise Unread('PNG cut short')


def _png_text(key: bytes, text: str, found: _Found) -> None:
    keyword = key.decode('latin-1')
    if keyword == 'XML:com.adobe.xmp':
        _xmp(text, found)
        return
    label = f'PNG {keyword}' if keyword in FIELDS.png else 'PNG text'
    found.value(label, keyword + '\n' + text)


# -- PDF -------------------------------------------------------------------------------------------------------------

def _pdf(data: bytes, found: _Found, depth: int) -> None:
    """Key strings outside streams; object streams (Info may sit there) and XMP streams unpacked (Flate only);
    embedded JPEGs read as JPEGs. Encryption: strings unreadable -> not fully checked."""
    if re.search(rb'/Encrypt\b', data):
        found.unchecked('encrypted PDF')
    at = 0
    for match in PDF_STREAM.finditer(data):
        if match.start() < at:
            continue
        head_start = data.rfind(b'obj', at, match.start())
        head = data[head_start if head_start >= 0 else at:match.start()]
        _pdf_strings(data[at:match.start()], found)
        start = match.end()
        end, at = _stream_end(data, head, start)
        _pdf_stream(head, data[start:end], found, depth)
    _pdf_strings(data[at:], found)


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


def _pdf_stream(head: bytes, content: bytes, found: _Found, depth: int) -> None:
    filters = [name for match in PDF_FILTERS.finditer(head) for name in PDF_NAME.findall(match[1])]
    object_stream = re.search(rb'/Type\s*/ObjStm\b', head) is not None
    xmp = re.search(rb'/Type\s*/Metadata\b', head) is not None
    if object_stream or xmp:
        if filters not in ([], [b'FlateDecode']):
            found.unchecked('PDF stream filter unknown')
            return
        body = _inflate(content) if filters else content
        if object_stream:
            _pdf_strings(body, found)
        else:
            _xmp(body.decode('utf-8', 'replace'), found)
    elif filters == [b'DCTDecode']:
        _check(content, found.within('image'), depth + 1)


def _pdf_strings(part: bytes, found: _Found) -> None:
    for match in PDF_KEY_STRING.finditer(part):
        raw = _literal(part, match.end()) if match[2] == b'(' else _hex(part, match.end())
        key = match[1].decode('latin-1')
        found.value(f'PDF {key}' if key in FIELDS.pdf else 'PDF string', _pdf_text(raw))


def _pdf_text(raw: bytes) -> str:
    if raw.startswith(b'\xfe\xff'):
        return raw[2:].decode('utf-16-be', 'replace')
    if raw.startswith(b'\xef\xbb\xbf'):
        return raw[3:].decode('utf-8', 'replace')
    return raw.decode('latin-1')


def _literal(data: bytes, at: int) -> bytes:
    """A literal string's bytes from just after its `(`: nested parentheses, escapes, octal codes."""
    out, depth = bytearray(), 1
    while at < len(data):
        byte = data[at]
        if byte == 0x5C:
            follow = data[at + 1:at + 2]
            if not follow:
                break
            if follow[0] in PDF_ESCAPES:
                out.append(PDF_ESCAPES[follow[0]])
            elif 0x30 <= follow[0] <= 0x37:
                digits = re.match(rb'[0-7]{1,3}', data[at + 1:at + 4])
                assert digits is not None
                out.append(int(digits[0], 8) & 0xFF)
                at += 1 + len(digits[0])
                continue
            elif follow not in (b'\r', b'\n'):
                out.append(follow[0])
            at += 2
            continue
        depth += 1 if byte == 0x28 else -1 if byte == 0x29 else 0
        if depth == 0:
            return bytes(out)
        out.append(byte)
        at += 1
    raise Unread('PDF string cut short')


def _hex(data: bytes, at: int) -> bytes:
    end = data.find(b'>', at)
    if end < 0:
        raise Unread('PDF string cut short')
    digits = re.sub(rb'\s', b'', data[at:end])
    return bytes.fromhex((digits + b'0' * (len(digits) % 2)).decode('ascii'))


# -- Office ----------------------------------------------------------------------------------------------------------

def _zip(data: bytes, found: _Found, depth: int) -> None:
    """Office (OOXML) only: docProps/* read for names; embedded JPEG, PNG, PDF read as themselves; text parts pass
    (the content check reads them); any other part, or any other archive -> not fully checked."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if '[Content_Types].xml' not in archive.namelist():
            found.unchecked('archive')
            return
        if archive.comment:
            found.value('archive comment', archive.comment.decode('latin-1'))
        budget = READ_LIMIT
        for info in archive.infolist():
            if info.is_dir():
                continue
            with archive.open(info) as member:
                content = member.read(budget + 1)
            budget -= len(content)
            if budget < 0:
                raise Unread('archive past the read limit')
            if content.startswith((JPEG, PNG, PDF, *ZIPS)):
                _check(content, found.within(info.filename), depth + 1)
            elif info.filename.startswith('docProps/'):
                label = info.filename if info.filename in FIELDS.docprops else 'docProps'
                found.value(label, content.decode('utf-8', 'replace'))
            elif not _text(content):
                found.unchecked('Office part of unknown type')

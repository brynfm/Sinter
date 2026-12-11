"""j277 Task 11 (spec D19): image metadata. JPEG: segments to the end of image, every scan skipped to its next
marker (progressive files hold several); EXIF (IFD0 chain, EXIF, interop, GPS IFDs; XMP and IPTC tags, M6), XMP,
Photoshop IPTC, comment. PNG: text chunks (ImageMagick raw profiles read as the profile they hold, I1), eXIf. Bytes
after the image (I3): a JPEG chain (MPF, Ultra HDR) read in turn, another known file read as itself, padding passes,
anything else matched for names and not fully checked."""
from __future__ import annotations

import re
import struct

from privacy_metadata_fields import (FIELDS, JPEG, KNOWN, PNG, Found, Unread, inflate, read_part, readings, xmp)

EXIF_HEAD, PHOTOSHOP_HEAD = b'Exif' + bytes(2), b'Photoshop 3.0' + bytes(1)
XMP_HEAD, XMP_EXTENSION = b'http://ns.adobe.com/xap/1.0/' + bytes(1), b'http://ns.adobe.com/xmp/extension/' + bytes(1)
TIFF_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}  # type -> bytes
TEXT_TYPES = (1, 2, 7)  # BYTE (XP* UTF-16), ASCII, UNDEFINED (UserComment)
RATIONAL_TYPES = (5, 10)
SUB_IFDS = {0x8769: 'exif', 0xA005: 'exif', 0x8825: 'gps'}  # pointer tag -> IFD kind
XMP_TAG, IPTC_TAG = 0x02BC, 0x83BB  # EXIF tags holding a whole XMP packet / IPTC-NAA stream, any type (M6)
USER_COMMENT_TAG = 0x9286  # text after an 8-byte charset header: read whole and from byte 8
READINGS = {XMP_TAG: 'xmp', IPTC_TAG: 'iptc', USER_COMMENT_TAG: 'comment'}  # how a value is read; other tags 'text'
IFD_LIMIT = 64  # IFDs per EXIF block; past it -> not fully checked
IPTC_RESOURCE = 0x0404
RAW_PROFILE = 'raw profile type '  # ImageMagick's PNG text keyword prefix
PADDING = b'\x00 \t\r\n'
SCAN_MARKER = re.compile(rb'\xff(?=[^\x00\xd0-\xd7\xff])')  # in scan data: FF 00 stuffing, RSTn, fill bytes skipped


# -- JPEG ------------------------------------------------------------------------------------------------------------

def jpeg(data: bytes, found: Found, depth: int) -> None:
    """One JPEG, then each JPEG appended after it (one label prefix for all), then the bytes after the last."""
    at, image = 0, found
    while True:
        at = _jpeg_image(data, at, image)
        if not data.startswith(JPEG, at):
            after(data[at:], image, depth)
            return
        if image is found:
            image = found.within('appended file')


def _jpeg_image(data: bytes, at: int, found: Found) -> int:
    """Segments from the SOI at `at` to EOI; the index past EOI."""
    at += 2
    while True:
        if at + 2 > len(data) or data[at] != 0xFF:
            raise Unread('JPEG cut short')
        marker = data[at + 1]
        if marker == 0xFF:  # fill byte
            at += 1
            continue
        if marker == 0xD9:  # end of image
            return at + 2
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            at += 2
            continue
        (length,) = struct.unpack('>H', data[at + 2:at + 4])
        if length < 2 or at + 2 + length > len(data):
            raise Unread('JPEG cut short')
        body = data[at + 4:at + 2 + length]
        read_part(found, 'JPEG segment', lambda: _segment(marker, body, found))
        at += 2 + length
        if marker == 0xDA:  # start of scan: entropy-coded data up to the next marker
            scan_end = SCAN_MARKER.search(data, at)
            if scan_end is None:
                raise Unread('JPEG cut short')
            at = scan_end.start()


def _segment(marker: int, body: bytes, found: Found) -> None:
    if marker == 0xE1 and body.startswith(EXIF_HEAD):
        tiff(body[len(EXIF_HEAD):], found)
    elif marker == 0xE1 and body.startswith(XMP_HEAD):
        xmp(body[len(XMP_HEAD):], found)
    elif marker == 0xE1 and body.startswith(XMP_EXTENSION):
        found.unchecked('extended XMP')  # chunks split values: never read as whole
    elif marker == 0xED and body.startswith(PHOTOSHOP_HEAD):
        photoshop(body[len(PHOTOSHOP_HEAD):], found)
    elif marker == 0xFE:
        found.value('JPEG comment', body.decode('latin-1'))


def after(tail: bytes, found: Found, depth: int) -> None:
    """Bytes after an image's end (I3). NULs and line ends (a PDF stream's EOL before `endstream`) are padding."""
    if not tail.strip(PADDING):
        return
    if tail.startswith(KNOWN):
        found.check(tail, 'appended file', depth + 1)
        return
    for text in readings(tail):
        found.value('data after the image', text)
    found.unchecked('data after the image')


# -- EXIF, IPTC ------------------------------------------------------------------------------------------------------

def tiff(data: bytes, found: Found) -> None:
    """IFD0 and its chain, the EXIF, interop and GPS IFDs: GPS tags with a value = location; text tags read. An IFD is
    read once per kind (M1); a value shared by many entries once (M2)."""
    orders = {b'II': '<', b'MM': '>'}
    if data[:2] not in orders:
        raise Unread('EXIF not readable')
    order = orders[data[:2]]
    magic, first = struct.unpack(order + 'HI', data[2:8])
    if magic != 42:
        raise Unread('EXIF not readable')
    queue = [(first, 'ifd')]
    seen: set[tuple[int, str]] = set()  # (offset, kind)
    read: set[tuple[int, int, int | str]] = set()  # (start, size, GPS value type or READINGS kind) already read
    while queue:
        offset, kind = queue.pop()
        if offset == 0 or (offset, kind) in seen:
            continue
        if len(seen) >= IFD_LIMIT:
            raise Unread('EXIF past the IFD limit')
        seen.add((offset, kind))
        (count,) = struct.unpack(order + 'H', data[offset:offset + 2])
        for index in range(count):
            found.budget.part()
            at = offset + 2 + 12 * index
            tag, value_type, number = struct.unpack(order + 'HHI', data[at:at + 8])
            if value_type not in TIFF_SIZES:
                raise Unread('EXIF not readable')
            size = TIFF_SIZES[value_type] * number
            start = at + 8 if size <= 4 else struct.unpack(order + 'I', data[at + 8:at + 12])[0]
            if start + size > len(data):
                raise Unread('EXIF not readable')
            # Seen values skipped before any copy; a first read charged before its copy (N5)
            if tag in SUB_IFDS and kind != 'gps':
                queue.append((struct.unpack(order + 'I', data[start:start + min(size, 4)])[0], SUB_IFDS[tag]))
            elif kind == 'gps':  # a value read once per type
                if tag in FIELDS.gps_no_location or (start, size, value_type) in read:
                    continue
                read.add((start, size, value_type))
                found.budget.match(size)
                if _has_value(data[start:start + size], value_type):
                    found.location('EXIF GPS')
            elif (tag in READINGS or value_type in TEXT_TYPES) and \
                    (key := (start, size, READINGS.get(tag, 'text'))) not in read:
                read.add(key)  # once per way of reading: an XMP tag at a text tag's span is still parsed (N7)
                found.budget.match(size)
                _exif_value(tag, value_type, data[start:start + size], found)
        if kind == 'ifd':
            next_at = offset + 2 + 12 * count
            queue.append((struct.unpack(order + 'I', data[next_at:next_at + 4])[0], 'ifd'))


def _exif_value(tag: int, value_type: int, value: bytes, found: Found) -> None:
    if tag == XMP_TAG:
        read_part(found, 'EXIF XMP', lambda: xmp(value, found))
    elif tag == IPTC_TAG:
        read_part(found, 'EXIF IPTC', lambda: iptc(value, found))
    elif value_type in TEXT_TYPES:
        label = FIELDS.exif.get(tag, f'EXIF tag {tag:#06x}')
        for text in readings(value) + (readings(value[8:]) if tag == USER_COMMENT_TAG else []):
            found.value(label, text)


def _has_value(value: bytes, value_type: int) -> bool:
    if value_type == 2:
        return bool(value.strip(b'\x00 '))
    if value_type in RATIONAL_TYPES:  # any numerator byte (bytes 0-3 of each 8) non-zero; sliced, no Python loop
        return any(value[index::8].strip(b'\x00') for index in range(4))
    return bool(value.strip(b'\x00'))


def photoshop(data: bytes, found: Found) -> None:
    """8BIM resources; 0x0404 = IPTC-IIM."""
    at = 0
    while at < len(data):
        if not data[at:].strip(b'\x00'):
            return
        found.budget.part()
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
            iptc(body, found)
        at += 4 + size + size % 2


def iptc(data: bytes, found: Found) -> None:
    at = 0
    while at < len(data):
        if data[at] != 0x1C:
            if not data[at:].strip(b'\x00'):
                return
            raise Unread('IPTC not readable')
        found.budget.part()
        record, dataset, length = data[at + 1], data[at + 2], struct.unpack('>H', data[at + 3:at + 5])[0]
        if length & 0x8000:
            raise Unread('IPTC extended field')
        value = data[at + 5:at + 5 + length]
        if len(value) != length:
            raise Unread('IPTC not readable')
        label = 'IPTC ' + FIELDS.iptc.get((record, dataset), f'{record}:{dataset}')
        if (record, dataset) in FIELDS.iptc_location and value.strip(b'\x00 '):
            found.location(label)
        for text in readings(value)[:2]:
            found.value(label, text)
        at += 5 + length


# -- PNG -------------------------------------------------------------------------------------------------------------

def png(data: bytes, found: Found, depth: int) -> None:
    at = len(PNG)
    while at < len(data):
        length, kind = struct.unpack('>I4s', data[at:at + 8])
        body = data[at + 8:at + 8 + length]
        if len(body) != length or at + 12 + length > len(data):
            raise Unread('PNG cut short')
        at += 12 + length
        if kind == b'IEND':
            after(data[at:], found, depth)
            return
        if kind in (b'tEXt', b'zTXt', b'iTXt'):
            read_part(found, 'PNG text', lambda: _png_text(kind, body, found))
        elif kind == b'eXIf':
            read_part(found, 'PNG eXIf', lambda: tiff(body, found))
        else:
            found.budget.part()
    raise Unread('PNG cut short')


def _png_text(kind: bytes, body: bytes, found: Found) -> None:
    key, _, rest = body.partition(b'\x00')
    keyword, extra, codec = key.decode('latin-1'), '', 'latin-1'
    if kind == b'tEXt':
        raw = rest
    elif kind == b'zTXt':
        if rest[:1] != b'\x00':
            raise Unread('PNG text compression unknown')
        raw = inflate(rest[1:], found)
    else:  # iTXt: flag, method, language, translated keyword, text (UTF-8)
        flag, method = rest[0], rest[1]
        language, _, rest = rest[2:].partition(b'\x00')
        translated, _, text = rest.partition(b'\x00')
        if flag and method != 0:
            raise Unread('PNG text compression unknown')
        raw, codec = (inflate(text, found) if flag else text), 'utf-8'
        extra = language.decode('latin-1') + '\n' + translated.decode('utf-8', 'replace')
    if keyword == 'XML:com.adobe.xmp':
        xmp(raw, found)
    elif keyword.lower().startswith(RAW_PROFILE):
        _raw_profile(keyword[len(RAW_PROFILE):].lower(), raw, found)
    else:
        label = f'PNG {keyword}' if keyword in FIELDS.png else 'PNG text'
        found.value(label, '\n'.join([keyword, extra, raw.decode(codec, 'replace')]))


def _raw_profile(kind: str, raw: bytes, found: Found) -> None:
    """I1: ImageMagick's `\\n<type>\\n<length>\\n<hex lines>`, read as the profile it holds."""
    fields = raw.split(None, 2)
    try:
        payload = bytes.fromhex(fields[2].decode('ascii')) if len(fields) == 3 else b''
        expected = int(fields[1]) if len(fields) == 3 else -1
    except ValueError as error:
        raise Unread('PNG raw profile not readable') from error
    if len(payload) != expected:
        raise Unread('PNG raw profile not readable')
    if payload.startswith(PHOTOSHOP_HEAD):
        payload = payload[len(PHOTOSHOP_HEAD):]
    if kind == 'exif' or (kind == 'app1' and payload.startswith(EXIF_HEAD)):
        tiff(payload[len(EXIF_HEAD):] if payload.startswith(EXIF_HEAD) else payload, found)
    elif kind == 'xmp' or (kind == 'app1' and payload.startswith(XMP_HEAD)):
        xmp(payload[len(XMP_HEAD):] if payload.startswith(XMP_HEAD) else payload, found)
    elif kind in ('iptc', '8bim'):
        (photoshop if payload.startswith(b'8BIM') else iptc)(payload, found)
    else:
        found.unchecked('PNG raw profile of unknown type')

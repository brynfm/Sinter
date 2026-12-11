"""j277 Task 11 (spec D19; plan P3, PF9): one blob's metadata at `publish --repo`. Refused: a location field (EXIF GPS,
XMP and IPTC location, FIELDS) with a value; any metadata value holding a listed name or run-time term (D4: the
publish Matcher, P16). Readers: privacy_metadata_image (JPEG, EXIF, IPTC, PNG), privacy_metadata_pdf, Office zips
here (docProps/*, embedded files); XMP sidecars and SVG metadata (text blobs) for location. Tool names and dates pass
unless named. Unknown binary, other archives, gzip, any part left unread (parse error, unknown filter, encryption,
nesting, data after the image, work past a bound) -> not fully checked: refused unless allowed (`--allow-binary`,
privacy.json `allow.binaries`). A location is cleared only by `allow.binaries` (D19 "or allow": the config, behind
--config-changed); a listed name never (D11). Fail closed: a parse error inside a known format is never a pass. Stdlib
only. A reason holds fixed labels and the masked path: never a field's value, a file-supplied key or a list entry."""
from __future__ import annotations

import io
import re
import sys
import zipfile
from collections.abc import Mapping, Sequence

from outside_hook_privacy import matches
from privacy_metadata_fields import (FIELDS, GZIP, JPEG, KNOWN, LOCATION, PDF, PNG, ZIPS, Budget, Found, Unread,
                                     decode_text, is_text, xml_value, xmp_location)
from privacy_metadata_image import jpeg, png
from privacy_metadata_pdf import pdf
from privacy_scan import Matcher, mask_path

# Work bounds per blob, nested files included (review M2); past one -> not fully checked.
READ_LIMIT = 64 * 1024 * 1024  # bytes unpacked (inflate, zip members)
MATCH_LIMIT = 32 * 1024 * 1024  # characters of metadata text matched or parsed
PART_LIMIT = 200_000  # segments, chunks, IFD entries, datasets, PDF strings and streams, zip members
SIDECAR_MARKS = (b'adobe:ns:meta', b'<x:xmpmeta', b'<metadata')  # text worth reading for location (M7)


def refusals(path: str, data: bytes, matcher: Matcher, *, allowed: bool = False, location_allowed: bool = False,
             names: Sequence[str] | None = None, terms: Mapping[str, Sequence[str]] | None = None) -> list[str]:
    """`<path>: metadata <label>: location|private name|run-time term (<kind>)` per finding (location left out when
    `location_allowed`: allow.binaries), then `<path>: metadata not fully checked (<why>)` unless `allowed`
    (--allow-binary, allow.binaries, or already on the shared tip). `names`, `terms` (kind -> entry texts, as C2's
    lists): which matcher entries are names and which run-time terms (M8); no `names` = every hit a name. Masked."""
    found = Found(matcher, Budget(READ_LIMIT, MATCH_LIMIT, PART_LIMIT), _check,
                  None if names is None else frozenset(names),
                  {kind: frozenset(values) for kind, values in (terms or {}).items()})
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


def _check(data: bytes, found: Found, depth: int) -> None:
    readers = ((JPEG, 'JPEG', jpeg), (PNG, 'PNG', png), (PDF, 'PDF', pdf), (ZIPS, 'archive', _zip))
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
    elif not is_text(data):
        found.unchecked('unknown binary type')
    elif data.startswith((b'\xff\xfe', b'\xfe\xff')) or any(mark in data for mark in SIDECAR_MARKS):
        _text_blob(data, found)


def _text_blob(data: bytes, found: Found) -> None:
    """M7: an XMP sidecar (`photo.jpg.xmp`) or an SVG's <metadata>: location only (C2 reads a text blob's names)."""
    text = decode_text(data)
    if 'adobe:ns:meta' in text or '<x:xmpmeta' in text or ('<svg' in text and '<metadata' in text):
        try:
            xmp_location(text, found)
        except Unread as error:
            found.unchecked(str(error))


def _zip(data: bytes, found: Found, depth: int) -> None:
    """Office (OOXML) only: docProps/* read for names; embedded JPEG, PNG, PDF, zip read as themselves; text parts
    pass (the content check reads them); any other part, or any other archive -> not fully checked. One read budget
    for the zip and every file inside it (M2)."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if '[Content_Types].xml' not in archive.namelist():
            found.unchecked('archive')
            return
        if archive.comment:
            found.value('archive comment', archive.comment.decode('latin-1'))
        for info in archive.infolist():
            if info.is_dir():
                continue
            found.budget.part()
            with archive.open(info) as member:
                content = member.read(max(found.budget.unpacked, 0) + 1)
            found.budget.unpack(len(content))
            if content.startswith(KNOWN):
                found.check(content, info.filename, depth + 1)
            elif info.filename.startswith('docProps/'):
                label = info.filename if info.filename in FIELDS.docprops else 'docProps'
                xml_value(found, label, content.decode('utf-8', 'replace'))
            elif not is_text(content):
                found.unchecked('Office part of unknown type')

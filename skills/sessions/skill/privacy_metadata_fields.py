"""j277 Task 11 (spec D19; plan P3): what the metadata readers share. The D19 field table; one blob's findings and its
work bounds (review M2: past a bound -> not fully checked, never a hang); XMP, which every format carries (UTF-8/16/32
packets, M4; one linear pass over the tags); text decoding. Readers: privacy_metadata_image, privacy_metadata_pdf;
privacy_metadata ties them together. Stdlib only."""
from __future__ import annotations

import dataclasses
import html
import re
import zlib
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field

from privacy_scan import Matcher

LOCATION, NAME = 'location', 'private name'
JPEG, PNG, PDF = b'\xff\xd8\xff', b'\x89PNG\r\n\x1a\n', b'%PDF-'
ZIPS, GZIP = (b'PK\x03\x04', b'PK\x05\x06'), b'\x1f\x8b'
KNOWN = (JPEG, PNG, PDF, *ZIPS)  # files a reader reads as themselves, wherever found
BOMS = ((b'\x00\x00\xfe\xff', 'utf-32-be'), (b'\xff\xfe\x00\x00', 'utf-32-le'), (b'\xfe\xff', 'utf-16-be'),
        (b'\xff\xfe', 'utf-16-le'), (b'\xef\xbb\xbf', 'utf-8'))  # utf-32-le before utf-16-le: same first bytes
WIDE_CODECS = (('utf-32-be', 4), ('utf-32-le', 4), ('utf-16-be', 2), ('utf-16-le', 2), ('utf-8', 1))
XMP_MARKERS = ('<?xpacket', '<x:xmpmeta')


@dataclass(frozen=True)
class FieldTable:
    """D19 field table (plan P3): named fields read for listed names, and the fields counted as location."""
    exif: Mapping[int, str]  # tag -> label; other text tags read too, labelled by number
    gps_no_location: frozenset[int]  # GPS IFD tags holding no location; every other GPS tag with a value is one
    xmp_location: frozenset[str]  # XMP property local names
    iptc: Mapping[tuple[int, int], str]  # (record, dataset) -> label
    iptc_location: frozenset[tuple[int, int]]
    pdf: frozenset[str]  # info dict keys shown by name; other strings read, shown as `PDF string`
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
# A tag: name right after `<` (one run, prefix split after: N1), then attribute text to `>`, quoted values skipped
# whole (N6). Neither can pass the next `<`: each try ends there, so a scan is linear on hostile input.
XMP_NAME = re.compile(r'(/?)([\w.:-]+)')
XMP_TAG_REST = re.compile(r'(?:[^<>"\']|"[^"<]*"|\'[^\'<]*\')*>')
XMP_ATTRIBUTE_NAME = rf'(?<=\s)(?:[\w.-]+:)?(?:{"|".join(sorted(FIELDS.xmp_location))})\s*='
XMP_ATTRIBUTE = re.compile(XMP_ATTRIBUTE_NAME + r'\s*(?:"([^"]*)"|\'([^\']*)\')')
XMP_LOCATION_NAMED = re.compile(XMP_ATTRIBUTE_NAME)
XMP_QUOTED = re.compile(r'"[^"]*"|\'[^\']*\'')


class Unread(Exception):
    """A part of a known format no check could read: not fully checked."""


class OverLimit(Unread):
    """Past a work bound (M2): reading the blob stops, not fully checked."""


@dataclass
class Budget:
    """One blob's work bounds, nested files included (privacy_metadata READ_LIMIT, MATCH_LIMIT, PART_LIMIT)."""
    unpacked: int  # bytes left to inflate or unzip
    matched: int  # characters left to match or parse
    parts: int  # segments, chunks, IFD entries, datasets, PDF strings and streams, zip members left

    def unpack(self, size: int) -> None:
        self.unpacked -= size
        if self.unpacked < 0:
            raise OverLimit('unpacked data past the read limit')

    def match(self, size: int) -> None:
        self.matched -= size
        if self.matched < 0:
            raise OverLimit('metadata text past the read limit')

    def part(self) -> None:
        self.parts -= 1
        if self.parts < 0:
            raise OverLimit('more parts than the read limit')


@dataclass
class Found:
    """What one blob yields: (label, kind) reasons, unread parts. `within` shares them (and the budget) with a
    `<member> ` label prefix; `check` reads a file found inside (privacy_metadata._check)."""
    matcher: Matcher
    budget: Budget
    nested: Callable[[bytes, Found, int], None]
    names: frozenset[str] | None = None  # entry texts that are names; None = every hit is a name
    terms: Mapping[str, frozenset[str]] = field(default_factory=dict)  # run-time term kind -> entry texts (M8)
    reasons: dict[tuple[str, str], None] = field(default_factory=dict)  # first seen first
    unread: list[str] = field(default_factory=list)
    prefix: str = ''

    def value(self, label: str, text: str) -> None:
        """A field's text through the D4 matcher: `private name` and/or `run-time term (<kind>)`, as C2 labels them."""
        self.budget.match(len(text))
        hit = {entry.text for entry in self.matcher.hits(text.replace('\x00', ' '))}
        if not hit:
            return
        kinds = [f'run-time term ({kind})' for kind, values in self.terms.items() if not hit.isdisjoint(values)]
        if self.names is None or not hit.isdisjoint(self.names) or not kinds:
            kinds.insert(0, NAME)
        for kind in kinds:
            self.reasons[(self.prefix + label, kind)] = None

    def location(self, label: str) -> None:
        self.reasons[(self.prefix + label, LOCATION)] = None

    def unchecked(self, why: str) -> None:
        self.unread.append(why)

    def within(self, member: str) -> Found:
        return dataclasses.replace(self, prefix=f'{self.prefix}{member} ')  # same reasons, unread, budget

    def check(self, data: bytes, member: str, depth: int) -> None:
        self.nested(data, self.within(member), depth)


def read_part(found: Found, name: str, read: Callable[[], None]) -> None:
    """One framed part (JPEG segment, PNG chunk, PDF stream, EXIF-held XMP or IPTC): a parse error inside marks the
    blob not fully checked and reading goes on with the next part; past a bound everything stops."""
    found.budget.part()
    try:
        read()
    except OverLimit:
        raise
    except Exception as error:  # Unread, struct.error, zlib.error, ValueError...: fail closed, never a pass
        found.unchecked(str(error) if isinstance(error, Unread) else f'{name} not readable')


def is_text(data: bytes) -> bool:
    if data.startswith((b'\xff\xfe', b'\xfe\xff', b'\xef\xbb\xbf')):
        return True
    try:
        data.decode('utf-8')
    except UnicodeDecodeError:
        return False
    return b'\x00' not in data


def decode_text(data: bytes) -> str:
    """A text blob's text: by its BOM, else UTF-8."""
    for bom, codec in BOMS:
        if data.startswith(bom):
            return data[len(bom):].decode(codec, 'replace')
    return data.decode('utf-8', 'replace')


def readings(value: bytes) -> list[str]:
    """A raw value's text forms: Latin-1, UTF-8, and UTF-16 both ways when even (EXIF XP*, UserComment UNICODE)."""
    texts = [value.decode('latin-1'), value.decode('utf-8', 'replace')]
    if len(value) % 2 == 0:
        texts += [value.decode('utf-16-le', 'replace'), value.decode('utf-16-be', 'replace')]
    return texts


def inflate(data: bytes, found: Found) -> bytes:
    """zlib data, its output charged to the blob's unpack budget."""
    room = found.budget.unpacked
    if room <= 0:  # max_length 0 = no limit
        raise OverLimit('unpacked data past the read limit')
    inflater = zlib.decompressobj()
    out = inflater.decompress(data, room + 1)
    found.budget.unpack(len(out))
    if inflater.unconsumed_tail or not inflater.eof:
        raise Unread('compressed part cut short')
    return out


def xml_value(found: Found, label: str, text: str) -> None:
    """XML text matched as written and with character references decoded (`&#80;` = P, M4)."""
    found.value(label, text)
    if '&' in text:
        decoded = html.unescape(text)
        if decoded != text:
            found.value(label, decoded)


def xmp_text(data: bytes) -> str:
    """An XMP packet's text (M4): codec by BOM, else by where NULs sit around `<?xpacket` / `<x:xmpmeta`; NUL-free =
    UTF-8; else not readable."""
    for bom, codec in BOMS:
        if data.startswith(bom):
            return data[len(bom):].decode(codec, 'replace')
    if b'\x00' not in data:
        return data.decode('utf-8', 'replace')
    for codec, width in WIDE_CODECS:
        at = min((spot for spot in (data.find(marker.encode(codec)) for marker in XMP_MARKERS) if spot >= 0),
                 default=-1)
        if at >= 0:
            return data[at % width:].decode(codec, 'replace')
    raise Unread('XMP encoding unknown')


def xmp(data: bytes, found: Found) -> None:
    """An XMP packet: its whole text matched for names; a location property with a value = location."""
    text = xmp_text(data)
    xml_value(found, 'XMP', text)
    xmp_location(text, found)


def xmp_location(text: str, found: Found) -> None:
    """A FIELDS.xmp_location property with a value, as attribute or element. One pass over the tags (M2): an element
    has a value when non-blank text sits between its open and close tags; an unclosed one has none."""
    found.budget.match(len(text))
    opened: dict[str, list[int]] = {}  # local name -> text-run count at each open tag
    runs, end = 0, 0
    for start, tag_end, closing, local, rest, attributes, strict, cut in _tags(text):
        if not text[end:start].isspace() and start > end:
            runs += 1
        end = tag_end
        if cut:
            found.unchecked('XMP tag not readable')  # a quoted value cut at `<`: the attributes after it unread (P1)
        elif not closing and any((double or single).strip()
                               for double, single in XMP_ATTRIBUTE.findall(' ' + attributes)):
            found.location('XMP')
        elif not closing and not strict and XMP_LOCATION_NAMED.search(' ' + attributes):
            found.unchecked('XMP tag not readable')  # a location attribute whose value no scan reads (P1)
        if local not in FIELDS.xmp_location:
            continue
        if closing:
            starts = opened.get(local)
            if starts and runs > starts.pop():
                found.location('XMP')
        elif not rest.rstrip().endswith('/'):
            opened.setdefault(local, []).append(runs)


def _tags(text: str) -> Iterator[tuple[int, int, str, str, str, str, bool, bool]]:
    """(start, end, close mark, local name, attribute text, text read for location attributes, strict, cut) per tag;
    `<` not opening a tag is skipped. A tag the strict scan fails (unbalanced quote, `<` in a value: P1) ends at its
    first `>`, as a lenient reader takes it; its location attributes are read from all its text up to the next `<`.
    Each lenient tag stops at the next `<`: the scan stays linear. `cut` = no `>` before that `<` and a quote still
    open there: a value holding `<` (never valid XML) whose tag a lenient reader reads on, unread here."""
    at = 0
    while (start := text.find('<', at)) >= 0:
        at = start + 1
        name = XMP_NAME.match(text, at)
        if name is None:
            continue
        local = name[2].rpartition(':')[2]
        rest = XMP_TAG_REST.match(text, name.end())
        if rest is not None:
            at = rest.end()
            attributes = text[name.end():at - 1]
            yield start, at, name[1], local, attributes, attributes, True, False
            continue
        span_end = text.find('<', name.end())
        span_end = len(text) if span_end < 0 else span_end
        close = text.find('>', name.end(), span_end)
        at = span_end
        if close < 0:  # no `>`: not a tag (its text stays a text run), only its location attributes read
            span = text[name.end():span_end]
            cut = span_end < len(text) and any(quote in XMP_QUOTED.sub('', span) for quote in '"\'')
            yield start, start, '', '', '', span, False, cut
            continue
        yield start, close + 1, name[1], local, text[name.end():close], text[name.end():span_end], False, False

"""j277 Task 11 (spec D19; plan P3, PF9): metadata at `publish --repo`. A binary's location (EXIF GPS, XMP, IPTC) with a
value, or any metadata value holding a listed name, is refused; unknown or compressed binaries count as not fully
checked unless allowed (`--allow-binary`, privacy.json `allow.binaries`). Fixtures built here as bytes; repos and
remotes under tmp only; names invented."""
from __future__ import annotations

import base64
import gzip
import io
import json
import struct
import subprocess
import time
import zipfile
import zlib
from pathlib import Path

import pytest

from sinterlib import publish
from sinterlib import publish_checks as checks
from test_publish_repo import (USER_NAME, commit, first_publish, heads, lists, make_project,  # noqa: F401 (lists,
                               privacy_config, role_allowed)  # role_allowed: autouse: names lists, role allowed)

ROOT = Path(__file__).resolve().parent.parent
XMP_NAMESPACE = b'http://ns.adobe.com/xap/1.0/' + bytes(1)


def metadata():
    return checks._metadata()


def matcher(*names):
    return checks._scanner().matcher_of(list(names or [USER_NAME]))


def refusals(data, path='files/item.bin', allowed=False, names=()):
    return metadata().refusals(path, data, matcher(*names), allowed=allowed)


def text_of(lines):
    return '\n'.join(lines)


# -- fixtures as bytes -----------------------------------------------------------------------------------------------

def tiff(gps=True, artist=None):
    """Little-endian TIFF: IFD0 (Artist when given, GPS pointer when `gps`), a GPS IFD with latitude 51 30 0 N."""
    entries = ([(0x013B, 2, artist + bytes(1))] if artist is not None else [])
    count = len(entries) + (1 if gps else 0)
    gps_at = 8 + 2 + 12 * count + 4
    data_at = gps_at + 2 + 2 * 12 + 4
    pool = b''
    body = b''
    for tag, kind, value in entries:  # values past 4 bytes go after the GPS block
        if len(value) <= 4:
            body += struct.pack('<HHI', tag, kind, len(value)) + value.ljust(4, bytes(1))
        else:
            body += struct.pack('<HHII', tag, kind, len(value), (data_at + 24 if gps else gps_at) + len(pool))
            pool += value
    if gps:
        body += struct.pack('<HHII', 0x8825, 4, 1, gps_at)
    ifd0 = struct.pack('<H', count) + body + struct.pack('<I', 0)
    gps_ifd = (struct.pack('<H', 2) + struct.pack('<HHI', 1, 2, 2) + b'N' + bytes(3)
               + struct.pack('<HHII', 2, 5, 3, data_at) + struct.pack('<I', 0)) if gps else b''
    values = struct.pack('<6I', 51, 1, 30, 1, 0, 1)
    head = b'II' + struct.pack('<HI', 42, 8)
    if not gps:
        return head + ifd0 + pool
    return head + ifd0 + gps_ifd + values + pool


def jpeg(*segments):
    out = b'\xff\xd8'
    for marker, body in segments:
        out += bytes([0xFF, marker]) + struct.pack('>H', len(body) + 2) + body
    return out + b'\xff\xda' + struct.pack('>H', 8) + b'\x01\x01\x00\x00\x3f\x00' + bytes(16) + b'\xff\xd9'


def png(*chunks):
    out = b'\x89PNG\r\n\x1a\n'
    for kind, body in (((b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 0, 0, 0, 0)),) + chunks
                       + ((b'IDAT', zlib.compress(b'\x00\x00')), (b'IEND', b''))):
        out += struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
    return out


def pdf(info, extra=b''):
    return (b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n'
            b'2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n3 0 obj\n' + info + b'\nendobj\n' + extra
            + b'trailer\n<< /Root 1 0 R /Info 3 0 R >>\n%%EOF\n')


def object_stream(content, filters=b'/FlateDecode'):
    packed = zlib.compress(content) if filters == b'/FlateDecode' else content
    return (b'4 0 obj\n<< /Type /ObjStm /N 1 /First 4 /Filter ' + filters + b' /Length '
            + str(len(packed)).encode() + b' >>\nstream\n' + packed + b'\nendstream\nendobj\n')


def docx(creator):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types/>')
        archive.writestr('word/document.xml', '<w:document><w:body><w:p/></w:body></w:document>')
        archive.writestr('docProps/core.xml', '<cp:coreProperties xmlns:dc="http://purl.org/dc/elements/1.1/">'
                                              f'<dc:creator>{creator}</dc:creator>'
                                              '<dcterms:created>2026-12-01T09:00:00Z</dcterms:created>'
                                              '</cp:coreProperties>')
        archive.writestr('docProps/app.xml', '<Properties><Application>Fixture Writer</Application></Properties>')
    return buffer.getvalue()


def office(members):
    """An OOXML zip holding `members` (name -> bytes) beside its content types."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types/>')
        for name, content in members.items():
            archive.writestr(name, content)
    return buffer.getvalue()


EXIF = b'Exif' + bytes(2)
LISTED = USER_NAME.encode()


def ifd(entries, next_at=0):
    """One little-endian IFD: (tag, type, count, 4 value-or-offset bytes) per entry."""
    out = struct.pack('<H', len(entries))
    for tag, kind, count, value in entries:
        out += struct.pack('<HHI', tag, kind, count) + value
    return out + struct.pack('<I', next_at)


def tiff_with(entries, pool):
    """TIFF whose IFD0 holds `entries`; `pool` starts right after IFD0 (offsets from `pool_at(len(entries))`)."""
    return b'II' + struct.pack('<HI', 42, 8) + ifd(entries) + pool


def pool_at(count):
    return 8 + 2 + 12 * count + 4


def gps_jpeg():
    return jpeg((0xE1, EXIF + tiff()))


def pdf_stream(number, entries, content):
    return (f'{number} 0 obj\n<< '.encode() + entries + f' /Length {len(content)} >>\nstream\n'.encode() + content
            + b'\nendstream\nendobj\n')


def raw_profile(kind, payload):
    """ImageMagick's PNG text body for a profile: type, length, hex lines."""
    digits = payload.hex()
    lines = '\n'.join(digits[at:at + 72] for at in range(0, len(digits), 72))
    return f'\n{kind}\n{len(payload):8d}\n{lines}\n'.encode()


def unchecked(lines):
    return any('not fully checked' in line for line in lines)


def xmp_of(body):
    return b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description>' + body + b'</rdf:Description></rdf:RDF></x:xmpmeta>'


# -- the field checks ------------------------------------------------------------------------------------------------

def test_jpeg_with_gps_refused(tmp_path):
    lines = refusals(jpeg((0xE1, b'Exif' + bytes(2) + tiff())), 'photos/trip.jpg')
    assert any('photos/trip.jpg' in line and 'EXIF GPS' in line and 'location' in line for line in lines), lines
    assert '51' not in text_of(lines)  # never a field's value
    assert refusals(jpeg((0xE1, b'Exif' + bytes(2) + tiff())), allowed=True)  # allow never clears a location
    xmp = XMP_NAMESPACE + (b'<x:xmpmeta><rdf:RDF><rdf:Description exif:GPSLongitude="0,7.5W">'
                           b'<photoshop:City>Fernhollow</photoshop:City></rdf:Description></rdf:RDF></x:xmpmeta>')
    lines = refusals(jpeg((0xE1, xmp)))
    assert any('XMP' in line and 'location' in line for line in lines), lines
    assert 'Fernhollow' not in text_of(lines)


def test_jpeg_without_location_passes_and_listed_artist_refused():
    assert refusals(jpeg((0xE1, b'Exif' + bytes(2) + tiff(gps=False, artist=b'Pat Unlisted')))) == []
    lines = refusals(jpeg((0xE1, b'Exif' + bytes(2) + tiff(gps=False, artist=USER_NAME.encode()))))
    assert any('Artist' in line and 'private name' in line for line in lines), lines
    assert USER_NAME not in text_of(lines)
    empty = XMP_NAMESPACE + b'<x:xmpmeta><rdf:Description exif:GPSLatitude=""><photoshop:City/></rdf:Description>'
    assert refusals(jpeg((0xE1, empty + b'</x:xmpmeta>'))) == []  # a location field without a value passes


def test_jpeg_with_gps_refused_at_publish_repo(tmp_path):
    project = make_project(tmp_path)
    (project.root / 'photos').mkdir()
    (project.root / 'photos' / 'trip.jpg').write_bytes(jpeg((0xE1, b'Exif' + bytes(2) + tiff())))
    commit(project.root)
    code, lines = first_publish(project, apply=True, allow_binary=['photos/trip.jpg'])
    assert code == 1, lines
    assert any('photos/trip.jpg' in line and 'location' in line for line in lines), lines
    assert heads(project) == {}


def test_data_uri_image_read_like_a_binary_at_publish_repo(tmp_path):
    """M3: an image inline as a data: URI in a text file gets the D19 reading a binary file gets."""
    project = make_project(tmp_path)
    inline = base64.b64encode(gps_jpeg()).decode()
    (project.root / 'page.html').write_text(f'<p>trip</p><img src="data:image/jpeg;base64,{inline}">', encoding='utf-8')
    commit(project.root)
    code, lines = first_publish(project, apply=True)
    assert code == 1, lines
    assert any('page.html:1 (data: URI)' in line and 'location' in line for line in lines), lines
    assert heads(project) == {}


def test_location_cleared_by_config_allow_only():
    """Lead ruling on D19 'Fix: ... or allow': config allow.binaries clears a location; the --allow-binary flag clears
    only `not fully checked`; a listed name is never cleared (D11)."""
    gps = jpeg((0xE1, b'Exif' + bytes(2) + tiff()))
    named = jpeg((0xE1, b'Exif' + bytes(2) + tiff(gps=False, artist=USER_NAME.encode())))
    assert metadata().refusals('p.jpg', gps, matcher(), allowed=True, location_allowed=True) == []
    assert any('location' in line for line in metadata().refusals('p.jpg', gps, matcher(), allowed=True))
    lines = metadata().refusals('p.jpg', named, matcher(), allowed=True, location_allowed=True)
    assert any('private name' in line for line in lines), lines


def test_config_allow_binaries_clears_location_at_publish_repo(tmp_path):
    data = privacy_config(allow={'emails': [], 'binaries': ['photos/'], 'paths': []})
    project = make_project(tmp_path / 'one', data)
    (project.root / 'photos').mkdir()
    (project.root / 'photos' / 'trip.jpg').write_bytes(jpeg((0xE1, b'Exif' + bytes(2) + tiff())))
    commit(project.root)
    code, lines = first_publish(project, apply=True)
    assert code == 0, lines
    named = make_project(tmp_path / 'two', data)
    (named.root / 'photos').mkdir()
    (named.root / 'photos' / 'me.jpg').write_bytes(
        jpeg((0xE1, b'Exif' + bytes(2) + tiff(artist=USER_NAME.encode()))))
    commit(named.root)
    code, lines = first_publish(named, apply=True)
    assert code == 1 and any('photos/me.jpg' in line and 'private name' in line for line in lines), lines
    assert not any('photos/me.jpg' in line and 'location' in line for line in lines), lines
    assert heads(named) == {}


def test_pdf_producer_and_dates_pass():
    info = (b"<< /Producer (Fixture PDF Writer 2.1) /Creator (Writer) /CreationDate (D:20261201093000+00'00') "
            b'/ModDate <443A3230323631323032> >>')
    assert refusals(pdf(info)) == []
    lines = refusals(pdf(b'<< /Producer (Writer) /Author (' + USER_NAME.encode() + b') >>'))
    assert any('PDF Author' in line and 'private name' in line for line in lines), lines
    assert USER_NAME not in text_of(lines)
    packed = object_stream(b'3 0 << /Author (' + USER_NAME.encode() + b') >>')  # Info inside a Flate object stream
    assert any('private name' in line for line in refusals(pdf(b'<< >>', packed))), refusals(pdf(b'<< >>', packed))


def test_docx_unlisted_creator_passes():
    assert refusals(docx('Pat Unlisted'), 'docs/report.docx') == []


def test_docx_listed_creator_refused():
    lines = refusals(docx(USER_NAME), 'docs/report.docx')
    assert any('docProps/core.xml' in line and 'private name' in line for line in lines), lines
    assert USER_NAME not in text_of(lines)


def test_png_text_listed_refused():
    assert refusals(png((b'tEXt', b'Author' + bytes(1) + b'Pat Unlisted'))) == []
    for chunk in ((b'tEXt', b'Author' + bytes(1) + USER_NAME.encode()),
                  (b'zTXt', b'Comment' + bytes(2) + zlib.compress(b'by ' + USER_NAME.encode())),
                  (b'iTXt', b'Title' + bytes([0, 1, 0]) + b'en' + bytes(2) + zlib.compress(USER_NAME.encode()))):
        lines = refusals(png(chunk))
        assert any(line.endswith('private name') for line in lines), (chunk[0], lines)
        assert USER_NAME not in text_of(lines)


def test_compressed_only_not_fully_checked():
    for data in (gzip.compress(b'plain words\n'), bytes([0, 1, 2, 250, 251]) * 8,
                 pdf(b'<< >>', object_stream(b'3 0 << /Author (x) >>', b'/LZWDecode')),
                 jpeg((0xE1, b'Exif' + bytes(2) + b'II' + struct.pack('<HI', 42, 9999)))):  # IFD past the end
        lines = refusals(data, 'files/blob.gz')
        assert any('not fully checked' in line and '--allow-binary' in line for line in lines), lines
        assert refusals(data, 'files/blob.gz', allowed=True) == []
    assert refusals(b'plain text, nothing binary\n') == []


def test_config_allow_binaries_clears_not_fully_checked(tmp_path):
    blob = bytes([0, 1, 2, 250, 251]) * 8
    project = make_project(tmp_path / 'one', files={})
    (project.root / 'assets').mkdir()
    (project.root / 'assets' / 'blob.bin').write_bytes(blob)
    commit(project.root)
    code, lines = first_publish(project, apply=True)
    assert code == 1 and any('assets/blob.bin' in line and 'not fully checked' in line for line in lines), lines
    data = privacy_config(allow={'emails': [], 'binaries': ['assets/'], 'paths': []})
    allowed = make_project(tmp_path / 'two', data)
    (allowed.root / 'assets').mkdir()
    (allowed.root / 'assets' / 'blob.bin').write_bytes(blob)
    commit(allowed.root)
    code, lines = first_publish(allowed, apply=True)
    assert code == 0, lines


def test_sinter_publish_reads_no_metadata(monkeypatch, tmp_path):
    """PF9: content_clean without `metadata` never loads privacy_metadata (Sinter's own publish path)."""
    def refused():
        raise AssertionError('privacy_metadata loaded outside --repo')
    monkeypatch.setattr(checks, '_metadata', refused)
    o = committed_repo(tmp_path, {'pic.bin': jpeg((0xE1, b'Exif' + bytes(2) + tiff()))})
    c2, _ = checks.content_clean(o, [USER_NAME], [], ['pic.bin'])
    assert not any('location' in line for line in c2), c2


METADATA_MODULES = ('privacy_metadata.py', 'privacy_metadata_fields.py', 'privacy_metadata_image.py',
                    'privacy_metadata_pdf.py')  # a new metadata module -> add it here


def test_metadata_module_in_check_files():
    skill = ROOT / 'skills' / 'sessions' / 'skill'
    assert sorted(path.name for path in skill.glob('privacy_metadata*.py')) == sorted(METADATA_MODULES)
    targets = json.loads((ROOT / '.claude' / 'tests.json').read_text(encoding='utf-8'))['targets']
    target = next(target for target in targets if target['name'] == 'publish')
    for name in METADATA_MODULES:
        module = f'skills/sessions/skill/{name}'
        assert module in publish.CHECK_FILES and module in target['paths'], module
    assert 'tests/test_publish_metadata.py' in target['command']


@pytest.mark.parametrize('pattern, path, allowed', [('assets/', 'assets/a/b.bin', True), ('*.bin', 'x/y.bin', True),
                                                    ('/x.bin', 'y/x.bin', False), ('[', 'x.bin', False)])
def test_allowed_patterns(pattern, path, allowed):
    assert metadata().allowed(path, [pattern]) is allowed


# -- fix round 1: whatever a reader does not read is not fully checked (review-t11 I1-I3, M1-M9) ----------------------

def raw_png(kind, payload):
    return png((b'zTXt', f'Raw profile type {kind}'.encode() + bytes(2) + zlib.compress(raw_profile(kind, payload))))


IPTC_CITY = b'\x1c\x02\x5a' + struct.pack('>H', 10) + b'Fernhollow'


def test_png_raw_profile_exif_read_as_exif():
    lines = refusals(raw_png('exif', EXIF + tiff()))
    assert any('EXIF GPS' in line and 'location' in line for line in lines), lines
    assert refusals(raw_png('exif', EXIF + tiff(gps=False, artist=b'Pat Unlisted'))) == []


def test_png_raw_profile_xmp_iptc_read():
    lines = refusals(raw_png('xmp', xmp_of(b'<dc:creator>' + LISTED + b'</dc:creator>')))
    assert any('XMP' in line and 'private name' in line for line in lines), lines
    for kind, payload in (('iptc', IPTC_CITY), ('8bim', b'8BIM\x04\x04' + bytes(2) + struct.pack('>I', 15) + IPTC_CITY)):
        lines = refusals(raw_png(kind, payload))
        assert any('IPTC City' in line and 'location' in line for line in lines), (kind, lines)


def test_png_raw_profile_unreadable_not_fully_checked():
    for body in (b'\nexif\n       2\nzz\n', b'\nexif\n      99\n00ff\n'):  # bad hex; length not as said
        assert unchecked(refusals(png((b'zTXt', b'Raw profile type exif' + bytes(2) + zlib.compress(body))))), body
    assert unchecked(refusals(raw_png('icc', bytes(40))))  # a type no reader knows


def test_pdf_embedded_file_read():
    named = b'<meta><dc:creator>' + LISTED + b'</dc:creator></meta>'
    for entries, content in ((b'/Type /EmbeddedFile /Filter /FlateDecode', zlib.compress(named)),
                             (b'/Type /EmbeddedFile /Filter /ASCIIHexDecode', named.hex().encode() + b'>')):
        lines = refusals(pdf(b'<< >>', pdf_stream(5, entries, content)))
        assert any('private name' in line for line in lines) and not unchecked(lines), (entries, lines)
    lines = refusals(pdf(b'<< >>', pdf_stream(5, b'/Type /EmbeddedFile /Filter /FlateDecode', zlib.compress(gps_jpeg()))))
    assert any('location' in line for line in lines), lines


def test_pdf_image_under_filter_chain_read():
    image = b'/Type /XObject /Subtype /Image /Filter [/FlateDecode /DCTDecode]'
    lines = refusals(pdf(b'<< >>', pdf_stream(6, image, zlib.compress(gps_jpeg()))))
    assert any('EXIF GPS' in line and 'location' in line for line in lines), lines
    page = pdf_stream(8, b'/Filter /FlateDecode', zlib.compress(b'BT (page text) Tj ET'))  # page content: not metadata
    assert refusals(pdf(b'<< >>', page)) == []


def test_pdf_stream_no_reader_decodes_not_fully_checked():
    for entries in (b'/Type /EmbeddedFile /Filter /LZWDecode', b'/Subtype /Image /Filter [/LZWDecode /DCTDecode]',
                    b'/Subtype /Image /Filter /JPXDecode'):
        assert unchecked(refusals(pdf(b'<< >>', pdf_stream(7, entries, b'opaque bytes')))), entries


def test_file_after_the_image_read():
    for image in (jpeg(), png()):
        lines = refusals(image + gps_jpeg())
        assert any('EXIF GPS' in line and 'location' in line for line in lines), lines
    lines = refusals(jpeg() + jpeg() + gps_jpeg())  # MPF / Ultra HDR: several images in turn
    assert any('EXIF GPS' in line for line in lines) and not unchecked(lines), lines


def test_other_data_after_the_image_not_fully_checked():
    for image in (jpeg(), png()):
        assert unchecked(refusals(image + b'MotionPhoto_Data' + bytes(64)))
        lines = refusals(image + b'udta by ' + LISTED + bytes(8))
        assert any('private name' in line for line in lines), lines
        assert refusals(image + bytes(32)) == []  # padding


def test_progressive_jpeg_scans_read_to_the_end():
    scan = b'\xff\xda' + struct.pack('>H', 8) + b'\x01\x01\x00\x00\x3f\x00'
    table = b'\xff\xc4' + struct.pack('>H', 4) + bytes(2)
    progressive = b'\xff\xd8' + scan + b'\x12\xff\x00\x34\xff\xd0\x56' + table + scan + b'\x78\xff\xff\xd9'
    assert refusals(progressive) == []


def test_shared_offset_ifd_read_as_each_kind():
    shared = pool_at(2)
    gps_ifd = ifd([(2, 5, 1, struct.pack('<I', shared + 2 + 12 + 4))]) + struct.pack('<II', 51, 1)
    data = tiff_with([(0x8825, 4, 1, struct.pack('<I', shared)), (0x8769, 4, 1, struct.pack('<I', shared))], gps_ifd)
    lines = refusals(jpeg((0xE1, EXIF + data)))
    assert any('EXIF GPS' in line for line in lines), lines


class Counting:
    """A matcher counting the characters it is asked to read."""

    def __init__(self, inner):
        self.inner, self.characters = inner, 0

    def hits(self, text):
        self.characters += len(text)
        return self.inner.hits(text)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_exif_value_shared_by_entries_read_once():
    value, count = b'A' * 1000, 50
    entries = [(0x010E, 2, len(value), struct.pack('<I', pool_at(count)))] * count
    counting = Counting(matcher())
    assert metadata().refusals('p.jpg', jpeg((0xE1, EXIF + tiff_with(entries, value))), counting) == []
    assert counting.characters < 10 * len(value), counting.characters


def test_parts_past_bound_not_fully_checked(monkeypatch):
    monkeypatch.setattr(metadata(), 'PART_LIMIT', 20)
    assert unchecked(refusals(jpeg((0xE1, EXIF + tiff_with([(0x010E, 2, 4, b'abc' + bytes(1))] * 50, b'')))))


def test_text_past_bound_not_fully_checked(monkeypatch):
    monkeypatch.setattr(metadata(), 'MATCH_LIMIT', 1000)
    big = b'B' * 5000
    assert unchecked(refusals(jpeg((0xE1, EXIF + tiff_with([(0x010E, 2, len(big), struct.pack('<I', pool_at(1)))],
                                                           big)))))


def test_nested_zip_shares_one_read_budget(monkeypatch):
    monkeypatch.setattr(metadata(), 'READ_LIMIT', 1500)
    inner = office({'word/document.xml': '<w:t>' + 'words ' * 200 + '</w:t>'})  # about 1250 bytes read inside
    outer = office({'word/embeddings/inner.docx': inner})
    assert len(inner) < 1000 and unchecked(refusals(outer)), len(inner)


def test_hostile_xmp_and_pdf_strings_take_linear_time():
    """Unclosed XMP location tags and nested PDF literals once took minutes (quadratic)."""
    xmp = pdf_stream(5, b'/Type /Metadata /Subtype /XML /Filter /FlateDecode',
                     zlib.compress(b'<photoshop:City>' * 15000))
    for data in (pdf(b'<< >>', xmp), pdf(b'<< ' + b'/a(' * 6000 + b')' * 6000 + b' >>')):
        start = time.monotonic()
        refusals(data)
        assert time.monotonic() - start < 3


def test_pdf_doc_encoding_read():
    name = chr(0x17D) + 'ofrin ' + chr(0x141) + 'astvek'  # PDFDocEncoding 0x99, 0x95; Latin-1 reads controls
    lines = refusals(pdf(b'<< /Author (\x99ofrin \x95astvek) >>'), names=(name,))
    assert any('PDF Author' in line and 'private name' in line for line in lines), lines


def test_xmp_wide_encodings_read():
    body = b'<exif:GPSLatitude>51,30N</exif:GPSLatitude><dc:creator>' + LISTED + b'</dc:creator>'
    bom = chr(0xFEFF)
    packet = f'<?xpacket begin="{bom}" id="W5M0MpCehiHzreSzNTczkc9d"?>' + xmp_of(body).decode() + '<?xpacket end="w"?>'
    for encoded in [packet.encode(codec) for codec in ('utf-16-be', 'utf-16-le', 'utf-32-be', 'utf-32-le')] + [
            (bom + packet).encode('utf-16-le')]:
        stream = pdf_stream(5, b'/Type /Metadata /Subtype /XML /Filter /FlateDecode', zlib.compress(encoded))
        lines = refusals(pdf(b'<< >>', stream))
        assert any('location' in line for line in lines) and any('private name' in line for line in lines), lines


def test_xmp_encoding_unknown_not_fully_checked():
    stream = pdf_stream(5, b'/Type /Metadata /Subtype /XML', 'no packet marker here'.encode('utf-16-le'))
    assert unchecked(refusals(pdf(b'<< >>', stream)))


def test_character_references_read():
    referenced = ''.join(f'&#{ord(char)};' for char in USER_NAME)
    lines = refusals(jpeg((0xE1, XMP_NAMESPACE + xmp_of(f'<dc:creator>{referenced}</dc:creator>'.encode()))))
    assert any('private name' in line for line in lines), lines
    lines = refusals(docx(''.join(f'&#x{ord(char):x};' for char in USER_NAME)), 'docs/report.docx')
    assert any('private name' in line for line in lines), lines


def test_pdf_strings_away_from_keys_read():
    hexed = b'<FEFF' + USER_NAME.encode('utf-16-be').hex().upper().encode() + b'>'
    lines = refusals(pdf(b'<< /Author 5 0 R >>', b'5 0 obj\n' + hexed + b'\nendobj\n'))  # indirect Info value
    assert any('PDF string' in line and 'private name' in line for line in lines), lines
    lines = refusals(pdf(b'<< /Keywords [(alpha) (' + LISTED + b')] >>'))
    assert any('private name' in line for line in lines), lines


def test_exif_xmp_and_iptc_tags_read():
    xmp = xmp_of(b'<photoshop:City>Fernhollow</photoshop:City>')
    iptc = IPTC_CITY + bytes(-len(IPTC_CITY) % 4)
    entries = [(0x02BC, 1, len(xmp), struct.pack('<I', pool_at(2))),
               (0x83BB, 4, len(iptc) // 4, struct.pack('<I', pool_at(2) + len(xmp)))]
    lines = refusals(jpeg((0xE1, EXIF + tiff_with(entries, xmp + iptc))))
    assert any('XMP: location' in line for line in lines), lines
    assert any('IPTC City: location' in line for line in lines), lines


def test_xmp_sidecar_and_svg_metadata_location():
    body = b'<exif:GPSLatitude>51,30N</exif:GPSLatitude><dc:creator>' + LISTED + b'</dc:creator>'
    sidecar = b'<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>\n' + xmp_of(body) + b'\n'
    lines = refusals(sidecar, 'photos/trip.jpg.xmp')
    assert any('location' in line for line in lines), lines
    assert not any('private name' in line for line in lines), lines  # names in a text blob: C2's own lines
    svg = (b'<svg xmlns="http://www.w3.org/2000/svg"><metadata>' + xmp_of(b'<photoshop:City>Fernhollow</photoshop:City>')
           + b'</metadata><rect/></svg>\n')
    assert any('location' in line for line in refusals(svg, 'art/logo.svg'))
    assert refusals(b'<svg><metadata/><text>City: Fernhollow</text></svg>\n', 'art/plain.svg') == []
    assert refusals(b'notes on photoshop:City tags\n', 'notes.txt') == []


def committed_repo(tmp_path, files):
    repo = tmp_path / 'kit'
    repo.mkdir()
    for args in (['init', '-q', '-b', 'main'], ['config', 'user.name', 'Fixture'],
                 ['config', 'user.email', 'fixture@example.invalid']):
        subprocess.run(['git', *args], cwd=repo, check=True, capture_output=True)
    for name, data in files.items():
        (repo / name).write_bytes(data)
    subprocess.run(['git', 'add', '-A'], cwd=repo, check=True, capture_output=True)
    subprocess.run(['git', 'commit', '-q', '-m', 'one'], cwd=repo, check=True, capture_output=True)
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo, check=True, capture_output=True,
                          text=True).stdout.strip()
    return checks.Outgoing(repo, head, head, None, frozenset(), 'message', checks.datetime.now(checks.timezone.utc))


def test_run_time_term_labelled_as_term(tmp_path):
    comment = png((b'zTXt', b'Comment' + bytes(2) + zlib.compress(b'built on QBOX-4471')))
    o = committed_repo(tmp_path, {'pic.png': comment})
    c2, _ = checks.content_clean(o, [USER_NAME], [('host name', 'QBOX-4471')], ['pic.png'], metadata=True)
    assert 'C2 pic.png: metadata PNG Comment: run-time term (host name)' in c2, c2
    assert not any('private name' in line for line in c2), c2


def test_hostile_exif_fails_closed_or_reads():
    loop = b'II' + struct.pack('<HI', 42, 8) + struct.pack('<HI', 0, 8)  # IFD0's next IFD is itself
    assert refusals(jpeg((0xE1, EXIF + loop))) == []
    huge = b'II' + struct.pack('<HI', 42, 8) + struct.pack('<H', 65535)  # entry count past the data
    assert unchecked(refusals(jpeg((0xE1, EXIF + huge))))


def test_hostile_png_fails_closed():
    assert unchecked(refusals(b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 100) + b'zTXt' + b'abc'))  # chunk cut short
    short = (b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 2) + b'iTXt' + b'k' + bytes(1) + bytes(4)
             + struct.pack('>I', 0) + b'IEND' + bytes(4))  # iTXt too short for its fields
    assert unchecked(refusals(short))


def test_pdf_hex_and_escaped_strings():
    assert unchecked(refusals(pdf(b'<< /Author <ZZ> >>')))
    hexed = b'<FEFF' + USER_NAME.encode('utf-16-be').hex().encode() + b'>'
    octal = b'(\\376\\377' + b''.join(b'\\000' + bytes([char]) for char in LISTED) + b')'
    for value in (hexed, octal):
        lines = refusals(pdf(b'<< /Author ' + value + b' >>'))
        assert any('PDF Author' in line and 'private name' in line for line in lines), (value, lines)


def test_zip_past_read_limit_not_fully_checked(monkeypatch):
    monkeypatch.setattr(metadata(), 'READ_LIMIT', 1000)
    assert unchecked(refusals(office({'word/document.xml': 'words ' * 1000})))


def test_encrypted_zip_member_not_fully_checked():
    data = bytearray(docx('Pat Unlisted'))
    for head, flag_at in ((b'PK\x03\x04', 6), (b'PK\x01\x02', 8)):  # general purpose bit 0: encrypted
        at = data.find(head)
        while at >= 0:
            data[at + flag_at] |= 1
            at = data.find(head, at + 4)
    assert unchecked(refusals(bytes(data)))


# -- fix round 2 (t11-rereview-q1 N1-N6) -----------------------------------------------------------------------------

def took(data):
    start = time.monotonic()
    lines = refusals(data)
    return time.monotonic() - start, lines


def test_unclosed_xmp_tag_takes_linear_time():
    seconds, _ = took(jpeg((0xE1, XMP_NAMESPACE + b'<' + b'a' * 50000)))  # `<` + word run, no `>` (N1)
    assert seconds < 3, seconds


def test_repeated_unclosed_filter_arrays_take_linear_time():
    stream = b'5 0 obj\n<< ' + b'/Filter [' * 45000 + b' /Length 1 >>\nstream\nx\nendstream\nendobj\n'  # N2
    seconds, _ = took(pdf(b'<< >>', stream))
    assert seconds < 3, seconds


def test_gps_entries_sharing_one_value_take_linear_time():
    count, value = 1500, bytes(28000)  # zero rationals: no location, read once (N5)
    gps_at = pool_at(1)
    gps_ifd = ifd([(2, 5, len(value) // 8, struct.pack('<I', gps_at + 2 + 12 * count + 4))] * count)
    data = tiff_with([(0x8825, 4, 1, struct.pack('<I', gps_at))], gps_ifd + value)
    seconds, lines = took(jpeg(*[(0xE1, EXIF + data)] * 8))
    assert seconds < 3 and lines == [], (seconds, lines)


def test_xmp_attribute_value_holding_close_bracket():
    xmp = XMP_NAMESPACE + b'<x:xmpmeta><rdf:Description a="x>y" exif:GPSLatitude="51,30N"/></x:xmpmeta>'  # N6
    lines = refusals(jpeg((0xE1, xmp)))
    assert any('location' in line for line in lines), lines


ATTACHED = zlib.compress(b'<meta><dc:creator>' + LISTED + b'</dc:creator></meta>')


def test_pdf_stream_dictionary_holding_the_word_object():
    stream = pdf_stream(5, b'/Type /EmbeddedFile /Filter /FlateDecode /Desc (an object)', ATTACHED)  # N3
    lines = refusals(pdf(b'<< >>', stream))
    assert any('private name' in line for line in lines), lines


def test_untyped_pdf_stream_with_mime_subtype_read_as_attachment():
    lines = refusals(pdf(b'<< >>', pdf_stream(5, b'/Subtype /application#2Fxml /Filter /FlateDecode', ATTACHED)))
    assert any('private name' in line for line in lines), lines  # N4


def test_pdf_stream_of_unknown_subtype_not_fully_checked():
    assert unchecked(refusals(pdf(b'<< >>', pdf_stream(5, b'/Subtype /Unheard /Filter /FlateDecode', ATTACHED))))


# -- fix round 3 (t11-rereview-p1 N5, P1) ----------------------------------------------------------------------------

def test_gps_entries_sharing_one_large_value_take_linear_time():
    count, value = 20000, bytes(4 * 1024 * 1024)  # one 4 MB zero value: was copied per entry, 8 s (N5)
    gps_at = pool_at(1)
    gps_ifd = ifd([(2, 5, len(value) // 8, struct.pack('<I', gps_at + 2 + 12 * count + 4))] * count)
    data = tiff_with([(0x8825, 4, 1, struct.pack('<I', gps_at))], gps_ifd + value)
    seconds, lines = took(png((b'eXIf', data)))
    assert seconds < 3 and lines == [], (seconds, lines)


def test_xmp_tag_with_unbalanced_quote_still_read_for_location():
    xmp = XMP_NAMESPACE + b'<x:xmpmeta><rdf:Description exif:GPSLatitude="51,30N" foo=\'bar/></x:xmpmeta>'  # P1
    lines = refusals(jpeg((0xE1, xmp)))
    assert any('location' in line for line in lines), lines


def test_xmp_location_attribute_with_unbalanced_quote_not_fully_checked():
    xmp = XMP_NAMESPACE + b'<x:xmpmeta><rdf:Description exif:GPSLatitude="51,30N/></x:xmpmeta>'  # P1: unread value
    assert unchecked(refusals(jpeg((0xE1, xmp))))


@pytest.mark.parametrize('cut', [b'b="<"', b"b='<'", b'b="x<y z"'])
def test_xmp_quoted_value_holding_open_bracket_never_passes_silently(cut):
    """P1 P1 / O1 P1: a quoted value holding `<` cuts the strict tag there; what follows (a location) is not read."""
    xmp = XMP_NAMESPACE + b'<x:xmpmeta><rdf:Description ' + cut + b' exif:GPSLatitude="51,30N"/></x:xmpmeta>'
    lines = refusals(jpeg((0xE1, xmp)))
    assert unchecked(lines) or any('location' in line for line in lines), lines


def test_xmp_text_with_apostrophe_and_brackets_passes():
    xmp = XMP_NAMESPACE + (b"<x:xmpmeta><rdf:Description><dc:title>it's a <b>test</b></dc:title></rdf:Description>"
                           b'</x:xmpmeta>')
    assert refusals(jpeg((0xE1, xmp))) == []


@pytest.mark.parametrize('tag', [0x013B, 0x9286])  # Artist (text), UserComment (text, read at two offsets)
def test_exif_xmp_tag_sharing_a_text_tags_value_still_read(tag):
    """N7: the read-once key carries how a value is read: an XMP tag at an earlier text tag's span is parsed too."""
    packet = b'<x:xmpmeta><rdf:Description exif:GPSLatitude="51,30N"/></x:xmpmeta>'
    pool = pool_at(2)
    entries = [(tag, 7 if tag == 0x9286 else 2, len(packet), struct.pack('<I', pool)),
               (0x02BC, 1, len(packet), struct.pack('<I', pool))]
    lines = refusals(jpeg((0xE1, EXIF + tiff_with(entries, packet))))
    assert any('location' in line for line in lines), lines


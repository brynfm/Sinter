"""j277 Task 11 (spec D19; plan P3, PF9): metadata at `publish --repo`. A binary's location (EXIF GPS, XMP, IPTC) with a
value, or any metadata value holding a listed name, is refused; unknown or compressed binaries count as not fully
checked unless allowed (`--allow-binary`, privacy.json `allow.binaries`). Fixtures built here as bytes; repos and
remotes under tmp only; names invented."""
from __future__ import annotations

import gzip
import io
import json
import struct
import subprocess
import zipfile
import zlib
from pathlib import Path

import pytest

from sinterlib import publish
from sinterlib import publish_checks as checks
from test_publish_repo import (USER_NAME, commit, first_publish, heads, lists, make_project,  # noqa: F401 (lists:
                               privacy_config)  # autouse fixture: the temp names lists)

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
    repo = tmp_path / 'kit'
    repo.mkdir()
    for args in (['init', '-q', '-b', 'main'], ['config', 'user.name', 'Fixture'],
                 ['config', 'user.email', 'fixture@example.invalid']):
        subprocess.run(['git', *args], cwd=repo, check=True, capture_output=True)
    (repo / 'pic.bin').write_bytes(jpeg((0xE1, b'Exif' + bytes(2) + tiff())))
    subprocess.run(['git', 'add', '-A'], cwd=repo, check=True, capture_output=True)
    subprocess.run(['git', 'commit', '-q', '-m', 'one'], cwd=repo, check=True, capture_output=True)
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo, check=True, capture_output=True,
                          text=True).stdout.strip()
    o = checks.Outgoing(repo, head, head, None, frozenset(), 'message', checks.datetime.now(checks.timezone.utc))
    c2, _ = checks.content_clean(o, [USER_NAME], [], ['pic.bin'])
    assert not any('location' in line for line in c2), c2


def test_metadata_module_in_check_files():
    module = 'skills/sessions/skill/privacy_metadata.py'
    targets = json.loads((ROOT / '.claude' / 'tests.json').read_text(encoding='utf-8'))['targets']
    target = next(target for target in targets if target['name'] == 'publish')
    assert module in publish.CHECK_FILES and module in target['paths']
    assert 'tests/test_publish_metadata.py' in target['command']


@pytest.mark.parametrize('pattern, path, allowed', [('assets/', 'assets/a/b.bin', True), ('*.bin', 'x/y.bin', True),
                                                    ('/x.bin', 'y/x.bin', False), ('[', 'x.bin', False)])
def test_allowed_patterns(pattern, path, allowed):
    assert metadata().allowed(path, [pattern]) is allowed

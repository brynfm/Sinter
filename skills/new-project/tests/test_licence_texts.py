"""Licence texts the skill copies into a project: byte-pinned SPDX downloads, one per licences-piece id."""
import json
import re
from hashlib import sha256 as sha256_hasher
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
LICENCES = REPO / 'skills/new-project/skill/licences'
SPDX_TAG = 'v3.29.0'  # spdx/license-list-data release; each file = text/<id>.txt at this tag, byte download
# GPL-3.0-only, AGPL-3.0-only at this tag: same bytes as -or-later (sha256 checked); 'or later' lives only in the id
IDS = ('MIT', 'Apache-2.0', 'GPL-3.0-or-later', 'AGPL-3.0-or-later', 'MPL-2.0',
       'PolyForm-Noncommercial-1.0.0', 'CC-BY-4.0', 'CC-BY-SA-4.0', 'CC0-1.0')
LICENCE_SHA256 = {
    'MIT': 'b05785f9f18e6716bab63424b11454513b9943a222595b70411009202fc592b5',
    'Apache-2.0': '074e6e32c86a4c0ef8b3ed25b721ca23aca83df277cd88106ef7177c354615ff',
    'GPL-3.0-or-later': 'fb981668c18a279e285fc4d83fba1e836cc84dd4daa73c9697d3cfd2d8aca6e0',
    'AGPL-3.0-or-later': 'd8a6cc31abc16b6748c7a21f21611f5a1ec33f67d22ca23d7da1c19b95496bee',
    'MPL-2.0': '66a3107d5ad6a058aab753eaac2047ccb2ed0e39465dd0fe5844da3e300d5172',
    'PolyForm-Noncommercial-1.0.0': 'ffcca38841adb694b6f380647e15f17c446a4d1656fed51a1e2041d064c94cc8',
    'CC-BY-4.0': 'd557539df68e771cc1eedcc91d13f70fca930e508d11eedcafa4b15db49e3744',
    'CC-BY-SA-4.0': 'cde7883b9050a1104f4ac19a1572aafd6e5d7323b68351aaf51fbf4beba54966',
    'CC0-1.0': 'a2010f343487d3f7618affe54f789f5487602331c0a8d03f49e9a7c547cf0499',
}
PIECE = REPO / 'skills/stacks/skill/pieces/licences.md'
MIT_LINES = (LICENCES / 'MIT.txt').read_text(encoding='utf-8').splitlines()


def sha256(data: bytes) -> str:
    return sha256_hasher(data).hexdigest()


def piece_ids() -> set[str]:
    """Backticked SPDX ids in the piece table's third column, minus `UNLICENSED` and `<...>` templates."""
    ids = set()
    for line in PIECE.read_text(encoding='utf-8').splitlines():
        if not line.startswith('|'):
            continue
        cells = line.split('|')
        if len(cells) < 4:
            continue
        for word in re.findall(r'`([^`]+)`', cells[3]):
            if word != 'UNLICENSED' and '<' not in word:
                ids.add(word)
    return ids


def gitattributes_lines() -> list[str]:
    return (REPO / '.gitattributes').read_text(encoding='utf-8').splitlines()


def manifest() -> dict:
    return json.loads((REPO / 'chat/manifest.json').read_text(encoding='utf-8'))


def test_licences_folder_holds_exactly_the_piece_ids():
    assert sorted(p.name for p in LICENCES.iterdir()) == sorted(f'{i}.txt' for i in IDS)
    assert piece_ids() == set(IDS)


def test_each_licence_text_matches_its_pinned_sha256():
    assert set(LICENCE_SHA256) == set(IDS)
    for i in IDS:
        assert sha256((LICENCES / f'{i}.txt').read_bytes()) == LICENCE_SHA256[i], i


def test_the_spdx_release_tag_is_named():
    assert re.fullmatch(r'v\d+\.\d+(\.\d+)?', SPDX_TAG)


def test_licence_texts_stay_byte_exact_on_checkout():
    assert '/skills/new-project/skill/licences/** -text' in gitattributes_lines()


def test_the_chat_pack_packs_every_licence_text():
    assert {'path': 'licences/', 'source': 'skills/new-project/skill/licences/*.txt', 'action': 'copy'} \
        in manifest()['skills']['new-project']['files']


def test_mit_text_holds_the_copyright_line_the_skill_fills():
    assert 'Copyright (c) <year> <copyright holders>' in MIT_LINES  # exact line as downloaded

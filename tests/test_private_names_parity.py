"""j58 T6 (R8): the sessions skill's stdlib private-names reader keeps sinterlib/pack.py's list format, and its check
holds every name pack's pattern holds."""
import importlib
from pathlib import Path

import pytest

from sinterlib import pack

SKILL = Path(__file__).resolve().parent.parent / 'skills' / 'sessions' / 'skill'
LINES = ['# the owner list', '~Alpha', '!Beta = what text says instead', 'Gamma # a note', '   ', 'Delta=x', '']


@pytest.fixture
def sessions_external(monkeypatch):
    """The skill's module, its folder on the path for this test only (the installed skill never imports sinterlib)."""
    monkeypatch.syspath_prepend(str(SKILL))
    return importlib.import_module('sessions_external')


def test_the_skill_reads_the_names_pack_reads(tmp_path, sessions_external):
    (tmp_path / pack.PRIVATE_NAMES).write_text(chr(10).join(LINES), encoding='utf-8')
    from_pack = [name[1:] if name[:1] in ('~', '!') else name for name in pack._names(tmp_path)]
    from_skill = sessions_external.private_names(tmp_path)
    assert [name.casefold() for name in from_skill] == [name.casefold() for name in from_pack]
    assert from_skill == ['Alpha', 'Beta', 'Gamma', 'Delta']
    assert sessions_external.PRIVATE_NAMES == pack.PRIVATE_NAMES


def test_the_skill_check_holds_every_name_pack_holds(tmp_path, sessions_external):
    # a pack format change (a new prefix) breaks this before a name slips past the skill
    (tmp_path / pack.PRIVATE_NAMES).write_text(chr(10).join(LINES), encoding='utf-8')
    pattern = pack.private_pattern(pack._names(tmp_path))
    names = sessions_external.private_names(tmp_path)
    assert all(pattern.search(name) for name in names)
    for text in ('alphabet soup', 'ask Beta', 'gamma ray', 'DELTA wing', 'see Alpha', 'nothing here'):
        if pattern.search(text):
            assert sessions_external._holds_private(tmp_path, text), text

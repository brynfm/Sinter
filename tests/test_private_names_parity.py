"""The sessions skill's stdlib private-names reader keeps sinterlib/pack.py's list format, prefixes included; its
token check (landing) agrees with pack's pattern on the list's rules; its reply check (strict) holds all pack holds."""
import importlib
from pathlib import Path

import pytest

from sinterlib import pack

SKILL = Path(__file__).resolve().parent.parent / 'skills' / 'sessions' / 'skill'
LINES = ['# the owner list', '~Alpha', '!Beta = what text says instead', 'Gamma # a note', '   ', 'Delta=x', '']
RULES = [  # (list line, text, hit): `name` whole word any case, `~name` inside words too, `!name` exact case
    ('Vex', 'a convex shape', False), ('Vex', 'ask VEX about it', True), ('~Zorb', 'the Zorbtastic build', True),
    ('!Quim', 'QUIM said so', False), ('!Quim', 'Quim said so', True),
    ('Acme Widgets', 'shipped for acme widgets today', True), ('Acme Widgets', 'acme widgetsmith', False)]


@pytest.fixture
def sessions_external(monkeypatch):
    """The skill's module, its folder on the path for this test only (the installed skill never imports sinterlib)."""
    monkeypatch.syspath_prepend(str(SKILL))
    return importlib.import_module('sessions_external')


def test_the_skill_reads_the_names_pack_reads(tmp_path, sessions_external):
    (tmp_path / pack.PRIVATE_NAMES).write_text(chr(10).join(LINES), encoding='utf-8')
    assert sessions_external.private_names(tmp_path) == pack._names(tmp_path) == ['~Alpha', '!Beta', 'Gamma', 'Delta']
    assert sessions_external.PRIVATE_NAMES == pack.PRIVATE_NAMES


def test_a_bom_leaves_the_first_name_whole(tmp_path, sessions_external):
    # a list saved with a byte order mark: its first entry keeps its prefix in both readers
    (tmp_path / pack.PRIVATE_NAMES).write_text('~Alpha' + chr(10) + 'Gamma' + chr(10), encoding='utf-8-sig')
    assert sessions_external.private_names(tmp_path) == pack._names(tmp_path) == ['~Alpha', 'Gamma']


def test_the_reply_check_holds_every_name_pack_holds(tmp_path, sessions_external):
    # on the list's own lines the strict reply check is never looser than pack
    (tmp_path / pack.PRIVATE_NAMES).write_text(chr(10).join(LINES), encoding='utf-8')
    pattern = pack.private_pattern(pack._names(tmp_path))
    for text in ('alphabet soup', 'ask Beta', 'gamma ray', 'DELTA wing', 'see Alpha', 'nothing here'):
        if pattern.search(text):
            assert sessions_external._holds_private(tmp_path, text), text


@pytest.mark.parametrize('entry, text, hit', RULES)
def test_the_token_check_agrees_with_pack(tmp_path, sessions_external, entry, text, hit):
    (tmp_path / pack.PRIVATE_NAMES).write_text(entry + chr(10), encoding='utf-8')
    assert bool(pack.private_pattern(pack._names(tmp_path)).search(text)) is hit
    assert sessions_external.holds_private(sessions_external.private_names(tmp_path), text) is hit

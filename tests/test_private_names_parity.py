"""j58 T6 (R8): the sessions skill's stdlib private-names reader keeps cidelib/pack.py's list format."""
import sys
from pathlib import Path

from cidelib import pack

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'skills' / 'sessions' / 'skill'))
import sessions_external  # noqa: E402  beside sessions.py; the installed skill never imports cidelib


def test_the_skill_reads_the_names_pack_reads(tmp_path):
    lines = ['# the owner list', '~Alpha', '!Beta = what text says instead', 'Gamma # a note', '   ', 'Delta=x', '']
    (tmp_path / pack.PRIVATE_NAMES).write_text(chr(10).join(lines), encoding='utf-8')
    from_pack = [name[1:] if name[:1] in ('~', '!') else name for name in pack._names(tmp_path)]
    from_skill = sessions_external.private_names(tmp_path)
    assert [name.casefold() for name in from_skill] == [name.casefold() for name in from_pack]
    assert from_skill == ['Alpha', 'Beta', 'Gamma', 'Delta']
    assert sessions_external.PRIVATE_NAMES == pack.PRIVATE_NAMES

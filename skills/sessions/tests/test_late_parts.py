"""A verb loads only the parts it needs: the mod starts sessions.py many times a minute."""
import subprocess
import sys
from pathlib import Path

import pytest

import sessions
import sessions_parser

SKILL = Path(sessions.__file__).parent
HEAVY = ('sessions_pi', 'sessions_ag', 'sessions_open', 'sessions_land', 'sessions_msg', 'sessions_board', 'sessions_parts')


def test_a_small_verb_loads_no_heavy_part():
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import sessions; sessions.build_parser('fable'); "
            "print(*[name for name in sys.argv[2:] if name in sys.modules])")
    loaded = subprocess.run([sys.executable, '-c', code, str(SKILL), *HEAVY], capture_output=True, text=True, check=True)
    assert loaded.stdout.split() == []


@pytest.mark.parametrize('words', [['no-such-verb'], ['fable', '--no-such-flag'], ['key', 'x', 'y', 'z']])
def test_an_error_reads_as_the_whole_parsers(words, capsys):
    said = []
    for parser in (sessions_parser.build_parser(), sessions_parser.build_parser(words[0])):
        with pytest.raises(SystemExit):
            parser.parse_args(words)
        said.append(capsys.readouterr().err)
    assert said[0] == said[1] != ''

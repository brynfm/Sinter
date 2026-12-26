"""A verb loads only the parts it needs: the mod starts sessions.py many times a minute."""
import argparse
import subprocess
import sys
from pathlib import Path

import pytest

import sessions
import sessions_calls
import sessions_here
import sessions_parser
from helpers import NOW, alive, crew, me

SKILL = Path(sessions.__file__).parent
HEAVY = ('sessions_pi', 'sessions_ag', 'sessions_open', 'sessions_land', 'sessions_msg', 'sessions_board', 'sessions_parts',
         'sessions_setup', 'sessions_claude_md', 'sessions_land_state', 'sessions_day')


@pytest.mark.parametrize('verb, part', [('fable', 'sessions_fable'), ('here', 'sessions_here')])
def test_a_small_verb_loads_no_heavy_part(verb, part):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import sessions; sessions.build_parser(sys.argv[2]); "
            "__import__(sys.argv[3]); print(*[name for name in sys.argv[4:] if name in sys.modules])")
    loaded = subprocess.run([sys.executable, '-c', code, str(SKILL), verb, part, *HEAVY], capture_output=True, text=True,
                            check=True)
    assert loaded.stdout.split() == []


def test_the_short_tick_loads_no_board():
    """The parts a chat beside a coordinator does not need load at their call (sessions_tick)."""
    loaded = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import sessions_tick; '
                             'print(*[name for name in sys.argv[2:] if name in sys.modules])', str(SKILL),
                             *HEAVY, 'sessions_day', 'sessions_advance', 'sessions_here', 'sessions_stale'],
                            capture_output=True, text=True, check=True)
    assert loaded.stdout.split() == []


def test_the_plain_here_line_asks_no_board_part(tmp_path, monkeypatch, capsys):
    """j964: the mod asks it after every turn. None in sys.modules: an import of the part at call time fails."""
    crew(tmp_path)
    env = me(tmp_path)
    for part in (*HEAVY, 'sessions_board_activity', 'sessions_board_text', 'sessions_needs', 'sessions_work'):
        monkeypatch.setitem(sys.modules, part, None)
    assert sessions_here.run_here(tmp_path, env, NOW, state_of=alive) == 0
    assert capsys.readouterr().out == 'no current task\n'


@pytest.mark.parametrize('words', [['no-such-verb'], ['fable', '--no-such-flag'], ['key', 'x', 'y', 'z']])
def test_an_error_reads_as_the_whole_parsers(words, capsys):
    said = []
    for parser in (sessions_parser.build_parser(), sessions_parser.build_parser(words[0])):
        with pytest.raises(SystemExit):
            parser.parse_args(words)
        said.append(capsys.readouterr().err)
    assert said[0] == said[1] != ''


def shape(parser):
    """All a parser answers with: its options and theirs, its defaults, its sub-verbs' own shapes."""
    subs = [action for action in parser._actions if isinstance(action, argparse._SubParsersAction)]
    return (parser.format_help(), parser._defaults, [(action.dest, action.option_strings, action.default, action.nargs,
            action.type, action.required, action.const) for action in parser._actions],
            {name: shape(sub) for action in subs for name, sub in action.choices.items()})


def test_a_verb_asked_alone_is_built_as_in_the_whole_parser(monkeypatch):
    whole = sessions_parser.build_parser()._verbs()
    for verb, parser in whole.items():
        monkeypatch.setattr(sessions_calls, '_parser_verbs', frozenset())
        alone = sessions_parser.build_parser(verb)._verbs()
        assert list(alone) == [verb] and shape(alone[verb]) == shape(parser), verb
        assert {verb, 'here', 'job', 'status'} <= sessions_calls._parser_verbs <= set(whole)  # the call log's names

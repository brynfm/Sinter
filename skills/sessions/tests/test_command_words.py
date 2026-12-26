"""A path or a space's name in a printed command is one literal word in the shell it is pasted into."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sessions_batch import plan_word
from sessions_command_words import printed_word

HELD = ['plans/x.md', 'C:/Dev/Acme', 'caf\u00e9', 'two words', "it's", 'a;id', 'a&b', 'a|b', '$(id)', '`id`', 'a>b', '#x', '~x', '@x', '!x',
        'a,b', 'x\u201d;id', 'x\u2019;id', '(x)', '{x}', '*', 'a\\b', '%PATH%', '\u2013x', '\u2014x', '1kb', "x's;id"]
PLACEHOLDER = ['', '-x', '--x y', 'say "hi"', 'a\\" --exec=id', 'a b\\', 'a\nb', 'a\u202eb', "it's $HOME", 'x\u201d\u2019']


@pytest.mark.parametrize('text', HELD)
def test_the_word_reaches_a_program_as_it_is(tmp_path, text):
    word = printed_word(text, '<it>')
    assert word != '<it>'
    show = tmp_path / 'show.py'
    show.write_text('import sys; print(ascii(sys.argv[1:]))', encoding='utf-8')
    command = f'"{Path(sys.executable).as_posix()}" "{show.as_posix()}" {word}'
    shells = [[shell, '-c', command]] if (shell := shutil.which('bash') or shutil.which('sh')) else []
    if powershell := shutil.which('powershell'):
        shells.append([powershell, '-NoProfile', '-NonInteractive', '-Command', f'& {command}'])
    for shell in shells:
        done = subprocess.run(shell, capture_output=True, text=True, timeout=60)
        assert done.stdout.strip() == ascii([text]), (shell[0], word, done.stderr)


@pytest.mark.parametrize('text', PLACEHOLDER)
def test_a_text_no_word_holds_gives_way_to_the_placeholder(text):
    assert printed_word(text, '<it>') == '<it>'


def test_a_plans_path_is_one_word_from_the_main_tree(tmp_path):
    for name, shown in (('a.md', 'a.md'), ('my plan.md', '"my plan.md"'), ('a;id.md', '"a;id.md"'), ('--all.md', './--all.md')):
        assert plan_word(tmp_path / name, tmp_path) == shown

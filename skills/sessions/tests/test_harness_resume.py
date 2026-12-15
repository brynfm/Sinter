"""j531: resume lines per harness. Renderer: argv items -> one command line, no free text."""
import re
import shlex

import pytest

import sessions_harness
from sessions_harness import Item

SESSION_ID = '0f8fad5b-d9cb-469f-a165-70867728950e'
BACKSLASH = chr(92)
SCRIPT_PATH = BACKSLASH.join(['C:', 'Us er', "o'k", 'sessions.py'])
FREE_TEXTS = [
    'x" & calc & "',
    '$(calc)',
    '`calc`',
    '%PATH%',
    'a b',
    '^',
    'line one\nline two',
    '',
    # review T1-I3: each defeats a weaker rule (blacklist, re.match + $, \w, Unicode look-alikes)
    'a;calc',
    'a|calc',
    "a'b",
    '(calc)',
    '{calc}',
    '@x',
    '#x',
    'a,b',
    'a<b',
    'a>b',
    'a\tb',
    'a\rb',
    'claude\n',
    '\u2013resume',
    '\u0441laude',
    '\uff43laude',
    '\u0663',
    'a\x00b',
]
BARE_KINDS = ['command', 'flag', 'id', 'verb']
# Weaker rules FREE_TEXTS must defeat: each accepts at least one sample (review T1-I3)
WEAK_RULES = {
    'blacklist': lambda text: re.fullmatch('[^\\s"&$`%^]+', text) is not None,
    'match with $': lambda text: re.match('[0-9A-Za-z._-]+$', text) is not None,
    'unicode word': lambda text: re.fullmatch('[\\w.-]+', text) is not None,
}
# PowerShell reads all five as a single quote; doubling any one escapes it (review T1-C1)
POWERSHELL_QUOTES = "'\u2018\u2019\u201a\u201b"
HOSTILE_PATHS = (
    [BACKSLASH.join(['C:', 'Users', 'O\u2019Brien', '.claude', 'sessions.py'])]
    + [BACKSLASH.join(['C:', f'x{quote}; calc; {quote}', 'sessions.py']) for quote in POWERSHELL_QUOTES]
    + [BACKSLASH.join(['C:', name, 'sessions.py']) for name in ('$(calc)', '`calc`', 'a;calc', '& calc', '%PATH%')]
    + ["/home/o'k/$(calc)/`calc`/sessions.py"]
)
CONTROL_CHARACTERS = [chr(code) for code in range(32)] + [chr(127)]


def parse_powershell(line):
    """Split by PowerShell's single-quote rule: bare words; quoted text between any of POWERSHELL_QUOTES;
    two quote chars in a row = the second one, literal."""
    words, index = [], 0
    while index < len(line):
        if line[index] == ' ':
            index += 1
            continue
        word = []
        if line[index] in POWERSHELL_QUOTES:
            index += 1
            while True:
                assert index < len(line), 'unterminated quote'
                if line[index] in POWERSHELL_QUOTES:
                    if index + 1 < len(line) and line[index + 1] in POWERSHELL_QUOTES:
                        word.append(line[index + 1])
                        index += 2
                        continue
                    index += 1
                    break
                word.append(line[index])
                index += 1
        else:
            while index < len(line) and line[index] != ' ':
                assert line[index] not in POWERSHELL_QUOTES + '"', 'quote inside a bare word'
                word.append(line[index])
                index += 1
        words.append(''.join(word))
    return words


def parse_posix(line):
    """Split by POSIX quoting as shlex.quote writes it: bare chars, '...' literal, "'" for one quote."""
    words, index = [], 0
    while index < len(line):
        if line[index] == ' ':
            index += 1
            continue
        word = []
        while index < len(line) and line[index] != ' ':
            character = line[index]
            if character == "'":
                end = line.index("'", index + 1)
                word.append(line[index + 1:end])
                index = end + 1
            elif character == '"':
                end = line.index('"', index + 1)
                inner = line[index + 1:end]
                assert set(inner) <= {"'"}, 'double quotes hold only single quotes here'
                word.append(inner)
                index = end + 1
            else:
                assert character not in '\\$`', 'shell-special char in a bare word'
                word.append(character)
                index += 1
        words.append(''.join(word))
    return words


PARSERS = [('powershell', parse_powershell), ('posix', parse_posix)]


def resume_items():
    return [Item('claude', 'command'), Item('--resume', 'flag'), Item(SESSION_ID, 'id')]


def script_items(path=SCRIPT_PATH):
    return [Item('python', 'command'), Item(path, 'path'), Item('recover-prompt', 'verb'),
            Item('0f8fad5b', 'id')]


def render_both(items):
    for shell in ('powershell', 'posix'):
        sessions_harness.render(items, shell)


@pytest.mark.parametrize('shell', ['powershell', 'posix'])
def test_render_writes_command_flag_id_bare(shell):
    assert sessions_harness.render(resume_items(), shell) == f'claude --resume {SESSION_ID}'


def test_render_quotes_a_path():
    items = [Item('python', 'command'), Item(SCRIPT_PATH, 'path')]
    expected_powershell = "python '" + SCRIPT_PATH.replace("'", "''") + "'"
    assert sessions_harness.render(items, 'powershell') == expected_powershell
    assert expected_powershell.endswith(BACKSLASH.join(["'C:", 'Us er', "o''k", "sessions.py'"]))
    assert sessions_harness.render(items, 'posix') == 'python ' + shlex.quote(SCRIPT_PATH)


@pytest.mark.parametrize('shell, parse', PARSERS)
def test_render_round_trips(shell, parse):
    for items in (resume_items(), script_items()):
        line = sessions_harness.render(items, shell)
        assert parse(line) == [item.text for item in items]


@pytest.mark.parametrize('shell, parse', PARSERS)
@pytest.mark.parametrize('path', HOSTILE_PATHS)
def test_render_round_trips_a_hostile_path(shell, parse, path):
    items = script_items(path)
    assert parse(sessions_harness.render(items, shell)) == [item.text for item in items]


def test_render_doubles_every_powershell_quote():
    for quote in POWERSHELL_QUOTES:
        line = sessions_harness.render([Item('python', 'command'), Item(f'a{quote}b', 'path')], 'powershell')
        assert line == f"python 'a{quote * 2}b'"


@pytest.mark.parametrize('kind', BARE_KINDS)
@pytest.mark.parametrize('text', FREE_TEXTS)
def test_render_refuses_free_text(kind, text):
    items = [Item('claude', 'command'), Item(text, kind)]
    if kind == 'command':
        items = [Item(text, 'command')]
    for shell in ('powershell', 'posix'):
        with pytest.raises(ValueError):
            sessions_harness.render(items, shell)


@pytest.mark.parametrize('rule', sorted(WEAK_RULES))
def test_free_texts_defeat_each_weaker_rule(rule):
    assert any(WEAK_RULES[rule](text) for text in FREE_TEXTS), f'no sample a {rule} rule would let through'


@pytest.mark.parametrize('path', ['', 'C:' + BACKSLASH + 'a"b', '-c "import os"',
                                  BACKSLASH.join(['C:', 'a b', ''])])
def test_render_refuses_a_path_powershell_5_would_resplit(path):
    with pytest.raises(ValueError):
        render_both([Item('python', 'command'), Item(path, 'path')])


@pytest.mark.parametrize('item', [Item('--a.b', 'flag'), Item('-a.b', 'flag'), Item('-a.b', 'verb')])
def test_render_refuses_a_dot_after_a_leading_dash(item):
    with pytest.raises(ValueError):
        render_both([Item('claude', 'command'), item])


def test_render_keeps_a_dot_without_a_leading_dash():
    line = sessions_harness.render([Item('pi.exe', 'command'), Item('a.b', 'verb')], 'posix')
    assert line == 'pi.exe a.b'


@pytest.mark.parametrize('text', ['a.b', 'a_b', '-abc'])
def test_render_holds_an_id_to_letters_digits_and_dashes(text):
    with pytest.raises(ValueError):
        render_both([Item('claude', 'command'), Item(text, 'id')])


@pytest.mark.parametrize('text', ['.', '..', '_claude', '-claude'])
def test_render_refuses_a_command_not_starting_with_a_letter_or_digit(text):
    with pytest.raises(ValueError):
        render_both([Item(text, 'command')])


@pytest.mark.parametrize('character', CONTROL_CHARACTERS)
def test_render_refuses_a_control_character_in_a_path(character):
    with pytest.raises(ValueError):
        render_both([Item('python', 'command'), Item(f'a{character}b', 'path')])


@pytest.mark.parametrize('item', [Item(123, 'id'), Item(None, 'path'), Item(b'claude', 'flag')])
def test_render_refuses_text_that_is_not_a_string(item):
    with pytest.raises(ValueError):
        render_both([Item('claude', 'command'), item])
    with pytest.raises(ValueError):
        render_both([Item(item.text, 'command')])


@pytest.mark.parametrize('kind', ['flag', 'id', 'verb', 'path'])
def test_render_refuses_a_first_item_that_is_not_a_command(kind):
    with pytest.raises(ValueError):
        sessions_harness.render([Item('claude', kind), Item(SESSION_ID, 'id')], 'posix')


def test_render_refuses_no_items():
    with pytest.raises(ValueError):
        sessions_harness.render([], 'posix')


def test_render_refuses_an_id_starting_with_a_dash():
    with pytest.raises(ValueError):
        sessions_harness.render([Item('claude', 'command'), Item('--resume', 'flag'),
                                 Item('-rf', 'id')], 'powershell')
    with pytest.raises(ValueError):
        sessions_harness.render([Item('-claude', 'command')], 'posix')


def test_render_refuses_an_unknown_kind():
    with pytest.raises(ValueError):
        sessions_harness.render([Item('claude', 'command'), Item('anything', 'prose')], 'posix')


def test_render_refuses_an_unknown_shell():
    with pytest.raises(ValueError):
        sessions_harness.render(resume_items(), 'cmd')


def test_default_shell_follows_the_platform(monkeypatch):
    monkeypatch.setattr(sessions_harness.os, 'name', 'nt')
    assert sessions_harness.default_shell() == 'powershell'
    monkeypatch.setattr(sessions_harness.os, 'name', 'posix')
    assert sessions_harness.default_shell() == 'posix'

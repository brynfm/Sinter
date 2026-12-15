"""j531: resume lines per harness. Renderer: argv items -> one command line, no free text."""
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
]
BARE_KINDS = ['command', 'flag', 'id', 'verb']


def parse_powershell(line):
    """Split by PowerShell's single-quote rule: bare words, '...' with '' for one quote."""
    words, index = [], 0
    while index < len(line):
        if line[index] == ' ':
            index += 1
            continue
        word = []
        if line[index] == "'":
            index += 1
            while True:
                assert index < len(line), 'unterminated quote'
                if line[index] == "'":
                    if line[index + 1:index + 2] == "'":
                        word.append("'")
                        index += 2
                        continue
                    index += 1
                    break
                word.append(line[index])
                index += 1
        else:
            while index < len(line) and line[index] != ' ':
                assert line[index] not in "'\"", 'quote inside a bare word'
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


def resume_items():
    return [Item('claude', 'command'), Item('--resume', 'flag'), Item(SESSION_ID, 'id')]


def script_items():
    return [Item('python', 'command'), Item(SCRIPT_PATH, 'path'), Item('recover-prompt', 'verb'),
            Item('0f8fad5b', 'id')]


@pytest.mark.parametrize('shell', ['powershell', 'posix'])
def test_render_writes_command_flag_id_bare(shell):
    assert sessions_harness.render(resume_items(), shell) == f'claude --resume {SESSION_ID}'


def test_render_quotes_a_path():
    items = [Item('python', 'command'), Item(SCRIPT_PATH, 'path')]
    expected_powershell = "python '" + SCRIPT_PATH.replace("'", "''") + "'"
    assert sessions_harness.render(items, 'powershell') == expected_powershell
    assert expected_powershell.endswith(BACKSLASH.join(["'C:", 'Us er', "o''k", "sessions.py'"]))
    assert sessions_harness.render(items, 'posix') == 'python ' + shlex.quote(SCRIPT_PATH)


@pytest.mark.parametrize('shell, parse', [('powershell', parse_powershell), ('posix', parse_posix)])
def test_render_round_trips(shell, parse):
    for items in (resume_items(), script_items()):
        line = sessions_harness.render(items, shell)
        assert parse(line) == [item.text for item in items]


@pytest.mark.parametrize('kind', BARE_KINDS)
@pytest.mark.parametrize('text', FREE_TEXTS)
def test_render_refuses_free_text(kind, text):
    items = [Item('claude', 'command'), Item(text, kind)]
    if kind == 'command':
        items = [Item(text, 'command')]
    for shell in ('powershell', 'posix'):
        with pytest.raises(ValueError):
            sessions_harness.render(items, shell)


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

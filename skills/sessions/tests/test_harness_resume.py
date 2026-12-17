"""j531: resume lines per harness. Renderer: argv items -> one command line, no free text. Plans: tmp project and
config root (conftest), every state folder a temp one."""
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

import harness_table
import outside_hook_core as core
import sessions
import sessions_directory
import sessions_export
import sessions_files
import sessions_harness
import sessions_publish
import sessions_role_store as roles
import sessions_store
from helpers import NOW, SID_A, SID_B, alive, jsonl, me, project, put_file, title, write_record, write_transcript
from sessions_agreement import _script_path
from sessions_base import RecordsUnavailable, Refusal
from sessions_harness import Item
from sessions_role import TABLE_UNREADABLE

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
    + [BACKSLASH.join(['C:', name, 'sessions.py']) for name in ('$(calc)', '`calc`', 'a;calc')]
    + ["/home/o'k/$(calc)/`calc`/sessions.py"]
)
# cmd.exe acts on these when a batch shim (python.bat, claude.cmd) re-reads PowerShell's unquoted argument
CMD_SPECIAL_PATHS = [BACKSLASH.join(['C:', name, 'sessions.py']) for name in ('& calc', '%PATH%', 'a^b', 'a|b', 'a<b',
                                                                              'a>b')]
CONTROL_CHARACTERS = [chr(code) for code in range(32)] + [chr(127)]
# C1 controls, line and paragraph separators, format characters (bidi override, zero width, byte order mark)
UNSEEN_CHARACTERS = [chr(0x85), chr(0x9b), chr(0x2028), chr(0x2029), chr(0x202e), chr(0x200b), chr(0xfeff)]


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


@pytest.mark.parametrize('character', UNSEEN_CHARACTERS)
def test_render_refuses_an_unseen_character_in_a_path(character):
    for shell in ('powershell', 'posix'):
        with pytest.raises(ValueError):
            sessions_harness.render([Item('python', 'command'), Item(f'a{character}b', 'path')], shell)


@pytest.mark.parametrize('path', ['-c', '-mpdb', '--help', '-'])
def test_render_refuses_a_path_starting_with_a_dash(path):
    for shell in ('powershell', 'posix'):  # quoted or not, the command reads it as an option
        with pytest.raises(ValueError):
            sessions_harness.render([Item('python', 'command'), Item(path, 'path')], shell)


@pytest.mark.parametrize('path', CMD_SPECIAL_PATHS)
def test_render_refuses_a_cmd_character_in_a_powershell_path_only(path):
    with pytest.raises(ValueError):
        sessions_harness.render(script_items(path), 'powershell')
    assert parse_posix(sessions_harness.render(script_items(path), 'posix')) == [item.text for item in script_items(path)]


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


# -- literal and target kinds, 'both' quoting (j529 spec D3) ---------------------------------------------------------

ROLE_WORDS = ('role', 'claim', '--takeover', '--to', 'resume', 'setup', '--coordinator', '--dry-run')


def role_line(*items, shell='posix', literals=ROLE_WORDS):
    return sessions_harness.render([Item('python', 'command'), *items], shell, literals=literals)


@pytest.mark.parametrize('shell', ['powershell', 'posix', 'both'])
def test_literal_kind_takes_only_listed_words(shell):
    assert role_line(Item('role', 'literal'), Item('claim', 'literal'), Item('--takeover', 'literal'),
                     shell=shell) == 'python role claim --takeover'
    for text in ('publish', 'claim;', 'claim ', ' claim', '$(claim)', 'Claim', 'claim\n', '--to=x', '"claim"'):
        with pytest.raises(ValueError):
            role_line(Item(text, 'literal'), shell=shell)
    with pytest.raises(ValueError):
        role_line(Item('role', 'literal'), literals=())


@pytest.mark.parametrize('literals', [('role', 'x y'), ('$(x)',), ('role', ''), ('-',), ('a.b',), ('Role',), 'role',
                                      ('role', 1)])
def test_literal_list_itself_is_checked(literals):
    with pytest.raises(ValueError):
        role_line(Item('python', 'flag'), literals=literals)


@pytest.mark.parametrize('shell', ['powershell', 'posix', 'both'])
def test_target_kind(shell):
    for text in ('coordinator:1', 'coordinator:codex-ab12cd34'):
        assert role_line(Item(text, 'target'), shell=shell) == f'python {text}'
    for text in ('a b:1', 'a:1:2', 'a:$(x)', ':1', '-x:1', 'a:-1', 'a:', 'a', 'a:1\n', 'a.b:1'):
        with pytest.raises(ValueError):
            role_line(Item(text, 'target'), shell=shell)


def test_both_mode_quotes_the_path():
    path = BACKSLASH.join(['C:', 'x y', 'sessions.py'])
    line = role_line(Item(path, 'path'), Item('resume', 'literal'), Item('coordinator:1', 'target'), shell='both')
    assert line == 'python "C:/x y/sessions.py" resume coordinator:1'
    assert shlex.split(line) == ['python', 'C:/x y/sessions.py', 'resume', 'coordinator:1']
    assert role_line(Item('~/.claude/skills/sessions/sessions.py', 'path'), shell='both') == \
        'python "~/.claude/skills/sessions/sessions.py"'
    for character in ('$', '`', '"', "'", '%', '&', ';', '\u00e9', '\n', '(', '!'):
        with pytest.raises(ValueError):
            role_line(Item(f'C:/a{character}b/sessions.py', 'path'), shell='both')
    for bad in ('', '-c', '--help'):
        with pytest.raises(ValueError):
            role_line(Item(bad, 'path'), shell='both')


# -- resume_plan (spec D1; T1, T2, T3, T7) ---------------------------------------------------------------------------

CLOSED = '9c1f4e2a-7b3d-4c5e-8f6a-1b2c3d4e5f60'  # weapons: closed, its transcript kept
HOLDER = '2b7e1d4c-8a3f-4b6e-9d1c-5f0a2e4b6c8d'  # a closed session whose transcript stands under a former id
FORMER = '6a5b4c3d-2e1f-4a0b-9c8d-7e6f5a4b3c2d'
LOST = '4e8a2c6f-1b3d-4f5e-8a7b-9c0d1e2f3a4b'  # closed, its transcript gone
TWIN = '4e8a2c6f-5d7e-4a1b-8c2d-3e4f5a6b7c8d'  # shares LOST's first 8
LONE = '7d3c2b1a-0f9e-4d8c-b7a6-5e4d3c2b1a09'  # closed, transcript gone, its first 8 its own
PI_ID = '0b9e2a51-3c7d-4f18-9e2a-6d5c4b3a2f10'
PI_ROW = core.PI_PREFIX + PI_ID
PI_HASHED = core.row_id('C:/pi/sessions/one.jsonl', core.PI_PREFIX)  # a path-like id: the row holds its hash
PI_NAME = 'pi:builder'
AG_ROW = 'ag-3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
AG_NAME = 'antigravity:orchestrator'
INJECTION_TITLES = [text for text in FREE_TEXTS[:8] if text not in ('a b', '')]  # spec T5's titles


def env_of(tmp_path):
    return {**me(tmp_path), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
            'SINTER_PI_STATE': str(tmp_path / 'pi-state')}


def transcript(tmp_path, sid):
    """An empty transcript file under <config>/projects/x: found, no title."""
    write_transcript(tmp_path, sid, b'', folder='x')


def setting(tmp_path):
    """guns running (the caller); weapons closed with its transcript."""
    folder = project(tmp_path)
    write_record(tmp_path, 100, SID_A)
    put_file(tmp_path, SID_A, 'Guns.', name='guns')
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    put_file(tmp_path, CLOSED, 'Weapons.', name='weapons')
    transcript(tmp_path, CLOSED)
    return folder


def ended(tmp_path, row, path):
    """An outside row's state: seen and ended two hours before NOW, so not running."""
    stamp = (NOW - timedelta(hours=2)).strftime(core.STAMP_FORMAT)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({core.KEY_PROJECT: str(project(tmp_path)), core.KEY_SEEN_AT: stamp,
                                core.KEY_ENDED_AT: stamp}), encoding='utf-8')


def pi_row(tmp_path, row=PI_ROW, name=PI_NAME, closed=True, **fields):
    put_file(tmp_path, row, None, name=name, **fields)
    if closed:
        ended(tmp_path, row, core.state_file(tmp_path / 'pi-state', row))


def ag_row(tmp_path, name=AG_NAME):
    put_file(tmp_path, AG_ROW, None, name=name)
    ended(tmp_path, AG_ROW, tmp_path / 'ag-state' / 'chats' / f'{AG_ROW}.json')


def plan_of(tmp_path, target):
    return sessions_harness.resume_plan(tmp_path, env_of(tmp_path), NOW, target, state_of=alive)


def narrow_pi_ids(tmp_path, monkeypatch):
    """A table whose Pi id_pattern no row hash can match (a UUID): Pi's own id then tells itself from a hash."""
    data = json.loads(harness_table.TABLE_FILE.read_text(encoding='utf-8'))
    data['harnesses']['pi']['resume']['id_pattern'] = data['harnesses']['claude']['resume']['id_pattern']
    path = tmp_path / 'harnesses.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    monkeypatch.setattr(harness_table, 'TABLE_FILE', path)


def fields(plan):
    return (plan.harness, plan.label, plan.mode, plan.argv, plan.cwd, plan.reason, plan.recover, plan.picker)


def test_resume_resolves_a_name_a_hex_key_a_pi_row_and_an_ag_row(tmp_path):
    setting(tmp_path)
    pi_row(tmp_path)
    ag_row(tmp_path)
    found = [plan_of(tmp_path, target) for target in ('weapons', CLOSED[:8], PI_NAME, PI_ROW[:11], AG_NAME)]
    assert [(plan.harness, plan.name) for plan in found] == [
        ('claude', 'weapons'), ('claude', 'weapons'), ('pi', PI_NAME), ('pi', PI_NAME), ('antigravity', AG_NAME)]


def test_resume_refuses_an_unknown_target(tmp_path):
    setting(tmp_path)
    with pytest.raises(Refusal):
        plan_of(tmp_path, 'nobody')


@pytest.mark.parametrize('verb', ['run_adopt', 'run_forget', 'run_recover_prompt'])
@pytest.mark.parametrize('target', [PI_NAME, AG_NAME])
def test_adopt_forget_recover_prompt_still_refuse_outside_rows(tmp_path, verb, target):
    folder = setting(tmp_path)
    pi_row(tmp_path)
    ag_row(tmp_path)
    with pytest.raises(Refusal):
        getattr(sessions, verb)(tmp_path, env_of(tmp_path), NOW, target, state_of=alive)
    assert {PI_ROW, AG_ROW} <= set(sessions.load_session_files(folder))


def test_claude_with_transcript_resumes(tmp_path):
    folder = setting(tmp_path)
    assert fields(plan_of(tmp_path, 'weapons')) == (
        'claude', 'Claude Code', 'resume', ('claude', '--resume', CLOSED), str(folder), None, None, None)


def test_claude_with_only_a_former_id_transcript_resumes_that_id(tmp_path):
    folder = setting(tmp_path)
    put_file(tmp_path, HOLDER, 'Maps.', name='maps', formerIds=[FORMER])
    transcript(tmp_path, FORMER)
    plan = plan_of(tmp_path, 'maps')
    assert (plan.mode, plan.argv, plan.cwd) == ('resume', ('claude', '--resume', FORMER), str(folder))


def test_claude_without_transcript_recovers(tmp_path):
    folder = setting(tmp_path)
    put_file(tmp_path, LOST, 'Lost.', name='lost')
    assert fields(plan_of(tmp_path, 'lost')) == (
        'claude', 'Claude Code', 'recover', None, str(folder), sessions_harness.TRANSCRIPT_GONE,
        ('python', _script_path(tmp_path), 'recover-prompt', LOST[:8]), None)
    directory = sessions.build_directory(tmp_path, env_of(tmp_path), NOW, alive)
    gone = {entry.session_id: entry.transcript_gone for entry in (*directory.dormant, *directory.old)}
    assert (gone[LOST], gone[CLOSED]) == (True, False)  # the plan and the directory agree


def test_claude_folder_gone_recovers(tmp_path):
    folder = setting(tmp_path)
    away = str(tmp_path / 'gone')
    put_file(tmp_path, LOST, 'Lost.', name='lost', cwd=away)
    transcript(tmp_path, LOST)
    plan = plan_of(tmp_path, 'lost')
    assert (plan.mode, plan.argv, plan.reason, plan.cwd, plan.recover[-2:]) == (
        'recover', None, f'folder gone: {away}', str(folder), ('recover-prompt', LOST[:8]))


def test_claude_transcript_and_folder_gone_says_transcript_gone(tmp_path):
    """T2-M1: the board's word for the same session."""
    folder = setting(tmp_path)
    put_file(tmp_path, LOST, 'Lost.', name='lost', cwd=str(tmp_path / 'gone'))
    plan = plan_of(tmp_path, 'lost')
    assert (plan.mode, plan.reason, plan.cwd) == ('recover', sessions_harness.TRANSCRIPT_GONE, str(folder))


def test_no_stored_folder_says_so(tmp_path):
    """T2-M2: an empty stored folder never prints 'folder gone: ' with nothing after it."""
    folder = setting(tmp_path)
    put_file(tmp_path, LOST, 'Lost.', name='lost', cwd='')
    transcript(tmp_path, LOST)
    pi_row(tmp_path, cwd='')
    for target in ('lost', PI_NAME):
        plan = plan_of(tmp_path, target)
        assert (plan.reason, plan.cwd) == (sessions_harness.NO_FOLDER, str(folder)), target


def test_running_session_plans_running(tmp_path):
    setting(tmp_path)
    plan = plan_of(tmp_path, 'guns')
    assert (plan.mode, plan.argv, plan.reason, plan.recover, plan.picker) == ('running', None, 'running', None, None)


def test_running_pi_row_plans_running(tmp_path):
    setting(tmp_path)
    pi_row(tmp_path, closed=False)  # never seen since join: live by the board's rule
    assert (plan_of(tmp_path, PI_NAME).mode, plan_of(tmp_path, PI_NAME).harness) == ('running', 'pi')


def test_unreadable_records_plan_as_closed_with_the_reason(tmp_path, monkeypatch):
    folder = setting(tmp_path)

    def unreadable(root, stamp):
        raise RecordsUnavailable('no records')

    monkeypatch.setattr(sessions_directory, 'load_records', unreadable)
    plan = plan_of(tmp_path, 'guns')
    assert (plan.mode, plan.argv, plan.cwd, plan.reason) == (
        'resume', ('claude', '--resume', SID_A), str(folder), sessions_harness.RECORDS_UNREADABLE)
    put_file(tmp_path, LOST, 'Lost.', name='lost')
    assert plan_of(tmp_path, 'lost').reason == 'transcript gone; records unreadable'


def test_pi_row_with_its_own_id_uses_the_picker_under_the_shipped_table(tmp_path):
    """Spec R2: the shipped Pi id_pattern matches a row hash (61 hex), so no Pi row id is known to be Pi's own."""
    folder = setting(tmp_path)
    pi_row(tmp_path)
    assert fields(plan_of(tmp_path, PI_NAME)) == (
        'pi', 'Pi', 'picker', None, str(folder), sessions_harness.ID_NOT_KEPT, None, ('pi', '--resume'))


def test_pi_row_with_its_own_id_resumes_unchecked(tmp_path, monkeypatch):
    folder = setting(tmp_path)
    narrow_pi_ids(tmp_path, monkeypatch)
    pi_row(tmp_path)
    plan = plan_of(tmp_path, PI_NAME)
    assert fields(plan) == ('pi', 'Pi', 'resume', ('pi', '--session', PI_ID), str(folder),
                            sessions_harness.UNCHECKED, None, ('pi', '--resume'))
    assert sessions_harness.plan_lines(plan, 'posix') == [f'resume: pi --session {PI_ID}  (run in {folder})',
                                                          f'Pi keeps its own list: pi --resume  (run in {folder})']


@pytest.mark.parametrize('narrow', [False, True])
def test_pi_row_with_a_hashed_id_uses_the_picker(tmp_path, monkeypatch, narrow):
    folder = setting(tmp_path)
    if narrow:
        narrow_pi_ids(tmp_path, monkeypatch)
    pi_row(tmp_path, row=PI_HASHED)
    assert fields(plan_of(tmp_path, PI_NAME)) == (
        'pi', 'Pi', 'picker', None, str(folder), sessions_harness.ID_NOT_KEPT, None, ('pi', '--resume'))


@pytest.mark.parametrize('narrow', [False, True])
def test_pi_folder_gone_uses_the_picker(tmp_path, monkeypatch, narrow):
    folder = setting(tmp_path)
    if narrow:
        narrow_pi_ids(tmp_path, monkeypatch)
    away = str(tmp_path / 'gone')
    pi_row(tmp_path, cwd=away)
    assert fields(plan_of(tmp_path, PI_NAME)) == (
        'pi', 'Pi', 'picker', None, str(folder), f'folder gone: {away}', None, ('pi', '--resume'))


def test_codex_member_uses_the_picker():
    plan = sessions_harness.member_plan('codex')
    assert fields(plan) == ('codex', 'Codex', 'picker', None, None, sessions_harness.ID_NOT_KEPT, None,
                            ('codex', 'resume'))


def test_antigravity_cannot_resume(tmp_path):
    setting(tmp_path)
    ag_row(tmp_path)
    plan = plan_of(tmp_path, AG_NAME)
    assert (plan.harness, plan.mode, plan.argv, plan.recover, plan.picker, plan.reason) == (
        'antigravity', 'none', None, None, None, sessions_harness.NO_RESUME)


def test_unknown_harness_name_cannot_resume():
    plan = sessions_harness.member_plan('nonharness')
    assert (plan.harness, plan.label, plan.mode, plan.argv, plan.picker, plan.reason) == (
        'nonharness', 'nonharness', 'none', None, None, sessions_harness.UNKNOWN_HARNESS)


def test_recover_carries_the_longer_key_when_8_is_shared(tmp_path):
    setting(tmp_path)
    put_file(tmp_path, LOST, 'Lost.', name='lost')
    put_file(tmp_path, TWIN, 'Twin.', name='twin')
    assert plan_of(tmp_path, 'lost').recover[-1] == LOST[:13]


def test_short_id_resolves_back_to_its_session(tmp_path):
    folder = setting(tmp_path)
    for sid, name in ((LOST, 'lost'), (TWIN, 'twin'), (LONE, 'lone')):
        put_file(tmp_path, sid, 'Closed.', name=name)
    directory = sessions.build_directory(tmp_path, env_of(tmp_path), NOW, alive)
    files = sessions.load_session_files(folder)
    for name, sid, length in (('lost', LOST, 13), ('lone', LONE, 8)):
        key = plan_of(tmp_path, name).recover[-1]
        assert (key, sessions.resolve_session(directory, key, files=files).session_id) == (sid[:length], sid)


def test_short_id_keeps_eight_unless_another_shares_them():
    assert sessions_harness.short_id(LOST, [LOST, CLOSED]) == LOST[:8]
    assert sessions_harness.short_id(LOST, [LOST, TWIN.upper()]) == LOST[:13]


def test_session_word_takes_the_longer_key_for_an_unnamed_sessions_stand_in(tmp_path):
    folder = setting(tmp_path)
    put_file(tmp_path, LOST, 'Closed.')
    put_file(tmp_path, TWIN, 'Closed.', name='twin')
    directory = sessions.build_directory(tmp_path, env_of(tmp_path), NOW, alive)
    files = sessions.load_session_files(folder)
    word = sessions_harness.session_word(LOST[:8], LOST, directory, files)  # resolve_session's Who.name, no name
    assert (word, sessions.resolve_session(directory, word, files=files).session_id) == (LOST[:13], LOST)


def test_session_word_never_takes_a_name_an_outside_row_id_starts_with(tmp_path):
    folder = setting(tmp_path)
    pi_row(tmp_path)
    directory = sessions.build_directory(tmp_path, env_of(tmp_path), NOW, alive)
    files = sessions.load_session_files(folder)
    name = PI_ROW[:12].upper()  # the resolver reads it as the Pi row's id start (casefold)
    word = sessions_harness.session_word(name, CLOSED, directory, files)
    assert (word, sessions.resolve_session(directory, word, files=files).session_id) == (CLOSED[:8], CLOSED)



def test_resume_refuses_in_one_line_when_the_table_is_damaged(tmp_path, monkeypatch, capsys):
    setting(tmp_path)
    path = tmp_path / 'broken.json'
    path.write_text('{"schema_version": 1, "harnesses": ', encoding='utf-8')
    monkeypatch.setattr(harness_table, 'TABLE_FILE', path)
    with pytest.raises(harness_table.HarnessTableError) as damaged:
        harness_table.names()
    for as_json in (False, True):
        with pytest.raises(Refusal) as refused:
            sessions_harness.run_resume(tmp_path, env_of(tmp_path), NOW, 'weapons', as_json, 'posix', state_of=alive)
        assert str(refused.value) == TABLE_UNREADABLE.format(path=path, reason=damaged.value.reason)
    assert capsys.readouterr().out == ''


def test_resume_refuses_in_one_line_a_line_render_cannot_write(tmp_path, monkeypatch, capsys):
    setting(tmp_path)
    put_file(tmp_path, LOST, 'Closed.', name='lost')  # transcript gone: a recover line with the script path
    monkeypatch.setattr(sessions_harness, '_script_path', lambda root: 'C:/a"b/sessions.py')
    with pytest.raises(Refusal) as refused:
        sessions_harness.run_resume(tmp_path, env_of(tmp_path), NOW, 'lost', False, 'posix', state_of=alive)
    assert '\n' not in str(refused.value) and capsys.readouterr().out == ''


def test_resume_help_says_it_brings_the_database_forward():
    """The store's read path upgrades this project's own older database, as every read verb does."""
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers()
    sessions_harness.add_resume_parser(commands)
    help_text = next(action.help for action in commands._choices_actions if action.dest == 'resume')
    assert "bringing this project's own older database forward" in help_text

def test_modules_import_in_either_order():
    skill = str(Path(sessions_harness.__file__).resolve().parent)
    for first, second in (('sessions_harness', 'sessions_adopt'), ('sessions_adopt', 'sessions_harness')):
        code = f'import sys; sys.path.insert(0, {skill!r}); import {first}; import {second}'
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr


def test_harness_module_imports_follow_the_rules():
    """No module-level sessions_adopt import (a cycle once adopt prints plans); harness_table only as a module."""
    import ast
    tree = ast.parse(Path(sessions_harness.__file__).read_text(encoding='utf-8'))
    top = [node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))]
    imported = {alias.name for node in top if isinstance(node, ast.Import) for alias in node.names}
    from_modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert 'harness_table' in imported and 'harness_table' not in from_modules
    assert 'sessions_adopt' not in imported | {node.module for node in top if isinstance(node, ast.ImportFrom)}


@pytest.mark.skipif(os.name != 'nt', reason='PowerShell: Windows only')
def test_all_hex_id_survives_powershell():
    line = f"& '{sys.executable}' -c 'import sys; print(*sys.argv[1:])' 1234567d 12345e67"
    result = subprocess.run(['powershell', '-NoProfile', '-Command', line], capture_output=True, text=True,
                            timeout=120)
    assert result.stdout.split() == ['1234567d', '12345e67'], result.stderr


def test_plan_lines_for_each_mode():
    folder = 'C:/work/Acme'
    plan = sessions_harness.Plan
    argv = ('claude', '--resume', SESSION_ID)
    resume = plan('claude', 'Claude Code', 'weapons', 'resume', argv, folder, None, None, None)
    recover = plan('claude', 'Claude Code', 'lost', 'recover', None, folder, 'transcript gone',
                   ('python', SCRIPT_PATH, 'recover-prompt', '0f8fad5b'), None)
    picker = plan('codex', 'Codex', 'Codex', 'picker', None, None, 'id not kept', None, ('codex', 'resume'))
    running = plan('claude', 'Claude Code', 'guns', 'running', None, folder, 'running', None, None)
    cannot = plan('antigravity', 'Antigravity', AG_NAME, 'none', None, folder, 'no resume command', None, None)
    unread = plan('claude', 'Claude Code', 'weapons', 'resume', argv, folder, 'records unreadable', None, None)
    lines = sessions_harness.plan_lines
    head = f'transcript gone: start a new chat in {folder} and paste what this prints:'
    assert lines(resume, 'posix') == [f'resume: claude --resume {SESSION_ID}  (run in {folder})']
    assert lines(recover, 'posix') == [head, f'python {shlex.quote(SCRIPT_PATH)} recover-prompt 0f8fad5b']
    assert lines(recover, 'powershell') == [head, "python '" + SCRIPT_PATH.replace("'", "''")
                                            + "' recover-prompt 0f8fad5b"]
    assert lines(picker, 'posix') == ['Codex keeps its own list: codex resume  (run in this folder)']
    assert lines(running, 'posix') == ['guns is running.']
    assert lines(cannot, 'posix') == ['Antigravity: cannot be resumed (no resume command).']
    assert lines(unread, 'posix') == [f'resume: claude --resume {SESSION_ID}  (run in {folder})',
                                      'Running sessions could not be read: weapons may still be open.']


RECOVER_ITEMS = ('python', SCRIPT_PATH, 'recover-prompt', '0f8fad5b')
PASTE = 'start a new chat in C:/work/Acme and paste what this prints:'


@pytest.mark.parametrize('reason, head', [
    ('transcript gone', 'transcript gone'),
    ('no folder kept', 'no folder kept'),
    ('id not kept', 'id not usable'),  # the id stands; the table or the renderer refuses it
    ('folder gone: C:/old' + chr(10) + 'Acme', 'folder gone (C:/old Acme)'),  # one ': ', the folder one line
    ('folder gone: C:/old; records unreadable', 'folder gone (C:/old)'),
])
def test_recover_head_is_one_text_per_reason(reason, head):
    plan = sessions_harness.Plan('claude', 'Claude Code', 'lost', 'recover', None, 'C:/work/Acme', reason,
                                 RECOVER_ITEMS, None)
    assert sessions_harness.plan_lines(plan, 'posix')[0] == f'{head}: {PASTE}'


def test_plan_lines_fold_a_folder_to_one_line():
    folder = 'C:/work/a' + chr(10) + 'b'
    argv = ('claude', '--resume', SESSION_ID)
    plan = sessions_harness.Plan
    resume = plan('claude', 'Claude Code', 'weapons', 'resume', argv, folder, None, None, None)
    recover = plan('claude', 'Claude Code', 'lost', 'recover', None, folder, 'transcript gone', RECOVER_ITEMS, None)
    picker = plan('codex', 'Codex', 'Codex', 'picker', None, folder, 'id not kept', None, ('codex', 'resume'))
    assert sessions_harness.plan_lines(resume, 'posix') == [f'resume: claude --resume {SESSION_ID}  (run in C:/work/a b)']
    assert sessions_harness.plan_lines(recover, 'posix')[0] == ('transcript gone: start a new chat in C:/work/a b and '
                                                                 'paste what this prints:')
    assert sessions_harness.plan_lines(picker, 'posix') == ['Codex keeps its own list: codex resume  (run in C:/work/a b)']


@pytest.mark.parametrize('name', INJECTION_TITLES)
def test_no_command_line_holds_the_session_name(tmp_path, name):
    project(tmp_path)
    write_record(tmp_path, 100, SID_A)
    put_file(tmp_path, SID_A, 'Guns.', name=name)  # running
    put_file(tmp_path, CLOSED, 'Weapons.', name=name)  # resume
    transcript(tmp_path, CLOSED)
    put_file(tmp_path, LOST, 'Lost.', name=name)  # recover: transcript gone
    put_file(tmp_path, HOLDER, 'Maps.', name=name, cwd=str(tmp_path / 'gone'))  # recover: folder gone
    transcript(tmp_path, HOLDER)
    pi_row(tmp_path, name=name)  # picker
    ag_row(tmp_path, name=name)  # none
    one_line = ' '.join(name.split())
    modes = set()
    for key in (SID_A[:8], CLOSED[:8], LOST[:8], HOLDER[:8], PI_ROW[:11], AG_ROW[:11]):
        plan = plan_of(tmp_path, key)
        modes.add(plan.mode)
        for shell in sessions_harness.SHELLS:
            for line in sessions_harness.plan_lines(plan, shell):
                if plan.mode == 'running':
                    assert line == f'{one_line} is running.'
                else:
                    assert name not in line and one_line not in line, line
    assert modes == set(sessions_harness.MODES)


# -- the verb (spec D4, T8, T9) ---------------------------------------------------------------------------------------

PI_CALLER = {'PI_CODING_AGENT': 'true', 'PI_SESSION_ID': '7c1e9a20-3b4d-4f5e-8a6b-9c0d1e2f3a4b'}
AG_CALLER = {'ANTIGRAVITY_CONVERSATION_ID': 'c1'}
JSON_KEYS = ['harness', 'label', 'mode', 'argv', 'cwd', 'reason', 'recover']
RESUME_ONLY_KEYS = {'argv', 'recover', 'cwd'}
RECENT = (NOW - timedelta(days=1)).strftime('%Y-%m-%dT%H:%M:%SZ')


def every_mode(tmp_path):
    """guns running, weapons resumable, lost recoverable, a Pi row (picker), an AG row (none)."""
    folder = setting(tmp_path)
    put_file(tmp_path, LOST, 'Lost.', name='lost')
    pi_row(tmp_path)
    ag_row(tmp_path)
    return folder


def resumed(tmp_path, capsys, target, as_json=False, shell='posix'):
    capsys.readouterr()
    assert sessions_harness.run_resume(tmp_path, env_of(tmp_path), NOW, target, as_json, shell, state_of=alive) == 0
    out = capsys.readouterr().out
    return json.loads(out) if as_json else out


def outside_env(tmp_path, extra):
    """A caller without CLAUDE_PID: its folder is the current directory (the test moves there)."""
    return {'CLAUDE_CONFIG_DIR': str(tmp_path), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
            'SINTER_PI_STATE': str(tmp_path / 'pi-state'), **extra}


def snapshot(tmp_path):
    return {str(path.relative_to(tmp_path)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(tmp_path.rglob('*')) if path.is_file()}


def keys_in(value):
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in keys_in(item)}
    if isinstance(value, list):
        return {key for item in value for key in keys_in(item)}
    return set()


def test_resume_prints_each_mode(tmp_path, capsys):
    folder = every_mode(tmp_path)
    script = shlex.quote(_script_path(tmp_path))
    assert resumed(tmp_path, capsys, 'guns') == 'guns is running.\n'
    assert resumed(tmp_path, capsys, 'weapons') == f'resume: claude --resume {CLOSED}  (run in {folder})\n'
    assert resumed(tmp_path, capsys, 'lost') == (
        f'transcript gone: start a new chat in {folder} and paste what this prints:\n'
        f'python {script} recover-prompt {LOST[:8]}\n')
    assert resumed(tmp_path, capsys, PI_NAME) == f'Pi keeps its own list: pi --resume  (run in {folder})\n'
    assert resumed(tmp_path, capsys, AG_NAME) == 'Antigravity: cannot be resumed (no resume command).\n'


def test_resume_json_shape(tmp_path, capsys):
    folder = every_mode(tmp_path)
    for target in ('guns', 'weapons', 'lost', PI_NAME, AG_NAME):
        assert list(resumed(tmp_path, capsys, target, as_json=True)) == JSON_KEYS, target
    assert resumed(tmp_path, capsys, 'weapons', as_json=True) == {
        'harness': 'claude', 'label': 'Claude Code', 'mode': 'resume', 'argv': ['claude', '--resume', CLOSED],
        'cwd': str(folder), 'reason': None, 'recover': None}
    assert resumed(tmp_path, capsys, 'lost', as_json=True) == {
        'harness': 'claude', 'label': 'Claude Code', 'mode': 'recover', 'argv': None, 'cwd': str(folder),
        'reason': 'transcript gone', 'recover': ['python', _script_path(tmp_path), 'recover-prompt', LOST[:8]]}


def test_resume_runs_for_a_pi_caller_and_an_antigravity_caller(tmp_path, monkeypatch, capsys):
    """Dispatched before the Pi and AG gates (spec D4, F7); `role join` from the same caller stays refused."""
    folder = every_mode(tmp_path)
    monkeypatch.chdir(folder)
    for markers, extra in ((set(), PI_CALLER), ({'agy'}, {}), (set(), AG_CALLER)):
        monkeypatch.setattr(sessions_directory, '_markers_above', lambda found=markers: set(found))
        said = outside_env(tmp_path, extra)
        capsys.readouterr()
        assert sessions.main(['resume', 'weapons', '--shell', 'posix'], said, NOW) == 0, extra or markers
        assert capsys.readouterr().out == f'resume: claude --resume {CLOSED}  (run in {folder})\n'
        assert sessions.main(['role', 'join', 'coordinator'], said, NOW) == 2, extra or markers


def test_resume_unknown_target_is_refused(tmp_path, monkeypatch, capsys):
    folder = every_mode(tmp_path)
    monkeypatch.chdir(folder)
    said = outside_env(tmp_path, {})
    capsys.readouterr()
    assert sessions.main(['resume', 'nobody'], said, NOW) == 2
    text = capsys.readouterr().out
    assert 'nobody' in text and 'resume:' not in text
    assert sessions.main(['resume', 'nobody', '--json'], said, NOW) == 2
    assert list(json.loads(capsys.readouterr().out)) == ['error']


def test_resume_writes_nothing(tmp_path, monkeypatch, capsys):
    folder = every_mode(tmp_path)
    monkeypatch.chdir(folder)
    before = snapshot(tmp_path)
    database = str((folder / sessions_files.DATABASE).relative_to(tmp_path))
    assert database in before
    for target in ('guns', 'weapons', 'lost', PI_NAME, AG_NAME):
        for as_json in (False, True):
            resumed(tmp_path, capsys, target, as_json=as_json)
            assert sessions.main(['resume', target] + (['--json'] if as_json else []), outside_env(tmp_path, {}),
                                 NOW) == 0
    assert snapshot(tmp_path) == before


def test_board_and_export_hold_no_resume_data(tmp_path, capsys):
    """T9: argv, recover and cwd appear only in `resume`: not in board --json, the dashboard's data, export."""
    folder = every_mode(tmp_path)
    put_file(tmp_path, LONE, 'Lone.', name='lone', updatedAt=RECENT)  # transcript gone, closed lately: board hint
    capsys.readouterr()
    assert sessions.run_board(tmp_path, me(tmp_path), NOW, alive, as_json=True) == 0
    board = json.loads(capsys.readouterr().out)
    dashboard = sessions_publish.dashboard_data(board, None, NOW)
    assert sessions_export.run_export(tmp_path, me(tmp_path), NOW, True, None, None, True) == 0
    exported = json.loads(capsys.readouterr().out)
    script = _script_path(tmp_path)
    for data in (board, dashboard, exported):
        text = json.dumps(data)
        assert not keys_in(data) & RESUME_ONLY_KEYS
        assert not re.search(r'--resume [0-9A-Za-z-]+|recover-prompt [0-9a-f]{8}', text), text
        assert script not in text and json.dumps(script)[1:-1] not in text
    assert sessions.run_board(tmp_path, me(tmp_path), NOW, alive) == 0
    assert 'transcript gone: recover-prompt' in capsys.readouterr().out
    assert sessions_harness.resume_plan(tmp_path, me(tmp_path), NOW, 'lone', state_of=alive).cwd == str(folder)


# -- plan_for_row and `resume R:M` (j529 spec D6; T12) ---------------------------------------------------------------

def member(folder, role_name, member_id, harness, conversation=None):
    """A role member; a conversation id -> its session row (Claude), none -> no row (Codex)."""
    with sessions_files._writing(folder) as conn:
        row = sessions_store.key_of(conn, conversation) if conversation else None
        roles.add_member(conn, roles.Member(role_name, member_id, row, harness, None, None, 'x', '2026-12-14T10:00',
                                            'session', None))
    return member_id


def row_of(folder, conversation):
    with sessions_files._writing(folder) as conn:
        return str(sessions_store.key_of(conn, conversation))


def test_plan_for_row_equals_resume_plan(tmp_path):
    every_mode(tmp_path)
    env = env_of(tmp_path)
    for target in ('guns', 'weapons', 'lost', PI_NAME, AG_NAME):
        caller = sessions_directory.find_caller(tmp_path, env, need_records=False)
        directory = sessions_directory.build_directory(tmp_path, env, NOW, alive, caller=caller)
        files = sessions_files.load_session_files(caller.root)
        who = sessions_harness.resolve_session(directory, target, files=files, antigravity=True)
        assert sessions_harness.plan_for_row(directory, files, who.session_id, tmp_path, who.name) == \
            plan_of(tmp_path, target), target


def test_resume_role_member_claude(tmp_path, capsys):
    folder = setting(tmp_path)
    put_file(tmp_path, LOST, 'Lost.', name='lost')
    for conversation, by_name in ((CLOSED, 'weapons'), (LOST, 'lost')):
        row = row_of(folder, conversation)
        member(folder, 'coordinator', row, 'claude', conversation)
        assert plan_of(tmp_path, f'coordinator:{row}') == plan_of(tmp_path, by_name)
    assert resumed(tmp_path, capsys, f'coordinator:{row_of(folder, CLOSED)}') == resumed(tmp_path, capsys, 'weapons')


def test_resume_role_member_codex_uses_picker(tmp_path):
    folder = setting(tmp_path)
    member(folder, 'coordinator', 'codex-ab12cd34', 'codex')
    plan = plan_of(tmp_path, 'coordinator:codex-ab12cd34')
    assert plan == sessions_harness.member_plan('codex')
    assert (plan.mode, plan.argv, plan.recover) == ('picker', None, None)


@pytest.mark.parametrize('target', ['coordinator:999', 'reviewer:1', 'coordinator:codex-00000000'])
def test_resume_unknown_role_member_refused(tmp_path, target):
    folder = setting(tmp_path)
    member(folder, 'coordinator', row_of(folder, CLOSED), 'claude', CLOSED)
    with pytest.raises(Refusal):
        plan_of(tmp_path, target)


def test_session_named_with_a_colon_resolves_by_name(tmp_path):
    folder = setting(tmp_path)
    put_file(tmp_path, HOLDER, 'Maps.', name='coordinator:maps')
    transcript(tmp_path, HOLDER)
    member(folder, 'coordinator', row_of(folder, CLOSED), 'claude', CLOSED)
    plan = plan_of(tmp_path, 'coordinator:maps')
    assert (plan.name, plan.mode, plan.argv) == ('coordinator:maps', 'resume', ('claude', '--resume', HOLDER))

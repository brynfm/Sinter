"""`recover-prompt` names the closed session by its id key, never its title: the prompt is pasted into a new chat that
runs its commands, so a title such as `x" & calc & "` must never ride into a shell. Config root and project are tmp."""
import re

import pytest

import sessions
from helpers import NOW, SID_B, alive, me, project, put_file
from sessions_adopt import rebuild_steps
from sessions_files import load_session_files
from test_transcript_gone import SID_E, STATUS, recover, setting

# Spec T5's injection forms; the newline one avoids prose words ("one") the rebuild steps hold anyway.
INJECTION_TITLES = ['x" & calc & "', '$(calc)', '`calc`', '%PATH%', '^', 'calc\n$(calc)']
TWIN = '9c1f4e2a-1d2e-4f3a-8b4c-5d6e7f8a9b0c'  # closed, shares SID_E's first 8
ADOPT = re.compile(r' adopt (\S+) ')


def fragments(name):
    """Each whitespace-free piece of a title; a lone `"` is left out: command lines quote the script path."""
    return [piece for piece in name.split() if piece != '"']


def command_lines(text):
    return [line for line in text.splitlines() if 'sessions.py' in line]


def prompt(tmp_path, capsys, target='weapons'):
    capsys.readouterr()
    assert recover(tmp_path, target) == 0
    return capsys.readouterr().out


def test_recover_prompt_adopts_by_hex(tmp_path, capsys):
    setting(tmp_path)
    out = prompt(tmp_path, capsys)
    assert f'python "{sessions._script_path(tmp_path)}" adopt {SID_E[:8]} (the user agreed' in out
    assert 'adopt "' not in out


@pytest.mark.parametrize('name', INJECTION_TITLES)
def test_recover_prompt_keeps_the_name_only_in_prose(tmp_path, capsys, name):
    setting(tmp_path)
    put_file(tmp_path, SID_E, 'Weapons.', name=name, status=STATUS)
    out = prompt(tmp_path, capsys, SID_E[:8])
    one_line = ' '.join(name.split())
    lines = out.splitlines()
    head, sentence = lines[0], next(line for line in lines if line.startswith('You take over the session'))
    assert head.startswith(f'"{one_line}" ({SID_E[:8]}): ')
    assert sentence == f'You take over the session "{one_line}", whose conversation is lost. In order:'
    rest = [line for line in lines if line not in (head, sentence)]
    for piece in fragments(name):
        assert not [line for line in rest if piece in line], piece
    assert [match for line in command_lines(out) for match in ADOPT.findall(line)] == [SID_E[:8]]


@pytest.mark.parametrize('name', INJECTION_TITLES)
def test_rebuild_steps_commands_hold_no_title(tmp_path, name):
    setting(tmp_path)
    put_file(tmp_path, SID_E, 'Weapons.', name=name, status={**STATUS, 'doing': name})
    file = load_session_files(project(tmp_path))[SID_E]
    for adopted_role in (None, '', 'tests'):
        commands = command_lines('\n'.join(rebuild_steps(tmp_path, file, adopted_role=adopted_role)))
        assert len(commands) >= 3
        for piece in fragments(name):
            assert not [line for line in commands if piece in line], piece


def test_adopt_by_that_hex_adopts_the_right_session(tmp_path, capsys):
    setting(tmp_path)
    key, = ADOPT.findall(prompt(tmp_path, capsys))
    assert sessions.run_adopt(tmp_path, me(tmp_path, SID_B, 101), NOW, key, state_of=alive) == 0
    assert capsys.readouterr().out.startswith('Adopted weapons')
    files = load_session_files(project(tmp_path))
    assert SID_E not in files and SID_E in files[SID_B].former_ids


def test_recover_prompt_carries_the_longer_key_when_another_id_shares_the_8(tmp_path, capsys):
    setting(tmp_path)
    put_file(tmp_path, TWIN, 'Twin.', name='twin')
    key, = ADOPT.findall(prompt(tmp_path, capsys))
    assert key == SID_E[:13]
    assert sessions.run_adopt(tmp_path, me(tmp_path, SID_B, 101), NOW, key, state_of=alive) == 0
    assert capsys.readouterr().out.startswith('Adopted weapons')
    assert TWIN in load_session_files(project(tmp_path))

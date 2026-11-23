"""j151 / GitHub #43: a closed session whose transcript is gone (swept by a managed cleanupPeriodDays, deleted, a disk
lost) keeps its role file: check, the board and the listing name it, and `recover-prompt` prints a paste-ready prompt
for a new session to adopt it and rebuild its context from durable sources. Config root and project are tmp."""
import json

import pytest

import sessions
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, alive, jsonl, me, put_file, title, write_record, write_transcript
from test_check import checked_session

SID_E = '9c1f4e2a-7b3d-4c5e-8f6a-1b2c3d4e5f60'  # the lost session: closed, its file kept, its transcript gone
STATUS = {'doing': 'attachments task 6', 'next': ['task 7'], 'stuck': '', 'at': '2026-10-06T15:00:00Z'}
SENTINEL = 'SENTINEL-NOTE-BODY-never-printed'


def setting(root, lost_transcript=False, former=None, held=True):
    """guns (100, the caller) and ships (101) running, ships with a file and no transcript; weapons closed with a
    file and a status line (none without `held`), its transcript gone unless `lost_transcript`; maps closed with its
    transcript."""
    write_record(root, 100, SID_A)
    write_transcript(root, SID_A, jsonl(title(SID_A, 'guns')))
    write_record(root, 101, SID_B)
    put_file(root, SID_B, 'Ships.', name='ships')
    put_file(root, SID_A, 'Guns.', name='guns')
    if lost_transcript:
        write_transcript(root, SID_E, jsonl(title(SID_E, 'weapons')))
    put_file(root, SID_E, 'Weapons: guns, attachments.', name='weapons', **({'status': STATUS} if held else {}),
             **({'formerIds': former} if former else {}))
    write_transcript(root, SID_C, jsonl(title(SID_C, 'maps')))
    put_file(root, SID_C, 'Maps.', name='maps')


def listing(root):
    return sessions.format_directory(sessions.build_directory(root, me(root), NOW, alive))


def board(root, capsys, as_json=False):
    capsys.readouterr()
    assert sessions.run_board(root, me(root), NOW, alive, as_json=as_json) == 0
    out = capsys.readouterr().out
    return json.loads(out) if as_json else out


def recover(root, name='weapons'):
    return sessions.run_recover_prompt(root, me(root), NOW, name, state_of=alive)


def handoff(root, sid, name='handoff.md'):
    path = root / 'cide' / 'handoffs' / sid / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'# note\n{SENTINEL}\n', encoding='utf-8')
    return path


def test_the_listing_marks_a_closed_session_whose_transcript_is_gone_and_no_other(tmp_path):
    setting(tmp_path)
    lines = listing(tmp_path).splitlines()
    weapons = [line for line in lines if 'weapons' in line]
    assert weapons and all('(transcript gone)' in line for line in weapons)
    assert not [line for line in lines if '(transcript gone)' in line and 'weapons' not in line]


def test_the_listing_leaves_a_closed_session_with_its_transcript_unmarked(tmp_path):
    setting(tmp_path, lost_transcript=True)
    assert '(transcript gone)' not in listing(tmp_path)


def test_a_former_ids_transcript_counts_as_present(tmp_path):
    setting(tmp_path, former=[SID_D])
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'weapons')))
    assert '(transcript gone)' not in listing(tmp_path)


def test_the_board_text_marks_it_once(tmp_path, capsys):
    setting(tmp_path)
    out = board(tmp_path, capsys)
    gone = [line for line in out.splitlines() if 'transcript gone' in line]
    assert len(gone) == 1 and 'weapons' in gone[0]


def test_the_board_text_marks_it_even_when_it_holds_nothing(tmp_path, capsys):
    setting(tmp_path, held=False)
    assert [line for line in board(tmp_path, capsys).splitlines() if 'transcript gone' in line]


def test_the_board_json_lists_it_among_the_closed_sessions_even_holding_nothing(tmp_path, capsys):
    setting(tmp_path, held=False)
    data = board(tmp_path, capsys, as_json=True)
    assert [entry['id'] for entry in data['notRunning']] == [SID_E]
    assert data['notRunning'][0]['transcriptGone'] is True
    assert all(row['id'] != SID_B for row in data['notRunning'])


def test_the_board_json_leaves_out_a_closed_session_with_its_transcript_and_nothing_held(tmp_path, capsys):
    setting(tmp_path, lost_transcript=True, held=False)
    assert board(tmp_path, capsys, as_json=True)['notRunning'] == []


def test_a_closed_session_with_its_transcript_carries_no_transcript_gone_field(tmp_path, capsys):
    setting(tmp_path, lost_transcript=True)
    closed = board(tmp_path, capsys, as_json=True)['notRunning']
    assert [entry['id'] for entry in closed] == [SID_E]
    assert 'transcriptGone' not in closed[0]


def test_check_fails_once_per_lost_session_naming_the_recovery_command(tmp_path, monkeypatch, capsys):
    folder, env = checked_session(tmp_path, monkeypatch)
    put_file(tmp_path, SID_E, 'Weapons.', folder=folder, name='weapons')
    write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'maps')))
    put_file(tmp_path, SID_C, 'Maps.', folder=folder, name='maps')
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 1
    lines = [line for line in capsys.readouterr().out.splitlines() if 'transcript' in line and 'gone' in line]
    assert len(lines) == 1
    assert lines[0].startswith('FAIL  ') and 'weapons' in lines[0] and 'recover-prompt "weapons"' in lines[0]


def test_check_passes_when_every_closed_session_keeps_its_transcript(tmp_path, monkeypatch, capsys):
    folder, env = checked_session(tmp_path, monkeypatch)
    write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'maps')))
    put_file(tmp_path, SID_C, 'Maps.', folder=folder, name='maps')
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 0
    assert 'gone' not in capsys.readouterr().out


def test_recover_prompt_names_the_adopt_command_and_each_rebuild_step(tmp_path, capsys):
    setting(tmp_path)
    note = handoff(tmp_path, SID_E)
    capsys.readouterr()
    assert recover(tmp_path) == 0
    out = capsys.readouterr().out
    script = sessions._script_path(tmp_path)
    assert out.index(f'python "{script}" adopt "weapons"') < out.index('jobs')
    for step in ('jobs', 'backlog', '"attachments task 6"', 'task 7', note.as_posix(), 'MEMORY.md',
                 'Read only the files', 'confidentiality', 'coordinator in three lines', 'go'):
        assert step in out, step
    assert 'weapons' in out.splitlines()[0]
    assert SENTINEL not in out


def test_recover_prompt_without_a_handoff_note_prints_no_path_line(tmp_path, capsys):
    setting(tmp_path)
    capsys.readouterr()
    recover(tmp_path)
    out = capsys.readouterr().out
    assert 'handoff' not in out.casefold() or 'no handoff note' in out.casefold()
    assert str(tmp_path / 'cide') not in out and (tmp_path / 'cide').as_posix() not in out


def test_recover_prompt_finds_a_used_note_when_no_live_one(tmp_path, capsys):
    setting(tmp_path)
    older = handoff(tmp_path, SID_E, 'handoff.used-20261120-100000.md')
    newer = handoff(tmp_path, SID_E, 'handoff.used-20261122-100000.md')
    capsys.readouterr()
    recover(tmp_path)
    out = capsys.readouterr().out
    assert newer.as_posix() in out and older.as_posix() not in out and SENTINEL not in out


def test_recover_prompt_for_a_session_whose_transcript_exists_says_resuming_may_be_better(tmp_path, capsys):
    setting(tmp_path, lost_transcript=True)
    capsys.readouterr()
    assert recover(tmp_path) == 0
    first = capsys.readouterr().out.splitlines()[0]
    assert 'transcript' in first and 'exists' in first and 'resum' in first


def test_recover_prompt_refuses_a_running_session_and_an_unknown_name(tmp_path):
    setting(tmp_path)
    with pytest.raises(sessions.Refusal, match='running'):
        recover(tmp_path, 'ships')
    with pytest.raises(sessions.Refusal, match='No session in this project is called nobody'):
        recover(tmp_path, 'nobody')


def test_recover_prompt_runs_from_the_command_line(tmp_path, capsys):
    setting(tmp_path)
    capsys.readouterr()
    assert sessions.main(['recover-prompt', 'weapons'], {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW) == 0
    assert 'adopt "weapons"' in capsys.readouterr().out


def test_adopt_prints_the_rebuild_steps(tmp_path, capsys):
    setting(tmp_path)
    note = handoff(tmp_path, SID_E)
    capsys.readouterr()
    assert sessions.run_adopt(tmp_path, me(tmp_path), NOW, 'weapons', state_of=alive) == 0
    out = capsys.readouterr().out
    assert out.startswith('Adopted weapons')
    for step in ('jobs', 'backlog', 'MEMORY.md', note.as_posix(), 'coordinator in three lines'):
        assert step in out, step
    assert SENTINEL not in out

"""Tests for a renamed session: the name it registered under still finds it, with a line saying the name changed
(j232: the user renamed sound to SFX with /rename; habits and notes still say sound)."""
import pytest

import sessions
from helpers import SID_A, SID_B, SID_C, directory, jsonl, put_file, title, write_record, write_transcript


def renamed(root):
    """guns (process 100) and SFX (101), which registered as sound and was renamed since."""
    write_record(root, 100, SID_A)
    write_transcript(root, SID_A, jsonl(title(SID_A, 'guns')))
    write_record(root, 101, SID_B)
    write_transcript(root, SID_B, jsonl(title(SID_B, 'sound'), title(SID_B, 'SFX')))
    put_file(root, SID_B, 'Sound.', name='sound')


def test_a_former_name_finds_the_renamed_session_and_says_so(tmp_path, capsys):
    renamed(tmp_path)
    assert sessions.resolve_session(directory(tmp_path), 'Sound') == sessions.Who('SFX', SID_B)
    assert 'sound is now called SFX.' in capsys.readouterr().err


def test_a_current_name_wins_over_a_former_one(tmp_path, capsys):
    renamed(tmp_path)
    write_record(tmp_path, 102, SID_C)
    write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'sound')))
    assert sessions.resolve_session(directory(tmp_path), 'sound') == sessions.Who('sound', SID_C)
    assert capsys.readouterr().err == ''


def test_a_former_name_two_sessions_share_is_refused(tmp_path):
    renamed(tmp_path)
    write_record(tmp_path, 102, SID_C)
    write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'audio')))
    put_file(tmp_path, SID_C, 'Sound too.', name='sound')
    with pytest.raises(sessions.Refusal, match='2 sessions were called sound: ') as refused:
        sessions.resolve_session(directory(tmp_path), 'sound')
    assert SID_B[:8] in str(refused.value) and SID_C[:8] in str(refused.value)


def test_an_unrenamed_session_has_no_former_name(tmp_path):
    renamed(tmp_path)
    assert sessions.resolve_session(directory(tmp_path), 'guns') == sessions.Who('guns', SID_A)
    with pytest.raises(sessions.Refusal, match='No session in this project is called drums'):
        sessions.resolve_session(directory(tmp_path), 'drums')

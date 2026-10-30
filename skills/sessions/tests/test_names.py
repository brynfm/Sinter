"""Tests for finding a conversation's transcript and reading the name the user gave it."""
import json
import os

import sessions
from helpers import SID_A, SID_B, jsonl, message, title, write_transcript


def test_the_latest_title_wins(tmp_path):
    path = write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'projectiles and guns'), message('work'),
                                                   title(SID_A, 'guns')))
    assert sessions.read_title(path, SID_A) == 'guns'


def test_a_title_forty_megabytes_back_is_found(tmp_path):
    # Mid-turn Claude Code has not re-written the title since the last prompt: measured 37.2 MB back in guns.
    long_line = message('x' * 1_400_000)
    path = write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns'), *[long_line] * 30))
    assert path.stat().st_size > 40_000_000
    assert sessions.read_title(path, SID_A) == 'guns'


def test_a_conversation_without_a_title_has_no_name(tmp_path):
    path = write_transcript(tmp_path, SID_A, jsonl(message('hello')))
    assert sessions.read_title(path, SID_A) is None


def test_a_cleared_title_reads_as_empty(tmp_path):
    path = write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns'), title(SID_A, '')))
    assert sessions.read_title(path, SID_A) == ''


def test_a_title_is_read_as_one_line(tmp_path):
    path = write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns\r\n  turrets')))
    assert sessions.read_title(path, SID_A) == 'guns turrets'


def test_title_text_quoted_inside_a_message_is_not_a_title(tmp_path):
    quoted = json.dumps(title(SID_A, 'fake'), separators=(',', ':'))
    body = jsonl(title(SID_A, 'guns'), message(f'The record looks like {quoted}'))
    assert sessions.TITLE_NEEDLE not in body.split(b'\n')[1]  # JSON escaping: the needle cannot match
    path = write_transcript(tmp_path, SID_A, body)
    assert sessions.read_title(path, SID_A) == 'guns'


def test_a_title_shaped_object_nested_in_another_line_is_not_a_title(tmp_path):
    nested = {'type': 'assistant', 'sessionId': SID_A, 'payload': title(SID_A, 'fake')}
    body = jsonl(title(SID_A, 'guns'), nested)
    assert sessions.TITLE_NEEDLE in body.split(b'\n')[1]  # the needle matches; the line check must reject it
    path = write_transcript(tmp_path, SID_A, body)
    assert sessions.read_title(path, SID_A) == 'guns'


def test_another_conversations_title_line_is_skipped(tmp_path):
    path = write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns'), title(SID_B, 'the parent')))
    assert sessions.read_title(path, SID_A) == 'guns'


def test_a_last_line_cut_off_mid_write_is_skipped(tmp_path):
    body = jsonl(title(SID_A, 'guns')) + b'{"type":"custom-title","customTitle":"half'
    path = write_transcript(tmp_path, SID_A, body)
    assert sessions.read_title(path, SID_A) == 'guns'


def test_an_empty_or_missing_transcript_has_no_name(tmp_path):
    empty = write_transcript(tmp_path, SID_A, b'')
    assert sessions.read_title(empty, SID_A) is None
    assert sessions.read_title(tmp_path / 'absent.jsonl', SID_A) is None


def test_the_transcript_is_found_in_any_project_folder(tmp_path):
    path = write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')), folder='C--Dev-Acme')
    assert sessions.find_transcript(tmp_path, SID_A) == path
    assert sessions.find_transcript(tmp_path, SID_B) is None
    assert sessions.find_transcript(tmp_path, '../escape') is None


def test_the_newest_transcript_wins_when_two_folders_hold_it(tmp_path):
    old = write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'old')), folder='C--Dev-Old')
    new = write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'new')), folder='C--Dev-Acme')
    os.utime(old, (1_000_000_000, 1_000_000_000))
    os.utime(new, (1_100_000_000, 1_100_000_000))
    assert sessions.find_transcript(tmp_path, SID_A) == new
    os.utime(old, (1_200_000_000, 1_200_000_000))
    assert sessions.find_transcript(tmp_path, SID_A) == old

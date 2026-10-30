"""Tests for the small helpers every part of sessions.py leans on."""
from datetime import datetime, timezone
from pathlib import Path

import sessions


def test_the_config_root_is_claude_config_dir_or_the_home_folders_dot_claude(tmp_path):
    assert sessions.config_root({'CLAUDE_CONFIG_DIR': str(tmp_path)}) == tmp_path
    assert sessions.config_root({}) == Path.home() / '.claude'


def test_a_start_time_is_read_exactly_from_a_string_and_closely_from_a_float():
    assert sessions.parse_filetime('134357832219800188') == 134357832219800188
    assert abs(sessions.parse_filetime(134357832219800188.0) - 134357832219800188) <= sessions.FILETIME_PER_SECOND
    for junk in (None, True, 'soon', 'Infinity', 'NaN'):
        assert sessions.parse_filetime(junk) is None


def test_text_a_session_wrote_is_read_as_one_line():
    assert (sessions._one_line('  Weapons:\n gun parts,\r\n\toptics.  Not: turrets.  ')
            == 'Weapons: gun parts, optics. Not: turrets.')


def test_times_are_written_and_read_in_one_utc_form():
    moment = datetime(2026, 10, 7, 21, 30, tzinfo=timezone.utc)
    assert sessions._stamp(moment) == '2026-10-07T21:30:00Z'
    assert sessions._parse_stamp('2026-10-07T21:30:00Z') == moment
    assert sessions._parse_stamp('yesterday') is None


def test_claude_codes_millisecond_times_are_read_and_junk_is_none():
    assert sessions._epoch_ms(86_400_000) == datetime(1970, 1, 2, tzinfo=timezone.utc)
    for junk in (None, True, 'soon', float('inf')):
        assert sessions._epoch_ms(junk) is None

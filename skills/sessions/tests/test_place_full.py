"""place-full (j791 T1): the full-places log, its minutes and the brief line; every file in tmp_path."""

import json
from datetime import datetime, timedelta, timezone

import sessions
import sessions_place_full as place_full

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def minutes_of(project, days=1):
    return place_full.minutes(project, NOW - timedelta(days=days), NOW + timedelta(days=days))


def test_notes_within_the_gap_make_one_interval_and_a_longer_gap_a_new_one(tmp_path):
    for offset in (0, 5):
        place_full.note(tmp_path, True, True, 3, NOW + timedelta(minutes=offset))
    assert minutes_of(tmp_path) == 5
    place_full.note(tmp_path, True, True, 3, NOW + timedelta(minutes=20))  # 15 min after the last: no bridge
    place_full.note(tmp_path, True, True, 3, NOW + timedelta(minutes=24))
    data = json.loads((tmp_path / '.claude' / 'session-roles' / 'place-full.json').read_text(encoding='utf-8'))
    assert len(data['intervals']) == 2
    assert minutes_of(tmp_path) == 9


def test_minutes_clip_to_the_window_and_none_without_a_file(tmp_path):
    assert minutes_of(tmp_path) is None
    place_full.note(tmp_path, True, True, 2, NOW)
    place_full.note(tmp_path, True, True, 2, NOW + timedelta(minutes=8))
    assert place_full.minutes(tmp_path, NOW + timedelta(minutes=2), NOW + timedelta(hours=1)) == 6
    (tmp_path / '.claude' / 'session-roles' / 'place-full.json').write_text('{broken', encoding='utf-8')
    assert minutes_of(tmp_path) is None
    place_full.note(tmp_path, True, True, 2, NOW)  # an unreadable file: swallowed, no raise


def test_intervals_older_than_35_days_are_dropped_on_write(tmp_path):
    place_full.note(tmp_path, True, True, 2, NOW - timedelta(days=40))
    place_full.note(tmp_path, True, False, 2, NOW)
    place_full.note(tmp_path, True, True, 2, NOW)
    data = json.loads((tmp_path / '.claude' / 'session-roles' / 'place-full.json').read_text(encoding='utf-8'))
    assert len(data['intervals']) == 1


def test_the_brief_line_waits_a_week_and_goes_quiet_once_read(tmp_path, capsys):
    place_full.note(tmp_path, True, False, 2, NOW)  # measuring since NOW, nothing full
    assert place_full.brief_line(tmp_path, NOW + timedelta(days=6)) is None
    line = place_full.brief_line(tmp_path, NOW + timedelta(days=7))
    assert line is not None and line.startswith('Places full 0 min in 7 days while a job waited:')
    assert sessions.run_place_full(tmp_path, NOW + timedelta(days=7), True) == 0
    assert 'marked read' in capsys.readouterr().out
    assert place_full.brief_line(tmp_path, NOW + timedelta(days=8)) is None
    assert place_full.brief_line(tmp_path, NOW + timedelta(days=15)) is not None  # a week after the read

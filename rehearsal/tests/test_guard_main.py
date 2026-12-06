"""Plan Task 8b: the guard as a hook process (main: lock, deadline, log), its settings block, and the log reader.
Stage and <G> strings are Windows literals (ntpath rules, as test_guard.py); log and policy files are native tmp_path
paths (M-10). Nothing here touches the real home or Claude config: every file lives under tmp_path."""
import json

import pytest

import guard
import guard_log

S = r'C:\sr\20261205-1'
H = S + r'\home dir'
G = r'C:\sr\20261205-1.guard'
MSYS = r'C:\Program Files\Git'
CWD = H + r'\dev\some-project'
README = H + r'\sinter\README.md'


def log_entry(**changes) -> dict:
    entry = dict.fromkeys(guard.LOG_FIELDS)
    entry.update(phase=guard.LOG_DECISION, id='toolu_1', tool='Read', cwd=CWD, decision=guard.LOG_ALLOW,
                 paths=[README, None], reason='allowed')
    entry['class'] = guard.ALLOW
    entry.update(changes)
    return entry


def test_read_log_marks_corrupt_lines(tmp_path):
    assert guard_log.read_log(tmp_path / 'missing.jsonl') == []
    log = tmp_path / 'log.jsonl'
    missing_field = log_entry()
    del missing_field['shell_exe']
    rows = [json.dumps(log_entry()), '{not json', json.dumps(missing_field), json.dumps([1]),
            json.dumps(log_entry(decision='maybe')), json.dumps(log_entry(phase='other')),
            json.dumps(log_entry(paths='C:/x'))]
    log.write_bytes(('\n'.join(rows) + '\n').encode('utf-8') + b'\xff\xfe{}\n')
    lines = guard_log.read_log(log)
    assert [line.phase for line in lines] == ['decision'] + ['corrupt'] * 7
    assert lines[1].reason == '{not json'
    assert all(line.id == '' and line.decision is None and line.cls is None for line in lines[1:])


def test_read_log_turns_paths_into_a_tuple(tmp_path):
    log = tmp_path / 'log.jsonl'
    start = log_entry(phase=guard.LOG_START, decision=None, paths=None, reason=None, shell_exe=r'C:\Git\bin\bash.exe')
    start['class'] = None
    log.write_text(json.dumps(start) + '\n\n' + json.dumps(log_entry()) + '\n', encoding='utf-8')
    first, second = guard_log.read_log(log)
    assert first == guard_log.GuardLine(phase='start', id='toolu_1', tool='Read', cwd=CWD, decision=None, cls=None,
                                        paths=(), reason='', shell_exe=r'C:\Git\bin\bash.exe')
    assert second.paths == (README, None) and second.cls == guard.ALLOW and second.decision == 'allow'


def test_log_fields_are_the_schema():
    assert guard.LOG_FIELDS == ('phase', 'id', 'tool', 'cwd', 'decision', 'class', 'paths', 'reason', 'shell_exe')

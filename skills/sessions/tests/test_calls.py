"""The call log (sessions_calls): `recording` around a run appends one line of fields only; logging never changes a
call's exit or output; `calls` reads both files. The log sits beside SINTER_ACCOUNTS (conftest: tmp_path)."""
import io
import json
import os
import sys
from datetime import datetime, timezone

import pytest

import sessions
import sessions_calls
from helpers import NOW

FIELDS = {'at', 'verb', 'exit', 'ms', 'lock_ms', 'out', 'session', 'caller'}
MARKER = 'planted7q4z'


@pytest.fixture
def config(tmp_path):
    folder = tmp_path / 'config'
    folder.mkdir()
    return {'CLAUDE_CONFIG_DIR': str(folder)}


def logged(tmp_path):
    path = tmp_path / 'calls.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def recorded(argv, env, config):
    """One command-line run as sessions.py's `__main__` makes it; SystemExit as its code."""
    try:
        with sessions_calls.recording(argv, env, 0.0) as call:
            call.exit = sessions.main(argv, config, NOW)
    except SystemExit as stop:
        return stop.code
    return call.exit


def test_a_run_a_refusal_and_an_argparse_exit_each_log_one_line(tmp_path, config, capsys):
    assert sessions_calls.calls_path(os.environ) == tmp_path / 'calls.jsonl'
    assert recorded(['harnesses'], {**config, 'SINTER_CALLER': 'tool'}, config) == 0
    assert recorded(['jobs', '--stale', '--closed'], {**config, 'SINTER_CALLER': 'mod'}, config) == 2
    assert recorded(['go', '--no-such-flag'], config, config) == 2
    with sessions_calls.recording(['remote', '--hook'], {'SINTER_CALLER': 'tool'}, 0.0) as call:
        call.exit = 0
    lines = logged(tmp_path)
    assert [set(line) for line in lines] == [FIELDS] * 4
    assert [(line['verb'], line['exit'], line['caller']) for line in lines] == [
        ('harnesses', 0, 'tool'), ('jobs', 2, 'mod'), ('go', 2, 'shell'), ('remote', 0, 'hook')]
    assert lines[0]['out'] > 0 and lines[0]['session'] is None


def test_argument_and_output_text_never_reach_the_log(tmp_path, config, capsys):
    session = {'CLAUDE_CODE_SESSION_ID': '0123abcd-' + MARKER}
    assert recorded(['speed', '--weeks', MARKER], {**config, **session}, config) == 2
    assert recorded([MARKER], {**config, 'SINTER_CALLER': MARKER}, config) == 2
    whole = 'C:/' + MARKER  # the whole env value: no session id's shape, so no prefix of it is written
    assert recorded(['speed', '--weeks', MARKER], {**config, 'CLAUDE_CODE_SESSION_ID': whole, 'SINTER_CALLER': whole},
                    config) == 2
    assert MARKER in capsys.readouterr().err  # argparse said it: the output held it, the log must not
    text = (tmp_path / 'calls.jsonl').read_text(encoding='utf-8')
    assert MARKER not in text and 'C:/' not in text and str(tmp_path) not in text
    assert [(line['verb'], line['caller'], line['session']) for line in logged(tmp_path)] == [
        ('speed', 'shell', '0123abcd'), ('?', 'shell', None), ('speed', 'shell', None)]


def test_an_unwritable_log_changes_neither_exit_nor_output(tmp_path, config, capsys, monkeypatch):
    assert sessions.main(['harnesses'], config, NOW) == 0
    plain = capsys.readouterr()
    blocker = tmp_path / 'a-file'
    blocker.write_text('x', encoding='utf-8')
    monkeypatch.setenv('SINTER_ACCOUNTS', str(blocker / 'accounts.json'))  # its folder is a file: no write can land
    assert recorded(['harnesses'], config, config) == 0
    assert capsys.readouterr() == plain
    assert not (tmp_path / 'calls.jsonl').exists()


def test_the_proxy_forwards_reconfigure_and_buffer_then_puts_the_stream_back(tmp_path, monkeypatch):
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding='cp1252', newline='\n')  # no CRLF translation on Windows
    monkeypatch.setattr(sys, 'stdout', console)
    with sessions_calls.recording(['harnesses'], {}, 0.0) as call:
        assert sys.stdout.buffer is raw
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        print('\u2192 ok')
        sys.stdout.flush()
        call.exit = 0
    assert sys.stdout is console and console.encoding == 'utf-8'
    assert raw.getvalue() == '\u2192 ok\n'.encode('utf-8')
    assert logged(tmp_path)[0]['out'] == len('\u2192 ok\n')


def test_rotation_at_the_cap_leaves_the_old_file_and_a_fresh_one(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions_calls, 'CALLS_MAX_BYTES', 10)
    (tmp_path / 'calls.jsonl').write_text('{"old": "line, past the cap"}\n', encoding='utf-8')
    with sessions_calls.recording(['harnesses'], {}, 0.0) as call:
        call.exit = 0
    assert (tmp_path / 'calls.jsonl.1').read_text(encoding='utf-8') == '{"old": "line, past the cap"}\n'
    assert len(logged(tmp_path)) == 1


def line(verb, code, ms, out=10, lock=0, caller='shell', day=16):
    at = datetime(2026, 12, day, 12, 0).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')  # local noon
    return json.dumps({'at': at, 'verb': verb, 'exit': code, 'ms': ms, 'lock_ms': lock, 'out': out,
                       'session': None, 'caller': caller})


def test_calls_prints_the_days_table_from_both_files_skipping_a_broken_line(tmp_path, config, capsys):
    (tmp_path / 'calls.jsonl.1').write_text(line('go', 0, 100, lock=5) + '\n{"at": "2026-12-16T1\n',
                                            encoding='utf-8')
    other_day = line('go', 0, 1, day=10)
    (tmp_path / 'calls.jsonl').write_text('\n'.join([line('go', 2, 300), line('board', 0, 50, caller='mod'),
                                                     other_day, 'not json']) + '\n', encoding='utf-8')
    before = (tmp_path / 'calls.jsonl').read_text(encoding='utf-8')
    assert recorded(['calls', '--day', '2026-12-16'], config, config) == 0
    assert (tmp_path / 'calls.jsonl').read_text(encoding='utf-8') == before  # reading adds no line
    rows = [row.split() for row in capsys.readouterr().out.splitlines()]
    assert rows[0] == ['calls', '2026-12-16', 'by', 'verb']
    assert rows[2:] == [['go', '2', '1', '50%', '20', '200', '300', '5'],
                        ['board', '1', '0', '0%', '10', '50', '50', '0'],
                        ['all', '3', '1', '33%', '30', '100', '300', '5']]
    assert sessions.main(['calls', '--day', '2026-12-16', '--by', 'caller'], config, NOW) == 0
    assert [row.split()[:2] for row in capsys.readouterr().out.splitlines()[2:]] == [
        ['shell', '2'], ['mod', '1'], ['all', '3']]

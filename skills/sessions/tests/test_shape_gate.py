"""A job's own close asks the installed testing.py shape first: a FAIL refuses it and nothing closes (folded jobs
included), with no database lock held while it is asked; a missing or broken checker never blocks; --handed-to and
drop are not asked."""
import json

import pytest

import sessions
import sessions_shape_gate
from helpers import NOW, SID_A, SID_B, alive, cli, crew, jobs_of, me, message_file, project

ME = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
FAIL_LINE = 'FAIL shape added a/x.py: comment 70% of characters (60% of lines): trim'
STUB = '''import json, sqlite3, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent
plan = json.loads((here / 'plan.json').read_text(encoding='utf-8'))
try:
    conn = sqlite3.connect(plan['db'], timeout=0)
    conn.execute('BEGIN IMMEDIATE')
    conn.rollback()
    lock = 'free'
except sqlite3.OperationalError:
    lock = 'held'
with open(here / 'calls.jsonl', 'a', encoding='utf-8') as calls:
    calls.write(json.dumps({'argv': sys.argv[1:], 'lock': lock}) + chr(10))
time.sleep(plan.get('sleep', 0))
print(plan.get('out', ''))
print(plan.get('err', ''), file=sys.stderr)
sys.exit(plan['exit'])
'''


def checker(root, exit_code=1, out=FAIL_LINE, script=True, tests_map=True, **plan):
    """The installed testing.py (CLAUDE_CONFIG_DIR is `root`) as a stub that records each call; its calls file."""
    folder = root / 'skills' / 'testing'
    folder.mkdir(parents=True, exist_ok=True)
    if script:
        (folder / 'testing.py').write_text(STUB, encoding='utf-8')
    (folder / 'plan.json').write_text(json.dumps({'exit': exit_code, 'out': out, 'db': str(project(root) /
                                                  sessions.DATABASE), **plan}), encoding='utf-8')
    if tests_map:
        (project(root) / '.claude' / 'tests.json').write_text('{}', encoding='utf-8')
    return folder / 'calls.jsonl'


def calls(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def open_ids(root):
    return [job['id'] for job in jobs_of(root) if job['closed_at'] is None]


def folded_job(root, verb):
    """j1 folded under j2, both the caller's; j2 current (job, status) or a handover in its backlog (backlog)."""
    crew(root)
    cli(root, 'job', 'new', 'Old part', **ME)
    if verb == 'backlog':
        assert sessions.run_backlog(root, me(root), NOW, 'add', sender=SID_B, job='Main work',
                                    text_file=str(message_file(root, 'The whole message.')), state_of=alive,
                                    work=True, replaces=[1]) == 0
    else:
        assert cli(root, 'job', 'new', 'Main work', '--replaces', 'j1', **ME) == 0


CLOSE = {'job': ('job', 'j2', 'done'), 'status': ('status', '--job-done'), 'backlog': ('backlog', 'done', 'j2')}


@pytest.mark.parametrize('verb', sorted(CLOSE))
def test_done_refused_while_shape_fails_and_nothing_closes(tmp_path, capsys, verb):
    folded_job(tmp_path, verb)
    record = checker(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, *CLOSE[verb], **ME) == 2
    out = capsys.readouterr().out
    assert FAIL_LINE in out and sessions_shape_gate.STAYS_OPEN.format(number=2) in out
    assert open_ids(tmp_path) == [1, 2]
    assert calls(record) == [{'argv': ['shape', '--job', 'j2'], 'lock': 'free'}]
    checker(tmp_path, exit_code=0, out='WARN shape function a/x.py big: 70 lines (was 50)')
    assert cli(tmp_path, *CLOSE[verb], **ME) == 0
    assert 'WARN shape function a/x.py big' in capsys.readouterr().out
    assert 2 not in open_ids(tmp_path)   # closed; its folded job closes with it (job) or unfolds (the others)


@pytest.mark.parametrize('setup, said', [
    ({'script': False}, None),
    ({'tests_map': False}, None),
    ({'exit_code': 2, 'out': '', 'err': '.claude/tests.json: codeShape: bad'}, 'code shape: not checked (.claude/tests.json: codeShape: bad)'),
    ({'sleep': 5}, 'code shape: not checked (no answer in 0.5 s)'),
    ({'exit_code': 1, 'out': '', 'err': 'ImportError: no module named testing_shape_command'},
     'code shape: not checked (ImportError: no module named testing_shape_command)'),
    ({'exit_code': 0, 'out': 'not measured: no commit names the job here'}, 'not measured: no commit names the job here'),
])
def test_done_closes_when_checker_missing_or_errors(tmp_path, capsys, monkeypatch, setup, said):
    if 'sleep' in setup:  # the others wait for a real Python to start, slow on a busy machine
        monkeypatch.setattr(sessions_shape_gate, 'SHAPE_TIMEOUT_SECONDS', 0.5)
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Work', **ME)
    checker(tmp_path, **setup)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j1', 'done', **ME) == 0
    out = capsys.readouterr().out
    assert open_ids(tmp_path) == []
    assert (said in out) if said else 'code shape' not in out


def test_handed_to_and_drop_skip_shape(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Build it', **ME)
    cli(tmp_path, 'job', 'new', 'Design it', **ME)
    cli(tmp_path, 'job', '--stage', 'spec', **ME)
    record = checker(tmp_path)
    assert cli(tmp_path, 'job', 'j2', 'done', '--handed-to', 'j1', **ME) == 0
    assert cli(tmp_path, 'job', 'j1', 'drop', **ME) == 0
    assert open_ids(tmp_path) == [] and calls(record) == []


def test_backlog_done_with_a_bare_number_is_not_asked(tmp_path, capsys):
    folded_job(tmp_path, 'backlog')
    record = checker(tmp_path)
    cli(tmp_path, 'backlog', 'done', '2', **ME)
    assert calls(record) == [] and FAIL_LINE not in capsys.readouterr().out

"""j530 T7 (spec D6): `sessions.py harnesses [--json]` prints the harness table; read-only, no project needed, passes
the Pi and AG gates like `role show`. Config folder and cwd are temp folders (conftest); no store is opened."""
import json

import pytest

import harness_table
import sessions
import sessions_directory
from helpers import NOW

PI_ENV = {'PI_CODING_AGENT': 'true', 'PI_SESSION_ID': '7c1e9a20-3b4d-4f5e-8a6b-9c0d1e2f3a4b'}
AG_ENV = {'ANTIGRAVITY_CONVERSATION_ID': 'c1'}
TEXT_LINES = ['Claude Code: wake send; resume by id; status live-record',
              'Pi: wake file; resume by id; status state-file',
              'Antigravity: wake next-turn; resume none; status state-file',
              'Codex: wake none; resume by id; status process-only']


@pytest.fixture
def config(tmp_path):
    folder = tmp_path / 'config'
    folder.mkdir()
    return {'CLAUDE_CONFIG_DIR': str(folder)}


def test_json_equals_the_file(config, capsys):
    assert sessions.main(['harnesses', '--json'], config, NOW) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(harness_table.TABLE_FILE.read_text(encoding='utf-8'))


def test_text_has_one_line_per_harness(config, capsys):
    assert sessions.main(['harnesses'], config, NOW) == 0
    lines = capsys.readouterr().out.splitlines()
    labels = [harness_table.get(name).label for name in harness_table.names()]
    assert len(lines) == len(labels) == 4
    assert all(line.startswith(label + ': ') for line, label in zip(lines, labels))
    assert lines == TEXT_LINES


def test_runs_without_a_project(config, tmp_path, monkeypatch, capsys):
    empty = tmp_path / 'empty'
    empty.mkdir()
    monkeypatch.chdir(empty)
    assert sessions.main(['harnesses'], config, NOW) == 0
    assert capsys.readouterr().out.splitlines() == TEXT_LINES
    assert not any(empty.iterdir()) and not any((tmp_path / 'config').iterdir())  # read-only: nothing written


def test_runs_for_a_pi_caller(config, monkeypatch, capsys):
    """Same callers as `role show`'s gate test: a Pi caller, an agy marker above, an AG caller."""
    for markers, extra in ((set(), PI_ENV), ({'agy'}, {}), (set(), AG_ENV)):
        monkeypatch.setattr(sessions_directory, '_markers_above', lambda found=markers: set(found))
        assert sessions.main(['harnesses'], {**config, **extra}, NOW) == 0, extra or markers
        assert capsys.readouterr().out.splitlines() == TEXT_LINES


@pytest.mark.parametrize('as_json', [False, True])
def test_damaged_table_exits_1_with_the_reason(config, tmp_path, monkeypatch, capsys, as_json):
    damaged = tmp_path / 'harnesses.json'
    damaged.write_text('{not json', encoding='utf-8')
    monkeypatch.setattr(harness_table, 'TABLE_FILE', damaged)
    with pytest.raises(harness_table.HarnessTableError) as raised:
        harness_table.load()
    argv = ['harnesses', '--json'] if as_json else ['harnesses']
    assert sessions.main(argv, config, NOW) == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1
    said = json.loads(out[0])['error'] if as_json else out[0]
    assert raised.value.reason in said and 'harnesses.json' in said

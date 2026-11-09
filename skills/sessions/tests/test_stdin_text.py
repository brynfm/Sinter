"""`--text-file -` (j105): the text on standard input, as the coordinator mod's sessions tool passes it; no file to
read or delete."""
import io

import pytest

import sessions
from helpers import NOW, alive, crew, me, read_file


def stdin(monkeypatch, text):
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(text.encode('utf-8')), encoding='cp1252'))


def test_a_handover_on_standard_input_is_recorded_whole_in_utf8(tmp_path, monkeypatch, capsys):
    crew(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / '-').write_text('not this', encoding='utf-8')  # a file named '-' is never read nor deleted
    text = 'Handover from ships: fit the gun · now…\nWhere: c:/Dev'
    stdin(monkeypatch, text)
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job='Fit the gun',
                                text_file='-', state_of=alive) == 0
    assert read_file(tmp_path)['backlog'][0]['text'] == text
    assert (tmp_path / '-').read_text(encoding='utf-8') == 'not this'
    assert 'Recorded as j1' in capsys.readouterr().out


def test_backlog_add_job_over_200_is_trimmed(tmp_path, capsys):
    crew(tmp_path)
    long = 'Fit the gun ' + 'x' * 250
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job=long,
                                text=' The details.', state_of=alive) == 0
    out = capsys.readouterr().out
    entry = read_file(tmp_path)['backlog'][0]
    assert '--job trimmed to 200 characters; the whole line is at the top of the text.' in out
    assert entry['job'] == long[:199] + '…' and len(entry['job']) == 200
    assert entry['text'] == long + '\n\n The details.'
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job='Short', text='Body',
                                state_of=alive) == 0
    assert 'trimmed' not in capsys.readouterr().out
    assert read_file(tmp_path)['backlog'][1]['text'] == 'Body'  # a job within the line gets no copy on top


def test_backlog_add_takes_text_without_a_file(tmp_path, capsys):
    crew(tmp_path)
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job='Fit the gun',
                                text='Handover: fit it.', state_of=alive) == 0
    assert read_file(tmp_path)['backlog'][0]['text'] == 'Handover: fit it.'
    assert 'Recorded as j1' in capsys.readouterr().out


def test_backlog_add_needs_text_or_text_file(tmp_path):
    crew(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        sessions.main(['backlog', 'add', '--from', 'ships', '--job', 'Fit'], {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW)
    assert stopped.value.code == 2


def test_text_and_text_file_together_exit_2(tmp_path):
    crew(tmp_path)
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path)}
    for argv in (['backlog', 'add', '--from', 'ships', '--job', 'Fit'], ['queue', 'ships', '--job', 'Fit']):
        with pytest.raises(SystemExit) as stopped:
            sessions.main([*argv, '--text', 'a', '--text-file', 'b'], env, NOW)
        assert stopped.value.code == 2


"""`--text-file -` (j105): the text on standard input, as the coordinator mod's sessions tool passes it; no file to
read or delete."""
import codecs
import io

import pytest

import sessions
from helpers import NOW, SID_B, alive, cli, crew, jobs_of, me, read_file


def stdin(monkeypatch, text):
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(text.encode('utf-8')), encoding='cp1252'))


def test_a_handover_on_standard_input_is_recorded_whole_in_utf8(tmp_path, monkeypatch, capsys):
    crew(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / '-').write_text('not this', encoding='utf-8')  # a file named '-' is never read nor deleted
    text = 'Handover from ships: fit the gun · now…\nWhere: c:/Dev'
    stdin(monkeypatch, text)
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job='Fit the gun',
                                text_file='-', state_of=alive, work=True) == 0
    assert read_file(tmp_path)['backlog'][0]['text'] == text
    assert (tmp_path / '-').read_text(encoding='utf-8') == 'not this'
    assert 'Recorded as j1' in capsys.readouterr().out


def stdin_bytes(monkeypatch, data):
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(data), encoding='cp1252'))


def test_cp1252_bytes_on_standard_input_are_a_one_line_refusal(tmp_path, monkeypatch):
    crew(tmp_path)
    stdin_bytes(monkeypatch, 'Fit the gun: café.'.encode('cp1252'))
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job='Fit the gun', text_file='-',
                             state_of=alive, work=True)
    assert str(refused.value) == 'standard input is not UTF-8 text: write it with the Write tool, in UTF-8.'


def test_a_utf8_mark_on_standard_input_is_dropped(tmp_path, monkeypatch):
    crew(tmp_path)
    stdin_bytes(monkeypatch, codecs.BOM_UTF8 + b'Fit the gun.')
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job='Fit the gun', text_file='-',
                                state_of=alive, work=True) == 0
    assert read_file(tmp_path)['backlog'][0]['text'] == 'Fit the gun.'


def test_backlog_add_job_over_200_is_trimmed(tmp_path, capsys):
    crew(tmp_path)
    long = 'Fit the gun ' + 'x' * 250
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job=long,
                                text=' The details.', state_of=alive, work=True) == 0
    out = capsys.readouterr().out
    entry = read_file(tmp_path)['backlog'][0]
    assert '--job trimmed to 200 characters; the whole line is at the top of the text.' in out
    assert entry['job'] == long[:199] + '…' and len(entry['job']) == 200
    assert entry['text'] == long + '\n\n The details.'
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job='Short', text='Body',
                                state_of=alive, work=True) == 0
    assert 'trimmed' not in capsys.readouterr().out
    assert read_file(tmp_path)['backlog'][1]['text'] == 'Body'  # a job within the line gets no copy on top


def test_backlog_add_takes_text_without_a_file(tmp_path, capsys):
    crew(tmp_path)
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job='Fit the gun',
                                text='Handover: fit it.', state_of=alive, work=True) == 0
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



def test_backlog_add_job_of_exactly_200_stays_whole_and_a_long_trimmed_one_is_cut_at_text_max(tmp_path, capsys):
    crew(tmp_path)
    exact = 'x' * 200
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job=exact, text='Body',
                                state_of=alive, work=True) == 0
    assert 'trimmed' not in capsys.readouterr().out
    assert read_file(tmp_path)['backlog'][0]['job'] == exact and read_file(tmp_path)['backlog'][0]['text'] == 'Body'
    long = 'y' * 201
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job=long,
                                text='z' * (sessions.TEXT_MAX + 5), state_of=alive, work=True) == 0
    text = read_file(tmp_path)['backlog'][1]['text']
    assert text.startswith(long + '\n\n')
    assert text.endswith('\n[cut at 8000 characters: the rest is in your conversation]')
    assert len(text.split('\n[cut at')[0]) == sessions.TEXT_MAX


def test_backlog_add_with_both_text_arguments_or_neither_is_refused(tmp_path):
    crew(tmp_path)
    for options in ({'text': 'a', 'text_file': 'b'}, {}):
        with pytest.raises(sessions.Refusal, match='needs --text or --text-file'):
            sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender='ships', job='Fit', state_of=alive,
                                 **options, work=True)


def test_backlog_add_a_part_of_a_job_by_handle_takes_text_without_a_file(tmp_path, capsys):
    crew(tmp_path)
    ships = {'CLAUDE_CODE_SESSION_ID': SID_B, 'CLAUDE_PID': '101'}
    assert cli(tmp_path, 'job', 'new', 'Fit the gun', **ships) == 0
    capsys.readouterr()
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'add', sender=SID_B, job='j1', text='Take this part.',
                                state_of=alive, work=True) == 0
    assert capsys.readouterr().out.startswith('Recorded as j2: Fit the gun (part of j1) (from ships). 1 open.')
    assert [(row['id'], row['text']) for row in jobs_of(tmp_path)] == [(1, ''), (2, 'Take this part.')]
    assert read_file(tmp_path)['backlog'][0]['text'] == 'Take this part.'

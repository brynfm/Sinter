"""`--text-file -` (j105): the text on standard input, as the coordinator mod's sessions tool passes it; no file to
read or delete."""
import io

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


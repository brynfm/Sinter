"""--text-file: a file a command reads and then deletes only when it is a scratch file (system temp folder or the
project's .claude/session-roles/); any other file is the user's and stays (review B-F1, C-F12). Text in UTF-16 with
its mark is read whole; text in no Unicode encoding is a one-line refusal (B-F6)."""
import os
import subprocess

import pytest

import sessions
import sessions_base
import sessions_raised as raised
from helpers import NOW, SID_A, SID_C, alive, coordinated, coordinator_file, crew, jobs_of, me, read_file, START


@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    """The system temp folder moved to tmp_path/temp: pytest's tmp_path itself sits under the real one."""
    root = tmp_path / 'temp'
    root.mkdir()
    monkeypatch.setattr(sessions_base, 'scratch_roots', lambda: [str(root)], raising=False)
    return root


def written(path, text='The whole handover.', encoding='utf-8'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode(encoding))
    return path


def add(root, path):
    return sessions.run_backlog(root, me(root), NOW, 'add', sender='ships', job='Fit the gun', text_file=str(path),
                                state_of=alive, work=True)


def queue(root, path, sid=SID_C, pid=102):
    return sessions.run_queue(root, me(root, sid=sid, pid=pid), NOW, 'ships', job='Sights', text_file=str(path),
                              state_of=alive, work=True)


def coordinated_crew(root):
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)


def test_backlog_add_keeps_a_text_file_outside_the_scratch_folders(tmp_path, temp_root, capsys):
    crew(tmp_path)
    spec = written(tmp_path / 'docs' / 'spec.md')
    assert add(tmp_path, spec) == 0
    assert spec.read_text(encoding='utf-8') == 'The whole handover.'
    assert f'Kept {spec}: not a scratch file.' in capsys.readouterr().out
    assert read_file(tmp_path)['backlog'][0]['text'] == 'The whole handover.'


def test_the_coordinators_queue_and_a_peers_queue_keep_a_text_file_outside_the_scratch_folders(
        tmp_path, temp_root, capsys):
    coordinated_crew(tmp_path)
    spec = written(tmp_path / 'docs' / 'spec.md')
    assert queue(tmp_path, spec) == 0
    assert spec.exists()
    assert f'Kept {spec}: not a scratch file.' in capsys.readouterr().out
    assert queue(tmp_path, spec, sid=SID_A, pid=100) == 0  # guns files work for ships: a peer's queue
    assert spec.exists()
    assert f'Kept {spec}: not a scratch file.' in capsys.readouterr().out


def test_a_text_file_in_the_temp_folder_or_session_roles_is_deleted_once_saved(tmp_path, temp_root, capsys):
    crew(tmp_path)
    scratch = written(temp_root / 'scratchpad' / 'message.md')
    assert add(tmp_path, scratch) == 0
    assert not scratch.exists()
    roles = written(tmp_path / '.claude' / 'session-roles' / 'message.md')
    assert add(tmp_path, roles) == 0
    assert not roles.exists()
    assert 'Kept' not in capsys.readouterr().out


def test_raise_keeps_a_text_file_outside_the_scratch_folders_and_deletes_one_in_temp(tmp_path, temp_root, capsys):
    claude, sinter = tmp_path / 'claude', tmp_path / 'Sinter'
    (claude / 'sinter').mkdir(parents=True)
    (claude / 'sinter' / 'installed.json').write_text(f'{{"sinter": "{sinter.as_posix()}"}}', encoding='utf-8')
    sinter.mkdir()
    report = written(tmp_path / 'docs' / 'report.md', 'What failed.')
    assert raised.run_raise(claude, NOW, 'Board: a row is cut off', str(report)) == 0
    assert report.exists()
    assert f'Kept {report}: not a scratch file.' in capsys.readouterr().out
    scratch = written(temp_root / 'body.md', 'What failed.')
    assert raised.run_raise(claude, NOW, 'Board: another', str(scratch)) == 0
    assert not scratch.exists()


def test_a_utf16_text_file_with_its_mark_is_recorded_whole(tmp_path):
    crew(tmp_path)
    text = 'Fit the gun: café.\nWhere: c:\\Dev'
    path = written(tmp_path / 'scratch' / 'message.md', '\ufeff' + text.replace('\n', '\r\n'), 'utf-16-le')
    assert add(tmp_path, path) == 0
    assert read_file(tmp_path)['backlog'][0]['text'] == text


def test_a_utf8_text_file_with_its_mark_is_recorded_without_it(tmp_path):
    crew(tmp_path)
    path = written(tmp_path / 'scratch' / 'message.md', '\ufeffFit the gun.')
    assert add(tmp_path, path) == 0
    assert read_file(tmp_path)['backlog'][0]['text'] == 'Fit the gun.'


def test_a_cp1252_text_file_is_refused_in_one_line_and_kept(tmp_path):
    crew(tmp_path)
    path = written(tmp_path / 'scratch' / 'message.md', 'Fit the gun: café.', 'cp1252')
    with pytest.raises(sessions.Refusal) as refused:
        add(tmp_path, path)
    assert str(refused.value) == f'{path} is not UTF-8 text: write it with the Write tool, in UTF-8.'
    assert path.exists()
    coordinated_crew(tmp_path)
    with pytest.raises(sessions.Refusal, match='is not UTF-8 text'):
        queue(tmp_path, path)
    assert jobs_of(tmp_path) == []


def folder_link(link, target, monkeypatch):
    """A directory link `link` -> `target`: a symlink, else a junction; else (no right to make either) os.path.realpath
    patched to resolve the link as the OS would. Returns how it was made."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return 'symlink'
    except (OSError, NotImplementedError):
        pass
    if os.name == 'nt':
        made = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], capture_output=True)
        if made.returncode == 0:
            return 'junction'
    real = os.path.realpath
    prefix = os.path.normcase(str(link))

    def resolve(path, *args, **kwargs):
        text = os.path.normcase(os.path.abspath(path))
        if text == prefix or text.startswith(prefix + os.sep):
            return real(str(target) + text[len(prefix):], *args, **kwargs)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os.path, 'realpath', resolve)
    return 'patched realpath'


def test_a_text_file_reached_through_a_folder_link_in_temp_to_outside_it_is_kept(tmp_path, temp_root, monkeypatch,
                                                                                capsys):
    """review M1: the real file is outside temp; the name under temp is only a link."""
    crew(tmp_path)
    spec = written(tmp_path / 'proj' / 'docs' / 'spec.md')
    link = temp_root / 'proj'
    folder_link(link, tmp_path / 'proj', monkeypatch)
    through = link / 'docs' / 'spec.md'
    assert add(tmp_path, through) == 0
    assert spec.exists()
    assert f'Kept {through}: not a scratch file.' in capsys.readouterr().out
    inside = written(temp_root / 'real' / 'message.md')
    folder_link(temp_root / 'alias', temp_root / 'real', monkeypatch)
    assert add(tmp_path, temp_root / 'alias' / 'message.md') == 0  # the real file is in temp: deleted
    assert not inside.exists()


def test_raise_reads_a_utf16_body_whole_and_refuses_a_cp1252_one_keeping_it(tmp_path, temp_root):
    """review M5: no mojibake in the issue, and no delete of a body that was not read."""
    claude, sinter = tmp_path / 'claude', tmp_path / 'Sinter'
    (claude / 'sinter').mkdir(parents=True)
    (claude / 'sinter' / 'installed.json').write_text(f'{{"sinter": "{sinter.as_posix()}"}}', encoding='utf-8')
    sinter.mkdir()
    body = written(temp_root / 'body.md', '﻿What failed: café.', 'utf-16-le')
    assert raised.run_raise(claude, NOW, 'Board: utf16', str(body)) == 0
    issue = next((sinter / 'issues').glob('*.md'))
    assert 'What failed: café.' in issue.read_text(encoding='utf-8')
    bad = written(temp_root / 'bad.md', 'What failed: café.', 'cp1252')
    with pytest.raises(sessions.Refusal, match='is not UTF-8 text'):
        raised.run_raise(claude, NOW, 'Board: cp1252', str(bad))
    assert bad.exists()

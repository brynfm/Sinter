"""sessions_closed: a folder's closed Claude Code conversations, listed by title only (j257 step 2).
Everything under tmp_path: the fake Claude config folder is tmp_path / 'claude'."""
import os
from datetime import datetime, timedelta, timezone

import pytest

import sessions_closed
from helpers import SID_A, SID_B, SID_C, cli, jsonl, live_record, project, put_file, title, write_record, write_transcript

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
SECRET = 'SECRET-TOKEN-123'


@pytest.fixture
def claude(tmp_path):
    return tmp_path / 'claude'


@pytest.fixture
def app(tmp_path):
    folder = tmp_path / 'work' / 'App'
    (folder / '.git').mkdir(parents=True)
    return folder


def transcript(claude, sid, project, name='Plan the thing', cwd=None, folder=None):
    """A transcript in Claude Code's real line order: title, agent name, session owner, first user line."""
    cwd = project if cwd is None else cwd
    body = jsonl(title(sid, name), {'type': 'agent-name', 'agentName': 'x', 'sessionId': sid},
                 {'type': 'session-owner', 'sessionId': sid},
                 {'type': 'user', 'cwd': str(cwd), 'sessionId': sid, 'message': {'content': SECRET}})
    return write_transcript(claude, sid, body, folder=folder or sessions_closed.transcript_folder_name(project))


def listed(claude, project, skip=frozenset(), now=NOW):
    return sessions_closed.closed_sessions(claude, project, skip, now)


def test_lists_closed_session_of_this_folder(claude, app):
    path = transcript(claude, SID_A, app)
    found = listed(claude, app)
    assert len(found) == 1
    assert found[0].session_id == SID_A
    assert found[0].title == 'Plan the thing'
    assert found[0].folder == ''
    assert found[0].size_bytes == path.stat().st_size


def test_cwd_found_after_header_lines(claude, app):
    transcript(claude, SID_A, app)
    assert [s.session_id for s in listed(claude, app)] == [SID_A]


def test_cwd_found_in_oversized_first_line(claude, app):
    sid = SID_A
    line = ('{"type":"user","cwd":' + '"' + str(app).replace('\\', '\\\\') + '"' + ',"message":"'
            + 'x' * 400_000 + '"}\n').encode()
    write_transcript(claude, sid, line, folder=sessions_closed.transcript_folder_name(app))
    assert [s.session_id for s in listed(claude, app)] == [SID_A]


def test_cwd_read_is_bounded(claude, app):
    padding = b'{"type":"user","message":"' + b'x' * sessions_closed.CWD_READ_BYTES + b'"}\n'
    tail = b'{"type":"user","cwd":"' + str(app).replace('\\', '\\\\').encode() + b'"}\n'
    path = write_transcript(claude, SID_A, padding + tail, folder=sessions_closed.transcript_folder_name(app))
    assert sessions_closed.transcript_cwd(path) is None
    assert listed(claude, app) == []


def test_transcript_cwd_decodes_escapes(tmp_path):
    path = tmp_path / 'one.jsonl'
    path.write_bytes(b'{"cwd":"C:\\\\Dev\\\\App","x":1}\n')
    assert sessions_closed.transcript_cwd(path) == 'C:\\Dev\\App'


def test_transcript_folder_name():
    from pathlib import PureWindowsPath
    assert sessions_closed.transcript_folder_name(PureWindowsPath('C:\\Dev\\Sinter')) == 'C--Dev-Sinter'


def test_sibling_prefix_folder_is_not_listed(claude, tmp_path, app):
    old = tmp_path / 'work' / 'App-old'
    old.mkdir(parents=True)
    transcript(claude, SID_A, old)
    assert sessions_closed.transcript_folder_name(old).startswith(sessions_closed.transcript_folder_name(app))
    assert listed(claude, app) == []


def test_inner_repo_sessions_grouped_by_repo(claude, app):
    inner = app / 'infra' / 'vm'
    (inner / 'src').mkdir(parents=True)
    (inner / '.git').mkdir()
    transcript(claude, SID_A, app, cwd=inner / 'src', folder=sessions_closed.transcript_folder_name(app))
    found = listed(claude, app)
    assert [s.folder for s in found] == ['infra/vm']


def test_skips_known_and_old(claude, app):
    known = transcript(claude, SID_A, app)
    old = transcript(claude, SID_B, app)
    edge = transcript(claude, SID_C, app)
    for path, days in ((known, 1), (old, 31), (edge, 30)):
        stamp = (NOW - timedelta(days=days)).timestamp()
        os.utime(path, (stamp, stamp))
    assert [s.session_id for s in listed(claude, app, skip=frozenset({SID_A}))] == [SID_C]


def test_ignores_non_session_files(claude, app):
    folder = sessions_closed.transcript_folder_name(app)
    body = jsonl({'type': 'user', 'cwd': str(app)})
    write_transcript(claude, 'not_an_id', body, folder=folder)
    write_transcript(claude, f'{SID_A}/subagents/{SID_B}', body, folder=folder)
    assert listed(claude, app) == []


def test_newest_first(claude, app):
    first, second = transcript(claude, SID_A, app), transcript(claude, SID_B, app)
    os.utime(first, ((NOW - timedelta(days=3)).timestamp(),) * 2)
    os.utime(second, ((NOW - timedelta(days=1)).timestamp(),) * 2)
    assert [s.session_id for s in listed(claude, app)] == [SID_B, SID_A]


def test_unreadable_file_is_skipped(claude, app, monkeypatch):
    transcript(claude, SID_A, app)
    transcript(claude, SID_B, app)
    real = sessions_closed.transcript_cwd

    def flaky(path):
        if path.stem == SID_A:
            raise OSError('locked')
        return real(path)

    monkeypatch.setattr(sessions_closed, 'transcript_cwd', flaky)
    assert [s.session_id for s in listed(claude, app)] == [SID_B]


def test_no_message_text_is_printed(claude, app):
    transcript(claude, SID_A, app)
    inner = app / 'infra' / 'vm'
    (inner / '.git').mkdir(parents=True)
    transcript(claude, SID_B, app, name='', cwd=inner, folder=sessions_closed.transcript_folder_name(app))
    text = sessions_closed.format_closed(app, listed(claude, app), running_known=True)
    assert SECRET not in text
    assert f'claude --resume {SID_A}' in text and SID_A in text
    assert 'Closed here in the last 30 days (2):' in text
    assert '[infra/vm]' in text and '(no title)' in text
    assert 'could not be read' not in text


def test_format_none_and_unknown_running(app):
    text = sessions_closed.format_closed(app, [], running_known=False)
    assert 'No closed sessions here in the last 30 days.' in text
    assert 'Running sessions could not be read: some listed may still be open.' in text


def test_empty_or_relative_cwd_never_resolves_against_the_process_folder(claude, app, monkeypatch):
    monkeypatch.chdir(app)
    (app / 'src').mkdir()
    for sid, cwd in ((SID_A, ''), (SID_B, 'src'), (SID_C, '.')):
        write_transcript(claude, sid, jsonl({'type': 'user', 'cwd': cwd}),
                         folder=sessions_closed.transcript_folder_name(app))
    assert listed(claude, app) == []


def test_cwd_with_nul_skips_that_file_only(claude, app):
    folder = sessions_closed.transcript_folder_name(app)
    write_transcript(claude, SID_A, jsonl({'type': 'user', 'cwd': str(app / 'sub') + '\x00x'}), folder=folder)
    transcript(claude, SID_B, app)
    assert [s.session_id for s in listed(claude, app)] == [SID_B]


def test_cwd_quoted_inside_message_text_is_not_matched(claude, app):
    # Quoted text is JSON-escaped (\"cwd\":\"...), which the raw needle "cwd":" cannot match.
    body = jsonl({'type': 'user', 'message': {'content': f'the field "cwd":"{app}" was wrong'}})
    path = write_transcript(claude, SID_A, body, folder=sessions_closed.transcript_folder_name(app))
    assert sessions_closed.transcript_cwd(path) is None
    assert listed(claude, app) == []


def test_missing_projects_folder_is_an_empty_list(claude, app):
    assert not claude.exists()
    assert listed(claude, app) == []


# -- the command: sessions.py closed ------------------------------------------------------------------

UNKNOWN = 'Running sessions could not be read: some listed may still be open.'


def run_closed(claude, capsys, *argv):
    code = cli(claude, 'closed', *argv)
    return code, capsys.readouterr().out


def test_closed_runs_in_a_folder_not_set_up(claude, tmp_path, capsys, monkeypatch):
    plain = tmp_path / 'plain'
    plain.mkdir()
    monkeypatch.chdir(plain)
    transcript(claude, SID_A, plain)
    code, out = run_closed(claude, capsys)
    assert code == 0
    assert 'Plan the thing' in out and SID_A in out
    assert not (plain / '.claude').exists()


def test_closed_skips_running_session(claude, tmp_path, capsys, monkeypatch):
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    transcript(claude, SID_A, folder)
    transcript(claude, SID_B, folder)
    live_record(claude, SID_A, cwd=str(folder))
    code, out = run_closed(claude, capsys)
    assert code == 0
    assert SID_B in out and SID_A not in out
    assert UNKNOWN not in out


def test_closed_skips_running_inner_repo_session(claude, tmp_path, capsys, monkeypatch):
    folder = project(tmp_path)
    inner = folder / 'infra' / 'vm'
    (inner / '.git').mkdir(parents=True)
    monkeypatch.chdir(folder)
    transcript(claude, SID_A, folder, cwd=inner, folder=sessions_closed.transcript_folder_name(folder))
    transcript(claude, SID_B, folder, cwd=inner, folder=sessions_closed.transcript_folder_name(folder))
    live_record(claude, SID_A, cwd=str(inner))
    code, out = run_closed(claude, capsys)
    assert code == 0
    assert SID_B in out and SID_A not in out and '[infra/vm]' in out


def test_closed_skips_a_session_the_project_database_holds(claude, tmp_path, capsys, monkeypatch):
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    transcript(claude, SID_A, folder)
    put_file(claude, SID_A, 'held', folder=folder)
    code, out = run_closed(claude, capsys)
    assert code == 0 and SID_A not in out


def test_closed_without_records_says_running_unknown(claude, tmp_path, capsys, monkeypatch):
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    transcript(claude, SID_A, folder)
    assert not (claude / 'sessions').exists()
    code, out = run_closed(claude, capsys)
    assert code == 0 and SID_A in out and UNKNOWN in out


def test_closed_with_foreign_records_says_running_unknown(claude, tmp_path, capsys, monkeypatch):
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    transcript(claude, SID_A, folder)
    write_record(claude, 100, SID_B, pidDomain='win32:some-other-pc', cwd=str(folder))
    code, out = run_closed(claude, capsys)
    assert code == 0 and SID_A in out and UNKNOWN in out


def test_resume_names_the_folder_the_session_started_in(claude, app):
    inner = app / 'infra' / 'vm'
    (inner / 'src').mkdir(parents=True)
    (inner / '.git').mkdir()
    (app / 'src').mkdir()
    transcript(claude, SID_A, app, cwd=inner / 'src', folder=sessions_closed.transcript_folder_name(inner / 'src'))
    transcript(claude, SID_B, app, cwd=app / 'src', folder=sessions_closed.transcript_folder_name(app / 'src'))
    found = listed(claude, app)
    assert {s.session_id: (s.folder, s.run_in) for s in found} == {SID_A: ('infra/vm', 'infra/vm/src'),
                                                                   SID_B: ('', 'src')}
    text = sessions_closed.format_closed(app, found, running_known=True)
    assert '[infra/vm]' in text
    assert f'resume: claude --resume {SID_A}  (run in infra/vm/src)' in text
    assert f'resume: claude --resume {SID_B}  (run in src)' in text


def test_closed_with_an_unreadable_record_says_running_unknown(claude, tmp_path, capsys, monkeypatch):
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    transcript(claude, SID_B, folder)
    live_record(claude, SID_A, cwd=str(folder))
    (claude / 'sessions' / '101.json').write_text('{', encoding='utf-8')
    code, out = run_closed(claude, capsys)
    assert code == 0 and SID_B in out and UNKNOWN in out


def test_closed_skips_the_callers_own_session_when_records_are_unavailable(claude, tmp_path, capsys, monkeypatch):
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    transcript(claude, SID_A, folder)
    transcript(claude, SID_B, folder)
    code = cli(claude, 'closed', CLAUDE_CODE_SESSION_ID=SID_A)
    out = capsys.readouterr().out
    assert code == 0 and SID_B in out and SID_A not in out and UNKNOWN in out

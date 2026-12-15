"""j531 T4 (spec D4): `closed` and restore's console route take the Claude resume argv from the harness table.
Their text and argv stay byte-equal to before: golden values captured at 42961eb5, before the change."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import harness_table
import sessions
import sessions_closed
import sessions_restore
import sessions_routes
import sessions_store as store
from helpers import NOW as RESTORE_NOW, SID_A, SID_B, SID_C, alive, jsonl, project, title, write_transcript
from sessions_role import TABLE_UNREADABLE

CLOSED_NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
GOLDEN_CLOSED = ('Closed here in the last 30 days (3):\n'
                 'Plan the thing  last 2026-12-04  0.0 MB  fe81d7a0-f69f-4560-9c4a-c374ba821894\n'
                 '    resume: claude --resume fe81d7a0-f69f-4560-9c4a-c374ba821894  (run in src)\n'
                 '(no title)  last 2026-12-02  0.0 MB  2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc\n'
                 '    resume: claude --resume 2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc  (run in this folder)\n'
                 '[infra/vm]\n'
                 'Build the VM  last 2026-12-03  0.0 MB  73239255-5541-4fe5-a139-c1bcc509206e\n'
                 '    resume: claude --resume 73239255-5541-4fe5-a139-c1bcc509206e  (run in infra/vm)\n'
                 'Running sessions could not be read: some listed may still be open.')
GOLDEN_RESTORE_SEEN = [('resume', ['claude', '--resume', 'fe81d7a0-f69f-4560-9c4a-c374ba821894']), ('sleep', 3),
                       ('resume', ['claude', '--resume', '73239255-5541-4fe5-a139-c1bcc509206e']), ('sleep', 3),
                       ('resume', ['claude', '--resume', '2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc'])]
LINK_GONE = 'Claude Code 2.1.400 has no open link: each session opens by claude --resume in a terminal\n'
GOLDEN_RESTORE_OUT = (LINK_GONE + 'opened guns (fe81d7a0) in a terminal\n'
                      'opened 73239255 in a terminal\n'
                      'opened terrain (2a9d8f32), coordinator in a terminal\n')
FRESH = '2026-10-06T19:50:00.300Z'  # ten minutes before helpers.NOW
LIST = [{'id': SID_C, 'name': 'terrain', 'coordinator': True},
        {'id': SID_A, 'name': 'guns', 'coordinator': False},
        {'id': SID_B, 'name': None, 'coordinator': False}]


def recording(monkeypatch, extra=()):
    """Patches harness_table.resume_argv to record each call and pass it on (plus `extra` items appended)."""
    calls = []
    real = harness_table.resume_argv

    def recorder(name, session_id):
        calls.append((name, session_id))
        argv = real(name, session_id)
        return argv + list(extra) if argv is not None else None

    monkeypatch.setattr(harness_table, 'resume_argv', recorder)
    return calls


# -- closed ----------------------------------------------------------------------------------------------------------

@pytest.fixture
def claude(tmp_path):
    return tmp_path / 'claude'


@pytest.fixture
def app(tmp_path):
    folder = tmp_path / 'work' / 'App'
    (folder / '.git').mkdir(parents=True)
    return folder


def transcript(claude, sid, name, cwd, days_ago):
    body = jsonl(title(sid, name), {'type': 'user', 'cwd': str(cwd), 'sessionId': sid, 'message': {'content': 'x'}})
    path = write_transcript(claude, sid, body, folder=sessions_closed.transcript_folder_name(cwd))
    stamp = (CLOSED_NOW - timedelta(days=days_ago)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def closed_fixture(claude, app, ids=(SID_A, SID_B, SID_C)):
    """Three closed sessions: one started in a subfolder, one in an inner repository, one at the root with no title."""
    inner = app / 'infra' / 'vm'
    (inner / '.git').mkdir(parents=True)
    (app / 'src').mkdir()
    transcript(claude, ids[0], 'Plan the thing', app / 'src', 1)
    transcript(claude, ids[1], 'Build the VM', inner, 2)
    transcript(claude, ids[2], '', app, 3)
    found = sessions_closed.closed_sessions(claude, app, frozenset(), CLOSED_NOW)
    return sessions_closed.format_closed(app, found, running_known=False)


def test_closed_text_is_golden(claude, app):
    assert closed_fixture(claude, app) == GOLDEN_CLOSED


def test_closed_line_is_built_from_the_table(claude, app, monkeypatch):
    calls = recording(monkeypatch)
    assert closed_fixture(claude, app) == GOLDEN_CLOSED
    assert calls == [('claude', SID_A), ('claude', SID_C), ('claude', SID_B)]  # once per listed conversation


def test_closed_line_follows_a_changed_table_argv(claude, app, monkeypatch):
    recording(monkeypatch, extra=('--fork-session',))
    assert f'    resume: claude --resume {SID_A} --fork-session  (run in src)' in closed_fixture(claude, app)


def test_closed_marks_an_unusable_id(claude, app):
    upper = SID_C.upper()  # closed lists any 36-character id; the table's Claude pattern is lower-case hex
    text = closed_fixture(claude, app, ids=(SID_A, SID_B, upper))
    assert f'(no title)  last 2026-12-02  0.0 MB  {upper}\n    resume: (id not usable)\n' in text
    assert f'--resume {upper}' not in text
    assert f'    resume: claude --resume {SID_A}  (run in src)' in text  # the rest still listed



def broken_table(monkeypatch, folder):
    """harnesses.json cut short: the one-line refusal it must give."""
    path = folder / 'broken.json'
    path.write_text('{"schema_version": 1, "harnesses": ', encoding='utf-8')
    monkeypatch.setattr(harness_table, 'TABLE_FILE', path)
    with pytest.raises(harness_table.HarnessTableError) as damaged:
        harness_table.names()
    return TABLE_UNREADABLE.format(path=path, reason=damaged.value.reason)


def test_closed_refuses_in_one_line_when_the_table_is_damaged(claude, app, monkeypatch, tmp_path):
    expected = broken_table(monkeypatch, tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        closed_fixture(claude, app)
    assert str(refused.value) == expected and '\n' not in expected


def test_closed_never_reads_a_line_render_refuses_as_an_unusable_id(claude, app, monkeypatch):
    recording(monkeypatch, extra=('--x"y',))  # a table flag render refuses: the table's fault, not the id's
    with pytest.raises(sessions.Refusal) as refused:
        closed_fixture(claude, app)
    assert 'id not usable' not in str(refused.value) and '\n' not in str(refused.value)

# -- restore's console route -----------------------------------------------------------------------------------------

@pytest.fixture
def here(tmp_path, monkeypatch):
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: True)
    with sessions._writing(folder) as conn:
        store.set_setting(conn, 'mode', 'autonomous')
    return tmp_path, folder


def put_list(folder, rows):
    path = folder / '.claude' / 'session-roles' / 'live.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{**row, 'at': FRESH} for row in rows]), encoding='utf-8')


class Calls:
    def __init__(self):
        self.seen: list[object] = []

    def opener(self, command, cwd):
        self.seen.append(command)
        return 0

    def sleeper(self, seconds):
        self.seen.append(('sleep', seconds))

    def resumer(self, command, cwd):
        self.seen.append(('resume', command))
        return 0


def link_gone():
    found = sessions_routes.Routes('2.1.400', True, False, '2026-10-06T19:00:00Z')
    return lambda: sessions_routes.Check(Path('/home/.vscode/extensions'), found, None)


def restore(root, calls):
    return sessions.run_restore(root, {'CLAUDE_CONFIG_DIR': str(root)}, RESTORE_NOW, False, None,
                                opener=calls.opener, sleeper=calls.sleeper, state_of=alive, at_logon=False,
                                routes_of=link_gone(), resumer=calls.resumer)


def test_restore_console_argv_is_golden(here, capsys):
    root, folder = here
    put_list(folder, LIST)
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == GOLDEN_RESTORE_SEEN
    assert capsys.readouterr().out == GOLDEN_RESTORE_OUT


def test_restore_console_argv_is_built_from_the_table(here, capsys, monkeypatch):
    root, folder = here
    put_list(folder, LIST)
    table_calls = recording(monkeypatch)
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == GOLDEN_RESTORE_SEEN
    assert capsys.readouterr().out == GOLDEN_RESTORE_OUT
    assert table_calls == [('claude', SID_A), ('claude', SID_B), ('claude', SID_C)]


def test_restore_console_argv_follows_a_changed_table_argv(here, capsys, monkeypatch):
    root, folder = here
    put_list(folder, LIST[1:2])
    recording(monkeypatch, extra=('--fork-session',))
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [('resume', ['claude', '--resume', SID_A, '--fork-session'])]


def test_restore_skips_an_unusable_id_and_opens_the_rest(here, capsys):
    root, folder = here
    upper = SID_A.upper()  # restore's own id check admits upper-case hex; the table's Claude pattern does not
    put_list(folder, [{'id': upper, 'name': 'guns', 'coordinator': False}, LIST[2]])
    calls = Calls()
    assert restore(root, calls) == 1
    assert [seen for seen in calls.seen if seen[0] == 'resume'] == [('resume', ['claude', '--resume', SID_B])]
    assert capsys.readouterr().out == (LINK_GONE + f'guns ({upper[:8]}) did not open: id not usable\n'
                                       'opened 73239255 in a terminal\n')


def test_restore_refuses_in_one_line_when_the_table_is_damaged(here, capsys, monkeypatch):
    root, folder = here
    put_list(folder, LIST)
    expected = broken_table(monkeypatch, root)
    calls = Calls()
    with pytest.raises(sessions.Refusal) as refused:
        restore(root, calls)
    assert str(refused.value) == expected
    assert [seen for seen in calls.seen if seen[0] == 'resume'] == []  # nothing opened

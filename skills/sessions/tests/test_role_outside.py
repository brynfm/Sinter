"""`role show` in a chat of another tool: only its own role's note, no text with a private name. A break here hands a
project's private words to another company's tool."""
import json

import pytest

import role_identity as identity
import sessions
import sessions_directory
import sessions_role_outside as outside
import sessions_role_store as roles
from helpers import cli, NOW, SID_A
from outside_cases import pi_env
from role_identity import Proc
from sessions_external import PRIVATE_NAMES
from sessions_files import _reading, _writing
from sessions_jobs_outside import NOT_SHOWN
from sessions_msg_members import _sha
from test_msg_pi import PI_WALK
from test_pi_takeover import OLD, ROLE, board  # noqa: F401
from test_role_adopt import CHAT, codex_chat
from test_role_commands import folder, run  # noqa: F401
from test_role_work import job, note

STAMP, THREAD = '2026-12-18T10:00:00Z', 'thread-1'
CODEX = {'CODEX_THREAD_ID': THREAD}
FACTS = {'questions': 'a4: may Robin\n  Fell see the draft?', 'branches': ['j7-robin fell', 'j8'], 'tips': {'ROBIN FELL': 'abc'},
         'moved': '2 jobs: j7, j8', 'stuck': 'on Robin\x01 Fell',
         'wait': 'on Rob\x07in Fell'}


@pytest.fixture
def two_roles(folder, monkeypatch):  # noqa: F811
    """`terrain`, whose member the Codex chat is, and `sound`, which it is not: each held by a chat, with a note."""
    (folder / PRIVATE_NAMES).write_text('Robin Fell = the client\n', encoding='utf-8')
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: [Proc(10, 1, 'codex.exe', 5, '')])
    with _writing(folder) as conn:
        codex_chat(conn)
        conn.execute('UPDATE chat_members SET thread_hash = ? WHERE member_id = ?', (_sha(THREAD), CHAT))
        for role in ('terrain', 'sound'):
            roles.add_member(conn, roles.Member(role, '1', 1, 'claude', None, None, 'Robin\x07Fell main', STAMP, 'session', None))
            roles.move_seat(conn, role, None, holder='1', reserved_for=None, fence_hash=None, claim_tip=None, since=STAMP)
            roles.write_note(conn, role, 1, '1', STAMP, FACTS, f'the {role} text')
        roles.add_member(conn, roles.Member('terrain', 'codex-11111111', None, 'codex', None, None, 'Reviewer', STAMP,
                                            'owner', None, CHAT))
    return folder


def shown(tmp_path, capsys, *argv, **given):
    assert run(tmp_path, 'show', *argv, **given) == 0
    return capsys.readouterr().out


def test_member_reads_its_own_note_without_private_names(two_roles, tmp_path, capsys):
    said = shown(tmp_path, capsys, sid=None, extra=CODEX)
    assert 'the terrain text' in said and '2 jobs: j7, j8' in said
    assert 'the sound text' not in said and said.count(outside.NOTE_NOT_YOURS) == 1
    whole = shown(tmp_path, capsys, '--json', sid=None, extra=CODEX)
    found = {entry['role']: entry for entry in json.loads(whole)['roles']}
    assert found['sound']['note'] is None and found['sound']['noteNotShown'] is True and found['terrain']['note']['facts']['moved'] == FACTS['moved']
    for text in (said, whole):
        assert 'robin' not in text.casefold() and outside.HELD_BACK in text


@pytest.mark.parametrize('extra, above', [({'CODEX_THREAD_ID': 'another'}, set()), ({}, {'codex'}), ({}, {'pi'}),
                                          ({'AI_AGENT': 'pi'}, set()), ({}, {'agy'})],
                         ids=['other codex chat', 'codex above', 'pi', 'pi mark alone', 'antigravity'])
def test_chat_that_is_no_member_reads_no_note(two_roles, tmp_path, capsys, monkeypatch, extra, above):
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: above)
    said = shown(tmp_path, capsys, sid=None, extra=extra)
    assert ' text' not in said and 'robin' not in said.casefold() and said.count(outside.NOTE_NOT_YOURS) == 2


def test_unreadable_names_list_shows_nothing(two_roles, tmp_path, capsys):
    (two_roles / PRIVATE_NAMES).write_bytes(b'\xff\xfe\xff')
    with pytest.raises(outside.Refusal):
        run(tmp_path, 'show', sid=None, extra=CODEX)
    assert capsys.readouterr().out == ''


def everything(folder):  # noqa: F811
    with _reading(folder) as conn:
        return list(conn.iterdump())


def test_jobs_of_every_chat_hold_back_a_private_line_and_touch_nothing(two_roles, tmp_path, capsys):
    """Faults: a private name printed, a title forging a second line, another chat's notes or triage shown or marked."""
    with _writing(two_roles) as conn:
        plain = job(conn, 1, 'Slope\x1b[2K\nj99  forged', current=1)
        named = job(conn, 2, 'Draft for Robin\n Fell', phase=None)
        closed = job(conn, 1, 'Robin Fell, done', closed_at=STAMP, closed_how='done')
        note(conn, 1, 'Weather', on=plain)
    before = everything(two_roles)
    assert cli(tmp_path, 'jobs', '--all', **CODEX) == 0
    said = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in said] == [f'j{plain}', f'j{named}']
    assert 'Slope[2K j99 forged' in said[0].replace('  ', ' ') and said[1] == f'j{named}  {NOT_SHOWN}'
    assert cli(tmp_path, 'jobs', '--all', '--closed', '--since', '2026-01-01', **CODEX) == 0
    assert capsys.readouterr().out == f'j{closed}  {NOT_SHOWN}\n'
    assert everything(two_roles) == before
    (tmp_path / 'sessions').mkdir(exist_ok=True)
    assert cli(tmp_path, 'jobs', '--all', CLAUDE_CODE_SESSION_ID=SID_A) == 0
    whole = capsys.readouterr().out
    assert 'Draft for Robin' in whole and 'unread' in whole


@pytest.mark.parametrize('argv', [('jobs', '--all'), ('catch-up', 'j1'), ('catch-up', 'j1', '--json')], ids=' '.join)
def test_unreadable_names_list_shows_no_job(two_roles, tmp_path, capsys, argv):
    with _writing(two_roles) as conn:
        job(conn, 1, 'Slope')
    (two_roles / PRIVATE_NAMES).write_bytes(b'\xff\xfe\xff')
    assert cli(tmp_path, *argv, **CODEX) == 2
    said = capsys.readouterr().out
    assert PRIVATE_NAMES in said and 'Slope' not in said


def test_claude_chat_reads_it_all(two_roles, tmp_path, capsys):
    said = shown(tmp_path, capsys)
    assert 'the sound text' in said and 'the terrain text' in said and 'Fell see the draft?' in said


def test_pi_member_reads_its_own_role(board, tmp_path, monkeypatch, capsys):  # noqa: F811
    """What a Pi chat needs before it acts for its role stays readable, by the extension's own proof."""
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: PI_WALK)
    with _writing(board) as conn:
        seat = roles.binding(conn, ROLE)
        roles.write_note(conn, ROLE, seat.revision, 'the role command', STAMP, {}, 'map the parser next')
    capsys.readouterr()
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'), **pi_env(OLD)}
    assert sessions.main(['role', 'show', ROLE], env, NOW) == 0
    assert 'map the parser next' in capsys.readouterr().out

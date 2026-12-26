"""Tests for key sessions and `key` (j108 spec D1): the leads of open projects (none: the coordinator), changed by a
per-session flag; the flag set from the user's terminal, or in mode autonomous by the coordinator for another session
and by a lead for the coordinator."""
import pytest

import sessions
import sessions_fable as fable
import sessions_key as key
import sessions_store as store
from sessions_base import Refusal
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, jsonl, me,
                     project, put_file, title, write_record, write_transcript)
from test_role_adopt import codex_chat

AT = '2026-10-06T19:00:00Z'
CODEX = 'codex-0a0a0a0a'  # a Codex chat's id


def setting(root, leads=(SID_A,), closed=(), autonomous=True):
    """guns (A, 100), ships (B, 101), terrain (C, 102, the coordinator); one project per lead, p1 first."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    for sid, pid, name in ((SID_A, 100, 'guns'), (SID_B, 101, 'ships'), (SID_C, 102, 'terrain')):
        put_file(root, sid, 'Work.', pid=pid, procStart=str(START + pid), name=name)
    with sessions._writing(project(root)) as conn:
        if autonomous:
            store.set_setting(conn, 'mode', 'autonomous')
        for index, lead in enumerate(leads, start=1):
            store.new_project(conn, f'P{index}', store.party(conn, lead, None), '2026-10-01', None, '', AT, 'session')
            if index in closed:
                store.change_project(conn, index, AT, 'command', 'closed', closed_at=AT, closed_how='done')


def flag(root, sid, on):
    with sessions._writing(project(root)) as conn:
        store.set_key_flag(conn, sid, on)


def flags(root):
    with sessions._writing(project(root)) as conn:
        return store.key_flags(conn)


def decided(root):
    with sessions._writing(project(root)) as conn:
        return [(row['session'], row['text']) for row in store.decisions_since(conn, '')]


def whys(root):
    return [(k.session_id, k.why) for k in key.key_sessions(project(root))]


def run(root, target=None, action=None, sid=SID_C, pid=102):
    return key.run_key(root, me(root, sid=sid, pid=pid), NOW, target, action, state_of=alive)


def terminal(root, monkeypatch, target=None, action=None):
    monkeypatch.chdir(project(root))
    return key.run_key(root, {'CLAUDE_CONFIG_DIR': str(root)}, NOW, target, action, state_of=alive)


# -- the key set ----------------------------------------------------------------------------------

def test_key_default_is_each_open_project_lead(tmp_path):
    setting(tmp_path)
    assert [k.why for k in key.key_sessions(project(tmp_path))] == ['lead of p1']
    assert key.is_key(project(tmp_path), SID_A)
    assert not key.is_key(project(tmp_path), SID_C)
    assert not key.is_key(project(tmp_path), None)


def test_two_open_projects_two_key_sessions(tmp_path):
    setting(tmp_path, leads=(SID_A, SID_B))
    assert whys(tmp_path) == [(SID_A, 'lead of p1'), (SID_B, 'lead of p2')]
    assert [k.name for k in key.key_sessions(project(tmp_path))] == ['guns', 'ships']


def test_closed_project_lead_is_not_key(tmp_path):
    setting(tmp_path, closed=(1,))
    assert not key.is_key(project(tmp_path), SID_A)
    assert whys(tmp_path) == [(SID_C, 'coordinator')]


@pytest.mark.parametrize('leads, expected', [((), (SID_C, 'coordinator')), ((CODEX,), (SID_C, 'coordinator')),
                                             ((CODEX, SID_B), (SID_B, 'lead of p2'))])
def test_no_claude_lead_means_the_coordinator(tmp_path, leads, expected):
    setting(tmp_path, leads=leads)
    if CODEX in leads:
        with sessions._writing(project(tmp_path)) as conn:
            codex_chat(conn, CODEX)
    assert whys(tmp_path) == [expected]
    assert key.is_key(project(tmp_path), expected[0])


def test_the_coordinator_after_a_clear_is_key_when_there_is_no_lead(tmp_path, monkeypatch):
    """M2: the process that took the role runs under a new conversation id; run_key counts it, so does the key set."""
    setting(tmp_path, leads=())
    write_record(tmp_path, 102, SID_D)  # /clear: process 102, new conversation id
    monkeypatch.setattr(key, 'process_state', alive)
    caller = sessions.find_caller(tmp_path, me(tmp_path, sid=SID_D, pid=102), need_records=False)
    assert key.is_key(project(tmp_path), SID_D, caller.records)
    assert whys(tmp_path) == [(SID_C, 'coordinator')]  # no records: the holder's own id
    assert [k.session_id for k in key.key_sessions(project(tmp_path), caller.records)] == [SID_D]
    assert fable._autonomous_key(tmp_path, me(tmp_path, sid=SID_D, pid=102)) == (True, True)


def test_flag_on_adds_and_flag_off_removes(tmp_path):
    setting(tmp_path)
    flag(tmp_path, SID_C, True)
    flag(tmp_path, SID_A, False)
    assert whys(tmp_path) == [(SID_C, 'flag')]
    assert not key.is_key(project(tmp_path), SID_A)
    flag(tmp_path, SID_A, None)  # back to the default
    assert whys(tmp_path) == [(SID_A, 'lead of p1'), (SID_C, 'flag')]


def test_the_listing_shows_the_coordinators_current_id_after_a_clear(tmp_path, capsys):
    """j108 final L1: the listing passes the records, as the verdict does: /clear keeps the role under a new id."""
    setting(tmp_path, leads=())
    write_record(tmp_path, 102, SID_D)
    capsys.readouterr()
    assert run(tmp_path, sid=SID_B, pid=101) == 0
    assert capsys.readouterr().out.splitlines() == [f'{SID_D[:8]}: coordinator']


def test_a_lead_after_a_clear_is_still_key_and_may_flag_the_coordinator(tmp_path):
    """j108 final T4: the store re-points the lead's row to the new id; the verdict and `key` follow it."""
    setting(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute('UPDATE sessions SET conversation_id = ? WHERE conversation_id = ?', (SID_D, SID_A))
    write_record(tmp_path, 100, SID_D)
    env = me(tmp_path, sid=SID_D, pid=100)
    result, _ = fable.verdict(tmp_path, env, NOW, arguments_of=lambda pid: ['claude.exe'])
    assert result['key'] is True
    assert run(tmp_path, 'terrain', 'on', sid=SID_D, pid=100) == 0
    assert flags(tmp_path) == {SID_C: True}


# -- the command ----------------------------------------------------------------------------------

def test_bare_key_lists_why(tmp_path, capsys):
    setting(tmp_path)
    flag(tmp_path, SID_C, True)
    capsys.readouterr()
    assert run(tmp_path, sid=SID_B, pid=101) == 0
    assert capsys.readouterr().out.splitlines() == ['guns: lead of p1', 'terrain: flag']
    with sessions._writing(project(tmp_path)) as conn:
        store.set_setting(conn, 'mode', 'attended')
    assert run(tmp_path, sid=SID_B, pid=101) == 0
    assert capsys.readouterr().out.splitlines() == ['guns: lead of p1', 'terrain: flag', '(no effect: mode attended)']
    assert flags(tmp_path) == {SID_C: True} and decided(tmp_path) == []


def test_key_caller_is_target_refused(tmp_path):
    setting(tmp_path)
    with pytest.raises(Refusal, match='its own key flag'):
        run(tmp_path, 'terrain', 'on')
    with pytest.raises(Refusal, match='its own key flag'):
        run(tmp_path, 'guns', 'off', sid=SID_A, pid=100)
    assert flags(tmp_path) == {} and decided(tmp_path) == []


def test_coordinator_flags_another_and_lead_flags_coordinator(tmp_path, capsys):
    setting(tmp_path)
    assert run(tmp_path, 'ships', 'on') == 0
    assert run(tmp_path, 'terrain', 'on', sid=SID_A, pid=100) == 0
    assert flags(tmp_path) == {SID_B: True, SID_C: True}
    assert sorted(whys(tmp_path)) == sorted([(SID_A, 'lead of p1'), (SID_B, 'flag'), (SID_C, 'flag')])
    assert capsys.readouterr().out.splitlines() == ['ships: key flag on.', 'terrain: key flag on.']


def test_lead_flagging_another_lead_refused(tmp_path):
    setting(tmp_path, leads=(SID_A, SID_B))
    with pytest.raises(Refusal, match='the coordinator'):
        run(tmp_path, 'ships', 'off', sid=SID_A, pid=100)
    assert flags(tmp_path) == {} and decided(tmp_path) == []


def test_a_session_in_mode_attended_is_refused_and_the_terminal_is_not(tmp_path, monkeypatch):
    setting(tmp_path, autonomous=False)
    with pytest.raises(Refusal, match='your own terminal'):
        run(tmp_path, 'ships', 'on')
    assert flags(tmp_path) == {}
    assert terminal(tmp_path, monkeypatch, 'ships', 'on') == 0
    assert flags(tmp_path) == {SID_B: True}


def test_key_change_writes_a_decided_row(tmp_path, monkeypatch):
    setting(tmp_path)
    assert terminal(tmp_path, monkeypatch, 'terrain', 'on') == 0
    assert run(tmp_path, 'guns', 'off') == 0
    assert decided(tmp_path) == [('terrain', 'key guns off'), ('user', 'key terrain on')]  # newest first
    assert flags(tmp_path) == {SID_A: False, SID_C: True}
    before = decided(tmp_path)
    write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'user-press')))  # the name kept for the user's press in VS Code
    with pytest.raises(Refusal, match='is kept for the user'):
        run(tmp_path, 'guns', 'on')
    assert decided(tmp_path) == before


def test_key_target_unknown_or_ambiguous_refused(tmp_path):
    setting(tmp_path)
    with pytest.raises(Refusal, match='No session in this project is called nobody'):
        run(tmp_path, 'nobody', 'on')
    write_transcript(tmp_path, SID_B, jsonl(title(SID_B, 'guns')))
    put_file(tmp_path, SID_B, 'Work.', pid=101, procStart=str(START + 101), name='guns')
    with pytest.raises(Refusal, match=f'2 sessions are called guns.*{SID_A[:8]}.*{SID_B[:8]}|'
                                      f'2 sessions are called guns.*{SID_B[:8]}.*{SID_A[:8]}'):
        run(tmp_path, 'guns', 'on')
    assert flags(tmp_path) == {} and decided(tmp_path) == []


def test_the_command_line_lists_the_key_sessions(tmp_path, capsys):
    setting(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'key', **me(tmp_path, sid=SID_B, pid=101)) == 0
    assert capsys.readouterr().out.splitlines() == ['guns: lead of p1']


def test_session_without_on_or_off_is_a_usage_error(tmp_path, capsys):
    setting(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        cli(tmp_path, 'key', 'ships', CLAUDE_CODE_SESSION_ID=SID_C, CLAUDE_PID='102')
    assert stopped.value.code == 2
    assert 'needs on or off' in capsys.readouterr().err
    assert flags(tmp_path) == {}

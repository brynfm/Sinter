"""j765 D4 (docs/2026-12-18-j758-zero-token-coordination-design.md): the user's halt holds every automatic sender
sessions.py answers (advance's grants and sends, the board the mod decides on); only the user's words set or clear it."""
import json
import re

import pytest

import sessions
import sessions_coordination
import sessions_halt
import sessions_user_view
import role_identity
from helpers import NOW, SID_A, SID_C, alive, crew, me, project
from sessions_base import Refusal, STOP
from test_plan_advance import advance, plan, setting
from test_role_identity import CLEAN_WALK, chain

WORDS = 'wrap up, I am reloading VS Code'


def halt(root, action, words=WORDS, sid=SID_C, pid=102, relayed=False):
    return sessions_halt.run_halt(root, me(root, sid=sid, pid=pid), NOW, action, words, relayed, state_of=alive)


@pytest.fixture
def planned(tmp_path, monkeypatch):
    """test_plan_advance's setting: terrain (102) the coordinator, its process proven; guns planned for j1, j2."""
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: True)
    setting(tmp_path, at_once=1)
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    return tmp_path


def test_advance_grants_and_sends_nothing_while_it_stands_and_again_after_the_resume(planned, capsys):
    assert halt(planned, 'wrap-up', relayed=True) == 0
    held = advance(planned, capsys, as_json=True)
    assert (held['sends'], held['cleared'], held['released'], held['needs']) == ([], [], [], [])
    assert held['halt']['state'] == 'wrap-up' and held['halt']['line'].startswith('held: wrap-up since ')
    assert held['halt']['line'].endswith('(relayed by terrain (2a9d8f32))')
    assert advance(planned, capsys)[0].endswith(": advance grants and sends nothing until the user's resume.")
    assert halt(planned, 'resume', words='go on') == 0
    assert [send['name'] for send in advance(planned, capsys, as_json=True)['sends']] == ['guns']


def test_the_board_carries_it_and_its_held_line(planned, capsys):
    assert halt(planned, 'pause', sid=SID_A, pid=100) == 0  # typed in guns' own window
    capsys.readouterr()
    assert sessions.run_board(planned, me(planned, sid=SID_C, pid=102), NOW, state_of=alive, as_json=True) == 0
    data = json.loads(capsys.readouterr().out)['halt']
    assert (data['state'], data['by'], data['relayed']) == ('pause', 'guns (fe81d7a0)', False)
    assert sessions.run_board(planned, me(planned, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    assert data['line'] in capsys.readouterr().out.splitlines()


def test_no_clear_or_set_without_the_users_words(planned, capsys):
    assert halt(planned, 'stop') == 0
    for words in (None, '', '   '):
        with pytest.raises(Refusal, match="needs --words: the user's words"):
            halt(planned, 'resume', words=words)
    held = advance(planned, capsys, as_json=True)
    assert held['halt']['state'] == 'stop'


def test_only_the_coordinators_own_process_relays(planned):
    with pytest.raises(Refusal, match='--relayed is the coordinator'):
        halt(planned, 'wrap-up', sid=SID_A, pid=100, relayed=True)


def test_go_stops_every_caller_while_it_stands_and_writes_nothing(planned, capsys):
    assert advance(planned, capsys, as_json=True)['sends']  # guns granted j1, j2 before the wrap-up
    assert halt(planned, 'wrap-up', relayed=True) == 0
    for sid, pid in ((SID_A, 100), (SID_C, 102)):  # the granted session and the coordinator alike
        capsys.readouterr()
        assert sessions.run_go(planned, me(planned, sid=sid, pid=pid), NOW, entry='j1', state_of=alive) == STOP
        out = capsys.readouterr().out
        assert out.startswith('Stop: wrap-up since ')
        assert out.endswith('(relayed by terrain (2a9d8f32)); finish the step in hand, then park.\n')
    assert halt(planned, 'resume', words='go on', relayed=True) == 0
    capsys.readouterr()
    assert sessions.run_go(planned, me(planned, sid=SID_A, pid=100), NOW, entry='j1', state_of=alive) == 0


def test_only_the_coordinators_own_process_resumes_and_the_halt_stands(planned, capsys, monkeypatch):
    # review I2: guns, told "carry on" in its own window, cannot end the project's halt; advance still holds.
    assert halt(planned, 'wrap-up', relayed=True) == 0
    with pytest.raises(Refusal, match='ask the coordinator to record'):
        halt(planned, 'resume', words='carry on with the docs', sid=SID_A, pid=100)
    assert advance(planned, capsys, as_json=True)['halt']['state'] == 'wrap-up'
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: None)  # review M6: unproven is no proof
    for relayed in (True, False):
        with pytest.raises(Refusal, match='--relayed is the coordinator|halt resume is the coordinator'):
            halt(planned, 'resume', words='go on', relayed=relayed)
    with pytest.raises(Refusal, match='never records relayed words as typed'):
        halt(planned, 'stop', relayed=True)


def test_a_stored_halt_this_version_cannot_read_still_holds(planned, capsys):
    # review M3: fail closed, as the mod does; only no setting or a resume (state null) is none.
    with sessions._writing(project(planned)) as conn:
        sessions_halt.store.set_setting(conn, sessions_halt.SETTING, {'state': 'freeze', 'at': 7})
    assert advance(planned, capsys, as_json=True)['halt']['line'].startswith('held: stop since ? (typed in an unreadable')


def test_no_halt_is_set_in_a_project_with_no_coordinator(tmp_path):
    # review j769 I1 (a): nobody could end it there.
    crew(tmp_path)
    with pytest.raises(Refusal, match='no coordinator'):
        halt(tmp_path, 'wrap-up', sid=SID_A, pid=100)


class HaltConsole:
    """test_role_identity's FakeConsole pins its own action; this one reads the code from any OWNER_PROMPT."""

    PROMPT = re.escape(role_identity.OWNER_PROMPT).replace(re.escape('{code}'), '([A-Za-z]{4})').replace(
        re.escape('{action}'), '.+')

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def ask(self, prompt, seconds):
        self.asked.append(prompt)
        return self.answer(re.fullmatch(self.PROMPT, prompt, re.DOTALL).group(1))


def _console_resume(root, monkeypatch, answer):
    console = HaltConsole(answer)
    monkeypatch.setattr(sessions_user_view, 'process_walk', lambda: chain(*CLEAN_WALK))
    monkeypatch.setattr(role_identity, 'open_console', lambda: console)
    return sessions_halt.run_halt(root, {'PATH': '/usr/bin'}, NOW, 'resume', 'go on', False, state_of=alive)


@pytest.mark.parametrize('stored', ['read', 'no JSON', 'no JSON, a new stop over it'])
def test_the_owner_at_the_console_ends_a_halt(planned, capsys, monkeypatch, stored):
    # review j769 I1 (b): the user's own terminal, no session id, clears it. Fault: a halt nobody can read holds for good.
    assert advance(planned, capsys, as_json=True)['sends']  # guns granted j1, j2 before
    if stored != 'read':
        with sessions._writing(project(planned)) as conn:
            conn.execute("INSERT INTO settings (key, value) VALUES (?, '{\"state\"')", (sessions_halt.SETTING,))
    if stored != 'no JSON':
        assert halt(planned, 'stop') == 0
    assert advance(planned, capsys, as_json=True)['halt']['state'] == 'stop'
    assert _console_resume(planned, monkeypatch, lambda code: code) == 0
    assert 'halt' not in advance(planned, capsys, as_json=True)
    assert sessions.run_go(planned, me(planned, sid=SID_A, pid=100), NOW, entry='j1', state_of=alive) == 0


def test_a_failed_console_check_leaves_the_halt_standing(planned, capsys, monkeypatch):
    assert halt(planned, 'stop') == 0
    with pytest.raises(Refusal, match='console check did not pass'):
        _console_resume(planned, monkeypatch, lambda code: 'ZZZZ' if code != 'ZZZZ' else 'YYYY')
    assert advance(planned, capsys, as_json=True)['halt']['state'] == 'stop'

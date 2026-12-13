"""An Antigravity chat's row on the board (spec D2, D3, D9): the caller check, the row id, `ag join`, `ag leave`, and
the paste-once text `external add antigravity:<role>` prints. Every run on a temp project; no process walk. Each case
over outside_cases' harness fixture: AG and Pi (`pi session`, a fake tree; its git forms in test_pi_session_verbs)."""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import outside_hook_core
import sessions_directory
import sessions_external as external
import sessions_outside
from helpers import (NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crewed, me, project,  # noqa: F401
                     sessions, store, use_home)
from outside_cases import harness  # noqa: F401 -- the fixture

SKILL = str(Path(__file__).resolve().parent.parent / 'skill')
STAMP = '2026-10-06T20:00:00Z'
ROLE = 'orchestrator'
CHAT_A = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
CHAT_B = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d'
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
BACKSLASH = chr(92)


@pytest.fixture
def board(tmp_path, monkeypatch, harness):
    """Acme with the coordinator section, a coordinator record and two of the harness's names; the prefix file a temp
    one."""
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    with sessions._writing(folder) as conn:
        for name in (harness.name(ROLE), harness.name('builder')):
            store.add_external(conn, name, STAMP)
    prefix = tmp_path / 'skill' / harness.harness.prefix_file.name
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    harness.use_prefix(monkeypatch, prefix)
    return folder


def ag(harness, tmp_path, *argv, chat=CHAT_A, **env):
    """One verb run as the harness's session `chat` (None: no id in the env)."""
    given = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **env}
    if chat is not None:
        given.update(harness.env(chat))
    return sessions.main(harness.argv(*argv), given, NOW)


def row(folder, conversation):
    with sessions._reading(folder) as conn:
        found = conn.execute('SELECT * FROM sessions WHERE conversation_id = ?', (conversation,)).fetchone()
    return dict(found) if found is not None else None


def jobs_for(folder, conversation, *titles):
    with sessions._writing(folder) as conn:
        owner = store.key_of(conn, conversation)
        return [store.new_job(conn, owner, title, 'intake', STAMP, 'command', False) for title in titles]


# -- the caller ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('chat', [None, 'a b', '', 'x' * (sessions_outside.CONVERSATION_MAX + 1), 'a\tb', 'a\x07b',
                                  'a\u202eb'])
def test_join_needs_conversation_id(harness, board, tmp_path, capsys, chat):
    assert ag(harness, tmp_path, 'join', '--role', ROLE, chat=chat) == 2
    assert harness.texts.no_id in capsys.readouterr().out
    if chat is not None:
        assert not sessions_outside.valid_conversation(chat)


def test_valid_conversation_takes_a_uuid_and_the_cap():
    assert sessions_outside.valid_conversation(CHAT_A)
    assert sessions_outside.valid_conversation('x' * sessions_outside.CONVERSATION_MAX)


def test_join_refused_for_claude(harness, board, tmp_path, capsys, monkeypatch):
    refused = harness.under_claude or harness.texts.only
    assert ag(harness, tmp_path, 'join', '--role', ROLE, CLAUDE_CODE_SESSION_ID=SID_A) == 2
    assert refused in capsys.readouterr().out
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: {'claude'})
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 2
    assert refused in capsys.readouterr().out
    assert row(board, harness.row(CHAT_A)) is None
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **harness.env(CHAT_A)}
    sessions.main(['status', '--doing', 'x'], env, NOW)
    assert harness.outside_verbs not in capsys.readouterr().out  # B2-M2: a Claude process is no AG chat
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: set())
    sessions.main(['status', '--doing', 'x'], env, NOW)
    assert harness.outside_verbs in capsys.readouterr().out  # the same call from the chat: refused


def test_join_unknown_role(harness, board, tmp_path, capsys):
    # Pi: exit 4, its own code for not listed (j403: the extension may offer the add); AG: 2 as every refusal
    assert ag(harness, tmp_path, 'join', '--role', 'nobody') == (4 if harness.harness.own_tree else 2)
    out = capsys.readouterr().out
    assert 'external add' in out and harness.name('nobody') in out
    assert row(board, harness.row(CHAT_A)) is None


def test_no_coordinator_refused(harness, tmp_path, capsys):
    folder = project(tmp_path)  # set up, no coordinator section
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 2
    assert harness.no_coordinator in capsys.readouterr().out
    assert not (folder / sessions.DATABASE).exists()


def test_not_set_up_refused(harness, tmp_path, capsys, monkeypatch):
    loose = tmp_path / 'loose'
    loose.mkdir()
    monkeypatch.chdir(loose)
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 2
    assert sessions.NOT_SET_UP in capsys.readouterr().out


# -- the row id ------------------------------------------------------------------------------------------------------

def test_row_id_rule(harness):
    prefix = harness.row_prefix  # literal (T4a-M3): 'ag-', 'pi-'
    assert harness.harness.row_prefix == prefix and prefix in outside_hook_core.ROW_PREFIXES
    assert harness.row(CHAT_A) == prefix + CHAT_A
    assert harness.row('y' * 61) == prefix + 'y' * 61
    for value in ('a/b/../c', 'x' * 300, '..' + BACKSLASH + 'x', 'y' * 62, ''):
        made = harness.row(value)
        assert made == prefix + hashlib.sha256(value.encode('utf-8')).hexdigest()[:61], value
    for value in (CHAT_A, 'a/b/../c', 'x' * 300, '..' + BACKSLASH + 'x', 'caf\u00e9'):
        assert re.fullmatch(re.escape(prefix) + '[0-9A-Za-z-]{1,61}', harness.row(value))


def test_row_id_is_the_hook_cores(board, harness, tmp_path, monkeypatch):
    """Pi plan N4: sessions_outside asks outside_hook_core.row_id (one rule with the hooks) under the harness's
    prefix, for the row id and for the caller a verb runs as."""
    calls = []
    real = outside_hook_core.row_id

    def spied(conversation, prefix):
        calls.append((conversation, prefix))
        return real(conversation, prefix)
    monkeypatch.setattr(outside_hook_core, 'row_id', spied)
    assert sessions_outside.row_id(CHAT_A, harness.harness) == harness.row_prefix + CHAT_A
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    assert calls == [(CHAT_A, harness.row_prefix)] * 3  # the row, the caller, and j325's R20 gate (one rule)
    assert row(board, harness.row_prefix + CHAT_A) is not None


# -- join ------------------------------------------------------------------------------------------------------------

def test_join_writes_row_and_briefing(harness, board, tmp_path, capsys):
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    found = row(board, harness.row(CHAT_A))
    assert found['name'] == harness.name(ROLE) and found['has_file'] == 1 and found['pid'] is None
    assert Path(found['cwd']).resolve() == board.resolve()
    out = capsys.readouterr().out
    for item in harness.harness.protected:
        assert item in out
    assert f'{PREFIX} {harness.verb} inbox' in out
    assert f'{harness.verb} status --stuck' in out and '--on user' in out
    for line in ('go --entry j<id>', 'done j<id> --note-file', 'leave', 'status --doing'):
        assert f'{PREFIX} {harness.verb} {line}' in out
    assert harness.texts.main_thread in out
    assert harness.name(ROLE) in out
    assert 'send --external' not in out
    assert harness.texts.no_prefix not in out


def test_briefing_without_prefix_file(harness, board, tmp_path, capsys, monkeypatch):
    harness.use_prefix(monkeypatch, tmp_path / 'missing' / harness.harness.prefix_file.name)
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    out = capsys.readouterr().out
    assert f'sessions.py {harness.verb} inbox' in out and harness.texts.no_prefix in out
    assert harness.install_hint in harness.texts.no_prefix


@pytest.mark.parametrize('text', ['{"prefix"', '[]', '{"prefix": 3}', '{"prefix": ""}', '{"prefix": "a\\nb"}'])
def test_damaged_prefix_file_reads_none(tmp_path, text):
    path = tmp_path / 'ag-command.json'
    path.write_text(text, encoding='utf-8')
    assert sessions_outside.command_prefix(path) is None
    assert sessions_outside.command_prefix(tmp_path / 'none.json') is None


def test_join_same_chat_same_name_idempotent(harness, board, tmp_path, capsys):
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    first = row(board, harness.row(CHAT_A))
    capsys.readouterr()
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    assert row(board, harness.row(CHAT_A)) == first
    assert harness.texts.main_thread in capsys.readouterr().out


def test_join_same_chat_other_name_refused(harness, board, tmp_path, capsys):
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    capsys.readouterr()
    assert ag(harness, tmp_path, 'join', '--role', 'builder') == 2
    out = capsys.readouterr().out
    assert harness.name(ROLE) in out and f'{harness.verb} leave' in out
    assert row(board, harness.row(CHAT_A))['name'] == harness.name(ROLE)


def test_bound_name_refuses_second_chat(harness, board, tmp_path, capsys):
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    capsys.readouterr()
    assert ag(harness, tmp_path, 'join', '--role', ROLE, chat=CHAT_B) == 2
    out = capsys.readouterr().out
    assert harness.name(ROLE) in out and f'{harness.verb} leave' in out and 'external release' in out
    assert row(board, harness.row(CHAT_B)) is None
    assert row(board, harness.row(CHAT_A))['name'] == harness.name(ROLE)


RUNNER = '''
import importlib
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import sessions_directory
sessions_directory._markers_above = lambda: set()
setattr(importlib.import_module(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
importlib.import_module('sessions_pi_session').make_tree = (  # Pi: outside_cases.fake_tree, as the fixture installs it
    lambda project, role, made=None: project / '.claude' / 'worktrees' / ('pi-' + role))
import sessions
sys.exit(sessions.main(sys.argv[5:]))
'''


def test_two_processes_join_one_name(harness, board, tmp_path):
    script = tmp_path / 'join.py'
    script.write_text(RUNNER, encoding='utf-8')
    base = {key: value for key, value in os.environ.items()
            if not key.upper().startswith(('CLAUDE', 'ANTIGRAVITY_', 'PI_'))}
    base.update(CLAUDE_CONFIG_DIR=str(tmp_path / 'config'), HOME=str(tmp_path), USERPROFILE=str(tmp_path),
                PYTHONDONTWRITEBYTECODE='1')
    module, attribute = harness.prefix_seam
    runs = [subprocess.Popen([sys.executable, str(script), SKILL, module.__name__, attribute,
                              str(harness.prefix_file()), *harness.argv('join', '--role', ROLE)],
                             cwd=board, env={**base, **harness.env(chat)},
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8', errors='replace')
            for chat in (CHAT_A, CHAT_B)]
    results = [(*run.communicate(timeout=120), run.returncode) for run in runs]
    assert sorted(code for _, _, code in results) == [0, 2], results
    loser = next(out for out, _, code in results if code == 2)  # B2-M3: refused as bound, no other exit 2
    assert harness.texts.bound.split('{name}')[1].split('.')[0] in loser, results
    named = [found['name'] for found in (row(board, harness.row(chat)) for chat in (CHAT_A, CHAT_B)) if found]
    assert named == [harness.name(ROLE)]


# -- leave -----------------------------------------------------------------------------------------------------------

def test_leave_refused_with_open_jobs(harness, board, tmp_path, capsys):
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    numbers = jobs_for(board, harness.row(CHAT_A), 'Draw the map', 'Test the map')
    capsys.readouterr()
    assert ag(harness, tmp_path, 'leave') == 2
    out = capsys.readouterr().out
    assert all(f'j{number}' in out for number in numbers)
    assert row(board, harness.row(CHAT_A))['name'] == harness.name(ROLE)


def test_leave_clears_name_keeps_row(harness, board, tmp_path, capsys):
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    [number] = jobs_for(board, harness.row(CHAT_A), 'Draw the map')
    with sessions._writing(board) as conn:
        store.close_job(conn, number, 'done', STAMP, 'command')
    assert ag(harness, tmp_path, 'leave') == 0
    found = row(board, harness.row(CHAT_A))
    assert found is not None and found['name'] is None
    with sessions._reading(board) as conn:
        assert store.job_list(conn, store.key_of(conn, harness.row(CHAT_A)), closed=True)
    assert ag(harness, tmp_path, 'join', '--role', ROLE, chat=CHAT_B) == 0  # the name is free again
    assert ag(harness, tmp_path, 'leave', chat=CHAT_B) == 0
    assert ag(harness, tmp_path, 'leave', chat=CHAT_B) == 2  # nothing left to leave
    assert harness.texts.not_joined in capsys.readouterr().out


# -- what the verbs touch (D9) ---------------------------------------------------------------------------------------

def snapshot(top):
    """Each path under `top`: a folder by its being there, a file by its size and modified time."""
    return {path: ('folder',) if path.is_dir() else (path.stat().st_size, path.stat().st_mtime_ns)
            for path in top.rglob('*')}


def test_join_leave_touch_only_the_project(harness, board, tmp_path, monkeypatch):
    home, config, state = (tmp_path / name for name in ('home', 'config', 'ag-state'))
    for folder in (home, config, state):
        folder.mkdir()
    use_home(monkeypatch, home)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(config))
    monkeypatch.setenv('SINTER_AG_STATE', str(state))
    env = {'CLAUDE_CONFIG_DIR': str(config), 'SINTER_AG_STATE': str(state), 'HOME': str(home), 'USERPROFILE': str(home)}
    before = snapshot(tmp_path)
    assert ag(harness, tmp_path, 'join', '--role', ROLE, **env) == 0
    assert ag(harness, tmp_path, 'leave', **env) == 0
    after = snapshot(tmp_path)
    kept = [board / '.claude' / 'session-roles', *(tmp_path / name for name in harness.touched)]
    changed = sorted(str(path) for path in before.keys() | after.keys()
                     if before.get(path) != after.get(path) and not any(root == path or root in path.parents for root in kept))
    assert changed == []
    assert row(board, harness.row(CHAT_A))['name'] is None
    assert not (config / 'sessions').exists()


# -- the paste-once text ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize('role', ['j12-1', 'j0-0', 'j7-12'])
def test_pi_role_shaped_like_a_run_id_refused(crewed, capsys, role):
    """A Pi role's branch is pi/<role>, a worker run's pi/j<n>-<k>: a role named like a run id would let `pi clean
    <run> --force` delete the role's branch. Refused at add, nothing kept; other harnesses and other shapes pass."""
    def add(name):
        return external.run_external(crewed, me(crewed, sid=SID_C, pid=102), NOW, 'add', name, state_of=alive,
                                     in_chain=lambda pid: pid == 102)
    with pytest.raises(external.Refusal) as refused:
        add(f'pi:{role}')
    assert str(refused.value) == external.PI_RUN_SHAPED.format(name=f'pi:{role}')
    with sessions_directory._reading(project(crewed)) as conn:
        assert f'pi:{role}' not in external.store.externals(conn)
    assert not external.RUN_SHAPED.fullmatch('j12-builder')


def test_external_add_prints_paste_text(harness, crewed, capsys, monkeypatch):
    prefix = crewed / 'skill' / harness.harness.prefix_file.name
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    harness.use_prefix(monkeypatch, prefix)

    def add(name):
        return external.run_external(crewed, me(crewed, sid=SID_C, pid=102), NOW, 'add', name, state_of=alive,
                                     in_chain=lambda pid: pid == 102)
    assert add(harness.name(ROLE)) == 0
    out = capsys.readouterr().out
    assert harness.texts.paste_text.format(prefix=PREFIX, role=ROLE) in out
    assert f'{PREFIX} {harness.verb} join --role {ROLE}' in out and harness.paste_follow in out
    assert 'send --external' not in out
    harness.use_prefix(monkeypatch, crewed / 'missing.json')
    assert add(harness.name('mapper')) == 0
    out = capsys.readouterr().out
    assert harness.texts.no_prefix in out and 'send --external' not in out
    assert add('other-harness:role') == 0
    assert 'send --external other-harness:role' in capsys.readouterr().out  # j58's names keep their line

"""Pi sessions plan T4b (j353): `pi session` join with its own worktree (spec D3 [I5]), `bound` in the row's state
under the core lock (R5, T1b-M1), the extension check (R4), the briefing (Q4, R6), leave and release clearing `bound`
(T2b-M3); and R7: the tree room check lives in sessions_room, hooks/worktree-create.py loads it as it loads sessions
code and refuses a tree when the module is missing. Real git repositories: target sessions-git. Temp roots only; no
machine or user git config."""
import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

import outside_hook_core as core
import sessions_external as external
import sessions_files
import sessions_outside
import sessions_outside_rows as outside_rows
import sessions_pi_clone as pi_clone
import sessions_pi_session
import sessions_room
from helpers import (NOW, SID_C, START, alive, coordinated, coordinator_file, crew, git, git_project, me, sessions,
                     store, use_home)
from outside_cases import pi_env

HOOK = Path(__file__).resolve().parents[3] / 'hooks' / 'worktree-create.py'


def load_hook(path=HOOK, name='worktree_create_for_room'):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path, monkeypatch):
    folder = git_project(tmp_path, monkeypatch)
    for key, value in (('user.name', 'Room Tester'), ('user.email', 'room.tester@example.invalid'),
                       ('commit.gpgsign', 'false')):
        git(folder, 'config', key, value)
    (folder / 'a.txt').write_text('x' * 4000, encoding='utf-8')
    git(folder, 'add', '.')
    assert git(folder, 'commit', '-q', '-m', 'base').returncode == 0
    return folder


class Disk:
    def __init__(self, free):
        self.free = free


def test_worktree_create_hook_still_checks_room(repo, monkeypatch):
    hook, asked = load_hook(), []
    real = sessions_room.check_room

    def spied(*args, **kwargs):
        asked.append(args[:2])
        return real(*args, **kwargs)
    monkeypatch.setattr(sessions_room, 'check_room', spied)
    with pytest.raises(hook.Refused) as refused:
        hook.create(str(repo), 'agent-cap', max_tree_mb=0.001)
    text = str(refused.value)
    assert 'over the cap of 0.001 MB (MAX_TREE_MB in hooks/worktree-create.py)' in text and hook.FIX in text
    with pytest.raises(hook.Refused) as refused:
        hook.create(str(repo), 'agent-disk', disk_usage=lambda root: Disk(hook.MIN_FREE_GB * sessions_room.GB - 1))
    assert f'under the floor of {hook.MIN_FREE_GB} GiB (MIN_FREE_GB in hooks/worktree-create.py)' in str(refused.value)
    assert [rev for _, rev in asked] == ['HEAD', 'HEAD']
    assert not (repo / '.claude' / 'worktrees' / 'agent-cap').exists()
    path, _ = hook.create(str(repo), 'agent-ok', disk_usage=lambda root: Disk(10 ** 15))
    assert Path(path).is_dir() and len(asked) == 3
    shared = sessions_room.checkout_bytes(str(repo), 'HEAD', hook.FIX)
    assert hook.checkout_bytes(str(repo), 'HEAD') == shared == pi_clone.checkout_bytes(str(repo), 'HEAD') > 4000


def test_check_room_returns_text_or_none(repo):
    root = str(repo)
    assert sessions_room.check_room(root, 'HEAD', 2048, 0, 'fix it', lambda _: Disk(10 ** 15)) is None
    over = sessions_room.check_room(root, 'HEAD', 0.001, 0, 'fix it', lambda _: Disk(10 ** 15))
    assert over.startswith('refused: the checkout of HEAD') and over.endswith(': fix it')
    low = sessions_room.check_room(root, 'HEAD', 2048, 1, 'fix it', lambda _: Disk(10))
    assert 'GiB free on the disk of' in low and low.endswith(': fix it')
    assert 'git ls-tree nope failed' in sessions_room.check_room(root, 'nope', 2048, 0, 'fix it', lambda _: Disk(1))


def test_worktree_create_refuses_without_room_module(repo, tmp_path):
    lone = tmp_path / 'install' / 'hooks' / 'worktree-create.py'  # no skills/sessions beside it
    lone.parent.mkdir(parents=True)
    shutil.copyfile(HOOK, lone)
    hook = load_hook(lone, 'worktree_create_alone')
    with pytest.raises(hook.Refused) as refused:
        hook.create(str(repo), 'agent-alone')
    assert str(refused.value) == 'Sinter install incomplete: run sinter.py install'
    assert not (repo / '.claude' / 'worktrees' / 'agent-alone').exists()


# -- pi session join: the row's own tree (T4b) --------------------------------------------------------------------------

ROLE = 'mapper'
NAME = 'pi:mapper'
CHAT_A = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
STAMP = '2026-10-06T20:00:00Z'
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'


@pytest.fixture
def pi_board(repo, tmp_path, monkeypatch):
    """The repo as a coordinated project with the Claude crew, `pi:mapper` on its outside list, the prefix file a temp
    one."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    with sessions._writing(repo) as conn:
        store.add_external(conn, NAME, STAMP)
    prefix = tmp_path / 'skill' / 'pi-command.json'
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    monkeypatch.setattr(sessions_pi_session, 'PREFIX_FILE', prefix)
    return repo


def pi(tmp_path, *argv, chat=CHAT_A):
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **pi_env(chat)}
    return sessions.main(['pi', 'session', *argv], env, NOW)


def tree_of(board):
    return board / '.claude' / 'worktrees' / 'pi-mapper'


def state_path(chat=CHAT_A):
    return core.state_file(Path(os.environ['SINTER_PI_STATE']), 'pi-' + chat)


def state(chat=CHAT_A):
    return json.loads(state_path(chat).read_text(encoding='utf-8'))


def named(board, chat=CHAT_A):
    with sessions._reading(board) as conn:
        found = conn.execute('SELECT name FROM sessions WHERE conversation_id = ?', ('pi-' + chat,)).fetchone()
    return found['name'] if found is not None else None


def has_branch(board):
    return git(board, 'rev-parse', '--verify', '--quiet', 'refs/heads/pi/mapper').returncode == 0


def test_join_refused_without_extension_seen(pi_board, tmp_path, capsys):
    pi_env(CHAT_A, extension_seen=False)  # the state file the hook would write, without extensionSeenAt
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    out = capsys.readouterr().out
    assert sessions_outside.NO_EXTENSION in out and 'sinter.py install' in out
    assert not tree_of(pi_board).exists() and not has_branch(pi_board)
    assert named(pi_board) is None and 'bound' not in state()


def test_join_creates_tree_and_branch(pi_board, tmp_path):
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    tree = tree_of(pi_board)
    assert (tree / 'a.txt').is_file()
    assert git(tree, 'rev-parse', '--abbrev-ref', 'HEAD').stdout.strip() == 'pi/mapper'
    assert git(pi_board, 'rev-parse', 'pi/mapper').stdout == git(pi_board, 'rev-parse', 'HEAD').stdout
    assert named(pi_board) == NAME
    (tree / 'work.txt').write_text('kept', encoding='utf-8')
    assert pi(tmp_path, 'join', '--role', ROLE) == 0  # the same session again: its tree kept
    assert (tree / 'work.txt').read_text(encoding='utf-8') == 'kept'
    assert git(pi_board, 'worktree', 'remove', '--force', str(tree)).returncode == 0
    made = []
    assert sessions_pi_session.make_tree(pi_board, ROLE, made).resolve() == tree.resolve()  # a lone branch attached
    assert made == ['tree'] and git(tree, 'rev-parse', '--abbrev-ref', 'HEAD').stdout.strip() == 'pi/mapper'


def test_join_tree_room_refuses(pi_board, tmp_path, capsys, monkeypatch):
    hook, asked = load_hook(), []
    real = sessions_room.check_room

    def spied(*args, **kwargs):
        asked.append(args[2:4])
        return real(*args, **kwargs)
    monkeypatch.setattr(sessions_room, 'check_room', spied)
    with monkeypatch.context() as patch:
        patch.setattr(sessions_pi_session, 'MAX_TREE_MB', 0.001)
        assert pi(tmp_path, 'join', '--role', ROLE) == 2
    out = capsys.readouterr().out
    assert 'over the cap of 0.001 MB (MAX_TREE_MB in hooks/worktree-create.py)' in out
    assert not tree_of(pi_board).exists() and not has_branch(pi_board)
    assert named(pi_board) is None and 'bound' not in state()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert asked[-1] == (hook.MAX_TREE_MB, hook.MIN_FREE_GB)  # the hook's own values


def test_join_writes_bound(pi_board, tmp_path):
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    data = state()
    assert data['bound']['name'] == 'pi:mapper' and Path(data['bound']['tree']).resolve() == tree_of(pi_board).resolve()
    assert data['extensionSeenAt'] == '2026-10-06T19:00:00Z' and set(data) == {'project', 'extensionSeenAt', 'bound'}


def test_join_failure_removes_new_tree_and_branch(pi_board, tmp_path, capsys, monkeypatch):
    """Ruling T4b-b: the tree comes before the row; the bound write refused (its lock held) -> the row rolled back,
    the new tree and branch removed. T1b-M1: a refused lock fails the command."""
    pi_env(CHAT_A)
    core.lock_file(state_path()).write_text('', encoding='utf-8')
    monkeypatch.setattr(outside_rows, 'STATE_LOCK_WAIT_S', 0.05)
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert 'stays locked' in capsys.readouterr().out
    assert not tree_of(pi_board).exists() and not has_branch(pi_board)
    assert named(pi_board) is None and 'bound' not in state()
    assert git(pi_board, 'worktree', 'list', '--porcelain').stdout.count('worktree ') == 1


def test_leave_clears_bound(pi_board, tmp_path, capsys, monkeypatch):
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    lock = core.lock_file(state_path())
    lock.write_text('', encoding='utf-8')
    monkeypatch.setattr(outside_rows, 'STATE_LOCK_WAIT_S', 0.05)
    assert pi(tmp_path, 'leave') == 2  # T1b-M1: the lock refused -> nothing changed
    assert 'stays locked' in capsys.readouterr().out and named(pi_board) == NAME and 'bound' in state()
    lock.unlink()
    assert pi(tmp_path, 'leave') == 0
    assert named(pi_board) is None and set(state()) == {'project', 'extensionSeenAt'}
    assert tree_of(pi_board).is_dir()  # leave keeps the tree and its work


def test_release_clears_bound(pi_board, tmp_path, capsys):
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    env = {**me(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_C, 'CLAUDE_PID': '102'}
    assert sessions_files._in_scope(lambda: external.run_release(
        tmp_path, env, NOW, NAME, False, state_of=alive, in_chain=lambda pid: pid == 102)) == 0
    assert named(pi_board) is None and 'bound' not in state()


def test_verb_from_own_tree_accepted(pi_board, tmp_path, capsys, monkeypatch):
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    monkeypatch.chdir(tree_of(pi_board))
    assert pi(tmp_path, 'status', '--doing', 'mapping') == 0, capsys.readouterr().out
    with sessions._reading(pi_board) as conn:
        found = next(each for each in store.read_sessions(conn) if each['sessionId'] == 'pi-' + CHAT_A)
    assert found['status']['doing'] == 'mapping'


def test_briefing_names_tree_and_q4_line(pi_board, tmp_path, capsys):
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    out = capsys.readouterr().out
    flat = ' '.join(out.split())  # the briefing wraps its lines
    assert tree_of(pi_board).resolve().as_posix() in out and 'branch pi/mapper' in flat
    assert 'write and edit stay inside your own tree' in flat
    assert 'bash and powershell' in flat and 'MCP' in flat and 'other extensions' in flat and 'not checked' in flat
    assert 'restarted with -ne' in flat and 'stays joined' in flat
    assert f'{PREFIX} pi session inbox' in out and f'{PREFIX} pi session done j<id> --note-file F' in out


def test_briefing_no_prefix_file(pi_board, tmp_path, capsys, monkeypatch):
    missing = tmp_path / 'missing' / 'pi-command.json'
    shipped = Path(sessions_pi_session.__file__).with_name('pi-command.json')
    there = shipped.exists()
    monkeypatch.setattr(sessions_pi_session, 'PREFIX_FILE', missing)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    out = capsys.readouterr().out
    assert 'sessions.py pi session inbox' in out and sessions_outside.PI.texts.no_prefix in out
    assert 'sinter.py install' in sessions_outside.PI.texts.no_prefix
    assert not missing.exists() and shipped.exists() == there  # R6: no verb writes the prefix file

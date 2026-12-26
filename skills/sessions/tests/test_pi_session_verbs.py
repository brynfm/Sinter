"""Pi sessions plan T4b (j353): `pi session` join with its own worktree (spec D3 [I5]), `bound` in the row's state
under the core lock (R5, T1b-M1), the extension check (R4), the briefing (Q4, R6), leave and release clearing `bound`
(T2b-M3); and R7: the tree room check lives in sessions_room, hooks/worktree-create.py loads it as it loads sessions
code and refuses a tree when the module is missing. Real git repositories: target sessions-git. Temp roots only; no
machine or user git config."""
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

import outside_hook_core as core
import sessions_external as external
import sessions_files
import sessions_outside
import sessions_outside_rows as outside_rows
import sessions_pi_caller
import sessions_pi_clone as pi_clone
import sessions_pi_session
import sessions_room
from sessions_base import Refusal
from helpers import (NOW, SID_C, START, alive, coordinated, coordinator_file, crew, git, git_project, link_folder, me, sessions,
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
    """skills/sessions installed beside the hook, its room module missing: an install puts it back."""
    lone = tmp_path / 'install' / 'hooks' / 'worktree-create.py'
    lone.parent.mkdir(parents=True)
    (tmp_path / 'install' / 'skills' / 'sessions').mkdir(parents=True)  # the skill there, sessions_room.py not
    shutil.copyfile(HOOK, lone)
    hook = load_hook(lone, 'worktree_create_alone')
    with pytest.raises(hook.Refused) as refused:
        hook.create(str(repo), 'agent-alone')
    assert str(refused.value) == 'Sinter install incomplete: run sinter.py install --harness claude'
    assert not (repo / '.claude' / 'worktrees' / 'agent-alone').exists()


def test_worktree_create_names_missing_sessions_skill(repo, tmp_path):
    """A-M6: no sessions skill beside the hook (the machine list leaves it out): a bare install cannot fix that, so the
    refusal says what does."""
    lone = tmp_path / 'install' / 'hooks' / 'worktree-create.py'  # no skills/sessions beside it
    lone.parent.mkdir(parents=True)
    shutil.copyfile(HOOK, lone)
    hook = load_hook(lone, 'worktree_create_no_skill')
    with pytest.raises(hook.Refused) as refused:
        hook.create(str(repo), 'agent-alone')
    assert str(refused.value) == ('The sessions skill is not installed: add "sessions" to "skills" in the machine list, '
                                  'then run sinter.py install --harness claude')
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


def test_join_before_first_message(pi_board, tmp_path, capsys):
    """Spec D2: Pi writes its session file at the first message; a path set but not on disk -> PI_FIRST_MESSAGE, before
    any write (no tree, no row, no state). An empty path stays PI_EPHEMERAL."""
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **pi_env(CHAT_A)}
    before = state()
    for file, text in ((str(tmp_path / 'none.jsonl'), sessions_pi_caller.PI_FIRST_MESSAGE),
                       ('', sessions_pi_caller.PI_EPHEMERAL)):
        assert sessions.main(['pi', 'session', 'join', '--role', ROLE], {**env, 'PI_SESSION_FILE': file}, NOW) == 2
        assert capsys.readouterr().out.strip() == text
        assert not tree_of(pi_board).exists() and not has_branch(pi_board)
        assert named(pi_board) is None and state() == before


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
    pi_env(CHAT_A)
    before = state()
    assert set(before) == {'project', 'extensionSeenAt', 'extensionMark', 'selectionOwner'}
    assert before['selectionOwner'] == {'mark': before['extensionMark'], 'generation': 'ef' * 16}
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    data = state()
    assert data['bound']['name'] == 'pi:mapper' and Path(data['bound']['tree']).resolve() == tree_of(pi_board).resolve()
    assert data['extensionSeenAt'] == '2026-10-06T19:00:00Z'
    assert data == {**before, 'bound': data['bound']}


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
    pi_env(CHAT_A)
    before = state()
    assert set(before) == {'project', 'extensionSeenAt', 'extensionMark', 'selectionOwner'}
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    lock = core.lock_file(state_path())
    lock.write_text('', encoding='utf-8')
    monkeypatch.setattr(outside_rows, 'STATE_LOCK_WAIT_S', 0.05)
    assert pi(tmp_path, 'leave') == 2  # T1b-M1: the lock refused -> nothing changed
    assert 'stays locked' in capsys.readouterr().out and named(pi_board) == NAME and 'bound' in state()
    lock.unlink()
    assert pi(tmp_path, 'leave') == 0
    assert named(pi_board) is None and state() == before
    assert tree_of(pi_board).is_dir()  # leave keeps the tree and its work


def test_release_frees_the_seat_for_another_join(pi_board, tmp_path):
    """Review I1: `external release` vacates the role seat in its write; `role show` names no holder; another Pi
    chat's join then takes it."""
    import sessions_role_store as roles
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    env = {**me(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_C, 'CLAUDE_PID': '102'}
    assert sessions_files._in_scope(lambda: external.run_release(
        tmp_path, env, NOW, NAME, False, state_of=alive, in_chain=lambda pid: pid == 102)) == 0
    with sessions_files._reading(pi_board) as conn:
        assert roles.binding(conn, ROLE).holder is None
    assert pi(tmp_path, 'join', '--role', ROLE, chat=CHAT_B) == 0
    with sessions_files._reading(pi_board) as conn:
        assert roles.binding(conn, ROLE).holder == core.row_id(CHAT_B, core.PI_PREFIX)


def test_join_then_leave_moves_the_seat(pi_board, tmp_path):
    """Review M5: join claims the seat (member, holder); leave vacates it and marks the member left."""
    import sessions_role_store as roles
    row = core.row_id(CHAT_A, core.PI_PREFIX)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    with sessions_files._reading(pi_board) as conn:
        assert roles.binding(conn, ROLE).holder == row and roles.member(conn, ROLE, row).harness == 'pi'
    assert pi(tmp_path, 'leave') == 0
    with sessions_files._reading(pi_board) as conn:
        assert roles.binding(conn, ROLE).holder is None and roles.member(conn, ROLE, row).left_at is not None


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
    scratch = core.scratch_dir('pi-' + CHAT_A)  # T4b-M5: D6's second write root, from its source
    assert scratch.as_posix() in flat and scratch.parent.name == 'sinter-pi'
    assert 'Start Pi in that folder' not in flat and 'cd into it' in flat  # T4b-M12: what the model can do
    assert 'MCP' in flat and 'other extensions' in flat and 'are not checked' in flat
    assert 'bash, powershell, find and grep meet the same command rules as a Claude session' in flat  # spec D6
    assert ('On a turn the board started (a wake), commands run only in your own tree or scratch folder.' in flat
            and 'bash and powershell, and other tools' not in flat and 'commands unchecked' not in flat)
    assert ("A Pi started without Sinter's extension (-ne) cannot use the board until it is restarted without -ne."
            in flat and 'stays joined' not in flat and 'nothing is checked' not in flat)  # spec D5
    assert f'{PREFIX} pi session inbox' in out and f'{PREFIX} pi session done j<id> --note-file F' in out
    assert 'report in F (scratch folder):' in flat and 'rev-parse' not in flat  # done records the full tip itself (G9)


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


# -- fix round 1 (T4b review I1, I2, M1-M4, M10, M11) -------------------------------------------------------------------

CHAT_B = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d'


def test_no_tree_is_made_where_a_link_leads_out_of_the_project(pi_board, tmp_path_factory):
    away = tmp_path_factory.mktemp('away')
    link_folder(pi_board / '.claude' / 'worktrees', away)
    with pytest.raises(Refusal, match='links out of the project'):
        sessions_pi_session.make_tree(pi_board, ROLE, [])
    assert not list(away.iterdir())


def git_that(monkeypatch, *words, before=None):
    """The join's git: a call holding `words` fails as one stopped at its time limit does; `before` runs first, and
    then the call goes through."""
    real = sessions_pi_session._git

    def stand_in(folder, *args, **more):
        if set(words) <= set(args):
            if before is None:
                return subprocess.CompletedProcess(args, 1, '', 'timed out')
            before()
        return real(folder, *args, **more)
    monkeypatch.setattr(sessions_pi_session, '_git', stand_in)


@pytest.mark.parametrize('words', [('worktree', 'list'), ('rev-parse', '--verify')])
def test_a_git_question_that_fails_never_costs_the_roles_branch(pi_board, monkeypatch, words):
    git(pi_board, 'branch', 'pi/mapper', git(pi_board, 'commit-tree', '-p', 'HEAD', '-m', 'not landed',
                                             'HEAD^{tree}').stdout.strip())
    git_that(monkeypatch, *words)
    with pytest.raises(Refusal, match=' '.join(words[:1])):
        sessions_pi_session.make_tree(pi_board, ROLE, [])
    assert has_branch(pi_board) and not tree_of(pi_board).exists()


def test_a_failed_join_deletes_nothing_behind_a_link_made_meanwhile(pi_board, tmp_path_factory, monkeypatch):
    away = tmp_path_factory.mktemp('away')
    theirs = away / tree_of(pi_board).name / 'theirs.txt'
    theirs.parent.mkdir()
    theirs.write_text('theirs', encoding='utf-8')
    git_that(monkeypatch, 'worktree', 'add', before=lambda: link_folder(pi_board / '.claude' / 'worktrees', away))
    with pytest.raises(Refusal, match='worktree add'):
        sessions_pi_session.make_tree(pi_board, ROLE, [])
    assert theirs.is_file()


def test_the_roles_tree_is_made_without_a_hook_a_commit_can_change(pi_board, tmp_path, capsys):
    ran, hook = tmp_path / 'ran', pi_board / '.husky' / 'post-checkout'
    hook.parent.mkdir()
    hook.write_text(f'#!/bin/sh\necho ran > "{ran.as_posix()}"\n', encoding='utf-8', newline='\n')
    hook.chmod(0o755)
    git(pi_board, 'config', 'core.hooksPath', '.husky')
    assert sessions_pi_session.make_tree(pi_board, ROLE, []).is_dir()
    assert not ran.exists() and 'left out' in capsys.readouterr().err


def test_a_roles_tree_with_tracked_files_gone_is_said_when_it_is_taken_again(pi_board, capsys):
    tree = add_tree(pi_board)
    assert sessions_pi_session.make_tree(pi_board, ROLE, []) == tree and not capsys.readouterr().err
    (tree / 'a.txt').unlink()
    assert sessions_pi_session.make_tree(pi_board, ROLE, []) == tree
    assert '1 of its tracked files' in capsys.readouterr().err
    (tree / '.git').unlink()
    with pytest.raises(Refusal, match='stopped part way'):
        sessions_pi_session.make_tree(pi_board, ROLE, [])


def test_drop_tree_keeps_what_git_does_not_answer_for(pi_board, monkeypatch, capsys):
    tree = add_tree(pi_board)
    for words in (('worktree', 'list'), ('worktree', 'remove')):
        with monkeypatch.context() as patch:
            git_that(patch, *words)
            sessions_pi_session.drop_tree(pi_board, ROLE, ['tree', 'branch'])
        assert (tree / 'a.txt').is_file() and has_branch(pi_board) and 'failed' in capsys.readouterr().err
    git(tree, 'commit', '-q', '--allow-empty', '-m', 'work')
    sessions_pi_session.drop_tree(pi_board, ROLE, ['tree', 'branch'])
    assert not tree.exists() and has_branch(pi_board) and 'branch -d failed' in capsys.readouterr().err


def second_join_in_make_tree(tmp_path, monkeypatch, then=None):
    """Join B runs while join A is inside make_tree (A's tree made, its row not written); then `then`. B's exit codes."""
    real, codes, started = sessions_pi_session.make_tree, [], []

    def racing(project, role, made=None):
        tree = real(project, role, made)
        if not started:  # A's call only: B's own make_tree (when it gets that far) runs plain
            started.append(True)
            codes.append(pi(tmp_path, 'join', '--role', ROLE, chat=CHAT_B))
            if then is not None:
                then()
        return tree
    monkeypatch.setattr(sessions_pi_session, 'make_tree', racing)
    monkeypatch.setattr(sessions_pi_session, 'JOIN_WAIT_SECONDS', 0.05, raising=False)
    return codes


def test_second_join_of_a_role_refused_while_the_first_holds_its_lock(pi_board, tmp_path, capsys, monkeypatch):
    """I1, ruling T4b-d: one lock per role, held from the read checks to the commit: a join arriving meanwhile is
    refused before any git and removes nothing of the first's."""
    second = second_join_in_make_tree(tmp_path, monkeypatch)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert second == [2] and 'Another join of pi:mapper' in capsys.readouterr().out
    assert named(pi_board) == NAME and named(pi_board, CHAT_B) is None and 'bound' not in state(CHAT_B)
    assert (tree_of(pi_board) / 'a.txt').is_file() and has_branch(pi_board) and 'bound' in state()


def test_join_failing_after_another_tried_leaves_no_row_without_its_tree(pi_board, tmp_path, capsys, monkeypatch):
    """I1 scenario B: A's write fails (its bound refused) after B tried the role: B never committed meanwhile, so the
    tree A removes is its own, held by no row."""
    pi_env(CHAT_A)
    monkeypatch.setattr(outside_rows, 'STATE_LOCK_WAIT_S', 0.05)
    second = second_join_in_make_tree(
        tmp_path, monkeypatch, then=lambda: core.lock_file(state_path()).write_text('', encoding='utf-8'))
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert second == [2] and 'stays locked' in capsys.readouterr().out
    assert named(pi_board) is None and named(pi_board, CHAT_B) is None
    assert not tree_of(pi_board).exists() and not has_branch(pi_board)


def add_tree(board):
    tree = tree_of(board)
    assert git(board, 'worktree', 'add', '-q', '-b', 'pi/mapper', str(tree), 'HEAD').returncode == 0
    return tree


def half_checkout(board):
    """What a killed `worktree add` leaves: registered, locked `initializing`, files missing."""
    tree = add_tree(board)
    assert git(board, 'worktree', 'lock', '--reason', 'initializing', str(tree)).returncode == 0
    (tree / 'a.txt').unlink()
    return tree


def test_join_refuses_a_locked_tree(pi_board, tmp_path, capsys):
    """I2: as hooks/worktree-create.py, a locked registration is refused, never bound; nothing removed."""
    tree = half_checkout(pi_board)
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    flat = ' '.join(capsys.readouterr().out.split())
    assert 'is locked (initializing)' in flat and 'git worktree unlock' in flat
    assert named(pi_board) is None and 'bound' not in state()
    assert tree.is_dir() and has_branch(pi_board)


def test_join_refuses_a_registered_tree_whose_folder_is_gone(pi_board, tmp_path, capsys):
    shutil.rmtree(add_tree(pi_board))
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert 'its folder gone' in ' '.join(capsys.readouterr().out.split())
    assert named(pi_board) is None and 'bound' not in state()


def test_drop_tree_removes_a_locked_half_checkout(pi_board):
    """I2: `remove --force --force`: a locked tree this call made goes, its registration and branch with it."""
    tree, away = half_checkout(pi_board), pi_board.parent / 'away'
    git(pi_board, 'worktree', 'add', '-q', '-b', 'away', str(away))
    shutil.rmtree(away)  # or on a drive not mounted now: its entry is not this join's to drop
    sessions_pi_session.drop_tree(pi_board, ROLE, ['tree', 'branch'])
    assert not tree.exists() and not has_branch(pi_board)
    listed = git(pi_board, 'worktree', 'list', '--porcelain').stdout
    assert listed.count('worktree ') == 2 and 'refs/heads/away' in listed


def run_failing(call):
    try:
        return call()
    except sqlite3.Error:
        return None


def failing_write(*args, **kwargs):
    raise sqlite3.OperationalError('disk I/O error')


def test_leave_puts_bound_back_when_its_row_write_fails(pi_board, tmp_path, monkeypatch):
    """M1: `bound` cleared inside the write transaction comes back when the row write fails."""
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    monkeypatch.setattr(store, 'write_session', failing_write)
    assert run_failing(lambda: pi(tmp_path, 'leave')) != 0
    assert named(pi_board) == NAME and state()['bound']['name'] == NAME


def test_release_puts_bound_back_when_its_row_write_fails(pi_board, tmp_path, monkeypatch):
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    env = {**me(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_C, 'CLAUDE_PID': '102'}
    monkeypatch.setattr(store, 'write_session', failing_write)
    assert run_failing(lambda: sessions_files._in_scope(lambda: external.run_release(
        tmp_path, env, NOW, NAME, False, state_of=alive, in_chain=lambda pid: pid == 102))) != 0
    assert named(pi_board) == NAME and state()['bound']['name'] == NAME


def test_join_commit_failure_takes_everything_back(pi_board, tmp_path, monkeypatch):
    """M2: the commit fails after `bound` was written: `bound` cleared, the new tree and branch removed, row unnamed."""
    real, failed = store.commit, []

    def commit(conn):
        row = conn.execute('SELECT name FROM sessions WHERE conversation_id = ?', ('pi-' + CHAT_A,)).fetchone()
        if row is not None and row['name'] == NAME and not failed:
            failed.append(True)
            raise sqlite3.OperationalError('disk I/O error')
        return real(conn)
    monkeypatch.setattr(store, 'commit', commit)
    assert run_failing(lambda: pi(tmp_path, 'join', '--role', ROLE)) != 0
    assert failed and named(pi_board) is None and 'bound' not in state()
    assert not tree_of(pi_board).exists() and not has_branch(pi_board)


def test_join_losing_the_name_at_its_write_keeps_the_tree(pi_board, tmp_path, capsys, monkeypatch):
    """M2: another row holds the name by the write's re-check: the tree stays (the holder's), this row unnamed."""
    real = sessions_pi_session.make_tree

    def raced(project, role, made=None):
        tree = real(project, role, made)
        with sessions._writing(pi_board) as conn:
            store.write_session(conn, {**sessions_files._payload(None, 'pi-' + CHAT_B), 'name': NAME,
                                       'updatedAt': STAMP}, STAMP)
        return tree
    monkeypatch.setattr(sessions_pi_session, 'make_tree', raced)
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert 'bound to another Pi session' in capsys.readouterr().out
    assert named(pi_board) is None and named(pi_board, CHAT_B) == NAME and 'bound' not in state()
    assert tree_of(pi_board).is_dir() and has_branch(pi_board)


def test_join_error_after_its_commit_keeps_the_join(pi_board, tmp_path, monkeypatch):
    """M3: an error after the commit is no failed commit: row, `bound` and tree stay."""
    real = sessions_files._finish

    def broken(writes, commit):
        real(writes, commit)
        raise OSError('after the commit')
    monkeypatch.setattr(sessions_files, '_finish', broken)
    with pytest.raises(OSError):
        pi(tmp_path, 'join', '--role', ROLE)
    assert named(pi_board) == NAME and state()['bound']['name'] == NAME and tree_of(pi_board).is_dir()


def test_pi_verb_under_claude_code_says_so(pi_board, tmp_path, capsys):
    """M4: a Claude Code session without Pi markers is told the verb is a Pi session's, not about two markers."""
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'CLAUDE_CODE_SESSION_ID': SID_C}
    assert sessions.main(['pi', 'session', 'status', '--doing', 'x'], env, NOW) == 2
    out = capsys.readouterr().out
    assert sessions_outside.PI.texts.only in out and 'both Pi and Claude Code markers' not in out
    assert 'Claude Code' in sessions_outside.PI.texts.only


def test_project_main_tree_refuses_when_worktree_list_fails(repo, monkeypatch):
    """M10: `worktree list` failing is PI_GIT_FAILED, never read as "not a linked tree"."""
    real = sessions_pi_caller._pi_git

    def failing(folder, *args):
        if args[:2] == ('worktree', 'list'):
            return subprocess.CompletedProcess(args, 128, '', 'fatal: list broken')
        return real(folder, *args)
    monkeypatch.setattr(sessions_pi_caller, '_pi_git', failing)
    with pytest.raises(Refusal) as refused:
        sessions_pi_caller.project_main_tree(repo)
    assert 'fatal: list broken' in str(refused.value)


def test_lone_branch_sized_by_its_full_ref(pi_board, monkeypatch):
    """M11: a lone branch's checkout is sized by refs/heads/..., as the hook does (a same-named tag never)."""
    asked, real = [], sessions_room.check_room

    def spied(*args, **kwargs):
        asked.append(args[1])
        return real(*args, **kwargs)
    monkeypatch.setattr(sessions_room, 'check_room', spied)
    assert git(pi_board, 'branch', 'pi/mapper').returncode == 0
    sessions_pi_session.make_tree(pi_board, ROLE, [])
    assert asked == ['refs/heads/pi/mapper']

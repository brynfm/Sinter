"""j403 T1: `pi session join --role R --add` adds an unlisted role and joins, only with the one-shot intent the Pi
extension writes after the user confirms in the Pi terminal (sessions_pi_join_intent); the nonce on stdin only. The
model's own shell can run any sessions.py command: `--add` without the matching intent is refused, nothing written,
no worktree. Real git repositories: target sessions-git. Temp roots only (conftest: SINTER_PI_STATE under tmp_path)."""
import hashlib
import io
import json
import os
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_core as core
import sessions_external as external
import sessions_outside
import sessions_outside_rows as outside_rows
import sessions_pi_caller
import sessions_pi_join_intent as intent
import sessions_pi_session
from helpers import NOW, SID_C, alive, git, me, sessions, store
from outside_cases import pi_env
from test_pi_session_verbs import (CHAT_A, CHAT_B, NAME, ROLE, STAMP, has_branch, named, pi, pi_board, repo,  # noqa: F401
                                   state, state_path)

NEW_ROLE = 'scout'
NEW_NAME = 'pi:scout'
NONCE = '0123456789abcdef' * 4
OTHER_NONCE = 'fedcba9876543210' * 4
CREATED = '2026-10-06T19:59:30.000Z'  # as JavaScript's toISOString writes it, 30 s before NOW
ROW_A = 'pi-' + CHAT_A
NOTICE = ('pi:scout added through /sinter-join, confirmed in a Pi terminal, in {project}; external release pi:scout, '
          'then external remove pi:scout, takes the chat and the role off again (a role that a chat of another tool '
          'joined since stays).')
ADD_REFUSED = 'This add needs /sinter-join typed in the Pi terminal.'


def state_root() -> Path:
    return Path(os.environ['SINTER_PI_STATE'])


def digest(nonce: str) -> str:
    return hashlib.sha256(nonce.encode('ascii')).hexdigest()


def write_intent(role=NEW_ROLE, nonce=NONCE, created=CREATED, row=ROW_A) -> Path:
    path = intent.intent_path(state_root(), row)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'role': role, 'nonceSha256': digest(nonce), 'createdAt': created}), encoding='utf-8')
    return path


def stdin_of(monkeypatch, data: bytes) -> None:
    monkeypatch.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(data)))  # M9: pytest's own stdin raises on read


def add(tmp_path, monkeypatch, role=NEW_ROLE, data=NONCE.encode('ascii'), chat=CHAT_A):
    stdin_of(monkeypatch, data)
    return pi(tmp_path, 'join', '--role', role, '--add', chat=chat)


def kept(board) -> list[str]:
    with sessions._reading(board) as conn:
        return store.externals(conn)


def notices(board) -> list[dict]:
    with sessions._reading(board) as conn:
        data = store.read_coordinator(conn) or {}
    return data.get('queue', {}).get(SID_C, {}).get('items', [])


def scout_tree(board) -> Path:
    return board / '.claude' / 'worktrees' / 'pi-scout'


def has_scout_branch(board) -> bool:
    return git(board, 'rev-parse', '--verify', '--quiet', 'refs/heads/pi/scout').returncode == 0


def nothing_added(board, chat=CHAT_A) -> None:
    assert kept(board) == [NAME]
    assert named(board, chat) is None and notices(board) == []
    assert not scout_tree(board).exists() and not has_scout_branch(board)


def in_make_tree(monkeypatch, step):
    """`step(project)` runs right after this join's tree is made: between its read and its write (review M6)."""
    real = sessions_pi_session.make_tree

    def staged(project, role, made=None):
        tree = real(project, role, made)
        step(project)
        return tree
    monkeypatch.setattr(sessions_pi_session, 'make_tree', staged)


# -- the intent and the nonce on their own ------------------------------------------------------------------------------


def test_take_intent_matches_once_and_deletes(tmp_path):
    root = tmp_path / 'state'
    path = intent.intent_path(root, ROW_A)
    assert path == root / 'join-intents' / f'{ROW_A}.json'
    for _ in range(2):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'role': NEW_ROLE, 'nonceSha256': digest(NONCE), 'createdAt': CREATED}),
                        encoding='utf-8')
        assert intent.take_intent(root, ROW_A, NEW_ROLE, NONCE, NOW) is True
        assert not path.exists() and list(path.parent.iterdir()) == []
        assert intent.take_intent(root, ROW_A, NEW_ROLE, NONCE, NOW) is False  # consumed: a replay refused


@pytest.mark.parametrize('fields, nonce, moment', [
    ({'role': 'pi:scout'}, NONCE, NOW),  # I4: the role stored bare
    ({'nonceSha256': hashlib.sha256(bytes.fromhex(NONCE)).hexdigest()}, NONCE, NOW),  # I4: over the hex text
    ({'createdAt': '2026-10-06T19:59:30Z'}, OTHER_NONCE, NOW),
    ({'createdAt': '2026-10-06T19:57:59.000Z'}, NONCE, NOW),  # 121 s old
    ({'createdAt': '2026-10-06T20:00:06.000Z'}, NONCE, NOW),  # 6 s ahead
    ({'createdAt': '2026-10-06T19:59:30'}, NONCE, NOW),  # no offset
    ({'createdAt': None}, NONCE, NOW),
    ({}, None, NOW),
    ({'role': 7}, NONCE, NOW),
])
def test_take_intent_refuses_and_deletes(tmp_path, fields, nonce, moment):
    root = tmp_path / 'state'
    path = intent.intent_path(root, ROW_A)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'role': NEW_ROLE, 'nonceSha256': digest(NONCE), 'createdAt': CREATED, **fields}),
                    encoding='utf-8')
    assert intent.take_intent(root, ROW_A, NEW_ROLE, nonce, moment) is False
    assert list(path.parent.iterdir()) == []


def test_take_intent_edges(tmp_path):
    root = tmp_path / 'state'
    path = intent.intent_path(root, ROW_A)
    assert intent.take_intent(root, ROW_A, NEW_ROLE, NONCE, NOW) is False  # no file, no folder
    path.parent.mkdir(parents=True)
    for text in ('not json', '[]', ''):
        path.write_text(text, encoding='utf-8')
        assert intent.take_intent(root, ROW_A, NEW_ROLE, NONCE, NOW) is False and not path.exists()
    for created, moment in (('2026-10-06T20:00:04.000Z', NOW), (CREATED, NOW + timedelta(seconds=89))):
        path.write_text(json.dumps({'role': NEW_ROLE, 'nonceSha256': digest(NONCE), 'createdAt': created}),
                        encoding='utf-8')
        assert intent.take_intent(root, ROW_A, NEW_ROLE, NONCE, moment) is True  # 4 s skew; 119 s old


def test_read_nonce_bounds():
    def text(data):
        return io.TextIOWrapper(io.BytesIO(data))
    assert intent.read_nonce(text(NONCE.encode('ascii') + b'\r\n')) == NONCE
    assert intent.read_nonce(text(b'  ' + NONCE.encode('ascii'))) == NONCE
    for data in (b'', NONCE.upper().encode('ascii'), NONCE[:-1].encode('ascii'), (NONCE + 'a').encode('ascii'),
                 b'\xff' * 64):
        assert intent.read_nonce(text(data)) is None
    assert intent.read_nonce(text(NONCE.encode('ascii') + b' ' * 300)) == NONCE  # read stops at 200 bytes
    assert intent.read_nonce(None) is None


CHILD = ('import sys; sys.path.insert(0, sys.argv[1]); import sessions_pi_join_intent as intent; '
         'intent.NONCE_READ_SECONDS = 0.3; print(intent.read_nonce(sys.stdin))')


def test_read_nonce_from_a_real_pipe():
    """The descriptor path: a closed pipe gives the nonce; a pipe left open gives None and the process still exits
    at once and cleanly (the reading thread holds no lock shutdown waits on)."""
    skill = str(Path(sessions_pi_session.__file__).parent)
    done = subprocess.run([sys.executable, '-c', CHILD, skill], input=NONCE.encode('ascii'), capture_output=True,
                          timeout=30)
    assert done.returncode == 0 and done.stdout.decode('ascii').strip() == NONCE
    child = subprocess.Popen([sys.executable, '-c', CHILD, skill], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
    try:
        started = time.monotonic()
        while child.poll() is None and time.monotonic() - started < 20:
            time.sleep(0.05)
        assert child.poll() == 0, 'the child waited on its open stdin'
        out, err = child.stdout.read(), child.stderr.read()
        assert out.decode('ascii').strip() == 'None' and err == b''
    finally:
        if child.poll() is None:
            child.kill()
        child.stdin.close()
        child.wait(timeout=30)


class Terminal:
    """stdin a terminal: read_nonce asks isatty and touches nothing else (M9: proves `at once`)."""
    def __init__(self):
        self.touched = []

    def isatty(self):
        return True

    def __getattr__(self, name):
        self.touched.append(name)
        pytest.fail(f'terminal stdin touched: {name}')


class Blocking:
    """A pipe whose writer never closes it (I7): its read blocks until released."""
    def __init__(self):
        self.release, self.buffer = threading.Event(), self

    def isatty(self):
        return False

    def fileno(self):
        raise io.UnsupportedOperation('no descriptor')

    def read(self, size=-1):
        self.release.wait(10)
        return b''


# -- the CLI: refused without the intent --------------------------------------------------------------------------------


def test_add_without_intent_refused(pi_board, tmp_path, capsys, monkeypatch):
    """Review Focus 1: the model's shell runs `--add` with a well-formed nonce but no intent file."""
    assert add(tmp_path, monkeypatch) == 2
    assert capsys.readouterr().out.strip() == ADD_REFUSED
    nothing_added(pi_board)


@pytest.mark.parametrize('case', ['nonce', 'role', 'row'])
def test_add_wrong_nonce_role_row_refused(pi_board, tmp_path, capsys, monkeypatch, case):
    path = write_intent(**{'nonce': {'nonce': OTHER_NONCE}, 'role': {'role': 'other'},
                           'row': {'row': 'pi-' + CHAT_B}}[case])
    assert add(tmp_path, monkeypatch) == 2
    assert capsys.readouterr().out.strip() == ADD_REFUSED
    nothing_added(pi_board)
    assert path.exists() == (case == 'row')  # this row's intent consumed; another row's is not this one's to take
    assert not intent.intent_path(state_root(), ROW_A).exists()


@pytest.mark.parametrize('created', ['2026-10-06T19:57:59.000Z', '2026-10-06T20:00:06.000Z'])
def test_add_expired_and_future_intent_refused(pi_board, tmp_path, capsys, monkeypatch, created):
    path = write_intent(created=created)
    assert add(tmp_path, monkeypatch) == 2
    assert capsys.readouterr().out.strip() == ADD_REFUSED
    nothing_added(pi_board)
    assert not path.exists()


def test_intent_consumed_on_success_and_on_refusal(pi_board, tmp_path, capsys, monkeypatch):
    """Review Focus 2: a refused try consumes the intent, so the right nonce after it is refused too; a success
    consumes it as well (the same nonce taken again: refused)."""
    path = write_intent()
    assert add(tmp_path, monkeypatch, data=OTHER_NONCE.encode('ascii')) == 2
    assert add(tmp_path, monkeypatch) == 2
    assert capsys.readouterr().out.strip().splitlines() == [ADD_REFUSED, ADD_REFUSED]
    nothing_added(pi_board)
    write_intent()
    assert add(tmp_path, monkeypatch) == 0 and not path.exists()
    assert intent.take_intent(state_root(), ROW_A, NEW_ROLE, NONCE, NOW) is False


def test_add_terminal_stdin_refused_at_once(pi_board, tmp_path, capsys, monkeypatch):
    """Review Focus 5: a hand-run `--add` at a terminal: refused at once, nothing read; the intent consumed (M5)."""
    path, terminal = write_intent(), Terminal()
    monkeypatch.setattr(sys, 'stdin', terminal)
    started = time.monotonic()
    assert pi(tmp_path, 'join', '--role', NEW_ROLE, '--add') == 2
    assert time.monotonic() - started < intent.NONCE_READ_SECONDS
    assert terminal.touched == [] and capsys.readouterr().out.strip() == ADD_REFUSED
    nothing_added(pi_board)
    assert not path.exists()


def test_add_empty_stdin_refused_intent_gone(pi_board, tmp_path, capsys, monkeypatch):
    """M5: a valid intent with no nonce on stdin: refused, the intent consumed."""
    path = write_intent()
    assert add(tmp_path, monkeypatch, data=b'') == 2
    assert capsys.readouterr().out.strip() == ADD_REFUSED
    nothing_added(pi_board)
    assert not path.exists()


def test_add_open_stdin_times_out(pi_board, tmp_path, capsys, monkeypatch):
    """I7: stdin a pipe never closed: the bounded read gives up before the join lock; the refusal comes under it, at
    take_intent, which consumes the intent."""
    path = write_intent()
    blocking = Blocking()
    monkeypatch.setattr(sys, 'stdin', blocking)
    monkeypatch.setattr(intent, 'NONCE_READ_SECONDS', 0.05)
    try:
        assert pi(tmp_path, 'join', '--role', NEW_ROLE, '--add') == 2
    finally:
        blocking.release.set()
    assert capsys.readouterr().out.strip() == ADD_REFUSED
    nothing_added(pi_board)
    assert not path.exists()


# -- the CLI: the right intent ------------------------------------------------------------------------------------------


def test_add_right_intent_adds_and_joins(pi_board, tmp_path, capsys, monkeypatch):
    path = write_intent()
    assert add(tmp_path, monkeypatch) == 0
    out = capsys.readouterr().out
    assert NEW_NAME in out
    assert kept(pi_board) == sorted([NAME, NEW_NAME]) and named(pi_board) == NEW_NAME
    assert (scout_tree(pi_board) / 'a.txt').is_file() and has_scout_branch(pi_board)
    assert state()['bound']['name'] == NEW_NAME and not path.exists()
    assert [item['text'] for item in notices(pi_board)] == [NOTICE.format(project=pi_board.name)]


def test_add_notice_in_coordinator_backlog(pi_board, tmp_path, monkeypatch):
    """I3: the notice sits in the coordinator's queue under its conversation id, from this row."""
    write_intent()
    assert add(tmp_path, monkeypatch) == 0
    items = notices(pi_board)
    assert len(items) == 1
    assert items[0]['sender'] == {'id': ROW_A, 'name': NEW_NAME}
    assert items[0]['job'] == 'pi:scout added through /sinter-join'
    assert items[0]['text'] == NOTICE.format(project=pi_board.name)


def test_add_notice_shown_and_closed_by_the_coordinators_backlog(pi_board, tmp_path, capsys, monkeypatch):
    """Final review M5: the coordinator's own `backlog` shows the queued notice; `backlog done j<id>` closes it."""
    write_intent()
    assert add(tmp_path, monkeypatch) == 0
    capsys.readouterr()
    number = notices(pi_board)[0]['id']
    coordinator = me(tmp_path, SID_C, 102)
    assert sessions.run_backlog(tmp_path, coordinator, NOW, None, state_of=alive) == 0
    shown = ' '.join(capsys.readouterr().out.split())
    assert f'j{number}.' in shown and NOTICE.format(project=pi_board.name) in shown
    assert sessions.run_backlog(tmp_path, coordinator, NOW, 'done', number=f'j{number}', state_of=alive) == 0
    assert notices(pi_board) == []
    assert sessions.run_backlog(tmp_path, coordinator, NOW, None, state_of=alive) == 0
    assert NOTICE.format(project=pi_board.name) not in ' '.join(capsys.readouterr().out.split())


def test_listed_role_with_intent_plain_join(pi_board, tmp_path, monkeypatch):
    path = write_intent(role=ROLE)
    assert add(tmp_path, monkeypatch, role=ROLE) == 0
    assert kept(pi_board) == [NAME] and named(pi_board) == NAME and notices(pi_board) == []
    assert not path.exists()


def test_listed_role_add_without_intent_plain_join(pi_board, tmp_path, monkeypatch):
    """A listed role needs no intent: `--add` joins it as a plain join would."""
    assert add(tmp_path, monkeypatch, role=ROLE, data=b'') == 0
    assert kept(pi_board) == [NAME] and named(pi_board) == NAME and notices(pi_board) == []


def test_add_run_shaped_and_invalid_refused(pi_board, tmp_path, capsys, monkeypatch):
    path = write_intent(role='j12-3')
    assert add(tmp_path, monkeypatch, role='j12-3') == 2
    assert capsys.readouterr().out.strip() == external.PI_RUN_SHAPED.format(name='pi:j12-3')
    assert not path.exists() and kept(pi_board) == [NAME] and notices(pi_board) == []
    assert not (pi_board / '.claude' / 'worktrees' / 'pi-j12-3').exists()
    path = write_intent(role='Bad_Role')
    assert add(tmp_path, monkeypatch, role='Bad_Role') == 2
    assert capsys.readouterr().out.strip() == sessions_outside.BAD_ROLE.format(role='Bad_Role')
    assert path.exists()  # M5: refused before the add path: the intent left to expire
    assert kept(pi_board) == [NAME] and named(pi_board) is None


def fill_names(project, count):
    with sessions._writing(project) as conn:
        for number in range(count):
            store.add_external(conn, f'pi:n{number}', STAMP)


def test_add_names_max_at_read_and_write(pi_board, tmp_path, capsys, monkeypatch):
    fill_names(pi_board, external.NAMES_MAX - 1)  # 20 kept with pi:mapper
    write_intent()
    assert add(tmp_path, monkeypatch) == 2
    assert capsys.readouterr().out.strip() == external.NAMES_FULL.format(most=external.NAMES_MAX)
    assert not scout_tree(pi_board).exists() and not has_scout_branch(pi_board)
    with sessions._writing(pi_board) as conn:
        store.remove_external(conn, 'pi:n0')
    in_make_tree(monkeypatch, lambda project: fill_names(project, 1))  # 20 again by the write
    write_intent()
    assert add(tmp_path, monkeypatch) == 2
    assert capsys.readouterr().out.strip() == external.NAMES_FULL.format(most=external.NAMES_MAX)
    assert NEW_NAME not in kept(pi_board) and named(pi_board) is None and notices(pi_board) == []
    assert not scout_tree(pi_board).exists() and not has_scout_branch(pi_board)


def drop_coordinator(project):
    with sessions._writing(project) as conn:
        conn.execute('DELETE FROM coordinator')


def test_add_no_coordinator_refused(pi_board, tmp_path, capsys, monkeypatch):
    """No coordinator at the write: the whole add refused, nothing written, the tree removed."""
    write_intent()
    in_make_tree(monkeypatch, drop_coordinator)
    assert add(tmp_path, monkeypatch) == 2
    assert capsys.readouterr().out.strip() == sessions_pi_caller.PI_NO_COORDINATOR
    assert kept(pi_board) == [NAME] and named(pi_board) is None and 'bound' not in state()
    assert not scout_tree(pi_board).exists() and not has_scout_branch(pi_board)


def test_join_failure_after_add_leaves_no_name_no_notice(pi_board, tmp_path, capsys, monkeypatch):
    """Review Focus 3: the add staged in the write transaction, then `bound` refused (its lock held): the name, the
    notice and the row all rolled back, the tree removed."""
    write_intent()
    pi_env(CHAT_A)
    core.lock_file(state_path()).write_text('', encoding='utf-8')
    monkeypatch.setattr(outside_rows, 'STATE_LOCK_WAIT_S', 0.05)
    assert add(tmp_path, monkeypatch) == 2
    assert 'stays locked' in capsys.readouterr().out
    nothing_added(pi_board)
    assert 'bound' not in state()


def test_add_listed_at_read_removed_at_write_refused(pi_board, tmp_path, capsys, monkeypatch):
    """I2: listed at the read (a plain join), removed before the write: refused as unlisted (exit 2: `--add` given),
    never added on the way."""
    def remove(project):
        with sessions._writing(project) as conn:
            store.remove_external(conn, NAME)
    write_intent(role=ROLE)
    in_make_tree(monkeypatch, remove)
    assert add(tmp_path, monkeypatch, role=ROLE) == 2
    assert capsys.readouterr().out.strip() == sessions_outside.UNKNOWN_ROLE.format(name=NAME)
    assert kept(pi_board) == [] and named(pi_board) is None and notices(pi_board) == []
    assert not (pi_board / '.claude' / 'worktrees' / 'pi-mapper').exists() and not has_branch(pi_board)


def test_add_for_own_bound_name_unlisted_takes_the_write(pi_board, tmp_path, monkeypatch):
    """I2: this row bound to the name, the name off the list (external remove refuses that; pinned anyway): `--add`
    with the intent writes the name back. j614 S2b: the role is known by its binding (role_bindings, the truth), so
    nothing is added and no notice queued; the externals row follows the binding, also on the holder's own rejoin."""
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    with sessions._writing(pi_board) as conn:
        store.remove_external(conn, NAME)
    write_intent(role=ROLE)
    assert add(tmp_path, monkeypatch, role=ROLE) == 0
    assert kept(pi_board) == [NAME] and named(pi_board) == NAME
    assert notices(pi_board) == []


def test_not_listed_exit_4(pi_board, tmp_path, capsys):
    """No `--add`, role not listed: exit 4, the refusal line, then `project: <name>` for the extension's confirm (I5)."""
    assert pi(tmp_path, 'join', '--role', NEW_ROLE) == sessions_pi_session.JOIN_NOT_LISTED_EXIT == 4
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [sessions_outside.UNKNOWN_ROLE.format(name=NEW_NAME), f'project: {pi_board.name}']
    nothing_added(pi_board)


def test_plain_join_listed_at_read_removed_at_write_exit_4(pi_board, tmp_path, capsys, monkeypatch):
    """T1-m2(a): a plain join, the role removed between the read and the write: exit 4 and the project line after
    the tree is dropped (the extension may then offer the add), nothing added."""
    def remove(project):
        with sessions._writing(project) as conn:
            store.remove_external(conn, NAME)
    in_make_tree(monkeypatch, remove)
    assert pi(tmp_path, 'join', '--role', ROLE) == sessions_pi_session.JOIN_NOT_LISTED_EXIT
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [sessions_outside.UNKNOWN_ROLE.format(name=NAME), f'project: {pi_board.name}']
    assert kept(pi_board) == [] and named(pi_board) is None and notices(pi_board) == []
    assert not (pi_board / '.claude' / 'worktrees' / 'pi-mapper').exists() and not has_branch(pi_board)


def test_plain_join_unlisted_exit_2_when_the_add_would_be_refused(pi_board, tmp_path, capsys):
    """Final review M1 (T2-m2, T2-m4): exit 4 only when an add could pass on the read; a run-shaped role, a full
    list, or a row holding another name: that refusal, exit 2, no project line."""
    assert pi(tmp_path, 'join', '--role', 'j12-3') == 2
    assert capsys.readouterr().out.strip() == external.PI_RUN_SHAPED.format(name='pi:j12-3')
    fill_names(pi_board, external.NAMES_MAX - 1)
    assert pi(tmp_path, 'join', '--role', NEW_ROLE) == 2
    assert capsys.readouterr().out.strip() == external.NAMES_FULL.format(most=external.NAMES_MAX)
    with sessions._writing(pi_board) as conn:
        store.remove_external(conn, 'pi:n0')
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', NEW_ROLE) == 2
    assert capsys.readouterr().out.strip() == sessions_pi_session.harness().texts.other_name.format(held=NAME,
                                                                                                    name=NEW_NAME)
    assert NEW_NAME not in kept(pi_board) and named(pi_board) == NAME and notices(pi_board) == []
    assert not scout_tree(pi_board).exists() and not has_scout_branch(pi_board)


def test_other_refusals_keep_exit_2(pi_board, tmp_path, capsys):
    """Exit 4 is for not listed only: a bad role, or no extension seen, refuses as before."""
    assert pi(tmp_path, 'join', '--role', 'Bad_Role') == 2
    pi_env(CHAT_B, extension_seen=False)
    assert pi(tmp_path, 'join', '--role', ROLE, chat=CHAT_B) == 2
    assert 'project:' not in capsys.readouterr().out

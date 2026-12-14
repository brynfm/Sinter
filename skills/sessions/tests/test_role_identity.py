"""Caller identity (j508 task 2, spec D2, D9 T8-T10): the walk, the harness markers, the /clear bridge, the owner's
console proof, the project's db path. Walks are fixture Proc lists and the console a fake: conftest
`role_identity_scrubbed` makes the real ones raise. git only in tmp repos."""
import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

import role_identity as identity
import sessions_role_store as roles
import sessions_store as store
import sessions_strays as strays
from helpers import SID_A, SID_B, SID_C

STAMP = '2026-12-14T10:00:00Z'
CLAUDE_PID = 4242
CLAUDE_START = 134_000_000_000_000_000  # a FILETIME-sized start (Windows procStart)
ACTION = 'take the coordinator role'
CODE = re.escape(identity.OWNER_PROMPT).replace(re.escape('{code}'), '([A-Za-z]{4})').replace(
    re.escape('{action}'), re.escape(ACTION))


def proc(pid, parent, name, created, command=''):
    return identity.Proc(pid=pid, parent=parent, name=name, created=created, command=command)


def chain(*names, top=None):
    """A walk nearest first: pids 10, 11, ... each the next one's child, created earlier the higher it sits. `top`:
    a Proc ending the walk (the Claude Code process of a bridge test)."""
    walk = [proc(10 + index, 11 + index, name, CLAUDE_START + 1000 - index) for index, name in enumerate(names)]
    if top is not None:
        walk[-1] = proc(walk[-1].pid, top.pid, walk[-1].name, walk[-1].created)
        walk.append(top)
    return walk


@pytest.fixture
def conn(tmp_path):
    connection = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(connection)
    store.create(connection)
    yield connection
    store.rollback(connection)
    connection.close()


def session(conn, row, sid):
    conn.execute('INSERT INTO sessions (id, conversation_id, name, has_file) VALUES (?, ?, ?, 1)', (row, sid, sid[:4]))


def join(conn, row, pid=CLAUDE_PID, start=CLAUDE_START, left=None, role='coordinator'):
    roles.add_member(conn, roles.Member(role, str(row), row, 'claude', pid, str(start), str(row), STAMP, 'join', None))
    if left is not None:
        roles.set_left(conn, role, str(row), left)


def claude_record(tmp_path, pid=CLAUDE_PID, start=CLAUDE_START, sid=SID_B):
    folder = tmp_path / '.claude' / 'sessions'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{pid}.json').write_text(json.dumps({'pid': pid, 'sessionId': sid, 'procStart': str(start)}),
                                        encoding='utf-8')


def env_of(tmp_path, **values):
    """The env a command sees: the record root (privacy_roots' temp CLAUDE_CONFIG_DIR) plus `values`."""
    return {'CLAUDE_CONFIG_DIR': str(tmp_path / '.claude'), **values}


# -- nearest harness (T9) --------------------------------------------------------------------------------------------

def test_codex_between_claude_env_and_caller_is_codex_worker(conn, tmp_path):
    session(conn, 7, SID_A)
    walk = chain('python.exe', 'codex.exe', 'claude.exe')
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A), tmp_path, walk, conn)
    assert found == identity.Caller(harness='codex', how='worker', session_rows=(), walk_readable=True)


def test_codex_alone_is_anonymous_codex(conn, tmp_path):
    found = identity.resolve(env_of(tmp_path), tmp_path, chain('git.exe', 'codex.exe'), conn)
    assert (found.harness, found.how, found.session_rows) == ('codex', 'anonymous', ())


def test_agy_anywhere_above_wins(conn, tmp_path):
    session(conn, 7, SID_A)
    walk = chain('python.exe', 'claude.exe', 'bash.exe', 'agy.exe')
    assert identity.nearest_harness(walk) == 'antigravity'
    assert identity.nearest_harness(chain('python.exe', 'codex.exe', 'agy.exe')) == 'antigravity'
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A), tmp_path, walk, conn)
    assert (found.harness, found.session_rows) == ('antigravity', ())


def test_nearest_marker_wins_without_agy():
    assert identity.nearest_harness(chain('python.exe', 'claude.exe', 'codex.exe')) == 'claude'
    assert identity.nearest_harness(chain('python.exe', 'pi.exe', 'claude.exe')) == 'pi'
    assert identity.nearest_harness(chain('python.exe', 'bash.exe')) is None


MARKER_ROWS = (  # (exe name, command); a command only on node rows: the walk reads it for node only
    ('pi.exe', ''), ('pi', ''),
    ('node.exe', r'"C:\Program Files\nodejs\node.exe" C:\Users\u\AppData\Roaming\npm\node_modules'
                 r'\@mariozechner\pi-coding-agent\dist\cli.js'),
    ('node', '/usr/bin/node /usr/lib/node_modules/@mariozechner/pi-coding-agent/dist/cli.js --resume'),
    ('node.exe', 'node.exe eslint pi-coding-agent/dist/cli.js'),
    ('codex.exe', ''), ('codex', ''), ('/opt/homebrew/bin/codex', ''),
    ('node.exe', r'"C:\nodejs\node.exe" C:\Users\u\AppData\Roaming\npm\node_modules\@openai\codex\bin\codex.js'),
    ('node', 'node /usr/lib/node_modules/@openai/codex/bin/codex.js exec'),
    ('agy.exe', ''), ('agy', ''), ('Antigravity.exe', ''),
    ('claude.exe', ''), ('python.exe', ''), ('bash.exe', ''), ('git.exe', ''), ('node.exe', 'node server.js'),
    ('Code.exe', ''), ('ChatGPT.exe', ''), ('node_repl.exe', ''),
)


def test_markers_match_sessions_strays_on_same_rows():
    seen = set()
    for name, command in MARKER_ROWS:
        found = identity.marker(proc(20, 21, name, 5, command))
        row = strays.Process(pid=20, parent=21, name=name, age=1.0, handles=None, command=command)
        child = strays.Process(pid=19, parent=20, name='python.exe', age=1.0, handles=None, command='')
        assert (found == 'pi') == strays.is_pi(name, command), (name, command)
        assert (found == 'codex') == strays.is_codex(row), (name, command)
        assert (found == 'antigravity') == (strays.agy_above(19, [child, row]) is not None), (name, command)
        seen.add(found)
    assert {'pi', 'codex', 'antigravity', 'claude', None} <= seen


def test_codex_helper_exes_mark_codex():
    # this machine, 2026-12-14 (task 2 report): the Codex app runs codex-code-mode-host.exe and the sandbox service
    for name in ('codex-code-mode-host.exe', 'codex-windows-sandbox-service.exe', 'Codex.EXE'):
        assert identity.marker(proc(20, 21, name, 5)) == 'codex', name


# -- the walk --------------------------------------------------------------------------------------------------------

def test_parent_created_after_child_ends_walk():
    table = {10: proc(10, 11, 'python.exe', 500), 11: proc(11, 12, 'bash.exe', 400),
             12: proc(12, 13, 'claude.exe', 600), 13: proc(13, 0, 'explorer.exe', 100)}
    assert [hop.pid for hop in identity.walk_from(10, table.get)] == [10, 11]  # 12 is a reused pid


def test_walk_stops_at_chain_hops_max():
    table = {pid: proc(pid, pid + 1, 'bash.exe', 10_000 - pid) for pid in range(10, 200)}
    walk = identity.walk_from(10, table.get)
    assert len(walk) == identity.CHAIN_HOPS_MAX and walk[0].pid == 10
    loop = {10: proc(10, 11, 'bash.exe', 5), 11: proc(11, 10, 'bash.exe', 5)}
    assert [hop.pid for hop in identity.walk_from(10, loop.get)] == [10, 11]
    assert identity.walk_from(10, {}.get) == []


# -- Claude identity: env and the /clear bridge (T10) ----------------------------------------------------------------

def test_env_identity_from_conversation_and_former_ids(conn, tmp_path):
    session(conn, 7, SID_A)
    session(conn, 8, SID_B)
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, 8, 0)', (SID_C,))
    walk = chain('python.exe', 'claude.exe')
    for sid, row in ((SID_A, 7), (SID_C, 8)):
        found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=sid), tmp_path, walk, conn)
        assert found == identity.Caller(harness='claude', how='env', session_rows=(row,), walk_readable=True)


def test_walk_unreadable_keeps_env_identity(conn, tmp_path):
    session(conn, 7, SID_A)
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A), tmp_path, None, conn)
    assert found == identity.Caller(harness='claude', how='env', session_rows=(7,), walk_readable=False)


def _bridge_case(conn, tmp_path):
    session(conn, 7, SID_A)
    join(conn, 7)
    claude_record(tmp_path)
    return env_of(tmp_path, CLAUDE_PID=str(CLAUDE_PID), CLAUDE_CODE_SESSION_ID=SID_B)  # SID_B: /clear's new id


def test_clear_bridge_accepts_member_pid_in_walk(conn, tmp_path):
    env = _bridge_case(conn, tmp_path)
    walk = chain('python.exe', 'bash.exe', top=proc(CLAUDE_PID, 1, 'claude.exe', CLAUDE_START))
    found = identity.resolve(env, tmp_path, walk, conn)
    assert found == identity.Caller(harness='claude', how='bridge', session_rows=(7,), walk_readable=True)


@pytest.mark.parametrize('case', ['pid not in walk', 'walk start differs', 'member left', 'record start differs',
                                  'no record'])
def test_clear_bridge_refused_when_pid_not_in_walk(conn, tmp_path, case):
    env = _bridge_case(conn, tmp_path)
    top = proc(CLAUDE_PID, 1, 'claude.exe', CLAUDE_START)
    if case == 'pid not in walk':
        top = proc(5555, 1, 'claude.exe', CLAUDE_START)
    elif case == 'walk start differs':  # the pid now names another process
        top = proc(CLAUDE_PID, 1, 'claude.exe', CLAUDE_START + 50_000_000)
    elif case == 'member left':
        roles.set_left(conn, 'coordinator', '7', STAMP)
    elif case == 'record start differs':
        claude_record(tmp_path, start=CLAUDE_START + 50_000_000)
    else:
        (tmp_path / '.claude' / 'sessions' / f'{CLAUDE_PID}.json').unlink()
    found = identity.resolve(env, tmp_path, chain('python.exe', 'bash.exe', top=top), conn)
    assert (found.how, found.session_rows) == ('anonymous', ())


def test_clear_bridge_refused_when_walk_unreadable(conn, tmp_path):
    found = identity.resolve(_bridge_case(conn, tmp_path), tmp_path, None, conn)
    assert found == identity.Caller(harness=None, how='anonymous', session_rows=(), walk_readable=False)


def test_no_db_no_rows(tmp_path):
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A), tmp_path, chain('python.exe'), None)
    assert (found.how, found.session_rows) == ('anonymous', ())


# -- owner at the console --------------------------------------------------------------------------------------------

class FakeConsole:
    """Answers with `answer(code)`, the code read back from the prompt it was shown."""

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def ask(self, prompt, seconds):
        self.asked.append((prompt, seconds))
        found = re.fullmatch(CODE, prompt)
        assert found is not None, prompt
        return self.answer(found.group(1))


def _other(code):
    return chr((ord(code[0].upper()) - ord('A') + 1) % 26 + ord('A')) + code[1:]


CLEAN_WALK = ('python.exe', 'pwsh.exe', 'WindowsTerminal.exe', 'explorer.exe')


def test_owner_at_console_true_with_clean_walk_and_typed_code():
    console = FakeConsole(lambda code: f' {code}\n')
    assert identity.owner_at_console({'PATH': '/usr/bin'}, chain(*CLEAN_WALK), console, ACTION) is True
    assert len(console.asked) == 1 and console.asked[0][1] == identity.ROLE_CONFIRM_SECONDS


@pytest.mark.parametrize('case, asks', [
    ('harness in walk', False), ('walk unreadable', False), ('session id empty', False), ('pi session id', False),
    ('pi mark', False), ('pi coding agent', False), ('ai agent pi', False), ('antigravity key', False),
    ('console none', False), ('wrong code', True), ('timeout', True)])
def test_owner_at_console_false(case, asks):
    env, walk, answer = {'PATH': '/usr/bin'}, chain(*CLEAN_WALK), (lambda code: code)
    if case == 'harness in walk':
        walk = chain('python.exe', 'bash.exe', 'claude.exe', 'explorer.exe')
    elif case == 'walk unreadable':
        walk = None
    elif case == 'session id empty':
        env['CLAUDE_CODE_SESSION_ID'] = ''
    elif case == 'pi session id':
        env['PI_SESSION_ID'] = ''
    elif case == 'pi mark':
        env['SINTER_PI_MARK'] = 'ab12'
    elif case == 'pi coding agent':
        env['PI_CODING_AGENT'] = '1'
    elif case == 'ai agent pi':
        env['AI_AGENT'] = 'pi'
    elif case == 'antigravity key':
        env['ANTIGRAVITY_EDITOR_APP_ROOT'] = 'x'
    elif case == 'wrong code':
        answer = _other
    elif case == 'timeout':
        answer = (lambda code: None)
    console = FakeConsole(answer)
    assert identity.owner_at_console(env, walk, None if case == 'console none' else console, ACTION) is False
    assert bool(console.asked) is asks


def test_owner_prompt_names_no_bypass():
    for word in ('--no-verify', 'SINTER_ROLE_FENCE', 'terminal'):
        assert word not in identity.OWNER_PROMPT


# -- the project's db ------------------------------------------------------------------------------------------------

def _git(*args, cwd):
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=cwd, check=True,
                   capture_output=True, timeout=60)


def test_project_db_from_worktree_points_at_main_tree(tmp_path, privacy_git):
    main = tmp_path / 'main'
    main.mkdir()
    _git('init', '-q', '-b', 'main', cwd=main)
    _git('commit', '-q', '--allow-empty', '-m', 'first', cwd=main)
    _git('worktree', 'add', '-q', str(tmp_path / 'tree'), '-b', 'side', cwd=main)
    (tmp_path / 'tree' / 'deep').mkdir()
    expected = (main / '.claude' / 'session-roles' / 'sessions.db').resolve()
    for where in (main, tmp_path / 'tree', tmp_path / 'tree' / 'deep'):
        assert identity.project_db(where) == expected, where
    (tmp_path / 'plain').mkdir()
    assert identity.project_db(tmp_path / 'plain') is None


def test_project_db_none_when_git_times_out(tmp_path, monkeypatch):
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs.get('timeout'))
    monkeypatch.setattr(identity.subprocess, 'run', slow)
    assert identity.project_db(tmp_path, timeout_s=0.1) is None


# -- budget (T8) -----------------------------------------------------------------------------------------------------

def test_identity_step_under_one_second_on_fixtures(conn, tmp_path):
    env = _bridge_case(conn, tmp_path)
    pids = range(10, 9 + identity.CHAIN_HOPS_MAX)  # 63 rows, then Claude Code: a 64-row walk
    table = {pid: proc(pid, pid + 1, 'bash.exe', CLAUDE_START + 10_000 - pid) for pid in pids}
    table[pids[-1]] = proc(pids[-1], CLAUDE_PID, 'bash.exe', CLAUDE_START + 1)
    table[CLAUDE_PID] = proc(CLAUDE_PID, 1, 'claude.exe', CLAUDE_START)
    began = time.perf_counter()
    walk = identity.walk_from(10, table.get)
    found = identity.resolve(env, tmp_path, walk, conn)
    assert time.perf_counter() - began < 1.0
    assert len(walk) == identity.CHAIN_HOPS_MAX and (found.how, found.session_rows) == ('bridge', (7,))


def test_scrub_fixture_confines_the_real_readers(tmp_path):
    with pytest.raises(AssertionError, match='read_walk'):
        identity.read_walk()
    with pytest.raises(AssertionError, match='open_console'):
        identity.open_console()
    assert not [key for key in os.environ if key.upper().startswith(('CLAUDE_CODE_', 'ANTIGRAVITY_'))
                or key.upper() in ('CLAUDE_PID', 'PI_SESSION_ID', 'SINTER_ROLE_FENCE')]
    assert os.environ['CLAUDE_CONFIG_DIR'] == str(tmp_path / '.claude')  # kept: the real ~/.claude stays unread
    assert identity.config_root({}) == Path.home() / '.claude'
    assert identity.config_root({'CLAUDE_CONFIG_DIR': str(tmp_path)}) == tmp_path

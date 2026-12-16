"""Caller identity (j508 task 2, spec D2, D9 T8-T10): the walk, the harness markers, the /clear bridge, the owner's
console proof, the project's db path. Walks are fixture Proc lists and the console a fake: conftest
`role_identity_scrubbed` makes the real ones raise. git only in tmp repos."""
import json
import os
import re
import subprocess
import sys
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


def test_a_command_naming_the_codex_package_is_no_codex():
    """Only node's script argument counts: a shell, npm or linter naming the package is no Codex."""
    for name, command in (('bash', 'bash -c "npm install -g @openai/codex"'),
                          ('node.exe', 'node.exe eslint node_modules/@openai/codex/bin/codex.js'),
                          ('node', 'node /usr/lib/node_modules/npm/bin/npm-cli.js install -g @openai/codex')):
        row = strays.Process(pid=20, parent=21, name=name, age=1.0, handles=None, command=command)
        assert identity.marker(proc(20, 21, name, 5, command)) is None, command
        assert not strays.is_codex(row), command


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


REAL_READ_WALK = identity.read_walk  # taken before conftest swaps it; called only with _walk_here faked


def test_read_walk_unreadable_is_none(monkeypatch):
    def denied(start):
        raise identity.WalkUnreadable('denied')
    monkeypatch.setattr(identity, '_walk_here', denied)
    assert REAL_READ_WALK(10) is None
    monkeypatch.setattr(identity, '_walk_here', lambda start: [proc(start, 1, 'python.exe', 5)])
    assert [row.pid for row in REAL_READ_WALK(10)] == [10]


CODEX_UNDER_CLAUDE = {10: (11, 'python.exe'), 11: (12, 'codex.exe'), 12: (13, 'bash.exe'), 13: (0, 'claude.exe')}


def _windows(monkeypatch, table, unopenable=()):
    """A Toolhelp snapshot `table` (pid -> (parent, exe)); pids in `unopenable` refuse OpenProcess."""
    monkeypatch.setattr(identity, '_windows_table', lambda: dict(table))
    monkeypatch.setattr(identity, '_windows_process',
                        lambda pid, need_command: None if pid in unopenable else (1000 - pid, ''))


def test_windows_listed_parent_unopenable_makes_walk_unreadable(monkeypatch):
    # T2-I1: codex.exe in the snapshot, OpenProcess denied (another account, a service): never dropped from the walk
    _windows(monkeypatch, CODEX_UNDER_CLAUDE, unopenable={11})
    with pytest.raises(identity.WalkUnreadable):
        identity.walk_from(10, identity._windows_hop())


def test_windows_parent_gone_from_snapshot_ends_walk(monkeypatch):
    _windows(monkeypatch, {10: (11, 'python.exe'), 12: (0, 'claude.exe')})  # 11 exited: a detached start
    assert [row.name for row in identity.walk_from(10, identity._windows_hop())] == ['python.exe']
    _windows(monkeypatch, CODEX_UNDER_CLAUDE)
    assert identity.nearest_harness(identity.walk_from(10, identity._windows_hop())) == 'codex'


def _proc_files(root, rows, ns_pids=(10,)):
    """Fake /proc under `root`: rows pid -> (ppid, comm, starttime); self/status NSpid = `ns_pids` (one per level)."""
    for pid, (ppid, comm, start) in rows.items():
        (root / str(pid)).mkdir(parents=True)
        fields = ['S', str(ppid), *['0'] * 17, str(start)]  # stat fields 3..22: state, ppid, ..., starttime
        (root / str(pid) / 'stat').write_text(f'{pid} ({comm}) ' + ' '.join(fields), encoding='utf-8')
    (root / 'self').mkdir(exist_ok=True)
    (root / 'self' / 'status').write_text('Name:\tpython3\nNSpid:\t' + '\t'.join(map(str, ns_pids)) + '\n',
                                          encoding='utf-8')


def test_linux_parent_unreadable_makes_walk_unreadable(tmp_path, monkeypatch):
    # T2-I1: an orphan is re-parented, so a parent whose /proc files fail to read is unreadable, never "gone"
    _proc_files(tmp_path, {10: (11, 'python3', 500)})
    monkeypatch.setattr(identity, 'PROC_ROOT', tmp_path)
    with pytest.raises(identity.WalkUnreadable):
        identity._linux_walk(10)


def test_linux_walk_ending_at_nested_namespace_root_is_unreadable(tmp_path, monkeypatch):
    # T2-M1 (as j260 chain_state): in a sandbox's pid namespace the walk ends at its pid 1, the real parent unseen
    rows = {10: (11, 'python3', 500), 11: (1, 'bash', 400), 1: (0, 'bwrap', 300)}
    _proc_files(tmp_path, rows, ns_pids=(4242, 10))
    monkeypatch.setattr(identity, 'PROC_ROOT', tmp_path)
    with pytest.raises(identity.WalkUnreadable):
        identity._linux_walk(10)
    (tmp_path / 'self' / 'status').write_text('NSpid:\t10\n', encoding='utf-8')  # the root namespace: init ends it
    assert [row.pid for row in identity._linux_walk(10)] == [10, 11, 1]


def _ps_line(pid, parent, comm, epoch=1_797_242_400):
    return f'{pid:>6} {parent:>6} {time.strftime(identity.LSTART_FORMAT, time.gmtime(epoch))} {comm}'


def _ps(monkeypatch, lines, step=0.0, now=None):
    """Fake /bin/ps: `ps -A` prints `lines`, `ps -o args=` a plain node command; each call moves `now` by `step`."""
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs['timeout']))
        if now is not None:
            now[0] += step
        text = '\n'.join(lines) if '-A' in command else 'node /srv/app/server.js\n'
        return subprocess.CompletedProcess(command, 0, text, '')
    monkeypatch.setattr(identity.subprocess, 'run', run)
    return calls


def test_macos_parent_missing_from_ps_makes_walk_unreadable(monkeypatch):
    # T2-I1: one `ps -A` table lists every process: a parent missing from it (or its row unparsed) is unreadable
    _ps(monkeypatch, [_ps_line(10, 11, '/usr/bin/python3')])
    with pytest.raises(identity.WalkUnreadable):
        identity._ps_walk(10)


def test_macos_walk_shares_one_deadline(monkeypatch):
    # T2-M2: ps -A then one args read per node row: one deadline for all, never PS_SECONDS each
    lines = [_ps_line(10, 11, '/usr/bin/python3'), _ps_line(11, 12, 'node'), _ps_line(12, 13, 'node'),
             _ps_line(13, 1, 'node'), _ps_line(1, 0, '/sbin/launchd')]
    now = [0.0]
    calls = _ps(monkeypatch, lines, step=0.3, now=now)
    with pytest.raises(identity.WalkUnreadable):
        identity._ps_walk(10, clock=lambda: now[0])
    assert [round(seconds, 6) for _, seconds in calls] == [0.8, 0.5, 0.2]  # each call gets what is left
    _ps(monkeypatch, lines)  # a quick ps: the whole walk fits
    assert [row.pid for row in identity._ps_walk(10)] == [10, 11, 12, 13, 1]


# -- Claude identity: env and the /clear bridge (T10) ----------------------------------------------------------------

def test_env_identity_from_conversation_and_former_ids(conn, tmp_path):
    session(conn, 7, SID_A)
    session(conn, 8, SID_B)
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, 8, 0)', (SID_C,))
    walk = chain('python.exe', 'claude.exe')
    for sid, row in ((SID_A, 7), (SID_C, 8)):
        found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=sid), tmp_path, walk, conn)
        assert found == identity.Caller(harness='claude', how='env', session_rows=(row,), walk_readable=True)


@pytest.mark.parametrize('walk', [chain('python.exe', 'git.exe'), None], ids=['no harness in walk', 'unreadable'])
def test_env_identity_needs_claude_nearest_in_readable_walk(conn, tmp_path, walk):
    # T2-I3: a detached retry (parent gone) or an unreadable walk carries the holder's env: anonymous, never 'env'
    session(conn, 7, SID_A)
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A), tmp_path, walk, conn)
    assert found == identity.Caller(harness=None, how='anonymous', session_rows=(), walk_readable=walk is not None)


def test_clear_bridge_refused_without_claude_marker_in_walk(conn, tmp_path):
    # T2-I3: the member's pid in the walk but no Claude Code marker there: no bridge
    walk = chain('python.exe', 'bash.exe', top=proc(CLAUDE_PID, 1, 'node.exe', CLAUDE_START))
    found = identity.resolve(_bridge_case(conn, tmp_path), tmp_path, walk, conn)
    assert (found.how, found.session_rows) == ('anonymous', ())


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


class RawTtyFile:
    def __init__(self):
        self.written = []

    def write(self, text):
        self.written.append(text)

    def flush(self):
        pass

    def readline(self):
        raise AssertionError('readline waits for a newline: a raw tty never sends one, the hook hangs')


class RawTty(identity._TtyConsole):
    """/dev/tty a TUI left raw (no line discipline): keys arrive as typed, Enter is '\\r'."""

    def __init__(self, chunks):
        super().__init__(RawTtyFile())
        self.chunks = list(chunks)

    def _flush_input(self):
        pass

    def _wait(self, seconds):
        if self.chunks:
            return True
        time.sleep(min(seconds, 0.01))
        return False

    def _read(self):
        return self.chunks.pop(0)


@pytest.mark.parametrize('chunks, expected', [(['A', 'B'], None), (['A', 'b', 'C', 'D', '\r'], 'AbCD'),
                                              (['ABCD\n'], 'ABCD'), (['AB', 'X', '\x7f', 'CD\r', 'EF'], 'ABCD'),
                                              (['AB', '\x03', 'CD\r'], None)])
def test_tty_console_reads_under_the_deadline(chunks, expected):
    # T2-M5: keys read as they come under the deadline; no Enter in time -> None, never a wait past it
    began = time.monotonic()
    assert RawTty(chunks).ask('Type ABCD to go:', 0.3) == expected
    assert time.monotonic() - began < 2


def _conftest(request):
    here = Path(__file__).with_name('conftest.py').resolve()
    return next(plugin for plugin in request.config.pluginmanager.get_plugins()
                if getattr(plugin, '__file__', None) and Path(plugin.__file__).resolve() == here)


def test_confinement_reaches_every_sessions_test(request):
    # T2-I2: grant/queue/day/land tests reach role checks: the real walk and console raise there too; the env scrub
    # stays on test_role_*.py
    with pytest.MonkeyPatch.context() as inner:
        inner.setattr(identity, 'read_walk', lambda pid=None: 'the real walk')
        inner.setattr(identity, 'open_console', lambda: 'the real console')
        inner.setenv('CLAUDE_CODE_SESSION_ID', SID_A)
        _conftest(request).confine_role_identity(inner, Path('test_day.py'))
        with pytest.raises(AssertionError, match='read_walk'):
            identity.read_walk()
        with pytest.raises(AssertionError, match='open_console'):
            identity.open_console()
        assert os.environ['CLAUDE_CODE_SESSION_ID'] == SID_A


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
    assert identity.project_main(expected) == main.resolve()  # its inverse: the fences' main tree
    (tmp_path / 'plain').mkdir()
    assert identity.project_db(tmp_path / 'plain') is None


def test_project_db_from_worktree_of_a_non_ascii_main_tree(tmp_path, privacy_git):
    """F-I1: git prints the common dir of a linked worktree absolute, in UTF-8 (`Jørg` profile folder); read in the
    locale's code page it named a folder that does not exist and every fence allowed."""
    main = tmp_path / 'J\u00f8rg' / 'main'
    main.mkdir(parents=True)
    _git('init', '-q', '-b', 'main', cwd=main)
    _git('commit', '-q', '--allow-empty', '-m', 'first', cwd=main)
    _git('worktree', 'add', '-q', str(tmp_path / 'tree'), '-b', 'side', cwd=main)
    assert identity.project_db(tmp_path / 'tree') == (main / identity.PROJECT_DB).resolve()


def test_project_db_raises_when_git_output_is_not_utf8(tmp_path, monkeypatch):
    """F-I1: output that is not UTF-8 is no path: ProjectUnknown (a fence refuses), never a guessed folder. The fake
    decodes as subprocess would: the asked encoding, else the locale's."""
    import locale

    def run(command, **kwargs):
        codec = kwargs.get('encoding') or locale.getpreferredencoding(False)
        out = b'C:/J\xf8rg/main/.git\n'  # Latin-1: never valid UTF-8
        return subprocess.CompletedProcess(command, 0, out.decode(codec) if kwargs.get('text') or
                                           kwargs.get('encoding') else out, '')
    monkeypatch.setattr(identity.subprocess, 'run', run)
    with pytest.raises(identity.ProjectUnknown):
        identity.project_db(tmp_path)


@pytest.mark.skipif(sys.platform != 'win32', reason='UNC paths: Windows')
def test_db_uri_gives_a_unc_path_an_empty_authority():
    """F-M1: SQLite refuses `file://server/...` ('invalid uri authority'); `file:////server/share/...` opens a UNC path
    (a share, or a mapped drive resolve() names by its share). A local path keeps `file:///`, space and '#' escaped."""
    assert identity.db_uri(Path('//server/share/work/x.db')) == 'file:////server/share/work/x.db?mode=ro'
    assert identity.db_uri(Path('C:/work/a b#c.db')) == 'file:///C:/work/a%20b%23c.db?mode=ro'


@pytest.mark.parametrize('case', ['times out', 'missing', 'refuses the repo', 'says nothing'])
def test_project_db_raises_when_git_cannot_tell(tmp_path, monkeypatch, case):
    # T2-M4: a failed git is no "not a repo": the fence must refuse on it, never read it as "no db, allow"
    def run(command, **kwargs):
        if case == 'times out':
            raise subprocess.TimeoutExpired(command, kwargs.get('timeout'))
        if case == 'missing':
            raise FileNotFoundError('git')
        if case == 'refuses the repo':
            return subprocess.CompletedProcess(command, 128, '', "fatal: detected dubious ownership in repository\n")
        return subprocess.CompletedProcess(command, 0, '\n', '')
    monkeypatch.setattr(identity.subprocess, 'run', run)
    with pytest.raises(identity.ProjectUnknown):
        identity.project_db(tmp_path, timeout_s=0.1)


def test_project_db_none_only_when_git_says_not_a_repo(tmp_path, monkeypatch):
    seen = []

    def run(command, **kwargs):
        seen.append(kwargs.get('env') or {})
        return subprocess.CompletedProcess(command, 128, '', 'fatal: not a git repository (or any of the parent '
                                                             'directories): .git\n')
    monkeypatch.setattr(identity.subprocess, 'run', run)
    assert identity.project_db(tmp_path) is None
    assert seen[0].get('LC_ALL') == 'C'  # git's own words, never a translation the check misses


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

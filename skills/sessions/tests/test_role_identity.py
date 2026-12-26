"""Caller identity (j508 task 2, spec D2, D9 T8-T10): the walk, the harness markers, the /clear bridge, the owner's
console proof, the project's db path. Walks are fixture Proc lists and the console a fake: conftest
`role_identity_scrubbed` makes the real ones raise. git only in tmp repos."""
import json
import os
import re
import shlex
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


WINDOWS = sys.platform == 'win32'


def proc(pid, parent, name, created, command='', arguments=None):
    """A walk row. A node row's argv, unless given, as its platform's reader gives it (j670 Part B): POSIX `node` ->
    the shell's split of `command` (/proc cmdline); `node.exe` -> CommandLineToArgvW on win32, else none (unproven)."""
    if arguments is None and command and name == 'node':
        arguments = tuple(shlex.split(command))
    elif arguments is None and command and name == 'node.exe' and WINDOWS:
        arguments = identity._windows_arguments(command)
    return identity.Proc(pid=pid, parent=parent, name=name, created=created, command=command, arguments=arguments)


def here(rows):
    """(name, command) rows this platform can read: a `node.exe` command line only on win32 (CommandLineToArgvW)."""
    return [row for row in rows if WINDOWS or row[0] != 'node.exe']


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
    ('node.exe', r'"C:\nodejs\node.exe" C:\Users\u\AppData\Roaming\npm\node_modules\@anthropic-ai\claude-code\cli.js'),
    ('node', 'node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js'),  # j568: never pi, codex or agy
    ('agy.exe', ''), ('agy', ''), ('Antigravity.exe', ''),
    ('claude.exe', ''), ('python.exe', ''), ('bash.exe', ''), ('git.exe', ''), ('node.exe', 'node server.js'),
    ('Code.exe', ''), ('ChatGPT.exe', ''), ('node_repl.exe', ''),
)


def test_markers_match_sessions_strays_on_same_rows():
    seen = set()
    for name, command in here(MARKER_ROWS):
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
    for name, command in here((('bash', 'bash -c "npm install -g @openai/codex"'),
                               ('node.exe', 'node.exe eslint node_modules/@openai/codex/bin/codex.js'),
                               ('node', 'node /usr/lib/node_modules/npm/bin/npm-cli.js install -g @openai/codex'))):
        row = strays.Process(pid=20, parent=21, name=name, age=1.0, handles=None, command=command)
        assert identity.marker(proc(20, 21, name, 5, command)) is None, command
        assert not strays.is_codex(row), command


def test_codex_helper_exes_mark_codex():
    # this machine, 2026-12-14 (task 2 report): the Codex app runs codex-code-mode-host.exe and the sandbox service
    for name in ('codex-code-mode-host.exe', 'codex-windows-sandbox-service.exe', 'Codex.EXE'):
        assert identity.marker(proc(20, 21, name, 5)) == 'codex', name


NODE_CLAUDE_WIN = (r'"C:\Program Files\nodejs\node.exe" C:\Users\u\AppData\Roaming\npm\node_modules'
                   r'\@anthropic-ai\claude-code\cli.js --resume')
NODE_CLAUDE_LINUX = 'node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js'


def test_node_running_claude_code_cli_marks_claude():
    """j568 (j508 F-M8): an npm install runs Claude Code as node + the package's cli.js: node's script argument only."""
    assert identity.marker(proc(20, 21, 'node', 5, NODE_CLAUDE_LINUX)) == 'claude'
    for command in ('node --max-old-space-size=8192 /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js',
                    'node -- /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js',
                    # j665: a value option's value is skipped, the script after it read
                    'node --report-dir /tmp/r --disable-warning X /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js'):
        assert identity.marker(proc(20, 21, 'node', 5, command)) == 'claude', command


def test_node_claude_and_pi_nearest_wins_both_ways(conn, tmp_path):
    """j568 review M2, j682: node-Claude below Pi is Pi's worker (as claude.exe below Pi); Pi below it -> worker."""
    session(conn, 7, SID_A)
    env = env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A)
    below_pi = [*chain('python.exe'), proc(11, 12, 'node', CLAUDE_START + 999, NODE_CLAUDE_LINUX),
                proc(12, 13, 'pi.exe', CLAUDE_START)]
    found = identity.resolve(env, tmp_path, below_pi, conn)
    assert (found.harness, found.how, found.session_rows) == ('claude', 'worker', ())
    pi_below = [*chain('python.exe', 'pi.exe'), proc(12, 13, 'node', CLAUDE_START, NODE_CLAUDE_LINUX)]
    found = identity.resolve(env, tmp_path, pi_below, conn)
    assert (found.harness, found.how, found.session_rows) == ('pi', 'worker', ())


def test_claude_under_another_harness_is_a_worker(conn, tmp_path):
    """j682: a Codex chat's `claude -p` (its record and env id honest, its session a member) proves no role: neither by
    env id nor by the /clear bridge, nor as a legacy holder. The same Claude alone, or under Claude, still does."""
    top = proc(CLAUDE_PID, 900, 'claude.exe', CLAUDE_START)
    above = {'codex': proc(900, 1, 'codex.exe', CLAUDE_START - 9), 'pi': proc(900, 1, 'pi.exe', CLAUDE_START - 9),
             'unproven': proc(900, 1, 'node.exe', CLAUDE_START - 9), 'claude': proc(900, 1, 'claude.exe', CLAUDE_START - 9)}
    session(conn, 7, SID_A)
    join(conn, 7)
    claude_record(tmp_path)  # holds SID_B: SID_A's member process after a /clear
    bridge = env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_B, CLAUDE_PID=str(CLAUDE_PID))
    alone = chain('python.exe', top=top)
    worker = identity.Caller('claude', 'worker', (), True)

    def answers(env, walk):
        return identity.resolve(env, tmp_path, walk, conn), identity.runs_as(env, walk, CLAUDE_PID, CLAUDE_START)
    refused = [(bridge, [*alone, above[name]]) for name in ('codex', 'pi', 'unproven')]
    refused += [({**bridge, 'CODEX_THREAD_ID': value}, alone) for value in ('thread-1', '')]
    for env, walk in refused:
        assert answers(env, walk) == (worker, False), (env, walk)
    for walk in (alone, [*alone, above['claude']]):
        assert answers(bridge, walk) == (identity.Caller('claude', 'bridge', (7,), True), True)
    claude_record(tmp_path, sid=SID_A)
    env = {**bridge, 'CLAUDE_CODE_SESSION_ID': SID_A}
    assert answers(env, [*alone, above['codex']]) == (worker, False)
    assert answers(env, alone) == (identity.Caller('claude', 'env', (7,), True), True)


def test_a_command_naming_the_claude_code_package_is_no_claude():
    """A linter, npm or another script of the package naming it is no Claude: never a looser caller marker. A script
    read and of no harness -> None (skipped); no script proven -> UNPROVEN (j670: the walk proves nothing)."""
    for name, command in here((('node.exe', 'node.exe eslint node_modules/@anthropic-ai/claude-code/cli.js'),
                               ('node', 'node /usr/lib/node_modules/npm/bin/npm-cli.js install -g @anthropic-ai/claude-code'),
                               ('node', 'node /x/@anthropic-ai/claude-code/vendor/other.js'),
                               ('node', 'node /x/@anthropic-ai/claude-code-fork/cli.js'),
                               ('node', 'node /x/not@anthropic-ai/claude-code/cli.js'),
                               # j665: a value option's value is no script
                               ('node', 'node --report-dir /x/@anthropic-ai/claude-code/cli.js /x/app.js'),
                               ('bash', 'bash /x/@anthropic-ai/claude-code/cli.js'))):
        assert identity.marker(proc(20, 21, name, 5, command)) is None, command
    for command in ('node -e "require(\'/x/@anthropic-ai/claude-code/cli.js\')"',
                    # j665: an unknown bare option or a `-pe` cluster reads no script
                    'node --watch-path /x/@anthropic-ai/claude-code/cli.js /x/app.js',
                    'node -pe /x/@anthropic-ai/claude-code/cli.js',
                    # j665 review C1, C2, I1: a mode option, or an unknown bare option, reads no script
                    'node --config-file evil.js /x/@anthropic-ai/claude-code/cli.js',
                    'node --run evil /x/@anthropic-ai/claude-code/cli.js',
                    'node --snapshot-blob s.blob /x/@anthropic-ai/claude-code/cli.js',
                    'node --build-snapshot-config c.json /x/@anthropic-ai/claude-code/cli.js',
                    'node --snapshot-blob=s.blob /x/@anthropic-ai/claude-code/cli.js',
                    'node --test-isolation /x/@anthropic-ai/claude-code/cli.js evil.js',
                    'node -c /x/@anthropic-ai/claude-code/cli.js',
                    # j665 re-review C1, I1: `=` form only for a known value option; node reads `_` as `-`
                    'node --snapshot_blob=s.blob /x/@anthropic-ai/claude-code/cli.js',
                    'node --future-mode=evil.js /x/@anthropic-ai/claude-code/cli.js',
                    # j670: stdin or the REPL is no script
                    'node - /x/@anthropic-ai/claude-code/cli.js', 'node -- -', 'node',
                    # j670 T1 I1: node reads stdin for an empty script argument too
                    "node '' /x/@anthropic-ai/claude-code/cli.js", "node -- ''"):
        assert identity.marker(proc(20, 21, 'node', 5, command)) == identity.UNPROVEN, command


# j670 Part A: options that load code before the script, set NODE_OPTIONS, load OpenSSL providers, start the
# debugger, or change which files load: the script after them is unproven, bare and `=` forms alike
CODE_LOADING_OPTIONS = (
    '-r ./x.js', '-r=./x.js', '--require ./x.js', '--require=./x.js', '--import ./x.mjs', '--import=./x.mjs',
    '--loader ./l.mjs', '--loader=./l.mjs', '--experimental-loader ./l.mjs', '--experimental-loader=./l.mjs',
    '--env-file .env', '--env-file=.env', '--env-file-if-exists .env', '--env-file-if-exists=.env',
    '--openssl-config o.cnf', '--openssl-config=o.cnf',
    '--inspect', '--inspect=9229', '--inspect-brk', '--inspect-brk=9229', '--inspect-wait', '--inspect-wait=9229',
    '--inspect-port 9229', '--inspect-port=9229', '--debug-port 9229', '--debug-port=9229',
    '--inspect-publish-uid http', '--inspect-publish-uid=http',
    '-C dev', '-C=dev', '--conditions dev', '--conditions=dev', '--preserve-symlinks', '--preserve-symlinks-main')


@pytest.mark.parametrize('option', CODE_LOADING_OPTIONS)
def test_code_loading_option_before_the_script_proves_no_harness(option):
    for script in ('/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js',
                   '/usr/lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'):
        assert identity.marker(proc(20, 21, 'node', 5, f'node {option} {script}')) == identity.UNPROVEN


PI_INSPECTED = (('node.exe', r'"C:\Program Files\nodejs\node.exe" --inspect C:\Users\u\AppData\Roaming\npm'
                              r'\node_modules\@earendil-works\pi-coding-agent\dist\bundle\cli.js'),
                ('node', 'node --inspect /usr/lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'))


@pytest.mark.parametrize('name, command', PI_INSPECTED)
def test_unproven_node_row_never_hands_the_caller_to_claude_above(conn, tmp_path, name, command):
    """j670 D1 C1: Pi's node row run with --inspect sits under claude.exe with Claude's env inherited: the walk proves
    no harness, so no Claude session either (before: the unproven row was skipped and Claude above proved it)."""
    session(conn, 7, SID_A)
    walk = [*chain('python.exe', 'bash.exe'), proc(12, 13, name, CLAUDE_START + 998, command),
            proc(13, 14, 'bash.exe', CLAUDE_START + 997), proc(14, 15, 'claude.exe', CLAUDE_START)]
    assert identity.nearest_harness(walk) is None
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A), tmp_path, walk, conn)
    assert found == identity.Caller(harness=None, how='anonymous', session_rows=(), walk_readable=True)


def test_empty_script_argument_never_hands_the_caller_to_claude_above():
    """j670 T1 I1: node runs stdin for an empty script argument (`node '' <Pi cli.js>`): unproven, not skipped."""
    pi_cli = '/usr/lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'
    walk = [*chain('python.exe'), proc(11, 12, 'node', CLAUDE_START + 999, f"node '' {pi_cli}", ('node', '', pi_cli)),
            proc(12, 13, 'claude.exe', CLAUDE_START)]
    assert identity.nearest_harness(walk) is None


def test_node_app_under_claude_is_claudes_caller(conn, tmp_path):
    """A node row whose script is read and is no harness's is skipped: Claude above proves the session."""
    session(conn, 7, SID_A)
    walk = [*chain('python.exe'), proc(11, 12, 'node', CLAUDE_START + 999, 'node app.js'),
            proc(12, 13, 'claude.exe', CLAUDE_START)]
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A), tmp_path, walk, conn)
    assert (found.harness, found.how, found.session_rows) == ('claude', 'env', (7,))


@pytest.mark.parametrize('pi_mark', [{'PI_CODING_AGENT': ''}, {'AI_AGENT': 'pi'}])
def test_claude_nearest_under_pi_env_marks_proves_nothing(conn, tmp_path, pi_mark):
    """j670 belt: Pi's env marks with claude.exe nearest: Claude's env proof is not read."""
    session(conn, 7, SID_A)
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A, **pi_mark), tmp_path,
                             chain('python.exe', 'claude.exe'), conn)
    assert found == identity.Caller(harness=None, how='anonymous', session_rows=(), walk_readable=True)


def test_node_claude_session_proves_itself_by_its_env(conn, tmp_path):
    """Same proof as claude.exe: the marker only lets the env test run; the session id must be a sessions row."""
    session(conn, 7, SID_A)
    walk = [*chain('python.exe', 'bash.exe'), proc(12, 13, 'node', CLAUDE_START, NODE_CLAUDE_LINUX)]
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A), tmp_path, walk, conn)
    assert (found.harness, found.how, found.session_rows) == ('claude', 'env', (7,))
    unknown = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_C), tmp_path, walk, conn)
    assert (unknown.harness, unknown.how, unknown.session_rows) == ('claude', 'anonymous', ())


def test_owner_at_console_refused_under_node_claude_by_the_walk_alone():
    """No harness env marks at all: the node row alone refuses the owner's proof, before any prompt."""
    walk = [*chain('python.exe', 'pwsh.exe'), proc(12, 13, 'node', CLAUDE_START, NODE_CLAUDE_LINUX)]
    console = FakeConsole(lambda code: code)
    assert identity.owner_at_console({'PATH': '/usr/bin'}, walk, console, ACTION) is False
    assert console.asked == []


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


def _windows(monkeypatch, table, unopenable=(), created=None):
    """A Toolhelp snapshot `table` (pid -> (parent, exe)); pids in `unopenable` refuse OpenProcess; `created`: a pid's
    creation time (else 1000 - pid: a parent older than its child)."""
    created = created or {}
    monkeypatch.setattr(identity, '_windows_table', lambda: dict(table))
    monkeypatch.setattr(identity, '_windows_process',
                        lambda pid, need_command: None if pid in unopenable else (created.get(pid, 1000 - pid), ''))


def test_windows_listed_parent_unopenable_makes_walk_unreadable(monkeypatch):
    # T2-I1: codex.exe in the snapshot, OpenProcess denied (another account, a service): never dropped from the walk
    _windows(monkeypatch, CODEX_UNDER_CLAUDE, unopenable={11})
    with pytest.raises(identity.WalkUnreadable):
        identity.walk_from(10, identity._windows_hop())


# j718: the Codex desktop app started by sihost.exe under a SYSTEM svchost (OpenProcess denied) since 26.1215
CODEX_DESKTOP_UNDER_SERVICE = {10: (11, 'python.exe'), 11: (12, 'powershell.exe'), 12: (13, 'codex.exe'),
                               13: (14, 'ChatGPT.exe'), 14: (15, 'sihost.exe'), 15: (16, 'svchost.exe'),
                               16: (0, 'services.exe')}


def test_windows_denied_ancestor_named_no_harness_ends_walk(monkeypatch, tmp_path):
    """j718: a listed, unopenable row whose name marks no harness (svchost.exe, another account's service) ends the
    walk as a gone parent does: the Codex chat below it is still proven by its own codex.exe row."""
    _windows(monkeypatch, CODEX_DESKTOP_UNDER_SERVICE, unopenable={15, 16})
    walk = identity.walk_from(10, identity._windows_hop())
    assert [row.name for row in walk] == ['python.exe', 'powershell.exe', 'codex.exe', 'ChatGPT.exe', 'sihost.exe']
    caller = identity.resolve({}, tmp_path, walk, None)
    assert (caller.harness, caller.how) == ('codex', 'anonymous')
    import sessions_msg_members as members  # the reported symptom's seam: msg membership proves the chat again
    assert members.codex_how({'CODEX_THREAD_ID': 'thread-1'}, walk, caller) == members.WALK


# the boot shape above a service: svchost -> services -> wininit, whose parent (smss.exe) exited at boot
BOOT_ABOVE_SIHOST = {10: (11, 'python.exe'), 11: (12, 'sihost.exe'), 12: (13, 'svchost.exe'), 13: (14, 'services.exe'),
                     14: (15, 'wininit.exe')}
BOOT_DENIED = {12, 13, 14}


@pytest.mark.parametrize('reused', [None, 'node.exe', 'codex.exe'])
def test_windows_boot_chain_above_a_denied_svchost_ends_the_walk(monkeypatch, reused):
    """j720-I1: wininit.exe's parent pid is free (smss.exe exited) or reused by a newer process, harness-named too:
    a readable row newer than the denied row's child is no ancestor; the walk ends below svchost."""
    table = {**BOOT_ABOVE_SIHOST, **({15: (0, reused)} if reused else {})}
    _windows(monkeypatch, table, unopenable=BOOT_DENIED, created={15: 5000})
    assert [row.name for row in identity.walk_from(10, identity._windows_hop())] == ['python.exe', 'sihost.exe']


def test_windows_unreadable_harness_name_above_the_boot_chain_stays_unreadable(monkeypatch):
    """j720-I1: the same reused pid not readable: its age is unknown, so the harness name counts (fail closed)."""
    _windows(monkeypatch, {**BOOT_ABOVE_SIHOST, 15: (0, 'node.exe')}, unopenable=BOOT_DENIED | {15})
    with pytest.raises(identity.WalkUnreadable):
        identity.walk_from(10, identity._windows_hop())


def test_windows_loop_above_a_denied_row_ends(monkeypatch):
    """j720-M1: parent links that loop above the denied row end the look (no hang), the walk cut below."""
    _windows(monkeypatch, {10: (11, 'python.exe'), 11: (12, 'svchost.exe'), 12: (13, 'services.exe'),
                           13: (12, 'wininit.exe')}, unopenable={11, 12, 13})
    assert [row.name for row in identity.walk_from(10, identity._windows_hop())] == ['python.exe']


def test_windows_harness_beyond_an_exited_row_above_a_denied_row_is_unseen(monkeypatch):
    """j720-M2 (j718-M4a): accepted residual, pinned: a harness whose child exited, above a denied svchost.exe, is not
    linked in the snapshot: the walk ends below svchost.exe as at a gone parent."""
    _windows(monkeypatch, {10: (11, 'python.exe'), 11: (12, 'svchost.exe'), 13: (0, 'claude.exe')}, unopenable={11})
    assert [row.name for row in identity.walk_from(10, identity._windows_hop())] == ['python.exe']


@pytest.mark.parametrize('above', ['claude.exe', 'node.exe', 'codex.exe'])
def test_windows_denied_row_with_a_harness_named_above_stays_unreadable(monkeypatch, above):
    """j720 (review j718-M3): above a denied svchost.exe the snapshot's names are looked at too; a harness name there
    keeps the walk unreadable rather than cut below it."""
    _windows(monkeypatch, {10: (11, 'python.exe'), 11: (12, 'svchost.exe'), 12: (13, 'services.exe'), 13: (0, above)},
             unopenable={11, 12, 13})
    with pytest.raises(identity.WalkUnreadable):
        identity.walk_from(10, identity._windows_hop())


@pytest.mark.parametrize('name', ['claude.exe', 'pi.exe', 'agy.exe', 'codex-command-runner.exe', 'node.exe'])
def test_windows_denied_ancestor_named_a_harness_stays_unreadable(monkeypatch, name):
    """T2-I1 kept: a denied row whose name could be a harness (or node: its script unread) never ends the walk."""
    _windows(monkeypatch, {10: (11, 'python.exe'), 11: (12, 'sihost.exe'), 12: (0, name)}, unopenable={12})
    with pytest.raises(identity.WalkUnreadable):
        identity.walk_from(10, identity._windows_hop())


def test_windows_parent_gone_from_snapshot_ends_walk(monkeypatch):
    _windows(monkeypatch, {10: (11, 'python.exe'), 12: (0, 'claude.exe')})  # 11 exited: a detached start
    assert [row.name for row in identity.walk_from(10, identity._windows_hop())] == ['python.exe']
    _windows(monkeypatch, CODEX_UNDER_CLAUDE)
    assert identity.nearest_harness(identity.walk_from(10, identity._windows_hop())) == 'codex'


NPM_CLAUDE_CLI = r'C:\Users\u\AppData\Roaming\npm\node_modules\@anthropic-ai\claude-code\cli.js'
NODE_EXE = r'"C:\Program Files\nodejs\node.exe"'
WINDOWS_ARGV_CASES = (
    # npm shim (`node "<npm>\...\cli.js" %*`): two spaces, both quoted -> its own argv
    (f'{NODE_EXE}  "{NPM_CLAUDE_CLI}" --resume', 'claude'), (NODE_CLAUDE_WIN, 'claude'),
    (NODE_EXE + r' "C:\Program Files\npm\node_modules\@anthropic-ai\claude-code\cli.js"', 'claude'),  # script with spaces
    # unquoted exe path with a space: argv[1] is `Files\nodejs\node.exe`, a cwd-relative script (D1 I3)
    (r'C:\Program Files\nodejs\node.exe ' + NPM_CLAUDE_CLI, None),
    # quote shapes UCRT, node's wmain and shell32 split differently: unproven
    (NODE_EXE + r' --title "x\" ' + NPM_CLAUDE_CLI, identity.UNPROVEN),
    (f'{NODE_EXE} --title "" {NPM_CLAUDE_CLI}', identity.UNPROVEN),
    (f'{NODE_EXE} --title "x {NPM_CLAUDE_CLI}', identity.UNPROVEN),
    (NODE_EXE + r' --title "a\"b" ' + NPM_CLAUDE_CLI, identity.UNPROVEN),  # `\"` before the script (T1 I2)
    ('', identity.UNPROVEN), ('   ', identity.UNPROVEN),
    # T1 I2: the script's own arguments after it are not node's to split: quotes there keep the role
    (f'{NODE_EXE}  "{NPM_CLAUDE_CLI}" -p "say \\"hi\\""', 'claude'),
    (f'{NODE_EXE}  "{NPM_CLAUDE_CLI}" --append-system-prompt ""', 'claude'),
    (f'{NODE_EXE}  "{NPM_CLAUDE_CLI}" -p "open', 'claude'),
    # T1 C1: argv[0] shell32 and UCRT split differently (a quote inside it, text after its closing quote, a control
    # character): node runs another script than shell32 shows
    (r'C:\a"b c"\node.exe evil.js ' + NPM_CLAUDE_CLI, identity.UNPROVEN),
    (r'"C:\nodejs\node"' + NPM_CLAUDE_CLI + ' evil.js', identity.UNPROVEN),
    ('node\n' + NPM_CLAUDE_CLI, identity.UNPROVEN), ('node\t' + NPM_CLAUDE_CLI, 'claude'),
    # R1 I1: control chars after the script are the script's own arguments; before it, unproven
    (f'{NODE_EXE}  "{NPM_CLAUDE_CLI}" -p "line1\nline2"', 'claude'),
    (f'{NODE_EXE} --title a\rb "{NPM_CLAUDE_CLI}"', identity.UNPROVEN))


@pytest.mark.skipif(not WINDOWS, reason='CommandLineToArgvW: Windows')
@pytest.mark.parametrize('command, expected', WINDOWS_ARGV_CASES)
def test_windows_node_argv_comes_from_command_line_to_argv(monkeypatch, command, expected):
    """j670 Part B (D1 I3): the walk parses a node row's command line with shell32; argv[0] from the parse."""
    monkeypatch.setattr(identity, '_windows_table', lambda: {10: (11, 'python.exe'), 11: (12, 'node.exe'),
                                                             12: (0, 'explorer.exe')})
    monkeypatch.setattr(identity, '_windows_process', lambda pid, need_command: (1000 - pid, command * need_command))
    walk = identity.walk_from(10, identity._windows_hop())
    assert walk[0].arguments is None and walk[2].arguments is None
    assert identity.marker(walk[1]) == expected


@pytest.mark.skipif(not WINDOWS, reason='CommandLineToArgvW: Windows')
def test_windows_argv_parse_keeps_quoted_spaces_and_guards_empty_text():
    shim = f'{NODE_EXE}  "{NPM_CLAUDE_CLI}" --resume'
    assert identity._windows_arguments(shim) == (r'C:\Program Files\nodejs\node.exe', NPM_CLAUDE_CLI, '--resume')
    assert identity._windows_arguments('') is None  # the call would answer with this process's own path


def _write_stat(root, pid, ppid, comm, start):
    fields = ['S', str(ppid), *['0'] * 17, str(start)]  # stat fields 3..22: state, ppid, ..., starttime
    (root / str(pid) / 'stat').write_text(f'{pid} ({comm}) ' + ' '.join(fields), encoding='utf-8')


def _proc_files(root, rows, ns_pids=(10,)):
    """Fake /proc under `root`: rows pid -> (ppid, comm, starttime); self/status NSpid = `ns_pids` (one per level)."""
    for pid, (ppid, comm, start) in rows.items():
        (root / str(pid)).mkdir(parents=True)
        _write_stat(root, pid, ppid, comm, start)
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


LINUX_CLI = '/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js'
LINUX_ARGV_CASES = (
    (f'node\0{LINUX_CLI}\0', 'node', 'claude'),
    # --title's empty value is an argument: evil.js is the script (a join and re-split read cli.js)
    (f'node\0--title\0\0evil.js\0{LINUX_CLI}\0', 'node', None),
    # process.title rewrote argv: one part holding spaces is no script (D1 I1); nor its zero fill ('' = stdin)
    (f'aaaaaaaaaa/node {LINUX_CLI}\0', 'aaaaaaaaaa/node', identity.UNPROVEN),
    (f'aaaaaaaaaa/node {LINUX_CLI}\0\0\0', 'aaaaaaaaaa/node', identity.UNPROVEN),  # '' as script: stdin (T1 I1)
    ('', 'node', identity.UNPROVEN))


@pytest.mark.parametrize('cmdline, comm, expected', LINUX_ARGV_CASES)
def test_linux_node_argv_is_the_exact_nul_split(tmp_path, monkeypatch, cmdline, comm, expected):
    """j670 Part B (D1 I1, M1): /proc cmdline split at NUL only, exactly one trailing '' dropped."""
    _proc_files(tmp_path, {20: (1, comm, 500)})
    (tmp_path / '20' / 'cmdline').write_bytes(cmdline.encode())
    monkeypatch.setattr(identity, 'PROC_ROOT', tmp_path)
    assert identity.marker(identity._linux_hop(20)) == expected


def test_linux_pid_reused_while_read_is_unreadable(tmp_path, monkeypatch):
    """D1 M1: stat's start re-read after cmdline; another process at the pid meanwhile -> unreadable."""
    _proc_files(tmp_path, {20: (1, 'node', 500)})
    (tmp_path / '20' / 'cmdline').write_bytes(f'node\0{LINUX_CLI}\0'.encode())
    monkeypatch.setattr(identity, 'PROC_ROOT', tmp_path)
    read = identity._linux_arguments

    def reused(folder):
        found = read(folder)
        _write_stat(tmp_path, 20, 1, 'node', 900)
        return found
    monkeypatch.setattr(identity, '_linux_arguments', reused)
    with pytest.raises(identity.WalkUnreadable):
        identity._linux_hop(20)


NATIVE_CLAUDE = '/home/u/.local/share/claude/versions/2.1.348'  # ~/.local/bin/claude's target


@pytest.mark.parametrize('exe, expected', [('/usr/bin/node', identity.UNPROVEN), ('/tmp/claude-x', identity.UNPROVEN),
                                           ('/usr/local/bin/claude', 'claude'), (NATIVE_CLAUDE, 'claude'),
                                           (NATIVE_CLAUDE + ' (deleted)', 'claude')])
def test_linux_claude_by_comm_needs_the_kernels_exe(tmp_path, monkeypatch, exe, expected):
    """j670 Part C (D1 C2): comm is process-set (`node --title claude evil.js`): 'claude' only from the exe path."""
    _proc_files(tmp_path, {20: (1, 'claude', 500)})
    (tmp_path / '20' / 'cmdline').write_bytes(b'node\0evil.js\0')
    monkeypatch.setattr(identity, 'PROC_ROOT', tmp_path)
    monkeypatch.setattr(identity, '_linux_exe', lambda folder: exe)
    assert identity.marker(identity._linux_hop(20)) == expected


def test_linux_titled_claude_under_real_claude_proves_nothing(tmp_path, monkeypatch):
    _proc_files(tmp_path, {10: (11, 'python3', 500), 11: (12, 'claude', 400), 12: (1, 'claude', 300),
                           1: (0, 'systemd', 100)})
    exes = {'11': '/usr/bin/node', '12': NATIVE_CLAUDE}
    monkeypatch.setattr(identity, 'PROC_ROOT', tmp_path)
    monkeypatch.setattr(identity, '_linux_exe', lambda folder: exes[folder.name])
    assert identity.nearest_harness(identity._linux_walk(10)) is None
    exes['11'] = NATIVE_CLAUDE
    assert identity.nearest_harness(identity._linux_walk(10)) == 'claude'


def test_linux_claude_exe_unreadable_makes_walk_unreadable(tmp_path, monkeypatch):
    def denied(folder):
        raise PermissionError(13, 'denied')
    _proc_files(tmp_path, {20: (1, 'claude', 500)})
    monkeypatch.setattr(identity, 'PROC_ROOT', tmp_path)
    monkeypatch.setattr(identity, '_linux_exe', denied)
    with pytest.raises(identity.WalkUnreadable):
        identity._linux_hop(20)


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


MAC_WALK = [_ps_line(10, 11, '/usr/bin/python3'), _ps_line(11, 12, 'node'), _ps_line(12, 1, 'claude'),
            _ps_line(1, 0, '/sbin/launchd')]


def test_macos_node_row_is_unproven_and_claude_needs_its_exe_path(monkeypatch):
    """j670: no exact argv reader on macOS (D1 I2): a node row is unproven; ps comm is argv0 (`exec -a claude`), so
    'claude' needs libproc's exe path (Part C, injected here)."""
    _ps(monkeypatch, MAC_WALK)
    native = '/Users/u/.local/share/claude/versions/2.1.348'
    walk = identity._ps_walk(10, exe_path={12: native}.__getitem__)
    assert [identity.marker(row) for row in walk] == [None, identity.UNPROVEN, 'claude', None]
    walk = identity._ps_walk(10, exe_path={12: '/bin/sh'}.__getitem__)
    assert identity.marker(walk[2]) == identity.UNPROVEN


def test_macos_claude_exe_path_or_node_args_unread_makes_walk_unreadable(monkeypatch):
    def failed(pid):
        raise OSError(3, 'no such process')
    _ps(monkeypatch, MAC_WALK)
    with pytest.raises(identity.WalkUnreadable):
        identity._ps_walk(10, exe_path=failed)

    def run(command, **kwargs):  # ps -A lists the walk; the node row's args read fails (D1 I4)
        return subprocess.CompletedProcess(command, 0 if '-A' in command else 1, '\n'.join(MAC_WALK), '')
    monkeypatch.setattr(identity.subprocess, 'run', run)
    with pytest.raises(identity.WalkUnreadable):
        identity._ps_walk(10, exe_path=lambda pid: '/Users/u/.local/bin/claude')


# -- Claude identity: env and the /clear bridge (T10) ----------------------------------------------------------------

def test_env_identity_from_conversation_and_former_ids(conn, tmp_path):
    session(conn, 7, SID_A)
    session(conn, 8, SID_B)
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, 8, 0)', (SID_C,))
    walk = chain('python.exe', 'claude.exe')
    for sid, row in ((SID_A, 7), (SID_C, 8)):
        found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=sid), tmp_path, walk, conn)
        assert found == identity.Caller(harness='claude', how='env', session_rows=(row,), walk_readable=True)


def test_env_id_counts_only_bound_to_the_claude_process_above(conn, tmp_path, monkeypatch):
    """j676 D1 C1: inside a real Claude, another session's conversation id (a db row) proves nothing: only the claude
    row's own record id, or one its session held before /clear (former_ids); else the bridge by pid+start."""
    monkeypatch.setattr(identity, 'BOUND_SESSION', identity.bound_session)
    session(conn, 7, SID_A)
    session(conn, 8, SID_B)
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, 8, 0)', (SID_C,))
    walk = chain('python.exe', 'claude.exe')  # claude.exe: pid 11, created CLAUDE_START + 999
    claude_record(tmp_path, pid=11, start=CLAUDE_START + 999, sid=SID_B)
    forged = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A), tmp_path, walk, conn)
    assert forged == identity.Caller(harness='claude', how='anonymous', session_rows=(), walk_readable=True)
    for sid in (SID_B, SID_C):
        found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=sid), tmp_path, walk, conn)
        assert found == identity.Caller(harness='claude', how='env', session_rows=(8,), walk_readable=True)
    claude_record(tmp_path, pid=11, start=CLAUDE_START + 999 + 5 * identity.FILETIME_PER_SECOND, sid=SID_B)
    restarted = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_B), tmp_path, walk, conn)
    assert restarted.how == 'anonymous'  # a record whose start is not the row's: a reused pid
    claude_record(tmp_path, pid=11, start=CLAUDE_START + 999, sid=SID_B)
    join(conn, 7, pid=11, start=CLAUDE_START + 999)  # the bridge: this very process is row 7's member
    bridged = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='11'), tmp_path, walk, conn)
    assert bridged == identity.Caller(harness='claude', how='bridge', session_rows=(7,), walk_readable=True)


def test_a_former_id_another_record_holds_now_proves_nothing(conn, tmp_path, monkeypatch):
    """j676 T1 C1 b: a /clear link (former_ids) to an id a running session holds now is a planted link, never this
    process's past."""
    monkeypatch.setattr(identity, 'BOUND_SESSION', identity.bound_session)
    session(conn, 8, SID_B)
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, 8, 0)', (SID_C,))
    walk = chain('python.exe', 'claude.exe')
    claude_record(tmp_path, pid=11, start=CLAUDE_START + 999, sid=SID_B)
    claude_record(tmp_path, pid=40, start=CLAUDE_START, sid=SID_C)  # another process runs conversation C now
    found = identity.resolve(env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_C), tmp_path, walk, conn)
    assert found == identity.Caller(harness='claude', how='anonymous', session_rows=(), walk_readable=True)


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


def test_owner_at_console_is_never_proven_in_a_bash_sandbox(monkeypatch):
    # j729: the sandbox's walk ends at its own pid 1 (bubblewrap's /proc): a clean walk there proves no user
    console = FakeConsole(lambda code: code)
    monkeypatch.setattr(identity, 'BASH_SANDBOX', lambda: True)
    assert identity.owner_at_console({'PATH': '/usr/bin'}, chain(*CLEAN_WALK), console, ACTION) is False
    assert not console.asked


def test_role_identitys_kernel_readers_feed_the_one_sandbox_rule(tmp_path, monkeypatch):
    # review M1: BASH_SANDBOX is pinned in every test; its readers must read what sessions_base's read
    import pid_namespace
    _proc_files(tmp_path, {1: (0, 'bwrap', 300)}, ns_pids=(10,))
    (tmp_path / '1' / 'comm').write_text('bwrap\n', encoding='utf-8')
    (tmp_path / '1' / 'cmdline').write_bytes(b'/proc/self/fd/3\0/bin/bash\0-c\0true\0')
    monkeypatch.setattr(identity, 'PROC_ROOT', tmp_path)
    assert identity._pid_one_comm() == 'bwrap'
    assert identity._pid_one_argv() == ['/proc/self/fd/3', '/bin/bash', '-c', 'true']
    sandbox_namespace = (lambda path: 'pid:[4026532494]')
    assert pid_namespace.live_nested('linux', identity._ns_levels, sandbox_namespace, identity._pid_one_comm,
                                     identity._pid_one_argv, lambda: False) is True
    assert pid_namespace.live_nested('linux', identity._ns_levels, lambda path: pid_namespace.INITIAL_PID_NAMESPACE,
                                     identity._pid_one_comm, identity._pid_one_argv, lambda: False) is False


@pytest.mark.parametrize('case, asks', [
    ('harness in walk', False), ('walk unreadable', False), ('session id empty', False), ('pi session id', False),
    ('pi mark', False), ('pi coding agent', False), ('ai agent pi', False), ('antigravity key', False),
    ('Herdr pane', False), ('Herdr pane, its variable dropped', False), ('console none', False), ('wrong code', True),
    ('timeout', True)])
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
    elif case == 'Herdr pane':
        env['HERDR_ENV'] = '1'
    elif case == 'Herdr pane, its variable dropped':
        walk = chain('python.exe', 'pwsh.exe', 'herdr.exe')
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


def test_a_name_from_the_project_never_rewrites_what_the_code_is_typed_for():
    console = RawTty(['ABCD\n'])
    console.show(['move coordinator\x1b[2A\x1b[2Kmove docs', 'one\r\ntwo\u202e'])
    console.ask('Type ABCD to move \x1b[1Ax:', 0.3)
    shown = ''.join(console.tty.written)
    assert shown.startswith('move coordinator[2A[2Kmove docs\none  two\nType ABCD to move [1Ax: ')


@pytest.mark.skipif(os.name != 'nt', reason='the console of Windows')
def test_the_windows_consoles_question_is_one_plain_line_too():
    console = identity._WindowsConsole(RawTtyFile())
    assert console.ask('Type ABCD to move \x1b[1Ax\n:', 0) is None
    assert ''.join(console.output.written).startswith('Type ABCD to move [1Ax : ')


def _conftest(request):
    here = Path(__file__).with_name('conftest.py').resolve()
    return next(plugin for plugin in request.config.pluginmanager.get_plugins()
                if getattr(plugin, '__file__', None) and Path(plugin.__file__).resolve() == here)


def test_confinement_reaches_every_sessions_test(request):
    # T2-I2: grant/queue/day/land tests reach role checks: the real walk and console raise there too; the full env
    # scrub stays on test_role_*.py, the running chat's harness ids go everywhere (j680)
    with pytest.MonkeyPatch.context() as inner:
        inner.setattr(identity, 'read_walk', lambda pid=None: 'the real walk')
        inner.setattr(identity, 'open_console', lambda: 'the real console')
        inner.setenv('CLAUDE_CODE_SESSION_ID', SID_A)
        inner.setenv('CLAUDE_PID', '4242')
        _conftest(request).confine_role_identity(inner, Path('test_day.py'))
        with pytest.raises(AssertionError, match='read_walk'):
            identity.read_walk()
        with pytest.raises(AssertionError, match='open_console'):
            identity.open_console()
        assert 'CLAUDE_CODE_SESSION_ID' not in os.environ and os.environ['CLAUDE_PID'] == '4242'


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
    """F-I1: output that is not UTF-8 is no path: ProjectUnknown (a fence refuses), never a guessed folder. Latin-1
    here: never valid UTF-8."""
    def run(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, b'C:/J\xf8rg/main/.git\n', b'')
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
            return subprocess.CompletedProcess(command, 128, b'', b"fatal: detected dubious ownership in repository\n")
        return subprocess.CompletedProcess(command, 0, b'\n', b'')
    monkeypatch.setattr(identity.subprocess, 'run', run)
    with pytest.raises(identity.ProjectUnknown):
        identity.project_db(tmp_path, timeout_s=0.1)


def test_project_db_none_only_when_git_says_not_a_repo(tmp_path, monkeypatch):
    seen = []

    def run(command, **kwargs):
        seen.append(kwargs.get('env') or {})
        return subprocess.CompletedProcess(command, 128, b'', b'fatal: not a git repository (or any of the parent '
                                                              b'directories): .git\n')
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

"""Sinter's tool for Codex, at `serve`: what it refuses before anything starts, whose project it takes, and what a
child may do to it. Codex itself is never started: the walk above is given."""
import io
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import codex_server
import codex_server_child
import codex_server_store
import codex_server_table
import outside_hook_high_water
import role_identity
import sessions
import sessions_base
import sessions_codex_gate
import sessions_coordinator_out
import sessions_directory
import sessions_msg_ring
import sessions_msg_ring_due
import sessions_msg_store as msg_store
import sessions_publish
import sessions_role_lines
import sessions_role as role_verbs
import sessions_role_codex
import sessions_role_job as role_job
import sessions_role_outside
import sessions_role_store as roles
import sessions_seat_move as moves
import sessions_seat_start as starts
import sessions_seat_tool
import sessions_store
import sessions_user_view
import sqlite_journal
import sqlite_recovery
from helpers import fresh_repo, git, git_project, project, put_file, SID_A
import sessions_links
from sessions_external import PRIVATE_NAMES
from sessions_files import _reading, _writing
from test_role_work import job

SKILL = Path(codex_server.__file__).resolve().parent
RUN_FILE = SKILL.parents[2] / 'harness' / 'codex' / 'run.py'
THREAD = '01a2a0ef-a960-7d81-85b0-6daf212cc343'
META = {'threadId': THREAD, 'sessionId': THREAD, 'x-codex-turn-metadata': {'thread_source': 'user'}}
SEND = {'to': 'Robin', 'text': 'two\nlines'}
DONE = codex_server.Answer('done', False)


# A child finds Sinter's own folder in the user's profile, never from its environment: started here, it would use the real one.
CONFINED = """
import runpy, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import outside_hook_high_water
outside_hook_high_water.ROOT = Path(sys.argv[2])
del sys.argv[:3]
runpy.run_path(sys.argv[0], run_name='__main__')
"""


def through_run_py(tmp_path, role):
    """run.py as Codex starts it, with this test's folder as Sinter's own."""
    return [sys.executable, '-I', '-c', CONFINED, str(SKILL), str(tmp_path / 'high-water'), str(RUN_FILE), role]


def walk(*names):
    return lambda: [role_identity.Proc(9 - at, 8 - at, name, 9 - at, '') for at, name in enumerate(names)]


def rpc(method, number=1, **params):
    return json.dumps({'jsonrpc': '2.0', 'id': number, 'method': method, 'params': params}).encode() + b'\n'


def call(verb='msg members', options=None, tool='sessions', meta=META, **more):
    return rpc('tools/call', name=tool, arguments={'verb': verb, 'options': options or {}, **more},
               **({} if meta is None else {'_meta': meta}))


def talk(lines, start=lambda request: DONE, cwd=None):
    """The answers to `lines` after an `initialize`, from a server Codex started in `cwd`."""
    said = []
    code = codex_server.serve([rpc('initialize', 0), *lines], said.append, start, {}, cwd or Path.cwd(),
                              walk=walk('python.exe', 'codex.exe'))
    assert code == 0 and THREAD.encode() not in b''.join(said)
    return [json.loads(line) for line in said][1:]


def told(line, start=lambda request: DONE, cwd=None):
    """(refused, text) of one tool call."""
    result = talk([line], start, cwd)[0]['result']
    assert [each['type'] for each in result['content']] == ['text']
    return result['isError'], result['content'][0]['text']


def link(target, place):
    place.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == 'win32':  # a junction needs no privilege
        import _winapi
        _winapi.CreateJunction(str(target), str(place))
    else:
        place.symlink_to(target, target_is_directory=True)


@pytest.fixture
def acme(tmp_path, monkeypatch):
    """A set-up project in git with a store file."""
    folder = git_project(tmp_path, monkeypatch)
    state = folder / sessions_base.FILES_DIR
    state.mkdir(parents=True)
    (state / 'sessions.db').write_bytes(b'')
    return folder


def test_a_call_the_table_or_the_caller_check_refuses_starts_nothing(acme):
    """The chat may be hostile, and the child runs with the user's rights: one hole here is a way past the table."""
    started = []

    def start(request):
        started.append(request)
        return DONE
    ask, limit = 'sessions_ask', codex_server_table.MSG_TEXT_MAX
    turn = 'x-codex-turn-metadata'
    refused = [
        (call(tool='sessions.py'), 'no such tool'), (call(tool=['sessions']), 'no such tool'),
        (call('msg admit'), 'no such verb'), (call('msg send', SEND), 'no such verb'), (call(['x']), 'no such verb'),
        (call(argv='x'), 'no such verb'), (call('msg members', {'--json': True}), 'takes none'),
        (call('msg members', 'all'), 'takes none'), (call('take_seat', {'to': 'x'}), 'takes none'),
        *((call(verb, meta={**META, turn: {'thread_source': 'subagent'}}), 'sub-agent') for verb in ('take_seat', 'join_started')),
        (call('join_started', {'label': 'x'}), 'takes none'), (call('msg inbox', {'peek': 'yes'}), 'true or false'),
        (call('msg read'), 'needs message'), (call('msg read', {'message': 12}), 'plain name'),
        *((call('msg read', {'message': text}), 'message ') for text in ('--all', '../x', 'm1\n', 'm' * 99, '')),
        *((call('msg join', {'label': text}, ask), 'label ') for text in ('--user', 'a\nb', 'a\x1b[2J', 'a\u202eb', ' ')),
        (call('msg send', {**SEND, 'text': 'x' * (limit + 1)}, ask), f'over {limit}'),
        (call('msg send', {**SEND, 'text': '\ud800'}, ask), 'must be text'),
        (call('msg send', {**SEND, 'kind': 'task'}, ask), 'note, question'),
        (call('msg send', {**SEND, 'text_file': 'x'}, ask), 'does not take'),
        *((call('role work', options), words) for options, words in (
            ({'job': 'j1', 'stage': 'done'}, 'intake, spec'), ({'job': 'j1', 'done': 'yes'}, 'true or false'),
            ({'new': '--done'}, 'not begin with -'), ({'job': '--new'}, 'plain name'), ({'job': 'j1', 'owner': 'x'}, 'does not take'))),
        (call('role work', {'new': 'x'}, meta={**META, turn: {'thread_source': 'subagent'}}), 'sub-agent'),
        (call(meta=None), 'which chat'), (call(meta={**META, 'threadId': ''}), 'which chat'),
        (call(meta={'threadId': THREAD}), 'which chat'), (call(meta={**META, 'sessionId': 'another'}), 'sub-agent'),
        (call(meta={**META, turn: {'thread_source': 'subagent'}}), 'sub-agent')]
    for line, words in refused:
        is_error, text = told(line, start)
        assert is_error and words in text and len(text.splitlines()) == 1 and not started, (line[:300], text)
        if words not in ('which chat', 'sub-agent'):
            assert 'role show, msg inbox, msg read, msg done, msg sent, msg members' in text or 'msg join, msg send' in text
    assert told(call('msg send', {**SEND, 'text': 'x' * limit}, ask), start) == (False, 'done')
    assert [(each.thread_hash, each.entry.call, each.project, each.folder) for each in started] == [
        (codex_server.members._sha(THREAD), 'msg_send', acme, acme)]


def test_it_serves_only_where_codex_itself_started_it(capsys):
    """Started from a chat's own shell it would answer for whatever chat the shell names."""
    def code(env, above):
        return codex_server.serve([], print, None, env, Path.cwd(), walk=above)
    for names in (('python.exe', 'codex.exe', 'bash.exe'), ('python3.12', 'python3', 'codex'),
                  ('python.exe', 'Python.exe', 'codex-x86_64-pc-windows-msvc.exe')):  # a venv's launcher between
        assert code({'CODEX_HOME': 'x'}, walk(*names)) == 0
    assert capsys.readouterr().err == ''
    for env, above in [({name: ''}, walk('python', 'codex')) for name in codex_server.CALLER_MARKS] + [
            ({}, lambda: None), ({}, lambda: []), ({}, walk('python', 'python')), ({}, walk('python', 'bash', 'codex')),
            ({}, walk('python', 'python', 'pwsh.exe', 'codex.exe')), ({}, walk('codex', 'node.exe', 'codex'))]:
        assert code(env, above) == 2
        said = capsys.readouterr()
        assert said.out == '' and len(said.err.splitlines()) == 1 and 'never by hand' in said.err


def test_the_loop_outlives_any_line_and_the_tools_ask_as_pinned():
    """A line that stops the loop takes the tool from the chat; a verb in the other tool runs without a question."""
    sizes = []

    class Pipe(io.BytesIO):
        def readline(self, size=-1):
            sizes.append(size)
            return super().readline(size)
    big = b'{"id": 1, "x": "' + b'x' * (3 * codex_server.FRAME_MAX) + b'"}\n'
    note = json.dumps({'jsonrpc': '2.0', 'method': 'tools/call', 'params': {}}).encode() + b'\n'
    held = b''.join([big, b'no json\n', b'[' * 100_000 + b'\n', b'[1]\n', b'{"id": true, "method": "ping"}\n', b'\n', note,
                     b'{"id": 5, "result": {}}\n', rpc('server/discover', 'a'), rpc('ping', 2) + rpc('ping', 3),
                     rpc('tools/call', 4), rpc('ping', 9)[:-1]])
    answers = talk(codex_server.frames(Pipe(held)))
    assert [(each['id'], each.get('error', {}).get('code')) for each in answers] == [
        (None, -32600), (None, -32700), (None, -32700), (None, -32600), (None, -32600), ('a', -32601), (2, None),
        (3, None), (4, None)]
    assert answers[-1]['result']['isError'] and 0 < min(sizes) and max(sizes) <= codex_server.FRAME_MAX + 1
    first = []
    lines = [rpc('tools/list'), call(), rpc('initialize', protocolVersion='2025-06-18'),
             rpc('initialize', protocolVersion='1999-01-01'), rpc('tools/list')]
    codex_server.serve(lines, first.append, None, {}, Path.cwd(), walk=walk('python', 'codex'))
    early, also, known, unknown, listed = map(json.loads, first)
    assert early['error']['code'] == also['error']['code'] == -32600
    assert known['result']['protocolVersion'] == '2025-06-18'
    assert unknown['result']['protocolVersion'] == codex_server.PROTOCOLS[-1]
    assert [(tool['name'], tool['inputSchema']['properties']['verb']['enum'], tool['annotations'])
            for tool in listed['result']['tools']] == [
        ('sessions', ['role show', 'msg inbox', 'msg read', 'msg done', 'msg sent', 'msg members', 'role work', 'take_seat',
                      'join_started'],
         {'readOnlyHint': False, 'destructiveHint': False, 'openWorldHint': False}),
        ('sessions_ask', ['msg join', 'msg send'],
         {'readOnlyHint': False, 'destructiveHint': True, 'openWorldHint': False})]
    line = next(line for line in listed['result']['tools'][0]['description'].splitlines() if line.startswith('role work: '))
    assert line.endswith(codex_server_table.WORK) and 'gates)' in line and 'which stay with you' in line


def test_a_chat_reaches_its_own_projects_store_only(acme, tmp_path, monkeypatch):
    """A chat can write in its folder: a link, a .git or a git.exe it leaves there must not lead to another project."""
    started = []

    def start(request):
        started.append((request.project, request.folder))
        return DONE
    git(acme, '-c', 'user.name=x', '-c', 'user.email=x@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'x')
    git(acme, 'worktree', 'add', '-q', str(tmp_path / 'tree'))
    (tmp_path / 'tree' / 'sub').mkdir()
    assert told(call(), start, tmp_path / 'tree' / 'sub') == (False, 'done')
    assert started.pop() == (acme, tmp_path / 'tree')
    if sys.platform == 'win32':
        shutil.copy(Path(os.environ['SYSTEMROOT']) / 'System32' / 'where.exe', acme / 'git.exe')
        assert told(call(), start, acme) == (False, 'done') and started.pop() == (acme, acme)

    bare, broken, claimed, pointed = (tmp_path / name for name in ('bare', 'broken', 'claimed', 'pointed'))
    for folder in (bare, broken, claimed, pointed / '.git'):
        folder.mkdir(parents=True)
    git(broken, 'init', '-q')
    (broken / '.git' / 'config').write_text('[broken', encoding='utf-8')
    (claimed / '.git').write_text(f'gitdir: {(acme / ".git" / "worktrees" / "tree").as_posix()}\n', encoding='utf-8')
    (pointed / '.git' / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
    (pointed / '.git' / 'commondir').write_text(f'{(acme / ".git").as_posix()}\n', encoding='utf-8')
    linked, hard = project(tmp_path, 'Linked'), project(tmp_path, 'Hard')
    link(acme / sessions_base.FILES_DIR, linked / sessions_base.FILES_DIR)
    (hard / sessions_base.FILES_DIR).mkdir(parents=True)
    os.link(acme / sessions_base.DATABASE, hard / sessions_base.DATABASE)
    for folder, words in ((bare, 'the user runs this'), (broken, 'git cannot tell'), (claimed, 'another project'),
                          (pointed, 'another project'), (linked, 'session-roles is a link'),
                          (hard, 'sessions.db is a link')):
        is_error, text = told(call(), start, folder)
        assert is_error and words in text and len(text.splitlines()) == 1 and not started, (folder, text)


CHILDREN = {  # what a child does -> what the chat is told
    'pass': codex_server.NO_ANSWER,
    'print("x" * 10_000_000)': codex_server.TOO_MUCH,
    'import subprocess, sys, time; held = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"]); '
    'open("held", "w").write(str(held.pid)); time.sleep(300)': codex_server.TOO_LONG}


@pytest.mark.parametrize('source, said', CHILDREN.items(), ids=['silent', 'ten megabytes', 'endless'])
def test_a_child_is_bounded_and_ends_with_all_it_started(acme, source, said):
    """A hung child would hold the chat's tool for good, and what it started would go on as the user."""
    began = time.monotonic()

    def ended(line, seconds):
        return told(line, lambda request: codex_server.run_child([sys.executable, '-c', source], os.environ, request, seconds))
    sending = call('msg send', SEND, 'sessions_ask')
    if said != codex_server.TOO_LONG:  # it ends by itself: a slow start of Python is no failure
        assert ended(sending, 60) == (True, said + ' It may be stored: look with msg sent.')
        for line, look in ((call('role work', {'job': 'j1', 'done': True}), ' The change may be stored: look with role work first.'),
                           (call('role work', {'job': 'j1'}), ''),
                           (call('msg join', {'label': 'New'}, 'sessions_ask'), ' It may be stored: look with msg members.')):
            assert ended(line, 60) == (True, said + look)
        return
    for seconds in (2, 8, 32):  # until the child got as far as the program it leaves behind
        assert ended(sending, seconds) == (True, said.format(seconds=seconds) + ' It may be stored: look with msg sent.')
        if (acme / 'held').exists() and (acme / 'held').read_text():
            break
    held = int((acme / 'held').read_text())
    while sessions_base.process_creation_time(held) is not None:
        assert time.monotonic() - began < 200  # it would sleep 300
        time.sleep(0.1)


def test_through_run_py_a_real_child_checks_again(acme, tmp_path, monkeypatch, capsys):
    """run.py finds the child, which trusts neither its caller nor what stood when the server looked."""
    root = tmp_path / 'root'
    (root / 'sinter').mkdir(parents=True)
    (root / 'sinter' / 'installed.json').write_text('{}', encoding='utf-8')
    link(SKILL, root / 'skills' / 'sessions')
    env = {name: value for name, value in os.environ.items() if name not in codex_server.CALLER_MARKS}
    env.update(CLAUDE_CONFIG_DIR=str(root), CODEX_HOME=str(tmp_path / '.codex'), SECRET='x')
    command = through_run_py(tmp_path, 'server-child')
    seen = []

    def start(request):
        seen.append(request)
        return codex_server.run_child(command, env, request)
    is_error, text = told(call(), start)  # the way out, whole
    assert is_error and 'no Sinter store yet' in text and '/sessions.py" setup --dry-run' in text
    with _writing(acme):
        pass
    assert not told(call(), start)[0]
    assert 'SECRET' not in codex_server.child_environment(env)
    by_hand = subprocess.run([*command[:-1], 'server'], env=env, input=rpc('initialize'), capture_output=True, timeout=60)
    assert (by_hand.returncode, by_hand.stdout) == (2, b'') and b'never by hand' in by_hand.stderr

    whole = {'thread_hash': seen[0].thread_hash, 'tool': 'sessions', 'verb': 'msg members', 'options': {},
             'project': str(acme), 'folder': str(acme)}
    ran = []
    monkeypatch.setitem(codex_server_child.FUNCTIONS, 'msg_members', lambda given: ran.append(given) or 'three')

    def answered(request, env):
        code = codex_server_child.main(request, env)
        found = json.loads(capsys.readouterr().out)
        assert code == int(found['refused'])
        return found
    assert answered(whole, {}) == {'text': 'three', 'refused': False} and len(ran) == 1
    for request, given in [({}, {}), ({**whole, 'caller': 'user'}, {}), ({**whole, 'thread_hash': THREAD}, {}),
                           ({**whole, 'project': 'work'}, {}), ({**whole, 'verb': 'msg admit'}, {}),
                           *((whole, {name: ''}) for name in codex_server.CALLER_MARKS)]:
        assert answered(request, given)['refused']
    shutil.rmtree(acme / sessions_base.FILES_DIR)
    link(tmp_path / 'root', acme / sessions_base.FILES_DIR)
    assert 'is a link' in answered(whole, {})['text'] and len(ran) == 1


OTHER = THREAD[:-1] + '4'
STAMP = '2026-12-23T10:00:00Z'


def test_from_an_empty_project_to_a_message_between_two_chats(tmp_path, monkeypatch, capsys):
    """The whole way with real children: setup makes the store, the user's code lets each chat in, and a chat in a
    linked worktree reaches the main tree's store. A codex.exe or git.exe left in the project never runs."""
    for name in ('.codex', '.sinter'):
        (tmp_path / name / 'sinter').mkdir(parents=True)
        (tmp_path / name / 'sinter' / 'installed.json').write_text('{"schema": 1, "files": {}}', encoding='utf-8')
    root, repo, tree = tmp_path / '.sinter', fresh_repo(tmp_path, monkeypatch), tmp_path / 'tree'
    link(SKILL, root / 'skills' / 'sessions')
    git(repo, '-c', 'user.name=x', '-c', 'user.email=x@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'x')
    git(repo, 'worktree', 'add', '-q', str(tree))
    assert sessions.run_setup(root, {}, None, None, False, False) == 0
    if sys.platform == 'win32':
        for name in ('git.exe', 'codex.exe'):
            shutil.copy(Path(os.environ['SYSTEMROOT']) / 'System32' / 'where.exe', repo / name)
    env = {name: value for name, value in os.environ.items() if name not in codex_server.CALLER_MARKS}
    env.update(CLAUDE_CONFIG_DIR=str(root), CODEX_HOME=str(tmp_path / '.codex'), PATH=str(Path(shutil.which('git')).parent))

    def ask(verb, options=None, tool='sessions', thread=THREAD, cwd=tree):
        refused, text = told(call(verb, options, tool, {**META, 'threadId': thread, 'sessionId': thread}),
                             lambda request: codex_server.run_child(
                                 through_run_py(tmp_path, 'server-child'), env, request), cwd)
        assert not refused, text
        return text
    monkeypatch.setattr(role_identity, 'owner_at_console', lambda *args: True)
    monkeypatch.setattr(role_identity, 'open_console', lambda: None)
    ids = []
    for thread, label, cwd in ((THREAD, 'Builder', tree), (OTHER, 'Checker', repo)):
        code = re.search('admission code ([A-Z]{6})', ask('msg join', {'label': label}, 'sessions_ask', thread, cwd))[1]
        capsys.readouterr()
        assert '.codex/sinter/run.py" sessions/sessions.py msg admit' in codex_server.members.CARRY_CODE.format(
            command=codex_server.members.script_command(root), code=code)
        assert codex_server.members.run_admit(root, {}, sessions_base.datetime.now(sessions_base.timezone.utc), code) == 0
        ids.append(re.search(r'codex-[0-9a-f]{8}', capsys.readouterr().out)[0])
    sent = ask('msg send', {'to': ids[1], 'text': 'ready\nto check', 'kind': 'question'}, 'sessions_ask')
    assert sent.startswith('Stored m1 for Checker') and 'Not rung (no codex command found)' in sent
    seen = ask('msg inbox', {'peek': True}, thread=OTHER, cwd=repo)
    assert 'from codex chat Builder' in seen and '  | to check' in seen
    assert 'not collected yet' in ask('msg sent')
    assert '  | ready' in ask('msg read', {'message': 'm1'}, thread=OTHER, cwd=repo)
    assert f'by {ids[1]}' in ask('msg sent', {'all': True})
    assert 'Builder' in ask('msg members') and 'coordinator: vacant' in ask('role show', {'role': 'coordinator'})
    assert ask('role work', {'new': 'Paint the fence'}).startswith('Made j1, your own, at intake')
    assert ask('role work', {'job': 'j1', 'stage': 'build'}) == 'j1 is at build.' and 'Paint' in ask('role work')
    assert 'Paint' not in ask('role work', thread=OTHER, cwd=repo)
    with _reading(repo) as conn:
        assert [tuple(row) for row in conn.execute('SELECT title, stage, closed_at FROM jobs')] == [('Paint the fence', 'build', None)]
    assert not (tree / sessions_base.DATABASE).exists()
    store = repo / sessions_base.DATABASE
    subprocess.run([sys.executable, '-c', KILLED, str(store)], check=True)
    assert 'Checker' in (seen := ask('msg members')) and seen.endswith(codex_server_child.UNDONE_HERE)
    monkeypatch.setattr(outside_hook_high_water, 'PROFILE_DIR', outside_hook_high_water.user_profile_dir)
    monkeypatch.setattr(outside_hook_high_water, 'PASSWD_HOME', outside_hook_high_water.passwd_home)
    real = outside_hook_high_water.high_water_root().with_name(sqlite_journal.RECOVERY_FOLDER)
    assert [sqlite_recovery.folder_of(store, place).exists() for place in (tmp_path / real.name, real)] == [True, False]
    monkeypatch.chdir(tree)
    assert sessions.run_setup(root, {}, None, None, False, False) == 0
    assert not (tree / sessions_base.DATABASE).exists()  # one of its own would split the project's messages


@pytest.fixture
def asked(acme, tmp_path, monkeypatch, capsys):
    """One request to the child in this process: (refused, text). A Claude session's id in its environment, and every
    question to the environment or the programs above for who calls fails the test."""
    put_file(tmp_path, SID_A, 'Builds.', name='Robin Fell')
    (tmp_path / 'tree').mkdir()
    (tmp_path / 'tree' / PRIVATE_NAMES).write_text('Robin Fell = the client\n', encoding='utf-8')
    with _writing(acme) as conn:
        for at, (thread, label) in enumerate(((THREAD, 'Builder'), (OTHER, 'Checker'))):
            chat = f'codex-0000000{at}'
            msg_store.insert_pending(conn, msg_store.ChatMember(
                chat, 'codex', label, codex_server.members._sha(thread), 'pending', 'c' * 64, STAMP, STAMP, None, None, None,
                None))
            msg_store.set_state(conn, chat, 'member', STAMP, 'user')
        for role in ('terrain', 'sound'):
            roles.add_member(conn, roles.Member(role, '1', 1, 'claude', None, None, 'Robin Fell', STAMP, 'session', None))
            roles.move_seat(conn, role, None, holder='1', reserved_for=None, fence_hash=None, claim_tip=None, since=STAMP)
            roles.write_note(conn, role, 1, '1', STAMP, {'moved': 'for Robin Fell'}, f'the {role} text')
        roles.add_member(conn, roles.Member('terrain', 'codex-11111111', None, 'codex', None, None, 'Builder', STAMP,
                                            'owner', None, 'codex-00000000'))

    def never(*args, **kwargs):
        pytest.fail('asked who calls')
    for module, names in ((role_identity, ('read_walk', 'resolve', 'owner_at_console', 'open_console')),
                          (sessions_user_view, ('process_walk', 'is_user_view')),
                          (sessions_directory, ('find_caller', '_terminal_only', '_markers_above')),
                          (sessions_role_outside, ('is_outside',)), (sessions_msg_ring_due, ('kick', 'spawn')),
                          (sessions_codex_gate, ('codex_caller',)), (sessions_role_codex, ('asks',))):
        for name in names:
            real = getattr(module, name)
            for each in list(sys.modules.values()):  # a module that bound the name at import asks too
                if getattr(each, '__dict__', {}).get(name) is real:
                    monkeypatch.setattr(each, name, never)
    started = subprocess.Popen

    class OnlyGit(started):
        def __init__(self, command, *args, **kwargs):
            assert Path(command[0]).stem == 'git', command
            super().__init__(command, *args, **kwargs)
    monkeypatch.setattr(subprocess, 'Popen', OnlyGit)
    capsys.readouterr()

    def ask(verb, options=None, tool='sessions', thread=THREAD, folder=tmp_path / 'tree'):
        code = codex_server_child.main(
            {'thread_hash': codex_server.members._sha(thread), 'tool': tool, 'verb': verb, 'options': options or {},
             'project': str(acme), 'folder': str(folder)},
            {'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_A})
        found = json.loads(capsys.readouterr().out)
        assert code == int(found['refused'])
        return found['refused'], found['text']
    return ask


def test_the_child_never_asks_who_calls_and_shows_the_outside_view(asked, monkeypatch):
    """A question to the environment or the programs above could answer "the user": every name and note would show."""
    rung = []
    monkeypatch.setattr(sessions_msg_ring, 'ring', lambda *args: rung.append(args[2].member_id) or 'Rung.')
    assert set(codex_server_child.FUNCTIONS) == {entry.call for entry in codex_server_table.TABLE}
    said = [asked(*given) for given in (
        ('msg send', {'to': 'codex-00000001', 'text': 'hello'}, 'sessions_ask'), ('msg sent',), ('msg members',),
        ('msg inbox', None, 'sessions', OTHER), ('msg read', {'message': 'm1'}), ('role show',),
        ('msg join', {'label': 'New'}, 'sessions_ask', 'a third'), ('role work',))]
    assert [refused for refused, _ in said] == [False] * 8 and rung == ['codex-00000001'], said
    assert not any('robin' in text.casefold() for _, text in said) and SID_A[:8] in said[2][1]
    for line in (role_verbs.S1_LIMIT, role_verbs.NO_HOOK):  # a Claude holder, and a command that chat cannot run
        assert line not in said[5][1]
    own, stranger = said[5][1], asked('role show', None, 'sessions', 'no member')[1]
    assert 'the terrain text' in own and 'the sound text' not in own and sessions_role_outside.HELD_BACK in own
    assert ' text' not in stranger and stranger.count(sessions_role_outside.NOTE_NOT_YOURS) == 2
    assert asked('msg join', {'label': 'robin fell'}, 'sessions_ask', 'no member') == (
        True, codex_server.members.LABEL_PRIVATE)
    given = codex_server.members.ChatHash('0' * 64, Path.cwd(), Path.cwd())
    with pytest.raises(sessions_base.Refusal):
        codex_server_child.run_role(Path.cwd(), SimpleNamespace(role_verb='leave', role='terrain'), {}, None, given=given)


def test_a_chat_joins_while_one_outside_claude_coordinates(asked, acme):
    """Fault: with a Codex chat in the coordinator's seat the join in the server's process fails on its held store."""
    with _writing(acme) as conn:
        roles.add_member(conn, roles.Member('coordinator', 'codex-22222222', None, 'codex', None, None, 'Checker', STAMP,
                                            'owner', None, 'codex-00000001'))
        roles.move_seat(conn, 'coordinator', None, holder='codex-22222222', reserved_for=None, fence_hash=None,
                        claim_tip=None, since=STAMP)
    refused, said = asked('msg join', {'label': 'New'}, 'sessions_ask', 'a third')
    assert not refused, said
    with _reading(acme) as conn:
        assert conn.execute("SELECT 1 FROM chat_members WHERE label = 'New'").fetchone()


CHAINS = {'a shell between': ('python', 'bash', 'codex'), 'a helper': ('python', 'codex-linux-sandbox', 'codex'),
          'another launcher': ('python', 'codex-command-runner.exe'), 'nothing above': ('python',), 'unreadable': None}


def test_take_seat_takes_what_is_offered_to_this_chat_alone(asked, acme, tmp_path, monkeypatch):
    """Faults: a chat takes a seat nobody offered it, or for a command typed in its shell; the call writes or starts
    anything beside the store and the page's roles; a private name comes along; Codex cuts the answer's middle out."""
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kwargs: pytest.fail('started a program'))
    now = sessions_base.datetime.now(sessions_base.timezone.utc)
    (acme / PRIVATE_NAMES).write_text('Mizzen\n', encoding='utf-8')
    (acme / sessions_base.AGREEMENT).parent.mkdir(parents=True, exist_ok=True)
    (acme / sessions_base.AGREEMENT).write_text(sessions.render_agreement(
        sessions._template(), 'Robin', 'sessions.py', '', sessions.render_coordinator_part('Robin', 'sessions.py')), encoding='utf-8')
    with _writing(acme) as conn:
        roles.add_member(conn, roles.Member('coordinator', '1', 1, 'claude', None, None, 'Mizzen', STAMP, 'session', None))
        roles.move_seat(conn, 'coordinator', None, holder='1', reserved_for=None, fence_hash=None, claim_tip=None, since=STAMP)

    def stands(names, pid=9):
        chain = [role_identity.Proc(pid - at, 0, name, 9 - at, '') for at, name in enumerate(names)] if names else None
        monkeypatch.setattr(role_identity, 'read_walk', lambda pid=None: chain)

    def kept():
        with _reading(acme) as conn:
            return [tuple(row) for name in ('role_bindings', 'role_members', 'role_log', 'settings')
                    for row in conn.execute(f'SELECT * FROM {name}')]

    def refused(words, **given):
        before = kept()
        is_refused, text = asked('take_seat', **{'folder': acme, **given})
        assert is_refused and words in text and kept() == before, text
    stands(('python3.12', 'Python.exe', 'codex.exe'))
    refused('No open offer')
    with _writing(acme) as conn:
        assert not isinstance(moves.offer(conn, now, to='codex-00000000', harness='codex', by='session', tip=None,
                                          facts={'dirty': 2, 'tips': 'mizzen'}, text='\n'.join(['é' * 130] * 50)), str)
    refused('No open offer', thread=OTHER)
    refused(codex_server.members.NOT_MEMBER_TOOL, thread='no member')
    refused("project's main folder", folder=tmp_path / 'tree')
    for names in CHAINS.values():
        stands(names)
        refused('itself started this tool')
    stands(('python', 'codex'), pid=2)  # the first process of a sandbox's own list
    refused('itself started this tool')
    stands(('python', 'codex'))
    page = acme / sessions_base.FILES_DIR / 'dashboard' / 'board-data.js'
    page.parent.mkdir()
    page.write_text('window.__BOARD__ = {"mod": {"writtenAt": "x"}, "board": {"roles": [], "day": 5}};', encoding='utf-8')
    files = {each for each in acme.rglob('*') if each.is_file()} | {acme / sessions_base.FILES_DIR / sessions_publish.ROLES_PATCH_LOCK}
    is_refused, text = asked('take_seat', folder=acme)
    shown = json.loads(page.read_text(encoding='utf-8').partition('=')[2].strip().rstrip(';'))
    assert [line['holder']['harness'] for line in shown['board']['roles'] if line['role'] == 'coordinator'] == ['codex'], 'a window goes by it'
    assert (shown['mod'], shown['board']['day']) == ({'writtenAt': 'x'}, 5)
    assert not is_refused and text.startswith(f"You hold the coordinator's seat of {acme.name} (revision 2).\n"), text
    assert 'you pace this project' in text and text.splitlines()[-2].endswith(' board') and 'cut here' in text
    assert 'mizzen' not in text.casefold() and sessions_coordinator_out.is_shown_whole(text) and 'dirty: 2' in text
    assert {each for each in acme.rglob('*') if each.is_file()} - files <= {
        (acme / sessions_base.DATABASE).with_name(f'sessions.db-{end}') for end in ('journal', 'wal', 'shm')}
    refused(moves.NO_OFFER)
    # What becomes of the page leaves the seat taken, and one line by its kind alone where it failed
    monkeypatch.setattr(moves, 'too_many', lambda *given: None)  # an hour's offers have a cap of their own
    note, other, whole = sessions_publish.ROLES_NOT_REFRESHED.format, tmp_path / 'board-data.js', page.read_text(encoding='utf-8')
    for at, (case, why) in enumerate((('raises', 'OSError'), ('broken', note(why='its file does not parse')), ('linked', note(why='OSError')),
                                      ('no chat list', None), ('no page', None), ('whole', None))):
        with _writing(acme) as conn:
            moves.offer(conn, now, to=f'codex-0000000{1 - at % 2}', harness='codex', by='session', tip=None, facts={}, text='')
        page.unlink(missing_ok=True)  # a link to the other page, once
        page.write_text('{' if case == 'broken' else whole, encoding='utf-8')
        with monkeypatch.context() as patched:
            if case == 'raises':
                patched.setattr(sessions_publish, 'patch_roles', lambda *given: (_ for _ in ()).throw(OSError(f'{acme}: Mizzen')))
            elif case == 'linked':  # another project's page under this one's name
                other.write_text(whole.replace('"day": 5', '"day": 6'), encoding='utf-8')
                page.unlink()
                os.link(other, page)
            elif case == 'no chat list':
                patched.setattr(sessions_role_lines, 'build_directory', lambda *given, **more: (_ for _ in ()).throw(OSError('x')))
            elif case == 'no page':
                page.unlink()
            before = page.read_text(encoding='utf-8') if page.exists() else None
            is_refused, text = asked('take_seat', thread=THREAD if at % 2 else OTHER, folder=acme)
        assert not is_refused and text.startswith("You hold the coordinator's seat"), (case, text)
        with _reading(acme) as conn:
            lines = [json.loads(row[0]) for row in conn.execute('SELECT detail FROM role_log WHERE action = ? AND revision = ?',
                                                                (sessions_seat_tool.PAGE_FAILED, 3 + at))]
        assert lines == ([{'why': why}] if why else []), case
        after = page.read_text(encoding='utf-8') if page.exists() else None
        assert (after != before) == (case in ('no chat list', 'whole')), case
    page.write_text(whole, encoding='utf-8')
    # A chat nobody let in, started by the user's press: the store cannot save, nor that the offer is over; it can
    (tmp_path / 'codex').write_bytes(b'MZ')
    program = os.path.realpath(tmp_path / 'codex')
    monkeypatch.setattr(starts, 'program_file', lambda pid: program if pid == 8 else sys.executable)
    stands(('python', 'codex', 'python'))
    commit = sessions_store.commit

    def unsaved(conn):
        failing.pop()
        if not failing:
            monkeypatch.setattr(sessions_store, 'commit', commit)
        raise sessions_store.StoreError(conn.path, 'disk full')
    for failures in (1, 2, 0):
        is_saved, failing = not failures, [True] * failures
        with _writing(acme) as conn:
            offered = moves.offer(conn, now, to='', harness='codex', by='tool', tip=None, facts={}, text='')
            moves.press(conn, offered, now)
        starts.write(starts.Start(offered.start_uuid, 'seat', os.path.realpath(acme), 7, 7, program, '', now.strftime(moves.STAMP)))
        if not is_saved:
            monkeypatch.setattr(sessions_store, 'commit', unsaved)
        is_refused, text = asked('take_seat', thread='started', folder=acme)
        if failures == 2:
            assert is_refused and moves.USED_UP not in text
            is_refused, text = asked('take_seat', thread='started', folder=acme)
        with _reading(acme) as conn:
            move, label = moves.newest(conn), starts.chat_name(offered.start_uuid)
            assert any(chat.label == label for chat in msg_store.live_members(conn)) == is_saved
        assert is_refused != is_saved and starts.was_used(offered.start_uuid), text
        if is_saved:
            assert text.startswith("You hold the coordinator's seat") and move.state == moves.DONE
        else:
            assert text.startswith(moves.USED_UP + 'The seat stayed with codex-00000000') and (
                move.why == ('' if failures == 2 else moves.CLOSED_EARLY))


def test_a_chat_in_a_linked_tree_works_its_own_jobs_and_its_roles(asked, acme, tmp_path, monkeypatch):
    """The child holds the user's rights: a job of another chat, or a private name, must stay out of its reach."""
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kwargs: pytest.fail('started a program'))  # git too
    chat, name, names = 'codex-00000000', 'Robin Fell', tmp_path / 'tree' / PRIVATE_NAMES
    sender = role_job.FROM_CHAT.format(chat=chat)

    def work(thread=THREAD, **options):
        return asked('role work', options, 'sessions', thread)
    speech = sessions_role_codex.Speech(tmp_path, acme, {}, '', codex_server.members.ChatHash('0' * 64, acme, names.parent))
    assert 'Roads' not in speech.shown('Roads')  # without the main tree's list, from the first word on
    with _writing(acme) as conn:
        theirs = job(conn, 1, 'Roads')
    refused, said = work(new='Paint the fence', note='White.')
    fence = theirs + 1
    assert not refused and said == role_job.MADE.format(
        id=fence, whose='your own', title='Paint the fence') + '\n' + role_job.IS_CURRENT
    assert not work(new='Say --done twice')[0] and not work(job=f'j{fence + 1}', current=True)[0]
    listed = names.read_bytes()
    names.write_text('', encoding='utf-8')
    assert not work(new=f'Ask {name}')[0]
    names.write_bytes(listed)  # the main tree has no list: this one alone knows the name
    assert work(new=f'Call {name}') == (True, role_job.TITLE_PRIVATE)
    refused, said = work()
    assert not refused and f'j{fence + 1} Say --done twice (current, intake)' in said and 'Roads' not in said
    assert name not in said and f'j{fence + 2} {sessions_role_outside.HELD_BACK}' in said
    for options, why in (({'job': f'j{theirs}', 'done': True}, 'not yours'), ({'job': f'j{fence + 2}'}, 'held back'),
                         ({'job': f'j{fence}', 'stage': 'build', 'done': True}, 'One change at a time: new, stage, current or done.'),
                         ({'job': f'j{fence}', 'new': 'x'}, 'new makes a job'), ({'note': 'x'}, 'note goes with new, stage')):
        refused, said = work(**options)
        assert refused and why in said and name not in said and '--' not in said, (options, said)
    outside = tmp_path / 'outside.txt'  # the child reads with the user's rights: "yes, that line is in it" is a leak
    outside.write_text('a line of it\n', encoding='utf-8')
    def fill(_, place):
        place.write_bytes(b'#' * (sessions_links.OWN_BYTES_MOST + 1))
    for make in (os.link, os.symlink, lambda _, place: os.mkfifo(place), fill):
        names.unlink()
        try:
            make(outside, names)
        except (OSError, AttributeError):  # Windows: a link needs a privilege, a pipe has no such name
            names.write_bytes(listed)
            continue
        assert work(new='Not a line of it') == work(new='a line of it') == (
            True, role_job.NO_LIST.format(why=role_job.private.LIST_UNREADABLE)), make
        assert asked('role show')[0]
    names.unlink()
    names.write_bytes(listed)
    assert 'not yours' in work(OTHER, job=f'j{fence}', done=True)[1]
    assert work(job=f'j{fence}', stage='build', current=False) == (False, f'j{fence} is at build.')
    assert not work(job=f'j{fence}', done=True, note='Dry.')[0] and not work(job=f'j{fence}', stage='review')[0]
    with _writing(acme) as conn:
        assert [tuple(row) for row in conn.execute('SELECT id, stage, closed_at FROM jobs ORDER BY id')] == [
            (theirs, 'build', None), (fence, 'review', None), (fence + 1, 'intake', None), (fence + 2, 'intake', None)]
        assert conn.execute('SELECT id FROM jobs WHERE current = 1').fetchall()[0][0] == fence + 1
        past = [row['note'] for row in sessions_store.history(conn, fence)]
        assert past.index(f'{sender}made it') < past.index(f'{sender}Dry.') < past.index(f'{sender}opened it again')
        assert conn.execute('SELECT COUNT(*) FROM role_log').fetchone()[0] == 0
        row = sessions_role_codex.link(conn, 'terrain', 'codex-11111111', chat, STAMP)
        slope, fell = job(conn, row, 'Slope'), job(conn, row, f'For {name}')
        roles.move_seat(conn, 'terrain', 1, holder=None, reserved_for='codex-11111111', fence_hash=None, claim_tip=None,
                        since=STAMP)
    command = codex_server.members.script_command(tmp_path)
    assert role_job.LEFT_GIVEN.format(jobs='2 open jobs', role='a role', were='were', again='that role') in work()[1]
    (acme / PRIVATE_NAMES).write_text('', encoding='utf-8')
    assert work()[1].count(f': {command} role claim terrain --takeover --to codex-11111111') == 1
    (acme / PRIVATE_NAMES).unlink()
    with _writing(acme) as conn:
        roles.move_seat(conn, 'terrain', 2, holder='codex-11111111', reserved_for=None, fence_hash=None, claim_tip=None,
                        since=STAMP)
    assert PRIVATE_NAMES in work(job=f'j{slope}', done=True)[1]  # a role's jobs need the main tree's list
    (acme / PRIVATE_NAMES).write_text('', encoding='utf-8')
    refused, said = work()
    assert not refused and 'terrain: 2 open jobs' in said and 'Slope' in said and name not in said and f'j{fell}' in said
    assert not work(job=f'j{slope}', done=True)[0]
    with _writing(acme) as conn:
        assert sessions_store.job(conn, slope)['closed_at'] and not sessions_store.job(conn, fell)['closed_at']
        detail = json.loads(conn.execute('SELECT detail FROM role_log ORDER BY rowid DESC').fetchone()[0])
        assert (detail['closed'], detail['proof']) == (slope, codex_server.members.SERVER)
        roles.set_row(conn, 'terrain', 'codex-11111111', None)
    refused, said = work()
    assert refused and f'{command} role claim terrain --takeover' in said and ' sessions.py' not in said


def test_a_chat_is_what_its_row_says_when_it_writes(asked, acme, monkeypatch):
    """A revoked chat's message must not be stored, though it was a member when its call began."""
    def table():
        with _reading(acme) as conn:
            return [tuple(row) for name in ('messages', 'msg_log', 'chat_members', 'jobs',
                    'sessions', 'role_log') for row in conn.execute(f'SELECT * FROM {name}')]
    before, absent = table(), codex_server.members.NOT_MEMBER_TOOL
    for verb, options, tool in (('msg inbox', {}, 'sessions'), ('msg read', {'message': 'm1'}, 'sessions'),
                                ('msg sent', {}, 'sessions'), ('msg send', SEND, 'sessions_ask'), ('role work', {}, 'sessions'),
                                ('role work', {'new': 'Paint the fence'}, 'sessions')):
        assert asked(verb, options, tool, 'no member') == (True, absent)
    assert asked('msg join', {'label': 'Again'}, 'sessions_ask')[0] and table() == before
    judged = codex_server_child.messages.sender_verbs.judge_named

    def revoked_now(*args):
        with _writing(acme) as conn:
            msg_store.set_state(conn, 'codex-00000000', 'revoked', STAMP, 'user')
        return judged(*args)
    monkeypatch.setattr(codex_server_child.messages.sender_verbs, 'judge_named', revoked_now)
    assert asked('msg send', {'to': 'codex-00000001', 'text': 'late'}, 'sessions_ask') == (True, absent)
    with _reading(acme) as conn:
        assert conn.execute('SELECT COUNT(*) FROM messages').fetchone()[0] == 0
    assert not asked('role work', {'new': 'Paint the fence'}, 'sessions', OTHER)[0]
    before, number_of = table(), role_job._job_number

    def leaves_now(*args):
        with _writing(acme) as conn:
            msg_store.set_state(conn, 'codex-00000001', 'left', STAMP, 'user')
        before[:] = table()
        return number_of(*args)
    with monkeypatch.context() as between:
        between.setattr(role_job, '_job_number', leaves_now)
        assert asked('role work', {'job': 'j1', 'done': True}, 'sessions', OTHER) == (True, absent)
    assert asked('role work', {'new': 'Late'}, 'sessions', OTHER) == (True, absent) and table() == before
    assert not asked('msg join', {'label': 'New'}, 'sessions_ask', 'a third')[0]
    before = table()
    is_refused, text = asked('role work', {'new': 'Early'}, 'sessions', 'a third')
    assert is_refused and text.startswith('waiting for admission') and text.endswith(role_job.CODE_SHOWN) and table() == before

    def broken(call):
        raise OSError('what the chat sent')
    for function, answer in ((broken, (True, 'Refused: OSError.')),
                             (lambda call: '\udc80' + 'é' * 40_000, (False, '?' + 'é' * 32_767 + codex_server_child.CUT))):
        monkeypatch.setitem(codex_server_child.FUNCTIONS, 'msg_sent', function)
        assert asked('msg sent') == answer

SWAPS = {  # where a chat's swap falls: (before the pin, after the pin, once its place is read, at the open)
    'before the pin': (1, 0, 0, 0), 'pinned through the link, back, and again': (1, 1, 1, 0), 'at the open': (0, 0, 0, 1)}


@pytest.mark.parametrize('moments', SWAPS.values(), ids=SWAPS)
def test_a_store_swapped_during_the_call_is_never_opened(asked, acme, tmp_path, monkeypatch, moments):
    """A chat owns its state folder: swapped between a look and an open, it led the server into another project's store."""
    other = project(tmp_path, 'Other')
    with _writing(other) as conn:
        conn.execute("INSERT INTO sessions (id, conversation_id, name, has_file) VALUES (1, 'other', 'Other', 1)")
    place, kept, theirs = acme / sessions_base.FILES_DIR, acme / 'kept', other / sessions_base.FILES_DIR
    refused = []

    def swap(times):
        for _ in range(times):
            if kept.exists():
                place.unlink() if place.is_symlink() else place.rmdir()
                kept.rename(place)
                continue
            try:
                place.rename(kept)
            except PermissionError:  # Windows: held
                refused.append(True)
                return
            link(theirs, place)

    def around(owner, name, before, after=0):
        real = getattr(owner, name)

        def called(*args, **named):
            swap(before)
            try:
                return real(*args, **named)
            finally:
                swap(after)
        monkeypatch.setattr(owner, name, called)
    at_pin, pinned, placed, at_open = moments
    around(codex_server_store, 'store_problem', 0, at_pin)
    around(codex_server_store, '_own_path', pinned, placed)
    around(sqlite3, 'connect', at_open)
    before = {each.name: each.read_bytes() for each in theirs.iterdir()}
    is_refused, text = asked('msg join', {'label': 'New'}, 'sessions_ask', 'a third')
    assert {each.name: each.read_bytes() for each in theirs.iterdir()} == before
    if sys.platform == 'win32' and at_open:
        assert refused and not is_refused  # nothing moved: it wrote in its own store
    else:
        assert is_refused and 'is a link' in text, text


def test_the_other_programs_read_and_write_after_the_child(asked, acme, monkeypatch):
    """The child leaves an empty journal: a store no hook and no session can open after it is a lost store."""
    journal = (acme / sessions_base.DATABASE).with_name('sessions.db-journal')
    assert not asked('msg join', {'label': 'New'}, 'sessions_ask', 'a third')[0] and journal.stat().st_size == 0
    with _reading(acme) as conn:
        assert conn.execute("SELECT COUNT(*) FROM chat_members WHERE label = 'New'").fetchone()[0] == 1
    with _writing(acme) as conn:
        conn.execute("UPDATE chat_members SET label = 'Newer' WHERE label = 'New'")
        monkeypatch.setattr(sessions_store, 'BUSY_SECONDS', 0)
        assert asked('msg members') == (True, codex_server_child.BUSY)
        conn.execute('PRAGMA user_version = 24')
    beside = sorted(each.name for each in journal.parent.iterdir())
    is_refused, text = asked('msg members')
    assert is_refused and 'another version of Sinter' in text and text.endswith(' role show')
    assert sorted(each.name for each in journal.parent.iterdir()) == beside  # no upgrade, no copy


KILLED = """
import os, sqlite3, sys
conn = sqlite3.connect(sys.argv[1], isolation_level=None)
conn.execute('PRAGMA cache_size = 1')
conn.execute('PRAGMA cache_spill = 1')
conn.execute('BEGIN IMMEDIATE')
conn.execute('DELETE FROM chat_members')
conn.execute('CREATE TABLE spilled (x)')
conn.execute('INSERT INTO spilled VALUES (zeroblob(400000))')
os._exit(0)
"""


@pytest.mark.parametrize('kind', ['from elsewhere', "a stopped writer's", 'that cannot be undone'])
def test_a_journal_beside_the_held_store_is_judged_before_any_statement(asked, acme, tmp_path, monkeypatch, kind):
    """The tool runs with the user's rights: a journal Sinter did not write must be left alone, a stopped writer's undone,
    or a project with Codex chats alone stays shut."""
    database = acme / sessions_base.DATABASE
    journal, other = database.with_name('sessions.db-journal'), tmp_path / 'made-up.txt'
    other.write_text('kept', encoding='utf-8')
    monkeypatch.setattr(subprocess, 'Popen', subprocess.Popen.__mro__[1])  # `asked` lets only git start
    if kind == 'from elsewhere':
        name, pages = os.fsencode(other), database.stat().st_size // 4096
        head = sqlite_journal.CLOSING_MARK + struct.pack('>5I', 0, 1, pages, 512, 4096)  # whole: SQLite deletes what it names
        journal.write_bytes(head.ljust(512, b'\0') + struct.pack('>I', 0x40000000 // 4096 + 1) + name
                            + struct.pack('>2I', len(name), sum(name)) + sqlite_journal.CLOSING_MARK)
    else:
        subprocess.run([sys.executable, '-c', KILLED, str(database)], check=True)
        assert journal.stat().st_size
    if kind == 'that cannot be undone':
        monkeypatch.setattr(sqlite_journal, '_recovery', lambda *args: [sys.executable, '-c', 'pass'])
    before = database.read_bytes(), journal.read_bytes()
    is_refused, text = asked('msg members')
    if kind == "a stopped writer's":
        assert not is_refused and 'Checker' in text and journal.stat().st_size == 0
        assert text.endswith(codex_server_child.UNDONE_HERE) and str(tmp_path) not in text
    else:
        assert is_refused and (database.read_bytes(), journal.read_bytes()) == before and str(acme) not in text
        assert ('did not write sessions.db-journal' if kind == 'from elsewhere' else ' role show') in text
    assert other.read_text(encoding='utf-8') == 'kept'


READER = """
import sqlite3, sys, time
conn = sqlite3.connect(sys.argv[1], isolation_level=None)
conn.execute('BEGIN')
conn.execute('SELECT * FROM chat_members').fetchall()
print('reads', flush=True)
time.sleep(1.2)
"""


def test_a_call_waits_for_another_programs_read(asked, acme, monkeypatch):
    """Two other programs share the store: a reader of a second made the tool say that the project's folder is a link."""
    assert not asked('msg join', {'label': 'New'}, 'sessions_ask', 'a third')[0]  # it leaves an empty journal
    monkeypatch.setattr(subprocess, 'Popen', subprocess.Popen.__mro__[1])  # `asked` lets only git start
    with subprocess.Popen([sys.executable, '-c', READER, str(acme / sessions_base.DATABASE)], stdout=subprocess.PIPE) as reader:
        assert reader.stdout.readline().strip() == b'reads'
        is_refused, text = asked('msg members')
    assert not is_refused and 'Checker' in text, text


def test_the_held_store_keeps_its_lock_and_is_let_go_last(asked, acme, monkeypatch):
    """Elsewhere than Windows, closing any descriptor of a file drops the process's locks on it: a second writer beside
    the first damages the store."""
    def shut_out():
        return subprocess.run([sys.executable, '-c', 'import sqlite3, sys; sqlite3.connect(sys.argv[1], timeout=0)'
                               '.execute("BEGIN IMMEDIATE")', str(acme / sessions_base.DATABASE)], capture_output=True)
    closed, close = [], os.close
    monkeypatch.setattr(subprocess, 'Popen', subprocess.Popen.__mro__[1])  # `asked` lets only git start
    with codex_server_store.held(acme, tmp := acme / 'root'):
        keeper, pin = sessions_store.HELD, sessions_store.HELD.pin
        monkeypatch.setattr(os, 'close', lambda number: (
            closed.append(any(conn.live for conn in keeper.opened)) if number == pin else None, close(number))[1])
        with _writing(acme):
            for _ in range(2):  # the second one gets the descriptor SQLite kept
                with _reading(acme) as conn:
                    assert conn.execute('SELECT COUNT(*) FROM chat_members').fetchone()[0] == 2
            assert b'locked' in shut_out().stderr
        left = sessions_store.connect(acme / sessions_base.DATABASE)
        with pytest.raises(sessions_base.Refusal):
            sessions_store.connect(tmp / 'sessions.db')
    assert closed == [False] and not left.live and sessions_store.HELD is None and shut_out().returncode == 0

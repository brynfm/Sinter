"""harness/antigravity/ag_hook.py, the pull-only board hook (spec D5): briefing once per name, notify once per key, the
cleared-work hint, busy from Stop; read-only database, one state file per chat, fail open. Databases are built by the
real sessions code in pytest temp roots only (home, config and the chat state folder all temp)."""
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK_PATH = ROOT / 'harness' / 'antigravity' / 'ag_hook.py'
CORE_PATH = ROOT / 'skills' / 'sessions' / 'skill' / 'outside_hook_core.py'
PATHS_PATH = CORE_PATH.with_name('outside_hook_paths.py')
_spec = importlib.util.spec_from_file_location('ag_hook', HOOK_PATH)
ag_hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ag_hook)
core = ag_hook.core  # outside_hook_core, the shared rules the hook imports (j361)

sys.path.insert(0, str(ROOT / 'skills' / 'sessions' / 'skill'))
import sessions  # noqa: E402
import sessions_ag  # noqa: E402
import sessions_ag_rows  # noqa: E402
import sessions_base  # noqa: E402
import sessions_bridge  # noqa: E402
import sessions_directory  # noqa: E402
import sessions_files  # noqa: E402
import outside_hook_paths  # noqa: E402
import sessions_go  # noqa: E402
import sessions_pi_land  # noqa: E402
import sessions_setup  # noqa: E402
import sessions_store as store  # noqa: E402

NOW = datetime(2026, 10, 6, 20, 0, tzinfo=timezone.utc)
STAMP = '2026-10-06T20:00:00Z'
SID_C = '2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc'  # the coordinator's conversation
START = 134357832219800188
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANTED = '2026-10-06T19:30:00Z'
ROLE, NAME = 'orchestrator', 'antigravity:orchestrator'
OTHER_ROLE, OTHER = 'builder', 'antigravity:builder'
CHAT_A = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
ROW_A = 'ag-' + CHAT_A
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
EVENTS = ('SessionStart', 'PreInvocation', 'PostInvocation', 'PreToolUse', 'PostToolUse', 'Stop')
BACKSLASH = chr(92)


# -- the world: a coordinated project, its database made by the sessions code --------------------------------------

def folder_of(tmp_path):
    return tmp_path / 'work' / 'Acme'


def state_root(tmp_path):
    return tmp_path / 'ag-state'


def own_prefix(tmp_path):
    return tmp_path / 'plugin' / 'scripts' / 'ag-command.json'


def chat_file(tmp_path, chat=CHAT_A):
    return state_root(tmp_path) / 'chats' / f'{sessions_ag.row_id(chat)}.json'


def database(tmp_path):
    return folder_of(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Acme: its agreement with the coordinator section, the coordinator's record (day open), two Antigravity names on
    the outside list; the hook's prefix file in a temp plugin folder. Home is the temp folder: no walk leaves it."""
    for name in ('HOME', 'USERPROFILE'):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv('GIT_CEILING_DIRECTORIES', str(tmp_path.parent))
    monkeypatch.setenv('SINTER_ACCOUNTS', str(tmp_path / 'accounts.json'))
    monkeypatch.setenv('SINTER_TESTS_DIR', str(tmp_path / 'tests-record'))
    monkeypatch.setattr(sessions_directory, '_process_rows', list)
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: set())  # pytest may run under Claude Code
    monkeypatch.setattr(sessions_setup, 'managed_folders', lambda: [])
    folder = folder_of(tmp_path)
    agreement = folder / '.claude' / 'rules' / 'sessions.md'
    agreement.parent.mkdir(parents=True)
    agreement.write_text(sessions.render_agreement(sessions._template(), 'Robin', 'sessions.py', '',
                                                   sessions.render_coordinator_part('Robin', 'sessions.py')),
                         encoding='utf-8')
    monkeypatch.chdir(folder)
    sessions.write_coordinator(folder, {'holder': SID_C, 'holderPid': 102, 'holderProcStart': str(START + 102),
                                        'since': '2026-10-06T08:00:00Z', 'day': DAY, 'grants': {}}, STAMP)
    with sessions._writing(folder) as conn:
        for name in (NAME, OTHER):
            store.add_external(conn, name, STAMP)
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', tmp_path / 'skill-copy' / 'ag-command.json')  # join's: absent
    write_prefix(own_prefix(tmp_path), PREFIX)
    return folder


@pytest.fixture
def joined(board, tmp_path):
    assert ag(tmp_path, 'join', '--role', ROLE) == 0
    return board


def write_prefix(path, prefix):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'prefix': prefix}), encoding='utf-8')


def ag(tmp_path, *argv, chat=CHAT_A):
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'SINTER_AG_STATE': str(state_root(tmp_path)),
           'ANTIGRAVITY_CONVERSATION_ID': chat}
    return sessions.main(['ag', *argv], env, NOW)


def hook_env(tmp_path, chat=CHAT_A):
    return {'SINTER_AG_STATE': str(state_root(tmp_path)), 'ANTIGRAVITY_CONVERSATION_ID': chat,
            'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')}


def payload(tmp_path, event='PreInvocation', chat=CHAT_A, **extra):
    folder = str(folder_of(tmp_path))
    return {'hookEventName': event, 'conversationId': chat, 'workspacePaths': [folder], 'cwd': folder, **extra}


def call(tmp_path, event='PreInvocation', chat=CHAT_A, now=NOW, prefix_file=None, **extra):
    return ag_hook.reply(event, payload(tmp_path, event, chat, **extra), hook_env(tmp_path, chat), tmp_path, now,
                         prefix_file or own_prefix(tmp_path))


def shown(out):
    """The one injected message's text."""
    return json.loads(out)['injectSteps'][0]['systemMessage']['systemMessage']


def state(tmp_path, chat=CHAT_A):
    return json.loads(chat_file(tmp_path, chat).read_text(encoding='utf-8'))


def message(folder, text='Check the hull.'):
    with sessions._writing(folder) as conn:
        return store.post_outbox(conn, NAME, SID_C, 'terrain', text, STAMP)


def job(folder, title, chat=CHAT_A):
    with sessions._writing(folder) as conn:
        return store.new_job(conn, store.key_of(conn, sessions_ag.row_id(chat)), title, 'intake', STAMP, 'command',
                             False)


def grant(folder, count, tasks, **day):
    data = dict(sessions.load_coordinator(folder).data)
    data['grants'] = {ROW_A: {'name': NAME, 'count': count, 'tasks': tasks, 'granted': GRANTED, 'pid': None,
                              'procStart': None}}
    data['day'] = {**DAY, **day}
    sessions.write_coordinator(folder, data, STAMP)


def bind(folder, conversation, name):
    """A row holding `name`, written as join writes it (join itself takes no id the caller check refuses)."""
    row = sessions_ag.row_id(conversation)
    with sessions._writing(folder) as conn:
        store.write_session(conn, {**sessions_files._payload(None, row), 'name': name, 'cwd': str(folder),
                                   'updatedAt': STAMP}, STAMP)


def new_line(count):
    return f'Sinter: {count} new for you: run `{PREFIX} ag inbox`'


def work_line(number):
    return f'Sinter: work cleared: run `{PREFIX} ag go --entry j{number}`'


def tree(top, skip=None):
    """Every folder and file under `top` (but `skip`): a file's bytes' size and its mtime (B5-M9: folders too)."""
    found = {}
    for dirpath, folders, files in os.walk(top):
        if skip is not None and Path(dirpath).resolve().is_relative_to(skip.resolve()):
            continue
        found.update((str(Path(dirpath) / name), 'folder') for name in folders
                     if skip is None or not (Path(dirpath) / name).resolve().is_relative_to(skip.resolve()))
        for name in files:
            path = Path(dirpath) / name
            info = path.stat()
            found[str(path)] = (info.st_size, info.st_mtime_ns)
    return found


# -- bound chats only ------------------------------------------------------------------------------------------------

def test_unbound_prints_nothing_writes_nothing(board, tmp_path):
    message(board)
    for event in EVENTS:
        assert call(tmp_path, event) == ''
    assert not chat_file(tmp_path).exists()
    assert not chat_file(tmp_path).with_name(chat_file(tmp_path).name + '.lock').exists()


def test_left_chat_is_unbound(joined, tmp_path):
    assert ag(tmp_path, 'leave') == 0
    assert call(tmp_path) == ''
    assert not chat_file(tmp_path).exists()


def test_session_start_prints_nothing(joined, tmp_path):
    assert call(tmp_path, 'SessionStart') == ''
    assert not chat_file(tmp_path).exists()


def test_briefing_once_per_name(joined, tmp_path):
    text = shown(call(tmp_path))
    assert NAME in text and f'{PREFIX} ag inbox' in text and sessions_ag.MAIN_THREAD_ONLY in text
    assert call(tmp_path) == ''
    assert ag(tmp_path, 'leave') == 0
    assert ag(tmp_path, 'join', '--role', OTHER_ROLE) == 0
    text = shown(call(tmp_path))
    assert OTHER in text and f'{PREFIX} ag inbox' in text


def test_notify_once_per_key(joined, tmp_path):
    call(tmp_path)  # the briefing
    message(joined)
    job(joined, 'Map the hull')
    assert shown(call(tmp_path)) == new_line(2)
    assert call(tmp_path) == ''
    message(joined, 'One more thing.')
    assert shown(call(tmp_path)) == new_line(1)
    assert call(tmp_path) == ''


def test_work_cleared_per_job(joined, tmp_path):
    call(tmp_path)
    first, second = job(joined, 'Map the hull'), job(joined, 'Paint the hull')
    assert 'work cleared' not in shown(call(tmp_path))  # no grant: the two jobs are new, nothing cleared
    grant(joined, 2, f'j{first} j{second}')
    assert shown(call(tmp_path)) == work_line(first)
    assert call(tmp_path) == ''
    assert ag(tmp_path, 'go', '--entry', f'j{first}') == 0
    assert shown(call(tmp_path)) == work_line(second)
    assert call(tmp_path) == ''
    assert ag(tmp_path, 'go', '--entry', f'j{second}') == 0
    assert call(tmp_path) == ''


def test_work_cleared_without_named_jobs_takes_the_oldest(joined, tmp_path):
    call(tmp_path)
    first, _ = job(joined, 'Map the hull'), job(joined, 'Paint the hull')
    call(tmp_path)
    grant(joined, 1, 'one job (jobs list empty)')
    assert shown(call(tmp_path)) == work_line(first)


def test_work_line_waits_out_a_pause(joined, tmp_path):
    """Ruling (report): go stops on a paused day, so the hint waits for the pause to lapse instead of being spent."""
    call(tmp_path)
    first = job(joined, 'Map the hull')
    call(tmp_path)
    grant(joined, 1, f'j{first}', pausedUntil='2026-10-06T21:00:00Z', pauseReason='usage')
    assert call(tmp_path) == ''
    assert shown(call(tmp_path, now=NOW + timedelta(hours=2))) == work_line(first)


def test_work_needs_an_open_day(joined, tmp_path):
    call(tmp_path)
    first = job(joined, 'Map the hull')
    call(tmp_path)
    grant(joined, 1, f'j{first}', closed='2026-10-06T19:00:00Z')
    assert call(tmp_path) == ''


def test_output_shape(joined, tmp_path):
    data = json.loads(call(tmp_path))
    assert list(data) == ['injectSteps'] and len(data['injectSteps']) == 1
    step = data['injectSteps'][0]
    assert list(step) == ['systemMessage'] and list(step['systemMessage']) == ['systemMessage']
    assert isinstance(step['systemMessage']['systemMessage'], str)


def test_stop_idle_clears_busy(joined, tmp_path):
    call(tmp_path)
    assert state(tmp_path)['busy'] is True and state(tmp_path)['seenAt'] == STAMP
    later = NOW + timedelta(minutes=5)
    assert call(tmp_path, 'Stop', now=later, fullyIdle=False) == ''
    assert state(tmp_path)['busy'] is True
    assert call(tmp_path, 'Stop', now=later, fullyIdle=True) == ''
    assert state(tmp_path)['busy'] is False and state(tmp_path)['seenAt'] == '2026-10-06T20:05:00Z'
    assert state(tmp_path)['project'] == str(joined)


def test_claude_side_reader_reads_the_chat_file(joined, tmp_path):
    call(tmp_path)
    found = sessions_ag_rows.chat_state(state_root(tmp_path), ROW_A, joined)
    assert (found.project, found.seen_at, found.busy) == (str(joined), STAMP, True)


# -- fail open ---------------------------------------------------------------------------------------------------------

def within(limit, action, tries=10):
    """One call of `action` ends under `limit` seconds: load only slows a call, a wait of the hook's own is in each."""
    took = []
    while len(took) < tries:
        started = time.monotonic()
        action()
        took.append(time.monotonic() - started)
        if took[-1] < limit:
            return
    raise AssertionError(took)


def database_waits(monkeypatch):
    """The seconds each database open may wait for a writer, as the hook asks for them."""
    waits, real = [], sqlite3.connect

    def connect(*args, **kwargs):
        waits.append(kwargs.get('timeout', 5.0))  # sqlite3's own default
        return real(*args, **kwargs)

    monkeypatch.setattr(sqlite3, 'connect', connect)
    return waits


def test_locked_database_fails_open(joined, tmp_path, monkeypatch):
    call(tmp_path)
    message(joined)
    before = state(tmp_path)['notified']
    other = sqlite3.connect(database(tmp_path), isolation_level=None)
    try:
        other.execute('BEGIN EXCLUSIVE')
        waits, said = database_waits(monkeypatch), []
        within(2, lambda: said.append(call(tmp_path)))
        assert set(said) == {''} and waits == [core.DB_TIMEOUT_S] * len(said)
        assert state(tmp_path)['notified'] == before
    finally:
        other.execute('ROLLBACK')
        other.close()
    assert shown(call(tmp_path)) == new_line(1)


def test_held_state_lock_fails_open(joined, tmp_path):
    call(tmp_path)
    message(joined)
    before = state(tmp_path)['notified']
    lock = chat_file(tmp_path).with_name(chat_file(tmp_path).name + '.lock')
    lock.write_text('', encoding='utf-8')
    said = []
    within(core.LOCK_WAIT_S + 0.5, lambda: said.append(call(tmp_path)))
    assert set(said) == {''}
    assert state(tmp_path)['notified'] == before
    lock.unlink()
    assert shown(call(tmp_path)) == new_line(1)
    message(joined, 'Again.')
    lock.write_text('', encoding='utf-8')
    old = time.time() - core.LOCK_STALE_S - 5
    os.utime(lock, (old, old))
    assert shown(call(tmp_path)) == new_line(1)  # a lock that old was left by a killed hook: taken
    assert not lock.exists()


def test_two_processes_one_key(joined, tmp_path):
    call(tmp_path)
    message(joined)
    scripts = tmp_path / 'plugin-copy' / 'scripts'
    scripts.mkdir(parents=True)
    script = scripts / 'ag_hook.py'
    shutil.copyfile(HOOK_PATH, script)
    for shared in (CORE_PATH, PATHS_PATH):  # the install ships both beside the hook
        shutil.copyfile(shared, scripts / shared.name)
    write_prefix(scripts / 'ag-command.json', PREFIX)
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path), 'PYTHONDONTWRITEBYTECODE': '1',
           **hook_env(tmp_path)}
    data = json.dumps(payload(tmp_path)).encode('utf-8')
    runs = [subprocess.Popen([sys.executable, str(script), 'PreInvocation'], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(joined))
            for _ in range(2)]
    for run in runs:  # both fed before either is read: they run at once
        run.stdin.write(data)
        run.stdin.close()
    outs = []
    for run in runs:
        outs.append(run.stdout.read().decode('utf-8'))
        run.stdout.close()
        run.stderr.close()
        assert run.wait(timeout=60) == 0
    assert sorted(outs, key=len)[0] == ''
    assert shown(sorted(outs, key=len)[1]) == new_line(1)


def test_replace_retried(joined, tmp_path, monkeypatch):
    real, refused = os.replace, []

    def once(source, target):
        if not refused:
            refused.append(target)
            raise PermissionError(5, 'Access is denied')
        return real(source, target)

    monkeypatch.setattr(ag_hook.os, 'replace', once)
    assert NAME in shown(call(tmp_path))
    assert refused and f'briefing:{NAME}' in state(tmp_path)['notified']
    assert not chat_file(tmp_path).with_name(chat_file(tmp_path).name + '.tmp').exists()


def test_chat_file_other_project_reset(joined, tmp_path):
    path = chat_file(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'project': str(tmp_path / 'work' / 'Other'), 'seenAt': STAMP, 'busy': True,
                                'notified': [f'briefing:{NAME}']}), encoding='utf-8')
    assert NAME in shown(call(tmp_path))
    assert state(tmp_path)['project'] == str(joined)


def test_reads_in_one_transaction(joined, tmp_path, monkeypatch):
    call(tmp_path)
    first = job(joined, 'Map the hull')
    message(joined)
    grant(joined, 1, f'j{first}')
    real, statements, connections = sqlite3.connect, [], []

    def traced(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        connections.append(args)
        return conn

    monkeypatch.setattr(ag_hook.sqlite3, 'connect', traced)
    assert work_line(first) in shown(call(tmp_path))
    assert len(connections) == 1 and 'mode=ro' in str(connections[0][0])
    words = [statement.split()[0].upper() for statement in statements]
    assert words[0] == 'BEGIN' and words.count('BEGIN') == 1
    assert 'SELECT' in words and words.index('SELECT') > 0
    assert words[-1] in ('ROLLBACK', 'COMMIT')
    assert not {'INSERT', 'UPDATE', 'DELETE', 'CREATE', 'REPLACE'} & set(words)


def test_schema_mismatch_fails_open(joined, tmp_path):
    other = sqlite3.connect(database(tmp_path))
    other.execute(f'PRAGMA user_version = {core.SCHEMA_EXPECTED + 1}')
    other.commit()
    other.close()
    assert call(tmp_path) == ''
    assert not chat_file(tmp_path).exists()


def test_no_sqlite_write(joined, tmp_path):
    message(joined)
    job(joined, 'Map the hull')
    folder = database(tmp_path).parent
    before = (database(tmp_path).read_bytes(), database(tmp_path).stat().st_mtime_ns, sorted(os.listdir(folder)))
    for event in EVENTS:
        call(tmp_path, event, fullyIdle=True)
    after = (database(tmp_path).read_bytes(), database(tmp_path).stat().st_mtime_ns, sorted(os.listdir(folder)))
    assert after == before


def test_hook_writes_only_ag_state(joined, tmp_path):
    message(joined)
    (tmp_path / 'config' / 'skills' / 'sessions').mkdir(parents=True)
    before = tree(tmp_path, skip=state_root(tmp_path))
    for event in EVENTS:
        call(tmp_path, event, fullyIdle=True)
    assert tree(tmp_path, skip=state_root(tmp_path)) == before
    assert chat_file(tmp_path).is_file()


def test_prefix_from_own_copy(joined, tmp_path):
    assert f'{PREFIX} ag inbox' in shown(call(tmp_path))
    message(joined)
    missing = tmp_path / 'no-plugin' / 'ag-command.json'
    write_prefix(tmp_path / 'config' / 'skills' / 'sessions' / 'ag-command.json', 'python claude-tree.py')
    assert call(tmp_path, prefix_file=missing) == ''
    assert 'message:' not in ' '.join(state(tmp_path)['notified'])  # nothing shown: nothing marked
    assert shown(call(tmp_path)) == new_line(1)


def test_odd_ids_stay_in_chats(board, tmp_path):
    odd = ['../../x', 'a' + BACKSLASH + 'b', 'x' * 300]
    for number, chat in enumerate(odd):
        bind(board, chat, f'antigravity:odd{number}')
        assert f'antigravity:odd{number}' in shown(call(tmp_path, chat=chat))
    chats = state_root(tmp_path) / 'chats'
    files = [Path(dirpath) / name for dirpath, _, names in os.walk(state_root(tmp_path)) for name in names]
    assert sorted(path.name for path in files) == sorted(f'{ag_hook.row_id(chat)}.json' for chat in odd)
    assert all(path.parent == chats for path in files)
    assert not (tmp_path / 'x').exists() and not (tmp_path / 'work' / 'x').exists()


def test_copies_equal(tmp_path, monkeypatch):
    for name in ('HOME', 'USERPROFILE'):
        monkeypatch.setenv(name, str(tmp_path))
    assert core.SCHEMA_EXPECTED == store.SCHEMA_VERSION
    samples = [CHAT_A, '../../x', 'a' + BACKSLASH + 'b', 'x' * 300, 'x' * 61, 'x' * 62, 'ab_c', 'caf' + chr(233)]
    assert [ag_hook.row_id(each) for each in samples] == [sessions_ag.row_id(each) for each in samples]
    for env in ({}, {'SINTER_AG_STATE': str(tmp_path / 'moved')}):
        assert ag_hook.ag_state_dir(env, Path.home()) == sessions_ag_rows.ag_state_dir(env)
    project = tmp_path / 'work' / 'Acme'
    (project / '.claude' / 'rules').mkdir(parents=True)
    (project / '.claude' / 'rules' / 'sessions.md').write_text('x', encoding='utf-8')
    (project / 'src' / 'deep').mkdir(parents=True)
    (project / 'repo' / '.git').mkdir(parents=True)
    (project / 'repo' / 'lib').mkdir()
    (tmp_path / 'loose' / 'inner').mkdir(parents=True)
    for folder in (project, project / 'src' / 'deep', project / 'repo' / 'lib', tmp_path / 'loose' / 'inner',
                   tmp_path):
        assert ag_hook.project_walk(folder, Path.home()) == sessions_files.project_root(folder)
    assert ag_hook.AGREEMENT == sessions_base.AGREEMENT and core.DATABASE == sessions_base.DATABASE
    assert ag_hook.MAIN_THREAD_ONLY == sessions_ag.MAIN_THREAD_ONLY and core.AG_HARNESS == sessions_ag.HARNESS
    assert ag_hook.STATE_ENV == sessions_ag_rows.STATE_ENV and core.STAMP_FORMAT == sessions_base.STAMP_FORMAT
    assert core.GRANTED_JOB.pattern == sessions_go.GRANTED_JOB.pattern
    assert core.SESSION_ID.pattern == sessions_base.SESSION_ID.pattern
    assert core._VISIBLE_JOB == store._VISIBLE_JOB.replace('jobs.', '')


FOLLOWS = {os: ('stat', 'open', 'scandir', 'listdir'), os.path: ('realpath', 'isfile', 'isdir', 'exists'),
           Path: ('is_file', 'is_dir', 'exists', 'open', 'read_text')}


def linked_to_another_host(monkeypatch, *links: Path) -> list[str]:
    """`links` read as links to a share of another host (made up at `readlink`: making one needs a right Windows may not
    give); returns the list that names each later call reaching one."""
    asked, where = [], [os.path.normcase(str(link)) for link in links]

    def plain(path) -> str:
        return os.path.normcase(os.path.abspath(str(path).removeprefix(chr(92) * 2 + '?' + chr(92))))

    def text_of(path, **_how):
        if plain(path) in where:
            return '//host.invalid/share/x'
        raise OSError(str(path))

    def watched(real, below_only=False):
        def call(path='.', *args, **kwargs):
            if not isinstance(path, int) and any(
                    (plain(path) + ('' if below_only else os.sep)).startswith(link + os.sep) for link in where):
                asked.append(f'{real.__name__} {path}')
            return real(path, *args, **kwargs)
        return call
    monkeypatch.setattr(os, 'readlink', text_of)
    for owner, names in FOLLOWS.items():
        for name in names:
            monkeypatch.setattr(owner, name, watched(getattr(owner, name)))
    for owner, name in ((os, 'lstat'), (os.path, 'lexists')):  # these look at the link, not behind it
        monkeypatch.setattr(owner, name, watched(getattr(owner, name), below_only=True))
    return asked


@pytest.mark.parametrize('link', ['.claude', '.claude/rules/sessions.md', '.claude/session-roles',
                                  *('.claude/session-roles/' + store.DB_NAME + end for end in ('', '-journal', '-wal', '-shm'))])
def test_nothing_behind_a_link_to_another_host_is_asked(joined, tmp_path, monkeypatch, link):
    """Fault: a project from an archive gets the user's Windows login sent to a host of its choice at a chat's start."""
    asked = linked_to_another_host(monkeypatch, joined / link)
    monkeypatch.setattr(core, 'snapshot', lambda *_: asked.append('the database'))  # what SQLite opens is not watched
    write = {'name': 'write_file', 'args': {'Path': str(joined / '.claude' / 'settings.json')}}
    assert (call(tmp_path), call(tmp_path, 'PreToolUse', toolCall=write), asked) == ('', '', [])


def test_a_cwd_that_is_such_a_link_is_not_priced(joined, monkeypatch):
    (joined / 'far').mkdir()
    assert ag_hook._budget_cwd({'cwd': str(joined / 'far')}, joined) == joined / 'far'
    asked = linked_to_another_host(monkeypatch, joined / 'far')
    assert (ag_hook._budget_cwd({'cwd': str(joined / 'far')}, joined), asked) == (joined, [])


def test_each_look_at_a_link_is_told_which_folder_the_chat_works_in(joined, tmp_path, monkeypatch):
    """Fault: a project on a share the user opened loses the board."""
    told = []
    monkeypatch.setattr(ag_hook.path_rules, 'leads_to_network', lambda path, opened=None: told.append(str(opened)))
    assert NAME in shown(call(tmp_path))
    assert len(told) >= 3 and set(told) == {str(joined)}


def test_notified_keeps_pending_then_newest(monkeypatch):
    monkeypatch.setattr(core, 'NOTIFIED_MAX', 3)
    assert core.kept_keys(['a', 'b', 'c', 'd', 'e'], {'a'}) == ['a', 'd', 'e']
    assert core.kept_keys(['a', 'b', 'a'], set()) == ['a', 'b']


def test_project_of_skips_a_workspace_without_the_agreement(board, tmp_path):
    loose = tmp_path / 'loose'
    loose.mkdir()
    found = {'workspacePaths': [str(loose), str(board / 'src')], 'cwd': str(loose)}
    assert ag_hook.project_of(found, tmp_path) == board
    assert ag_hook.project_of({'workspacePaths': [str(loose)], 'cwd': str(board)}, tmp_path) == board
    assert ag_hook.project_of({'workspacePaths': [str(loose)]}, tmp_path) is None
    assert ag_hook.project_of({'workspacePaths': 'nonsense', 'cwd': 7}, tmp_path) is None


def test_error_prints_nothing(joined, tmp_path, monkeypatch):
    def run(raw, argv=('ag_hook.py', 'PreInvocation')):
        out = io.StringIO()
        assert ag_hook.main(list(argv), raw, hook_env(tmp_path), out, tmp_path, lambda: NOW) == 0
        return out.getvalue()

    good = json.dumps(payload(tmp_path))
    assert run('not json{') == '' and run('[1, 2]') == '' and run('') == ''
    monkeypatch.setattr(ag_hook, 'PREFIX_FILE', tmp_path / 'missing' / 'ag-command.json')
    assert run(good) == ''
    monkeypatch.setattr(ag_hook, 'PREFIX_FILE', own_prefix(tmp_path))
    path = chat_file(tmp_path)
    assert f'briefing:{NAME}' not in state(tmp_path)['notified']  # no prefix: heartbeat only, nothing marked
    path.unlink()
    path.mkdir()  # a folder where the chat file goes: unreadable
    assert run(good) == ''
    path.rmdir()
    assert NAME in shown(run(good))  # the event from argv, the rest from stdin

    def broken(*args, **kwargs):
        raise RuntimeError('boom')

    monkeypatch.setattr(ag_hook, 'reply', broken)
    assert run(good) == ''


def test_event_from_payload_when_argv_has_none(joined, tmp_path, monkeypatch):
    monkeypatch.setattr(ag_hook, 'PREFIX_FILE', own_prefix(tmp_path))
    out = io.StringIO()
    assert ag_hook.main(['ag_hook.py'], json.dumps(payload(tmp_path)), hook_env(tmp_path), out, tmp_path,
                        lambda: NOW) == 0
    assert NAME in shown(out.getvalue())


def test_broken_stdout_marks_nothing(joined, tmp_path, monkeypatch):
    class Broken(io.StringIO):
        def write(self, text):
            raise OSError('pipe closed')

    monkeypatch.setattr(ag_hook, 'PREFIX_FILE', own_prefix(tmp_path))
    assert ag_hook.main(['ag_hook.py', 'PreInvocation'], json.dumps(payload(tmp_path)), hook_env(tmp_path), Broken(),
                        tmp_path, lambda: NOW) == 0
    assert NAME in shown(call(tmp_path))  # the briefing comes again: it never reached the chat


# -- protected paths (D7): a bound chat's file-write tool never lands on a protected name in the project --------------

WIN_ROOT = 'C:/work/Acme'
POSIX_ROOT = '/work/Acme'


def win(text):
    """A Windows path from a `/`-written one (no backslash literal in this file)."""
    return text.replace('/', BACKSLASH)


def tool_payload(tmp_path, target, tool='write_file', chat=CHAT_A, args=None):
    """PreToolUse as Antigravity sends it (L1): toolCall name + args; write_file's args Path, Content, Overwrite."""
    given = {'Path': target, 'Content': 'x', 'Overwrite': True} if args is None else args
    return payload(tmp_path, 'PreToolUse', chat, toolCall={'name': tool, 'args': given})


def tool_call(tmp_path, target, tool='write_file', chat=CHAT_A, args=None):
    return ag_hook.reply('PreToolUse', tool_payload(tmp_path, target, tool, chat, args), hook_env(tmp_path, chat),
                         tmp_path, NOW, own_prefix(tmp_path))


def denied(out):
    """The deny's reason; the output is exactly {decision: deny, reason} and the reason names the whole set."""
    data = json.loads(out)
    assert set(data) == {'decision', 'reason'} and data['decision'] == 'deny'
    assert all(entry in data['reason'] for entry in ag_hook.PROTECTED)
    return data['reason']


def refused(root, target, platform):
    """protected_refusal judged as on `platform`, its project root a path of that platform's kind."""
    project = PureWindowsPath(root) if platform == 'win32' else PurePosixPath(root)
    return ag_hook.protected_refusal(project, 'write_file', {'Path': target}, platform=platform)


def test_protected_inside_denied(joined, tmp_path):
    for entry in ag_hook.PROTECTED:
        name = entry.rstrip('/')
        if entry.endswith('/'):
            targets = [joined / name / 'settings.json', joined / 'src' / 'deep' / name / 'x.txt']
        else:
            targets = [joined / name, joined / 'src' / 'deep' / name]
        for target in targets:
            for tool in ag_hook.WRITE_TOOLS:
                denied(tool_call(tmp_path, str(target), tool))
        denied(tool_call(tmp_path, f'{name}/x.txt' if entry.endswith('/') else name))  # relative to the project
    edit = {'Path': str(joined / 'CLAUDE.md'), 'Target': 'a', 'Replacement': 'b'}  # edit_file's args (L1)
    denied(tool_call(tmp_path, None, 'edit_file', args=edit))
    assert not chat_file(tmp_path).exists()  # PreToolUse writes nothing
    assert not chat_file(tmp_path).with_name(chat_file(tmp_path).name + '.lock').exists()


def test_protected_main_prints_the_deny_or_nothing(joined, tmp_path, monkeypatch):
    def run(target):
        out = io.StringIO()
        raw = json.dumps(tool_payload(tmp_path, target))
        assert ag_hook.main(['ag_hook.py', 'PreToolUse'], raw, hook_env(tmp_path), out, tmp_path, lambda: NOW) == 0
        return out.getvalue()

    protected = str(joined / '.claude' / 'settings.json')
    out = run(protected)
    assert out == json.dumps({'decision': 'deny', 'reason': denied(out)})
    assert run(str(joined / 'src' / 'main.py')) == ''

    def broken(*args, **kwargs):
        raise RuntimeError('boom')

    monkeypatch.setattr(ag_hook, 'protected_refusal', broken)
    assert run(protected) == ''  # a bug in the check never blocks a write


def test_forms_denied():
    for target in (win('./.CLAUDE/x/../settings.json'), win('c:/work/acme/.claude/settings.json'),
                   'C:/work/Acme/.git/config', '.gemini/settings.json', win('C:/work/Acme/src/CLAUDE.md'),
                   win('C:/work/Acme/.agents/rules.md'), 'claude.md', win('/work/Acme/.claude/x'),
                   win('src/../CLAUDE.md'), win('C:/work/Other/../Acme/.git/HEAD'), win('.claude./settings.json'),
                   'CLAUDE.md::$DATA', 'CLAUDE.md '):
        assert refused(win(WIN_ROOT), target, 'win32') is not None, target
    for target in ('./x/../.claude/settings.json', '/work/Acme/.git/config', '/work/Acme/src/CLAUDE.md',
                   '.agents//rules.md', '/work/./Acme/.gemini/a', '/work/Acme/.CLAUDE/x', 'Claude.md',
                   '/work/ACME/CLAUDE.md', 'CLAUDE.md.', 'CLAUDE~1/x'):  # folded on every platform
        assert refused(POSIX_ROOT, target, 'linux') is not None, target


def test_outside_allowed(joined, tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'binding', lambda *args: pytest.fail('an ordinary write opened the database'))
    for target in ('docs/.claude-notes.md', 'src/claude.md.txt', 'CLAUDE.md.bak', '.claudeignore', 'notes/.git-tips.md',
                   str(joined / 'src' / 'main.py'), str(joined.parent / 'Other' / '.claude' / 'settings.json'),
                   str(joined.parent / 'Other' / 'CLAUDE.md')):
        assert tool_call(tmp_path, target) == '', target
    for tool in ('view_file', 'run_command', 'invoke_subagent'):
        assert tool_call(tmp_path, '.claude/settings.json', tool) == ''
    for target in ('D:/work/Acme/.claude/x', win('../Other/CLAUDE.md'), win('C:/work/Acme2/.claude/x'), 'D:CLAUDE.md',
                   win('C:/work/.git/config'), win('docs/.claude-notes.md')):
        assert refused(win(WIN_ROOT), target, 'win32') is None, target
    assert refused(win('C:/u/.gemini/Acme'), win('C:/u/.gemini/Acme/src/main.py'), 'win32') is None  # root's own names
    assert refused('/work/my:one', '/work/my:other/CLAUDE.md', 'linux') is None  # a colon is part of a name there
    for target in ('/work/Other/.git/config', 'src/claude.md.txt', '.claudeignore', '/work/Acme2/CLAUDE.md',
                   'src/clean1~1.md', 'CL12~1.md'):
        assert refused(POSIX_ROOT, target, 'linux') is None, target


def test_unresolvable_allowed(joined, tmp_path):
    for args in ({}, {'Content': 'x'}, {'Target': '.claude/settings.json'}, {'Path': ''}, {'Path': 5},
                 {'Path': None}, {'TargetFile': ''}, 'not a dict', None):
        assert tool_call(tmp_path, None, args=args) == '', args
    for other in ({}, {'toolCall': 'write_file'}, {'toolCall': {'args': {'Path': '.claude/x'}}}):
        given = {**payload(tmp_path, 'PreToolUse'), **other}
        assert ag_hook.reply('PreToolUse', given, hook_env(tmp_path), tmp_path, NOW, own_prefix(tmp_path)) == ''


def test_unbound_chat_unaffected(joined, tmp_path):
    target = str(joined / '.claude' / 'settings.json')
    chat_b = '9e8d7c6b-5a49-4382-a1b0-c9d8e7f6a5b4'
    assert tool_call(tmp_path, target, chat=chat_b) == ''  # another chat, never joined
    assert ag(tmp_path, 'leave') == 0
    assert tool_call(tmp_path, target) == ''  # left: unbound
    for chat in (CHAT_A, chat_b):
        assert not chat_file(tmp_path, chat).exists()
        assert not chat_file(tmp_path, chat).with_name(chat_file(tmp_path, chat).name + '.lock').exists()


def test_protected_copy_equal():
    assert ag_hook.PROTECTED == sessions_ag.PROTECTED


INSTRUCTION_NAMES = ('AGENTS.md', 'AGENTS.override.md', 'CLAUDE.md', 'CLAUDE.local.md', '.codex/', '.pi/')


def test_instruction_names_protected_everywhere(tmp_path):
    """Every instruction file name, any case or 8.3 alias, is protected in AG, Pi and a landing branch alike."""
    tree, scratch = tmp_path / 'tree', tmp_path / 'scratch'
    tree.mkdir()
    scratch.mkdir()
    for entry in INSTRUCTION_NAMES:
        assert entry in sessions_ag.PROTECTED and entry in sessions_pi_land.PROTECTED_BRANCH, entry
        name = entry.rstrip('/')
        tail = '/config.toml' if entry.endswith('/') else ''
        for form in (name, name.upper(), name.lower(), name.swapcase()):
            for platform in ('win32', 'linux', 'darwin'):
                assert refused(win(WIN_ROOT) if platform == 'win32' else POSIX_ROOT, form + tail, platform), form
            allowed, reason = outside_hook_paths.judge_write(form + tail, tree, tree, scratch, (),
                                                             outside_hook_paths.PI_PROTECTED)
            assert not allowed and 'protected path' in reason, (form, reason)
            assert sessions_pi_land.protected_paths([f'src/{form}{tail}']) == [f'src/{form}{tail}'], form
    for platform in ('linux', 'darwin'):
        for target in ('agents.MD', 'AGENTS~1.MD', 'CLAUDE~1.MD', 'src/CLAUDE~2', 'CL1A2F~1.MD', 'ag00ff~2.md'):
            assert refused(POSIX_ROOT, target, platform) is not None, (platform, target)
    allowed, reason = outside_hook_paths.judge_write('AGENTS~1.MD', tree, tree, scratch, (),
                                                     outside_hook_paths.PI_PROTECTED)
    assert not allowed and 'protected path' in reason, reason
    assert sessions_pi_land.protected_paths(['AGENTS~1.MD']) == ['AGENTS~1.MD']


def test_the_bridged_rules_name_every_protected_file():
    text = ' '.join(sessions_bridge.HEADER)
    assert [entry for entry in sessions_ag.PROTECTED if entry != '.git/' and entry not in text] == []


def test_inbox_skill_protected_line_equal():
    # review M5: the sinter-inbox skill's Protected line is a third copy of the list
    text = (ROOT / 'harness' / 'antigravity' / 'skills' / 'sinter-inbox' / 'SKILL.md').read_text(encoding='utf-8')
    line = next(line for line in text.splitlines() if line.startswith('Protected: '))
    named = line.split('(')[0]  # the list ends where its explanation starts
    assert tuple(part for part in named.split('`')[1::2]) == sessions_ag.PROTECTED


@pytest.mark.parametrize('tool', ['replace_file_content', 'multi_replace_file_content', 'write_to_file'])
def test_replace_tools_judged_by_target_file(joined, tmp_path, tool):
    # ruling B6-M2: Antigravity's replace tools and write_to_file name their file TargetFile (probe: write_to_file)
    assert tool in ag_hook.WRITE_TOOLS and 'TargetFile' in ag_hook.PATH_KEYS
    args = {'TargetFile': str(joined / '.claude' / 'settings.json'), 'ReplacementChunks': []}
    denied(tool_call(tmp_path, None, tool, args=args))
    for target in (str(joined / 'src' / 'main.py'), str(joined.parent / 'Other' / '.claude' / 'x')):
        assert tool_call(tmp_path, None, tool, args={'TargetFile': target}) == '', target


# -- j215 final fix pass --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('damage', [b'{"project": "' + bytes([0xFF, 0xFE]) + b'"}', b'[' * 200000],
                         ids=['not-utf8', 'deep'])
def test_chat_file_undecodable_or_deep_reset(joined, tmp_path, damage):
    """B5-M1: a non-UTF-8 or too-deep chat file is damaged (reset), never unreadable (silent for good)."""
    path = chat_file(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(damage)
    assert NAME in shown(call(tmp_path))
    assert state(tmp_path)['project'] == str(joined)


def test_subagent_gap_said_in_briefing_and_skill():
    """N1: D7 cannot check a bound chat's subagent (its own conversation id, unbound): the briefing and skill say so."""
    skill = (ROOT / 'harness' / 'antigravity' / 'skills' / 'sinter-inbox' / 'SKILL.md').read_text(encoding='utf-8')
    for text in (sessions_ag.BRIEFING, skill):
        assert "a subagent's writes are not checked either: never have one write those paths" in ' '.join(text.split())


def test_long_path_prefixes_judged():
    """B6-M1: a long-path or device prefix names the same place: a protected name under it is denied."""
    for target in (win('//?/C:/work/Acme/.claude/settings.json'), win('//./C:/work/Acme/CLAUDE.md'),
                   '//?/c:/work/acme/.git/config', win('//?/C:/work/Acme/src/../.agents/x')):
        assert refused(win(WIN_ROOT), target, 'win32') is not None, target
    assert refused(win('//?/C:/work/Acme'), win('C:/work/Acme/CLAUDE.md'), 'win32') is not None  # a prefixed root
    assert refused(win('//srv/share/Acme'), win('//?/UNC/srv/share/Acme/CLAUDE.md'), 'win32') is not None
    for target in ('//localhost/C$/work/Acme/CLAUDE.md', '//localhost//C$/work/Acme/CLAUDE.md',
                   '//127.0.0.1/c$/work/acme/.claude/x', '//?/UNC/localhost/C$/work/Acme/.git/config',
                   '//./UNC/localhost/C$/work/Acme/CLAUDE.md'):
        assert refused(win(WIN_ROOT), win(target), 'win32') is not None, target
        assert refused(win('//localhost/C$/work/Acme'), win(target), 'win32') is not None, target
    for target in ('//localhost/D$/work/Acme/CLAUDE.md', '//localhost/C$x/work/Acme/CLAUDE.md', '//localhost/C$/work/Acme/src/x.md'):
        assert refused(win(WIN_ROOT), win(target), 'win32') is None, target
    for target in (win('//?/D:/work/Acme/CLAUDE.md'), win('//?/C:/work/Other/CLAUDE.md'),
                   win('//?/C:/work/Acme/src/x.md')):
        assert refused(win(WIN_ROOT), target, 'win32') is None, target


def test_relative_target_joins_the_chat_cwd(joined, tmp_path):
    """B6-M3: a relative path joins the chat's cwd (its workspace may be a subfolder of the project), else the
    project."""
    def relative(target, cwd):
        given = {**tool_payload(tmp_path, target), 'cwd': cwd}
        if cwd is None:
            del given['cwd']
        return ag_hook.reply('PreToolUse', given, hook_env(tmp_path), tmp_path, NOW, own_prefix(tmp_path))

    sub = str(joined / 'src')
    denied(relative('../CLAUDE.md', sub))
    denied(relative('../.claude/settings.json', sub))
    assert relative('notes.md', sub) == ''
    denied(relative('.claude/settings.json', None))
    assert refused(win(WIN_ROOT), win('../CLAUDE.md'), 'win32') is None  # no base: joins the project, outside it
    assert ag_hook.protected_refusal(PureWindowsPath(win(WIN_ROOT)), 'write_file', {'Path': win('../CLAUDE.md')},
                                     platform='win32', base=win('C:/work/Acme/src')) is not None
    assert ag_hook.protected_refusal(PurePosixPath(POSIX_ROOT), 'write_file', {'Path': '../.git/config'},
                                     platform='linux', base='/work/Acme/lib') is not None


def test_tool_write_allowed_when_the_database_is_locked_or_another_schema(joined, tmp_path, monkeypatch):
    """B6-M5: PreToolUse fails open: a protected write goes through when the binding cannot be read."""
    target = str(joined / '.claude' / 'settings.json')
    denied(tool_call(tmp_path, target))
    other = sqlite3.connect(database(tmp_path), isolation_level=None)
    try:
        other.execute('BEGIN EXCLUSIVE')
        waits, said = database_waits(monkeypatch), []
        within(2, lambda: said.append(tool_call(tmp_path, target)))
        assert set(said) == {''} and waits == [core.DB_TIMEOUT_S] * len(said)
    finally:
        other.execute('ROLLBACK')
        other.close()
    other = sqlite3.connect(database(tmp_path))
    other.execute(f'PRAGMA user_version = {core.SCHEMA_EXPECTED + 1}')
    other.commit()
    other.close()
    assert tool_call(tmp_path, target) == ''


def test_binding_reads_the_row_or_none(joined, tmp_path):
    """B5-M4: the core's binding() under AG_HARNESS (the PreToolUse check's, j361): bound, unbound, no database; the
    unused pending() is gone."""
    with sessions._reading(joined) as conn:
        key = store.key_of(conn, ROW_A)
    assert core.binding(database(tmp_path), ROW_A, core.AG_HARNESS) == core.Binding(NAME, key)
    assert core.binding(database(tmp_path), 'ag-other', core.AG_HARNESS) is None
    assert core.binding(tmp_path / 'missing.db', ROW_A, core.AG_HARNESS) is None
    assert not (tmp_path / 'missing.db').exists()
    assert not hasattr(ag_hook, 'pending')


def test_own_started_job_is_not_new_on_a_later_day(joined, tmp_path):
    """B5-M3: a job made and started between two calls is the chat's current job: never '1 new' the next day."""
    call(tmp_path)
    first = job(joined, 'Map the hull')
    grant(joined, 1, f'j{first}')
    assert ag(tmp_path, 'go', '--entry', f'j{first}') == 0
    assert call(tmp_path) == ''
    grant(joined, 1, f'j{first}', id='2026-10-07T09:00:00Z')
    assert call(tmp_path, now=NOW + timedelta(days=1)) == ''


def test_work_line_none_once_the_grant_is_used_up(joined, tmp_path):
    """B5-M6: a grant of one naming two jobs: once go spends it, no work line for the second."""
    call(tmp_path)
    first, second = job(joined, 'Map the hull'), job(joined, 'Paint the hull')
    call(tmp_path)
    grant(joined, 1, f'j{first} j{second}')
    assert shown(call(tmp_path)) == work_line(first)
    assert ag(tmp_path, 'go', '--entry', f'j{first}') == 0
    assert call(tmp_path) == ''


def test_command_prefix_copy_equal(tmp_path):
    """B5-M5: the hook's command_prefix reads every sample as sessions_ag.command_prefix does."""
    samples = [json.dumps({'prefix': PREFIX}).encode(), json.dumps({'prefix': '  python x.py  '}).encode(),
               json.dumps({'prefix': PREFIX}).encode('utf-8-sig'), json.dumps({'prefix': 'a' + chr(7) + 'b'}).encode(),
               json.dumps({'prefix': 'a' + chr(10) + 'b'}).encode(), json.dumps({'prefix': '   '}).encode(),
               json.dumps({'prefix': 5}).encode(), json.dumps(['prefix']).encode(), b'not json',
               bytes([0xFF, 0xFE]), None]
    for number, sample in enumerate(samples):
        path = tmp_path / f'prefix-{number}.json'
        if sample is not None:
            path.write_bytes(sample)
        assert ag_hook.command_prefix(path) == sessions_ag.command_prefix(path), sample
    assert ag_hook.command_prefix(tmp_path / 'prefix-0.json') == PREFIX


def test_tree_sees_empty_folders(tmp_path):
    """B5-M9: the write check's snapshot counts folders: a hook making an empty folder outside its state fails it."""
    before = tree(tmp_path)
    (tmp_path / 'made').mkdir()
    assert tree(tmp_path) != before


# -- the core beside the installed copy (j361): the plugin ships scripts/outside_hook_core.py with the hook ----------

def plugin_copy(tmp_path, core_text=None):
    """A temp plugin's scripts folder: the hook, its look at links, its prefix, and the core (`core_text` None: the
    repo's; '': none)."""
    scripts = tmp_path / 'plugin-copy' / 'scripts'
    scripts.mkdir(parents=True)
    shutil.copyfile(HOOK_PATH, scripts / 'ag_hook.py')
    shutil.copyfile(PATHS_PATH, scripts / PATHS_PATH.name)
    if core_text is None:
        shutil.copyfile(CORE_PATH, scripts / CORE_PATH.name)
    elif core_text:
        (scripts / CORE_PATH.name).write_text(core_text, encoding='utf-8')
    write_prefix(scripts / 'ag-command.json', PREFIX)
    assert not (tmp_path / 'skills').exists()  # the repo fallback beside harness/ is absent for this copy
    return scripts / 'ag_hook.py'


def run_isolated(tmp_path, script, event, **extra):
    """The copy under `python -I`, as Antigravity runs it (j431): no script folder, no PYTHON* settings on sys.path; the
    hook finds its core by appending its folder."""
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path), 'PYTHONDONTWRITEBYTECODE': '1',
           **hook_env(tmp_path)}
    return subprocess.run([sys.executable, '-I', str(script), event], capture_output=True, env=env, timeout=60,
                          input=json.dumps(payload(tmp_path, event, **extra)).encode('utf-8'),
                          cwd=str(folder_of(tmp_path)))


def test_installed_copy_never_loads_a_core_from_beyond_its_plugin(joined, tmp_path):
    """j361 m2: the repo fallback (skills/sessions/skill/ beside harness/) is for the repo's own hook only: an installed
    copy without its core, with a decoy core where the fallback would look, exits 0 silently and never runs the decoy."""
    script = plugin_copy(tmp_path, '')
    decoy_folder = tmp_path / 'skills' / 'sessions' / 'skill'  # <plugin parent>/skills/sessions/skill
    decoy_folder.mkdir(parents=True)
    marker = tmp_path / 'decoy-ran.txt'
    (decoy_folder / CORE_PATH.name).write_text(
        f"import pathlib\npathlib.Path({str(marker)!r}).write_text('ran')\nprint('decoy ran')\n", encoding='utf-8')
    target = str(joined / '.claude' / 'settings.json')
    for event in EVENTS:
        extra = {'toolCall': {'name': 'write_file', 'args': {'Path': target}}} if event == 'PreToolUse' else {}
        ran = run_isolated(tmp_path, script, event, **extra)
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, b'', b''), (event, ran.stdout, ran.stderr)
    assert not marker.exists()


def test_installed_copy_loads_the_core_beside_it(joined, tmp_path):
    script = plugin_copy(tmp_path)
    ran = run_isolated(tmp_path, script, 'PreInvocation')
    assert ran.returncode == 0 and ran.stderr == b'', ran.stderr
    assert NAME in shown(ran.stdout.decode('utf-8'))
    assert f'briefing:{NAME}' in state(tmp_path)['notified']
    target = str(joined / '.claude' / 'settings.json')
    ran = run_isolated(tmp_path, script, 'PreToolUse', toolCall={'name': 'write_file', 'args': {'Path': target}})
    assert ran.returncode == 0 and json.loads(ran.stdout)['decision'] == 'deny', ran.stderr


@pytest.mark.parametrize('core_text', ['', 'def broken(:\n'], ids=['core-missing', 'core-damaged'])
def test_half_install_exits_quietly(joined, tmp_path, core_text):
    """A hook copy without a usable core beside it: every event exits 0, prints nothing, writes nothing (as bad
    input does: a failing hook would block Antigravity's tool)."""
    script = plugin_copy(tmp_path, core_text)
    target = str(joined / '.claude' / 'settings.json')
    for event in EVENTS:
        extra = {'toolCall': {'name': 'write_file', 'args': {'Path': target}}} if event == 'PreToolUse' else {}
        ran = run_isolated(tmp_path, script, event, **extra)
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, b'', b''), (event, ran.stderr)
    assert not state_root(tmp_path).exists()


# -- j550 T11: the rule-budget start line, once per chat (spec C3 Antigravity row; spec Tests, ag_hook list) --------
# A stand-in knowledge.py under the temp config folder (hook_env's CLAUDE_CONFIG_DIR) records each call; `mode` picks
# slow (beats until killed) or fail (exit 1); answer.json is what it prints.

BUDGET_LINE = "Sinter: this project's rule files are over budget, 1 items; worst: x."
FAKE_KNOWLEDGE = ('import json, os, sys, time, pathlib\n'
                  'config = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])\n'
                  'with open(config / "budget-calls.jsonl", "a", encoding="utf-8") as handle:\n'
                  '    print(json.dumps({"argv": sys.argv[1:], "isolated": sys.flags.isolated,\n'
                  '                      "no_bytecode": sys.flags.dont_write_bytecode}), file=handle)\n'
                  'mode = (config / "mode").read_text() if (config / "mode").exists() else ""\n'
                  'if mode == "slow":\n'
                  '    for tick in range(300):\n'
                  '        (config / "beat").write_text(str(tick))\n'
                  '        time.sleep(0.1)\n'
                  'if mode == "fail":\n'
                  '    sys.exit(1)\n'
                  'print((config / "answer.json").read_text(encoding="utf-8"))\n')


def budget_config(tmp_path):
    return tmp_path / 'config'


def install_knowledge(tmp_path, line=BUDGET_LINE, key='k1', mode=''):
    """The fake Claude install's knowledge.py, its answer and mode."""
    config = budget_config(tmp_path)
    script = config / 'skills' / 'knowledge' / 'knowledge.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_bytes(FAKE_KNOWLEDGE.encode('utf-8'))
    (config / 'answer.json').write_bytes(json.dumps({'line': line, 'key': key}).encode('utf-8'))
    (config / 'mode').write_bytes(mode.encode('utf-8'))
    return config


def budget_calls(tmp_path):
    path = budget_config(tmp_path) / 'budget-calls.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def budget_env(tmp_path, chat=CHAT_A):
    """The machine's environment (a Windows child needs SYSTEMROOT), home and every root the hook reads in temp."""
    return {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path), **hook_env(tmp_path, chat)}


def budget_call(tmp_path, event='PreInvocation', folder=None, **extra):
    """reply as main runs it (emit given); `folder`: the payload's workspace and cwd (default: Acme)."""
    data = payload(tmp_path, event, **extra)
    if folder is not None:
        data = {**data, 'workspacePaths': [str(folder)], 'cwd': str(folder)}
    printed = []
    out = ag_hook.reply(event, data, budget_env(tmp_path), tmp_path, NOW, own_prefix(tmp_path), emit=printed.append)
    assert printed == ([out] if out else [])
    return out


def budget_marks(tmp_path):
    if not chat_file(tmp_path).exists():
        return []
    return [key for key in state(tmp_path)['notified'] if key.startswith('budget:')]


def plain_project(tmp_path):
    """A project with the agreement (tracked, as a clone has it) and no sessions database."""
    folder = tmp_path / 'work' / 'Plain'
    agreement = folder / '.claude' / 'rules' / 'sessions.md'
    agreement.parent.mkdir(parents=True)
    agreement.write_bytes(b'# Working with the other sessions\n')
    return folder


def hooks_json_timeout():
    hooks = json.loads((ROOT / 'harness' / 'antigravity' / 'hooks.json').read_text(encoding='utf-8'))
    [entry] = hooks['sinter-board']['PreInvocation']
    return entry['timeout']


@pytest.mark.parametrize('mode', ['', 'fail', 'slow'], ids=['within-budget', 'exit-1', 'timeout'])
def test_start_line_child_runs_once_per_chat_whatever_it_did(joined, tmp_path, monkeypatch, mode):
    """No line (within budget), exit 1 or a timeout: one spawn over 3 PreInvocations, the chat marked `budget:none`;
    the board's own lines as before."""
    install_knowledge(tmp_path, line='', mode=mode)
    if mode == 'slow':
        monkeypatch.setattr(ag_hook, 'EVENT_LIMIT_SECONDS', 2.5)  # killed after 1.05 s, not 3.55
    first = budget_call(tmp_path)
    assert shown(first).startswith(f'Sinter: this chat is on the project\'s board as {NAME}.')
    assert BUDGET_LINE not in first
    for _ in range(2):
        assert budget_call(tmp_path) == ''
    assert len(budget_calls(tmp_path)) == 1
    assert budget_marks(tmp_path) == ['budget:none']


@pytest.mark.parametrize('kind', ['bound', 'unbound', 'no-database'])
def test_over_budget_line_on_the_first_invocation_only(board, tmp_path, kind):
    """Bound chat: after the briefing, last; unbound chat and a project with no sessions database: the line alone,
    marked in a chat file of its own (no row reads it: sessions_outside_rows reads chat files by row id)."""
    install_knowledge(tmp_path)
    folder = plain_project(tmp_path) if kind == 'no-database' else None
    if kind == 'bound':
        assert ag(tmp_path, 'join', '--role', ROLE) == 0
    lines = shown(budget_call(tmp_path, folder=folder)).split('\n')
    assert lines[-1] == BUDGET_LINE
    assert (len(lines) > 1) == (kind == 'bound')
    assert budget_call(tmp_path, folder=folder) == ''
    if kind == 'bound':
        message(board)
        assert shown(budget_call(tmp_path)) == new_line(1)
    else:
        assert budget_call(tmp_path, folder=folder) == ''
    assert len(budget_calls(tmp_path)) == 1
    assert budget_marks(tmp_path) == ['budget:k1']
    assert state(tmp_path)['busy'] is (kind == 'bound')  # an unbound chat's mark is no heartbeat


def test_start_line_child_runs_isolated_with_the_cwd_and_a_deadline_inside_the_window(board, tmp_path):
    install_knowledge(tmp_path)
    budget_call(tmp_path)
    [call_made] = budget_calls(tmp_path)
    argv = call_made['argv']
    assert argv[:3] == ['budget', '--start-line', '--json'] and argv[argv.index('--cwd') + 1] == str(board)
    assert call_made['isolated'] == 1 and call_made['no_bytecode'] == 1
    seconds = float(argv[argv.index('--deadline-seconds') + 1])
    window = ag_hook.EVENT_LIMIT_SECONDS - ag_hook.START_MARGIN_SECONDS - ag_hook.budget_steps_worst()
    assert 0 < seconds <= window - ag_hook.START_MARGIN_SECONDS


@pytest.mark.parametrize('where', ['inside', 'outside'])
def test_the_child_cwd_is_the_payload_cwd_only_inside_the_project(board, tmp_path, where):
    """A payload cwd elsewhere would price another tree into this chat's mark: the project's top instead."""
    install_knowledge(tmp_path)
    cwd = board / 'src' if where == 'inside' else tmp_path / 'elsewhere'
    cwd.mkdir(parents=True, exist_ok=True)
    budget_call(tmp_path, cwd=str(cwd))
    [call_made] = budget_calls(tmp_path)
    argv = call_made['argv']
    assert argv[argv.index('--cwd') + 1] == str(cwd if where == 'inside' else board)


def test_a_database_error_with_a_mark_due_shows_the_line_alone_and_marks_it(joined, tmp_path, monkeypatch):
    install_knowledge(tmp_path)

    def failing(path):
        raise sqlite3.OperationalError('database is locked')
    monkeypatch.setattr(core, 'snapshot', failing)
    before = state(tmp_path)['notified'] if chat_file(tmp_path).exists() else []
    assert shown(budget_call(tmp_path)) == BUDGET_LINE  # no board lines: the chat goes on as unbound
    assert state(tmp_path)['notified'] == before + ['budget:k1']  # the board's keys unchanged
    assert budget_call(tmp_path) == '' and len(budget_calls(tmp_path)) == 1


def test_unreadable_chat_file_never_spawns(joined, tmp_path):
    install_knowledge(tmp_path)
    chat_file(tmp_path).mkdir(parents=True)  # a folder where the file goes: every read fails (not absent)
    assert budget_call(tmp_path) == ''
    assert budget_calls(tmp_path) == []


def test_stop_tool_use_and_other_events_never_spawn(joined, tmp_path):
    install_knowledge(tmp_path)
    target = str(joined / '.claude' / 'settings.json')
    assert json.loads(budget_call(tmp_path, 'PreToolUse', toolCall={'name': 'write_file', 'args': {'Path': target}})
                      )['decision'] == 'deny'
    for event in ('SessionStart', 'PostInvocation', 'PostToolUse', 'Stop'):
        assert budget_call(tmp_path, event, fullyIdle=True) == ''
    assert budget_calls(tmp_path) == []


def test_lock_busy_prints_the_line_unmarked_and_the_next_invocation_tries_again(joined, tmp_path, monkeypatch):
    install_knowledge(tmp_path)
    real = core.lock
    monkeypatch.setattr(core, 'lock', lambda path, wait=None: False)
    assert shown(budget_call(tmp_path)) == BUDGET_LINE  # the board's lines wait for the lock; the line does not
    assert budget_marks(tmp_path) == []
    monkeypatch.setattr(core, 'lock', real)
    assert shown(budget_call(tmp_path)).split('\n')[-1] == BUDGET_LINE
    assert budget_call(tmp_path) == ''
    assert len(budget_calls(tmp_path)) == 2 and budget_marks(tmp_path) == ['budget:k1']


def test_mark_survives_kept_keys(joined, tmp_path):
    """The budget mark sits after core.kept_keys: a chat past NOTIFIED_MAX board keys keeps it, and never spawns."""
    install_knowledge(tmp_path)
    old = [f'new:{number}' for number in range(core.NOTIFIED_MAX + 3)]
    path = chat_file(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps({'project': str(joined), 'seenAt': STAMP, 'busy': False,
                                 'notified': ['budget:k1', *old]}).encode('utf-8'))
    budget_call(tmp_path)
    notified = state(tmp_path)['notified']
    assert notified[-1] == 'budget:k1' and len(notified) - 1 <= core.NOTIFIED_MAX
    assert budget_calls(tmp_path) == []


def test_event_limit_is_the_hooks_json_timeout():
    assert ag_hook.EVENT_LIMIT_SECONDS == hooks_json_timeout()


def test_waits_and_margin_fit_the_limit():
    """Spec C3 pin list (AG): the chat lock at LOCK_WAIT_S, the database read at DB_TIMEOUT_S, REPLACE_TRIES x
    REPLACE_PAUSE_S for the one chat write; the mark's prefix is the shared module's."""
    worst = core.LOCK_WAIT_S + core.DB_TIMEOUT_S + core.REPLACE_TRIES * core.REPLACE_PAUSE_S
    assert ag_hook.budget_steps_worst() == pytest.approx(worst)
    assert worst + ag_hook.START_MARGIN_SECONDS < ag_hook.EVENT_LIMIT_SECONDS
    assert ag_hook.BUDGET_PREFIX == ag_hook.budget_start.KEY_PREFIX


SLOW_CHILD_TRIES = 4  # load only slows a call: one within the limit proves the hook's own waits fit


def test_slow_child_ends_under_the_hooks_json_timeout(joined, tmp_path):
    """The installed copy (the hook, its core and pi_budget_start beside it) under `python -I`, interpreter start
    included: the board's briefing still shows, the child is killed at the collect deadline, the chat marked."""
    config = install_knowledge(tmp_path, mode='slow')
    script = plugin_copy(tmp_path)
    shutil.copyfile(ROOT / 'skills' / 'sessions' / 'skill' / 'pi' / 'pi_budget_start.py',
                    script.with_name('pi_budget_start.py'))
    beat, took = config / 'beat', []
    while len(took) < SLOW_CHILD_TRIES and (min(took, default=99) >= hooks_json_timeout() or not beat.exists()):
        for left in (chat_file(tmp_path), beat, config / 'budget-calls.jsonl'):
            left.unlink(missing_ok=True)  # each try is the chat's first call
        started = time.monotonic()
        ran = run_isolated(tmp_path, script, 'PreInvocation')
        took.append(time.monotonic() - started)
        assert ran.returncode == 0 and ran.stderr == b'', ran.stderr
        assert NAME in shown(ran.stdout.decode('utf-8')) and BUDGET_LINE not in ran.stdout.decode('utf-8')
        assert budget_marks(tmp_path) == ['budget:none']
    assert min(took) < hooks_json_timeout(), took
    assert len(budget_calls(tmp_path)) == 1
    first = beat.read_bytes()
    time.sleep(0.5)
    assert beat.read_bytes() == first  # killed, not left running

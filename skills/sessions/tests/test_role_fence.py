"""j508 Task 4 fix round 1: the entry fence of grant, day, a due day roll and the coordinator queue forms (spec D7).
git silent -> the command's own database decides (T4-I1). Task 5: the push fence (role_fence: spec D7 push, spec
test six rule parity, T8), no git push here (test_role_fence_git.py pushes)."""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import prepush_scan
import privacy_hooks
import role_fence
import role_identity as identity
import sessions
import sessions_day
import sessions_role as role
import sessions_role_store as roles
import sessions_store as store
import sessions_work
import test_role_commands as commands
from helpers import old_token_hash, CODEX_SEAT, NOW, SID_A, SID_B, SID_C, alive, me, project, seat_codex
from sessions_base import DATABASE, Refusal
from sessions_files import _writing
from test_day_roll import PLUS_TWO, ROLL, setting as day_setting
from test_role_claim import CODEX_WALK, add_guns, holder_c
from test_role_commands import CLAUDE_WALK, SHELL_WALK, UNDER_CLAUDE, Console, log_rows, move, never_opened, seat


def git_silent(monkeypatch):
    """git cannot name the main tree (missing, timed out, safe.directory refused): faked, never real git."""
    def silent(folder, timeout_s=5.0):
        raise identity.ProjectUnknown('git: timed out')
    monkeypatch.setattr(identity, 'project_db', silent)


def test_unbound_project_entry_powers_allowed_when_git_cannot_name_the_project(tmp_path, monkeypatch, capsys):
    """T4-I1, brief "no binding -> no-op": a due day roll, grant, day and the coordinator queue forms pass; nothing
    logged."""
    monkeypatch.setattr(sessions_day, 'LOCAL_ZONE', PLUS_TWO)
    day_setting(tmp_path)  # autonomous, a closed yesterday; terrain (SID_C, 102) holds the coordinator record, no binding
    git_silent(monkeypatch)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    capsys.readouterr()
    assert sessions.run_day_roll(tmp_path, terrain, ROLL, as_json=True, state_of=alive) == 0
    assert json.loads(capsys.readouterr().out)['rolled'] is True
    assert sessions.run_grant(tmp_path, terrain, ROLL, 'ships', 1, 'hull', state_of=alive) == 0
    assert sessions.run_day(tmp_path, terrain, ROLL, 'set', at_once=2, state_of=alive) == 0
    assert sessions.run_queue(tmp_path, terrain, ROLL, 'guns', job='Sights', state_of=alive, work=True) == 0
    number = capsys.readouterr().out.split('Queued for guns as j')[1].split(':')[0]
    assert sessions.run_queue(tmp_path, terrain, ROLL, 'guns', state_of=alive) == 0
    assert 'Sights' in capsys.readouterr().out
    assert sessions.run_queue(tmp_path, terrain, ROLL, 'guns', drop=f'j{number}', state_of=alive) == 0
    assert log_rows(project(tmp_path)) == []


def test_bound_project_role_check_applies_when_git_cannot_name_the_project(tmp_path, monkeypatch):
    """T4-I1: a binding in the command's own database: the holder passes, a Codex worker with the holder's inherited
    env is refused (POWER_REFUSED), each logged."""
    found = holder_c(tmp_path, monkeypatch, walk=CLAUDE_WALK)
    git_silent(monkeypatch)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    assert sessions.run_day(tmp_path, terrain, NOW, 'open', unlimited=True, state_of=alive) == 0
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: UNDER_CLAUDE)
    with pytest.raises(Refusal) as refused:
        sessions.run_grant(tmp_path, terrain, NOW, 'guns', 1, 'x', state_of=alive)
    assert str(refused.value).startswith('coordinator is held by')
    assert [row[0] for row in log_rows(found) if row[0].startswith('power')] == ['power allowed', 'power refused']


WORKTREE_CASES = {'git silent, .git a file': ('file', True, role.NO_PROJECT),
                  'git says no repo, .git a file': ('file', False, role.NO_PROJECT),
                  'git silent, .git a folder': ('folder', True, None)}


@pytest.mark.parametrize('case', list(WORKTREE_CASES))
def test_entry_fence_in_a_worktree_refused_when_git_cannot_name_its_main_tree(tmp_path, monkeypatch, case):
    """R1-M1: a linked worktree (`.git` a file) whose git cannot name the main tree: its own db never holds the main
    tree's binding, so the entry fence refuses (fail closed), never reads that db as unbound. A main tree (`.git` a
    folder) keeps T4-I1's fallback: its own db is the one holding any binding."""
    kind, silent, expected = WORKTREE_CASES[case]
    folder = project(tmp_path)
    if kind == 'file':
        (folder / '.git').write_text('gitdir: ../main/.git/worktrees/tree\n', encoding='utf-8')
    else:
        (folder / '.git').mkdir()
    with _writing(folder) as conn:  # the folder's own db: no binding
        conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (SID_A, 'acme-a'))
    if silent:
        git_silent(monkeypatch)
    else:
        monkeypatch.setattr(identity, 'project_db', lambda folder, timeout_s=5.0: None)
    for power in ('grant', 'queue'):
        assert role.power_refusal(folder, power, {identity.SESSION_ENV: SID_A}, entry=True) == expected, power
    assert log_rows(folder) == []


ENTRY = {'grant': lambda root, env: sessions.run_grant(root, env, ROLL, 'guns', 1, 'x', state_of=alive),
         'day': lambda root, env: sessions.run_day(root, env, ROLL, 'open', unlimited=True, state_of=alive),
         'day roll': lambda root, env: sessions.run_day_roll(root, env, ROLL, as_json=True, state_of=alive),
         'queue listing': lambda root, env: sessions.run_queue(root, env, ROLL, 'guns', state_of=alive)}


def bound_due_roll(tmp_path, monkeypatch, walk):
    """terrain (SID_C, 102) holds coordinator (binding and record) in an autonomous project whose day roll is due."""
    monkeypatch.setattr(sessions_day, 'LOCAL_ZONE', PLUS_TWO)
    day_setting(tmp_path)
    return holder_c(tmp_path, monkeypatch, walk=walk, record=False)


def refused_text(found):
    with _writing(found) as conn:
        held = roles.binding(conn, 'coordinator')
    return role.POWER_REFUSED.format(role='coordinator', member=held.holder, harness='claude', time=held.since)


def powers(found):
    return [row[0] for row in log_rows(found) if row[0].startswith('power')]


@pytest.mark.parametrize('call', list(ENTRY)[:3])
def test_stale_codex_chat_grant_day_and_day_roll_power_refused(tmp_path, monkeypatch, call):
    """T4-I2 (brief T6): walk [codex], no Claude env, no member row: the role fence answers first, as at queue
    (POWER_REFUSED and a 'power refused' row), never the session check's env line; nothing written."""
    found = bound_due_roll(tmp_path, monkeypatch, CODEX_WALK)
    before = sessions.load_coordinator(found).data
    with pytest.raises(Refusal) as refused:
        ENTRY[call](tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)})
    assert str(refused.value) == refused_text(found)
    assert powers(found) == ['power refused'] and sessions.load_coordinator(found).data == before


def test_entry_fences_never_ask_the_owner_for_a_code(tmp_path, monkeypatch):
    """T4-I2: owner proof is for owner commands only. A plain terminal whose console would type the right code: grant,
    day, a due day roll and the queue listing are refused (POWER_REFUSED, logged); the console is never opened."""
    found = bound_due_roll(tmp_path, monkeypatch, SHELL_WALK)
    opened = []
    monkeypatch.setattr(identity, 'open_console', lambda: opened.append(True) or Console())
    for call in ENTRY.values():
        with pytest.raises(Refusal) as refused:
            call(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)})
        assert str(refused.value) == refused_text(found)
    assert opened == [] and powers(found) == ['power refused'] * len(ENTRY)


QUEUE_FORMS = {'listing': {}, '--drop': {'drop': 'j1'}, 'filing for a session': {'job': 'Fit the gun', 'work': True}}


def worker_under_the_holder(tmp_path, monkeypatch, found, form):
    """P-I5: a Codex worker under the Claude holder (walk [codex, claude]) with the holder's inherited
    CLAUDE_CODE_SESSION_ID and CLAUDE_PID: the mirror passes."""
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: UNDER_CLAUDE)
    return me(tmp_path, sid=SID_C, pid=102)


def former_holder(tmp_path, monkeypatch, found, form):
    """terrain after the seat moved to guns. Its filing under its own session id is a peer filing (D3: filed as
    today); the coordinator filing form is the one from no session."""
    move(found, add_guns(found))
    terrain = me(tmp_path, sid=SID_C, pid=102)
    if 'job' in form:
        del terrain['CLAUDE_CODE_SESSION_ID']
    return terrain


QUEUE_CALLERS = {'inherited-env worker': worker_under_the_holder, 'former holder': former_holder}


@pytest.mark.parametrize('form', list(QUEUE_FORMS))
@pytest.mark.parametrize('who', list(QUEUE_CALLERS))
def test_queue_coordinator_forms_power_refused_for_inherited_env_worker_and_former_holder(tmp_path, monkeypatch,
                                                                                        who, form):
    """T4-I5 (brief T6, P-I5): the holder files j1 for ships (allowed); then the caller's listing, --drop or filing for
    a session: exact POWER_REFUSED, a 'power refused' row, nothing written. The worker's filing passes the mirror
    (coordinator_process proves the holder's process): only the late queue fence refuses it."""
    found = holder_c(tmp_path, monkeypatch)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    assert sessions.run_queue(tmp_path, terrain, NOW, 'ships', job='Sights', state_of=alive, work=True) == 0
    real, proven = sessions_work.coordinator_process, []

    def spied(*args, **named):
        proven.append(real(*args, **named))
        return proven[-1]
    monkeypatch.setattr(sessions_work, 'coordinator_process', spied)
    env = QUEUE_CALLERS[who](tmp_path, monkeypatch, found, QUEUE_FORMS[form])
    before = sessions.load_coordinator(found).data
    assert [item['id'] for item in before['queue'][SID_B]['items']] == [1]
    with _writing(found) as conn:
        seat_before = roles.binding(conn, 'coordinator')
    with pytest.raises(Refusal) as refused:
        sessions.run_queue(tmp_path, env, NOW, 'ships', state_of=alive, **QUEUE_FORMS[form])
    assert str(refused.value) == refused_text(found)
    assert powers(found) == ['power allowed', 'power refused']
    assert proven == ([True] if (who, form) == ('inherited-env worker', 'filing for a session') else [])
    with _writing(found) as conn:
        assert roles.binding(conn, 'coordinator') == seat_before
    assert sessions.load_coordinator(found).data == before


# -- the push fence (Task 5) ---------------------------------------------------------------------------------------------

CLAUDE_A = {identity.SESSION_ENV: SID_A}  # sessions row 1 in `pushed`
CLAUDE_B = {identity.SESSION_ENV: SID_B}  # row 2
SEATED = '2026-12-14T10:00'  # seat()'s since
MOVED = '2026-12-14T12:00'  # move()'s since


def db_at(monkeypatch, path):
    """project_db faked to name `path` (no git here; the space-and-hash test runs real git)."""
    monkeypatch.setattr(identity, 'project_db', lambda cwd, timeout_s=5.0: path)


@pytest.fixture
def pushed(tmp_path, monkeypatch):
    """The project whose db the push reads: sessions rows SID_A = 1, SID_B = 2; no role rows yet."""
    found = project(tmp_path)
    db_at(monkeypatch, found / DATABASE)
    with _writing(found) as conn:
        for sid, name in ((SID_A, 'acme-a'), (SID_B, 'acme-b')):
            conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (sid, name))
    return found


def push_as(folder, env, walk, console=never_opened, push=None):
    return role_fence.push_refusal(folder, env, walk, console, push)


def held_by(holder, since=SEATED, harness='claude'):
    return role.POWER_REFUSED.format(role='coordinator', member=holder, harness=harness, time=since)


def test_role_table_and_refusal_text_live_in_role_fence():
    """One source (ruling): sessions_role reads the role table, the refusal text and the token's env name from
    role_fence; no refusal names the hook bypass, the token variable or a terminal."""
    assert role.ROLE_POWERS is role_fence.ROLE_POWERS and role.POWER_REFUSED is role_fence.POWER_REFUSED
    assert identity.PROJECT_DB == DATABASE  # the role db's place, as the hook and sessions.py name it
    for line in (role_fence.HOT_JOURNAL_LINE, role_fence.UNREADABLE_LINE, role_fence.POWER_REFUSED,
                 role_fence.NESTED_REFUSED, role_fence.STORE_NEWER, role_fence.SCHEMA_UNKNOWN):
        assert not any(word in line for word in ('--no-verify', 'SINTER_ROLE_FENCE', 'terminal')), line


def test_prepush_db_absent_allows(tmp_path, monkeypatch):
    found = project(tmp_path)
    db_at(monkeypatch, found / DATABASE)
    assert push_as(found, {}, CODEX_WALK) is None
    db_at(monkeypatch, None)  # git: no repository here
    assert push_as(found, {}, CODEX_WALK) is None


def test_prepush_tables_absent_allows(tmp_path, monkeypatch):
    found = project(tmp_path)
    db = found / DATABASE
    db.parent.mkdir(parents=True)
    with closing(sqlite3.connect(db)) as conn:
        conn.execute('CREATE TABLE sessions (id INTEGER PRIMARY KEY)')  # an older schema: no role tables
        conn.commit()
    db_at(monkeypatch, db)
    assert push_as(found, {}, CODEX_WALK) is None


def test_prepush_no_binding_allows(pushed):
    assert push_as(pushed, {}, CODEX_WALK) is None


@pytest.mark.skipif(sys.platform != 'win32', reason='UNC-shaped paths: Windows')
def test_prepush_reads_a_db_named_by_a_unc_shaped_path(pushed, monkeypatch):
    """F-M1: a project on a share or a mapped drive (git's common dir resolves to //server/share/...) is read, never
    refused 'cannot read role holder'. The local device form //./C:/... takes the same URI branch, no network."""
    db_at(monkeypatch, Path('//./' + os.path.abspath(pushed / DATABASE)))
    assert push_as(pushed, {}, CODEX_WALK) is None  # not adopted: allowed
    seat(pushed, member_rows=((1, 'claude'), (2, 'claude')))
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) is None
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK) == held_by('1')


def test_prepush_git_silent_refuses_unreadable(pushed, monkeypatch):
    """git cannot name the project: fail closed, never read as 'no db'."""
    seat(pushed)
    git_silent(monkeypatch)
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) == role_fence.UNREADABLE_LINE


def test_prepush_vacant_refuses(pushed):
    seat(pushed)
    move(pushed, None)  # released: the binding stays, no holder
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) == held_by('nobody', MOVED, 'vacant')
    assert push_as(pushed, {}, CODEX_WALK) == held_by('nobody', MOVED, 'vacant')


def test_prepush_holder_token_owner_allow_others_refused(pushed):
    seat(pushed, fence='tok-new', member_rows=((1, 'claude'), (2, 'claude')))
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) is None  # the holder
    assert push_as(pushed, {'SINTER_ROLE_FENCE': 'tok-new'}, CODEX_WALK) == held_by('1')  # a stored token opens nothing
    assert push_as(pushed, {}, SHELL_WALK, lambda: Console()) is None  # the owner types the code
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK) == held_by('1')  # a member not holding
    assert push_as(pushed, {'SINTER_ROLE_FENCE': '1@1'}, CODEX_WALK) == held_by('1')  # display form: no proof
    assert push_as(pushed, {'SINTER_ROLE_FENCE': 'tok-old'}, CODEX_WALK) == held_by('1')
    assert push_as(pushed, {}, SHELL_WALK, lambda: Console(right=False)) == held_by('1')
    move(pushed, '2')  # 1 -> 2: row 1 a former holder, the old token cleared with the move
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) == held_by('2', MOVED)
    assert push_as(pushed, {'SINTER_ROLE_FENCE': 'tok-new'}, CODEX_WALK) == held_by('2', MOVED)


def test_prepush_hot_journal_message(pushed, tmp_path, monkeypatch):
    """A writer killed mid-transaction leaves a hot journal that a read-only open cannot roll back (probe 2026-12-14:
    sqlite's SQLITE_READONLY_ROLLBACK, 776): the push names the fix, never 'cannot read'."""
    seat(pushed)
    db, copy = pushed / DATABASE, tmp_path / 'copy' / DATABASE
    copy.parent.mkdir(parents=True)
    with closing(sqlite3.connect(db, isolation_level=None)) as writer:
        writer.execute('PRAGMA cache_size = 1')  # changed pages spill: the db file changes under a synced journal
        writer.execute('BEGIN IMMEDIATE')
        for _ in range(200):
            writer.execute("INSERT INTO role_log VALUES ('t', 'coordinator', 1, NULL, 'x', ?)", ('d' * 500,))
        shutil.copyfile(db, copy)
        shutil.copyfile(f'{db}-journal', f'{copy}-journal')  # the pair as a killed writer leaves it
        writer.execute('ROLLBACK')
    db_at(monkeypatch, copy)
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) == role_fence.HOT_JOURNAL_LINE


def test_prepush_hot_journal_named_without_sqlite_errorcode(pushed, monkeypatch):
    """T5-M4: Python 3.10 (the floor) raises sqlite3 errors with no sqlite_errorcode: a read-only error over a journal
    file still names the fix; with no journal it is a read error, its class named."""
    seat(pushed)
    error = sqlite3.OperationalError('attempt to write a readonly database')  # SQLITE_READONLY_ROLLBACK's text
    assert not hasattr(error, 'sqlite_errorcode')  # as 3.10 raises it

    def read(db, ruled):
        raise error
    monkeypatch.setattr(role_fence, '_read', read)
    journal = Path(f'{pushed / DATABASE}-journal')
    journal.write_bytes(b'')
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) == role_fence.HOT_JOURNAL_LINE
    journal.unlink()
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) == f'{role_fence.UNREADABLE_LINE}\nCause: OperationalError.'


def test_prepush_read_error_names_its_class(tmp_path, monkeypatch):
    """T5-M3: a db sqlite cannot read refuses with UNREADABLE_LINE and the error's class (never its message: D20)."""
    found = project(tmp_path)
    bad = found / DATABASE
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b'not a database ' * 300)
    db_at(monkeypatch, bad)
    assert push_as(found, CLAUDE_A, CLAUDE_WALK) == f'{role_fence.UNREADABLE_LINE}\nCause: DatabaseError.'


def test_prepush_waits_for_writer_holding_lock_two_seconds(pushed):
    """A writer holds the db 2 s (BEGIN EXCLUSIVE: in the db's DELETE journal mode IMMEDIATE never makes a reader
    wait) while it moves the seat 1 -> 2: the push waits and answers from the committed seat."""
    seat(pushed, member_rows=((1, 'claude'), (2, 'claude')))
    locked = threading.Event()

    def writer():
        with closing(sqlite3.connect(pushed / DATABASE, isolation_level=None)) as conn:
            conn.execute('BEGIN EXCLUSIVE')
            conn.execute(f"UPDATE role_bindings SET holder = '2', revision = revision + 1, since = '{MOVED}'")
            locked.set()
            time.sleep(2)
            conn.execute('COMMIT')
    thread = threading.Thread(target=writer)
    thread.start()
    try:
        assert locked.wait(10)
        began = time.monotonic()
        said = push_as(pushed, CLAUDE_A, CLAUDE_WALK)
        waited = time.monotonic() - began
    finally:
        thread.join()
    assert said == held_by('2', MOVED) and waited >= 1.5


VACANT = 'released'  # moved_to: the seat released (binding kept, no holder)
PARITY_RULES = [*commands.RULE_TABLE,  # Task 3's table, plus fence_rule's land and vacant branches
                ('registered non-member lands', identity.Caller('claude', 'env', (3,), True), None, 'land', False, None,
                 True),
                ('vacant seat', commands.HOLDER, None, 'publish', False, VACANT, False),
                # j682: a Claude under the Codex holder inherits its token; a Codex holder under its npm launcher keeps it
                ('nested Claude with the token', identity.Caller('claude', 'worker', (), True), 'tok-new', 'push', False,
                 None, False),
                ('Codex holder under its launcher', identity.Caller('codex', 'worker', (), True), 'tok-new', 'push', False,
                 None, False)]


@pytest.mark.parametrize(commands.RULE_COLUMNS, PARITY_RULES)
def test_fence_rule_matches_role_check(pushed, name, caller, fence, power, owner, moved_to, allowed):
    """Spec test six: the push fence's plain read gives role_check's answers, refusal text included."""
    seat(pushed, fence='tok-new', member_rows=((1, 'claude'), (2, 'claude')))
    if moved_to:
        move(pushed, None if moved_to == VACANT else moved_to)
    with _writing(pushed) as conn:
        expected = role.role_check(power, caller, conn, lambda: owner)
    with closing(sqlite3.connect(f'{(pushed / DATABASE).as_uri()}?mode=ro', uri=True)) as conn:
        assert role_fence.fence_rule(power, caller, conn, lambda: owner) == expected, name
    assert (expected is None) == allowed, name


def test_prepush_holders_session_under_codex_refused_by_name(pushed):
    """j682: the holder's own conversation, resumed by a Codex chat: refused, and told why."""
    seat(pushed)
    top = CLAUDE_WALK[-1]
    under = [*CLAUDE_WALK, identity.Proc(top.parent, 1, 'codex.exe', top.created - 1, '')]
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) is None
    assert push_as(pushed, CLAUDE_A, under) == role_fence.NESTED_REFUSED


def test_fence_reads_db_under_path_with_space_and_hash(tmp_path, privacy_git):
    """Review Focus 1: the read-only URI escapes a space and '#' in the project path (real git names the db)."""
    found = project(tmp_path / 'a b#c')
    subprocess.run(['git', 'init', '-q'], cwd=found, check=True, capture_output=True)
    with _writing(found) as conn:
        for sid, name in ((SID_A, 'acme-a'), (SID_B, 'acme-b')):
            conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (sid, name))
    seat(found)
    assert push_as(found, CLAUDE_A, CLAUDE_WALK) is None
    assert push_as(found, CLAUDE_B, CLAUDE_WALK) == held_by('1')


def gate_spy(monkeypatch, answer):
    calls = []
    monkeypatch.setattr(role_fence, 'push_gate', lambda root, env, lines=None, remote=None, url=None: calls.append(root) or answer)
    return calls


def scan_spy(monkeypatch):
    scans = []
    monkeypatch.setattr(prepush_scan, 'run_today', lambda root, remote, url, lines, held=None: scans.append(root) or 0)
    return scans


def via_privacy_hooks(root, monkeypatch):
    return privacy_hooks.pre_push(root, 'origin', 'url', [])


def via_prepush_scan(root, monkeypatch):
    monkeypatch.setattr(prepush_scan, 'top_level', lambda: root)
    monkeypatch.setattr(prepush_scan, 'stdin_lines', lambda: [])
    return prepush_scan.main(['prepush_scan.py', 'origin', 'url'])


ENTRIES = {'privacy_hooks.pre_push': via_privacy_hooks, 'prepush_scan.main, privacy off': via_prepush_scan}


@pytest.mark.parametrize('entry', list(ENTRIES))
def test_prepush_runs_fence_before_scan(tmp_path, monkeypatch, entry):
    root = project(tmp_path)  # no privacy.json: privacy off, the scan is prepush_scan's run_today
    calls, scans = gate_spy(monkeypatch, 1), scan_spy(monkeypatch)
    assert ENTRIES[entry](root, monkeypatch) == 1
    assert calls == [root] and scans == []
    calls, scans = gate_spy(monkeypatch, 0), scan_spy(monkeypatch)
    assert ENTRIES[entry](root, monkeypatch) == 0
    assert calls == [root] and scans == [root]


def test_prepush_gate_runs_once_when_privacy_on(tmp_path, monkeypatch):
    """prepush_scan.main hands a privacy-on push to privacy_hooks.pre_push, which runs the gate: never twice."""
    root = project(tmp_path)
    monkeypatch.setattr(prepush_scan, 'read_config', lambda folder: {'mode': True})
    monkeypatch.setattr(privacy_hooks, 'mode_of', lambda config: False)  # then prepush_scan's scan: no lists needed
    calls, scans = gate_spy(monkeypatch, 0), scan_spy(monkeypatch)
    assert via_prepush_scan(root, monkeypatch) == 0
    assert calls == [root] and scans == [root]
    calls = gate_spy(monkeypatch, 1)
    assert via_prepush_scan(root, monkeypatch) == 1
    assert calls == [root]


def test_prepush_console_opened_only_for_owner_proof(pushed):
    seat(pushed, fence='tok-new')
    opened = []

    def console():
        opened.append(True)
        return Console()
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK, console) is None  # holder
    assert push_as(pushed, {'SINTER_ROLE_FENCE': 'tok-new'}, CODEX_WALK, console) is not None  # a stored token
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK, console) == held_by('1')  # a chat: no owner proof to ask
    assert opened == []
    assert push_as(pushed, {}, SHELL_WALK, console) is None
    assert opened == [True]


def test_push_gate_prints_the_refusal_and_exits_1(pushed, monkeypatch, capsys):
    """The gate both pre-push routes call: walk and console read through role_identity, refusal -> stderr, exit 1."""
    seat(pushed)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CODEX_WALK)
    assert role_fence.push_gate(pushed, {}) == 1
    assert capsys.readouterr().err.strip() == held_by('1')
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    assert role_fence.push_gate(pushed, CLAUDE_A) == 0
    assert capsys.readouterr().err == ''


def test_push_gate_refuses_any_error_and_names_its_class(pushed, monkeypatch, capsys):
    """T5-M3: a fault inside the gate (here a code bug in project_db) refuses: UNREADABLE_LINE and the error's class
    on stderr, never its message (it may hold a path or an identity value: D20)."""
    def broken(cwd, timeout_s=5.0):
        raise TypeError(f'bad value {SID_A}')
    monkeypatch.setattr(identity, 'project_db', broken)
    assert role_fence.push_gate(pushed, CLAUDE_A) == 1
    said = capsys.readouterr().err
    assert said.strip() == f'{role_fence.UNREADABLE_LINE}\nCause: TypeError.' and SID_A not in said


# -- push rights beyond the seat (j719 spec Tests 1, 2, 5, 6, 7) ----------------------------------------------------

GRANTED = 'a' * 40
ELSEWHERE = 'b' * 40
ORIGIN_AT = 'c' * 40  # origin main's sha before the push
ZERO = role_fence.ZERO_SHA
MAIN_REF = role_fence.GRANT_REF


def seat_role(folder, name, holder, fence=None):
    with _writing(folder) as conn:
        roles.move_seat(conn, name, None, holder=holder, reserved_for=None,
                        fence_hash=old_token_hash(fence) if fence else None, claim_tip=None, since=SEATED)


def set_rights(folder, listed=(), grants=()):
    with _writing(folder) as conn:
        store.set_setting(conn, role_fence.PUSH_ROLES_KEY, list(listed))
        store.set_setting(conn, role_fence.PUSH_GRANTS_KEY, list(grants))


def grant_row(to, kind='session', sha=GRANTED, minutes=30, used=None):
    now = datetime.now(timezone.utc)
    return {'id': 'g1', 'to_kind': kind, 'to': to, 'sha': sha, 'ref': MAIN_REF, 'at': role_fence.utc_stamp(now),
            'expires': role_fence.utc_stamp(now + timedelta(minutes=minutes)), 'used': used}


def pushing(*shas, ref=MAIN_REF, remote='origin'):
    """What push-main hands the fence: each sha onto `ref`, a fast-forward from ORIGIN_AT."""
    return role_fence.Push(remote, tuple(role_fence.PushUpdate(sha, ref, ORIGIN_AT) for sha in shas), lambda update: True)


def line(local=GRANTED, ref=MAIN_REF, remote_sha=ZERO):
    return f'refs/heads/main {local} {ref} {remote_sha}'


def test_a_push_roles_holder_pushes_any_harness_and_a_role_switched_off_does_not(pushed):
    seat(pushed)  # the coordinator seat: row 1
    seat_role(pushed, 'qa', '2')  # a Claude holder: row 2
    seat_role(pushed, 'dev', 'codex-x1')
    set_rights(pushed, listed=['qa', 'dev'])
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK) is None
    assert push_as(pushed, {'SINTER_ROLE_FENCE': 'tok-old'}, CODEX_WALK) == held_by('1')  # holds no seat
    set_rights(pushed, listed=['dev'])  # qa off
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK) == held_by('1')
    set_rights(pushed)  # dev off too
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK) == held_by('1')


def test_a_push_roles_holder_gets_no_other_power(pushed):
    """Test 6: push roles widen `push` only: the qa holder is refused grant, publish and queue."""
    seat(pushed)
    seat_role(pushed, 'qa', '2')
    set_rights(pushed, listed=['qa'], grants=[grant_row('2')])
    caller = identity.Caller(harness='claude', how='env', session_rows=(2,), walk_readable=True)
    with _writing(pushed) as conn:
        assert role_fence.fence_rule('push', caller, conn, lambda: False) is None
        for power in ('grant', 'publish', 'queue'):
            assert role_fence.fence_rule(power, caller, conn, lambda: False, pushing(GRANTED)) is not None, power


def test_a_grant_lets_its_session_or_role_holder_push_its_one_sha_while_live_and_unused(pushed):
    seat(pushed)
    seat_role(pushed, 'dev', '2')
    set_rights(pushed, grants=[grant_row('2')])
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK, push=pushing(GRANTED)) is None
    for push in (pushing(ELSEWHERE), pushing(GRANTED, ELSEWHERE), pushing(), None):  # other, one more, none, unknown
        assert push_as(pushed, CLAUDE_B, CLAUDE_WALK, push=push) == held_by('1'), push
    for spent in (grant_row('2', minutes=-1), grant_row('2', used=role_fence.utc_stamp(datetime.now(timezone.utc)))):
        set_rights(pushed, grants=[spent])  # expired; used (push-main's mark or a revoke)
        assert push_as(pushed, CLAUDE_B, CLAUDE_WALK, push=pushing(GRANTED)) == held_by('1'), spent
    set_rights(pushed, grants=[grant_row('dev', kind='role')])
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK, push=pushing(GRANTED)) is None
    assert push_as(pushed, {'SINTER_ROLE_FENCE': 'tok-dev'}, CODEX_WALK, push=pushing(GRANTED)) == held_by('1')


ORIGIN_URL = 'https://example.invalid/acme.git'  # origin_push_url faked: no git here
HOOK_LINES = {'delete only': ('origin', ORIGIN_URL, [line(ZERO, remote_sha=GRANTED)]),
              'update and delete': ('origin', ORIGIN_URL, [line(), line(ZERO, ref='refs/heads/old', remote_sha=GRANTED)]),
              'other ref': ('origin', ORIGIN_URL, [line(ref='refs/heads/side')]),
              'other remote': ('mirror', ORIGIN_URL, [line()]),
              'origin by name, another url': ('origin', 'https://example.invalid/other.git', [line()]),
              'not a fast-forward': ('origin', ORIGIN_URL, [line(remote_sha=ORIGIN_AT)]),
              'no lines': ('origin', ORIGIN_URL, []),
              'malformed': ('origin', ORIGIN_URL, ['refs/heads/main ' + GRANTED])}


@pytest.mark.parametrize('case', list(HOOK_LINES))
def test_the_hook_applies_a_grant_only_to_its_sha_fast_forward_onto_origin_main(pushed, monkeypatch, case):
    """Test 5: the hook's own lines; ancestry asked of a fake (no git here): ORIGIN_AT is no ancestor."""
    seat(pushed)
    seat_role(pushed, 'dev', '2')
    set_rights(pushed, grants=[grant_row('dev', kind='role')])
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    asked = []
    monkeypatch.setattr(role_fence, 'is_ancestor', lambda root, older, newer: asked.append(older) or older != ORIGIN_AT)
    monkeypatch.setattr(role_fence, 'origin_push_url', lambda root: ORIGIN_URL)
    assert role_fence.push_gate(pushed, CLAUDE_B, [line()], 'origin', ORIGIN_URL) == 0  # a new ref
    assert role_fence.push_gate(pushed, CLAUDE_B, [line(remote_sha=ELSEWHERE)], 'origin', ORIGIN_URL) == 0  # ff
    assert asked == [ELSEWHERE]
    remote, url, lines = HOOK_LINES[case]
    assert role_fence.push_gate(pushed, CLAUDE_B, lines, remote, url) == 1
    assert role_fence.push_gate(pushed, CLAUDE_B, [line()]) == 1  # no remote named: grants never apply
    asked.clear()
    assert role_fence.push_gate(pushed, CLAUDE_B, [line(ELSEWHERE, remote_sha=ORIGIN_AT)], 'origin', ORIGIN_URL) == 1
    assert asked == []  # TR-F2: git asked only for an update that could match a grant


def test_bad_json_in_either_key_ignores_grants_and_keeps_the_coordinator(pushed):
    """Test 7: the coordinator seat check never reads these keys; a grant fails closed."""
    seat(pushed)
    set_rights(pushed, listed=['qa'], grants=[grant_row('2')])
    with _writing(pushed) as conn:
        conn.execute('UPDATE settings SET value = ? WHERE key IN (?, ?)',
                     ('{not json', role_fence.PUSH_GRANTS_KEY, role_fence.PUSH_ROLES_KEY))
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK, push=pushing(GRANTED)) is None
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK, push=pushing(GRANTED)) == held_by('1')


def test_hook_git_asks_drop_command_line_config(monkeypatch):
    """RR-F1: `git -c remote.origin.pushurl=X push` reaches the hook as GIT_CONFIG_* env; the URL and ancestry asks
    read config files only, so a -c URL never agrees with itself."""
    for key in ('GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT', 'GIT_CONFIG_KEY_0', 'GIT_CONFIG_VALUE_0'):
        monkeypatch.setenv(key, 'x')
    monkeypatch.setenv('GIT_DIR_KEEP_ME', 'y')
    cleaned = role_fence.file_config_env()
    assert not {'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT', 'GIT_CONFIG_KEY_0', 'GIT_CONFIG_VALUE_0'} & set(cleaned)
    assert cleaned.get('GIT_DIR_KEEP_ME') == 'y'


def test_prepush_store_newer_than_this_code_refuses_bound_or_not(pushed, monkeypatch):
    """j727 D5b: a rollback left the store above the schema this code knows: rows it would ignore may restrict
    powers, so the fence fails closed (no binding too); the owner's console proof still passes; an unreadable known
    schema refuses."""
    known = role_fence.known_schema()
    assert known == store.SCHEMA_VERSION  # read from the sibling file's bytes: one source
    assert push_as(pushed, {}, CODEX_WALK) is None  # at the known schema: unbound allows, as before
    with closing(sqlite3.connect(pushed / DATABASE)) as conn:
        conn.execute(f'PRAGMA user_version = {known + 1}')
        conn.commit()
    newer = role_fence.STORE_NEWER.format(found=known + 1, known=known)
    assert push_as(pushed, {}, CODEX_WALK) == newer
    assert push_as(pushed, CLAUDE_A, CLAUDE_WALK) == newer
    assert push_as(pushed, {}, SHELL_WALK, Console) is None  # owner at the console
    monkeypatch.setattr(role_fence, 'STORE_SOURCE', 'no_such_store.py')
    assert push_as(pushed, {}, CODEX_WALK) == role_fence.SCHEMA_UNKNOWN.format(source='no_such_store.py')


# -- the owner's fence switch and git under VS Code (j728 W2, D2) ---------------------------------------------------------

EDITOR_WALK = [identity.Proc(40, 30, 'python.exe', 8, ''), identity.Proc(30, 20, 'sh.exe', 7, ''),
               identity.Proc(20, 11, 'git.exe', 6, ''), identity.Proc(11, 1, 'Code.exe', 4, '')]  # Source Control
TERMINAL_GIT = [identity.Proc(40, 20, 'python.exe', 8, ''), identity.Proc(20, 12, 'git.exe', 6, ''),
                identity.Proc(12, 11, 'pwsh.exe', 5, ''), identity.Proc(11, 1, 'Code.exe', 4, '')]  # its terminal


def fence_value(folder, value=None, raw=None):
    """role_fence_off set as JSON (`value`) or as raw text (`raw`: bad JSON)."""
    with _writing(folder) as conn:
        store.set_setting(conn, role_fence.ROLE_FENCE_OFF_KEY, value)
        if raw is not None:
            conn.execute('UPDATE settings SET value = ? WHERE key = ?', (raw, role_fence.ROLE_FENCE_OFF_KEY))


def test_fence_off_allows_every_push_with_its_basis_and_a_bad_value_keeps_it_on(pushed):
    """j728 W2: the owner's switch reads a claimed seat as unbound: the gate allows any caller without asking the code,
    role_check names the basis. Bad JSON or a value of the wrong shape = fence on, refused as before."""
    seat(pushed, member_rows=((1, 'claude'), (2, 'claude')))
    fence_value(pushed, ['coordinator'])
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK) is None
    assert push_as(pushed, {}, CODEX_WALK) is None
    said: list[str] = []
    with _writing(pushed) as conn:
        assert role.role_check('push', commands.OTHER, conn, lambda: False, None, said) is None
    assert said == [role_fence.fence_off_basis('coordinator')]
    for value, raw in ((None, '{not json'), ('coordinator', None), ({'coordinator': True}, None), ([], None),
                       (['coordinator', 5], None), (['coordinator', ''], None)):
        fence_value(pushed, value, raw)
        assert push_as(pushed, CLAUDE_B, CLAUDE_WALK) == held_by('1'), (value, raw)
        with _writing(pushed) as conn:
            assert role_fence.fence_off(conn) == []


def test_fence_off_never_lifts_the_store_newer_refusal(pushed):
    """j728 W2: the store-newer refusal (j727 D5b) stays above the switch: a rollback's store refuses with it on."""
    seat(pushed)
    fence_value(pushed, ['coordinator'])
    known = role_fence.known_schema()
    with closing(sqlite3.connect(pushed / DATABASE)) as conn:
        conn.execute(f'PRAGMA user_version = {known + 1}')
        conn.commit()
    newer = role_fence.STORE_NEWER.format(found=known + 1, known=known)
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK) == newer
    with closing(sqlite3.connect(pushed / DATABASE)) as conn:
        assert role_fence.fence_rule('push', commands.OTHER, conn, lambda: False) == newer


def test_git_under_vs_code_refused_at_once_with_the_powershell_line(pushed):
    """j728 D2: git run by VS Code itself has no console for the code: refused at once (console factory never called)
    with the refusal plus the PowerShell line; its integrated terminal's git still asks the code. Store newer: same."""
    seat(pushed)
    assert push_as(pushed, {}, EDITOR_WALK) == f"{held_by('1')}\n{role_fence.EDITOR_GIT_LINE}"
    assert push_as(pushed, {}, TERMINAL_GIT, Console) is None  # the owner types the code
    assert push_as(pushed, CLAUDE_B, CLAUDE_WALK + EDITOR_WALK[2:]) == held_by('1')  # a harness above: no such line
    known = role_fence.known_schema()
    with closing(sqlite3.connect(pushed / DATABASE)) as conn:
        conn.execute(f'PRAGMA user_version = {known + 1}')
        conn.commit()
    newer = role_fence.STORE_NEWER.format(found=known + 1, known=known)
    assert push_as(pushed, {}, EDITOR_WALK) == f'{newer}\n{role_fence.EDITOR_GIT_LINE}'


# -- the push of the Codex chat that holds the seat ----------------------------------------------------------------------

THREAD = 'thread-1'
CHAT = {'CODEX_THREAD_ID': THREAD}
OLD, NEW = 'a' * 40, 'b' * 40
MAIN_LINE = f'refs/heads/main {NEW} refs/heads/main {OLD}'


@pytest.fixture
def chat_seat(pushed, monkeypatch):
    """The seat held by thread-1's chat; git answers origin's URL and that NEW follows OLD, nothing else."""
    seat_codex(pushed, thread_hash=hashlib.sha256(THREAD.encode()).hexdigest())
    monkeypatch.setattr(role_fence, 'origin_push_url', lambda root: 'url-of-origin')
    monkeypatch.setattr(role_fence, 'is_ancestor', lambda root, older, newer: (older, newer) == (OLD, NEW))
    return pushed


def chat_push(folder, env=CHAT, walk=CODEX_WALK, lines=(MAIN_LINE,), remote='origin', url='url-of-origin'):
    push = role_fence.push_of(list(lines) if lines is not None else None, remote, folder, url)
    return push_as(folder, env, walk, push=push)


def test_a_seated_codex_chat_pushes_in_one_shape_alone(chat_seat):
    """Fault: the seat's proof opens any push, not the one push-main makes."""
    good = f'refs/heads/good {NEW} refs/heads/good {OLD}'
    assert chat_push(chat_seat) is None and chat_push(chat_seat, lines=(good, MAIN_LINE)) is None
    other = f'refs/heads/x {NEW} refs/heads/x {OLD}'
    for refused in ({'lines': (other,)}, {'lines': (MAIN_LINE, other)}, {'lines': ()}, {'lines': None}, {'lines': ('x y',)},
                    {'lines': (f'refs/tags/v1 {NEW} refs/tags/v1 {OLD}',)},
                    {'lines': (f'(delete) {role_fence.ZERO_SHA} refs/heads/main {OLD}',)},
                    {'lines': (f'refs/heads/main {OLD} refs/heads/main {NEW}',)},  # forced, or a sha not here
                    {'lines': (f'refs/heads/good {NEW} refs/heads/good {role_fence.ZERO_SHA}',)},
                    {'remote': 'fork'}, {'url': 'another-url'}):
        said = chat_push(chat_seat, **refused)  # never told that it may only read: the seat is its own
        assert said and said.endswith(role_fence.MAYBE_YOURS.format(role='coordinator')), refused


def test_no_other_codex_caller_pushes_by_the_seat(chat_seat, monkeypatch):
    """Fault: a weaker proof, another chat, a former one or an old token pushes main."""
    old_token = {'SINTER_ROLE_FENCE': 'tok'}
    callers = {'other chat': ({'CODEX_THREAD_ID': 'thread-2', **old_token}, CODEX_WALK), 'no thread': (old_token, CODEX_WALK),
               'by env alone': (CHAT, SHELL_WALK), 'unreadable walk': (CHAT, None),
               'sub-agent': ({**CHAT, 'CODEX_SESSION_ID': 'its-own'}, CODEX_WALK), 'under claude': (CHAT, UNDER_CLAUDE),
               'claude under codex': (CHAT, [*CLAUDE_WALK, *CODEX_WALK]),
               'worker': ({**CHAT, identity.SESSION_ENV: SID_A}, CODEX_WALK)}
    for who, (env, walk) in callers.items():
        assert chat_push(chat_seat, env, walk), who
    with _writing(chat_seat) as conn:  # a stored token of an older version opens nothing
        conn.execute('UPDATE role_bindings SET fence_hash = ?', (hashlib.sha256(b'tok').hexdigest(),))
    assert chat_push(chat_seat, callers['other chat'][0])
    changes = {'left': "UPDATE chat_members SET state = 'left'", 'revoked': "UPDATE chat_members SET state = 'revoked'",
               'left the role': "UPDATE role_members SET left_at = 'x'", 'seat moved': "UPDATE role_bindings SET holder = '1'",
               'vacant': 'UPDATE role_bindings SET holder = NULL', 'no table': 'ALTER TABLE chat_members RENAME TO away'}
    db = chat_seat / DATABASE
    whole = db.read_bytes()
    for what, change in changes.items():
        with closing(sqlite3.connect(db)) as conn:
            conn.execute(change)
            conn.commit()
        assert chat_push(chat_seat), what
        db.write_bytes(whole)
    assert chat_push(chat_seat) is None
    with _writing(chat_seat) as conn:  # a push role and a grant, and no seat: neither opens to a Codex chat
        conn.execute("UPDATE role_bindings SET holder = '1'")
        conn.execute("INSERT INTO role_members SELECT 'dev', member_id, session_row, harness, pid, proc_start, label, joined_at, "
                     "joined_how, left_at, chat_member FROM role_members WHERE harness = 'codex'")
        roles.move_seat(conn, 'dev', None, holder=CODEX_SEAT, reserved_for=None, fence_hash=None, claim_tip=None, since=SEATED)
        store.set_setting(conn, role_fence.PUSH_ROLES_KEY, ['dev'])
        ends = role_fence.utc_stamp(datetime.now(timezone.utc) + timedelta(minutes=9))
        store.set_setting(conn, role_fence.PUSH_GRANTS_KEY, [
            {'id': 'g1', 'to_kind': 'role', 'to': 'dev', 'sha': NEW, 'ref': role_fence.GRANT_REF, 'at': ends, 'expires': ends}])
    assert chat_push(chat_seat)


def test_the_hooks_modules_load_without_sinters_own():
    """Fault: a push hook that needs a module an old or half install lacks."""
    code = ('import sys\n'
            'class Closed:\n'
            '    def find_spec(self, name, path=None, target=None):\n'
            '        if name.startswith("sessions") or name == "harness_table": raise ImportError(name)\n'
            'sys.meta_path.insert(0, Closed())\n'
            'import prepush_scan, privacy_hooks, role_fence, sqlite3\n'
            'conn = sqlite3.connect(":memory:")\n'
            'conn.executescript("CREATE TABLE chat_members (member_id, harness, thread_hash, state);"\n'
            '    "CREATE TABLE role_members (role, member_id, harness, left_at, chat_member);"\n'
            '    "CREATE TABLE role_bindings (role, holder);"\n'
            f'    "INSERT INTO chat_members VALUES (1, \'codex\', \'{hashlib.sha256(b"x").hexdigest()}\', \'member\');"\n'
            '    "INSERT INTO role_members VALUES (\'coordinator\', 2, \'codex\', NULL, 1);"\n'
            '    "INSERT INTO role_bindings VALUES (\'coordinator\', 2)")\n'
            'print(role_fence.chat_proof(conn, {"CODEX_THREAD_ID": "x"}, '
            '[role_fence.identity.Proc(1, 0, "codex.exe", 1, "")], "coordinator"))\n')
    ran = subprocess.run([sys.executable, '-c', code], cwd=Path(role_fence.__file__).parent, capture_output=True, text=True)
    assert (ran.returncode, ran.stdout.strip()) == (0, 'True'), ran.stderr

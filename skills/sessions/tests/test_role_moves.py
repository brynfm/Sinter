"""A building role's work moves with its seat through role release, claim and takeover. Walk, console, git and process
answers injected; every database in the test's temp folder."""
import json
import re
import threading
from datetime import timedelta

import pytest

import role_facts as facts
import role_identity as identity
import role_note_text as note_text
import sessions_notes_store as notes_store
import sessions_role_release as hand
import sessions_role_seat as seat_mod
import sessions_role_shelf as shelf
import sessions_role_store as roles
import sessions_role_tasks as role_tasks
import sessions_role_work as work
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, cli, project, write_record
from sessions_ask_items import DECIDED
from sessions_base import _parse_stamp, _stamp
from sessions_external import PRIVATE_NAMES
from sessions_files import _payload, _reading, _writing, load_session_files
from test_role_adopt import CHAT, codex_chat
from test_role_commands import CLAUDE_WALK, SHELL_WALK, Console, run
from test_role_work import ask, job, note, open_of, stuck, wait

ROLE = 'terrain'


@pytest.fixture
def git(monkeypatch):
    """git's and the test record's answers by their words; the main tree alone, clean, unless a test adds."""
    said = {'worktree': '', 'status': '', 'rev-parse': '', 'for-each-ref': '', 'log': '', '--json': '{}', 'before': None}

    def answer(argv, cwd):
        if said['before'] and 'for-each-ref' in argv:
            hook, said['before'] = said['before'], None
            hook()
        found = next(said[word] for word in ('--json', 'worktree', 'rev-parse', 'for-each-ref', 'log', 'status')
                     if word in argv)
        return 0, found(cwd) if callable(found) else found
    monkeypatch.setattr(facts, '_run', answer)
    monkeypatch.setattr(seat_mod, '_main_tip', lambda project: None)
    return said


@pytest.fixture
def folder(tmp_path, monkeypatch, git):
    """Rows 1, 2 and 3 (acme-a, -b, -c), Claude members of terrain; 1 holds it."""
    found = project(tmp_path)
    (found / '.git').mkdir()
    write_record(tmp_path, 100, SID_A)  # its agents can be counted
    monkeypatch.chdir(found)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: False)
    with _writing(found) as conn:
        for row, sid in enumerate((SID_A, SID_B, SID_C), 1):
            conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (sid, f'acme-{"abc"[row - 1]}'))
            member(conn, ROLE, str(row))
        seat(conn, ROLE, '1')
    return found


def member(conn, role, member_id, harness='claude'):
    roles.add_member(conn, roles.Member(role, member_id, int(member_id) if harness == 'claude' else None, harness, None,
                                        None, member_id, '2026-12-14T10:00', 'session', None))


def seat(conn, role, holder):
    roles.move_seat(conn, role, None, holder=holder, reserved_for=None, fence_hash=None, claim_tip=None,
                    since='2026-12-14T10:00')


def answered(conn, number):
    """Row 1's question decided by the coordinator, not read yet: every column the table asks for."""
    needed = [row[1] for row in conn.execute('PRAGMA table_info(ask_answers)') if row[3] and row[4] is None]
    values = {**{name: '2026-12-22T09:00:00Z' for name in needed}, 'session': 1, 'id': number, 'by': DECIDED}
    conn.execute(f"INSERT INTO ask_answers ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                 tuple(values.values()))


def work_of(folder):
    """Everything a refused move must leave as it was."""
    with _reading(folder) as conn:
        return [[tuple(row) for row in conn.execute(f'SELECT * FROM {table}')] for table in (
            'jobs', 'notes', 'asks', 'ask_answers', 'waits', 'role_bindings', 'role_notes', 'sessions', 'settings')]


def copies(folder):
    backup = folder / '.claude' / 'session-roles' / 'backup'
    return sorted(path.name for path in backup.iterdir()) if backup.is_dir() else []


def confirm(tmp_path, capsys, *more, now=NOW):
    """The role's first release: the list, then the line it prints."""
    assert run(tmp_path, 'release', ROLE, *more, now=now) == 1
    listed = capsys.readouterr().out
    code = re.search(r'--confirm ([0-9a-f]{8})$', listed.strip()).group(1)
    return listed, run(tmp_path, 'release', ROLE, *more, '--confirm', code, now=now)


def older_copy(folder, holder=None, to=None):
    """An older copy of this program on the same database moves the seat: its log and note, never the work."""
    with _writing(folder) as conn:
        seen, at = roles.binding(conn, ROLE), '2026-12-23T09:00:00+0000'
        revision = roles.move_seat(conn, ROLE, seen.revision, holder=holder, reserved_for=to, fence_hash=None,
                                   claim_tip=None, since=at)
        roles.log(conn, at, ROLE, revision, holder or seen.holder, 'claim' if holder else 'release', {})
        if holder is None:
            roles.write_note(conn, ROLE, revision, seen.holder, at, {}, 'Released as before.')


@pytest.mark.parametrize('older', [None, 'claim', 'release'])
def test_a_role_goes_to_another_chat_and_back_with_all_its_work(folder, tmp_path, capsys, older):
    with _writing(folder) as conn:
        jobs = {job(conn, 1, 'Slope', current=1), job(conn, 1, 'River', 'next', next_rank=0), job(conn, 1, 'Moss')}
        note(conn, 1, 'Seed changed', on=min(jobs))
        ask(conn, 1, 3, 'Which seed?')
        wait(conn, 1, 3, SID_C, 'the rivers')
        wait(conn, 2, 3, SID_C, 'its own thing')
        theirs = job(conn, 2, 'Roads')
    listed, code = confirm(tmp_path, capsys, '--to', 'Acme-B', '--text', 'Go on with j1.')
    released = capsys.readouterr().out
    assert code == 0 and 'jobs that go: 3' in listed and 'pre-role-terrain-' in released
    assert 'only Claude and Codex chats take this role' in listed
    with _reading(folder) as conn:
        assert open_of(conn, work.shelf_row(conn, ROLE)) == jobs and not open_of(conn, 1)
    if older == 'claim':
        older_copy(folder, holder='2')
        assert run(tmp_path, 'show', ROLE) == 0
        said = '3 open jobs are left on its shelf though acme-b holds it. In acme-b: sessions.py role release terrain'
        assert said in capsys.readouterr().out
        with _reading(folder) as conn:
            assert said in shelf.coordinator_lines(conn, NOW)[0]
        assert run(tmp_path, 'release', ROLE, '--mine', f'j{theirs}', '--text', 'Go on with j1. Which seed?',
                   sid=SID_B) == 0
        capsys.readouterr()
    assert run(tmp_path, 'claim', ROLE, sid=SID_B, extra=None) == 0
    claimed = capsys.readouterr().out
    assert 'Which seed?' in claimed and 'Go on with j1.' in claimed  # the note, with the question taken back
    kept, noted = ('the rivers', 'its own thing') if older == 'claim' else ('its own thing', 'the rivers')
    assert f'was waiting on someone for: {noted}' in claimed  # a chat, and a shelf, has room for one wait
    with _reading(folder) as conn:
        assert open_of(conn, 2) == {*jobs, theirs} and work.own_jobs(conn, 2) == {theirs}
        assert conn.execute('SELECT job FROM waits WHERE session = 2').fetchone()[0] == kept
    staying = {theirs}
    if older == 'release':
        with _writing(folder) as conn:
            ask(conn, 2, 5, 'Which moss?')
        older_copy(folder, to='3')
    else:
        with _writing(folder) as conn:
            staying.add(kept := job(conn, 2, 'Fences'))
        assert run(tmp_path, 'release', ROLE, '--to', '3', '--mine', f'j{kept}', sid=SID_B) == 0  # asks for no list
        with _reading(folder) as conn:
            assert work.own_jobs(conn, 2) == staying
    capsys.readouterr()
    assert run(tmp_path, 'claim', ROLE, sid=SID_A) == 1  # reserved for another, released by another
    assert 'role claim terrain --takeover --to <chat>' in capsys.readouterr().out
    assert run(tmp_path, 'claim', ROLE, sid=SID_B) == 0  # its target never came: the releaser takes it back
    if older == 'release':
        older_copy(folder, to='1')
    else:
        assert run(tmp_path, 'release', ROLE, '--to', '1', sid=SID_B) == 0
    capsys.readouterr()
    assert run(tmp_path, 'claim', ROLE) == 0
    if older == 'release':  # the question taken back is in the note, beside what the releaser wrote
        claimed = capsys.readouterr().out
        assert 'Which moss?' in claimed and 'Released as before.' in claimed
    with _reading(folder) as conn:
        assert open_of(conn, 1) == jobs and open_of(conn, 2) == staying and not open_of(conn, work.shelf_row(conn, ROLE))
        assert not work.own_jobs(conn, 1) and work.own_jobs(conn, 2) == staying  # --mine keeps them for good
        assert conn.execute('SELECT COUNT(*) FROM notes WHERE owner = 1').fetchone()[0] == 1
        assert conn.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 3 + len(staying)
    assert len(copies(folder)) == 1  # of the first move alone


@pytest.mark.parametrize('to, waits, how', [((), 'nobody holds it', 'Nobody holds terrain'),
                                            (('--to', '2'), 'waiting for acme-b', 'terrain waits for acme-b')])
def test_a_released_role_reads_as_waiting_with_its_jobs(folder, tmp_path, capsys, to, waits, how):
    with _writing(folder) as conn:
        first, second = job(conn, 1, 'Slope'), job(conn, 1, 'River')
        stuck(conn, 3, 'the slope', SID_A)
        wait(conn, 3, 1, SID_A, 'the river')
    _, code = confirm(tmp_path, capsys, *to, '--text', '\n'.join(f'line {number}' for number in range(70)))
    assert code == 0 and cli(tmp_path, 'jobs', '--all', CLAUDE_CODE_SESSION_ID=SID_A) == 0
    listed = capsys.readouterr().out
    assert listed.count(f'terrain ({waits})') == 2 and 'role-ter' not in listed.partition('j1  ')[2]
    files = load_session_files(folder)
    assert files[SID_C].waiting.on_name == f'terrain ({waits})'
    assert _payload(files[SID_C], SID_C)['waiting']['on'] == ROLE  # never stored
    assert run(tmp_path, 'show', ROLE) == 0
    shown = capsys.readouterr().out
    assert f'{ROLE}: {waits} since' in shown and f'2 open jobs (j{first}, j{second})' in shown
    assert 'member acme-a (claude, 1), standby' in shown and '--takeover --to 1' not in shown  # it may take it back
    assert run(tmp_path, 'show', ROLE, '--json') == 0
    assert json.loads(capsys.readouterr().out)['roles'][0]['work']['openJobs'] == [first, second]
    with _reading(folder) as conn:
        lines = note_text.session_role_lines(conn, SID_A)
        assert how in lines[0] and 'with 2 open jobs' in lines[0] and f'role claim {ROLE}' in lines[0]
        assert len(shelf.coordinator_lines(conn, NOW)) == (0 if to else 1)  # a reservation just made is no news
        assert len(shelf.coordinator_lines(conn, NOW + timedelta(days=2))) == 1
    assert run(tmp_path, 'claim', ROLE, sid=SID_B) == 0
    with _reading(folder) as conn:
        cut = note_text.session_role_lines(conn, SID_B)
    assert cut[2].startswith('line 0') and cut[-1] == note_text.NOTE_CUT.format(role=ROLE)


def test_two_chats_claim_at_once_and_the_work_lands_on_one(folder, tmp_path, monkeypatch, capsys):
    with _writing(folder) as conn:
        jobs = {job(conn, 1, 'Slope'), job(conn, 1, 'River')}
        conn.execute('UPDATE jobs SET current = 1 WHERE id = ?', (max(jobs),))
        store.new_project(conn, 'Hills', 1, '2026-12-01', None, '', '2026-12-01T10:00:00Z', 'command')
        conn.execute('INSERT INTO coordinator (only, data) VALUES (1, ?)', (json.dumps({'holder': SID_A}),))
    monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: True)  # a first move: two copies
    before = work_of(folder)
    assert run(tmp_path, 'claim', ROLE, sid=SID_B) == 1 and '--because "<why>"' in capsys.readouterr().out
    assert work_of(folder) == before and copies(folder) == []
    barrier, codes, real = threading.Barrier(2), {}, hand.take_snapshot

    def together(*given):  # both have planned; then both race for the write
        made = real(*given)
        barrier.wait(20)
        return made
    monkeypatch.setattr(hand, 'take_snapshot', together)
    threads = [threading.Thread(target=lambda sid=sid: codes.__setitem__(
        sid, run(tmp_path, 'claim', ROLE, '--because', 'it closed', sid=sid))) for sid in (SID_B, SID_C)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert sorted(codes.values()) == [0, 1]
    winner = 2 if codes[SID_B] == 0 else 3
    said = seat_mod.HELD.format(role=ROLE, member='acme-b' if winner == 2 else 'acme-c', harness='claude')
    assert capsys.readouterr().out.splitlines().count(said) == 1
    with _reading(folder) as conn:
        assert open_of(conn, winner) == jobs and not open_of(conn, 1) and not open_of(conn, 5 - winner)
        for query, count in (('SELECT at FROM job_history', 4), ('SELECT at FROM project_history', 2),
                             ('SELECT created_at FROM notes', 1)):  # the form every reader of these takes
            stamps = [found[0] for found in conn.execute(query)]
            assert len(stamps) == count and all(map(_parse_stamp, stamps)), (query, stamps)
    assert len(copies(folder)) == 1


REFUSED = ['answered meanwhile', 'agents running', 'dirty own worktree', 'submodule in own worktree', 'wrong list', 'job arrives meanwhile',
           'non-Claude target', 'second role', 'proof fails', 'coordinator with a new flag', 'two chats of one name',
           'no chat of that name', 'closed holder opened again', 'claimant took a role', 'takeover target took a role']
RIGHT_LIST = ('answered meanwhile', 'agents running', 'dirty own worktree', 'submodule in own worktree', 'job arrives meanwhile', 'proof fails')


@pytest.mark.parametrize('why', REFUSED)
def test_a_refused_move_changes_nothing(folder, tmp_path, monkeypatch, capsys, git, why):
    argv, said, sid = ['release', ROLE, '--confirm', '00000000'], hand.CHANGED, SID_A
    with _writing(folder) as conn:
        number = job(conn, 1, 'Slope')
        ask(conn, 1, 3, 'Which seed?')
        if why == 'second role':
            member(conn, 'roads', '1')
            seat(conn, 'roads', '1')
            said = 'acme-a holds terrain and roads'
        if why == 'non-Claude target':
            member(conn, ROLE, 'pi-1a2b3c4d', 'pi')
            work.make_shelf(conn, ROLE)
            argv, said = ['release', ROLE, '--to', 'pi-1a2b3c4d'], 'moving work to Pi comes later'
        if why == 'coordinator with a new flag':
            for chat in '12':
                member(conn, roles.COORDINATOR, chat)
            seat(conn, roles.COORDINATOR, '1')
            argv = ['release', roles.COORDINATOR, '--to', '2', '--unfinished']
            said = hand.FLAGS_REFUSED.format(role=roles.COORDINATOR)
        if why == 'two chats of one name':
            conn.execute("UPDATE sessions SET name = 'acme-b' WHERE id = 3")
            argv, said = ['release', ROLE, '--to', 'acme-b'], 'name one by its id, acme-b (2), acme-b (3)'
        if why == 'no chat of that name':
            argv = ['release', ROLE, '--to', 'acme-x']
            said = 'acme-x is not a member of terrain. Its members: acme-a (1), acme-b (2), acme-c (3)'
        if why.endswith('took a role'):
            for role in ('roads', 'water'):
                member(conn, role, '2')
            said = 'acme-b holds roads'
        if why == 'proof fails':
            conn.execute("CREATE TRIGGER stays BEFORE UPDATE OF owner ON jobs BEGIN SELECT RAISE(IGNORE); END")
            said = 'its work would not have arrived whole'
    if why in RIGHT_LIST:
        assert run(tmp_path, 'release', ROLE) == 1
        argv = ['release', ROLE, '--confirm', re.search(r'--confirm (\w+)', capsys.readouterr().out).group(1)]
    if why == 'agents running':
        monkeypatch.setattr(hand, 'agents_running', lambda record, saved: 2)
        said = hand.UNFINISHED.format(role=ROLE) + '\n  2 agents of this chat still running'
    if why.endswith('own worktree'):
        tree = tmp_path / 'trees' / 'slope'
        tree.mkdir(parents=True)
        git['worktree'] = (f'worktree {folder}\nHEAD a\nbranch refs/heads/main\n\n'
                           f'worktree {tree}\nHEAD b\nbranch refs/heads/j{number}-slope\n')
        git['rev-parse'], git['status'] = str(tree / 'git'), ' M slope.py\n'
        said = f'{hand.UNFINISHED.format(role=ROLE)}\n  1 uncommitted file in {tree.as_posix()}: slope.py'
        if why.startswith('submodule'):  # git is silent about work in there
            git['status'] = ''
            monkeypatch.setattr(hand.git_start, 'holds_another', lambda by_main: True)
            said = f'{tree.as_posix()} could not be checked: it holds a submodule'
    expected = []

    def meanwhile():
        with _writing(folder) as conn:
            if why == 'answered meanwhile':
                answered(conn, 3)
            elif why.endswith('took a role'):
                seat(conn, 'roads', '2')
            else:
                job(conn, 1, 'Moss')
        expected.extend(work_of(folder))
    if why in ('answered meanwhile', 'job arrives meanwhile'):
        git['before'] = meanwhile
    if why == 'answered meanwhile':
        said = 'a3 is answered: read it first (sessions.py ask --decision a3)'
    if why == 'closed holder opened again':  # gone when read, running again inside the write
        gone = iter([True, False])
        monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: next(gone))
        argv, sid = ['claim', ROLE, '--because', 'it closed'], SID_B
        said = seat_mod.HELD.format(role=ROLE, member='acme-a', harness='claude')
    if why == 'claimant took a role':
        monkeypatch.setattr(seat_mod, '_main_tip', lambda project: meanwhile())
        argv, sid = ['claim', 'water'], SID_B
    if why == 'takeover target took a role':
        class Slow(Console):
            def ask(self, prompt, seconds):
                meanwhile()
                return super().ask(prompt, seconds)
        monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
        monkeypatch.setattr(identity, 'open_console', Slow)
        argv, sid = ['claim', ROLE, '--takeover', '--to', '2'], None
    before = work_of(folder)
    code = cli(tmp_path, 'role', *argv, **({'CLAUDE_CODE_SESSION_ID': sid, 'CLAUDE_PID': '100'} if sid else {}))
    assert code != 0 and said in capsys.readouterr().out
    assert work_of(folder) == (expected or before) and copies(folder) == []


def test_the_user_moves_a_silent_chats_role_with_its_unread_answer_left(folder, tmp_path, monkeypatch, capsys):
    with _writing(folder) as conn:
        number = job(conn, 1, 'Slope')
        ask(conn, 1, 4, 'Which colour?')
        answered(conn, 4)
        stuck(conn, 1, 'needs the seed', 'user')
        conn.execute('UPDATE statuses SET stuck_job = ? WHERE session = 1', (number,))
    typed = []

    class Watched(Console):
        def ask(self, prompt, seconds):
            typed.append(list(self.shown))
            return super().ask(prompt, seconds)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', Watched)
    assert run(tmp_path, 'claim', ROLE, '--takeover', '--to', '2', sid=None) == 0
    assert any(f'j{number} Slope' in line for line in typed[0]) and any('a4' in line for line in typed[0])
    with _reading(folder) as conn:
        assert open_of(conn, 2) == {number}
        assert conn.execute('SELECT session FROM asks WHERE id = 4').fetchone()[0] == 1
        written = roles.latest_note(conn, ROLE)
        moved = conn.execute("SELECT detail FROM role_log WHERE action = 'work moved'").fetchone()[0]
    assert written.text == note_text.COULD_NOT_WRITE and 'needs the seed' in written.facts['stuck']
    assert json.loads(moved)['jobs'] == [number] and len(copies(folder)) == 1


def coordinated(folder, count):
    """acme-c coordinates; the role's holder has a grant with `count` tasks left and one plan item, for its job."""
    with _writing(folder) as conn:
        number = job(conn, 1, 'Slope', current=1)
        conn.execute('INSERT INTO coordinator (only, data) VALUES (1, ?)', (json.dumps({
            'holder': SID_C, 'grants': {SID_A: {'name': 'acme-a', 'count': count + 1, 'granted': '2026-12-14T10:00:00Z',
                                                'tasks': f'j{number}, the hidden cave'}},
            'plan': [{'id': 'p1', 'sessionId': SID_A, 'name': 'acme-a', 'count': 1, 'tasks': f'j{number}',
                      'state': 'granted', 'at': '2026-12-14T10:00:00Z'}]}),))
        started(conn, 1, NOW - timedelta(days=1))


def started(conn, row, at, granted='2026-12-14T10:00:00Z'):
    conn.execute("INSERT INTO starts (session, position, day, task, at, started_by, grant_stamp) VALUES (?, "
                 "(SELECT COUNT(*) FROM starts), 'd1', 'Slope', ?, 'grant', ?)", (row, _stamp(at), granted))


def granted(folder, change):
    with _writing(folder) as conn:
        data = json.loads(conn.execute('SELECT data FROM coordinator').fetchone()[0])
        data['grants'] = change
        conn.execute('UPDATE coordinator SET data = ?', (json.dumps(data),))


def told(folder):
    with _reading(folder) as conn:
        return [(found['title'], found['text']) for found in notes_store.unread_notes(conn, (3,))]


def test_the_coordinator_has_one_note_of_who_holds_a_role_and_that_its_grant_ended(folder, tmp_path, monkeypatch,
                                                                                 capsys):
    coordinated(folder, 2)
    other = 'terrain-b has a new holder', 'Of another role.'
    with _writing(folder) as conn:
        notes_store.add_note(conn, 3, *other, 'notice', 'notice', '2026-12-14T10:00:00Z')
    listed, code = confirm(tmp_path, capsys)
    assert code == 0 and '  its grant (2 tasks) ends' in listed.splitlines()
    assert 'With it: 1 job (j1), 1 plan item (p1), its grant (2 tasks) ends' in capsys.readouterr().out
    assert told(folder) == [other]  # nobody holds it yet
    ended = 'Its grant (2 tasks) ended at the switch: grant terrain when it should go on.'
    waits = 'p1 waits for it: the next advance grants it.'
    assert run(tmp_path, 'claim', ROLE, '--dry-run', sid=SID_B) == 0 and told(folder) == [other]
    capsys.readouterr()
    assert run(tmp_path, 'claim', ROLE, sid=SID_B) == 0 and role_tasks.TOLD in capsys.readouterr().out
    assert told(folder) == [other, ('terrain has a new holder', f'acme-b holds terrain now. {ended} {waits}')]
    before = told(folder)
    assert run(tmp_path, 'claim', ROLE) == 1 and told(folder) == before  # acme-b holds it
    assert run(tmp_path, 'release', ROLE, sid=SID_B) == 0 and run(tmp_path, 'claim', ROLE) == 0
    ended = 'An earlier switch ended its grant (2 tasks): grant terrain if it was not granted since.'
    assert told(folder) == [other, ('terrain has a new holder', f'acme-a holds terrain now. {ended} {waits}')]
    monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: True)
    assert run(tmp_path, 'claim', ROLE, '--because', 'The moss is late', sid=SID_B) == 0
    assert told(folder) == [other, ('terrain has a new holder', f'acme-b holds terrain now. {ended} {waits}\nacme-b took '
                                    'terrain from acme-a, which is closed and never handed it over. Jobs: j1. Why: The '
                                    'moss is late')]
    old, new = (2, SID_B, 'acme-b'), (1, SID_A, 'acme-a')
    for since in ('used up', 'has one', 'started, gone since'):  # the role had a grant after the note that says one ended
        with _writing(folder) as conn:
            conn.execute("UPDATE notes SET text = ? WHERE read_at IS NULL AND title = 'terrain has a new holder'", (ended,))
            if since != 'has one':
                started(conn, old[0], NOW + timedelta(hours=1 if 'gone' in since else -1), 'g1')
        with_one = {'used up': old[1], 'has one': new[1]}.get(since)
        granted(folder, {with_one: {'name': 'x', 'count': 1, 'tasks': 'j1', 'granted': 'g1' if with_one == old[1] else 'g2'}}
                if with_one else {})
        capsys.readouterr()
        assert run(tmp_path, 'release', ROLE, sid=old[1]) == 0 and 'its grant' not in capsys.readouterr().out
        assert run(tmp_path, 'claim', ROLE, sid=new[1]) == 0
        assert told(folder) == [other, ('terrain has a new holder', f'{new[2]} holds terrain now. {waits}')], since
        old, new = new, old
    capsys.readouterr()
    assert run(tmp_path, 'claim', ROLE, '--because', 'I look myself', sid=SID_C) == 0
    assert role_tasks.NOBODY_TOLD in capsys.readouterr().out and told(folder) == [other]  # it holds the role itself
    assert run(tmp_path, 'release', ROLE, sid=SID_C) == 0 and told(folder) == [other]  # stays with who coordinates
    assert run(tmp_path, 'claim', ROLE) == 0 and told(folder)[1][1] == f'acme-a holds terrain now. {waits}'
    with _writing(folder) as conn:  # called like its role: the note says a chat holds it, and which
        conn.execute("UPDATE sessions SET name = 'Terrain' WHERE id = 1")
    assert run(tmp_path, 'release', ROLE) == 0 and run(tmp_path, 'claim', ROLE) == 0
    assert told(folder)[1][1] == f'The chat Terrain ({SID_A[:8]}) holds terrain now. {waits}'
    with _writing(folder) as conn:
        conn.execute("UPDATE jobs SET closed_at = ?, closed_how = 'done'", (_stamp(NOW),))
        conn.execute("UPDATE coordinator SET data = json_set(data, '$.plan', json('[]'))")
    granted(folder, {SID_A: {'name': 'acme-a', 'count': 2, 'tasks': 'j1', 'granted': ['damaged']}})
    assert run(tmp_path, 'release', ROLE) == 0 and run(tmp_path, 'claim', ROLE, sid=SID_B) == 0
    assert told(folder) == [other]  # nothing to tell of acme-b, and acme-a holds it no more
    assert role_tasks.grant_text({'grants': [SID_A]}) == 'its grant'  # a move an older copy logged


def test_a_takeover_to_a_codex_chat_tells_the_coordinator_what_waits(folder, tmp_path, monkeypatch, capsys):
    coordinated(folder, 1)
    (folder / PRIVATE_NAMES).write_text('', encoding='utf-8')
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', Console)
    with _writing(folder) as conn:
        codex_chat(conn)
    assert run(tmp_path, 'join', ROLE, '--harness', 'codex', '--label', 'Reviewer', '--chat', CHAT, sid=None) == 0
    assert run(tmp_path, 'claim', ROLE, '--takeover', '--to', 'Reviewer', sid=None) == 0
    assert role_tasks.TOLD in capsys.readouterr().out
    assert told(folder) == [('terrain has a new holder', 'Reviewer holds terrain now. Its grant (1 task) ended at the '
                             'switch. ' + role_tasks.PLAN_WAITS.format(items='p1'))]

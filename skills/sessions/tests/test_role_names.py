"""A building role's name where a chat's is asked for: its holder, else its shelf, before a chat that only goes by that
name. Process answers injected; every database in the test's temp folder."""
import pytest

import sessions
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from helpers import SID_A, SID_B, SID_C, SID_D, jsonl, put_file, title, write_transcript
from sessions_role_codex import WITH_CODEX
from test_role_adopt import CHAT, codex_chat
from test_role_standby import AT, ROLE, as_chat, folder, make_job, moved_on  # noqa: F401 -- the fixture too

SHELF = f'role-{ROLE}'
MERGED_ID = '9c1f4e2a-7b3d-4c5e-8f6a-1b2c3d4e5f60'


def called(tmp_path, sid, name, registered=None):
    """The chat goes by `name` now; it registered under `registered`."""
    write_transcript(tmp_path, sid, jsonl(title(sid, name)))
    put_file(tmp_path, sid, 'Mine.', name=registered or name)


def owner(found, number):
    with sessions._reading(found) as conn:
        found = conn.execute('SELECT owner FROM jobs WHERE id = ?', (number,)).fetchone()
        return store.conversation_of(conn, found['owner'])


def newest(found):
    with sessions._reading(found) as conn:
        return conn.execute('SELECT MAX(id) AS id FROM jobs').fetchone()['id']


def coordinator(found):
    return sessions.load_coordinator(found).data


def has_shelf(found):
    with sessions._reading(found) as conn:
        return work.shelf_row(conn, ROLE) is not None


def drop_shelf(found):
    with sessions._writing(found) as conn:
        conn.execute('DELETE FROM sessions WHERE conversation_id = ?', (SHELF,))


def member(found, role, sid, left=None, holds=False):
    with sessions._writing(found) as conn:
        row = store.key_of(conn, sid)
        roles.add_member(conn, roles.Member(role, str(row), row, 'claude', None, None, 'x', AT, 'session', None))
        if left:
            roles.set_left(conn, role, str(row), left)
        if holds:
            roles.move_seat(conn, role, None, holder=str(row), reserved_for=None, fence_hash=None, claim_tip=None,
                            since=AT)


def queued(tmp_path, found, capsys, name, sid=SID_C):
    """Who got it, and all that was said."""
    capsys.readouterr()
    code = as_chat(tmp_path, sid, 'queue', name, '--job', 'Sights', '--work')
    said = ''.join(capsys.readouterr())
    assert code == 0, said
    return owner(found, newest(found)), said


def test_a_roles_name_reaches_the_holder_of_a_role_that_never_moved(folder, tmp_path, capsys):  # noqa: F811
    drop_shelf(folder)
    for sid in (SID_C, SID_A):
        got, said = queued(tmp_path, folder, capsys, ROLE.upper(), sid)
        assert got == SID_B and f'Queued for {ROLE} (ships holds it) as j' in said
    number = newest(folder)
    assert as_chat(tmp_path, SID_C, 'plan', 'add', ROLE, '--count', '1', '--tasks', f'j{number}') == 0
    assert coordinator(folder)['plan'][0]['sessionId'] == SID_B
    assert as_chat(tmp_path, SID_C, 'grant', ROLE, '--count', '1', '--tasks', f'j{number}') == 0
    assert list(coordinator(folder)['grants']) == [SID_B]
    assert capsys.readouterr().out.count(f'{ROLE} (ships holds it)') == 2
    called(tmp_path, SID_B, ROLE)  # the usual case: role and holder of one name, said as before
    got, said = queued(tmp_path, folder, capsys, ROLE)
    assert got == SID_B and f'Queued for {ROLE} as j' in said and 'holds it' not in said
    assert not has_shelf(folder)


@pytest.mark.parametrize('new_name', ['lakes', ROLE])
def test_after_a_switch_the_roles_name_is_its_new_holder(folder, tmp_path, capsys, new_name):  # noqa: F811
    called(tmp_path, SID_A, ROLE)
    called(tmp_path, SID_B, new_name)
    label, old = f'{ROLE} ({new_name} holds it)', SID_A[:8]
    line = f'{ROLE} is the role, held by {new_name}. The chat called {ROLE}: name it by its id, {old}.'
    for old_holds in (False, True):  # on standby, then with another role in its hands
        if old_holds:
            member(folder, 'hills', SID_A, holds=True)
        got, said = queued(tmp_path, folder, capsys, ROLE)
        assert got == SID_B and label in said and line in said
        number, given = newest(folder), make_job(folder, SID_A, 'To give')
        for sid, argv in ((SID_C, ('queue', ROLE)), (SID_C, ('grant', ROLE, '--count', '1', '--tasks', f'j{number}')),
                          (SID_C, ('grant', ROLE, '--count', '0')),
                          (SID_C, ('plan', 'add', ROLE, '--count', '1', '--tasks', f'j{number}')),
                          (SID_A, ('job', f'j{given}', '--owner', ROLE)),
                          (SID_C, ('wait', '--on', ROLE, '--job', 'the sights', '--then', 'go on')),
                          (SID_C, ('status', '--stuck', 'the bends', '--on', ROLE)),
                          (SID_C, ('queue', ROLE, '--drop', f'j{number}'))):
            assert as_chat(tmp_path, sid, *argv) == 0, (argv, capsys.readouterr())
            said = ''.join(capsys.readouterr())
            assert label in said and line in said, argv
            if argv[0] == 'grant':
                assert list(coordinator(folder)['grants']) == ([SID_B] if argv[3] == '1' else [])
        if not old_holds:  # two chats may share the role's name: the line says a chat, and which
            closed = make_job(folder, SID_A, 'Closed one', closed_at=AT, closed_how='done')
            assert as_chat(tmp_path, SID_A, 'job', f'j{closed}', 'reopen') == 0
            said = ''.join(capsys.readouterr())
            chat = f'the chat {ROLE} ({old})'
            assert (f'j{closed} is open again with {chat}, which does not hold {ROLE}. To hand it over, from {chat}: '
                    f'sessions.py job j{closed} --owner {new_name}') in said
        with sessions._reading(folder) as conn:
            stuck = [tuple(row) for row in conn.execute("SELECT stuck, stuck_on FROM statuses WHERE stuck != ''")]
        assert stuck == [('the bends', SID_B)]
        assert owner(folder, given) == SID_B and {item['sessionId'] for item in coordinator(folder)['plan']} == {SID_B}
        with sessions._reading(folder) as conn:
            assert {row['on_id'] for row in conn.execute('SELECT on_id FROM waits')} == {SID_B}
    got, said = queued(tmp_path, folder, capsys, old)
    assert got == SID_A and label not in said
    assert as_chat(tmp_path, SID_C, 'queue', old, '--drop', 'j999') == 2
    # Its name in a printed command would reach the holder
    assert f'sessions.py queue {old}' in ''.join(capsys.readouterr())
    theirs = make_job(folder, SID_B, 'Bend')
    assert as_chat(tmp_path, SID_A, 'job', 'new', 'Harbour', '--replaces', f'j{theirs}') == 0
    assert f'(job j{theirs} --owner {SID_A})' in capsys.readouterr().out
    back = make_job(folder, SID_C, 'Moved by the coordinator', stage='intake')
    with sessions._writing(folder) as conn:
        store.add_history(conn, back, 'intake', AT, 'session', f'coordinator: moved from {ROLE} to terrain')
    undo = ('job', f'j{back}', '--for-owner', '--why', 'undo', '--owner')
    assert as_chat(tmp_path, SID_C, *undo, ROLE) == 2 and owner(folder, back) == SID_C  # it came from the old chat
    assert as_chat(tmp_path, SID_C, *undo, old) == 0, capsys.readouterr()
    assert owner(folder, back) == SID_A


def test_the_shelf_takes_a_job_and_a_plan_item_and_a_claim_brings_both(folder, tmp_path, capsys):  # noqa: F811
    moved_on(folder, holder=None)
    got, said = queued(tmp_path, folder, capsys, ROLE)
    assert got == SHELF and f'Queued for {ROLE} (nobody holds it) as j' in said
    assert 'The next chat that claims it gets it.' in said and 'handover' not in said
    number = newest(folder)
    assert as_chat(tmp_path, SID_C, 'plan', 'add', ROLE, '--count', '1', '--tasks', f'j{number}') == 0
    make_job(folder, SID_B, 'Ready', next_rank=0)
    given = make_job(folder, SID_A, 'To give')
    assert as_chat(tmp_path, SID_A, 'job', f'j{given}', '--owner', ROLE) == 0 and owner(folder, given) == SHELF
    capsys.readouterr()
    assert as_chat(tmp_path, SID_C, 'plan') == 0
    assert f'p1 pending {ROLE} (nobody holds it) 1: j{number}' in capsys.readouterr().out
    assert as_chat(tmp_path, SID_C, 'advance') == 0
    said = capsys.readouterr().out
    assert f'; p1 {ROLE} (nobody holds it)' in said and 'not running' not in said
    assert as_chat(tmp_path, SID_B, 'role', 'claim', ROLE) == 0, capsys.readouterr()
    assert owner(folder, number) == SID_B
    assert [(item['sessionId'], item['state']) for item in coordinator(folder)['plan']] == [(SID_B, 'pending')]
    assert as_chat(tmp_path, SID_C, 'advance') == 0
    assert SID_B in coordinator(folder)['grants']


def test_only_a_name_a_chat_goes_by_now_stands_beside_the_role(folder, tmp_path, capsys):  # noqa: F811
    called(tmp_path, SID_A, 'guns', registered=ROLE)
    assert queued(tmp_path, folder, capsys, ROLE)[0] == SID_B
    called(tmp_path, SID_A, 'guns')
    with sessions._writing(folder) as conn:
        store.record_merge(conn, store.key_of(conn, SID_A), ROLE, 'plan01', 'backup/x.db', {}, [{'ids': [MERGED_ID]}],
                           [ROLE], AT)
    assert queued(tmp_path, folder, capsys, ROLE)[0] == SID_B
    member(folder, ROLE, SID_A, left=AT)
    called(tmp_path, SID_A, ROLE)  # no member: the bare name could mean either
    before = newest(folder)
    assert as_chat(tmp_path, SID_C, 'queue', ROLE, '--job', 'Sights', '--work') == 2
    said = ''.join(capsys.readouterr())
    assert f'role:{ROLE}' in said and SID_A[:8] in said and newest(folder) == before
    assert queued(tmp_path, folder, capsys, f'role:{ROLE}')[0] == SID_B
    assert queued(tmp_path, folder, capsys, SID_A[:8])[0] == SID_A
    drop_shelf(folder)  # never moved; the one chat of its name is closed, a running one was called so
    called(tmp_path, SID_A, 'guns', registered=ROLE)
    called(tmp_path, SID_D, ROLE)
    for argv in (('grant', ROLE, '--count', '1', '--tasks', f'j{before}'),
                 ('wait', '--on', ROLE, '--job', 'the sights', '--then', 'go on')):
        assert as_chat(tmp_path, SID_C, *argv) == 2, (argv, capsys.readouterr())
        said = ''.join(capsys.readouterr())
        assert f'role:{ROLE}' in said and SID_D[:8] in said and 'now called' not in said, argv
    called(tmp_path, SID_A, ROLE)  # a running chat that only took the name, the role held and never moved
    for argv in (('queue', ROLE, '--job', 'Sights', '--work'),
                 ('grant', ROLE, '--count', '1', '--tasks', f'j{before}'),
                 ('plan', 'add', ROLE, '--count', '1', '--tasks', f'j{before}'),
                 ('wait', '--on', ROLE, '--job', 'the sights', '--then', 'go on')):
        newest_before = newest(folder)
        assert as_chat(tmp_path, SID_C, *argv) == 2, (argv, capsys.readouterr())
        said = ''.join(capsys.readouterr())
        assert f'role:{ROLE}' in said and SID_A[:8] in said and newest(folder) == newest_before, argv
    assert not coordinator(folder).get('grants') and not coordinator(folder).get('plan')
    with sessions._reading(folder) as conn:
        assert not conn.execute('SELECT 1 FROM waits').fetchall()
    assert as_chat(tmp_path, SID_C, 'queue', SID_A[:8], '--drop', 'j999') == 2
    assert f'sessions.py queue {SID_A[:8]}' in ''.join(capsys.readouterr())  # a printed command says its id


@pytest.mark.parametrize('case', ['codex', 'closed holder', 'vacant, never moved', 'no such role',
                                  'a chat, vacant and never moved'])
def test_a_role_that_takes_no_work_says_the_way_on(folder, tmp_path, capsys, case):  # noqa: F811
    name, codes, held = ROLE, (2, 2, 2), {'codex': 'Reviewer', 'closed holder': 'decks'}.get(case)
    if held:
        called(tmp_path, SID_A, ROLE)
    if case == 'codex':
        with sessions._writing(folder) as conn:
            codex_chat(conn)
            row = store.party(conn, CHAT, 'Reviewer')
            roles.add_member(conn, roles.Member(ROLE, 'codex-0000aaaa', row, 'codex', None, None, 'Reviewer', AT,
                                                'owner', None, CHAT))
            roles.move_seat(conn, ROLE, roles.binding(conn, ROLE).revision, holder='codex-0000aaaa', reserved_for=None,
                            fence_hash=None, claim_tip=None, since=AT)
        way = WITH_CODEX.format(role=ROLE, label='Reviewer')
    elif case == 'closed holder':
        moved_on(folder, holder=SID_D)
        way, codes = f'decks, which holds {ROLE}, is not running', (0, 2, 2)
    elif case == 'vacant, never moved':
        moved_on(folder, holder=None)
        drop_shelf(folder)
        way = f'claim it first (sessions.py role claim {ROLE}), or name a chat'
    elif case == 'no such role':
        name, way = 'role:marsh', 'No role that takes work is called marsh'
    else:
        moved_on(folder, holder=None)
        drop_shelf(folder)
        member(folder, ROLE, SID_A, left=AT)
        called(tmp_path, SID_A, ROLE)
        way, codes = ROLE, (0, 0, 0)
    job = make_job(folder, SID_A, 'Mine')
    capsys.readouterr()
    for argv, code in zip((('queue', name, '--job', 'Sights', '--work'),
                           ('grant', name, '--count', '1', '--tasks', f'j{job}'),
                           ('wait', '--on', name, '--job', 'the sights', '--then', 'go on')), codes):
        assert as_chat(tmp_path, SID_C, *argv) == code, (argv, capsys.readouterr())
        said = ''.join(capsys.readouterr())
        assert (way if code else ROLE) in said, argv
        if held:
            line = f'{ROLE} is the role, held by {held}. The chat called {ROLE}: name it by its id, {SID_A[:8]}.'
            assert said.count(line) == 1, argv
    if case == 'a chat, vacant and never moved':
        assert owner(folder, newest(folder)) == SID_A and list(coordinator(folder)['grants']) == [SID_A]
    assert has_shelf(folder) == (case not in ('vacant, never moved', 'a chat, vacant and never moved'))


@pytest.mark.parametrize('linked', [False, True])
def test_a_stranger_called_like_a_role_a_codex_chat_holds_gets_none_of_its_work(folder, tmp_path, capsys, linked):  # noqa: F811
    called(tmp_path, SID_D, ROLE)
    drop_shelf(folder)
    with sessions._writing(folder) as conn:
        codex_chat(conn)
        row = store.party(conn, CHAT, 'Reviewer') if linked else None
        roles.add_member(conn, roles.Member(ROLE, 'codex-0000aaaa', row, 'codex', None, None, 'Reviewer', AT, 'owner',
                                            None, CHAT if linked else None))
        roles.move_seat(conn, ROLE, roles.binding(conn, ROLE).revision, holder='codex-0000aaaa', reserved_for=None,
                        fence_hash=None, claim_tip=None, since=AT)
    before = newest(folder)
    capsys.readouterr()
    assert as_chat(tmp_path, SID_C, 'queue', ROLE, '--job', 'Sights', '--work') == 2
    said = ''.join(capsys.readouterr())
    assert SID_D[:8] in said and newest(folder) == before
    assert (f'role:{ROLE}' if linked else WITH_CODEX.format(role=ROLE, label='codex-0000aaaa')) in said

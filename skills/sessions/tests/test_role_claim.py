"""j508 Task 4: role claim, owner takeover, the coordinator mirror kept whole, register refused once bound, and the
entry fence of grant and day (spec D3, D4, D6, D7; T3, T4, T6, T12)."""
import json
import threading

import pytest

import role_fence
import role_identity as identity
import sessions
import sessions_role as role
import sessions_role_seat as seat_mod
import sessions_role_store as roles
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project, \
    write_record
from sessions_base import Refusal, State
from sessions_files import _writing
from test_role_commands import CLAUDE_WALK, SHELL_WALK, UNDER_CLAUDE, Console, env, log_rows, run, seat

CODEX_WALK = [identity.Proc(10, 1, 'codex.exe', 5, '')]
REAL_GONE = seat_mod.holder_gone  # the fixture fakes it for claim tests


@pytest.fixture
def folder(tmp_path, monkeypatch):
    found = project(tmp_path)
    coordinated(tmp_path)
    monkeypatch.chdir(found)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: False)
    with _writing(found) as conn:
        for sid, name in ((SID_A, 'acme-a'), (SID_B, 'acme-b')):
            conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (sid, name))
    return found


def holder(folder):
    with _writing(folder) as conn:
        return roles.binding(conn, 'coordinator')


def claim(tmp_path, sid=SID_A, *more):
    return run(tmp_path, 'claim', 'coordinator', '--because', 'the user said so', *more, sid=sid)


def log_details(folder):
    """role_log rows as (action, member, detail dict)."""
    with _writing(folder) as conn:
        return [(action, member, json.loads(detail)) for action, member, detail in
                conn.execute('SELECT action, member_id, detail FROM role_log')]


def test_two_racing_claims_one_wins(folder, tmp_path, monkeypatch, capsys):
    seat(folder, holder=None, member_rows=((1, 'claude'), (2, 'claude')))
    barrier, codes = threading.Barrier(2), {}
    real = roles.binding

    def waits(conn, name):  # both read the seat, then both race for the write lock
        found = real(conn, name)
        if threading.current_thread().name in ('1', '2') and not getattr(threading.current_thread(), 'met', False):
            threading.current_thread().met = True
            barrier.wait(5)
        return found
    monkeypatch.setattr(roles, 'binding', waits)
    threads = [threading.Thread(target=lambda sid=sid, name=name: codes.__setitem__(name, claim(tmp_path, sid)),
                                name=name) for name, sid in (('1', SID_A), ('2', SID_B))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(codes.values()) == [0, 1]
    winner = holder(folder).holder
    assert winner in ('1', '2') and holder(folder).revision == 2 and codes[winner] == 0
    loser_said = seat_mod.HELD.format(role='coordinator', member=winner, harness='claude')  # T4-M1: the loser's line
    assert capsys.readouterr().out.splitlines().count(loser_said) == 1


def test_claim_vacant_member_wins_and_mirror_keeps_day_and_grants(folder, tmp_path, capsys):
    coordinator_file(tmp_path, SID_B, 5, 6, day={'id': 'd1'}, grants={SID_B: {'count': 1}})
    seat(folder, holder=None, member_rows=((1, 'claude'), (2, 'claude')))
    assert claim(tmp_path) == 0
    seat_now = holder(folder)
    assert (seat_now.holder, seat_now.revision, seat_now.fence_hash) == ('1', 2, None)
    with _writing(folder) as conn:
        data = store.read_coordinator(conn)
    assert data['holder'] == SID_A and data['day'] == {'id': 'd1'} and SID_B in data['grants']
    assert ('claim', '1') in log_rows(folder)
    assert 'role hook' in capsys.readouterr().out


@pytest.mark.parametrize('state', ['held by another', 'reserved for another', 'not a member'])
def test_claim_refused(folder, tmp_path, capsys, state):
    rows = ((1, 'claude'), (2, 'claude')) if state != 'not a member' else ((2, 'claude'),)
    seat(folder, holder='2' if state == 'held by another' else None, member_rows=rows,
         reserved='2' if state == 'reserved for another' else None)
    before = holder(folder)
    assert claim(tmp_path) == 1
    said = {'held by another': seat_mod.HELD.format(role='coordinator', member='2', harness='claude'),
            'reserved for another': seat_mod.RESERVED.format(role='coordinator', member='2'),
            'not a member': seat_mod.NOT_CLAUDE_MEMBER.format(role='coordinator')}[state]
    assert capsys.readouterr().out.strip() == said  # T4-M1: each state its own refusal
    assert holder(folder) == before


def test_claim_replaces_gone_claude_holder(folder, tmp_path, monkeypatch):
    seat(folder, holder='2', member_rows=((1, 'claude'), (2, 'claude')))
    monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: True)
    assert claim(tmp_path) == 0 and holder(folder).holder == '1'


def test_claim_reserved_for_caller_wins_and_held_by_caller_is_noop(folder, tmp_path, capsys):
    seat(folder, holder=None, member_rows=((1, 'claude'), (2, 'claude')), reserved='1')
    assert claim(tmp_path) == 0 and holder(folder).revision == 2
    assert claim(tmp_path) == 0 and holder(folder).revision == 2
    assert 'already hold' in capsys.readouterr().out


def test_claim_held_by_caller_logs_kept(folder, tmp_path, capsys):
    """T4-I4: the no-op claim writes its role_log row ('claim', {'kept': True}); the seat stays as it was."""
    seat(folder, holder='1', member_rows=((1, 'claude'), (2, 'claude')))
    before = holder(folder)
    assert claim(tmp_path) == 0 and holder(folder) == before
    assert 'already hold' in capsys.readouterr().out
    assert log_details(folder) == [('claim', '1', {'kept': True})]


@pytest.mark.parametrize('left', [False, True], ids=['never joined', 'left'])
def test_takeover_to_a_non_member_refused_and_logged(folder, tmp_path, monkeypatch, capsys, left):
    """T4-I4: owner proof passed, --to names no member (or one that left): NOT_TARGET, seat unchanged, one
    'takeover refused' row {'refusal': 'not a member', 'to': <member>}."""
    seat(folder, holder='1', member_rows=((1, 'claude'), (2, 'claude')), left=('2',) if left else ())
    target = '2' if left else '9'
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: [identity.Proc(10, 1, 'pwsh.exe', 5, '')])
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    before = holder(folder)
    assert run(tmp_path, 'claim', 'coordinator', '--takeover', '--to', target, sid=None) == 1
    assert capsys.readouterr().out.strip() == seat_mod.NOT_TARGET.format(member=target, role='coordinator')
    assert holder(folder) == before
    assert log_details(folder) == [('takeover refused', None, {'refusal': 'not a member', 'to': target})]


def test_claim_without_coordinator_section_names_setup_dry_run(folder, tmp_path, capsys):
    (folder / '.claude' / 'rules' / 'sessions.md').write_text('# Working with the other sessions\n', encoding='utf-8')
    seat(folder, holder=None)
    assert claim(tmp_path) == 1
    assert 'sessions.py setup --coordinator --dry-run' in capsys.readouterr().out


def test_holder_gone_never_for_codex_or_unreadable_records(folder):
    seat(folder, holder='codex-1a2b3c4d', member_rows=((1, 'claude'), ('codex-1a2b3c4d', 'codex')))
    with _writing(folder) as conn:
        held = roles.binding(conn, 'coordinator')
        assert REAL_GONE(conn, held, [], alive) is False  # Codex: never GONE in S1-min
        assert REAL_GONE(conn, held._replace(holder='1') if hasattr(held, '_replace') else
                         roles.Binding('coordinator', '1', None, held.since, 1, None, None), None, alive) is False
        assert REAL_GONE(conn, roles.Binding('coordinator', '1', None, held.since, 1, None, None), [], alive) is True


def test_owner_takeover_wins_and_codex_token_printed_once(folder, tmp_path, monkeypatch, capsys):
    seat(folder, holder='1', member_rows=((1, 'claude'), ('codex-1a2b3c4d', 'codex')))
    assert run(tmp_path, 'claim', 'coordinator', '--takeover', '--to', 'codex-1a2b3c4d') == 1
    assert capsys.readouterr().out.strip() == role.OWNER_ONLY and holder(folder).holder == '1'
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: [identity.Proc(10, 1, 'pwsh.exe', 5, '')])
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    assert run(tmp_path, 'claim', 'coordinator', '--takeover', '--to', 'codex-1a2b3c4d', sid=None) == 0
    first = capsys.readouterr().out.strip().splitlines()[-2]  # the token, then j637's TOKEN_LINE
    assert holder(folder).fence_hash == role.fence_hash(first) and holder(folder).holder == 'codex-1a2b3c4d'
    assert run(tmp_path, 'claim', 'coordinator', '--takeover', '--to', 'codex-1a2b3c4d', sid=None) == 0
    second = capsys.readouterr().out.strip().splitlines()[-2]
    assert second != first and holder(folder).revision == 3
    with _writing(folder) as conn:
        assert role.role_check('push', identity.Caller('codex', 'anonymous', (), True), first, conn, lambda: False)
        assert role.role_check('push', identity.Caller('codex', 'anonymous', (), True), second, conn,
                               lambda: False) is None
        assert store.read_coordinator(conn).get('holder') is None  # Codex holder: no coordinator for readers


def test_register_both_forms_refused_once_bound(folder, tmp_path, capsys):
    coordinator_file(tmp_path, SID_B, 5, 6, day={'id': 'd1'})
    seat(folder, holder=None)
    for flags in ({'coordinator': True}, {'role': 'coordinator'}):
        assert sessions.run_register(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, 'lead', **flags) == 1
        assert 'use role claim coordinator' in capsys.readouterr().out
    with _writing(folder) as conn:
        assert store.read_coordinator(conn)['day'] == {'id': 'd1'}


def test_grant_and_day_refused_for_inherited_env_worker_allowed_for_holder(tmp_path, monkeypatch):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    folder = project(tmp_path)
    with _writing(folder) as conn:
        conn.execute('INSERT OR IGNORE INTO sessions (conversation_id, name) VALUES (?, ?)', (SID_C, 'terrain'))
        row = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SID_C,)).fetchone()[0]
    seat(folder, holder=str(row), member_rows=((row, 'claude'),))
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: UNDER_CLAUDE)  # a Codex worker under the holder
    before = holder(folder)
    for call in (lambda: sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 1, 'x',
                                            state_of=alive),
                 lambda: sessions.run_day(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'open', unlimited=True,
                                          state_of=alive)):
        with pytest.raises(Refusal) as refused:
            call()
        assert str(refused.value).startswith('coordinator is held by')  # the role check, not the mirror
    with _writing(folder) as conn:
        assert store.read_coordinator(conn).get('day') is None and roles.binding(conn, 'coordinator') == before
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    assert sessions.run_day(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'open', unlimited=True,
                            state_of=alive) == 0


def test_stale_codex_chat_cannot_join_take_over_or_claim(folder, tmp_path, monkeypatch, capsys):
    """T7 (b, c, d, f, h, j): each command's own output names the check that refused it (T4-M2: `role show` alone
    names the Claude holder)."""
    seat(folder, holder='1')
    held = holder(folder)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CODEX_WALK)

    def said(code, *argv, **named):
        assert run(tmp_path, *argv, sid=None, **named) == code
        return capsys.readouterr().out.strip()
    assert said(1, 'join', 'coordinator', '--harness', 'codex', '--label', 'c') == role.OWNER_ONLY  # owner proof
    assert said(1, 'claim', 'coordinator', '--takeover', '--to', '1') == role.OWNER_ONLY  # owner proof
    refused = role.POWER_REFUSED.format(role='coordinator', member='1', harness='claude', time=held.since)
    assert said(1, 'check', 'push', extra={role.FENCE_ENV: '1@1'}) == refused  # display form, no token: role check
    assert said(1, 'claim', 'coordinator', '--because', 'x') == seat_mod.NOT_CLAUDE_MEMBER.format(role='coordinator')
    shown = said(0, 'show', 'coordinator').splitlines()
    assert shown[0] == f'coordinator: held by 1 (claude) since {held.since}, revision 1'
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: [identity.Proc(10, 1, 'pwsh.exe', 5, '')])
    assert said(1, 'claim', 'coordinator', '--takeover', '--to', '1') == role.OWNER_ONLY  # console None
    assert holder(folder) == held


def holder_c(tmp_path, monkeypatch, walk=CLAUDE_WALK, record=True):
    """terrain (SID_C, process 102) holds coordinator: binding and mirror; returns its project."""
    if record:
        crew(tmp_path)
        coordinated(tmp_path)
        coordinator_file(tmp_path, SID_C, 102, START + 102)
    found = project(tmp_path)
    with _writing(found) as conn:
        conn.execute('INSERT OR IGNORE INTO sessions (conversation_id, name) VALUES (?, ?)', (SID_C, 'terrain'))
        row = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SID_C,)).fetchone()[0]
    seat(found, holder=str(row), member_rows=((row, 'claude'),))
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: walk)
    return found


@pytest.mark.parametrize('form', [{}, {'drop': 'j1'}, {'job': 'Fit the gun'}])
def test_queue_coordinator_forms_refused_for_stale_codex_chat(tmp_path, monkeypatch, form):
    """Concern (b): no CLAUDE env, walk [codex]: the role check answers before the session check (POWER_REFUSED)."""
    found = holder_c(tmp_path, monkeypatch, walk=CODEX_WALK)
    with pytest.raises(Refusal) as refused:
        sessions.run_queue(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW, 'guns', state_of=alive, **form)
    assert str(refused.value).startswith('coordinator is held by')
    assert ('power refused', None) in log_rows(found)


def test_queue_fence_inside_scope_reuses_its_connection(tmp_path, monkeypatch):
    """Concern (a): the holder's filing runs its fence inside the command's write scope; the main tree spelled another
    way (a junction) must share the scope's connection, never open a second write that waits on its lock."""
    import os
    import sys
    import sessions_files
    found = holder_c(tmp_path, monkeypatch)
    alias = tmp_path / 'alias'
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(found), str(alias))
    else:
        alias.symlink_to(found, target_is_directory=True)
    monkeypatch.setattr(role, 'main_tree', lambda folder: alias)
    real = sessions_files._open_write

    def one_writer(folder):
        assert sessions_files._WRITES is None or sessions_files._WRITES.conn is None, 'second write connection'
        return real(folder)
    monkeypatch.setattr(sessions_files, '_open_write', one_writer)
    try:
        code = sessions_files._in_scope(lambda: sessions.run_queue(
            tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', job='Fit the gun', state_of=alive, work=True))
    finally:
        os.rmdir(alias)
    assert code == 0 and [row[0] for row in log_rows(found) if row[0].startswith('power')] == ['power allowed']


def test_day_roll_checks_the_role_only_when_a_roll_writes(tmp_path, monkeypatch, capsys):
    """Concern (c), spec D1/D7: 'power allowed' is logged where the command writes: one row for the roll, none for each
    quiet tick after it (the mod runs day roll every tick)."""
    import sessions_day
    from test_day_roll import PLUS_TWO, roll, setting
    monkeypatch.setattr(sessions_day, 'LOCAL_ZONE', PLUS_TWO)
    setting(tmp_path)
    found = holder_c(tmp_path, monkeypatch, record=False)
    assert roll(tmp_path, capsys)['rolled'] is True
    assert [row[0] for row in log_rows(found) if row[0].startswith('power')] == ['power allowed']
    for _ in range(2):
        assert roll(tmp_path, capsys)['rolled'] is False
    assert len([row for row in log_rows(found) if row[0].startswith('power')]) == 1


# T4-I2: a plain terminal at grant, day and a due day roll: test_role_fence.py (POWER_REFUSED, no console).


CODEX_MEMBER = 'codex-1a2b3c4d'
BOUND_STATES = {'claude holder': ('claude', None), 'codex holder': (CODEX_MEMBER, None), 'vacant': (None, None),
                'reserved': (None, CODEX_MEMBER)}


def mirror_readers(tmp_path, found):
    """What each reader of the coordinator mirror makes of it for terrain (SID_C, 102): the mirror's holder,
    board isCoordinator, _as_coordinator, run_queue listing, an Antigravity chat's outside_caller."""
    import sessions_day
    import sessions_outside as outside
    from sessions_coordination import load_coordinator
    terrain = me(tmp_path, sid=SID_C, pid=102)
    found_holder = load_coordinator(found)
    caller = sessions.find_caller(tmp_path, terrain)
    directory = sessions.build_directory(tmp_path, terrain, NOW, alive, caller=caller)
    board = sessions.board_data(tmp_path, caller, directory, sessions.load_session_files(found), NOW, alive)

    def passes(call):
        try:
            call()
        except Refusal:
            return False
        return True
    return (found_holder.holder if found_holder else None, board['caller']['isCoordinator'],
            passes(lambda: sessions_day._as_coordinator(tmp_path, terrain, alive, writes=False)),
            passes(lambda: sessions.run_queue(tmp_path, terrain, NOW, 'guns', state_of=alive)),
            passes(lambda: outside.outside_caller({'ANTIGRAVITY_CONVERSATION_ID': 'ag-chat-1'}, outside.AG,
                                                  markers=lambda: set(), cwd=found)))


@pytest.mark.parametrize('state', [*BOUND_STATES, 'no binding'])
def test_mirror_per_binding_state(tmp_path, monkeypatch, state):
    """T12 (spec D6): a claim by terrain over ships' stale legacy record, the binding then moved to `state`, then a
    writer holding the record it read before the claim writes it back (write_coordinator): every reader sees the
    binding's holder (a Claude holder: terrain; Codex, vacant, reserved: no coordinator); day and grants kept. No
    binding: the legacy holder stands."""
    from sessions_coordination import write_coordinator
    crew(tmp_path)
    coordinated(tmp_path)
    legacy = SID_C if state == 'no binding' else SID_B
    coordinator_file(tmp_path, legacy, 102 if legacy == SID_C else 101, START + (102 if legacy == SID_C else 101),
                     day={'id': 'd1'}, grants={SID_A: {'count': 1}})
    found = project(tmp_path)
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    with _writing(found) as conn:
        stale = dict(store.read_coordinator(conn))
    if state != 'no binding':
        with _writing(found) as conn:
            conn.execute('INSERT OR IGNORE INTO sessions (conversation_id, name) VALUES (?, ?)', (SID_C, 'terrain'))
            row = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SID_C,)).fetchone()[0]
        seat(found, holder=None, member_rows=((row, 'claude'), (CODEX_MEMBER, 'codex')))
        assert run(tmp_path, 'claim', 'coordinator', '--because', 'x', sid=SID_C, extra={'CLAUDE_PID': '102'}) == 0
        holder_id, reserved = BOUND_STATES[state]
        if holder_id != 'claude':
            with _writing(found) as conn:
                roles.move_seat(conn, 'coordinator', roles.binding(conn, 'coordinator').revision, holder=holder_id,
                                reserved_for=reserved, fence_hash=None, claim_tip=None, since='2026-12-14T12:00')
    write_coordinator(found, stale, '2026-12-14T12:30:00Z')  # a writer that read before the claim
    with _writing(found) as conn:
        data = store.read_coordinator(conn)
    assert data['day'] == {'id': 'd1'} and SID_A in data['grants']
    seen = SID_C if state in ('claude holder', 'no binding') else None
    assert mirror_readers(tmp_path, found) == (seen, *(4 * [seen is not None]))


DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}


def add_guns(found):
    """guns (SID_A, process 100) as a Claude member of coordinator, not holding it; returns its member id."""
    with _writing(found) as conn:
        conn.execute('INSERT OR IGNORE INTO sessions (conversation_id, name) VALUES (?, ?)', (SID_A, 'guns'))
        row = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SID_A,)).fetchone()[0]
        roles.add_member(conn, roles.Member('coordinator', str(row), row, 'claude', None, None, 'guns',
                                            '2026-12-14T10:00', 'session', None))
    return str(row)


def test_claim_then_stale_grant_writer_keeps_binding_holder(tmp_path, monkeypatch):
    """T3 (spec D6 writer rule), the _save_coordinator form: terrain's grant reads the record as holder; before it
    writes, guns claims the seat (terrain judged gone); the grant then writes its pre-claim dict: the binding keeps
    guns, the mirror names guns, the grant itself is kept."""
    import sessions_day
    from helpers import triaged
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, triage=triaged())
    found = holder_c(tmp_path, monkeypatch, record=False)
    guns = add_guns(found)
    real, claimed = sessions_day._save_coordinator, []

    def stale_writer(caller, data, what, now, *more, **named):
        assert data['holder'] == SID_C  # the writer's view: read before the claim
        monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: True)
        claimed.append(run(tmp_path, 'claim', 'coordinator', '--because', 'x', sid=SID_A, extra={'CLAUDE_PID': '100'}))
        return real(caller, data, what, now, *more, **named)
    monkeypatch.setattr(sessions_day, '_save_coordinator', stale_writer)
    assert sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 1, 'j1', state_of=alive) == 0
    assert claimed == [0]
    with _writing(found) as conn:
        seat_now, data = roles.binding(conn, 'coordinator'), store.read_coordinator(conn)
    assert (seat_now.holder, seat_now.revision) == (guns, 2)
    assert data['holder'] == SID_A and SID_B in data['grants'] and data['day'] == DAY


def judged_claim(tmp_path, found, state_of):
    """guns' claim (SID_A, process 100) judged by the real holder_gone with `state_of`, never the machine's processes."""
    args = sessions.build_parser().parse_args(['role', 'claim', 'coordinator', '--because', 'x'])
    return seat_mod.claim(tmp_path, found, args, me(tmp_path), sessions._stamp(NOW), state_of=state_of)


def ships_holds(folder, tmp_path, monkeypatch, held):
    """ships (SID_B, process 101) holds coordinator: a binding to `held` (member 2 stores process 101), or None: no
    binding, the legacy record names ships. guns (member 1) claims; the fixture's holder_gone stub is put back."""
    monkeypatch.setattr(seat_mod, 'holder_gone', REAL_GONE)
    crew(tmp_path)
    if held is None:
        coordinator_file(tmp_path, SID_B, 101, START + 101)
        with _writing(folder) as conn:
            roles.add_member(conn, roles.Member('coordinator', '1', 1, 'claude', None, None, 'guns',
                                                '2026-12-14T10:00', 'session', None))
        return
    seat(folder, holder=held, member_rows=((1, 'claude'), (2, 'claude'), (CODEX_MEMBER, 'codex')))
    with _writing(folder) as conn:
        roles.refresh_process(conn, '2', 101, str(START + 101))


def gone(pid, start):
    return State.GONE


REFUSED = {'live': ('2', alive, 'held by 2 (claude)'),
           'unverified': ('2', lambda pid, start: State.UNVERIFIED, 'held by 2 (claude)'),
           'codex holder': (CODEX_MEMBER, gone, f'held by {CODEX_MEMBER} (codex)'),
           'resumed in a new process': ('2', lambda pid, start: State.GONE if pid == 101 else State.RUNNING,
                                        'held by 2 (claude)'),
           'legacy holder running': (None, alive, f'held by {SID_B[:8]} (claude)')}


@pytest.mark.parametrize('state', list(REFUSED))
def test_claim_refused_by_the_real_holder_gone(folder, tmp_path, monkeypatch, capsys, state):
    """T4 over the real holder_gone (spec D4): a live, unverified or Codex holder, ships resumed in a new process
    (its old process gone, the same conversation running as 103), a legacy holder running: refused, seat unchanged."""
    held, state_of, said = REFUSED[state]
    ships_holds(folder, tmp_path, monkeypatch, held)
    if state == 'resumed in a new process':
        write_record(tmp_path, 103, SID_B)
    before = holder(folder)
    assert judged_claim(tmp_path, folder, state_of) == 1
    assert said in capsys.readouterr().out and holder(folder) == before
    assert ('claim refused', '1') in log_rows(folder)


@pytest.mark.parametrize('held', ['2', None], ids=['claude holder', 'legacy holder'])
def test_claim_allowed_when_the_holder_is_verified_gone(folder, tmp_path, monkeypatch, held):
    """T4 (spec D4): every process of ships' conversation verified gone -> guns' claim wins, the mirror names guns."""
    ships_holds(folder, tmp_path, monkeypatch, held)
    assert judged_claim(tmp_path, folder, gone) == 0
    assert holder(folder).holder == '1'
    with _writing(folder) as conn:
        assert store.read_coordinator(conn)['holder'] == SID_A


@pytest.mark.parametrize('cleared', [False, True], ids=['same conversation', 'after a clear'])
def test_legacy_holder_own_process_claims_after_join(folder, tmp_path, capsys, cleared):
    """Review Focus 3 (spec D3): no binding; the legacy record names guns' own running session (after a /clear: its
    former id); guns joins, then claims: it wins, never 'held by' itself; day kept."""
    from helpers import SID_D
    crew(tmp_path)
    coordinator_file(tmp_path, SID_A, 100, START + 100, day={'id': 'd1'})
    sid = SID_D if cleared else SID_A
    if cleared:
        with _writing(folder) as conn:
            conn.execute('UPDATE sessions SET conversation_id = ? WHERE id = 1', (SID_D,))
            conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, 1, 0)', (SID_A,))
        write_record(tmp_path, 100, SID_D)
    assert run(tmp_path, 'join', 'coordinator', sid=sid, extra={'CLAUDE_PID': '100'}) == 0
    args = sessions.build_parser().parse_args(['role', 'claim', 'coordinator', '--because', 'x'])
    assert seat_mod.claim(tmp_path, folder, args, me(tmp_path, sid=sid), sessions._stamp(NOW), state_of=alive) == 0
    assert 'held by' not in capsys.readouterr().out and holder(folder).holder == '1'
    with _writing(folder) as conn:
        assert store.read_coordinator(conn)['holder'] == sid and store.read_coordinator(conn)['day'] == {'id': 'd1'}


def unlinked_guns(tmp_path, folder, monkeypatch, start):
    """guns (session row 1) runs as process 100 started at `start` under a new conversation SID_D, no former_ids row;
    the walk holds that process. The legacy record names SID_A in process 100 started at START + 100. guns joins."""
    from helpers import SID_D
    crew(tmp_path)
    coordinator_file(tmp_path, SID_A, 100, START + 100, day={'id': 'd1'})
    with _writing(folder) as conn:
        conn.execute('UPDATE sessions SET conversation_id = ? WHERE id = 1', (SID_D,))
    write_record(tmp_path, 100, SID_D, procStart=str(start))
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: [identity.Proc(100, 1, 'claude.exe', start, '')])
    assert run(tmp_path, 'join', 'coordinator', sid=SID_D, extra={'CLAUDE_PID': '100'}) == 0
    return me(tmp_path, sid=SID_D)


def test_legacy_holder_own_process_under_an_unlinked_conversation_claims(folder, tmp_path, monkeypatch, capsys):
    """T4-I3 (Review Focus 3, spec D3): the legacy record's pid AND start are guns' own running process, now under a
    new conversation id no former_ids row links: the claim wins, never 'held by' itself; logged, day kept."""
    from helpers import SID_D
    guns = unlinked_guns(tmp_path, folder, monkeypatch, START + 100)
    args = sessions.build_parser().parse_args(['role', 'claim', 'coordinator', '--because', 'x'])
    assert seat_mod.claim(tmp_path, folder, args, guns, sessions._stamp(NOW), state_of=alive) == 0
    assert 'held by' not in capsys.readouterr().out and holder(folder).holder == '1'
    assert ('claim', '1', {'from': SID_A, 'to': '1', 'because': 'x'}) in log_details(folder)
    with _writing(folder) as conn:
        assert store.read_coordinator(conn)['holder'] == SID_D and store.read_coordinator(conn)['day'] == {'id': 'd1'}


@pytest.mark.parametrize('case', ['pid reused, another start', 'forged CLAUDE_PID'])
def test_legacy_holder_not_the_callers_process_refused(folder, tmp_path, monkeypatch, capsys, case):
    """T4-I3: only the same pid AND start, proven by the walk, make the legacy holder the caller's own. Process 100
    reused with another start while SID_A runs on as 103; or a CLAUDE_PID naming ships' running record (101), not in
    the walk: refused 'held by' the legacy holder, nothing bound."""
    if case == 'pid reused, another start':
        guns, held = unlinked_guns(tmp_path, folder, monkeypatch, START + 100 + 600 * 10**7), SID_A  # 10 min later
        write_record(tmp_path, 103, SID_A)
    else:
        crew(tmp_path)
        coordinator_file(tmp_path, SID_B, 101, START + 101)
        assert run(tmp_path, 'join', 'coordinator', sid=SID_A, extra={'CLAUDE_PID': '100'}) == 0
        guns, held = me(tmp_path, sid=SID_A, pid=101), SID_B
    before = holder(folder)
    capsys.readouterr()
    args = sessions.build_parser().parse_args(['role', 'claim', 'coordinator', '--because', 'x'])
    assert seat_mod.claim(tmp_path, folder, args, guns, sessions._stamp(NOW), state_of=alive) == 1
    assert capsys.readouterr().out.strip() == seat_mod.HELD.format(role='coordinator', member=held[:8],
                                                                   harness='claude')
    assert holder(folder) == before and ('claim refused', '1') in log_rows(folder)


def test_non_holder_member_files_peer_queue_job_coordinator_forms_refused(tmp_path, monkeypatch):
    """T6: guns, a Claude member not holding coordinator, files work for ships (peer queue --job, as today); its
    listing and --drop are refused by the role check (POWER_REFUSED); the filed item stays. T4-M3, ruled: the text is
    exact, no peer hint (plan: POWER_REFUSED exact; spec D7: a refusal offers no route a chat can act on)."""
    found = holder_c(tmp_path, monkeypatch)
    add_guns(found)
    guns = me(tmp_path, sid=SID_A, pid=100)
    held = holder(found)
    exact = role.POWER_REFUSED.format(role='coordinator', member=held.holder, harness='claude', time=held.since)
    assert sessions.run_queue(tmp_path, guns, NOW, 'ships', job='Sights', state_of=alive, work=True) == 0
    for form in ({}, {'drop': 'j1'}):
        with pytest.raises(Refusal) as refused:
            sessions.run_queue(tmp_path, guns, NOW, 'ships', state_of=alive, **form)
        assert str(refused.value) == exact
    assert [item['id'] for item in sessions.load_coordinator(found).data['queue'][SID_B]['items']] == [1]


def test_former_holder_refused_on_grant_and_day(tmp_path, monkeypatch):
    """T6: the seat moved from terrain to guns under a record that still names terrain: terrain's grant and day are
    refused by the role check (POWER_REFUSED); nothing written."""
    from test_role_commands import move
    found = holder_c(tmp_path, monkeypatch)
    guns = add_guns(found)
    move(found, guns)
    before, terrain = holder(found), me(tmp_path, sid=SID_C, pid=102)
    for call in (lambda: sessions.run_grant(tmp_path, terrain, NOW, 'ships', 1, 'x', state_of=alive),
                 lambda: sessions.run_day(tmp_path, terrain, NOW, 'open', unlimited=True, state_of=alive)):
        with pytest.raises(Refusal) as refused:
            call()
        assert str(refused.value).startswith(f'coordinator is held by {guns}')
    with _writing(found) as conn:
        assert store.read_coordinator(conn).get('day') is None and roles.binding(conn, 'coordinator') == before


@pytest.mark.parametrize('state', ['held by codex', 'vacant', 'reserved for another', 'no binding'])
def test_owner_takeover_to_a_claude_member_in_any_state(folder, tmp_path, monkeypatch, capsys, state):
    """T4-M5 (brief: the seat to --to in any state; a Claude member -> fence_hash NULL, no token): member 2 (acme-b,
    SID_B) gets the seat from a Codex holder with a token, vacant, reserved for member 1, or no binding at all."""
    rows = ((1, 'claude'), (2, 'claude'), (CODEX_MEMBER, 'codex'))
    if state == 'no binding':
        with _writing(folder) as conn:
            for member_id, row, harness in (('1', 1, 'claude'), ('2', 2, 'claude'), (CODEX_MEMBER, None, 'codex')):
                roles.add_member(conn, roles.Member('coordinator', member_id, row, harness, None, None, 'x',
                                                    '2026-12-14T10:00', 'session', None))
    else:
        seat(folder, holder=CODEX_MEMBER if state == 'held by codex' else None, member_rows=rows,
             fence='old-token' if state == 'held by codex' else None,
             reserved='1' if state == 'reserved for another' else None)
    before = holder(folder)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: [identity.Proc(10, 1, 'pwsh.exe', 5, '')])
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    assert run(tmp_path, 'claim', 'coordinator', '--takeover', '--to', '2', sid=None) == 0
    now = holder(folder)
    assert (now.holder, now.fence_hash, now.reserved_for) == ('2', None, None)
    assert now.revision == (before.revision + 1 if before else 1)
    assert capsys.readouterr().out.strip() == f'coordinator moved to 2 (claude), revision {now.revision}'  # no token
    assert log_details(folder)[-1] == ('takeover', '2', {'from': before.holder if before else None, 'to': '2'})
    with _writing(folder) as conn:
        assert store.read_coordinator(conn)['holder'] == SID_B  # the mirror names the Claude holder


# -- slice final review fixes (F-M4..F-M7) ---------------------------------------------------------------------------

def test_kept_claim_refreshes_process_and_mirror(folder, tmp_path, monkeypatch):
    """F-M4 (spec D1): the holder resumed in a new process repeats role claim: its member row and the coordinator
    mirror take the new pid and start."""
    from test_role_commands import own_process
    seat(folder, holder='1', member_rows=((1, 'claude'), (2, 'claude')))
    own_process(monkeypatch, folder, 4343, 888)
    assert claim(tmp_path) == 0
    with _writing(folder) as conn:
        member, data = roles.member(conn, 'coordinator', '1'), store.read_coordinator(conn) or {}
    assert (member.pid, member.proc_start) == (4343, '888')
    assert (data.get('holder'), data.get('holderPid'), data.get('holderProcStart')) == (SID_A, 4343, '888')


def test_role_hook_refreshes_process_and_mirror(folder, tmp_path, monkeypatch, privacy_git):
    """F-M4: `role hook` is a role command too: the holder's member row and the mirror take its current process."""
    from test_role_commands import git, own_process
    git(folder, 'init', '-q')
    seat(folder, holder='1', member_rows=((1, 'claude'), (2, 'claude')))
    own_process(monkeypatch, folder, 4444, 999)
    assert run(tmp_path, 'hook') == 0
    with _writing(folder) as conn:
        member, data = roles.member(conn, 'coordinator', '1'), store.read_coordinator(conn) or {}
    assert (member.pid, member.proc_start) == (4444, '999')
    assert (data.get('holderPid'), data.get('holderProcStart')) == (4444, '999')


def test_legacy_holder_changed_between_read_and_write_refused(folder, tmp_path, monkeypatch, capsys):
    """F-M5: no binding; the legacy holder (ships) read as gone, then a concurrent `register --coordinator` names
    terrain before the claim's write transaction (injected where the claim reads main's tip, between the two):
    CHANGED, nothing bound, terrain's record kept."""
    ships_holds(folder, tmp_path, monkeypatch, None)

    def tip(project):
        coordinator_file(tmp_path, SID_C, 102, START + 102)
        return None
    monkeypatch.setattr(seat_mod, '_main_tip', tip)
    assert judged_claim(tmp_path, folder, gone) == 1
    assert capsys.readouterr().out.strip() == seat_mod.CHANGED
    assert holder(folder) is None
    with _writing(folder) as conn:
        assert store.read_coordinator(conn)['holder'] == SID_C
    assert ('claim refused', '1') in log_rows(folder)


def test_kept_claim_keeps_the_former_holders_line(folder, tmp_path):
    """F-M6: after the seat moved 1 -> 2, the new holder's repeated claim (a kept row at the same revision) leaves
    the former holder's start line 'you no longer hold'."""
    import role_note_text as note_text
    seat(folder, holder='1', member_rows=((1, 'claude'), (2, 'claude')))
    with _writing(folder) as conn:
        roles.move_seat(conn, 'coordinator', 1, holder='2', reserved_for=None, fence_hash=None, claim_tip=None,
                        since='2026-12-14T12:00')
        roles.log(conn, '2026-12-14T12:00', 'coordinator', 2, '2', 'claim', {'from': '1', 'to': '2'})
    assert claim(tmp_path, SID_B) == 0
    with _writing(folder) as conn:
        assert note_text.session_role_lines(conn, SID_A) == [
            'you no longer hold coordinator since 2026-12-14T12:00 (revision 2)']


@pytest.mark.parametrize('argv', [('join', 'coordinator'), ('join', 'coordinator', '--harness', 'codex', '--label', 'c'),
                                  ('leave', 'coordinator'), ('hook',), ('claim', 'coordinator', '--because', 'x'),
                                  ('claim', 'coordinator', '--takeover', '--to', '1')])
def test_refused_role_verbs_never_make_a_db(tmp_path, monkeypatch, capsys, argv):
    """F-M7: in a folder with no sessions database each writing verb refuses without making one (no log row)."""
    from sessions_base import DATABASE
    from test_role_commands import own_process
    bare = project(tmp_path, 'Bare')
    coordinated(tmp_path, bare)
    monkeypatch.chdir(bare)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    own_process(monkeypatch, bare, 4242, 777)
    assert run(tmp_path, *argv) == 1
    assert capsys.readouterr().out.strip() == role.NO_STORE
    assert not (bare / DATABASE).exists()


# -- the owner's fence switch (j728 W2) -----------------------------------------------------------------------------------

def fence_list(folder):
    with _writing(folder) as conn:
        return role_fence.fence_off(conn)


def shown(tmp_path, capsys):
    capsys.readouterr()
    assert run(tmp_path, 'show', 'coordinator') == 0
    return capsys.readouterr().out.splitlines()


def test_owner_fence_switch_needs_the_console_and_role_show_says_off(folder, tmp_path, monkeypatch, capsys):
    """`role fence coordinator off|on`: a session refused first (the user's terminal only), then no console proof ->
    OWNER_ONLY, the setting unchanged; with the code typed: set, one role_log row (holder, revision), the seat row
    untouched, `role show` prints `fence: off`, and power_refusal allows a non-holder with the basis. On again: refused
    as before. A role without powers has no fence."""
    seat(folder, holder='1', member_rows=((1, 'claude'), (2, 'claude')))
    held = holder(folder)
    with pytest.raises(Refusal):
        run(tmp_path, 'fence', 'coordinator', 'off')  # a session's env
    assert run(tmp_path, 'fence', 'coordinator', 'off', sid=None) == 1  # Claude walk, no console
    assert capsys.readouterr().out.strip() == role.OWNER_ONLY and fence_list(folder) == []
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: Console(right=False))
    assert run(tmp_path, 'fence', 'coordinator', 'off', sid=None) == 1  # wrong code
    assert fence_list(folder) == [] and '  fence: off' not in shown(tmp_path, capsys)
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    assert run(tmp_path, 'fence', 'coordinator', 'off', sid=None) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == 'coordinator fence off'
    assert fence_list(folder) == ['coordinator'] and holder(folder) == held
    assert log_details(folder)[-1] == ('fence off', None, {'holder': '1', 'revision': 1})
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    assert '  fence: off' in shown(tmp_path, capsys)
    assert run(tmp_path, 'show', 'coordinator', '--json') == 0  # review T5: JSON (and the board) carry it too
    assert json.loads(capsys.readouterr().out)['roles'][0]['fenceOff'] is True
    said: list[str] = []
    assert role.power_refusal(folder, 'push', env(tmp_path, SID_B), basis=said) is None  # member 2, not the holder
    assert said == [role_fence.fence_off_basis('coordinator')]
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    assert run(tmp_path, 'fence', 'coordinator', 'on', sid=None) == 0
    assert fence_list(folder) == [] and log_details(folder)[-1] == ('fence on', None, {'holder': '1', 'revision': 1})
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    assert '  fence: off' not in shown(tmp_path, capsys)
    assert role.power_refusal(folder, 'push', env(tmp_path, SID_B)) is not None
    assert run(tmp_path, 'fence', 'docs', 'off', sid=None) == 1
    assert capsys.readouterr().out.strip() == seat_mod.NO_FENCE.format(role='docs', roles='coordinator')

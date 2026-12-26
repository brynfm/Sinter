"""Pi sessions: send, the reverse path, the wake file (j353 spec D3 send [I7], D4 [I1, I8, m1, m5, m11, m13]; plan T5).
A Pi row's `pi session send` files a j58 job for a Claude session or a bound outside row (keyed by its row id), cleared
by the coordinator; a Claude session closes a Pi sender's job with a note that reaches the Pi row's outbox; the wake
file `<pi state>/sessions/<row id>.wake` is made after the commit on a grant with clearance, a message, a reverse
note, a clear of a job for the row; leave and release delete it. Every write in temp folders: the project, {pi_state}
(conftest: SINTER_PI_STATE), AG state, Pi's agent folder, the user's home."""
import json
import os
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_core as core
import sessions
import sessions_external as external
import sessions_files
import sessions_halt
import sessions_outside as outside
import sessions_outside_rows as outside_rows
import sessions_pi_session
import sessions_wake_file as wake_file
from helpers import (NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, me, message_file, project,
                     put_file, store, use_home)
from outside_cases import fake_tree, pi_env

STAMP = '2026-10-06T19:10:00Z'
BUILDER, MAPPER = 'pi:builder', 'pi:mapper'
B_CHAT = '1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d'
M_CHAT = '6f5e4d3c-2b1a-4f9e-8d7c-6b5a4f3e2d1c'
AG_NAME, AG_ROW = 'antigravity:painter', 'ag-7d1e2f30-4a5b-4c6d-8e9f-a0b1c2d3e4f5'
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Acme: guns, ships, terrain running (terrain the coordinator, its day open); pi:builder (B_CHAT) and pi:mapper
    (M_CHAT) joined; every state folder a temp one."""
    monkeypatch.setenv('SINTER_AG_STATE', str(tmp_path / 'ag-state'))
    monkeypatch.setenv('PI_CODING_AGENT_DIR', str(tmp_path / 'pi-agent'))
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={})
    with sessions._writing(folder) as conn:
        for name in (BUILDER, MAPPER):
            store.add_external(conn, name, STAMP)
    prefix = tmp_path / 'skill' / 'pi-command.json'
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    monkeypatch.setattr(sessions_pi_session, 'PREFIX_FILE', prefix)
    monkeypatch.setattr(sessions_pi_session, 'make_tree', fake_tree)
    assert pi(tmp_path, 'join', '--role', 'builder', chat=B_CHAT) == 0
    assert pi(tmp_path, 'join', '--role', 'mapper', chat=M_CHAT) == 0
    return folder


def pi_env_of(tmp_path, chat):
    return {'CLAUDE_CONFIG_DIR': str(tmp_path), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
            'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'), **pi_env(chat)}


def pi(tmp_path, *argv, chat=B_CHAT):
    return sessions.main(['pi', 'session', *argv], pi_env_of(tmp_path, chat), NOW)


def pi_send(tmp_path, to, text='Fit the gun\nThe whole job.', chat=B_CHAT):
    """`pi session send --to TO --text-file F` from `chat`, its Claude sessions alive."""
    env, harness = pi_env_of(tmp_path, chat), sessions_pi_session.harness()
    caller = outside.outside_caller(env, harness)
    return outside.run_send(caller, env, NOW, to, str(message_file(tmp_path, text)), harness, state_of=alive)


def claude(tmp_path, sid=SID_C, pid=102):
    return {**me(tmp_path, sid=sid, pid=pid), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
            'SINTER_PI_STATE': str(tmp_path / 'pi-state'), 'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent')}


def clear(tmp_path, number):
    return external.run_external(tmp_path, claude(tmp_path), NOW, 'clear', f'j{number}', state_of=alive,
                                 in_chain=lambda pid: pid == 102)


def row(chat):
    return core.row_id(chat, core.PI_PREFIX)


def pi_state():
    return Path(os.environ['SINTER_PI_STATE'])


def wake(chat):
    return core.wake_file(row(chat), pi_state())


def state(chat):
    return json.loads(core.state_file(pi_state(), row(chat)).read_text(encoding='utf-8'))


def set_state(chat, **data):
    path = core.state_file(pi_state(), row(chat))
    path.write_text(json.dumps({**state(chat), **data}), encoding='utf-8')


def seen(chat, ago=timedelta(minutes=5), busy=False):
    set_state(chat, **{core.KEY_SEEN_AT: (NOW - ago).strftime('%Y-%m-%dT%H:%M:%SZ'), core.KEY_BUSY: busy})


def today():
    return NOW.astimezone().strftime(core.COST_DAY_FORMAT)


def filed(capsys):
    out = capsys.readouterr().out
    return int(out.split('Filed j', 1)[1].split(' ', 1)[0])


def outside_job(folder, number):
    with sessions._reading(folder) as conn:
        return store.external_job(conn, number)


def key(folder, conversation):
    with sessions._reading(folder) as conn:
        return store.key_of(conn, conversation)


def outbox(folder, name):
    with sessions._reading(folder) as conn:
        return [(each['from_name'], each['text']) for each in store.unread_outbox(conn, name)]


def done(tmp_path, number, note=None, sid=SID_A, pid=100):
    note_file = str(message_file(tmp_path, note)) if note is not None else None
    return sessions.run_backlog(tmp_path, claude(tmp_path, sid, pid), NOW, 'done', number=f'j{number}',
                                state_of=alive, note_file=note_file)


# -- send: j58's path, under the Pi row's name ------------------------------------------------------------------------

def test_send_files_j58_job_cleared_by_coordinator(board, tmp_path, capsys):
    capsys.readouterr()
    assert pi_send(tmp_path, 'guns') == 0
    number = filed(capsys)
    found = outside_job(board, number)
    assert found['origin_name'] == BUILDER and found['owner'] == key(board, SID_A) and found['cleared_at'] is None
    assert sessions.run_backlog(tmp_path, claude(tmp_path, SID_A, 100), NOW, None, state_of=alive) == 0
    assert f'j{number}' not in capsys.readouterr().out  # unseen until the coordinator clears it
    assert clear(tmp_path, number) == 0
    assert outside_job(board, number)['cleared_at'] is not None
    capsys.readouterr()
    assert sessions.run_backlog(tmp_path, claude(tmp_path, SID_A, 100), NOW, None, state_of=alive) == 0
    out = capsys.readouterr().out
    assert f'j{number}' in out and BUILDER in out


def test_send_caps_kept(board, tmp_path, monkeypatch):
    monkeypatch.setattr(external, 'OPEN_PER_NAME', 1)
    assert pi_send(tmp_path, 'guns') == 0
    with pytest.raises(sessions.Refusal) as refused:
        pi_send(tmp_path, 'ships')
    assert str(refused.value) == external.NAME_FULL.format(name=BUILDER, most=1)
    monkeypatch.setattr(external, 'OPEN_PER_NAME', 5)
    monkeypatch.setattr(external, 'OPEN_PER_DB', 1)
    with pytest.raises(sessions.Refusal) as refused:
        pi_send(tmp_path, 'ships', chat=M_CHAT)
    assert str(refused.value) == external.PROJECT_FULL.format(most=1)


def test_send_to_pi_row(board, tmp_path, capsys):
    """By the command line: the job keyed by the target row's id; once cleared, its inbox lists it."""
    capsys.readouterr()
    assert pi(tmp_path, 'send', '--to', MAPPER, '--text-file', str(message_file(tmp_path, 'Map the coast'))) == 0
    number = filed(capsys)
    found = outside_job(board, number)
    assert found['owner'] == key(board, row(M_CHAT)) and found['origin_name'] == BUILDER
    assert clear(tmp_path, number) == 0
    capsys.readouterr()
    assert pi(tmp_path, 'inbox', chat=M_CHAT) == 0
    out = capsys.readouterr().out
    assert f'j{number}' in out and 'Map the coast' in out


def test_send_to_ag_row(board, tmp_path):
    put_file(tmp_path, AG_ROW, None, name=AG_NAME, updatedAt=STAMP)
    with sessions._writing(board) as conn:
        store.add_external(conn, AG_NAME, STAMP)
    assert pi_send(tmp_path, AG_NAME) == 0
    with sessions._reading(board) as conn:
        jobs = [each for each in conn.execute("SELECT * FROM jobs WHERE origin = 'external'").fetchall()]
    assert [each['owner'] for each in jobs] == [key(board, AG_ROW)]


def test_send_to_coordinator_refused(board, tmp_path):
    with pytest.raises(sessions.Refusal) as refused:
        pi_send(tmp_path, 'terrain')
    assert str(refused.value) == external.TO_COORDINATOR


def test_send_unknown_target_refused(board, tmp_path):
    with pytest.raises(sessions.Refusal) as refused:
        pi_send(tmp_path, 'nobody')
    assert str(refused.value).startswith('nobody is no running or parked session here: send to ')


def test_send_needs_a_join(board, tmp_path):
    assert pi(tmp_path, 'leave', chat=M_CHAT) == 0
    with pytest.raises(sessions.Refusal) as refused:
        pi_send(tmp_path, 'guns', chat=M_CHAT)
    assert str(refused.value) == outside.PI.texts.not_joined


# -- wakes: after the commit, only on clearance and messages ----------------------------------------------------------

def test_clear_of_job_to_pi_row_wakes(board, tmp_path, capsys):
    capsys.readouterr()
    assert pi_send(tmp_path, MAPPER) == 0
    number = filed(capsys)
    assert not wake(M_CHAT).exists()  # filed, uncleared: nobody woken
    assert clear(tmp_path, number) == 0
    assert wake(M_CHAT).exists() and not wake(B_CHAT).exists()
    assert state(M_CHAT)[core.KEY_WAKES] == {core.WAKES_DATE: today(), core.WAKES_COUNT: 1}


def test_backlog_done_note_posts_to_pi_outbox_and_wakes(board, tmp_path, capsys):
    capsys.readouterr()
    assert pi_send(tmp_path, 'guns') == 0
    number = filed(capsys)
    assert clear(tmp_path, number) == 0
    assert not wake(B_CHAT).exists()  # a clear for a Claude session wakes no Pi row
    assert done(tmp_path, number, 'Fitted: commit abc123.') == 0
    assert outbox(board, BUILDER) == [('guns', 'Fitted: commit abc123.')]
    assert wake(B_CHAT).exists()
    with sessions._reading(board) as conn:
        assert store.job(conn, number)['closed_at'] is not None
    capsys.readouterr()
    assert pi(tmp_path, 'inbox', chat=B_CHAT) == 0
    assert 'Fitted: commit abc123.' in capsys.readouterr().out


def test_backlog_done_note_required_for_pi_sender(board, tmp_path, capsys):
    capsys.readouterr()
    assert pi_send(tmp_path, 'guns') == 0
    number = filed(capsys)
    assert clear(tmp_path, number) == 0
    with pytest.raises(sessions.Refusal) as refused:
        done(tmp_path, number)
    assert str(refused.value) == external.NOTE_NEEDED.format(id=number, name=BUILDER)
    with pytest.raises(sessions.Refusal):
        done(tmp_path, number, '   ')  # blank once cleaned
    with sessions._reading(board) as conn:
        assert store.job(conn, number)['closed_at'] is None
    assert outbox(board, BUILDER) == [] and not wake(B_CHAT).exists()


def test_reverse_post_private_name_fixed_text(board, tmp_path, capsys):
    (board / external.PRIVATE_NAMES).write_text('Zebrafish = a client\n', encoding='utf-8')
    capsys.readouterr()
    assert pi_send(tmp_path, 'guns') == 0
    number = filed(capsys)
    assert clear(tmp_path, number) == 0
    assert done(tmp_path, number, 'Done for zebrafish.') == 0
    assert outbox(board, BUILDER) == [('guns', external.REVERSE_FIXED.format(id=number, closer='guns'))]
    assert wake(B_CHAT).exists()


def test_wake_on_grant_with_clearance(board, tmp_path, capsys):
    seen(M_CHAT)
    capsys.readouterr()
    assert sessions.run_grant(tmp_path, claude(tmp_path), NOW, MAPPER, 1, 'j1', state_of=alive) == 0
    out = capsys.readouterr().out
    assert outside_rows.GRANT_PI_AWAKE.format(name=MAPPER, what='its next task', line='j1') in out
    assert wake(M_CHAT).exists()
    wake(M_CHAT).unlink()
    assert sessions.run_grant(tmp_path, claude(tmp_path), NOW, MAPPER, 0, state_of=alive) == 0  # taken back
    assert not wake(M_CHAT).exists()


def test_wake_on_message(board, tmp_path, capsys):
    assert sessions.run_send(tmp_path, claude(tmp_path, SID_A, 100), NOW, None, f'external:{MAPPER}', 'Hello',
                             None, state_of=alive) == 0
    assert wake(M_CHAT).exists() and not wake(B_CHAT).exists()
    assert 'not woken' not in capsys.readouterr().out
    wake(M_CHAT).unlink()
    set_state(M_CHAT, **{core.KEY_WAKES: {core.WAKES_DATE: today(), core.WAKES_COUNT: wake_file.PI_WAKES_PER_DAY}})
    for why in (wake_file.SPENT.format(most=wake_file.PI_WAKES_PER_DAY), wake_file.NOT_WRITTEN):  # the sender is told
        assert sessions.run_send(tmp_path, claude(tmp_path, SID_A, 100), NOW, None, f'external:{MAPPER}', 'Again',
                                 None, state_of=alive) == 0
        assert wake_file.NOT_STARTED.format(row=row(M_CHAT), why=why) + '\n' in capsys.readouterr().out
        core.state_file(pi_state(), row(M_CHAT)).unlink(missing_ok=True)  # the next round: nothing to count in
    with sessions._writing(board) as conn:
        store.add_external(conn, 'pi:idle', STAMP)  # a name no Pi session holds: posted, nothing to wake
    assert sessions.run_send(tmp_path, claude(tmp_path, SID_A, 100), NOW, None, 'external:pi:idle', 'Hello',
                             None, state_of=alive) == 0
    assert 'not woken' not in capsys.readouterr().out


def test_the_end_of_a_halt_wakes_the_chats_it_held_from_cleared_work(board, tmp_path, capsys, monkeypatch):
    """A wake that comes under the halt is used up without work: without a new one the chat stays idle for good."""
    def halt(action):
        return sessions_files._in_scope(lambda: sessions_halt.run_halt(
            tmp_path, claude(tmp_path), NOW, action, 'as I said', state_of=alive))  # as the command: the wake after its commit
    for name in (BUILDER, MAPPER):
        assert sessions.run_queue(tmp_path, claude(tmp_path), NOW, name, job='Map the coast', state_of=alive, work=True) == 0
    assert halt('pause') == 0
    assert sessions.run_grant(tmp_path, claude(tmp_path), NOW, MAPPER, 1, 'Map the coast', state_of=alive) == 0
    wake(M_CHAT).unlink()  # taken by the chat, whose go then stopped
    assert halt('resume') == 0
    assert wake(M_CHAT).exists() and not wake(B_CHAT).exists()  # builder's job is not cleared
    wake(M_CHAT).unlink()
    set_state(M_CHAT, **{core.KEY_WAKES: {core.WAKES_DATE: today(), core.WAKES_COUNT: wake_file.PI_WAKES_PER_DAY}})
    for said in (wake_file.UNWOKEN.format(name=MAPPER), wake_file.NOT_LOOKED):  # the halt ends and it says who stays idle
        assert halt('pause') == 0
        capsys.readouterr()
        assert halt('resume') == 0
        first, second = capsys.readouterr().out.splitlines()
        assert first.startswith('Resumed: ') and second == said
        monkeypatch.setattr(core, 'SCHEMA_EXPECTED', 0)  # the next round's read fails


def test_no_wake_on_bare_queue(board, tmp_path):
    assert sessions.run_queue(tmp_path, claude(tmp_path), NOW, MAPPER, job='Map the coast',
                              state_of=alive, work=True) == 0
    assert not wake(M_CHAT).exists()


def test_wake_cap_20(board):
    env, folder = {'SINTER_PI_STATE': str(pi_state())}, pi_state()
    set_state(M_CHAT, **{core.KEY_WAKES: {core.WAKES_DATE: today(), core.WAKES_COUNT: wake_file.PI_WAKES_PER_DAY - 1}})
    assert wake_file.write_wake(env, row(M_CHAT), NOW) is True
    assert state(M_CHAT)[core.KEY_WAKES][core.WAKES_COUNT] == wake_file.PI_WAKES_PER_DAY
    wake(M_CHAT).write_text('left', encoding='utf-8')  # the chat could not remove it: only a new file wakes it
    assert wake_file.write_wake(env, row(M_CHAT), NOW) is True and wake(M_CHAT).read_bytes() == b''  # not counted
    assert state(M_CHAT)[core.KEY_WAKES][core.WAKES_COUNT] == wake_file.PI_WAKES_PER_DAY
    wake(M_CHAT).unlink()
    assert wake_file.write_wake(env, row(M_CHAT), NOW) is False and not wake(M_CHAT).exists()  # over the cap
    assert wake_file.write_wake(env, row(M_CHAT), NOW + timedelta(days=1), folder) is True  # a new day
    assert state(M_CHAT)[core.KEY_WAKES][core.WAKES_COUNT] == 1
    assert wake_file.write_wake(env, AG_ROW, NOW) is False  # an Antigravity row has no wake file


def test_wake_made_by_rename_never_opened(board, monkeypatch):
    """A-M1: the wake file appears by a rename of a closed temp file beside it, never opened under its own name: the
    extension's unlink on the watch event never meets this writer's open handle (Windows refuses that unlink)."""
    env = {'SINTER_PI_STATE': str(pi_state())}
    set_state(M_CHAT)
    final = wake(M_CHAT)
    opened, real_open = [], os.open
    monkeypatch.setattr(os, 'open', lambda path, *args, **kwargs: opened.append(os.fspath(path))
                        or real_open(path, *args, **kwargs))
    assert wake_file.write_wake(env, row(M_CHAT), NOW) is True
    assert final.is_file() and os.fspath(final) not in opened
    assert sorted(each.name for each in final.parent.iterdir() if each.name.startswith(final.name)) == [final.name]


def test_wake_after_commit(board, tmp_path, monkeypatch, capsys):
    """Inside main's one write transaction the wake comes after the commit: the grant reads back saved."""
    seen(M_CHAT)
    real, calls = wake_file.write_wake, []

    def spy(env, row_id, now, folder=None):
        grants = sessions.load_coordinator(board).data['grants']  # a fresh read: committed rows only
        calls.append(row_id in grants)
        return real(env, row_id, now, folder)

    monkeypatch.setattr(wake_file, 'write_wake', spy)
    run = sessions_files._in_scope(
        lambda: sessions.run_grant(tmp_path, claude(tmp_path), NOW, MAPPER, 1, 'j1', state_of=alive))
    assert run == 0 and calls == [True] and wake(M_CHAT).exists()
    assert 'it starts at once if idle' in capsys.readouterr().out
    with pytest.raises(sessions.Refusal):
        sessions_files._in_scope(
            lambda: sessions.run_grant(tmp_path, claude(tmp_path), NOW, MAPPER, 1, None, state_of=alive))
    assert calls == [True]  # refused: no wake


def test_wake_write_failure_keeps_verb(board, tmp_path, monkeypatch, capsys):
    """A sandboxed caller cannot write {pi_state}: the grant stands, its line says the session sees it later."""
    seen(M_CHAT)

    def denied(*args, **kwargs):
        raise PermissionError('sandboxed')

    monkeypatch.setattr(core, 'locked', denied)
    capsys.readouterr()
    assert sessions.run_grant(tmp_path, claude(tmp_path), NOW, MAPPER, 1, 'j1', state_of=alive) == 0
    assert outside_rows.GRANT_PI_LINE.format(name=MAPPER, what='its next task', line='j1') in capsys.readouterr().out
    assert row(M_CHAT) in sessions.load_coordinator(board).data['grants'] and not wake(M_CHAT).exists()


# -- the grant line by the row's state (D4 [m5]) ----------------------------------------------------------------------

def pi_row(busy=False, seen_at='2026-10-06T19:55:00Z', quiet=None, ended_at=None):
    return outside_rows.OutsideRow(name=MAPPER, session_id=row(M_CHAT), status=None, seen_at=seen_at, busy=busy,
                                   quiet=quiet, open=0, ended_at=ended_at)


def test_grant_line_not_running():
    not_running = outside_rows.GRANT_PI_LINE.format(name=MAPPER, what='its next task', line='j1')
    assert 'not running: it sees it when it next runs' in not_running
    for each in (pi_row(seen_at=None), pi_row(quiet=timedelta(hours=2)),
                 pi_row(ended_at='2026-10-06T19:55:00Z'), pi_row(ended_at='2026-10-06T19:56:00Z')):
        assert wake_file.grant_line_for(each, True, 'its next task', 'j1') == not_running
    assert wake_file.grant_line_for(pi_row(busy=True), False, 'its next task', 'j1') == not_running  # no wake


def test_grant_to_cleanly_ended_row_says_not_running(board, tmp_path, capsys):
    """B-I1: the hook stamped endedAt at the runtime's clean end (seen 1 min ago): no process reads the wake."""
    set_state(M_CHAT, **{core.KEY_SEEN_AT: (NOW - timedelta(minutes=1)).strftime('%Y-%m-%dT%H:%M:%SZ'),
                         core.KEY_BUSY: False,
                         core.KEY_ENDED_AT: (NOW - timedelta(minutes=1)).strftime('%Y-%m-%dT%H:%M:%SZ')})
    capsys.readouterr()
    assert sessions.run_grant(tmp_path, claude(tmp_path), NOW, MAPPER, 1, 'j1', state_of=alive) == 0
    assert outside_rows.GRANT_PI_LINE.format(name=MAPPER, what='its next task', line='j1') in capsys.readouterr().out
    assert wake(M_CHAT).exists()


def test_grant_line_busy_or_recent():
    awake = outside_rows.GRANT_PI_AWAKE.format(name=MAPPER, what='its next 2 tasks', line='j1, j2')
    assert 'it starts at once if idle, else at its next turn' in awake
    for each in (pi_row(busy=True), pi_row(), pi_row(ended_at='2026-10-06T19:54:59Z')):  # seen since its end
        assert wake_file.grant_line_for(each, True, 'its next 2 tasks', 'j1, j2') == awake


# -- lifecycle (D1 [m13]) ---------------------------------------------------------------------------------------------

def test_leave_and_release_delete_wake(board, tmp_path):
    wake(M_CHAT).write_text('', encoding='utf-8')
    assert pi(tmp_path, 'leave', chat=M_CHAT) == 0
    assert not wake(M_CHAT).exists()
    wake(B_CHAT).write_text('', encoding='utf-8')
    assert sessions_files._in_scope(lambda: external.run_release(
        tmp_path, claude(tmp_path), NOW, BUILDER, False, state_of=alive, in_chain=lambda pid: pid == 102)) == 0
    assert not wake(B_CHAT).exists()

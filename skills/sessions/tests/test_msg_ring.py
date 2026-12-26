"""j686 A: a stored message rings its Codex chat through `codex queue`: fixed words and a count; one ring until the
chat looked; a ring that fails leaves the message stored. No real Codex chat or command (conftest codex_seams)."""
import hashlib
import importlib.util
import os
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import sessions_codex_chats as codex_chats
import sessions_msg_ring as ring
import sessions_msg_store as msg_store
import sessions_store as store
from sessions_files import _writing
from sessions_store import StoreBusy
from test_msg_send import NOW, refused, snapshot, STAMP, world, X, Y  # noqa: F401 -- world: the fixture

THREAD = '01a2808f-d1b5-7f60-a786-fa8fe0bf2a73'
CHAT = 'codex-000000aa'


@pytest.fixture
def rung(world, tmp_path, monkeypatch):
    """The argv and environment of every ring; `rung.answer` = what codex says (None: took it)."""
    folder = tmp_path / 'codex-sessions' / '2026' / '12' / '14'
    folder.mkdir(parents=True)
    (folder / f'rollout-2026-12-14T10-00-00-{THREAD}.jsonl').write_text('{}\n', encoding='utf-8')
    with _writing(world.folder) as conn:
        msg_store.insert_pending(conn, msg_store.ChatMember(
            CHAT, 'codex', 'Builder chat', hashlib.sha256(THREAD.encode()).hexdigest(), 'pending', 'c' * 64, STAMP, STAMP,
            None, None, None, None))
        msg_store.set_state(conn, CHAT, 'member', STAMP, str(world.a))

    class Calls(list):
        answer = None
    calls = Calls()

    def run(argv, env):
        calls.append((argv, env))
        return calls.answer
    monkeypatch.setattr(ring, 'codex_program', lambda: ['codex'])
    monkeypatch.setattr(ring, 'run', run)
    return calls


def test_a_stored_message_rings_once_until_the_chat_looked(world, rung, capsys):
    world.send(world.a, CHAT, 'Please check the secret parser.')
    [(argv, env)] = rung
    assert argv[:5] == ['codex', 'queue', '--thread', THREAD, '--message'] and len(argv) == 6
    assert argv[5].startswith("Automatic notice from this project's message box, not typed by the user: 1 unread. Call `sessions`, ")
    assert argv[5].endswith('sessions.py" msg inbox')
    for told in ('secret', 'Builder', f'({world.a})', CHAT):  # no body, label, sender or member id
        assert told not in argv[5]
    assert not any(key.startswith('CLAUDE') for key in env)
    assert ring.RUNG in capsys.readouterr().out
    world.send(world.b, CHAT, 'Another one.')
    assert len(rung) == 1 and 'it has not looked yet' in capsys.readouterr().out
    world.inbox(CHAT)
    world.send(world.a, CHAT, 'A third.')
    assert len(rung) == 2


def test_nothing_stored_rings_nobody(world, rung):
    refused(world.send, world.a, CHAT, '   ')
    world.send(CHAT, world.a, 'To a Claude session.')
    world.send(world.a, CHAT, 'Once.')
    world.inbox(CHAT)
    world.send(world.a, CHAT, 'Once.', now=NOW + timedelta(seconds=5))  # the same message: not stored again
    assert len(rung) == 1


def test_two_chats_answering_each_other_stop_at_the_hourly_cap(world, rung):
    for number in range(ring.RINGS_PER_HOUR + 3):
        world.send(world.a, CHAT, f'Message {number}', now=NOW + timedelta(minutes=number))
        world.inbox(CHAT, now=NOW + timedelta(minutes=number))
    assert len(rung) == ring.RINGS_PER_HOUR
    with _writing(world.folder) as conn:
        chat = msg_store.chat_member(conn, CHAT)
    assert ring.ring_seat(world.env(world.a), world.folder, chat, NOW + timedelta(minutes=50))  # the seat's ring counts apart
    assert rung.pop()[0][5] == ring.SEAT_NOTICE and 'take_seat' in ring.SEAT_NOTICE
    world.send(world.a, CHAT, 'Much later', now=NOW + timedelta(hours=2))
    assert len(rung) == ring.RINGS_PER_HOUR + 1


def test_a_failed_ring_keeps_the_message_and_the_next_one_rings(world, rung, monkeypatch, capsys):
    rung.answer = 'codex ended with code 1'
    assert world.send(world.a, CHAT, 'First.') == 0
    assert ring.NOT_RUNG_NO_TICKER.format(why='codex ended with code 1', at='10:05') in capsys.readouterr().out
    assert world.rows()[-1].body == 'First.'
    rung.answer = None
    world.send(world.a, CHAT, 'Second.')
    assert len(rung) == 2 and ring.RUNG in capsys.readouterr().out
    world.inbox(CHAT)
    rung.answer = 'codex did not start'
    for number in range(ring.RINGS_PER_HOUR + 1):
        world.send(world.a, CHAT, f'While broken {number}')
    rung.answer = None
    capsys.readouterr()
    world.send(world.a, CHAT, 'Repaired.')  # failed rings use up nothing
    assert ring.RUNG in capsys.readouterr().out
    rung.clear()
    world.send(world.a, X, 'No chat file.')
    assert 'its chat file was not found' in capsys.readouterr().out
    monkeypatch.setattr(ring, 'codex_program', lambda: None)
    world.send(world.a, Y, 'No codex.')
    assert 'no codex command found' in capsys.readouterr().out
    assert list(rung) == []


def test_npm_shim_is_run_as_node_and_its_script(tmp_path, monkeypatch):
    """A .cmd would be parsed by cmd.exe: never started."""
    spec = importlib.util.spec_from_file_location('ring_as_written', Path(ring.__file__))
    fresh = importlib.util.module_from_spec(spec)  # conftest replaced codex_program: this is the one as written
    monkeypatch.setitem(sys.modules, 'ring_as_written', fresh)  # its dataclasses look their module up
    spec.loader.exec_module(fresh)
    shim = tmp_path / 'codex.cmd'
    shim.write_text('@echo off', encoding='utf-8')
    monkeypatch.setattr(fresh, 'find_program', lambda name: str(shim) if name == 'codex' else 'C:/node/node.exe')
    assert fresh.codex_program() is None  # no script beside it
    script = tmp_path / 'node_modules' / '@openai' / 'codex' / 'bin' / 'codex.js'
    script.parent.mkdir(parents=True)
    script.write_text('', encoding='utf-8')
    assert fresh.codex_program() == ['C:/node/node.exe', str(script)]


def test_no_codex_command_takes_the_newest_extensions_own_program(tmp_path, monkeypatch):
    """Fault: a user with the VS Code extension alone is never rung, or by the program of an old version."""
    spec = importlib.util.spec_from_file_location('ring_as_written', Path(ring.__file__))
    fresh = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, 'ring_as_written', fresh)
    spec.loader.exec_module(fresh)
    monkeypatch.setattr(fresh, 'find_program', lambda name: None)
    assert fresh.codex_program() is None
    for editor, version in (('.vscode', '26.9.7'), ('.vscode-insiders', '26.10.1'), ('.vscode', '26.11.0')):
        folder = tmp_path / editor / 'extensions' / f'openai.chatgpt-{version}-any-x64' / 'bin' / 'any-x64'
        folder.mkdir(parents=True)
        if version != '26.11.0':  # the newest one's download is not whole: no program in it
            program = folder / ('codex.exe' if fresh.WINDOWS else 'codex')
            program.write_bytes(b'')
            program.chmod(0o755)
    assert fresh.codex_program() == [str(tmp_path / '.vscode-insiders' / 'extensions' / 'openai.chatgpt-26.10.1-any-x64'
                                         / 'bin' / 'any-x64' / program.name)]


def test_a_user_with_the_extension_alone_is_told_a_line_that_runs(tmp_path, monkeypatch):
    """Faults: the texts name `codex resume` to a user who has no such command, or a program's path to one who has it; the line
    holds the home folder's name, so a list of private names holds all of it back."""
    spec = importlib.util.spec_from_file_location('ring_as_written', Path(ring.__file__))
    fresh = importlib.util.module_from_spec(spec)  # conftest replaced extension_only: this is the one as written
    monkeypatch.setitem(sys.modules, 'ring_as_written', fresh)
    spec.loader.exec_module(fresh)
    name, home = 'codex.exe' if fresh.WINDOWS else 'codex', Path.home()
    carried, own = home / '.vscode' / 'extensions' / 'openai.chatgpt-26.9.7-any-x64' / 'bin' / 'any-x64', tmp_path / 'npm'
    monkeypatch.setenv('PATH', str(carried))  # as in a chat the extension runs
    assert fresh.resume_typed('powershell') == 'codex resume'  # no Codex at all
    for folder in (carried, own):
        folder.mkdir(parents=True)
        (folder / name).write_bytes(b'')
        (folder / name).chmod(0o755)
    line = f'"$HOME{os.sep}{(carried / name).relative_to(home)}" resume'
    assert (fresh.resume_typed('powershell'), fresh.resume_typed('posix')) == (f'& {line}', line)
    monkeypatch.setenv('PATH', os.pathsep.join(map(str, (carried, own))))
    assert fresh.resume_typed('powershell') == 'codex resume'

    def unreadable(*_):
        raise PermissionError
    monkeypatch.setattr(fresh, 'find_program', unreadable)
    assert fresh.extension_only() is None


def test_the_seam_keeps_tests_off_the_machines_chats(tmp_path):
    assert codex_chats.sessions_folder({}) == tmp_path / 'codex-sessions'


def test_a_late_failure_never_frees_a_newer_ring(world, rung):
    """Review A2: ring A, the chat looks, ring B, then A's failure: B still stands, and nobody hears that the chat was not rung."""
    with _writing(world.folder) as conn:
        assert ring.claim(conn, CHAT, 1, NOW).ring_now
        msg_store.log(conn, STAMP, CHAT, 'collect', {'ids': [1], 'proof': 'walk'})
        assert ring.claim(conn, CHAT, 2, NOW).ring_now
        msg_store.log(conn, STAMP, CHAT, 'ring failed', {'id': 1, 'why': 'codex did not start'})
        assert 'it has not looked yet' in ring.claim(conn, CHAT, 3, NOW).line and ring.unheard(conn, NOW) == {}


def test_a_role_message_rings_the_codex_chat_holding_its_seat(world, rung, capsys):
    """j725: `role:<name>` whose seat an admitted Codex chat holds rings that chat, as a message to it does; a role
    held by no chat, or a quiet send, rings nobody."""
    world.seat('review', None)
    world.send(world.a, 'role:review', 'Vacant seat.')
    assert rung == []
    world.seat('review', CHAT, revision=1)
    world.send(world.a, 'role:review', 'For whoever reviews.')
    [(argv, _)] = rung
    assert argv[:4] == ['codex', 'queue', '--thread', THREAD] and ring.RUNG in capsys.readouterr().out
    world.inbox(CHAT)
    import sessions_msg_send as send
    assert send.run_send(world.root, world.env(world.a), NOW, 'role:review', 'note', None, 'Quiet.', None,
                         quiet=True) == 0 and len(rung) == 1


# -- j772 (d545, d547): pending rings, the ticker, the detached child -------------------------------------------------

import sessions_msg_ring_due as ring_due  # noqa: E402


def fire(world, now):
    return ring_due.fire_due(world.folder, world.env(world.a), now)


def test_two_sends_inside_the_settle_ride_one_ring(world, rung, capsys):
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, 'First.')
    assert ring.RING_DUE.format(at='10:01') in capsys.readouterr().out
    world.send(world.b, CHAT, 'Second.', now=NOW + timedelta(seconds=20))
    assert ring.RIDES.format(at='10:01') in capsys.readouterr().out
    assert fire(world, NOW + timedelta(seconds=30)) == [] and rung == []
    [line] = fire(world, NOW + timedelta(seconds=61))
    [(argv, _)] = rung
    assert ': 2 unread.' in argv[5] and line.endswith(ring.RUNG)
    assert fire(world, NOW + timedelta(seconds=90)) == [] and len(rung) == 1
    world.send(world.a, CHAT, 'Third.', now=NOW + timedelta(seconds=95))  # rung, not looked: rides, no new ring
    assert 'it has not looked yet' in capsys.readouterr().out


def test_a_capped_message_rings_once_when_the_hour_frees(world, rung, capsys):
    ring_due.touch_ticker(world.folder, NOW)
    for number in range(ring.RINGS_PER_HOUR):
        at = NOW + timedelta(minutes=number)
        ring_due.touch_ticker(world.folder, at)
        world.send(world.a, CHAT, f'Message {number}', now=at)
        fire(world, at + timedelta(seconds=61))
        world.inbox(CHAT, now=at + timedelta(seconds=62))
    assert len(rung) == ring.RINGS_PER_HOUR
    capsys.readouterr()
    late = NOW + timedelta(minutes=ring.RINGS_PER_HOUR)
    ring_due.touch_ticker(world.folder, late)
    world.send(world.a, CHAT, 'Capped.', now=late)
    assert ring.RING_DUE.format(at='11:01') in capsys.readouterr().out  # the first due (10:01) + 1 h
    assert fire(world, NOW + timedelta(minutes=59)) == []
    fire(world, NOW + timedelta(minutes=61))
    assert len(rung) == ring.RINGS_PER_HOUR + 1
    assert fire(world, NOW + timedelta(minutes=62)) == [] and len(rung) == ring.RINGS_PER_HOUR + 1


def test_with_no_ticker_a_capped_message_waits_for_msg_ring(world, rung, capsys):
    for number in range(ring.RINGS_PER_HOUR):
        world.send(world.a, CHAT, f'Message {number}', now=NOW + timedelta(minutes=number))
        world.inbox(CHAT, now=NOW + timedelta(minutes=number))
    capsys.readouterr()
    world.send(world.a, CHAT, 'Capped.', now=NOW + timedelta(minutes=10))
    assert ring.RING_DUE_NO_TICKER.format(at='11:00') in capsys.readouterr().out
    assert len(rung) == ring.RINGS_PER_HOUR
    fire(world, NOW + timedelta(minutes=60))
    assert len(rung) == ring.RINGS_PER_HOUR + 1


def test_a_pending_ring_drops_when_all_was_read_and_fires_after_a_partial_read(world, rung, capsys):
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, 'One.')
    world.inbox(CHAT, now=NOW + timedelta(seconds=10))
    assert fire(world, NOW + timedelta(seconds=61)) == [f'{CHAT}: ring dropped (nothing unread).'] and rung == []
    world.send(world.a, CHAT, 'Two.', now=NOW + timedelta(minutes=2))  # the drop gave the claim back (S1 I3)
    assert ring.RING_DUE.format(at='10:03') in capsys.readouterr().out
    world.send(world.b, CHAT, 'Three.', now=NOW + timedelta(minutes=2, seconds=5))
    first = world.rows()[-2].id
    world.read(CHAT, f'm{first}', now=NOW + timedelta(minutes=2, seconds=10))
    fire(world, NOW + timedelta(minutes=3, seconds=1))
    [(argv, _)] = rung
    assert ': 1 unread.' in argv[5]


def test_a_new_claim_after_a_look_replaces_the_dead_pending_ring(world, rung, capsys):
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, 'One.')
    world.inbox(CHAT, now=NOW + timedelta(seconds=10))
    world.send(world.a, CHAT, 'Two.', now=NOW + timedelta(seconds=20))
    assert ring.RING_DUE.format(at='10:01') in capsys.readouterr().out
    with _writing(world.folder) as conn:
        assert len([row for row in ring.standing(ring.ring_rows(conn, CHAT)) if row.pending]) == 1
    [line] = fire(world, NOW + timedelta(seconds=81))
    assert line.endswith(ring.RUNG) and len(rung) == 1


def test_a_due_ring_goes_out_with_any_send_and_tick_never_waits(world, rung, monkeypatch):
    started = []
    monkeypatch.setattr(ring_due, 'spawn', lambda folder, env, words=(): started.append(folder) or True)
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, 'One.')
    assert started == []
    world.send(world.a, X, 'Elsewhere.', now=NOW + timedelta(minutes=5))  # the mod gone: a send kicks the child
    assert len(started) == 1 and rung == []
    before = snapshot(world.folder)
    assert ring_due.tick_part(world.root, world.env(world.a), NOW + timedelta(minutes=6)) == {'due': 1}
    assert snapshot(world.folder) == before and len(started) == 2 and rung == []  # S1 I1: no row, no wait
    fire(world, NOW + timedelta(minutes=6))
    assert ring_due.tick_part(world.root, world.env(world.a), NOW + timedelta(minutes=7)) == {'due': 0}
    assert len(started) == 2 and len(rung) == 1


def test_the_users_stop_holds_the_rings_nobody_asked_for(world, rung, monkeypatch):
    """The tick and the beat start none, a child under way when the stop is saved rings none, and they stay due after it."""
    import sessions_beat
    import sessions_halt
    started = []
    monkeypatch.setattr(ring_due, 'spawn', lambda folder, env, words=(): started.append(words) or True)
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, 'One.')
    later, env = NOW + timedelta(minutes=2), world.env(world.a)
    beat = SimpleNamespace(project=world.folder, env=env, now=later)
    with _writing(world.folder) as conn:
        store.set_setting(conn, sessions_halt.SETTING, {'state': 'stop'})
    assert ring_due.tick_part(world.root, env, later) == {'due': 0} and not sessions_beat._message_rings(beat) and started == []
    assert ring_due.fire_due(world.folder, env, later, by_itself=True) == [] and rung == []
    with _writing(world.folder) as conn:
        store.set_setting(conn, sessions_halt.SETTING, None)
    assert ring_due.tick_part(world.root, env, later) == {'due': 1} and sessions_beat._message_rings(beat)
    assert started == [ring_due.BY_ITSELF] * 2
    assert len(ring_due.fire_due(world.folder, env, later, by_itself=True)) == 1 and len(rung) == 1


def test_a_pending_ring_no_trigger_fired_expires_and_the_next_message_rings(world, rung, capsys):
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, 'One.')  # pending; then no tick, no msg verb for hours (T1 I1)
    world.send(world.a, CHAT, 'Two.', now=NOW + timedelta(hours=3))
    [(argv, _)] = rung
    assert ': 2 unread.' in argv[5] and ring.RUNG in capsys.readouterr().out


def test_a_fired_ring_that_fails_or_a_chat_gone_releases_the_claim(world, rung, capsys):
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, 'One.')
    rung.answer = 'codex ended with code 1'
    [line] = fire(world, NOW + timedelta(seconds=61))
    assert line.endswith(ring.NOT_RUNG_YET.format(why='codex ended with code 1', at='10:06'))
    rung.answer = None
    ring_due.touch_ticker(world.folder, NOW + timedelta(minutes=2))
    world.send(world.a, CHAT, 'Two.', now=NOW + timedelta(minutes=2))
    assert ring.RING_DUE.format(at='10:03') in capsys.readouterr().out
    with _writing(world.folder) as conn:
        msg_store.set_state(conn, CHAT, 'left', STAMP, str(world.a))
    assert fire(world, NOW + timedelta(minutes=4)) == [f'{CHAT}: ring dropped (chat gone).'] and len(rung) == 1


@pytest.mark.parametrize('case, tries, does_say', [('then it answers', 2, False), ('read between', 1, False), ('it never answers', 3, True)])
def test_a_ring_that_fails_is_tried_again(world, rung, capsys, case, tries, does_say):
    """Faults: one time-out leaves a chat without its message and the sender without a word; a chat that has read it is rung
    again; Codex is asked without end."""
    rung.answer = 'codex did not answer in 20 s'
    said, is_read = [], False
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, 'One.')
    for minute in range(2, 60):
        if len(rung) == 1 and minute == 4:
            rung.answer = None if case == 'then it answers' else rung.answer
            is_read = case == 'read between' and world.inbox(CHAT, now=NOW + timedelta(minutes=minute)) == 0
        said += fire(world, NOW + timedelta(minutes=minute))
        assert len(rung) == (1 if minute < 7 or is_read else 2 if minute < 12 else tries)
    capsys.readouterr()
    world.sent(world.a)
    assert (', not rung (codex did not answer in 20 s)' in capsys.readouterr().out) is does_say
    assert (said[-1] == f'{CHAT}: ring dropped (nothing unread).') is is_read


@pytest.mark.parametrize('busy, logged', [(1, [CHAT, X]), (2, [X])], ids=['once', 'both times'])
def test_a_failure_nobody_can_write_down_stops_no_other_ring(world, rung, monkeypatch, busy, logged):
    """Faults: a busy store ends the round, and the chats after the first count as rung though Codex was never asked for them; one
    busy moment makes a failed ring count as gone out."""
    ring_due.touch_ticker(world.folder, NOW)
    for chat in (CHAT, X):
        world.send(world.a, chat, 'One.')
    asked, writes = [], []
    monkeypatch.setattr(ring, '_ring', lambda env, chat, notice: asked.append(chat) or 'codex did not start')

    def writing(project):
        writes.append(project)
        if len(writes) <= busy:
            raise StoreBusy(project, 'busy')
        return _writing(project)
    monkeypatch.setattr(ring, '_writing', writing)
    said = fire(world, NOW + timedelta(seconds=61))
    assert len(asked) == 2 and [line.partition(':')[0] for line in said] == [CHAT, X] and all('Not rung' in line for line in said)
    with _writing(world.folder) as conn:
        assert [chat for chat, in conn.execute("SELECT member_id FROM msg_log WHERE action = 'ring failed' ORDER BY rowid")] == logged


def test_a_new_message_waits_for_no_second_try_and_failed_tries_fill_the_hour(world, rung, capsys):
    """Faults: a message rides on an older one's second try, minutes later than it would go out alone; tries that time out and
    yet begin a turn each are not counted, so the user's allowance goes on them."""
    rung.answer = 'codex did not answer in 20 s'
    for number in range(ring.RINGS_PER_HOUR):
        world.send(world.a, CHAT, f'Message {number}', now=NOW + timedelta(minutes=number))
        assert len(rung) == number + 1
    capsys.readouterr()
    world.send(world.a, CHAT, 'One more.', now=NOW + timedelta(minutes=9))
    assert ring.RING_DUE_NO_TICKER.format(at='11:00') in capsys.readouterr().out and len(rung) == ring.RINGS_PER_HOUR


def test_inbox_and_read_kick_a_due_ring_and_print_whatever_the_kick_does(world, rung, monkeypatch, capsys):
    started = []
    monkeypatch.setattr(ring_due, 'spawn', lambda folder, env, words=(): started.append(folder) or True)
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, 'One.')
    world.send(CHAT, world.b, 'For B.', now=NOW + timedelta(minutes=2))
    started.clear()
    world.inbox(world.b, now=NOW + timedelta(minutes=2))
    assert len(started) == 1 and 'For B.' in capsys.readouterr().out
    world.read(world.a, f'm{world.rows()[0].id}', now=NOW + timedelta(minutes=2))
    assert len(started) == 2

    def broken(project, now):
        raise OSError('store busy')
    monkeypatch.setattr(ring_due, 'any_due', broken)  # T1 I2: the collected messages still print
    world.send(CHAT, world.b, 'Second for B.', now=NOW + timedelta(minutes=3))
    capsys.readouterr()
    assert world.inbox(world.b, now=NOW + timedelta(minutes=3)) == 0
    assert 'Second for B.' in capsys.readouterr().out

"""j686 A: a stored message rings its Codex chat through `codex queue`: fixed words and a count; one ring until the
chat looked; a ring that fails leaves the message stored. No real Codex chat or command (conftest codex_seams)."""
import hashlib
import importlib.util
from datetime import timedelta
from pathlib import Path

import pytest

import sessions_codex_chats as codex_chats
import sessions_msg_ring as ring
import sessions_msg_store as msg_store
from sessions_files import _writing
from test_msg_send import NOW, refused, STAMP, world, X, Y  # noqa: F401 -- world: the fixture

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
    assert argv[5].startswith("Automatic notice from this project's message box, not typed by the user: 1 unread. Run: ")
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
    world.send(world.a, CHAT, 'Much later', now=NOW + timedelta(hours=2))
    assert len(rung) == ring.RINGS_PER_HOUR + 1


def test_a_failed_ring_keeps_the_message_and_the_next_one_rings(world, rung, monkeypatch, capsys):
    rung.answer = 'codex ended with code 1'
    assert world.send(world.a, CHAT, 'First.') == 0
    assert ring.NOT_RUNG.format(why='codex ended with code 1') in capsys.readouterr().out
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
    spec.loader.exec_module(fresh)
    shim = tmp_path / 'codex.cmd'
    shim.write_text('@echo off', encoding='utf-8')
    monkeypatch.setattr(fresh.shutil, 'which', lambda name: str(shim) if name == 'codex' else 'C:/node/node.exe')
    assert fresh.codex_program() is None  # no script beside it
    script = tmp_path / 'node_modules' / '@openai' / 'codex' / 'bin' / 'codex.js'
    script.parent.mkdir(parents=True)
    script.write_text('', encoding='utf-8')
    assert fresh.codex_program() == ['C:/node/node.exe', str(script)]


def test_the_seam_keeps_tests_off_the_machines_chats(tmp_path):
    assert codex_chats.sessions_folder({}) == tmp_path / 'codex-sessions'


def test_a_late_failure_never_frees_a_newer_ring(world, rung):
    """Review A2: ring A, the chat looks, ring B, then A's failure: B still stands."""
    with _writing(world.folder) as conn:
        assert ring.claim(conn, CHAT, 1, NOW) is None
        msg_store.log(conn, STAMP, CHAT, 'collect', {'ids': [1], 'proof': 'walk'})
        assert ring.claim(conn, CHAT, 2, NOW) is None
        msg_store.log(conn, STAMP, CHAT, 'ring failed', {'id': 1, 'why': 'codex did not start'})
        assert 'it has not looked yet' in ring.claim(conn, CHAT, 3, NOW)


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

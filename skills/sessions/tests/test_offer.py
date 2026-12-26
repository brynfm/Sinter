"""`offer` and `register --offer` (one-button new session): who may offer, the prompt's limit, one winner per offer, an
ended offer's chat, and another project's offer. Nothing here starts a process or a chat."""
import json
import re
from datetime import timedelta

import pytest

import sessions
import sessions_offer
import sessions_opened_store as opened
import sessions_store as store
from helpers import (alive, coordinated, coordinator_file, crew, jsonl, me, NOW, project, put_file, SID_A, SID_B, SID_C,
                     START, title, write_transcript)
from sessions_base import board_page, Refusal
from sessions_files import _in_scope

WORDS = ('offer', '--name', 'radar', '--owns', 'The radar screen.', '--why', 'First radar task is due.')


@pytest.fixture
def team(tmp_path, monkeypatch):
    """terrain coordinates Acme; guns and ships are two fresh chats there."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_C, 'Coordinates.')
    monkeypatch.chdir(project(tmp_path))
    return tmp_path


def run(root, sid, pid, *words, now=NOW):
    """The command as `sessions.py` runs it, its write scope included, every process alive."""
    args = sessions.build_parser(words[0]).parse_args(words)
    env = me(root, sid, pid)
    return _in_scope(lambda: sessions_offer.run_offer(root, env, now, args, alive) if args.command == 'offer' else
                     sessions_offer.run_join(root, env, now, args.offer, alive))


def offered(root, capsys, *extra):
    """An offer made by the coordinator: (its uuid, what the command printed)."""
    assert run(root, SID_C, 102, *WORDS, *extra) == 0
    said = capsys.readouterr().out
    return re.search(r'--offer ([0-9a-f-]{36})', said).group(1), said


def row(root, sid):
    with sessions._reading(project(root)) as conn:
        own = next(each for each in store.read_sessions(conn) if each['sessionId'] == sid)
        parent = conn.execute('SELECT parent FROM sessions WHERE conversation_id = ?', (sid,)).fetchone()['parent']
        return own, parent, store.key_of(conn, SID_C)


def test_the_new_chat_gets_note_role_and_place_and_the_coordinator_a_line(team, capsys):
    # Fault: a chat started by the button shows with no role, at the top level, and nobody is told.
    uuid, said = offered(team, capsys, '--role', 'tests', '--card')
    assert 'title: radar: First radar task is due.' in said
    assert run(team, SID_A, 100, 'register', '--offer', uuid) == 0
    own, parent, coordinator = row(team, SID_A)
    assert (own['note'], own['role'], parent) == ('The radar screen.', 'tests', coordinator)
    assert 'Now name this chat "radar"' in capsys.readouterr().out
    assert [item['job'] for item in sessions.load_coordinator(project(team)).data['queue'][SID_C]['items']] == [
        'radar is here']


def test_one_offer_two_chats_the_second_is_refused_and_writes_nothing(team, capsys):
    # Fault: a card pressed twice gives two sessions one role.
    uuid, _ = offered(team, capsys)
    assert run(team, SID_A, 100, 'register', '--offer', uuid) == 0
    with pytest.raises(Refusal, match='already taken'):
        run(team, SID_B, 101, 'register', '--offer', uuid)
    assert SID_B not in sessions.load_session_files(project(team))


def test_a_name_taken_since_the_offer_stops_the_join_and_keeps_the_offer(team, capsys):
    # Fault: a chat renamed to the offered name before the press gives two running sessions one name.
    uuid, _ = offered(team, capsys)
    write_transcript(team, SID_B, jsonl(title(SID_B, 'radar')))
    with pytest.raises(Refusal, match='A running session is called radar already'):
        run(team, SID_A, 100, 'register', '--offer', uuid)
    assert run(team, SID_C, 102, 'offer') == 0 and 'o1  radar' in capsys.readouterr().out


def test_a_withdrawn_offers_chat_registers_with_no_role(team, capsys):
    # Fault: a card left in the chat still hands out a role the coordinator took back.
    uuid, _ = offered(team, capsys, '--role', 'tests')
    assert run(team, SID_C, 102, 'offer', '--withdraw', 'o1') == 0
    assert run(team, SID_A, 100, 'register', '--offer', uuid) == 0
    own, parent, _ = row(team, SID_A)
    assert own.get('role') in (None, '') and parent is None
    assert 'was withdrawn before you came' in capsys.readouterr().out


def test_only_the_coordinator_or_the_users_terminal_offers(team, capsys):
    # Fault: any chat makes offers in the coordinator's name.
    with pytest.raises(Refusal, match="offer is the coordinator's"):
        run(team, SID_A, 100, *WORDS)
    with sessions._reading(project(team)) as conn:
        assert store.get_setting(conn, sessions_offer.SETTING) is None


def listed(root, capsys, minutes):
    capsys.readouterr()
    assert run(root, SID_C, 102, 'offer', now=NOW + timedelta(minutes=minutes)) == 0
    return capsys.readouterr().out


def test_the_list_says_whether_vs_code_asked(team, capsys):
    # Fault: a window on an older extension shows no question, and the coordinator waits for a press that cannot come.
    uuid, said = offered(team, capsys)
    assert sessions_offer.ASK_AGAIN in said
    assert 'VS Code' not in listed(team, capsys, 0.5)
    assert sessions_offer.NOT_ASKED in listed(team, capsys, 2)
    file = board_page(project(team)).parent / sessions_offer.ASKED_FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    asked = NOW + timedelta(seconds=3)
    file.write_text(json.dumps({uuid: asked.isoformat().replace('+00:00', 'Z'), 'x': 'evil words'}), encoding='utf-8')
    said = listed(team, capsys, 2)
    assert f'VS Code asked {asked.astimezone():%H:%M}' in said
    assert sessions_offer.NOT_ASKED not in said and 'evil' not in said
    file.unlink()
    opened.brief_copy(project(team), uuid).unlink()  # no window asks about it: a reload would not help
    assert sessions_offer.NOT_ASKED not in listed(team, capsys, 2)


@pytest.mark.parametrize('damaged', [b'{', b'[]', b'\xff', b'{"UUID": 3}', b'{"UUID": "soon"}', b'{"UUID": "0001-01-01T00:00:00Z"}'])
def test_a_damaged_asked_file_counts_as_none(team, capsys, damaged):
    # Fault: a file any chat can write breaks the coordinator's list, or its words show there.
    uuid, _ = offered(team, capsys)
    file = board_page(project(team)).parent / sessions_offer.ASKED_FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(damaged.replace(b'UUID', uuid.encode()))
    assert sessions_offer.NOT_ASKED in listed(team, capsys, 2)


def test_a_card_offer_says_nothing_about_vs_code(team, capsys):
    # Fault: the coordinator sends the user to reload a window that was never going to ask.
    offered(team, capsys, '--card')
    assert 'VS Code' not in listed(team, capsys, 2)

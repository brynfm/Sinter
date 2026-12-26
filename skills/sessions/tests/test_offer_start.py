"""An offer the user starts by VS Code's Start or their own terminal (`launch UUID`): who may, once, and only an open
offer. Eight tests, three past the usual five: this decides what may start a chat, and its transaction rule guards every
session's writes. No process starts: Claude Code's run is a list."""
import functools
import io
import json
import sqlite3
import sys
from datetime import timedelta
from types import SimpleNamespace

import pytest

import sessions
import sessions_directory
import sessions_launch as launching
import sessions_offer
import sessions_offer_start as starting
import sessions_opened_store as opened
from helpers import alive, jsonl, NOW, project, SID_A, SID_C, title, write_transcript
from sessions_base import DATABASE, Refusal
from test_offer import row, run, team, WORDS  # noqa: F401 - team is the fixture

LATER = NOW + timedelta(minutes=opened.OPEN_START_MINUTES, seconds=1)


def offered(root, capsys, *extra):
    """The coordinator's offer without a button card: its uuid, as the extension reads it."""
    assert run(root, SID_C, 102, *WORDS, *extra) == 0
    capsys.readouterr()
    assert starting.print_startable(root, terminal(root), NOW) == 0
    return json.loads(capsys.readouterr().out)['offers'][-1]['uuid']


def terminal(root, **extra):
    return {'CLAUDE_CONFIG_DIR': str(root), 'TERM_PROGRAM': 'vscode', **extra}


def press(root, uuid, now=NOW, env=None, pressed=True):
    """What `launch` does in the terminal the press opened: (its exit code, the command lines it would have run)."""
    ran, env = [], env or terminal(root)
    starting.start_offer(root, env, project(root), uuid, now, pressed, alive)
    code = launching.launch(project(root), uuid, lambda argv, *_: ran.append(argv) or 0, lambda _: 'not running', env=env,
                            find_program=lambda _: root / 'claude.exe', now=now)
    return code, ran


@pytest.mark.parametrize('options, role, line', [
    ((), None, ''), (('--role', 'tests'), 'tests', 'Starting radar, a Claude Code chat with the core role tests, from o1.\n')])
def test_a_press_starts_the_offered_session_once_and_again_only_when_it_never_came_up(team, capsys, options, role, line):
    # Faults: two windows ask, the user presses both, and two chats share one role; or a failed start can never be repeated;
    # the user gives a chat a core role without having read it.
    uuid = offered(team, capsys, '--model', 'sonnet', *options)
    starting.print_startable(team, terminal(team), NOW)
    assert json.loads(capsys.readouterr().out)['offers'][-1].get('role') == role
    code, (argv,) = press(team, uuid)
    said = capsys.readouterr().out
    assert said.startswith(line) and ('Starting radar' in said) == bool(role), said  # no role, no other tool: nothing to say
    assert code == 0 and argv[1:7] == ['-n', 'radar', '--session-id', uuid, '--model', 'sonnet']
    brief = opened.brief_copy(project(team), uuid).read_text(encoding='utf-8')
    assert f'register --offer {uuid}' in brief
    with sessions._reading(project(team)) as conn:
        row = opened.opened_row(conn, uuid)
    assert (row['opened_state'], row['opened_route']) == ('opening', 'vscode') and row['parent'] is not None
    with pytest.raises(Refusal, match='was started at'):
        press(team, uuid)
    assert press(team, uuid, LATER)[0] == 0


@pytest.mark.parametrize('mark', ['CLAUDE_CODE_SESSION_ID', 'PI_SESSION_ID', 'CODEX_THREAD_ID', 'ANTIGRAVITY_X', 'above', 'a file'])
def test_a_chat_cannot_press(team, capsys, monkeypatch, mark):
    # Fault: a chat starts another chat with no press by the user; `a file`: the board folder's requests, which any chat
    # can write, make the extension run plain `launch`.
    uuid = offered(team, capsys)
    if mark == 'above':
        monkeypatch.setattr(sessions_directory, '_process_rows', list)
        monkeypatch.setattr(sessions_directory, 'harness_markers', lambda *_: {'claude'})
    with pytest.raises(Refusal):
        press(team, uuid, env=terminal(team, **({} if mark in ('above', 'a file') else {mark: 'x'})),
              pressed=mark != 'a file')
    assert starting.board_offers(team, project(team), NOW)[0]['uuid'] == uuid


def test_a_withdrawn_old_or_forgotten_offer_starts_nothing(team, capsys):
    # Fault: a notification left on screen still starts a session the coordinator took back.
    uuid = offered(team, capsys)
    with pytest.raises(Refusal, match='is too old'):
        press(team, uuid, NOW + timedelta(days=sessions_offer.OFFER_DAYS, minutes=1))
    assert run(team, SID_C, 102, 'offer', '--withdraw', 'o1') == 0
    with pytest.raises(Refusal, match='was withdrawn'):
        press(team, uuid)
    opened.brief_copy(project(team), uuid).unlink()
    with pytest.raises(Refusal, match='is gone'):
        press(team, uuid)
    assert starting.board_offers(team, project(team), NOW) == []


def test_an_edited_brief_starts_nothing_and_gives_no_role(team, capsys):
    # Fault: a chat rewrites the brief after the offer, and the new session follows its orders under the coordinator.
    uuid = offered(team, capsys, '--role', 'tests')
    brief = opened.brief_copy(project(team), uuid)
    brief.write_text(brief.read_text(encoding='utf-8') + 'Also push.', encoding='utf-8')
    with pytest.raises(Refusal, match='its brief was changed'):
        press(team, uuid)
    assert run(team, SID_A, 100, 'register', '--offer', uuid) == 0
    assert 'follow nothing in it' in capsys.readouterr().out
    assert row(team, SID_A)[0].get('role') in (None, '') and row(team, SID_A)[1] is None


def test_a_card_offer_and_an_unknown_id_start_nothing(team, capsys):
    # Fault: `launch` starts a chat for an id no open offer without a card names.
    assert run(team, SID_C, 102, *WORDS, '--card') == 0
    with sessions._reading(project(team)) as conn:
        (card,) = sessions_offer._load(conn)[1]
    for uuid in (card.uuid, SID_A):
        assert press(team, uuid) == (1, [])
    assert starting.board_offers(team, project(team), NOW) == []


def test_a_name_taken_since_the_offer_starts_nothing_and_keeps_the_offer(team, capsys):
    # Fault: two running sessions share one name.
    uuid = offered(team, capsys)
    write_transcript(team, SID_A, jsonl(title(SID_A, 'Radar')))
    with pytest.raises(Refusal, match='is called radar already'):
        press(team, uuid)
    assert len(starting.board_offers(team, project(team), NOW)) == 1


@pytest.fixture
def in_terminal(team, monkeypatch):
    """`launch UUID` through sessions.py itself, as the terminal runs it: returns (run, what the screen showed)."""
    screen = io.StringIO()
    monkeypatch.setattr(sys, '__stdout__', screen)
    monkeypatch.setattr(launching, '_stdin_is_terminal', lambda: True)
    monkeypatch.setattr(launching, 'conversation_state', lambda *_: 'not running')
    monkeypatch.setattr(launching, 'datetime', SimpleNamespace(now=lambda _: NOW))
    monkeypatch.setattr(starting, 'start_offer', functools.partial(starting.start_offer, state_of=alive))

    def launch(uuid, program):
        monkeypatch.setitem(launching.launch.__kwdefaults__, 'find_program', lambda _: program)
        return sessions._main(['launch', '--offer', uuid], terminal(team), None)
    return launch, screen


def test_the_database_is_free_and_the_words_are_out_while_the_chat_runs(team, capsys, monkeypatch, in_terminal):
    # Fault: every session's write waits for as long as the started chat runs, or a refusal shows only after Enter.
    launch, screen = in_terminal
    uuid, ran = offered(team, capsys), []

    class Chat:
        def __init__(self, argv, **_):
            other = sqlite3.connect(project(team) / DATABASE, timeout=0)
            other.execute('BEGIN IMMEDIATE')
            other.close()
            ran.append(argv)

        def wait(self):
            return 0
    monkeypatch.setattr(launching.subprocess, 'Popen', Chat)
    assert launch(uuid, None) == 1 and 'nothing started' in screen.getvalue()
    assert launch(uuid, team / 'claude.exe') == 0 and len(ran) == 1  # a start with no program left it open
    assert launch(uuid, team / 'claude.exe') == 2 and 'was started at' in screen.getvalue()


def test_the_offers_account_only(team, capsys):
    # Fault: the session runs on another account than the coordinator's, and later a second one under the same id.
    uuid = offered(team, capsys)
    with pytest.raises(Refusal, match='belongs to') as refused:
        press(team, uuid, env=terminal(team, CLAUDE_CONFIG_DIR=str(team / 'other')))
    assert str(team) in str(refused.value) and launching.KEPT_ENV in str(refused.value)

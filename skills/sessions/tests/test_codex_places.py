"""j774 (spec docs/2026-12-19-j774-codex-task-places-spec.md): a Codex chat holding an open coordinator task holds one
place: counted by `_working`, named in grant's refusal, freed by `grant <chat> --count 0`, warned at a task send on a
full day, listed in board --json `codexPlaces`. Temp project and its store only; no process, Codex or git of the
machine's."""
import hashlib
from datetime import datetime, timedelta, timezone

import pytest

import board_contract as contract
import role_identity
import sessions
import sessions_base
import sessions_codex_places as codex_places
import sessions_directory
import sessions_msg_send as msg
import sessions_msg_store as msg_store
import sessions_msg_task as msg_task
from helpers import NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, me, project
from sessions_base import _stamp, Refusal
from sessions_day import _place_name, _working
from sessions_files import _writing
from test_board_json import board_json
from test_msg_ring import CHAT, rung  # noqa: F401 -- the fixture
from test_msg_send import world, X  # noqa: F401 -- the fixture

CODEX, OTHER = 'codex-0000000a', 'codex-0000000b'
SENDER = '3'  # the coordinator's member id as a task's mark writes it (any id: the mark must match the sender)
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 1, 'total': None}


def clock(moment):
    return moment.astimezone().strftime('%H:%M')


def coordinated_crew(root, **fields):
    """guns (100), ships (101), terrain (102) running in Acme; terrain is the coordinator."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, **fields)


def chat(root, member, label, state='member'):
    with _writing(project(root)) as conn:
        msg_store.insert_pending(conn, msg_store.ChatMember(
            member, 'codex', label, hashlib.sha256(member.encode()).hexdigest(), 'pending', 'c' * 64, _stamp(NOW),
            _stamp(NOW), None, None, None, None))
        msg_store.set_state(conn, member, 'member', _stamp(NOW), SENDER)
        if state != 'member':
            msg_store.set_state(conn, member, state, _stamp(NOW), SENDER)


def put(root, from_member, to_member, at, reply_to=None, kind='question', harness='claude'):
    with _writing(project(root)) as conn:
        return msg_store.insert_message(conn, msg_store.Message(
            0, from_member, harness, to_member, None, kind, reply_to, 'Do it.', f'{at:%H%M%S}'.rjust(64, '0'),
            _stamp(at), None, None, None))


def task(root, to_member, at, marked_by=SENDER):
    number = put(root, SENDER, to_member, at)
    with _writing(project(root)) as conn:
        msg_task.mark(conn, _stamp(at), marked_by, number)
    return number


@pytest.fixture
def acme(tmp_path):
    coordinated_crew(tmp_path)
    return tmp_path


def holders(root, now=NOW):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, alive, caller=caller)
    coordinator = sessions.load_coordinator(caller.root)
    return [_place_name(coordinator, row, directory, now) for row in _working(coordinator, directory, caller.own, now)]


def test_an_open_task_holds_one_place_named_by_its_oldest(acme):
    chat(acme, CODEX, 'Reviewer')
    first = task(acme, CODEX, NOW - timedelta(minutes=30))
    task(acme, CODEX, NOW - timedelta(minutes=5))
    assert holders(acme) == [f'Reviewer ({CODEX}): task m{first} since {clock(NOW - timedelta(minutes=30))} +1 more']


def test_replied_left_released_old_or_marked_by_another_holds_none(acme):
    chat(acme, CODEX, 'Reviewer')
    chat(acme, OTHER, 'Auditor', state='left')
    replied = task(acme, CODEX, NOW - timedelta(minutes=20))
    put(acme, CODEX, SENDER, NOW - timedelta(minutes=10), reply_to=replied, kind='reply', harness='codex')
    task(acme, OTHER, NOW - timedelta(minutes=20))  # its chat left
    released = task(acme, CODEX, NOW - timedelta(minutes=15))
    with _writing(project(acme)) as conn:
        msg_store.log(conn, _stamp(NOW - timedelta(minutes=1)), SENDER, msg_task.RELEASED, {'id': released})
    task(acme, CODEX, NOW - timedelta(hours=msg_task.TASK_HOLD_HOURS, minutes=1))  # past the hold
    task(acme, CODEX, NOW - timedelta(minutes=3), marked_by='9')  # a `task` line from another than its sender
    assert holders(acme) == []


def test_grant_refusal_names_the_codex_holder_and_its_release_frees_it(acme, capsys):
    chat(acme, CODEX, 'Reviewer')
    number = task(acme, CODEX, NOW - timedelta(minutes=30))
    env = me(acme, sid=SID_C, pid=102)
    assert sessions.run_day(acme, env, NOW, 'open', state_of=alive, unlimited=True, at_once=1) == 0
    with pytest.raises(Refusal) as refused:
        sessions.run_grant(acme, env, NOW, 'guns', 1, 'j1', state_of=alive)
    text = str(refused.value)
    assert f'1 sessions hold places (Reviewer ({CODEX}): task m{number} since' in text
    assert codex_places.HINT.format(commands=codex_places.RELEASE.format(chat_id=CODEX)) in text
    with pytest.raises(Refusal, match='is a Codex chat'):
        sessions.run_grant(acme, env, NOW, CODEX, 1, 'j1', state_of=alive)
    capsys.readouterr()
    assert sessions.run_grant(acme, env, NOW, CODEX, 0, None, state_of=alive) == 0
    assert capsys.readouterr().out == codex_places.RELEASED.format(tasks=f'm{number}', chat=CODEX) + '\n'
    assert holders(acme) == []
    assert sessions.run_grant(acme, env, NOW, 'guns', 1, 'j1', state_of=alive) == 0


def test_a_worktree_reads_the_tasks_the_main_tree_stores(acme, monkeypatch):
    chat(acme, CODEX, 'Reviewer')
    task(acme, CODEX, NOW - timedelta(minutes=30))
    worktree = acme / 'worktree'
    worktree.mkdir()
    (worktree / '.git').write_text('gitdir: elsewhere\n', encoding='utf-8')  # a worktree's .git is a file
    main_db = project(acme) / role_identity.PROJECT_DB
    monkeypatch.setattr(role_identity, 'project_db', lambda cwd, timeout_s=5.0: main_db)
    assert list(sessions_directory._codex_tasks(worktree, NOW)) == [CODEX]


def test_board_json_lists_codex_places_as_the_mod_types_them(acme):
    assert board_json(acme, sid=SID_C, pid=102)['codexPlaces'] == []
    chat(acme, CODEX, 'Reviewer')
    number = task(acme, CODEX, NOW - timedelta(minutes=30))
    task(acme, CODEX, NOW - timedelta(minutes=5))
    places = board_json(acme, sid=SID_C, pid=102)['codexPlaces']
    assert places == [{'chat': CODEX, 'label': 'Reviewer', 'task': f'm{number}',
                       'since': _stamp(NOW - timedelta(minutes=30)), 'more': 1}]
    assert contract.problems(places, ('array', ('ref', 'CodexPlace')), contract.board_types()) == []


def test_a_task_send_on_a_full_day_is_sent_with_one_warning_line(world, rung, tmp_path, monkeypatch, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    send_now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
    coordinator_file(tmp_path, SID_A, 100, START + 100, day={**DAY, 'id': '2026-12-14T09:00:00Z'})
    monkeypatch.setattr(sessions_base, 'process_state', alive)
    env = {**me(tmp_path, sid=SID_A, pid=100), 'FAKE_ROW': str(world.a)}

    def send(to):
        return msg.run_send(tmp_path, env, send_now, to, msg_task.TASK, None, 'Rename the file.', None)
    assert send(X) == 0  # the day's one place: X takes it, no warning
    assert 'Places full' not in capsys.readouterr().out
    assert send(CHAT) == 0
    out = capsys.readouterr().out
    assert 'Stored m2 for ' in out
    [line] = [line for line in out.splitlines() if line.startswith('Places full')]
    assert line.startswith('Places full: 2 of 1 held (Reviewer (codex-0000000a): task m1 since ')
    assert f'Builder chat ({CHAT}): task m2' in line

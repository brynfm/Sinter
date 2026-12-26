"""What a role takes along when its work leaves a Codex chat: a break here loses what the coordinator asked for, or
leaves the next holder a push nobody gave it."""
import dataclasses
import re
from datetime import timedelta

import pytest

import role_fence
import role_identity as identity
import sessions_msg_store as msg_store
import sessions_msg_task as msg_task
import sessions_role_store as roles
import sessions_role_tasks as role_tasks
import sessions_role_work as work
import sessions_store as store
from helpers import NOW, SID_A
from sessions_base import _stamp
from sessions_external import PRIVATE_NAMES
from sessions_files import _reading, _writing
from sessions_role_outside import HELD_BACK
from test_role_adopt import CHAT, codex_chat
from test_role_codex import AGAIN, AS_CODEX, CLAIM, GIVE, given_to_codex, turn, user  # noqa: F401
from test_role_commands import CLAUDE_WALK
from test_role_moves import confirm, folder, git, member, ROLE  # noqa: F401
from test_role_work import job, open_of

SENT, CLOSED, BEFORE = (_stamp(NOW - timedelta(days=days)) for days in (2, 1, 3))
NAME, OUTSIDE = 'Robin Fell', 'ag-1a2b3c4d'
TASKS = {  # what the coordinator wrote -> what becomes of it
    'one job that goes': ('Level j{goes} first.\nMind the moss.', role_tasks.INTO_HISTORY),
    'only a job closed since': ('Finish j{closed}.', role_tasks.NOTHING),
    'a job closed before': ('Look at j{closed_before} again.', role_tasks.NEW_JOB),
    'two jobs that go': ('Do j{goes}, then j{goes_too}.', role_tasks.NEW_JOB),
    'a job that goes and a closed one': ('Do j{goes} as j{closed}.', role_tasks.NEW_JOB),
    'a job of another chat': ('Help with j{elsewhere}.', role_tasks.NEW_JOB),
    'no job': (f'Plant the hedge.\nTen metres of it, as {NAME} said.', role_tasks.NEW_JOB),
    'no job, not read yet': ('Count the stones.', role_tasks.NEW_JOB),
    'its text deleted': (None, role_tasks.NEW_JOB)}
NOT_ITS = ('no mark', 'answered', 'released')  # never a job


def task(conn, body, collected=SENT, is_marked=True):
    number = msg_store.insert_message(conn, msg_store.Message(
        0, '3', 'claude', CHAT, None, 'question', None, body, 'd' * 64, SENT, collected, collected and CHAT,
        None if body else SENT))
    if is_marked:
        msg_task.mark(conn, SENT, '3', number)
    return number


def told(text):
    return [line.strip() for line in text.splitlines() if line.strip().startswith('Task m')]


@pytest.mark.parametrize('way', ['released', 'revoked', 'unlinked', 'to another Codex chat'])
def test_each_unfinished_task_of_a_codex_chat_becomes_the_roles_once(user, tmp_path, monkeypatch, capsys, way):  # noqa: F811
    with _writing(user) as conn:
        jobs = {'goes': job(conn, 1, 'Slope', current=1), 'goes_too': job(conn, 1, 'River'),
                'elsewhere': job(conn, 2, 'Roads')}
    member = given_to_codex(tmp_path, monkeypatch, capsys)
    assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0
    with _writing(user) as conn:
        row = store.key_of(conn, CHAT)
        jobs |= {name: job(conn, row, name, closed_at=at, closed_how='done')
                 for name, at in (('closed', CLOSED), ('closed_before', BEFORE))}
        sent = {what: (task(conn, body and body.format(**jobs), None if 'not read' in what else SENT))
                for what, (body, _) in TASKS.items()}
        other = {what: task(conn, f'{what}: dig.', is_marked=what != 'no mark') for what in NOT_ITS}
        msg_store.insert_message(conn, msg_store.Message(0, CHAT, 'codex', '3', None, 'reply', other['answered'],
                                                         'Dug.', 'e' * 64, CLOSED, None, None, None))
        msg_store.log(conn, CLOSED, '3', msg_task.RELEASED, {'id': other['released']})
        if way == 'revoked':
            msg_store.set_state(conn, CHAT, 'revoked', CLOSED, '3')
        if way == 'unlinked':  # its work waits on the shelf, as an older copy left it
            work.move_work(conn, work.planned_move(conn, ROLE, row, work.shelf_row(conn, ROLE)), CLOSED)
            conn.execute('UPDATE role_members SET session_row = NULL WHERE member_id = ?', (member,))
        if way == 'to another Codex chat':
            codex_chat(conn, AGAIN)
    to = '1'
    if way == 'to another Codex chat':
        (user / PRIVATE_NAMES).write_text(f'{NAME}\nmoss\n', encoding='utf-8')
        assert turn(tmp_path, monkeypatch, 'user', 'join', ROLE, *AS_CODEX, AGAIN) == 0
        to = AGAIN
    capsys.readouterr()

    def move(*more):
        assert (turn(tmp_path, monkeypatch, 'codex', *GIVE, *more) if way == 'released' else
                turn(tmp_path, monkeypatch, 'user', *CLAIM, '--takeover', '--to', to, *more)) == 0
        return capsys.readouterr().out
    listed, said = move('--dry-run'), move()
    with _reading(user) as conn:
        target = work.shelf_row(conn, ROLE) if way == 'released' else store.key_of(conn, to) if to == AGAIN else 1
        made = open_of(conn, target) - set(jobs.values())
        found = {conn.execute('SELECT text FROM jobs WHERE id = ?', (number,)).fetchone()[0]: number for number in made}
        of_task = {}
        for what, (body, outcome) in TASKS.items():
            head = f'Task m{sent[what]} from the coordinator'
            whole = body and body.format(**jobs)
            if outcome == role_tasks.NEW_JOB:
                [of_task[what]] = [number for text, number in found.items() if text.startswith(head)]
                stored = conn.execute('SELECT * FROM jobs WHERE id = ?', (of_task[what],)).fetchone()
                assert (stored['origin'], stored['current'], stored['origin_name']) == ('queued', 0, 'acme-c')
                assert stored['title'] == (whole.split('\n')[0] if whole else f'{head}, its text already deleted')
                assert whole is None or stored['text'].endswith(f':\n{whole}')
        assert len(made) == len(of_task)
        written = [line['note'] for line in store.history(conn, jobs['goes']) if line['note'].startswith('Task m')]
        assert len(written) == 1 and written[0].endswith(':\n' + TASKS['one job that goes'][0].format(**jobs))
        assert not any('dig.' in line for line in found)
        unread = {message.id for message in msg_store.uncollected(conn, [CHAT], [], 9)}
        assert unread.isdisjoint(sent.values())  # its inbox never shows one again
        held = conn.execute('SELECT current FROM jobs WHERE id = ?', (jobs['goes'],)).fetchone()[0]
    kinds = {f"Task m{sent[what]}, unfinished": outcome for what, (_, outcome) in TASKS.items()}
    assert [line.split(':')[0] for line in told(said)] == list(kinds) == [line.split(':')[0] for line in told(listed)]
    assert {number for line in told(said) for number in re.findall(r'becomes j(\d+)', line)} == set(map(str, made))
    assert [re.sub(r'becomes .*', 'becomes', line) for line in told(listed)] == [
        re.sub(r'becomes .*', 'becomes', line) for line in told(said)]
    assert ('Plant the hedge.' in listed) == (way != 'released')  # no title to a Codex chat
    assert 'Plant the hedge.' not in said
    if to == AGAIN:
        [hidden] = [line for line in said.splitlines() if 'not shown there' in line]
        assert hidden in listed and f"j{jobs['goes']}" in hidden and f"the job of m{sent['no job']}" in hidden
        assert f"m{sent['two jobs that go']}" not in hidden and not held  # what it cannot read is not its current job
    with _writing(user) as conn:
        assert role_tasks.tasks_to_role(conn, CHAT, ROLE, target, open_of(conn, target), _stamp(NOW)) == []
        assert open_of(conn, target) - set(jobs.values()) == made
    if way == 'released':  # back to a Codex chat, a name in one task's text private since
        (user / PRIVATE_NAMES).write_text(f'{NAME}\nacme-c\nReviewer\n', encoding='utf-8')  # both chats' names hide no job
        assert turn(tmp_path, monkeypatch, 'codex', *CLAIM, '--dry-run') == 0
        again = capsys.readouterr().out
        assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0
        again += capsys.readouterr().out
        assert f"j{of_task['no job']} {HELD_BACK}" in again and 'hedge' not in again and 'Robin' not in again
        assert f"j{jobs['goes']} Slope" in again and f"j{of_task['no job, not read yet']} Count the stones." in again


@pytest.mark.parametrize('holder', ['Claude', 'Codex', 'Codex, unlinked', 'none with work'])
def test_push_grants_to_a_role_end_when_its_work_leaves_the_chat(user, tmp_path, monkeypatch, capsys, holder):  # noqa: F811
    grant = role_fence.Grant('g1', 'role', ROLE, 'a' * 40, role_fence.GRANT_REF, '2026-12-01T10:00:00+00:00',
                             '2999-01-01T00:00:00+00:00', None)

    def give():
        with _writing(user) as conn:
            store.set_setting(conn, role_fence.PUSH_GRANTS_KEY, [dataclasses.asdict(each) for each in (
                grant, dataclasses.replace(grant, id='g2', to='coordinator'),
                dataclasses.replace(grant, id='g3', to_kind='session', to='1'),
                dataclasses.replace(grant, id='g4', to='river'))])

    def live():
        with _reading(user) as conn:
            return [each.id for each in role_fence.push_grants(conn) if role_fence.grant_live(each)]
    line = 'Push grants to this role that end with the move: g1'
    to_a = (*CLAIM, '--takeover', '--to', '1')
    with _writing(user) as conn:
        job(conn, 1, 'Slope', current=1)
    if holder.startswith('Codex'):
        chat = given_to_codex(tmp_path, monkeypatch, capsys)
        assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0
        move = ('codex', *GIVE)
        if holder != 'Codex':  # its work waits on the shelf, as an older copy left it
            move = ('user', *to_a)
            with _writing(user) as conn:
                work.move_work(conn, work.planned_move(conn, ROLE, store.key_of(conn, CHAT), work.shelf_row(conn, ROLE)),
                               SENT)
                conn.execute('UPDATE role_members SET session_row = NULL WHERE member_id = ?', (chat,))
        give()
        capsys.readouterr()
        assert turn(tmp_path, monkeypatch, *move, '--dry-run') == 0
        listed = capsys.readouterr().out
        assert live() == ['g1', 'g2', 'g3', 'g4'] and turn(tmp_path, monkeypatch, *move) == 0
    elif holder == 'none with work':  # the role's work never moved: the seat goes alone, by both verbs
        with _writing(user) as conn:
            member(conn, ROLE, OUTSIDE, 'antigravity')
            roles.move_seat(conn, ROLE, roles.binding(conn, ROLE).revision, holder=OUTSIDE, reserved_for=None,
                            fence_hash=None, claim_tip=None, since=SENT)
        give()
        assert turn(tmp_path, monkeypatch, 'user', *to_a, '--dry-run') == 0  # named before the move, still live after the list
        assert line in capsys.readouterr().out and live() == ['g1', 'g2', 'g3', 'g4']
        assert turn(tmp_path, monkeypatch, 'user', *to_a) == 0
        listed = capsys.readouterr().out
        assert live() == ['g2', 'g3', 'g4']
        give()
        assert turn(tmp_path, monkeypatch, 'user', *to_a) == 0 and live() == ['g1', 'g2', 'g3', 'g4']  # it left nobody
        capsys.readouterr()
        assert turn(tmp_path, monkeypatch, SID_A, 'release', ROLE, '--to', OUTSIDE, '--dry-run') == 0
        assert line in capsys.readouterr().out
        assert turn(tmp_path, monkeypatch, SID_A, 'release', ROLE, '--to', OUTSIDE) == 0
        with _reading(user) as conn:
            assert work.shelf_row(conn, ROLE) is None
    else:
        give()
        monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
        listed, code = confirm(tmp_path, capsys, '--to', 'acme-a')
        assert code == 0
    assert line in listed.replace('  ', '').splitlines() and line in capsys.readouterr().out.splitlines()
    assert live() == ['g2', 'g3', 'g4']
    give()  # while the role waits: for whoever claims it
    assert turn(tmp_path, monkeypatch, SID_A, *CLAIM) == 0 and live() == ['g1', 'g2', 'g3', 'g4']
    assert turn(tmp_path, monkeypatch, 'user', *CLAIM, '--takeover', '--to', '2') == 0 and live() == ['g2', 'g3', 'g4']

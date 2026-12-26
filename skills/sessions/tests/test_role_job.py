"""`role work`, a Codex chat on the jobs of the role it holds: a break here changes another chat's work, shows a private
job, or closes one where nobody hears of it."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

import role_note_text as note_text
import sessions_files
import sessions_msg_members as members
import sessions_notes_store as notes_store
import sessions_owner
import sessions_msg_store as msg_store
import sessions_role as role_verbs
import sessions_role_codex as codex
import sessions_role_job as role_job
import sessions_role_private as private
import sessions_role_reopen as role_reopen
import sessions_role_store as roles
import sessions_role_tasks as role_tasks
import sessions_role_work as work
import sessions_setup_agents as setup_agents
import sessions_store as store
import sessions_tagged as tagged
import sessions_work
from helpers import cli, alive, coordinated, coordinator_file, me, NOW, project, SID_A, SID_B, SID_C, SID_D, START, write_record
from sessions_base import LINE_MAX, _parse_stamp, Refusal
from sessions_external import PRIVATE_NAMES
from sessions_files import _reading, _writing
from sessions_msg import UNWRITABLE
from sessions_outside_rows import OUTSIDE
from sessions_owner import CLOSED_FOR
from sessions_role_outside import HELD_BACK
from test_role_adopt import CHAT, codex_chat, STAMP
from test_role_codex import AGAIN, CLAIM, CODEX_ENV, given_to_codex, GIVE, turn, UNDER_CLAUDE, user  # noqa: F401
from test_role_moves import folder, git, member, older_copy, ROLE, seat, work_of  # noqa: F401
from test_role_tasks import task
from test_role_work import current_of, EARLIER, job, note, open_of, stuck, wait

NAME = 'Robin Fell'
FROM = role_job.FROM_CHAT.format(chat=CHAT)
LOOK_ALIKE = f'{role_tasks.DONE_THERE}: notes read n1'


@pytest.fixture
def held(user, tmp_path, monkeypatch, capsys):  # noqa: F811
    """terrain with the Codex chat: `slope` current, `fell` (private) and `river` set aside, `moss` (private) folded under
    `slope`."""
    (user / PRIVATE_NAMES).write_text(f'{NAME}\n', encoding='utf-8')
    with _writing(user) as conn:
        ids = {'slope': job(conn, 1, 'Slope', current=1, origin_from=3),
               'fell': job(conn, 1, f'For {NAME}', set_aside='2025-01-02T10:00:00Z'),
               'river': job(conn, 1, 'River', set_aside='2025-01-01T10:00:00Z'), 'moss': job(conn, 1, f'Moss of {NAME}'),
               'designed': job(conn, 1, 'Bridge', stage='plan'), 'outside': job(conn, 1, 'Gravel', 'external'),
               'theirs': job(conn, 2, 'Roads')}
        ids |= {'seed': note(conn, 1, 'Seed changed', on=ids['slope']), 'weather': note(conn, 1, 'Weather'),
                'aside': note(conn, 1, f'Told by {NAME}')}
        roles.set_left(conn, ROLE, '3', STAMP)  # who sent `slope`: a chat outside the role
        notes_store.add_link(conn, ids['moss'], ids['slope'], 'folds', STAMP, 1)
        for said in ('Ask Robin', 'Fell about it'):
            store.add_history(conn, ids['river'], 'build', EARLIER, 'command', said)
    given_to_codex(tmp_path, monkeypatch, capsys)
    assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0
    capsys.readouterr()

    def role_work(*argv, who='codex', **how):
        code = turn(tmp_path, monkeypatch, who, 'work', *argv, **how)
        return code, capsys.readouterr().out
    return ids, role_work


def test_a_codex_chat_reads_and_closes_its_roles_jobs_and_the_note_says_so(user, held, tmp_path, monkeypatch, capsys):  # noqa: F811
    ids, role_work = held
    slope, river, moss = f"j{ids['slope']}", f"j{ids['river']}", f"j{ids['moss']}"
    with _writing(user) as conn:
        row = store.key_of(conn, CHAT)
        wait(conn, 3, row, CHAT, 'the slope')
        wait(conn, 2, row, CHAT, f'the banks of {river}')
        wait(conn, row, 2, SID_B, 'the roads')
    code, listed = role_work()
    assert '  waits on someone for: the roads; then: go on' in listed.splitlines()
    with _writing(user) as conn:
        conn.execute('UPDATE waits SET job = ? WHERE session = ?', (f'word of {NAME}', row))
    assert NAME not in (said := role_work()[1]) and 'waits on' not in said and HELD_BACK in said
    with _writing(user) as conn:
        conn.execute('DELETE FROM waits WHERE session = ?', (row,))
    assert code == 0 and f'{slope} Slope (current, build)' in listed and f'{moss} {HELD_BACK}' in listed
    assert 'Gravel' not in listed and 'Roads' not in listed and f"n{ids['weather']} Weather" in listed
    with _reading(user) as conn:  # on no job and shown whole: read; the one held back is not
        assert [found['id'] for found in notes_store.unread_notes(conn, (row,))] == [ids['seed'], ids['aside']]
    code, shown = role_work(slope)
    assert code == 0 and 'Slope, whole.' in shown and 'Seed changed' in shown and f'still open: {moss}' in shown
    code, split = role_work(river)
    assert code == 0 and 'Ask Robin' not in split and 'Fell about' not in split and HELD_BACK in split
    with _reading(user) as conn:
        assert [found['id'] for found in notes_store.unread_notes(conn, (row,))] == [ids['aside']]
    assert role_work(river, '--stage', 'review', '--note', 'Banks\nare in.')[0] == 0
    assert role_work(river, '--current')[0] == 0
    with _reading(user) as conn:
        assert current_of(conn, row) == ids['river']
        written = next(line for line in store.history(conn, ids['river']) if line['note'].startswith(FROM))
        assert (written['note'], written['stage']) == (f'{FROM}Banks are in.', 'review')
        assert _parse_stamp(written['at']) is not None and not tagged.is_admin(written['note'])  # work, by its clock
    assert role_work(slope, '--current')[0] == 0
    with _writing(user) as conn:  # the newest set aside is one the chat may not read
        conn.execute("UPDATE jobs SET set_aside = '2027-01-01T00:00:00Z' WHERE id = ?", (ids['fell'],))
        before = [tuple(line) for line in store.history(conn, ids['fell'])]
    code, closed = role_work(slope, '--done', '--note', 'Level now.')
    assert code == 0 and f'Closed {slope}: Slope' in closed and f'Current: {river}.' in closed and f'{moss} back' in closed
    with _reading(user) as conn:
        found = store.job(conn, ids['slope'])
        assert (found['closed_how'], found['stage']) == ('done', 'done') and current_of(conn, row) == ids['river']
        assert before == [tuple(line) for line in store.history(conn, ids['fell'])]
        assert ids['moss'] in open_of(conn, row) and notes_store.folds(conn) == {}
        # one that names another open job of the chat's stays
        assert [found[0] for found in conn.execute('SELECT session FROM waits')] == [2]
        [notice] = [store.job(conn, number) for number in open_of(conn, 3)]
        [told] = notes_store.unread_notes(conn, (3,))
        assert told['text'] == f'{FROM}Level now.' and ids['slope'] not in open_of(conn, row)
        assert {told['origin_name'], notice['origin_name']} == {'Reviewer (codex)'}
        assert notice['text'].startswith(f'Reviewer (codex) closed {slope}, which ended your wait')
    with _writing(user) as conn:
        late = note(conn, row, 'Late word', on=ids['slope'])
    code, listed_late = role_work()  # its job is closed: shown whole here or nowhere
    assert code == 0 and f'n{late} on {slope} Late word' in listed_late and 'Late word' not in role_work()[1]
    done = f"{role_tasks.DONE_THERE}: closed {slope}; notes read n{ids['seed']}, n{ids['weather']}, n{late}; stages set {river} review"
    assert turn(tmp_path, monkeypatch, 'user', *CLAIM, '--takeover', '--to', '1', '--dry-run') == 0
    assert done in capsys.readouterr().out
    for verb in (GIVE, CLAIM, (*GIVE, '--text', '\n'.join([LOOK_ALIKE, *['Go on.'] * 70]))):  # taken back once: the same turn
        assert turn(tmp_path, monkeypatch, 'codex', *verb) == 0
    capsys.readouterr()
    assert turn(tmp_path, monkeypatch, SID_A, *CLAIM) == 0
    claimed = capsys.readouterr().out
    assert done in claimed and turn(tmp_path, monkeypatch, SID_A, 'show', ROLE) == 0
    with _reading(user) as conn:
        at_start = '\n'.join(note_text.session_role_lines(conn, SID_A))
    for said in (claimed, capsys.readouterr().out, at_start):
        lines = [line.strip() for line in said.splitlines()]  # the program's own line first, the look-alike under it
        frame = lines.index(note_text.NOTE_FRAME.format(member='Reviewer (codex)'))
        assert lines[frame + 1] == done and LOOK_ALIKE in lines[frame + 2:]
        assert note_text.NOTE_CUT.format(role=ROLE) in lines
    assert NAME not in listed + shown + split + closed
    assert turn(tmp_path, monkeypatch, SID_A, 'release', ROLE, '--to', 'Reviewer') == 0
    assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0 and role_work(river, '--stage', 'build')[0] == 0
    with _reading(user) as conn:  # each move of the role wrote one: none may push the job's own out
        moves = sum(map(private.is_move_line, store.history(conn, ids['river'])))
    monkeypatch.setattr(role_job, 'HISTORY_SHOWN', moves)
    code, after = role_work(river)
    assert code == 0 and f'{FROM}Banks are in.' in after and role_job.MOVES_LEFT_OUT.format(count=f'{moves} moves') in after
    assert turn(tmp_path, monkeypatch, 'user', *CLAIM, '--takeover', '--to', '1', '--dry-run') == 0
    assert f'{role_tasks.DONE_THERE}: stages set {river} build\n' in capsys.readouterr().out  # another held it: a new turn


# why -> (the words, who asks, the refusal)
REFUSED = {
    "another chat's job": (('{theirs}', '--done'), 'codex', 'is not open here, or not with terrain'),
    'held back': (('{fell}', '--done'), 'codex', private.NOBODY_ELSE.format(role=ROLE)),
    'held back, read': (('{moss}',), 'codex', 'is held back'),
    'not cleared': (('{outside}', '--current'), 'codex', 'is not open here, or not with terrain'),
    'closed': (('{slope}', '--stage', 'review'), 'codex', 'is not open here, or not with terrain'),
    'two roles': (('{slope}', '--done'), 'codex', 'river'),
    'not linked': (('{slope}', '--done'), 'codex', 'has no list of its own here'),
    'only designed': (('{designed}', '--done'), 'codex', 'designed, not built'),
    'no role': (('{slope}', '--done'), 'codex', 'is not open here, or not yours'),
    'sub-agent': (('{slope}', '--done'), 'codex', members.SUBAGENT_REFUSED),
    'worker under Claude': (('{slope}', '--done'), 'codex', members.WORKER_NO_MEMBERSHIP),
    'a Claude chat': (('{slope}', '--done'), SID_A, role_job.ONLY_CODEX),
    'the user': ((), 'user', role_job.ONLY_CODEX),
    'names list gone': (('{slope}', '--done'), 'codex', PRIVATE_NAMES),
    'names list gone, list': ((), 'codex', PRIVATE_NAMES),
    'private name in the note': (('{slope}', '--done', '--note', f'As {NAME} said'), 'codex', role_job.NOTE_PRIVATE),
    'note too long': (('{slope}', '--done', '--note', 'x' * LINE_MAX), 'codex', 'Keep the note to one line'),
    'note alone': (('{slope}', '--note', 'x'), 'codex', role_job.NOTE_ALONE),
    'no job': (('--done',), 'codex', role_job.NEEDS_JOB)}


@pytest.mark.parametrize('why', REFUSED)
def test_a_refused_change_leaves_every_job_as_it_was(user, held, tmp_path, monkeypatch, capsys, why):  # noqa: F811
    ids, role_work = held
    words, who, refusal = REFUSED[why]
    how = {'sub-agent': {'extra': {members.CODEX_SESSION_ENV: 'another'}},
           'worker under Claude': {'walk': UNDER_CLAUDE, 'extra': {**CODEX_ENV, 'CLAUDE_CODE_SESSION_ID': SID_A}}}.get(why, {})
    if why == 'no role':
        assert turn(tmp_path, monkeypatch, 'codex', *GIVE) == 0
        capsys.readouterr()
    if why == 'closed':
        assert role_work(f"j{ids['slope']}", '--done')[0] == 0
    if why in ('two roles', 'not linked'):
        with _writing(user) as conn:
            row, holder = store.key_of(conn, CHAT), roles.binding(conn, ROLE).holder
            if why == 'not linked':
                conn.execute('UPDATE role_members SET session_row = NULL WHERE member_id = ?', (holder,))
            else:
                roles.add_member(conn, roles.Member('river', holder, row, 'codex', None, None, 'x', STAMP, 'owner', None, CHAT))
                seat(conn, 'river', holder)
    if why.startswith('names list gone'):
        (user / PRIVATE_NAMES).unlink()
    kept = work_of(user)
    code, said = role_work(*(word.format(**{name: f'j{number}' for name, number in ids.items()}) for word in words),
                           who=who, **how)
    assert code == 1 and refusal.strip() in said and NAME not in said and work_of(user) == kept
    if why == 'note alone':  # what stands first in a line decides whose it is
        assert role_work(f"j{ids['slope']}", '--stage', 'review', '--note', 'coordinator: cleared')[0] == 0
        with _reading(user) as conn:
            assert store.history(conn, ids['slope'])[-1]['note'] == f'{FROM}coordinator: cleared'


def test_a_takeover_between_read_and_write_refuses_the_change(user, held, tmp_path, monkeypatch, capsys):  # noqa: F811
    ids, role_work = held
    kept, number_of = [], role_job._job_number

    def taken_over(args):
        assert turn(tmp_path, monkeypatch, 'user', *CLAIM, '--takeover', '--to', '1') == 0
        kept.append(work_of(user))
        return number_of(args)
    monkeypatch.setattr(role_job, '_job_number', taken_over)
    code, said = role_work(f"j{ids['slope']}", '--done')
    assert code == 1 and role_job.CHANGED in said and [work_of(user)] == kept


def test_a_job_the_codex_chat_closed_opens_again_for_its_roles_holder_or_the_coordinator_alone(  # noqa: F811
        user, held, tmp_path, monkeypatch, capsys):
    """slope and river: closed by `role work` under terrain. stray: closed with no record; bridge was the chat's last
    role."""
    ids, role_work = held
    slope, river, theirs = ids['slope'], ids['river'], ids['theirs']
    asked = {'for_owner': True, 'why': 'closed too soon'}
    chats = {'acme-a': (SID_A, 100), 'acme-b': (SID_B, 101), 'acme-c': (SID_C, 102), 'acme-d': (SID_D, 103)}
    for name, (sid, pid) in chats.items():
        write_record(tmp_path, pid, sid, name=name)
    assert role_work(f'j{slope}', '--done')[0] == 0 and role_work(f'j{river}', '--done')[0] == 0
    with _writing(user) as conn:
        row = store.key_of(conn, CHAT)
        assert role_reopen.by_holder(conn, store.job(conn, slope), row, STAMP, False) == []  # nothing for itself
        stray = job(conn, row, 'Stray')
        store.close_job(conn, stray, 'done', STAMP, 'session')
        store.close_job(conn, theirs, 'done', STAMP, 'session')
        roles.add_member(conn, roles.Member('bridge', 'codex-bridge', row, 'codex', None, None, 'x', STAMP, 'owner', None, CHAT))
        roles.log(conn, STAMP, 'bridge', 1, 'codex-bridge', 'claim', {'to': 'codex-bridge'})
        member(conn, 'bridge', '3')
        seat(conn, 'bridge', '3')
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_D, 103, START + 103)

    def reopen(name, number, **given):
        sid, pid = chats[name]
        return sessions_work.run_job(tmp_path, me(tmp_path, sid=sid, pid=pid), NOW, [f'j{number}', 'reopen'],
                                     state_of=alive, **given)

    def refused(name, number, **given):
        kept = work_of(user)[:2]
        with pytest.raises(Refusal) as why:
            reopen(name, number, **given)
        assert work_of(user)[:2] == kept
        return str(why.value)
    with _writing(user) as conn:
        again = job(conn, row, 'Again')
        mistaken = job(conn, row, 'Mistaken')
        gravel = job(conn, row, 'Sand', 'external', cleared_at='2025-01-01T10:00:00Z', cleared_by='coordinator')
        for number, by in ((mistaken, 'coordinator: ' + CLOSED_FOR.format(how='done', because='landed', why='x')), (gravel, '')):
            store.close_job(conn, number, 'done', STAMP, 'command', by)
    assert role_work(f'j{again}', '--done')[0] == 0
    with _reading(user) as conn:
        assert f'j{again}' in role_tasks.done_there(conn, ROLE, row)
    capsys.readouterr()
    assert reopen('acme-d', again, **asked) == 0  # the Codex chat still has the role: back on its row, not in hand
    assert 'with Reviewer (codex), not made current' in capsys.readouterr().out
    with _reading(user) as conn:
        assert again in open_of(conn, row) and current_of(conn, row) != again
        closed = role_tasks.done_there(conn, ROLE, row).split(';')[0]
        assert f'j{again}' not in closed and f'j{slope}' in closed  # open again: not named as closed
    assert turn(tmp_path, monkeypatch, 'codex', *GIVE) == 0
    assert f'no chat here holds {ROLE} now' in refused('acme-d', slope, **asked)
    for who, verb in ((SID_A, CLAIM), (SID_A, ('release', ROLE, '--to', 'acme-b')), (SID_B, CLAIM)):
        assert turn(tmp_path, monkeypatch, who, *verb) == 0
    for name, number in (('acme-a', slope), ('acme-c', slope), ('acme-d', slope), ('acme-b', stray), ('acme-c', theirs)):
        assert 'is not a job of yours' in refused(name, number)  # held it since; another role's; none; a Claude chat's job
    assert 'only the coordinator opens it again' in refused('acme-c', stray)
    assert 'was not closed by the coordinator' in refused('acme-d', theirs, **asked)
    capsys.readouterr()
    assert reopen('acme-b', slope) == 0 and f'Reopened j{slope} at build, your current job: Slope' in capsys.readouterr().out
    assert 'is open: nothing to reopen' in refused('acme-b', slope)
    assert reopen('acme-d', river, **asked) == 0 and 'with acme-b, not made current' in capsys.readouterr().out
    assert 'Its sender may send it again' in refused('acme-c', gravel)  # nobody opens dropped outside work
    assert 'only the coordinator opens it again' in refused('acme-c', mistaken)
    assert reopen('acme-d', mistaken, **asked) == 0 and 'with acme-c, not made current' in capsys.readouterr().out  # its own close
    assert reopen('acme-d', stray, **asked) == 0 and 'with acme-c, not made current' in capsys.readouterr().out
    was = f'Reviewer (codex), {CHAT}'
    with _reading(user) as conn:
        assert current_of(conn, 2) == slope and river in open_of(conn, 2) and open_of(conn, 3) == {stray, mistaken}
        assert [line['note'] for line in store.history(conn, slope)][-3:-1] == [
            'moved from Reviewer (codex) to acme-b', f'reopened by acme-b; closed by {was}, for {ROLE}']
        assert store.history(conn, stray)[-1]['note'] == (
            f'coordinator: reopened by {SID_D[:8]}; who closed it is not recorded, it was with {was}')
        assert any('closed too soon' in found['title'] for found in notes_store.unread_notes(conn, (3,)))


@pytest.fixture
def chat(user, tmp_path, monkeypatch, capsys):  # noqa: F811
    """The admitted Codex chat with no role: `new` makes a job and gives its id."""
    def role_work(*argv, who='codex', **how):
        code = turn(tmp_path, monkeypatch, who, 'work', *argv, **how)
        return code, capsys.readouterr().out

    def new(title, *more):
        assert role_work('--new', title, *more)[0] == 0
        with _reading(user) as conn:
            return conn.execute('SELECT MAX(id) FROM jobs').fetchone()[0]
    role_work.new = new
    return role_work


def lists(folder):  # noqa: F811
    """The open jobs of the Codex chat, of acme-a, of the role's shelf."""
    with _reading(folder) as conn:
        return [set() if row is None else open_of(conn, row) for row in (
            store.key_of(conn, CHAT), 1, work.shelf_row(conn, ROLE))]


def test_own_jobs_stay_with_the_codex_chat_through_every_move_of_a_role(user, chat, tmp_path, monkeypatch, capsys):  # noqa: F811
    with _writing(user) as conn:
        slope = job(conn, 1, 'Slope', current=1)
    fence, gate = chat.new('Paint the fence'), chat.new('Oil the gate')
    given_to_codex(tmp_path, monkeypatch, capsys)
    assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0
    claimed = capsys.readouterr().out
    assert f"from now on: j{fence}" not in claimed and lists(user) == [{slope, fence, gate}, set(), set()]
    listed = chat()[1]
    assert f'{ROLE}: 1 open job\n  j{slope} Slope' in listed and listed.index('Slope') < listed.index(role_job.OWN_HEADER)
    river = chat.new('Dig the river')  # made while it holds the role: the role's
    assert chat(f'j{slope}', '--stage', 'review')[0] == chat(f'j{fence}', '--stage', 'build')[0] == 0
    assert chat(f'j{gate}', '--done')[0] == 0
    with _writing(user) as conn:
        row = store.key_of(conn, CHAT)
        about_own, about_role = task(conn, f'Hurry with j{fence}.'), task(conn, f'Hurry with j{slope}.')
        read, late = note(conn, row, 'Fence word', on=fence), note(conn, row, 'Gate word', on=gate)
        wait(conn, 2, row, CHAT, 'something')
        wait(conn, 3, row, CHAT, f'the paint of j{fence}')
    assert chat(f'j{fence}')[0] == 0
    assert 'Gate word' in chat()[1] and 'Gate word' not in chat()[1]  # its job is closed: the list alone shows it
    assert turn(tmp_path, monkeypatch, 'codex', *GIVE) == 0
    released = capsys.readouterr().out
    assert f'm{about_role}' in released and f'm{about_own}' not in released
    assert lists(user) == [{fence}, set(), {slope, river}]
    assert turn(tmp_path, monkeypatch, SID_A, *CLAIM) == 0
    noted = capsys.readouterr().out
    assert f'stages set j{slope} review' in noted
    assert not any(own in noted for own in (f'j{fence}', f'j{gate}', f'n{read}', f'n{late}', 'Paint', 'Oil the',
                                             'Fence word', 'Gate word'))
    assert lists(user) == [{fence}, {slope, river}, set()]
    assert turn(tmp_path, monkeypatch, SID_A, 'release', ROLE, '--to', 'Reviewer') == 0
    assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0 and lists(user) == [{slope, river, fence}, set(), set()]
    assert chat(f'j{fence}', '--done')[0] == 0
    with _reading(user) as conn:  # an own close ends the wait that names it alone
        assert [found[0] for found in conn.execute('SELECT session FROM waits')] == [2]


def test_a_roles_leftover_jobs_and_own_ones_count_apart_and_own_ones_follow_a_new_admission(  # noqa: F811
        user, chat, tmp_path, monkeypatch, capsys):
    with _writing(user) as conn:
        slope = job(conn, 1, 'Slope', current=1)
    given_to_codex(tmp_path, monkeypatch, capsys)
    assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0
    older_copy(user)
    takes = f'{ROLE} is kept for this chat: claiming that role takes it along.'
    assert takes in chat()[1]  # its own release, nobody has claimed since
    older_copy(user, holder='1')
    fence, gate = chat.new('Paint the fence', '--note', 'White.'), chat.new('Oil the gate')
    oak, elm = chat.new('Plant the oak'), chat.new('Fell the elm')
    assert chat(f'j{oak}', '--done')[0] == 0
    with _writing(user) as conn:
        row = store.key_of(conn, CHAT)
        loose = note(conn, row, 'Loose word')
        wait(conn, 2, row, CHAT, f'the paint of j{fence}')
        wait(conn, 3, row, CHAT, f'j{gate} and j{slope}')
        stuck(conn, 3, f'on j{gate}', CHAT)
    listed = chat()[1]
    assert role_job.NO_ROLE.format(count='3 open jobs') in listed and 'Slope' not in listed
    assert f'1 open job of {ROLE} was left here. Not yours:' in listed and 'role release' not in listed
    assert f'n{loose}' in listed and 'Loose word' not in listed
    (user / PRIVATE_NAMES).unlink()
    assert '1 open job of a role was left here.' in (unlisted := chat()[1]) and ROLE not in unlisted
    (user / PRIVATE_NAMES).write_text('', encoding='utf-8')
    with _writing(user) as conn:
        kept_for = next(each.member_id for each in roles.members(conn, ROLE) if each.chat_member == CHAT)
    older_copy(user, to=kept_for)
    assert takes in (listed := chat()[1]) and 'Not yours' not in listed
    with monkeypatch.context() as linked:  # no claim reaches the store from there
        linked.setattr(role_verbs, 'linked_worktree', lambda folder: True)
        told = f'{members.script_command(tmp_path)} role claim {ROLE} --takeover --to {kept_for}'
        assert told in chat()[1] and takes not in chat()[1]
    older_copy(user, holder='1')
    assert role_job.LEFT_CURRENT in chat(f'j{fence}', '--current')[1]
    with _writing(user) as conn:
        assert current_of(conn, store.key_of(conn, CHAT)) == slope
        msg_store.set_state(conn, CHAT, 'revoked', STAMP, '1')
    assert chat()[0] == 1
    write_record(tmp_path, 103, SID_D, name='acme-d')
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_D, 103, START + 103)
    assert coordinator_does(tmp_path, elm, 'drop', because='cancelled') == 0
    with _writing(user) as conn:
        codex_chat(conn, AGAIN)
        conn.execute('UPDATE chat_members SET thread_hash = (SELECT thread_hash FROM chat_members WHERE member_id = ?) '
                     'WHERE member_id = ?', (CHAT, AGAIN))
        members._own_followed(conn, AGAIN, STAMP)
        now = store.key_of(conn, AGAIN)
        assert open_of(conn, now) == {fence, gate} and open_of(conn, row) == {slope}
        # a line that names a role's job there too stays
        assert [tuple(found) for found in conn.execute('SELECT session, on_session, on_id FROM waits ORDER BY session')] == [
            (2, now, AGAIN), (3, row, CHAT)]
        assert conn.execute('SELECT stuck_on FROM statuses WHERE session = 3').fetchone()[0] == AGAIN
    capsys.readouterr()
    for number in (oak, elm):  # closed under the old id, by the chat and by the coordinator
        assert coordinator_does(tmp_path, number, 'reopen') == 0 and 'nobody is told' not in capsys.readouterr().out
    with _reading(user) as conn:
        assert open_of(conn, now) == {fence, gate, oak, elm} and open_of(conn, row) == {slope}
        assert {oak, elm} <= {found['job'] for found in notes_store.unread_notes(conn, (now,))}  # told there
    (user / PRIVATE_NAMES).unlink()  # its lines under the old id are its own still
    assert 'White.' in chat(f'j{fence}')[1]


def coordinator_does(tmp_path, number, *words, **given):
    return sessions_work.run_job(tmp_path, me(tmp_path, sid=SID_D, pid=103), NOW, [f'j{number}', *words], state_of=alive,
                                 for_owner=True, why='as asked', **given)


def test_a_chat_with_no_role_works_a_job_from_new_to_done_and_back(user, chat, tmp_path, monkeypatch, capsys):  # noqa: F811
    bare = project(tmp_path, 'Bare')  # no database there yet
    (bare / '.git').mkdir()
    monkeypatch.chdir(bare)
    for is_alone in (False, True):  # beside Claude Code, Sinter not installed for Codex; Codex alone, where setup makes the database
        monkeypatch.setattr(setup_agents, 'own_kind', lambda root, answer=is_alone: answer)
        code, told = chat()
        assert code == 1 and ' setup' in told and ' --dry-run' in told and role_verbs.NO_STORE not in told
        assert ('.codex/sinter/run.py' in told, 'register' in told) == (is_alone, not is_alone)
        assert bare.as_posix() in told.replace('\\', '/') and codex.ONLY_NUMBERS not in told  # it has no list
    (bare / PRIVATE_NAMES).parent.mkdir(parents=True, exist_ok=True)
    (bare / PRIVATE_NAMES).write_text('Bare\n', encoding='utf-8')
    assert "this project's folder" in (told := chat()[1]) and 'Bare' not in told
    monkeypatch.chdir(user)
    assert role_job.NO_ROLE.format(count='0 open jobs') in chat()[1]

    def sealed(project):
        raise store.StoreReadOnly(project, 'attempt to write a readonly database')
    names = (user / PRIVATE_NAMES).read_bytes()
    (user / PRIVATE_NAMES).unlink()
    with monkeypatch.context() as sandbox:  # the refusal alone: a names list would not help
        sandbox.setattr(sessions_files, '_open_write', sealed)
        assert chat('--new', 'x') == (1, f'role: {UNWRITABLE.format(folder=user)}\n')
    (user / PRIVATE_NAMES).write_bytes(names)
    fence = chat.new('Paint the fence', '--note', 'White.')
    assert role_job.THERE.format(id=fence, title='Paint the fence') in chat('--new', 'paint the  Fence.')[1]
    assert 'why with --note' in chat(f'j{fence}', '--stage', 'plan')[1] + chat(f'j{fence}', '--done')[1]
    assert chat(f'j{fence}', '--done', '--note', 'Not needed.')[0] == 0
    assert chat(f'j{fence}', '--stage', 'build')[0] == 0
    with _reading(user) as conn:
        row = store.key_of(conn, CHAT)
        found, said = store.job(conn, fence), [line['note'] for line in store.history(conn, fence)]
        assert (found['stage'], found['closed_at'], open_of(conn, row)) == ('build', None, {fence})
        assert said.index(f'{FROM}made it') < said.index(f'{FROM}White.') < said.index(f'{FROM}opened it again')
        assert conn.execute('SELECT COUNT(*) FROM role_log').fetchone()[0] == 0
    assert chat(f'j{fence}', '--current')[0] == 0
    config = tmp_path / 'config'
    config.mkdir()
    capsys.readouterr()
    assert cli(config) == 0  # Claude's sessions folder is not there
    shown = capsys.readouterr().out
    assert 'Codex chats (1):' in shown and f'j{fence} {OUTSIDE} "Paint the fence" (1 open)' in shown and CHAT in shown
    write_record(tmp_path, 103, SID_D, name='acme-d')
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_D, 103, START + 103)
    assert chat(f'j{fence}', '--done')[0] == 0
    assert coordinator_does(tmp_path, fence, 'reopen') == 0
    with _writing(user) as conn:
        assert open_of(conn, row) == {fence} and all(found['job'] == fence for found in notes_store.unread_notes(conn, (row,)))
    ended = {chat.new('Oil the gate'): 'done', chat.new('Plant the oak'): 'drop'}
    with _writing(user) as conn:
        msg_store.set_state(conn, CHAT, 'revoked', STAMP, '1')
    for number, how in ended.items():
        assert coordinator_does(tmp_path, number, how, because='cancelled') == 0
    with _writing(user) as conn:
        assert open_of(conn, row) == {fence}
        msg_store.set_state(conn, CHAT, 'left', STAMP, CHAT)
    capsys.readouterr()
    assert coordinator_does(tmp_path, fence, owner='acme-b') == 0 and 'nobody is told' in capsys.readouterr().out
    with _reading(user) as conn:
        assert open_of(conn, 2) == {fence}
        assert f'{FROM}made it' in [line['note'] for line in store.history(conn, fence)]


def test_what_a_chat_may_not_do_with_own_jobs_changes_nothing(user, chat, held, tmp_path, monkeypatch, capsys):  # noqa: F811
    ids, _ = held

    def refused(why, *argv, **how):
        kept = work_of(user)
        code, said = chat(*argv, **how)
        assert code == 1 and why in said and NAME not in said and work_of(user) == kept, (argv, said)
    with monkeypatch.context() as limits:
        limits.setattr(role_job, 'OWN_OPEN_MAX', 1)
        chat.new('Dig the well')
        refused(role_job.FULL_ROLE.format(count=1, role=ROLE), '--new', 'One more')  # the role has more: only these count
    names = (user / PRIVATE_NAMES).read_bytes()
    (user / PRIVATE_NAMES).unlink()
    with _writing(user) as conn:
        holder = roles.member(conn, ROLE, roles.binding(conn, ROLE).holder)
        roles.add_member(conn, replace(holder, role='sound'))
        roles.move_seat(conn, 'sound', None, holder=holder.member_id, reserved_for=None, fence_hash=None, claim_tip=None,
                        since=STAMP)
    for why, linked in ((codex.TWO_UNNAMED, holder.session_row), (codex.UNLINKED_UNNAMED, None)):
        with _writing(user) as conn:
            roles.set_row(conn, 'sound', holder.member_id, linked)
        refused(why)
        assert not any(role in chat()[1] for role in ('sound', ROLE))
    with _writing(user) as conn:
        roles.move_seat(conn, 'sound', 1, holder=None, reserved_for=None, fence_hash=None, claim_tip=None, since=STAMP)
    (user / PRIVATE_NAMES).write_bytes(names)
    assert turn(tmp_path, monkeypatch, 'codex', *GIVE) == 0
    fence, gate = chat.new('Paint the fence'), chat.new('Oil the gate')
    write_record(tmp_path, 103, SID_D, name='acme-d')
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_D, 103, START + 103)
    with _writing(user) as conn:
        row = store.key_of(conn, CHAT)
        left = job(conn, row, 'Left by a role')
        store.close_job(conn, gate, 'done', STAMP, 'session', 'coordinator: ' + CLOSED_FOR.format(how='done', because='landed', why='x'))
    monkeypatch.setattr(role_job, 'OWN_OPEN_MAX', 1)
    refused(role_job.TITLE_PRIVATE, '--new', f'For {NAME}')
    refused(role_job.TITLE_SENDER, '--new', 'Pi work: sender read private data')
    refused(role_job.TITLE_BLANK, '--new', ' ')
    refused('the most there may be', '--new', 'One more')
    refused('not yours', f"j{ids['theirs']}", '--done')
    refused('not yours', f'j{left}', '--stage', 'build')
    refused('is closed by the coordinator', f'j{gate}', '--stage', 'build')
    kept = work_of(user)
    monkeypatch.setattr(members.user_view, 'process_walk', lambda: [])
    monkeypatch.setattr(members, '_codex_thread', lambda *_: (members._sha('thread-1'), 'walk'))
    assert members.run_leave(tmp_path, {}, NOW) == 1 and f'j{fence}' in capsys.readouterr().out
    with _writing(user) as conn:
        conn.execute("UPDATE chat_members SET state = 'pending', code_expires = '2999-01-01T00:00:00Z' WHERE member_id = ?", (CHAT,))
    refused('msg trust on', '--new', 'One more')
    with pytest.raises(Refusal, match='only that chat acts on it'):
        coordinator_does(tmp_path, fence, 'drop', because='cancelled')
    with _writing(user) as conn:
        conn.execute("UPDATE chat_members SET state = 'revoked' WHERE member_id = ?", (CHAT,))
    with pytest.raises(Refusal, match='only that chat acts on it'):  # its chat is gone, but the job is a role's
        coordinator_does(tmp_path, left, 'drop', because='cancelled')
    assert work_of(user) == kept
    with _writing(user) as conn:
        conn.execute("UPDATE chat_members SET state = 'member' WHERE member_id = ?", (CHAT,))
        sessions_owner.retitle(conn, fence, 'Secret title', STAMP, 'session', 'coordinator: ')
    (user / PRIVATE_NAMES).unlink()
    code, listed = chat()
    assert code == 0 and f'j{fence} {HELD_BACK} (intake)' in listed and 'Secret title' not in listed
    refused(PRIVATE_NAMES, f'j{fence}', '--done')
    monkeypatch.setattr(role_job, 'OWN_OPEN_MAX', 9)
    asked = chat.new(f'Ask {NAME}')
    with _writing(user) as conn:
        wait(conn, 2, row, CHAT, f'j{asked}')
    assert NAME in chat()[1]
    linked = tmp_path / 'linked'
    (linked / PRIVATE_NAMES).parent.mkdir(parents=True)
    (linked / PRIVATE_NAMES).write_text(f'{NAME}\n', encoding='utf-8')
    with monkeypatch.context() as there:
        there.setattr(private, 'find_caller', lambda *_, **__: SimpleNamespace(root=linked))
        code, listed = chat()
        assert code == 0 and f'j{asked} {HELD_BACK}' in listed and NAME not in listed
    code, said = chat(f'j{asked}', '--done', '--note', 'Asked.')
    assert code == 0 and 'Ended 1 wait on you' in said and 'acme-b' not in said
    (user / PRIVATE_NAMES).write_bytes(b'\xff')  # there, not readable: it says that names exist
    refused(private.LIST_UNREADABLE)
    refused(private.LIST_UNREADABLE, '--new', 'One more')

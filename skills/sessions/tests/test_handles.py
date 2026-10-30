"""Tests for job handles (spec 2026-10-15 stage 1b, J10): every open job is j<id>, stable and project-wide; q<id>
and a bare entry number still resolve for 14 days after stage 1b, with a line naming the new handle; then refused."""
import pytest

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, START, add, alive, coordinated, coordinator_file, crew, me, project, \
    read_file

PAST = '2026-09-01T00:00:00Z'  # handles_since over 14 days before NOW


def setting(root, queued=()):
    """guns (SID_A, the caller), ships and terrain running; terrain the coordinator, its queue for guns holding
    `queued` ids; guns holding two handovers from ships, First and Second."""
    crew(root)
    coordinated(root)
    items = [{'id': number, 'job': f'Queued {number}', 'text': '', 'queued': '2026-10-06T19:00:00Z'}
             for number in queued]
    coordinator_file(root, SID_C, 102, START + 102, queue={SID_A: {'name': 'guns', 'items': items}} if items else {})
    add(root, SID_B, job='First')
    add(root, SID_B, job='Second')


def ids(root):
    return [entry['id'] for entry in read_file(root)['backlog']]


def since(root, stamp):
    with sessions._writing(project(root)) as conn:
        store.set_setting(conn, 'handles_since', stamp)


def done(root, handle):
    return sessions.run_backlog(root, me(root), NOW, 'done', number=handle, state_of=alive)


def listed(root):
    return sessions.run_backlog(root, me(root), NOW, None, state_of=alive)


def test_the_backlog_names_every_open_job_by_its_id(tmp_path, capsys):
    setting(tmp_path, queued=[7])
    capsys.readouterr()
    assert listed(tmp_path) == 0
    out = capsys.readouterr().out
    assert ids(tmp_path) == [8, 9]
    assert out.startswith('j8. From ships') and '\n\nj9. From ships' in out and '\n\nj7. Queued ' in out


def test_a_new_request_is_recorded_under_its_handle(tmp_path, capsys):
    crew(tmp_path)
    capsys.readouterr()
    add(tmp_path, SID_B)
    assert capsys.readouterr().out.startswith('Recorded as j1: Fit the gun (from ships). 1 open.')


def test_backlog_done_by_handle_closes_that_job_and_keeps_the_others_ids(tmp_path, capsys):
    setting(tmp_path)
    capsys.readouterr()
    assert done(tmp_path, 'j1') == 0
    assert capsys.readouterr().out == 'Done: First (from ships). 1 open.\n'
    assert ids(tmp_path) == [2]
    with pytest.raises(sessions.Refusal, match='You have no open j1'):
        done(tmp_path, 'j1')  # closed now


def test_of_two_equal_requests_the_handle_names_the_one_finished(tmp_path):
    crew(tmp_path)
    add(tmp_path, SID_B)
    add(tmp_path, SID_B)
    assert done(tmp_path, 'j2') == 0
    assert ids(tmp_path) == [1]


def test_a_queued_job_is_finished_by_its_handle(tmp_path, capsys):
    setting(tmp_path, queued=[7])
    capsys.readouterr()
    assert done(tmp_path, 'j7') == 0
    assert capsys.readouterr().out == 'Done: Queued 7 (queued by the coordinator). 0 queued left.\n'
    assert read_file(tmp_path)['queueDone'] == [7]


@pytest.mark.parametrize('handle, refusal', [
    ('j99', 'You have no open j99 (see backlog).'),
    ('j0', 'j0 is not a job: name it j<id> (see backlog).'),
    ('x', 'x is not a job: name it j<id> (see backlog).'),
])
def test_a_handle_naming_no_open_job_of_yours_is_refused_and_nothing_changes(tmp_path, handle, refusal):
    setting(tmp_path)
    add(tmp_path, SID_C, job='Not yours', env=me(tmp_path, sid=SID_B, pid=101))  # ships holds j3
    before = read_file(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        done(tmp_path, handle)
    assert str(refused.value) == refusal
    with pytest.raises(sessions.Refusal, match='You have no open j3'):
        done(tmp_path, 'j3')
    assert read_file(tmp_path) == before


def test_old_handles_resolve_within_fourteen_days_with_a_line(tmp_path, capsys):
    setting(tmp_path, queued=[7])
    capsys.readouterr()
    assert done(tmp_path, '2') == 0
    assert capsys.readouterr().out == 'entry 2 is j9: use j<id>.\nDone: Second (from ships). 1 open.\n'
    assert done(tmp_path, 'q7') == 0
    assert capsys.readouterr().out == 'q7 is j7: use j7.\nDone: Queued 7 (queued by the coordinator). 0 queued left.\n'


def test_old_handles_are_refused_after_fourteen_days(tmp_path):
    setting(tmp_path, queued=[7])
    since(tmp_path, PAST)
    for handle in ('1', 'q7'):
        with pytest.raises(sessions.Refusal) as refused:
            done(tmp_path, handle)
        assert str(refused.value) == f'{handle} is an old handle: use j<id>; `sessions.py backlog` lists them.'
    assert done(tmp_path, 'j8') == 0


def test_go_entry_takes_a_job_handle(tmp_path, capsys):
    crew(tmp_path)
    add(tmp_path, SID_B)
    capsys.readouterr()
    assert sessions.run_go(tmp_path, me(tmp_path), NOW, entry='j1', state_of=alive) == 0
    assert capsys.readouterr().out == 'Go (no coordinator here).\n'
    assert sessions.run_go(tmp_path, me(tmp_path), NOW, entry='1', state_of=alive) == 0
    assert capsys.readouterr().out == 'entry 1 is j1: use j<id>.\nGo (no coordinator here).\n'
    with pytest.raises(sessions.Refusal, match='You have no open j5'):
        sessions.run_go(tmp_path, me(tmp_path), NOW, entry='j5', state_of=alive)


def test_queue_names_and_drops_by_job_handle(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    for job in ('Sights', 'Barrels'):
        sessions.run_queue(tmp_path, terrain, NOW, 'guns', job=job, state_of=alive)
    out = capsys.readouterr().out
    assert 'Queued for guns as j1: Sights.' in out and 'Queued for guns as j2: Barrels.' in out
    sessions.run_queue(tmp_path, terrain, NOW, 'guns', state_of=alive)
    assert capsys.readouterr().out.startswith('guns:\n  j1  Sights  (queued ')
    assert sessions.run_queue(tmp_path, terrain, NOW, 'guns', drop='j1', state_of=alive) == 0
    assert capsys.readouterr().out == 'Dropped j1 for guns: Sights.\n'
    assert sessions.run_queue(tmp_path, terrain, NOW, 'guns', drop='q2', state_of=alive) == 0
    assert capsys.readouterr().out == 'q2 is j2: use j2.\nDropped j2 for guns: Barrels.\n'


@pytest.mark.parametrize('doing, job, line', [
    ('Fit it', 12, 'j12 Fit it'),
    ('j435 sessions pane', 435, 'j435 sessions pane'),  # j435: the line already opens with its handle, once only
    ('j4: map design', 4, 'j4: map design'),
    ('j43 another job', 435, 'j435 j43 another job'),  # another job's handle is the line's own words
    ('j4350 x', 435, 'j435 j4350 x'),
])
def test_the_text_board_says_a_doing_lines_handle_once(doing, job, line):
    import sessions_board
    assert sessions_board._doing_with_handle(doing, job) == line

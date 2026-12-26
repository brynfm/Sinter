"""Tests for the coordinator's queue: work it records for a session, which the session sees in its backlog as
j<id> and the board shows (spec 2026-10-14 §A)."""
import io
from datetime import timedelta

import pytest

import sessions
from helpers import DECISION_COUNT, NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, \
    decision_note, jobs_of, me, project, put_file, read_file, request, triaged, wait_on, write_record


def stamp(moment):
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


def item(number, job='Fit the gun', text='', queued=NOW):
    return {'id': number, 'job': job, 'text': text, 'queued': stamp(queued)}


def files(root):
    return sessions.load_session_files(project(root))


# -- the data -----------------------------------------------------------------------------------------------------

def test_a_sessions_finished_queue_ids_survive_its_own_writes(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns: weapons.', queueDone=[3, 4])
    assert sessions.run_status(tmp_path, me(tmp_path), NOW, 'Fitting', None, None, state_of=alive) == 0
    assert read_file(tmp_path)['queueDone'] == [3, 4]
    assert files(tmp_path)[SID_A].queue_done == (3, 4)


def test_queue_done_keeps_the_last_fifty_and_ignores_junk(tmp_path):
    put_file(tmp_path, SID_A, 'Guns.', queueDone=['x', 0, -2, True, *range(1, 61)])
    assert files(tmp_path)[SID_A].queue_done == tuple(range(11, 61))


def test_a_new_id_never_reuses_one_a_session_finished_after_the_file_was_reset(tmp_path):
    put_file(tmp_path, SID_A, 'Guns.', queueDone=[5, 9])
    put_file(tmp_path, SID_B, 'Ships.', queueDone=[7])
    assert sessions._next_queue_id({}, files(tmp_path)) == 10
    assert sessions._next_queue_id({'queueLast': 12}, files(tmp_path)) == 13
    data = {'queueLast': 2, 'queue': {SID_C: {'name': 'terrain', 'items': [item(20)]}}}
    assert sessions._next_queue_id(data, files(tmp_path)) == 21


def test_items_are_read_in_order_and_damaged_ones_skipped(tmp_path):
    data = {'queue': {SID_A: {'name': 'guns', 'items': [item(2, 'Sights'), {'id': 'x'}, item(3, 'Barrels'), 'junk']},
                      'not-an-id!': {'name': 'x', 'items': [item(4)]}, SID_B: 'junk'}}
    coordinator_file(tmp_path, SID_C, 102, START + 102, **data)
    role = sessions.load_coordinator(project(tmp_path))
    found = sessions.queued_for(role, [SID_A], done=[])
    assert [(q.handle, q.job) for q in found] == [('j2', 'Sights'), ('j3', 'Barrels')]
    assert sessions.queued_for(role, [SID_A], done=[2]) == [found[1]]
    assert sessions.queued_for(None, [SID_A], done=[]) == []


def test_items_under_a_former_id_are_found_and_moved_to_the_current_one(tmp_path):
    put_file(tmp_path, SID_A, 'Guns.', formerIds=[SID_B])  # guns ran /clear: it was conversation B
    data = {'queue': {SID_B: {'name': 'guns', 'items': [item(1, 'Sights')]},
                      SID_A: {'name': 'guns', 'items': [item(2, 'Barrels')]}}}
    queue = sessions._tidied_queue(data, files(tmp_path), NOW)
    assert list(queue) == [SID_A]
    assert [entry['id'] for entry in queue[SID_A]['items']] == [1, 2]  # queue order: the order they were queued
    role = sessions.Coordinator(holder=SID_C, pid=102, proc_start=None, since='', data=data)
    assert [q.handle for q in sessions.queued_for(role, [SID_A, SID_B], done=[])] == ['j1', 'j2']


def test_finished_items_go_and_an_empty_key_with_them(tmp_path):
    put_file(tmp_path, SID_A, 'Guns.', queueDone=[1])
    data = {'queue': {SID_A: {'name': 'guns', 'items': [item(1)]}}}
    assert sessions._tidied_queue(data, files(tmp_path), NOW) == {}


def test_a_key_naming_no_session_file_goes_once_its_newest_item_is_two_weeks_old(tmp_path):
    data = {'queue': {SID_D: {'name': 'gone', 'items': [item(1, queued=NOW - timedelta(days=15)),
                                                        item(2, queued=NOW - timedelta(days=13))]}}}
    assert list(sessions._tidied_queue(data, files(tmp_path), NOW)) == [SID_D]
    assert sessions._tidied_queue(data, files(tmp_path), NOW + timedelta(days=2)) == {}


def test_every_coordinator_write_tidies_the_queue(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.', queueDone=[1])
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     day={'id': '2026-10-06T19:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None},
                     queue={SID_A: {'name': 'guns', 'items': [item(1), item(2, 'Barrels')]}})
    assert sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 1, 'hull', state_of=alive) == 0
    queue = sessions.load_coordinator(project(tmp_path)).data['queue']
    assert [entry['id'] for entry in queue[SID_A]['items']] == [2]


# -- the queue command --------------------------------------------------------------------------------------------

def coordinated_crew(root, **fields):
    """guns, ships and terrain running here; terrain (process 102) is the coordinator; each triaged (j478 T: the
    queue's answers, not triage first)."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, **{'triage': triaged(), **fields})


def queue(root, session, job=None, text=None, drop=None, sid=SID_C, pid=102):
    text_file = None
    if text is not None:
        path = root / 'scratch' / 'queued.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        text_file = str(path)
    return sessions.run_queue(root, me(root, sid=sid, pid=pid), NOW, session, job=job, text_file=text_file,
                              drop=drop, state_of=alive, work=job is not None)


def held(root):
    return sessions.load_coordinator(project(root)).data


def test_the_coordinator_queues_work_for_a_running_session_without_a_message(tmp_path, capsys):
    coordinated_crew(tmp_path)
    assert queue(tmp_path, 'guns', 'Sights: box reflex', text='The whole handover.') == 0
    assert capsys.readouterr().out == ('Queued for guns as j1: Sights: box reflex. It sees it in its backlog; grant '
                                       'it when its turn comes.\n')
    data = held(tmp_path)
    assert data['queueLast'] == 1
    assert data['queue'][SID_A] == {'name': 'guns', 'items': [item(1, 'Sights: box reflex', 'The whole handover.')]}
    assert not (tmp_path / 'scratch' / 'queued.md').exists()
    assert queue(tmp_path, 'guns', 'Barrels') == 0
    assert [entry['id'] for entry in held(tmp_path)['queue'][SID_A]['items']] == [1, 2]


def test_a_closed_session_past_the_listings_two_weeks_can_be_queued_for(tmp_path):
    coordinated_crew(tmp_path)
    put_file(tmp_path, SID_D, 'UI: screens.', name='UI')  # not running, no transcript, last written 2026-09-01
    assert queue(tmp_path, 'UI', 'Settings tab') == 0
    assert list(held(tmp_path)['queue']) == [SID_D]


def test_queue_lists_and_drops_by_handle(tmp_path, capsys):
    coordinated_crew(tmp_path)
    queue(tmp_path, 'guns', 'Sights')
    queue(tmp_path, 'guns', 'Barrels')
    capsys.readouterr()
    assert queue(tmp_path, 'guns') == 0
    when = sessions._clock(stamp(NOW))
    assert capsys.readouterr().out == f'guns:\n  j1  Sights  (queued {when})\n  j2  Barrels  (queued {when})\n'
    assert queue(tmp_path, 'guns', drop='j1') == 0
    assert capsys.readouterr().out == 'Dropped j1 for guns: Sights.\n'
    assert [entry['id'] for entry in held(tmp_path)['queue'][SID_A]['items']] == [2]
    try:
        queue(tmp_path, 'guns', drop='j9')
        raise AssertionError('dropping an item guns does not have was not refused')
    except sessions.Refusal as refusal:
        assert str(refusal) == 'guns has no queued j9. What it has:\n  sessions.py queue guns'
    assert queue(tmp_path, 'ships') == 0
    assert capsys.readouterr().out == 'ships: nothing queued.\n'


def test_the_coordinator_queues_nothing_for_itself(tmp_path):
    coordinated_crew(tmp_path)
    with pytest.raises(sessions.Refusal, match='The coordinator does no project work'):
        queue(tmp_path, 'terrain', 'Hull', sid=SID_C, pid=102)
    assert 'queue' not in held(tmp_path)


def test_a_drop_handle_must_be_a_job_handle(tmp_path):
    coordinated_crew(tmp_path)
    try:
        queue(tmp_path, 'guns', drop='3')
        raise AssertionError('a bare number was not refused')
    except sessions.Refusal as refusal:
        assert 'j<id>' in str(refusal)


# -- the session's side -------------------------------------------------------------------------------------------

DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANT = {'name': 'guns', 'count': 2, 'tasks': 'Sights, Barrels', 'granted': '2026-10-06T13:00:00Z', 'pid': 100,
         'procStart': str(START + 100)}


def guns_queued(root, grants=None, **file_fields):
    """guns holds one request from ships and two items the coordinator (terrain) queued for it."""
    coordinated_crew(root, day=DAY, grants=grants or {},
                     queue={SID_A: {'name': 'guns', 'items': [item(7, 'Sights', 'Box reflex first.'),
                                                              item(9, 'Barrels')]}}, queueLast=9)
    put_file(root, SID_A, 'Guns.', backlog=[{'from': 'ships', 'fromId': SID_B, 'job': 'Fit the gun',
                                            'text': 'The whole message.', 'received': '2026-10-06T19:00:00Z'}],
             pid=100, procStart=str(START + 100), **file_fields)


def backlog(root, action=None, number=None, sid=SID_A, pid=100):
    return sessions.run_backlog(root, me(root, sid=sid, pid=pid), NOW, action, number=number, state_of=alive)


def go(root, entry, sid=SID_A, pid=100):
    return sessions.run_go(root, me(root, sid=sid, pid=pid), NOW, None, entry, state_of=alive)


def test_the_backlog_lists_own_entries_then_the_queued_work_by_handle(tmp_path, capsys):
    guns_queued(tmp_path)
    assert backlog(tmp_path) == 0
    out = capsys.readouterr().out
    assert out.startswith('j10. From ships (73239255), received 2026-10-06 19:00')
    assert ('\n\nQueued by the coordinator (each only when go says go):\n\n'
            'j7. Queued 2026-10-06 20:00.\n   Job: Sights\n\n'
            'j9. Queued 2026-10-06 20:00.\n   Job: Barrels\n') in out + '\n'


def test_queued_work_follows_a_clear_and_a_write_under_the_new_id(tmp_path, capsys):
    guns_queued(tmp_path)
    write_record(tmp_path, 100, SID_D)  # guns ran /clear: now conversation D, its file still under A
    assert backlog(tmp_path, sid=SID_D) == 0
    assert 'j7.' in capsys.readouterr().out
    assert sessions.run_status(tmp_path, me(tmp_path, sid=SID_D), NOW, 'Fitting', None, None, state_of=alive) == 0
    assert read_file(tmp_path, SID_D)['formerIds'] == [SID_A]
    assert backlog(tmp_path, sid=SID_D) == 0
    assert 'j9.' in capsys.readouterr().out


def test_go_entry_by_handle_starts_the_queued_job_under_a_grant(tmp_path, capsys):
    guns_queued(tmp_path, grants={SID_A: GRANT})
    assert go(tmp_path, 'j7') == 0
    hint = 'Its text: sessions.py backlog show j7\n'  # the bare backlog showed only the first request's
    assert capsys.readouterr().out == (
        'Go: 1 more cleared after this one. Think which of your skills fit it, then start.\n' + hint)
    assert read_file(tmp_path)['status']['doing'] == 'Sights'
    assert go(tmp_path, 'j7') == 0  # asked again for the task it is doing: spends nothing
    assert capsys.readouterr().out == 'Go (already started: Sights).\n' + hint


def test_go_on_a_queued_job_without_a_grant_waits_for_the_coordinator(tmp_path):
    guns_queued(tmp_path)
    assert go(tmp_path, 'j9') == sessions.STOP


def test_a_bare_number_is_refused_with_the_handle_hint(tmp_path):
    guns_queued(tmp_path)
    for run in (lambda: go(tmp_path, '2'), lambda: backlog(tmp_path, 'done', '2')):
        try:
            run()
            raise AssertionError('2 was not refused')
        except sessions.Refusal as refusal:
            assert str(refusal) == '2 is not a job: name it j<id> (see backlog).'


def test_backlog_done_by_handle_finishes_it_for_the_session_and_the_coordinator(tmp_path, capsys):
    guns_queued(tmp_path)
    assert backlog(tmp_path, 'done', 'j7') == 0
    assert capsys.readouterr().out == 'Done: Sights (queued by the coordinator). 1 queued left.\n'
    assert read_file(tmp_path)['queueDone'] == [7]
    assert len(read_file(tmp_path)['backlog']) == 1  # its own entry stays
    assert backlog(tmp_path) == 0
    assert 'j7.' not in capsys.readouterr().out
    try:
        backlog(tmp_path, 'done', 'j7')
        raise AssertionError('finishing j7 twice was not refused')
    except sessions.Refusal as refusal:
        assert str(refusal) == 'You have no open j7 (see backlog).'
    assert backlog(tmp_path, 'done', 'j10') == 0  # its own entry, by its handle


def test_queued_work_finished_and_reopened_stays_open_at_the_sessions_next_writes(tmp_path, capsys):
    guns_queued(tmp_path)
    backlog(tmp_path, 'done', 'j7')
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['j7', 'reopen'], state_of=alive) == 0
    assert sessions.run_status(tmp_path, me(tmp_path), NOW, 'Fitting', None, None, state_of=alive) == 0
    [job] = [each for each in jobs_of(tmp_path) if each['id'] == 7]
    assert job['closed_at'] is None
    capsys.readouterr()
    assert backlog(tmp_path) == 0 and 'j7' in capsys.readouterr().out


# -- the board ----------------------------------------------------------------------------------------------------

def board(root, as_json=False, sid=SID_C, pid=102):
    env = me(root, sid=sid, pid=pid)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    files_here = sessions.load_session_files(caller.root)
    if as_json:
        return sessions.board_data(root, caller, directory, files_here, NOW, alive)
    return sessions.format_board(root, caller, directory, files_here, NOW, alive)


def test_the_board_shows_each_sessions_queued_work(tmp_path):
    guns_queued(tmp_path)
    assert '\n  queued: 2 (first: Sights)' in board(tmp_path)
    guns = next(row for row in board(tmp_path, as_json=True)['sessions'] if row['name'] == 'guns')
    assert guns['queued'] == [{'id': 7, 'job': 'Sights', 'queued': '2026-10-06T20:00:00Z'},
                              {'id': 9, 'job': 'Barrels', 'queued': '2026-10-06T20:00:00Z'}]
    ships = next(row for row in board(tmp_path, as_json=True)['sessions'] if row['name'] == 'ships')
    assert ships['queued'] == []


def test_a_closed_session_holding_only_queued_work_stays_in_view(tmp_path):
    coordinated_crew(tmp_path, day=DAY, queue={SID_D: {'name': 'UI', 'items': [item(4, 'Settings tab')]}})
    put_file(tmp_path, SID_D, 'UI: screens.', name='UI')  # not running, no transcript, last written 2026-09-01
    listed = sessions.build_directory(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, alive)
    assert [entry.name for entry in listed.dormant] == ['UI'] and listed.stale == []
    assert '\nnot running: UI (transcript gone: recover-prompt; 1 queued: Settings tab)' in board(tmp_path)
    assert board(tmp_path, as_json=True)['notRunning'] == [{'name': 'UI', 'id': SID_D, 'open': 0, 'queued': 1,
                                                             'doing': None, 'space': None, 'next': [], 'nextJobs': [],
                                                             'currentJob': None, 'requests': [],
                                                             'queuedJobs': [{'id': 4, 'job': 'Settings tab',
                                                                             'queued': '2026-10-06T20:00:00Z'}],
                                                             'openMe': False, 'work': 1, 'ready': 1, 'toTriage': 0,  # j161: gone
                                                             'top': 'j4', 'topTitle': 'Settings tab',
                                                             'triage': False, 'notesUnread': 0,
                                                             'transcriptGone': True, 'parent': None,
                                                             'opened': None}]


def test_work_queued_after_a_clear_follows_a_second_clear_before_any_write(tmp_path, capsys):
    # Review F1: keyed by the running id, an item queued between two /clears (the file still under the first id)
    # matched no id once the second /clear came, and vanished from the backlog, the board and queue's listing.
    coordinated_crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.', pid=100, procStart=str(START + 100))
    write_record(tmp_path, 100, SID_D)  # guns ran /clear: conversation D, its file still under A, no name yet
    assert queue(tmp_path, SID_D[:8], 'Sights') == 0
    assert list(held(tmp_path)['queue']) == [SID_A]  # keyed by the file, which follows the session
    third = 'e1d2c3b4-0000-4000-8000-000000000000'
    write_record(tmp_path, 100, third)  # and /clear again, with no write in between
    capsys.readouterr()
    assert backlog(tmp_path, sid=third) == 0
    assert 'j1.' in capsys.readouterr().out
    assert queue(tmp_path, 'e1d2c3b4') == 0  # no name until the user renames it: by the start of its id
    assert 'j1  Sights' in capsys.readouterr().out


def test_a_new_id_passes_every_job_id_the_database_gave(tmp_path):
    put_file(tmp_path, SID_A, 'Guns.', backlog=[request(SID_B, 'ships'), request(SID_B, 'ships', job='two')])
    last = sessions.last_job_id(project(tmp_path))
    assert last >= 2
    assert sessions._next_queue_id({'queueLast': 1}, files(tmp_path), last) == last + 1


def test_queued_work_takes_its_text_from_standard_input(tmp_path, monkeypatch):
    # `--text-file -` (j105): the coordinator mod's sessions tool passes the text so, UTF-8 whatever the code page.
    coordinated_crew(tmp_path)
    text = 'The whole handover … · done.'
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(text.encode('utf-8')), encoding='cp1252'))
    assert sessions.run_queue(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', job='Sights', text_file='-',
                              state_of=alive, work=True) == 0
    assert held(tmp_path)['queue'][SID_A]['items'][0]['text'] == text


def test_backlog_done_on_queued_work_at_plan_is_refused_and_the_coordinator_hears_nothing(tmp_path):
    guns_queued(tmp_path)
    assert sessions.main(['job', 'j7', '--stage', 'plan'], me(tmp_path), NOW) == 0
    with pytest.raises(sessions.Refusal, match='j7 is at plan: designed, not built'):
        backlog(tmp_path, 'done', 'j7')
    assert read_file(tmp_path).get('queueDone', []) == []


# -- work filed by a session that is not the coordinator (spec 2026-10-17 D3) -------------------------------------

def peer(root, session, job='Sights', text=None, sid=SID_A, pid=100):
    """guns (process 100) files work for `session`, as a session of a coordinated project may."""
    return queue(root, session, job, text=text, sid=sid, pid=pid)


def only_job(root):
    rows = jobs_of(root)
    assert len(rows) == 1, rows
    return rows[0]


def closed_how(root, number):
    return next(row for row in jobs_of(root) if row['id'] == number)['closed_how']


def test_a_session_files_work_for_another_without_a_message_and_is_its_sender(tmp_path, capsys):
    coordinated_crew(tmp_path)
    assert peer(tmp_path, 'ships', 'Sights: box reflex', text='The whole handover.') == 0
    assert capsys.readouterr().out == ('Queued for ships as j1: Sights: box reflex. It is in its backlog, from you; '
                                       'nothing was sent to wake it.\n')
    job = only_job(tmp_path)
    assert (job['id'], job['origin'], job['title'], job['text'], job['stage']) == (
        1, 'queued', 'Sights: box reflex', 'The whole handover.', 'intake')
    assert (job['origin_id'], job['origin_name'], job['owner_name']) == (SID_A, 'guns', 'ships')
    assert job['created_at'] == stamp(NOW)
    with sessions._reading(project(tmp_path)) as conn:
        keys = (sessions.store.key_of(conn, SID_B), sessions.store.key_of(conn, SID_A))
    assert (job['owner'], job['origin_from']) == keys
    data = held(tmp_path)
    assert data['queue'][SID_B] == {'name': 'ships', 'items': [
        {**item(1, 'Sights: box reflex', 'The whole handover.'), 'sender': {'id': SID_A, 'name': 'guns'}}]}
    assert 'queueLast' not in data  # the coordinator's counter is its own: its next id passes this job's


def test_the_coordinators_own_items_carry_no_sender(tmp_path):
    coordinated_crew(tmp_path)
    assert queue(tmp_path, 'ships', 'Hull') == 0
    assert 'sender' not in held(tmp_path)['queue'][SID_B]['items'][0]
    assert peer(tmp_path, 'ships', 'Sights') == 0
    first, second = held(tmp_path)['queue'][SID_B]['items']
    assert ('sender' in first, second['sender']) == (False, {'id': SID_A, 'name': 'guns'})


def test_an_id_the_coordinator_gives_next_passes_the_ones_sessions_filed(tmp_path):
    coordinated_crew(tmp_path)
    assert [peer(tmp_path, 'ships', f'Work {n}') for n in range(3)] == [0, 0, 0]
    assert queue(tmp_path, 'ships', 'Hull') == 0
    assert [entry['id'] for entry in held(tmp_path)['queue'][SID_B]['items']] == [1, 2, 3, 4]


def test_standard_input_carries_the_rest_and_a_long_text_is_cut_like_a_handovers(tmp_path, monkeypatch):
    coordinated_crew(tmp_path)
    text = 'All of it … done.'
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(text.encode('utf-8')), encoding='cp1252'))
    assert sessions.run_queue(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, 'ships', job='Sights', text_file='-',
                              state_of=alive, work=True) == 0
    assert only_job(tmp_path)['text'] == text
    assert peer(tmp_path, 'ships', 'Long', text='x' * (sessions.TEXT_MAX + 5)) == 0
    long = next(row for row in jobs_of(tmp_path) if row['title'] == 'Long')
    assert long['text'] == 'x' * sessions.TEXT_MAX + "\n[cut at 8000 characters: the rest is in the sender's conversation]"


def test_queue_job_over_200_is_trimmed_and_whole_line_heads_the_text(tmp_path, capsys):
    coordinated_crew(tmp_path)
    long = 'Sights: ' + 'x' * 250
    note = '--job trimmed to 200 characters; the whole line is at the top of the text.'
    assert queue(tmp_path, 'guns', long, text='The rest.') == 0
    out = capsys.readouterr().out
    assert note in out
    first = held(tmp_path)['queue'][SID_A]['items'][0]
    assert first['job'] == long[:199] + '…' and first['text'] == long + '\n\nThe rest.'
    assert peer(tmp_path, 'ships', long, text='The rest.') == 0  # a peer files it the same way
    assert note in capsys.readouterr().out
    row = next(row for row in jobs_of(tmp_path) if row['owner_name'] == 'ships')
    assert row['title'] == long[:199] + '…' and row['text'] == long + '\n\nThe rest.'
    assert queue(tmp_path, 'guns', 'Barrels') == 0  # within the line: nothing said, nothing prepended
    assert note not in capsys.readouterr().out
    assert held(tmp_path)['queue'][SID_A]['items'][1]['text'] == ''


def test_queue_job_of_exactly_200_characters_is_not_trimmed(tmp_path, capsys):
    coordinated_crew(tmp_path)
    exact = 'x' * 200
    assert queue(tmp_path, 'guns', exact, text='The rest.') == 0
    assert 'trimmed' not in capsys.readouterr().out
    assert held(tmp_path)['queue'][SID_A]['items'][0] == item(1, exact, 'The rest.')


def test_a_trimmed_job_line_goes_on_top_before_the_text_is_cut(tmp_path):
    coordinated_crew(tmp_path)
    long = 'Sights: ' + 'x' * 250
    assert queue(tmp_path, 'guns', long, text='y' * (sessions.TEXT_MAX + 5)) == 0
    text = held(tmp_path)['queue'][SID_A]['items'][0]['text']
    assert text.startswith(long + '\n\n') and '[cut at 8000 characters' in text
    assert len(text.split('\n[cut at')[0]) == sessions.TEXT_MAX  # the whole line counts toward the cap


def test_queue_and_backlog_take_text(tmp_path):
    coordinated_crew(tmp_path)
    assert sessions.run_queue(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', job='Sights',
                              text='No file.', state_of=alive, work=True) == 0
    assert held(tmp_path)['queue'][SID_A]['items'][0]['text'] == 'No file.'
    assert sessions.run_queue(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, 'ships', job='Hull',
                              text='From a peer.', state_of=alive, work=True) == 0
    assert next(row for row in jobs_of(tmp_path) if row['owner_name'] == 'ships')['text'] == 'From a peer.'
    assert sessions.build_parser().parse_args(['queue', 'guns', '--job', 'x', '--text', 'a']).text == 'a'
    assert sessions.build_parser().parse_args(['backlog', 'add', '--from', 's', '--job', 'x', '--text', 'a']).text == 'a'


def test_work_can_be_filed_for_a_closed_session_past_the_listings_two_weeks(tmp_path):
    coordinated_crew(tmp_path)
    put_file(tmp_path, SID_D, 'UI: screens.', name='UI')
    assert peer(tmp_path, 'UI', 'Settings tab') == 0
    assert list(held(tmp_path)['queue']) == [SID_D]


def test_a_session_may_file_a_job_but_listing_and_dropping_stay_the_coordinators(tmp_path):
    coordinated_crew(tmp_path)
    assert peer(tmp_path, 'ships', 'Sights') == 0
    for run in (lambda: peer(tmp_path, 'ships', job=None), lambda: queue(tmp_path, 'ships', drop='j1', sid=SID_A, pid=100)):
        with pytest.raises(sessions.Refusal, match="are the coordinator's.*terrain is the coordinator, not this session"):
            run()
    assert [entry['id'] for entry in held(tmp_path)['queue'][SID_B]['items']] == [1]


def test_the_coordinator_lists_a_peers_item_with_its_sender_and_may_drop_it(tmp_path, capsys):
    coordinated_crew(tmp_path)
    peer(tmp_path, 'ships', 'Sights')
    queue(tmp_path, 'ships', 'Hull')
    capsys.readouterr()
    assert queue(tmp_path, 'ships') == 0
    when = sessions._clock(stamp(NOW))
    assert capsys.readouterr().out == f'ships:\n  j1  Sights  (queued {when} by guns)\n  j2  Hull  (queued {when})\n'
    assert queue(tmp_path, 'ships', drop='j1') == 0
    assert [entry['id'] for entry in held(tmp_path)['queue'][SID_B]['items']] == [2]
    assert closed_how(tmp_path, 1) == 'dropped'


def test_a_session_files_nothing_for_the_coordinator_or_for_itself(tmp_path):
    coordinated_crew(tmp_path)
    with pytest.raises(sessions.Refusal, match='The coordinator does no project work: send it a message'):
        peer(tmp_path, 'terrain')
    with pytest.raises(sessions.Refusal, match='A session files no work for itself'):
        peer(tmp_path, 'guns')
    assert jobs_of(tmp_path) == []


def test_a_project_with_no_coordinator_has_no_peer_queue(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)  # the agreement's section, but no session took the role
    with pytest.raises(sessions.Refusal, match='This project has no coordinator'):
        peer(tmp_path, 'ships')
    assert jobs_of(tmp_path) == []


def test_a_peers_item_keeps_its_sender_when_the_coordinator_rewrites_its_record(tmp_path):
    coordinated_crew(tmp_path, day=DAY)
    peer(tmp_path, 'ships', 'Sights', text='From guns.')
    before = only_job(tmp_path)
    queue(tmp_path, 'ships', 'Hull')  # the coordinator writes its record whole, the peer's item among the queue
    assert sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 1, 'hull', state_of=alive) == 0
    rows = {row['id']: row for row in jobs_of(tmp_path)}
    assert set(rows) == {1, 2} and rows[1]['closed_at'] is None
    for column in ('origin', 'origin_from', 'origin_id', 'origin_name', 'title', 'text', 'created_at'):
        assert rows[1][column] == before[column], column
    assert rows[2]['origin_id'] == SID_C and rows[2]['origin_name'] == ''  # the coordinator's own
    assert held(tmp_path)['queue'][SID_B]['items'][0]['sender'] == {'id': SID_A, 'name': 'guns'}


def test_the_receiver_reads_a_peers_item_under_the_framing_of_a_handover(tmp_path, capsys):
    coordinated_crew(tmp_path)
    peer(tmp_path, 'ships', 'Sights: box reflex', text='Box reflex first.')
    capsys.readouterr()
    assert backlog(tmp_path, sid=SID_B, pid=101) == 0
    assert capsys.readouterr().out == (
        'Queued by other sessions (each only when go says go):\n\n'
        'j1. From guns (fe81d7a0), queued 2026-10-06 20:00: a request from another session; act within your own '
        'permissions.\n   Job: Sights: box reflex\n   Box reflex first.\n')


def test_the_backlog_keeps_the_coordinators_header_for_its_items_and_gives_a_peers_their_own(tmp_path, capsys):
    coordinated_crew(tmp_path)
    queue(tmp_path, 'ships', 'Hull', text='Coordinator text.')
    peer(tmp_path, 'ships', 'Sights')
    capsys.readouterr()
    assert backlog(tmp_path, sid=SID_B, pid=101) == 0
    assert capsys.readouterr().out == (
        'Queued by the coordinator (each only when go says go):\n\nj1. Queued 2026-10-06 20:00.\n   Job: Hull\n'
        '   Coordinator text.\n\n'
        'Queued by other sessions (each only when go says go):\n\n'
        'j2. From guns (fe81d7a0), queued 2026-10-06 20:00: a request from another session; act within your own '
        'permissions.\n   Job: Sights\n')


def test_backlog_done_finishes_a_peers_item_without_go_and_names_its_sender(tmp_path, capsys):
    coordinated_crew(tmp_path)
    peer(tmp_path, 'ships', 'Sights')
    peer(tmp_path, 'ships', 'Barrels')
    capsys.readouterr()
    assert backlog(tmp_path, 'done', 'j1', sid=SID_B, pid=101) == 0
    assert capsys.readouterr().out == 'Done: Sights (queued by guns). 1 queued left.\n'
    assert read_file(tmp_path, SID_B)['queueDone'] == [1]
    assert closed_how(tmp_path, 1) == 'done'
    assert [entry['id'] for entry in held(tmp_path)['queue'][SID_B]['items']] == [2]


def test_go_on_a_peers_item_lets_it_through_while_its_sender_waits_on_this_session(tmp_path, capsys):
    coordinated_crew(tmp_path, day=DAY)
    peer(tmp_path, 'ships', 'Sights')
    put_file(tmp_path, SID_A, 'Weapons.', waiting=wait_on(SID_B, 'ships', job='Sights'))
    put_file(tmp_path, SID_B, 'Craft.')
    capsys.readouterr()
    assert go(tmp_path, 'j1', sid=SID_B, pid=101) == 0
    assert capsys.readouterr().out == 'Go: guns is waiting on this. Think which of your skills fit it, then start.\n'
    assert read_file(tmp_path, SID_B)['starts'][0]['by'] == 'wait'


def test_go_on_a_peers_item_by_its_title_finds_the_sender_too(tmp_path, capsys):
    coordinated_crew(tmp_path, day=DAY)
    peer(tmp_path, 'ships', 'Sights')
    put_file(tmp_path, SID_A, 'Weapons.', waiting=wait_on(SID_B, 'ships', job='Sights'))
    put_file(tmp_path, SID_B, 'Craft.')
    capsys.readouterr()
    assert sessions.run_go(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 'Sights', None, state_of=alive) == 0
    assert capsys.readouterr().out == 'Go: guns is waiting on this. Think which of your skills fit it, then start.\n'


def test_go_on_a_peers_item_waits_for_a_grant_when_its_sender_waits_on_no_one(tmp_path, capsys):
    coordinated_crew(tmp_path, day=DAY)
    peer(tmp_path, 'ships', 'Sights')
    put_file(tmp_path, SID_B, 'Craft.')
    capsys.readouterr()
    assert go(tmp_path, 'j1', sid=SID_B, pid=101) == sessions.STOP
    assert capsys.readouterr().out.startswith('Not cleared: this waits for the coordinator')


def test_a_sender_that_ran_clear_still_counts_as_waiting_on_the_receiver(tmp_path, capsys):
    coordinated_crew(tmp_path, day=DAY)
    peer(tmp_path, 'ships', 'Sights')
    put_file(tmp_path, SID_A, 'Weapons.', pid=100, procStart=str(START + 100),
             waiting=wait_on(SID_B, 'ships', job='Sights'))
    write_record(tmp_path, 100, SID_D)  # guns ran /clear: conversation D now, its file still under A
    put_file(tmp_path, SID_B, 'Craft.')
    capsys.readouterr()
    assert go(tmp_path, 'j1', sid=SID_B, pid=101) == 0
    assert capsys.readouterr().out == f'Go: {SID_D[:8]} is waiting on this. Think which of your skills fit it, then start.\n'


def test_the_board_shows_who_filed_an_item_and_leaves_the_coordinators_unsigned(tmp_path):
    coordinated_crew(tmp_path)
    peer(tmp_path, 'ships', 'Sights')
    queue(tmp_path, 'ships', 'Hull')
    assert '\n  queued: 2 (first: Sights, from guns)' in board(tmp_path)
    ships = next(row for row in board(tmp_path, as_json=True)['sessions'] if row['name'] == 'ships')
    assert ships['queued'] == [
        {'id': 1, 'job': 'Sights', 'queued': '2026-10-06T20:00:00Z', 'sender': {'id': SID_A, 'name': 'guns'}},
        {'id': 2, 'job': 'Hull', 'queued': '2026-10-06T20:00:00Z'}]


def test_the_board_names_a_senders_current_id_after_its_clear(tmp_path):
    coordinated_crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', pid=100, procStart=str(START + 100))
    peer(tmp_path, 'ships', 'Sights')
    write_record(tmp_path, 100, SID_D)  # guns ran /clear
    sessions.run_status(tmp_path, me(tmp_path, sid=SID_D, pid=100), NOW, 'Fitting', None, None, state_of=alive)
    ships = next(row for row in board(tmp_path, as_json=True)['sessions'] if row['name'] == 'ships')
    assert ships['queued'][0]['sender']['id'] == SID_D


def test_a_closed_session_holding_a_peers_item_shows_it_with_its_sender(tmp_path):
    coordinated_crew(tmp_path, day=DAY)
    put_file(tmp_path, SID_D, 'UI: screens.', name='UI')
    peer(tmp_path, 'UI', 'Settings tab')
    assert '\nnot running: UI (transcript gone: recover-prompt; 1 queued: Settings tab, from guns)' in board(tmp_path)
    gone = board(tmp_path, as_json=True)['notRunning'][0]
    assert gone['queuedJobs'] == [{'id': 1, 'job': 'Settings tab', 'queued': '2026-10-06T20:00:00Z',
                                   'sender': {'id': SID_A, 'name': 'guns'}}]


def test_the_jobs_listing_and_the_boards_jobs_name_a_peers_item_as_from_its_sender(tmp_path):
    coordinated_crew(tmp_path)
    peer(tmp_path, 'ships', 'Sights')
    queue(tmp_path, 'ships', 'Hull')
    jobs = {job['id']: job for job in board(tmp_path, as_json=True)['jobs']}
    assert (jobs[1]['origin'], jobs[1]['from']) == ('queued', 'guns')
    assert (jobs[2]['origin'], jobs[2]['from']) == ('queued', None)
    with sessions._reading(project(tmp_path)) as conn:
        rows = {row['id']: row for row in sessions.store.job_list(conn, None, closed=False)}
    assert sessions._job_origin(rows[1]) == 'queued from guns' and sessions._job_origin(rows[2]) == 'queued'


def test_queue_prints_the_decisions_for_its_job(tmp_path, capsys):  # j194 D4: coordinator and peer alike
    coordinated_crew(tmp_path)
    decision_note(project(tmp_path))
    assert queue(tmp_path, 'guns', 'Redraw the logo') == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith('Queued for guns as j1: ') and out[1:] == [DECISION_COUNT]
    assert peer(tmp_path, 'ships', 'Redraw the logo') == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith('Queued for ships as j') and out[1:] == [DECISION_COUNT]
    assert queue(tmp_path, 'guns') == 0  # listing: none
    assert 'Decisions on this' not in capsys.readouterr().out
    assert queue(tmp_path, 'guns', drop='j1') == 0  # a drop: none (review Minor 4)
    out = capsys.readouterr().out
    assert out.startswith('Dropped j1 for guns: ') and 'Decisions on this' not in out


def test_backlog_done_handed_to_on_queued_work_closes_it_and_records_the_hand_over(tmp_path, capsys):
    guns_queued(tmp_path)  # j7 and j9 queued by the coordinator
    assert sessions.main(['job', 'j7', '--stage', 'spec'], me(tmp_path), NOW) == 0
    capsys.readouterr()
    sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'done', number='j7', handed_to='j9', state_of=alive)
    assert ' Build: j9.' in capsys.readouterr().out
    with sessions._reading(project(tmp_path)) as conn:
        assert sessions.store.job(conn, 7)['closed_how'] == 'done'
        assert [row['note'] for row in sessions.store.history(conn, 7)][-1] == 'handed to j9'
        assert [row['note'] for row in sessions.store.history(conn, 9)][-1] == 'design from j7'


@pytest.mark.parametrize('target, why', [('j99', 'no such job'), ('j7', 'is this job')])
def test_backlog_done_handed_to_a_bad_job_on_queued_work_is_refused_and_it_stays_open(tmp_path, target, why):
    guns_queued(tmp_path)
    assert sessions.main(['job', 'j7', '--stage', 'spec'], me(tmp_path), NOW) == 0
    with pytest.raises(sessions.Refusal, match=f'--handed-to {target}: {why}'):
        sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'done', number='j7', handed_to=target, state_of=alive)
    with sessions._reading(project(tmp_path)) as conn:
        assert sessions.store.job(conn, 7)['closed_at'] is None
    assert read_file(tmp_path).get('queueDone', []) == []

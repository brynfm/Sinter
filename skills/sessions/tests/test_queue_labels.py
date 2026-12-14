"""j478 task 5 (spec P1, P3, R, unlabelled messages): the sender labels every queue and backlog add (--work, --note,
--into jN, or the first word); an unlabelled one is refused and kept as a refused row; a bare job id is refused.
Temp project only."""
import pytest

import sessions
import sessions_ag
import sessions_handover
import sessions_notes_store as notes_store
import sessions_route as route
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, jobs_of, me,
                     message_file, project, put_file, store, use_home, wait_on)
from sessions_base import Refusal

STAMP = '2026-10-06T19:10:00Z'
GUNS, COORDINATOR = (SID_A, 100), (SID_C, 102)  # guns files as a peer; terrain is the coordinator


@pytest.fixture
def crewed(tmp_path):
    """guns (A, 100), ships (B, 101), terrain (C, 102) running; terrain the coordinator."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return tmp_path


def queue(root, session, job, text=None, by=GUNS, **labels):
    sid, pid = by
    return sessions.run_queue(root, me(root, sid=sid, pid=pid), NOW, session, job=job, text=text, state_of=alive,
                              **labels)


def scoped(call):
    """As the command line runs it: one write transaction, a Refusal keeps what was written before it."""
    return sessions._in_scope(call)


def backlog_add(root, sender, job, text='The whole message.', **labels):
    return sessions.run_backlog(root, me(root), NOW, 'add', sender=sender, job=job,
                                text_file=str(message_file(root, text)), state_of=alive, **labels)


def notes_of(root):
    with sessions._reading(project(root)) as conn:
        return [dict(row) for row in conn.execute('SELECT * FROM notes ORDER BY id')] if conn is not None else []


def refused_of(root):
    with sessions._reading(project(root)) as conn:
        return [dict(row) for row in conn.execute('SELECT * FROM refused ORDER BY id')] if conn is not None else []


def key(root, sid):
    with sessions._reading(project(root)) as conn:
        return store.key_of(conn, sid)


def held(root):
    return sessions.load_coordinator(project(root)).data


def own_job(root, sid, title):
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.party(conn, sid, None), title, 'intake', STAMP, 'command', False)


# -- labels file work, a note, or a note on a job -----------------------------------------------------------------

def test_queue_work_flag_files_a_job(crewed, capsys):
    assert queue(crewed, 'ships', 'Fit the gun', work=True) == 0
    out = capsys.readouterr().out
    assert out.startswith('Queued for ships as j1: Fit the gun.')
    assert [(row['id'], row['title'], row['origin']) for row in jobs_of(crewed)] == [(1, 'Fit the gun', 'queued')]
    assert notes_of(crewed) == [] and refused_of(crewed) == []


def test_queue_note_flag_files_a_note_and_prints_note_line(crewed, capsys):
    assert queue(crewed, 'ships', 'The build is green', text='All tests pass.', note=True) == 0
    assert capsys.readouterr().out == 'Filed for ships as note n1: The build is green.\n'
    assert jobs_of(crewed) == []
    [found] = notes_of(crewed)
    assert (found['owner'], found['origin'], found['origin_from'], found['reason'], found['title'], found['text'],
            found['job']) == (key(crewed, SID_B), 'queued', key(crewed, SID_A), 'label', 'The build is green',
                              'All tests pass.', None)


def test_first_word_note_files_a_note_with_word_cut(crewed, capsys):
    assert queue(crewed, 'ships', 'note: the build is green') == 0
    assert capsys.readouterr().out == 'Filed for ships as note n1: the build is green.\n'
    assert [row['title'] for row in notes_of(crewed)] == ['the build is green'] and jobs_of(crewed) == []


def test_first_word_work_files_a_job_with_word_cut(crewed, capsys):
    assert queue(crewed, 'ships', 'Work: Fit the gun') == 0
    assert capsys.readouterr().out.startswith('Queued for ships as j1: Fit the gun.')
    assert [row['title'] for row in jobs_of(crewed)] == ['Fit the gun']


def test_into_lands_note_on_job(crewed, capsys):
    number = own_job(crewed, SID_B, 'Hull plating')
    assert queue(crewed, 'ships', 'Use the thicker plate', into=number) == 0
    assert capsys.readouterr().out == f'Filed for ships as note n1 on j{number}: Use the thicker plate.\n'
    [found] = notes_of(crewed)
    assert (found['job'], found['reason'], found['owner']) == (number, f'into j{number}', key(crewed, SID_B))
    assert [row['id'] for row in jobs_of(crewed)] == [number]


def test_into_by_first_word_lands_note_on_job(crewed, capsys):
    number = own_job(crewed, SID_B, 'Hull plating')
    assert queue(crewed, 'ships', f'Into j{number}: thicker plate') == 0
    assert capsys.readouterr().out == f'Filed for ships as note n1 on j{number}: thicker plate.\n'


def test_into_refused_for_another_owners_job(crewed):
    number = own_job(crewed, SID_C, 'Terrain mesh')
    with pytest.raises(Refusal) as refused:
        queue(crewed, 'ships', 'Use the thicker plate', into=number)
    assert str(refused.value) == f'j{number} is not an open job of ships.'
    assert notes_of(crewed) == [] and refused_of(crewed) == [] and len(jobs_of(crewed)) == 1


def test_into_refused_for_a_closed_job(crewed):
    number = own_job(crewed, SID_B, 'Hull plating')
    with sessions._writing(project(crewed)) as conn:
        store.close_job(conn, number, 'done', STAMP, 'command')
    with pytest.raises(Refusal, match=f'j{number} is not an open job of ships.'):
        queue(crewed, 'ships', 'Use the thicker plate', into=number)
    assert notes_of(crewed) == []


# -- unlabelled: refused and kept ---------------------------------------------------------------------------------

def test_unlabelled_queue_refused_and_recorded(crewed):
    """A Refusal is exit 2 with its line (sessions.main); the command line's exit: the backlog add test below."""
    with pytest.raises(Refusal) as refused:
        scoped(lambda: queue(crewed, 'ships', 'Fit the gun', text='Box reflex.'))
    assert str(refused.value) == route.NO_LABEL
    assert [(row['target'], row['sender'], row['sender_name'], row['title'], row['text'], row['resent'])
            for row in refused_of(crewed)] == [
        (key(crewed, SID_B), key(crewed, SID_A), 'guns', 'Fit the gun', 'Box reflex.', None)]
    assert jobs_of(crewed) == [] and notes_of(crewed) == []


def test_unlabelled_backlog_add_refused_and_recorded(crewed, capsys):
    put_file(crewed, SID_B, 'Ships.', name='ships')  # the command line reads real processes: ships as a closed session
    path = message_file(crewed, 'The whole message.')
    assert sessions.main(['backlog', 'add', '--from', 'ships', '--job', 'Fit the gun', '--text-file', str(path)],
                         {**me(crewed), 'CLAUDE_CONFIG_DIR': str(crewed)}, NOW) == 2
    assert capsys.readouterr().out.strip() == route.NO_LABEL
    assert [(row['target'], row['sender'], row['sender_name'], row['title'], row['text']) for row in
            refused_of(crewed)] == [(key(crewed, SID_A), key(crewed, SID_B), 'ships', 'Fit the gun',
                                     'The whole message.')]
    assert jobs_of(crewed) == []
    assert (crewed / 'scratch' / 'message.md').exists()  # nothing filed: the sender's text file is kept


def test_refused_row_survives_the_refusal(crewed):
    """In the command's one transaction (a Refusal commits what was written before it) and in a direct call."""
    with pytest.raises(Refusal, match='no label'):
        scoped(lambda: queue(crewed, 'ships', 'Fit the gun', text='Box reflex.'))
    assert [row['title'] for row in refused_of(crewed)] == ['Fit the gun']
    with pytest.raises(Refusal, match='no label'):
        queue(crewed, 'ships', 'Paint the hull')
    assert [row['title'] for row in refused_of(crewed)] == ['Fit the gun', 'Paint the hull']
    assert jobs_of(crewed) == [] and 'queueLast' not in held(crewed)


def test_labelled_resend_marks_refused_row_resent(crewed, capsys):
    with pytest.raises(Refusal):
        queue(crewed, 'ships', 'Fit the gun', text='Box reflex.')
    assert queue(crewed, 'ships', 'Fit the gun', text='Box reflex.', work=True) == 0
    [row] = refused_of(crewed)
    assert (row['resent'], row['resent_kind']) == (1, 'job')
    with pytest.raises(Refusal):
        queue(crewed, 'ships', 'Status', text='All green.')
    assert queue(crewed, 'ships', 'Note: Status', text='All green.') == 0
    assert [(row['resent'], row['resent_kind']) for row in refused_of(crewed)] == [(1, 'job'), (1, 'note')]


def test_resend_with_other_text_or_other_sender_marks_nothing(crewed):
    with pytest.raises(Refusal):
        queue(crewed, 'ships', 'Fit the gun', text='Box reflex.')
    assert queue(crewed, 'ships', 'Fit the gun', text='Iron sights.', work=True) == 0
    assert queue(crewed, 'ships', 'Fit the gun', text='Box reflex.', work=True, by=COORDINATOR) == 0  # other sender
    assert [row['resent'] for row in refused_of(crewed)] == [None]


def test_mod_shape_resend_marks_resent(crewed):
    """The mod's cold filing: the title is the message's first line and the text the whole message."""
    with pytest.raises(Refusal):
        queue(crewed, 'ships', 'Fit the gun', text='Fit the gun\nBox reflex first.')
    assert queue(crewed, 'ships', 'Work: Fit the gun', text='Work: Fit the gun\nBox reflex first.') == 0
    [row] = refused_of(crewed)
    assert (row['resent'], row['resent_kind']) == (1, 'job')
    assert [row['title'] for row in jobs_of(crewed)] == ['Fit the gun']


def test_empty_title_after_the_label_is_refused_and_nothing_recorded(crewed):
    for title in ('Work:', 'note:  ', 'Into j3:'):
        with pytest.raises(Refusal, match='^Not filed: empty title after the label.$'):
            queue(crewed, 'ships', title)
    assert refused_of(crewed) == [] and notes_of(crewed) == [] and jobs_of(crewed) == []


def test_flag_and_first_word_disagree_refused_nothing_recorded(crewed):
    with pytest.raises(Refusal, match='disagree'):
        queue(crewed, 'ships', 'Note: Fit the gun', work=True)
    assert refused_of(crewed) == [] and notes_of(crewed) == [] and jobs_of(crewed) == []


# -- the coordinator's queue and backlog add ------------------------------------------------------------------------

def test_coordinator_note_reserves_no_queue_id(crewed, capsys):
    assert queue(crewed, 'guns', 'The day is open', note=True, by=COORDINATOR) == 0
    assert capsys.readouterr().out == 'Filed for guns as note n1: The day is open.\n'
    assert 'queueLast' not in held(crewed) and 'queue' not in held(crewed)
    assert jobs_of(crewed) == []
    [found] = notes_of(crewed)
    assert (found['owner'], found['origin'], found['reason']) == (key(crewed, SID_A), 'queued', 'label')
    assert queue(crewed, 'guns', 'Sights', work=True, by=COORDINATOR) == 0
    assert held(crewed)['queueLast'] == 1


def test_coordinator_unlabelled_refused_and_recorded(crewed):
    with pytest.raises(Refusal, match='no label'):
        queue(crewed, 'guns', 'Sights', by=COORDINATOR)
    assert 'queueLast' not in held(crewed)
    assert [(row['target'], row['sender']) for row in refused_of(crewed)] == [(key(crewed, SID_A),
                                                                              key(crewed, SID_C))]


def test_backlog_add_note_appends_no_payload_entry(crewed, capsys):
    put_file(crewed, SID_A, 'Guns.')
    assert backlog_add(crewed, 'ships', 'Hull is grey', 'FYI.', note=True) == 0
    assert capsys.readouterr().out == 'Filed for guns as note n1: Hull is grey.\n'
    assert sessions.load_session_files(project(crewed))[SID_A].backlog == ()
    assert jobs_of(crewed) == []
    [found] = notes_of(crewed)
    assert (found['owner'], found['origin'], found['origin_from'], found['origin_name']) == (
        key(crewed, SID_A), 'handover', key(crewed, SID_B), 'ships')


def test_backlog_add_work_records_a_job(crewed, capsys):
    assert backlog_add(crewed, 'ships', 'Work: Fit the gun') == 0
    assert capsys.readouterr().out.startswith('Recorded as j1: Fit the gun (from ships).')
    assert [row['title'] for row in jobs_of(crewed)] == ['Fit the gun']


def test_backlog_add_of_a_job_part_needs_no_label(crewed, capsys):
    number = own_job(crewed, SID_B, 'Hull plating')
    assert backlog_add(crewed, 'ships', f'j{number}') == 0
    assert 'part of j' in capsys.readouterr().out and refused_of(crewed) == []


# -- warnings -------------------------------------------------------------------------------------------------------

def test_warning_printed_and_filed_as_labelled(crewed, capsys):
    assert queue(crewed, 'ships', 'FYI the build is green', work=True) == 0
    assert capsys.readouterr().out.splitlines() == [
        'Queued for ships as j1: FYI the build is green. It is in its backlog, from you; nothing was sent to wake it.',
        'Filed as work j1; it reads like a note (fyi). If it is: sessions.py relabel j1 --note.']
    assert [row['origin'] for row in jobs_of(crewed)] == ['queued']


def test_add_on_warning_names_the_targets_open_job(crewed, capsys):
    number = own_job(crewed, SID_B, 'Hull plating')
    assert queue(crewed, 'ships', f'Thicker plate, add to j{number}', note=True) == 0
    assert capsys.readouterr().out.splitlines() == [
        f'Filed for ships as note n1: Thicker plate, add to j{number}.',
        f'Filed as note n1; it names j{number}: if it belongs there, sessions.py relabel n1 --into j{number}.']


def test_unlabelled_files_as_work_with_a_warning_when_the_switch_is_off(crewed, capsys, monkeypatch):
    monkeypatch.setattr(route, 'REFUSE_UNLABELLED', False)
    assert queue(crewed, 'ships', 'Fit the gun') == 0
    assert capsys.readouterr().out.splitlines()[1] == route.unlabelled_warning('j1')
    assert refused_of(crewed) == []


# -- bare job reference (P3) ----------------------------------------------------------------------------------------

@pytest.mark.parametrize('title', ['j264', 'close j264', 'Cancel  J264', 'drop j264', 'Work: close j264'])
def test_bare_job_id_queue_refused(crewed, title):
    with pytest.raises(Refusal) as refused:  # a Refusal: exit 2 (sessions.main)
        scoped(lambda: queue(crewed, 'ships', title))
    assert str(refused.value) == route.bare_reference_line(264)
    assert refused_of(crewed) == [] and jobs_of(crewed) == [] and notes_of(crewed) == []


def test_close_with_more_words_is_work(crewed):
    assert queue(crewed, 'ships', 'Work: close j264 after the tests pass') == 0
    assert len(jobs_of(crewed)) == 1


# -- who may get a note -------------------------------------------------------------------------------------------

AG_NAME = 'antigravity:orchestrator'
AG_CHAT = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'


def test_outside_row_note_refused_work_filed(crewed, monkeypatch, capsys):
    use_home(monkeypatch, crewed / 'home')
    with sessions._writing(project(crewed)) as conn:
        store.add_external(conn, AG_NAME, STAMP)
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', crewed / 'missing' / 'ag-command.json')
    given = {'CLAUDE_CONFIG_DIR': str(crewed / 'config'), 'ANTIGRAVITY_CONVERSATION_ID': AG_CHAT}
    assert sessions.main(['ag', 'join', '--role', 'orchestrator'], given, NOW) == 0
    capsys.readouterr()
    env = {**me(crewed), 'SINTER_AG_STATE': str(crewed / 'ag-state')}
    for labels in ({'note': True}, {'into': 1}):
        with pytest.raises(Refusal, match=f'^Not filed: {AG_NAME} is an outside session and reads work only'):
            sessions.run_queue(crewed, env, NOW, AG_NAME, job='Status', state_of=alive, **labels)
    assert notes_of(crewed) == [] and refused_of(crewed) == []
    assert sessions.run_queue(crewed, env, NOW, AG_NAME, job='Fit the gun', work=True, state_of=alive) == 0
    assert [row['title'] for row in jobs_of(crewed)] == ['Fit the gun']


def test_waiting_sender_note_refused(crewed):
    put_file(crewed, SID_A, 'Guns.', waiting=wait_on(SID_B, 'ships'))
    with pytest.raises(Refusal, match='^Not filed: you are waiting on ships, and its answer comes as work. '
                                      'Resend as --work.$'):
        queue(crewed, 'ships', 'Status', note=True)
    assert notes_of(crewed) == []
    assert queue(crewed, 'ships', 'Fit the gun', work=True) == 0


def test_backlog_add_from_a_sender_waiting_on_me_note_refused(crewed):
    put_file(crewed, SID_B, 'Ships.', waiting=wait_on(SID_A, 'guns'))
    with pytest.raises(Refusal, match='you are waiting on guns'):
        backlog_add(crewed, 'ships', 'Status', note=True)
    assert notes_of(crewed) == []


# -- paths that never carry a label (spec R) ----------------------------------------------------------------------

def test_end_waits_on_follow_up_notice_still_a_job(crewed):
    with sessions._writing(project(crewed)) as conn:
        waiter = store.party(conn, SID_A, 'guns')
        conn.execute("INSERT INTO waits (session, on_id, on_name, job, then_text, since) VALUES (?, 'pi-x', "
                     "'pi:x', 'j12 done', 'Test it', ?)", (waiter, STAMP))
        assert sessions_handover.end_waits_on(conn, 'pi-x', 'pi:x', 3, STAMP) == [waiter]
    assert [(row['title'], row['origin']) for row in jobs_of(crewed)] == [('follow up: j12 done', 'queued')]
    assert refused_of(crewed) == [] and notes_of(crewed) == []


def test_external_filing_stays_uncleared_job(crewed):
    with sessions._writing(project(crewed)) as conn:
        number = store.file_external(conn, store.party(conn, SID_A, 'guns'), 'pi:scout', 'Look around', 'x.', STAMP)
    [row] = jobs_of(crewed)
    assert (row['id'], row['origin'], row['cleared_at']) == (number, 'external', None)
    assert refused_of(crewed) == [] and notes_of(crewed) == []


def test_job_new_and_go_need_no_label(crewed, capsys):
    env = {**me(crewed), 'CLAUDE_CONFIG_DIR': str(crewed)}
    assert sessions.main(['job', 'new', 'Fit the gun'], env, NOW) == 0
    sessions.main(['go', '--task', 'Paint the hull'], env, NOW)
    assert 'no label' not in capsys.readouterr().out
    assert [row['title'] for row in jobs_of(crewed)][:1] == ['Fit the gun']
    assert refused_of(crewed) == []


# -- the store's side -----------------------------------------------------------------------------------------------

def test_set_resent_names_the_kind(crewed):
    with sessions._writing(project(crewed)) as conn:
        target = store.party(conn, SID_A, 'guns')
        number = notes_store.add_refused(conn, target, None, 'x', 'T', 'X.', STAMP)
        notes_store.set_resent(conn, number, 4, 'note')
    assert [(row['resent'], row['resent_kind']) for row in refused_of(crewed)] == [(4, 'note')]


def test_a_note_with_a_project_is_refused_nothing_recorded(crewed):
    with sessions._writing(project(crewed)) as conn:
        conn.execute("INSERT INTO projects (name, start, created_at) VALUES ('Hull', '2026-10-01', ?)", (STAMP,))
    with pytest.raises(Refusal, match='a note takes neither'):
        sessions.run_queue(crewed, me(crewed), NOW, 'ships', job='Status', note=True, project='p1', state_of=alive)
    assert notes_of(crewed) == [] and refused_of(crewed) == []


def test_label_flags_parse_and_exclude_each_other():
    parser = sessions.build_parser()
    assert parser.parse_args(['queue', 'ships', '--job', 'x', '--into', 'j12']).into == 12
    assert parser.parse_args(['backlog', 'add', '--from', 's', '--job', 'x', '--text', 'a', '--note']).note is True
    for argv in (['queue', 'ships', '--job', 'x', '--work', '--note'], ['queue', 'ships', '--job', 'x', '--into', 'q1']):
        with pytest.raises(SystemExit) as stopped:
            parser.parse_args(argv)
        assert stopped.value.code == 2


# -- refused before any row is made; flags where they mean nothing (ledger M-T5-1, M-T5-4) ------------------------------

def session_rows(root):
    with sessions._reading(project(root)) as conn:
        return conn.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] if conn is not None else 0


def test_label_refusal_adds_no_identity_row(crewed):
    before = session_rows(crewed)
    with pytest.raises(Refusal, match='empty title after the label'):
        scoped(lambda: backlog_add(crewed, 'ships', 'Note: '))
    assert session_rows(crewed) == before


@pytest.mark.parametrize('labels', [{'work': True}, {'note': True}, {'into': 1}])
def test_label_flag_with_queue_drop_refused(crewed, labels):
    assert queue(crewed, 'guns', 'Sights', work=True, by=COORDINATOR) == 0
    with pytest.raises(Refusal, match='--drop takes nothing else'):
        sessions.run_queue(crewed, me(crewed, sid=SID_C, pid=102), NOW, 'guns', drop='j1', state_of=alive, **labels)
    assert [row['closed_at'] for row in jobs_of(crewed)] == [None]


@pytest.mark.parametrize('labels', [{'work': True}, {'note': True}, {'into': 1}])
def test_label_flag_with_backlog_add_job_part_refused(crewed, labels):
    with sessions._writing(project(crewed)) as conn:
        theirs = store.new_job(conn, store.party(conn, SID_B, None), 'Ships own job', 'intake', STAMP, 'command',
                               False)
    with pytest.raises(Refusal, match='--job j<id> takes part of an existing job: leave --work, --note and --into off'):
        backlog_add(crewed, 'ships', f'j{theirs}', **labels)
    assert [row['id'] for row in jobs_of(crewed)] == [theirs]


# -- the coordinator's branch: resend marking and warnings (ledger M-T5-6) ---------------------------------------------

def test_coordinator_labelled_resend_marks_refused_row_resent(crewed, capsys):
    with pytest.raises(Refusal):
        queue(crewed, 'guns', 'Sights', text='Iron ones.', by=COORDINATOR)
    assert queue(crewed, 'guns', 'Sights', text='Iron ones.', work=True, by=COORDINATOR) == 0
    [row] = refused_of(crewed)
    assert (row['resent'], row['resent_kind']) == (1, 'job')


def test_coordinator_work_filing_warns(crewed, capsys):
    assert queue(crewed, 'guns', 'FYI the build is green', work=True, by=COORDINATOR) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        'Filed as work j1; it reads like a note (fyi). If it is: sessions.py relabel j1 --note.')


@pytest.mark.parametrize('labels', [{'work': True}, {'note': True}, {'into': 1}])
def test_label_flag_with_queue_listing_refused(crewed, capsys, labels):
    """Re-review B3: listing a queue takes no label flag."""
    with pytest.raises(Refusal, match='A label flag goes with --job'):
        sessions.run_queue(crewed, me(crewed, sid=SID_C, pid=102), NOW, 'guns', state_of=alive, **labels)

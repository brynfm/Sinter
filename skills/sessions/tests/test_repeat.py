"""j478 task 6 (spec P2.1, P2.4): a backlog copy from the same sender is caught exactly (nothing filed, or a note on
the existing job); a similar-titled new work job is filed and flagged a possible repeat (a link row), the sender is
told, the receiver sees it and clears it with `job jN --not-repeat`. Nothing merges or closes by itself. Temp project
only."""
import sqlite3

import pytest

import sessions
import sessions_notes_store as notes_store
import sessions_repeat as repeat
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, jobs_of, me,
                     message_file, project, put_file, store)
from sessions_base import Refusal

STAMP = '2026-10-06T19:10:00Z'
GUNS, SHIPS, COORDINATOR = (SID_A, 100), (SID_B, 101), (SID_C, 102)  # terrain is the coordinator
HULL = 'Fit the gun to the hull'
LIKE_HULL = 'Fit the big gun to hull'  # Jaccard 5/6 to HULL


@pytest.fixture
def crewed(tmp_path):
    """guns (A, 100), ships (B, 101), terrain (C, 102) running; terrain the coordinator."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return tmp_path


def queue(root, session, job, text=None, by=SHIPS, **labels):
    sid, pid = by
    labels = {'work': True, **labels}
    return sessions.run_queue(root, me(root, sid=sid, pid=pid), NOW, session, job=job, text=text, state_of=alive,
                              **labels)


def backlog_add(root, sender, job, text='The whole message.'):
    return sessions.run_backlog(root, me(root), NOW, 'add', sender=sender, job=job,
                                text_file=str(message_file(root, text)), state_of=alive, work=True)


def job_new(root, title, by=GUNS):
    sid, pid = by
    return sessions.run_job(root, me(root, sid=sid, pid=pid), NOW, ['new', title], state_of=alive)


def key(root, sid):
    with sessions._reading(project(root)) as conn:
        return store.key_of(conn, sid)


def links_of(root):
    with sessions._reading(project(root)) as conn:
        return [dict(row) for row in conn.execute('SELECT * FROM job_links ORDER BY rowid')]


def notes_of(root):
    with sessions._reading(project(root)) as conn:
        return [dict(row) for row in conn.execute('SELECT * FROM notes ORDER BY id')]


def history_of(root, number):
    with sessions._reading(project(root)) as conn:
        return [(row['stage'], row['by'], row['note']) for row in store.history(conn, number)]


def own_job(root, sid, title):
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.party(conn, sid, None), title, 'intake', STAMP, 'command', False)


# -- the backlog copy: exact, same sender ---------------------------------------------------------------------------

def test_backlog_add_copy_equal_title_files_nothing(crewed, capsys):
    assert backlog_add(crewed, 'ships', 'Fit the gun', 'First wording.') == 0
    capsys.readouterr()
    path = message_file(crewed, 'First wording.')
    assert sessions.run_backlog(crewed, me(crewed), NOW, 'add', sender='ships', job='Work: Fit  the gun',
                                text_file=str(path), state_of=alive) == 0
    assert capsys.readouterr().out == 'Already j1 from ships: nothing new filed.\n'
    assert [row['id'] for row in jobs_of(crewed)] == [1] and notes_of(crewed) == [] and links_of(crewed) == []
    assert len(sessions.load_session_files(project(crewed))[SID_A].backlog) == 1
    assert not path.exists()  # the sender's text file goes as when filed


def test_backlog_add_copy_equal_text_is_note_on_job(crewed, capsys):
    assert backlog_add(crewed, 'ships', 'Fit the gun', 'The very same text.') == 0
    capsys.readouterr()
    assert backlog_add(crewed, 'ships', 'Gun fitting again', 'The very same text.') == 0
    out = capsys.readouterr().out
    assert out == 'Same text as j1 from ships: filed as note n1 on j1, nothing new filed.\n'
    assert [row['id'] for row in jobs_of(crewed)] == [1]
    [found] = notes_of(crewed)
    assert (found['job'], found['reason'], found['owner'], found['origin'], found['origin_from'], found['title'],
            found['text']) == (1, 'copy of j1', key(crewed, SID_A), 'handover', key(crewed, SID_B),
                               'Gun fitting again', 'The very same text.')
    assert links_of(crewed) == []


def test_backlog_add_copy_of_open_queued_job_files_nothing(crewed, capsys):
    assert queue(crewed, 'guns', 'Fit the gun', text='Box reflex.') == 0  # ships files it for guns
    capsys.readouterr()
    assert backlog_add(crewed, 'ships', 'Fit the gun', 'Box reflex.') == 0
    assert capsys.readouterr().out == 'Already j1 from ships: nothing new filed.\n'
    assert [row['id'] for row in jobs_of(crewed)] == [1] and notes_of(crewed) == []


def test_backlog_add_other_sender_same_title_files(crewed, capsys):
    assert queue(crewed, 'guns', 'Fit the gun', text='Box reflex.') == 0  # from ships
    capsys.readouterr()
    put_file(crewed, SID_C, 'Terrain.', name='terrain')
    assert backlog_add(crewed, 'terrain', 'Fit the gun', 'Terrain wants it.') == 0
    out = capsys.readouterr().out
    assert out.startswith('Recorded as j2: Fit the gun (from terrain).')
    assert 'j2 may repeat j1 "Fit the gun".' in out  # not a copy (another sender), so filed and flagged
    assert [row['id'] for row in jobs_of(crewed)] == [1, 2]


def test_a_closed_job_is_no_copy(crewed, capsys):
    assert backlog_add(crewed, 'ships', 'Fit the gun', 'Same.') == 0
    with sessions._writing(project(crewed)) as conn:
        store.close_job(conn, 1, 'done', STAMP, 'command')
    capsys.readouterr()
    assert backlog_add(crewed, 'ships', 'Fit the gun', 'Same.') == 0
    assert capsys.readouterr().out.startswith('Recorded as j2: Fit the gun')


# -- the possible-repeat flag ---------------------------------------------------------------------------------------

@pytest.mark.parametrize('by', [SHIPS, COORDINATOR], ids=['peer', 'coordinator'])
def test_queue_similar_title_flags_and_tells_sender(crewed, capsys, by):
    first = own_job(crewed, SID_A, HULL)
    assert queue(crewed, 'guns', LIKE_HULL, by=by) == 0
    out = capsys.readouterr().out
    assert f'j{first + 1} may repeat j{first} "{HULL}".' in out.splitlines()
    [link] = links_of(crewed)
    assert (link['job'], link['other'], link['kind'], link['by']) == (first + 1, first, 'possible_repeat',
                                                                      key(crewed, by[0]))
    assert [row['closed_at'] for row in jobs_of(crewed)] == [None, None]  # filed, never merged


def test_a_dissimilar_title_is_not_flagged(crewed, capsys):
    own_job(crewed, SID_A, HULL)
    assert queue(crewed, 'guns', 'Paint the rudder green') == 0
    assert 'may repeat' not in capsys.readouterr().out and links_of(crewed) == []


def test_the_most_similar_job_is_the_one_named(crewed, capsys):
    own_job(crewed, SID_A, 'Fit the gun')
    best = own_job(crewed, SID_A, HULL)
    assert queue(crewed, 'guns', LIKE_HULL) == 0
    assert f'may repeat j{best} ' in capsys.readouterr().out
    assert [(row['job'], row['other']) for row in links_of(crewed)] == [(3, best)]


def test_another_sessions_job_is_not_compared(crewed, capsys):
    own_job(crewed, SID_B, HULL)  # ships' own job, not guns'
    assert queue(crewed, 'guns', LIKE_HULL) == 0
    assert 'may repeat' not in capsys.readouterr().out and links_of(crewed) == []


def test_backlog_add_and_job_new_flag(crewed, capsys):
    first = own_job(crewed, SID_A, HULL)
    assert backlog_add(crewed, 'ships', LIKE_HULL, 'Hand-over.') == 0
    out = capsys.readouterr().out
    assert f'j{first + 1} may repeat j{first} "{HULL}".' in out.splitlines()
    assert job_new(crewed, 'Fit the gun to the hull today') == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == f'j{first + 2} is your current job: Fit the gun to the hull today.'
    assert f'j{first + 2} may repeat j{first} "{HULL}".' in out.splitlines()
    assert [(row['job'], row['other'], row['kind']) for row in links_of(crewed)] == [
        (first + 1, first, 'possible_repeat'), (first + 2, first, 'possible_repeat')]


def test_job_new_reuse_not_flagged(crewed, capsys):
    own_job(crewed, SID_A, HULL)
    assert job_new(crewed, HULL) == 0  # a listed job of that title: current, no twin
    assert capsys.readouterr().out == f'j1 is your current job: {HULL}.\n'
    assert links_of(crewed) == [] and len(jobs_of(crewed)) == 1


def test_flag_repeat_skips_the_job_just_made(crewed):
    number = own_job(crewed, SID_A, HULL)
    with sessions._writing(project(crewed)) as conn:
        assert repeat.flag_repeat(conn, number, [key(crewed, SID_A)], STAMP, None) is None
    assert links_of(crewed) == []


# -- the receiver sees it, judges it ----------------------------------------------------------------------------------

def flagged(root):
    own_job(root, SID_A, HULL)
    assert queue(root, 'guns', LIKE_HULL) == 0  # j2 may repeat j1


def test_jobs_and_job_show_may_repeat(crewed, capsys):
    flagged(crewed)
    capsys.readouterr()
    assert sessions.run_jobs(crewed, me(crewed), NOW) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [('may repeat j1' in line) for line in lines] == [False, True]
    assert sessions.run_job(crewed, me(crewed), NOW, ['j2']) == 0
    assert 'may repeat j1' in capsys.readouterr().out
    assert sessions.run_job(crewed, me(crewed), NOW, ['j1']) == 0
    assert 'may repeat' not in capsys.readouterr().out


def test_not_repeat_clears_flag_with_history(crewed, capsys):
    flagged(crewed)
    capsys.readouterr()
    assert sessions.run_job(crewed, me(crewed), NOW, ['j2'], not_repeat=True) == 0
    assert capsys.readouterr().out == 'j2 is not a repeat of j1: flag cleared.\n'
    assert [row['kind'] for row in links_of(crewed)] == ['possible_repeat', 'not_repeat']
    assert history_of(crewed, 2)[-1] == ('intake', 'session', 'not a repeat of j1')
    with sessions._reading(project(crewed)) as conn:
        assert notes_store.repeats_of(conn, 2) == []
    assert sessions.run_jobs(crewed, me(crewed), NOW) == 0
    assert 'may repeat' not in capsys.readouterr().out
    with pytest.raises(Refusal, match='j2 is not flagged as a possible repeat'):
        sessions.run_job(crewed, me(crewed), NOW, ['j2'], not_repeat=True)  # nothing live to clear
    assert [row['closed_at'] for row in jobs_of(crewed)] == [None, None]


def test_not_repeat_is_one_change_at_a_time(crewed):
    flagged(crewed)
    with pytest.raises(Refusal, match='One change at a time'):
        sessions.run_job(crewed, me(crewed), NOW, ['j2'], stage='build', not_repeat=True)
    assert [row['kind'] for row in links_of(crewed)] == ['possible_repeat']


def test_not_repeat_on_the_current_job(crewed):
    flagged(crewed)
    with sessions._writing(project(crewed)) as conn:
        store.make_current(conn, 2, STAMP)
    assert sessions.run_job(crewed, me(crewed), NOW, [], not_repeat=True) == 0
    assert [row['kind'] for row in links_of(crewed)] == ['possible_repeat', 'not_repeat']


def test_not_repeat_refused_for_non_owner(crewed):
    flagged(crewed)
    with pytest.raises(Refusal, match='j2 is not an open job of yours'):
        sessions.run_job(crewed, me(crewed, SID_B, 101), NOW, ['j2'], not_repeat=True)
    with sessions._writing(project(crewed)) as conn, pytest.raises(Refusal, match='not a job of yours'):
        repeat.clear_repeat(conn, 2, STAMP, key(crewed, SID_B))  # the function holds the owner rule itself
    assert [row['kind'] for row in links_of(crewed)] == ['possible_repeat']
    assert history_of(crewed, 2) == [('intake', 'command', 'new')]


def test_not_repeat_history_error_is_the_stores(crewed, monkeypatch):
    # Ledger M-T6-8: the history write's sqlite error comes out classified, as its neighbours' (not a raw traceback)
    flagged(crewed)

    def read_only(*_):
        raise sqlite3.OperationalError('attempt to write a readonly database')
    monkeypatch.setattr(store, '_history', read_only)
    with sessions._writing(project(crewed)) as conn, pytest.raises(store.StoreReadOnly):
        repeat.clear_repeat(conn, 2, STAMP, key(crewed, SID_A))


def test_flag_never_merges_or_closes(crewed):
    flagged(crewed)
    rows = jobs_of(crewed)
    assert [(row['owner'], row['closed_at'], row['closed_how']) for row in rows] == [
        (key(crewed, SID_A), None, None)] * 2
    assert history_of(crewed, 1) == [('intake', 'command', 'new')]
    assert history_of(crewed, 2) == [('intake', 'command', 'new')]


def test_not_repeat_on_the_command_line(crewed, capsys):
    flagged(crewed)
    capsys.readouterr()
    assert sessions.main(['job', 'j2', '--not-repeat'], me(crewed), NOW) == 0
    assert capsys.readouterr().out == 'j2 is not a repeat of j1: flag cleared.\n'
    assert sessions.main(['job', 'j2', '--not-repeat'], me(crewed), NOW) == 2  # nothing live: refused


def test_the_flag_shows_only_while_the_earlier_job_is_open(crewed, capsys):
    flagged(crewed)
    with sessions._writing(project(crewed)) as conn:
        store.close_job(conn, 1, 'done', STAMP, 'command')
    capsys.readouterr()
    assert sessions.run_jobs(crewed, me(crewed), NOW) == 0
    assert 'may repeat' not in capsys.readouterr().out
    assert sessions.run_job(crewed, me(crewed), NOW, ['j2']) == 0
    assert 'may repeat' not in capsys.readouterr().out
    with sessions._writing(project(crewed)) as conn:
        store.reopen_job(conn, 1, STAMP, 'session')
    assert sessions.run_job(crewed, me(crewed), NOW, ['j2']) == 0
    assert 'may repeat j1' in capsys.readouterr().out


def test_a_note_filing_is_never_flagged(crewed, capsys):
    own_job(crewed, SID_A, HULL)
    assert queue(crewed, 'guns', LIKE_HULL, work=False, note=True) == 0
    assert 'may repeat' not in capsys.readouterr().out
    assert links_of(crewed) == [] and len(notes_of(crewed)) == 1


def test_a_flag_with_no_sender_row_records_a_none_by(crewed):
    first = own_job(crewed, SID_A, HULL)
    second = own_job(crewed, SID_A, LIKE_HULL)
    with sessions._writing(project(crewed)) as conn:
        said = repeat.flag_repeat(conn, second, [key(crewed, SID_A)], STAMP, None)
    assert said == f'j{second} may repeat j{first} "{HULL}".'
    assert [(row['job'], row['other'], row['by']) for row in links_of(crewed)] == [(second, first, None)]


# -- a backlog copy never drops differing text (owner rule: nothing from a real discussion is lost) ----------------

def test_backlog_add_copy_equal_title_differing_text_is_note_on_job(crewed, capsys):
    assert backlog_add(crewed, 'ships', 'Fit the gun', 'First wording.') == 0
    capsys.readouterr()
    assert backlog_add(crewed, 'ships', 'Fit the gun', 'A second, different message.') == 0
    assert capsys.readouterr().out == 'Filed for guns as note n1 on j1: Fit the gun.\n'
    assert [row['id'] for row in jobs_of(crewed)] == [1] and links_of(crewed) == []
    [found] = notes_of(crewed)
    assert (found['job'], found['reason'], found['title'], found['text'], found['origin_from']) == (
        1, 'copy of j1', 'Fit the gun', 'A second, different message.', key(crewed, SID_B))
    assert len(sessions.load_session_files(project(crewed))[SID_A].backlog) == 1


def test_backlog_add_copy_equal_title_empty_text_files_nothing(crewed, capsys):
    assert backlog_add(crewed, 'ships', 'Fit the gun', 'First wording.') == 0
    capsys.readouterr()
    assert backlog_add(crewed, 'ships', 'Fit the gun', '') == 0
    assert capsys.readouterr().out == 'Already j1 from ships: nothing new filed.\n'
    assert notes_of(crewed) == []

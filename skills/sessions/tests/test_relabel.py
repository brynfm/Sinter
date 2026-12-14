"""j478 task 8 (spec P1 Relabel): `relabel j<N>|n<N> --work|--note|--into j<M>` moves a message between job and note
in one step, text kept; who may: the owner always, the sender and the coordinator only while untouched; the owner told
when another relabels; `job jN reopen` undoes a work -> note relabel and marks that note read. Temp project only."""
from datetime import timedelta

import pytest

import sessions
import sessions_coordination
import sessions_notes_store as notes_store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, jsonl, me,
                     project, store, title, write_record, write_transcript)
from sessions_base import CUT_REST, Refusal, TEXT_MAX

GUNS, SHIPS, TERRAIN, UI = (SID_A, 100), (SID_B, 101), (SID_C, 102), (SID_D, 103)  # terrain is the coordinator
STAMP = '2026-10-06T19:10:00Z'


@pytest.fixture
def crewed(tmp_path):
    """guns (A, 100), ships (B, 101), terrain (C, 102) running; terrain the coordinator."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return tmp_path


def env(root, by):
    sid, pid = by
    return me(root, sid=sid, pid=pid)


def queue(root, session, job, text='', by=GUNS, **labels):
    return sessions.run_queue(root, env(root, by), NOW, session, job=job, text=text, state_of=alive, **labels)


def relabel(root, handle, by=SHIPS, work=False, note=False, into=None):
    return sessions.run_relabel(root, env(root, by), NOW, handle, work, note, into, state_of=alive)


def reopen(root, number, by=SHIPS):
    return sessions.run_job(root, env(root, by), NOW, [f'j{number}', 'reopen'], state_of=alive)


def key(root, sid):
    with sessions._reading(project(root)) as conn:
        return store.key_of(conn, sid)


def job_row(root, number):
    with sessions._reading(project(root)) as conn:
        return dict(store.job(conn, number))


def job_notes(root, number):
    with sessions._reading(project(root)) as conn:
        return [row['note'] for row in store.history(conn, number)]


def note_rows(root):
    with sessions._reading(project(root)) as conn:
        return [dict(row) for row in conn.execute('SELECT * FROM notes ORDER BY id')]


def job_count(root):
    with sessions._reading(project(root)) as conn:
        return conn.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]


def own_job(root, sid, job_title):
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.party(conn, sid, None), job_title, 'intake', STAMP, 'command', False)


def queued_job(root, capsys, job_title, text='', by=GUNS):
    """Work queued for ships by `by`; its number."""
    capsys.readouterr()
    assert queue(root, 'ships', job_title, text=text, by=by, work=True) == 0
    line = capsys.readouterr().out.split(' as j', 1)[1]
    return int(line.split(':', 1)[0])


def queued_note(root, capsys, note_title, text='', by=GUNS):
    """A note filed for ships by `by`; its number."""
    capsys.readouterr()
    assert queue(root, 'ships', note_title, text=text, by=by, note=True) == 0
    line = capsys.readouterr().out.split(' as note n', 1)[1]
    return int(line.split(':', 1)[0])


def fourth(root):
    """UI (D, 103) running: neither owner, sender nor coordinator."""
    write_record(root, 103, SID_D, status='idle')
    write_transcript(root, SID_D, jsonl(title(SID_D, 'ui')))


# -- note -> work, work -> note, into --------------------------------------------------------------------------------

def test_relabel_note_to_work_makes_job_once(crewed, capsys):
    number = queued_note(crewed, capsys, 'Docs moved', 'See the new folder.')
    before = job_count(crewed)
    assert relabel(crewed, f'n{number}', work=True) == 0
    made = before + 1
    assert capsys.readouterr().out == f'Relabelled n{number} as work j{made}.\n'
    found = job_row(crewed, made)
    assert (found['title'], found['text'], found['owner'], found['closed_at']) == (
        'Docs moved', 'See the new folder.', key(crewed, SID_B), None)
    assert (found['origin'], found['origin_from'], found['origin_name']) == ('queued', key(crewed, SID_A), 'guns')
    assert f'from note n{number}' in job_notes(crewed, made)
    assert note_rows(crewed)[0]['promoted'] == made
    with pytest.raises(Refusal, match=f'n{number} was made j{made}'):
        relabel(crewed, f'n{number}', work=True)
    assert job_count(crewed) == made


def test_relabel_work_to_note_closes_dropped(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock', 'Two berths.')
    assert relabel(crewed, f'j{number}', note=True) == 0
    assert capsys.readouterr().out == f'Relabelled j{number} as note n1.\n'
    made = note_rows(crewed)[0]
    assert (made['title'], made['text'], made['reason'], made['owner'], made['job']) == (
        'Build the dock', 'Two berths.', 'relabelled', key(crewed, SID_B), None)
    assert (made['origin_from'], made['origin_name']) == (key(crewed, SID_A), 'guns')
    closed = job_row(crewed, number)
    assert closed['closed_how'] == 'dropped' and job_notes(crewed, number)[-1] == 'relabelled as note n1'


def test_reopen_undoes_a_work_to_note_relabel(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock', 'Two berths.')
    relabel(crewed, f'j{number}', note=True)
    assert reopen(crewed, number) == 0
    assert job_row(crewed, number)['closed_at'] is None


def test_reopen_after_relabel_marks_the_note_read(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock', 'Two berths.')
    relabel(crewed, f'j{number}', note=True)
    assert note_rows(crewed)[0]['read_at'] is None
    capsys.readouterr()
    assert reopen(crewed, number) == 0
    out = capsys.readouterr().out
    assert f'Reopened j{number}' in out and f'n1 marked read: j{number} is work again.' in out
    made = note_rows(crewed)[0]
    assert made['read_at'] is not None and made['read_by'] == key(crewed, SID_B)


def test_reopen_without_relabel_says_nothing_of_notes(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock')
    sessions.run_job(crewed, env(crewed, SHIPS), NOW, [f'j{number}', 'drop'], state_of=alive)
    capsys.readouterr()
    assert reopen(crewed, number) == 0
    assert 'marked read' not in capsys.readouterr().out


def test_relabel_work_into_lands_note_on_target(crewed, capsys):
    target = own_job(crewed, SID_B, 'Harbour')
    number = queued_job(crewed, capsys, 'Dock lights too', 'Blue ones.')
    assert relabel(crewed, f'j{number}', into=f'j{target}') == 0
    assert capsys.readouterr().out == f'Relabelled j{number} as note n1 on j{target}.\n'
    made = note_rows(crewed)[0]
    assert (made['job'], made['reason'], made['text']) == (target, 'relabelled', 'Blue ones.')
    assert job_row(crewed, number)['closed_how'] == 'dropped'
    assert job_row(crewed, target)['closed_at'] is None


def test_relabel_note_into_sets_its_job(crewed, capsys):
    target = own_job(crewed, SID_B, 'Harbour')
    number = queued_note(crewed, capsys, 'Dock lights', 'Blue ones.')
    assert relabel(crewed, f'n{number}', into=f'j{target}') == 0
    assert capsys.readouterr().out == f'Relabelled n{number} as a note on j{target}.\n'
    assert note_rows(crewed)[0]['job'] == target


def test_relabel_into_refused_for_another_owners_job(crewed, capsys):
    theirs = own_job(crewed, SID_A, 'Guns own job')
    number = queued_note(crewed, capsys, 'Dock lights')
    with pytest.raises(Refusal, match=f'j{theirs} is not an open job'):
        relabel(crewed, f'n{number}', into=f'j{theirs}')
    assert note_rows(crewed)[0]['job'] is None
    work = queued_job(crewed, capsys, 'Build the dock')
    with pytest.raises(Refusal, match=f'j{theirs} is not an open job'):
        relabel(crewed, f'j{work}', into=f'j{theirs}')
    assert job_row(crewed, work)['closed_at'] is None and len(note_rows(crewed)) == 1


def test_relabel_refuses_bad_handles(crewed, capsys):
    with pytest.raises(Refusal, match='j<N> or n<N>'):
        relabel(crewed, 'x7', note=True)
    with pytest.raises(Refusal, match='There is no n99'):
        relabel(crewed, 'n99', work=True)


def test_relabel_handle_takes_a_capital(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock')
    assert relabel(crewed, f'J{number}', note=True) == 0
    assert job_row(crewed, number)['closed_how'] == 'dropped'


def test_relabel_refuses_the_same_label(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock')
    with pytest.raises(Refusal, match='is work already'):
        relabel(crewed, f'j{number}', work=True)
    note = queued_note(crewed, capsys, 'Docs moved')
    with pytest.raises(Refusal, match='is a note already'):
        relabel(crewed, f'n{note}', note=True)


# -- who may ----------------------------------------------------------------------------------------------------------

def _only_untouched(root, capsys, by):
    untouched = queued_job(root, capsys, 'Build the dock')
    assert relabel(root, f'j{untouched}', by=by, note=True) == 0
    current = queued_job(root, capsys, 'Paint the hull')
    sessions.run_job(root, env(root, SHIPS), NOW, [f'j{current}', 'current'], state_of=alive)
    with pytest.raises(Refusal, match='only its owner relabels it now'):
        relabel(root, f'j{current}', by=by, note=True)
    staged = queued_job(root, capsys, 'Rig the sails')
    with sessions._writing(project(root)) as conn:
        store.set_stage(conn, staged, 'build', STAMP, 'session')
    with pytest.raises(Refusal, match='only its owner relabels it now'):
        relabel(root, f'j{staged}', by=by, note=True)
    assert job_row(root, current)['closed_at'] is None and job_row(root, staged)['closed_at'] is None
    unread = queued_note(root, capsys, 'Docs moved')
    assert relabel(root, f'n{unread}', by=by, work=True) == 0
    read = queued_note(root, capsys, 'Docs moved again')
    sessions.run_notes(root, env(root, SHIPS), NOW, False, None, state_of=alive)
    with pytest.raises(Refusal, match='only its owner relabels it now'):
        relabel(root, f'n{read}', by=by, work=True)


def test_sender_relabels_only_untouched(crewed, capsys):
    _only_untouched(crewed, capsys, GUNS)


def test_coordinator_relabels_only_untouched(crewed, capsys):
    _only_untouched(crewed, capsys, TERRAIN)


def test_third_session_relabel_refused(crewed, capsys):
    fourth(crewed)
    number = queued_job(crewed, capsys, 'Build the dock')
    note = queued_note(crewed, capsys, 'Docs moved')
    with pytest.raises(Refusal, match='its sender or the coordinator'):
        relabel(crewed, f'j{number}', by=UI, note=True)
    with pytest.raises(Refusal, match='its sender or the coordinator'):
        relabel(crewed, f'n{note}', by=UI, work=True)
    assert job_row(crewed, number)['closed_at'] is None
    assert [row['promoted'] for row in note_rows(crewed)] == [None]


def test_owner_told_when_another_relabels(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock')
    relabel(crewed, f'j{number}', by=GUNS, note=True)
    told = note_rows(crewed)[-1]
    assert (told['origin'], told['reason'], told['owner'], told['origin_from']) == (
        'notice', 'notice', key(crewed, SID_B), key(crewed, SID_A))
    assert told['title'] == f'guns relabelled j{number} as note n1.'
    count = len(note_rows(crewed))
    own = queued_job(crewed, capsys, 'Paint the hull')
    relabel(crewed, f'j{own}', note=True)  # the owner's own relabel: no notice
    assert [row['reason'] for row in note_rows(crewed)[count:]] == ['relabelled']


def test_relabel_keeps_text(crewed, capsys):
    text = 'First line.\n\nSecond paragraph, kept whole.\n' + 'z' * 500
    number = queued_note(crewed, capsys, 'Docs moved', text)
    relabel(crewed, f'n{number}', work=True)
    made = job_count(crewed)
    assert (job_row(crewed, made)['title'], job_row(crewed, made)['text']) == ('Docs moved', text)
    relabel(crewed, f'j{made}', note=True)
    back = note_rows(crewed)[-1]
    assert (back['title'], back['text']) == ('Docs moved', text)
    assert job_row(crewed, made)['text'] == text  # the closed job keeps its text too


def test_relabel_from_the_command_line(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock')
    assert sessions.main(['relabel', f'j{number}', '--note'], env(crewed, SHIPS), NOW) == 0
    assert f'Relabelled j{number} as note n1.' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        sessions.main(['relabel', 'n1', '--work', '--note'], env(crewed, SHIPS), NOW)


# -- reopen: only a real relabel's note, never a promoted one (final review F1, ledger M-T8-2) ------------------------

def test_reopen_with_forged_why_marks_no_note_read(crewed, capsys):
    capsys.readouterr()
    assert queue(crewed, 'guns', 'Guns own note', by=SHIPS, note=True) == 0  # n1: guns's note
    own = own_job(crewed, SID_B, 'Harbour')
    sessions.run_job(crewed, env(crewed, SHIPS), NOW, [f'j{own}', 'drop'], why='relabelled as note n1', state_of=alive)
    capsys.readouterr()
    assert reopen(crewed, own) == 0
    assert 'marked read' not in capsys.readouterr().out
    assert note_rows(crewed)[0]['read_at'] is None


def test_reopen_refused_when_the_note_is_work_again(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock')
    relabel(crewed, f'j{number}', note=True)
    relabel(crewed, 'n1', work=True)
    made = job_count(crewed)
    with pytest.raises(Refusal, match=f'n1 is work again as j{made}'):
        reopen(crewed, number)
    assert job_row(crewed, number)['closed_at'] is not None


# -- origins kept (ledger M-T8-3, M-T8-7) ------------------------------------------------------------------------------

def test_own_job_relabelled_note_and_back_stays_own(crewed, capsys):
    own = own_job(crewed, SID_B, 'Harbour')
    relabel(crewed, f'j{own}', note=True)
    relabel(crewed, 'n1', work=True)
    found = job_row(crewed, job_count(crewed))
    assert (found['origin'], found['origin_from']) == ('request', None)


def test_handover_note_to_work_keeps_its_sender(crewed, capsys):
    with sessions._writing(project(crewed)) as conn:
        number = notes_store.add_note(conn, store.party(conn, SID_B, None), 'Dock plan', '', 'label', 'handover',
                                      STAMP, origin_from=store.party(conn, SID_A, None), origin_name='guns')
    relabel(crewed, f'n{number}', work=True)
    found = job_row(crewed, job_count(crewed))
    assert (found['origin'], found['origin_from']) == ('handover', key(crewed, SID_A))


def test_notice_note_to_work_has_no_sender(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock')
    relabel(crewed, f'j{number}', by=GUNS, note=True)  # n2: ships's notice
    relabel(crewed, 'n2', work=True)
    found = job_row(crewed, job_count(crewed))
    assert (found['origin'], found['origin_from']) == ('request', None)


# -- who may: the gaps (ledger M-T8-7, M-T8-1; final review F2, F4) ----------------------------------------------------

def test_owner_relabels_its_current_job(crewed, capsys):
    number = queued_job(crewed, capsys, 'Paint the hull')
    sessions.run_job(crewed, env(crewed, SHIPS), NOW, [f'j{number}', 'current'], state_of=alive)
    assert relabel(crewed, f'j{number}', note=True) == 0
    assert job_row(crewed, number)['closed_how'] == 'dropped'


def _set_job(root, number, column, value):
    with sessions._writing(project(root)) as conn:
        conn.execute(f'UPDATE jobs SET {column} = ? WHERE id = ?', (value, number))


def test_sender_relabel_of_a_set_aside_job_refused(crewed, capsys):
    number = queued_job(crewed, capsys, 'Paint the hull')
    _set_job(crewed, number, 'set_aside', STAMP)
    with pytest.raises(Refusal, match='is set aside: only its owner relabels it now'):
        relabel(crewed, f'j{number}', by=GUNS, note=True)


def test_sender_relabel_of_a_ranked_job_refused(crewed, capsys):
    number = queued_job(crewed, capsys, 'Paint the hull')
    _set_job(crewed, number, 'next_rank', 0)
    with pytest.raises(Refusal, match='is on its next list: only its owner relabels it now'):
        relabel(crewed, f'j{number}', by=GUNS, note=True)
    assert job_row(crewed, number)['closed_at'] is None


def test_relabel_of_a_closed_job_refused(crewed, capsys):
    number = queued_job(crewed, capsys, 'Paint the hull')
    sessions.run_job(crewed, env(crewed, SHIPS), NOW, [f'j{number}', 'drop'], state_of=alive)
    with pytest.raises(Refusal, match=f'j{number} is closed'):
        relabel(crewed, f'j{number}', note=True)


def test_relabel_into_its_own_job_refused(crewed, capsys):
    number = queued_job(crewed, capsys, 'Paint the hull')
    with pytest.raises(Refusal, match=f'j{number} is not an open job'):
        relabel(crewed, f'j{number}', into=f'j{number}')
    assert job_row(crewed, number)['closed_at'] is None and note_rows(crewed) == []


def test_relabel_of_an_outside_rows_job_refused(crewed, capsys):
    with sessions._writing(project(crewed)) as conn:
        outside = store.party(conn, 'ag-orchestrator', None)
        number = store.new_job(conn, outside, 'Status', 'intake', STAMP, 'command', False)
    for labels in ({'note': True}, {'into': f'j{number}'}):
        with pytest.raises(Refusal, match='outside session and reads work only'):
            relabel(crewed, f'j{number}', by=TERRAIN, **labels)
    assert job_row(crewed, number)['closed_at'] is None and note_rows(crewed) == []


def test_unproven_sender_relabel_refused(crewed, capsys, monkeypatch):
    number = queued_job(crewed, capsys, 'Build the dock')
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: False)
    with pytest.raises(Refusal, match='relabels as its sender from that session'):
        relabel(crewed, f'j{number}', by=GUNS, note=True)
    assert job_row(crewed, number)['closed_at'] is None


# -- the notice and the cut (ledger M-T8-4, M-T8-9) --------------------------------------------------------------------

def test_owner_notice_carries_the_undo(crewed, capsys):
    number = queued_job(crewed, capsys, 'Build the dock')
    relabel(crewed, f'j{number}', by=GUNS, note=True)
    assert note_rows(crewed)[-1]['text'] == f'Undo: sessions.py job j{number} reopen'


def test_cut_at_filing_note_keeps_the_jobs_text_and_marker(crewed, capsys):
    """Re-review B1: a queued job's text was cut when filed; the note holds that same text, its marker too."""
    number = queued_job(crewed, capsys, 'Build the dock', 'z' * (TEXT_MAX + 50))
    stored = job_row(crewed, number)['text']
    assert stored.endswith(f'[cut at {TEXT_MAX} characters: {CUT_REST}]')
    relabel(crewed, f'j{number}', note=True)
    assert note_rows(crewed)[0]['text'] == stored


def test_cut_note_names_the_export_that_prints_the_whole_text(crewed, capsys):
    """Re-review B1: a job holding more than the note: the marker names a command that prints it."""
    number = own_job(crewed, SID_B, 'Harbour')
    whole = 'z' * (TEXT_MAX + 50) + 'END'
    with sessions._writing(project(crewed)) as conn:
        conn.execute('UPDATE jobs SET text = ? WHERE id = ?', (whole, number))
    relabel(crewed, f'j{number}', note=True)
    text = note_rows(crewed)[0]['text']
    marker = f'the whole text stays on closed j{number}: sessions.py export --json --with-text'
    assert text.endswith(f'[cut at {TEXT_MAX} characters: {marker}]') and CUT_REST not in text
    capsys.readouterr()
    assert sessions.main(['export', '--json', '--with-text'], env(crewed, SHIPS), NOW) == 0
    assert whole in capsys.readouterr().out


# -- re-review B4: each F1 condition alone; F2's note side and the skipped notice --------------------------------------

def test_reopen_with_why_naming_own_unrelabelled_note_marks_nothing(crewed, capsys):
    """Owner and stamp match; reason `label`, not `relabelled`."""
    note = queued_note(crewed, capsys, 'Docs moved')  # ships's own note, filed at NOW
    own = own_job(crewed, SID_B, 'Harbour')
    sessions.run_job(crewed, env(crewed, SHIPS), NOW, [f'j{own}', 'drop'], why=f'relabelled as note n{note}',
                     state_of=alive)
    capsys.readouterr()
    assert reopen(crewed, own) == 0
    assert 'marked read' not in capsys.readouterr().out and note_rows(crewed)[0]['read_at'] is None


def test_reopen_with_why_naming_a_relabel_of_another_stamp_marks_nothing(crewed, capsys):
    """Owner and reason match; the note was made at another close than this one."""
    first = queued_job(crewed, capsys, 'Build the dock')
    relabel(crewed, f'j{first}', note=True)  # n1, relabelled, at NOW
    own = own_job(crewed, SID_B, 'Harbour')
    later = NOW + timedelta(minutes=5)
    sessions.run_job(crewed, env(crewed, SHIPS), later, [f'j{own}', 'drop'], why='relabelled as note n1',
                     state_of=alive)
    capsys.readouterr()
    assert sessions.run_job(crewed, env(crewed, SHIPS), later, [f'j{own}', 'reopen'], state_of=alive) == 0
    assert 'marked read' not in capsys.readouterr().out and note_rows(crewed)[0]['read_at'] is None


def _outside_note(root):
    """An outside row's open job and a note it owns; (job, note)."""
    with sessions._writing(project(root)) as conn:
        outside = store.party(conn, 'ag-orchestrator', None)
        number = store.new_job(conn, outside, 'Status', 'intake', STAMP, 'command', False)
        note = notes_store.add_note(conn, outside, 'Moved with its job', '', 'label', 'queued', STAMP)
    return number, note


def test_relabel_into_on_an_outside_rows_note_refused(crewed, capsys):
    number, note = _outside_note(crewed)
    with pytest.raises(Refusal, match='outside session and reads work only'):
        relabel(crewed, f'n{note}', by=TERRAIN, into=f'j{number}')
    assert note_rows(crewed)[0]['job'] is None


def test_outside_owner_gets_no_notice(crewed, capsys):
    _, note = _outside_note(crewed)
    assert relabel(crewed, f'n{note}', by=TERRAIN, work=True) == 0
    assert [row['reason'] for row in note_rows(crewed)] == ['label']  # no `notice` note to a row that reads work only

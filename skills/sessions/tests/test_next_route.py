"""j478 task 10 (spec P2.2, P2.3): a `status --next` line naming one of the session's own open jobs (`j<N>`, word
bounded) is that job; a rewrite that drops a job and adds a very similar line flags the new job a possible repeat of
the dropped one (never reuses, never retitles). Temp project only."""
import pytest

import sessions
import sessions_route as route
import sessions_store as store
from helpers import NOW, SID_A, SID_B, alive, crew, jobs_of, me, project
from sessions_base import Refusal


def status(root, upcoming=None, doing=None, job_done=False, sid=SID_A, pid=100):
    return sessions.run_status(root, me(root, sid=sid, pid=pid), NOW, doing, upcoming, None, None, job_done=job_done,
                               state_of=alive)


def listed(root, sid=SID_A):
    with sessions._reading(project(root)) as conn:
        key = store.key_of(conn, sid)
        return [(r['id'], r['title']) for r in conn.execute(
            'SELECT * FROM jobs WHERE owner = ? AND next_rank IS NOT NULL ORDER BY next_rank', (key,))]


def links_of(root):
    with sessions._reading(project(root)) as conn:
        return [(row['job'], row['other'], row['kind'])
                for row in conn.execute('SELECT * FROM job_links ORDER BY rowid')]


def test_next_line_naming_own_job_maps_to_it(tmp_path, capsys):
    crew(tmp_path)
    status(tmp_path, ['Fit the gun', 'Paint it'])
    capsys.readouterr()
    status(tmp_path, ['Paint it', 'then finish j1 properly'])
    out = capsys.readouterr().out
    assert listed(tmp_path) == [(2, 'Paint it'), (1, 'Fit the gun')]  # j1 kept at its new rank, title untouched
    assert 'Next: j2, j1.' in out
    assert len(jobs_of(tmp_path)) == 2  # no new job made


def test_next_line_naming_other_owners_job_stays_words(tmp_path, capsys):
    crew(tmp_path)
    status(tmp_path, ['Hull work'], sid=SID_B, pid=101)  # j1 belongs to ships
    status(tmp_path, ['wait for j1 to land', 'see j99 later'])
    assert listed(tmp_path) == [(2, 'wait for j1 to land'), (3, 'see j99 later')]
    assert 'Next: j2 (new), j3 (new).' in capsys.readouterr().out


def test_next_line_naming_two_own_open_jobs_stays_words(tmp_path, capsys):
    """Ledger M-T10-1: two own open jobs named in one line = not certain which: the line is a new job."""
    crew(tmp_path)
    status(tmp_path, ['Fit the gun', 'Paint it'])
    capsys.readouterr()
    status(tmp_path, ['Fit the gun', 'Paint it', 'compare j1 with j2'])
    assert listed(tmp_path) == [(1, 'Fit the gun'), (2, 'Paint it'), (3, 'compare j1 with j2')]
    assert 'Next: j1, j2, j3 (new).' in capsys.readouterr().out


def test_two_lines_naming_one_job_first_maps_rest_said(tmp_path, capsys):
    crew(tmp_path)
    status(tmp_path, ['Fit the gun', 'Paint it'])
    capsys.readouterr()
    assert status(tmp_path, ['Paint it', 'redo j1 first', 'j1 again, please']) == 0  # no refusal
    out = capsys.readouterr().out
    assert listed(tmp_path) == [(2, 'Paint it'), (1, 'Fit the gun')]
    assert '"j1 again, please" names j1 again: left off' in out
    assert 'j1 again' not in ''.join(title for _, title in listed(tmp_path))


def test_next_line_naming_current_job_left_off_and_said(tmp_path, capsys):
    crew(tmp_path)
    status(tmp_path, ['Fit the gun'])
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['j1', 'current'], state_of=alive) == 0
    capsys.readouterr()
    assert status(tmp_path, ['Paint it', 'keep going on j1']) == 0
    out = capsys.readouterr().out
    assert 'j1 is your current job: left off.' in out
    assert listed(tmp_path) == [(2, 'Paint it')]


def test_two_lines_naming_current_job_said_once(tmp_path, capsys):
    """Ledger M-T10-2: a second line naming the current job is left off too, said once."""
    crew(tmp_path)
    status(tmp_path, ['Fit the gun'])
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['j1', 'current'], state_of=alive) == 0
    capsys.readouterr()
    assert status(tmp_path, ['Paint it', 'keep going on j1', 'then finish j1']) == 0
    out = capsys.readouterr().out
    assert out.count('j1 is your current job: left off.') == 1
    assert listed(tmp_path) == [(2, 'Paint it')]


def test_churn_flags_possible_repeat_and_says_so(tmp_path, capsys):
    crew(tmp_path)
    status(tmp_path, ['Fit the gun to the hull'])
    capsys.readouterr()
    status(tmp_path, ['Fit the big gun to hull'])
    out = capsys.readouterr().out
    assert links_of(tmp_path) == [(2, 1, 'possible_repeat')]
    assert ('j2 may repeat j1 (dropped in this write): its history: sessions.py job j1; same work: sessions.py job j1 '
            'reopen, then job j2 --merge j1; else job j2 --not-repeat.') in out
    rows = jobs_of(tmp_path)
    assert (rows[0]['closed_how'], rows[1]['title']) == ('dropped', 'Fit the big gun to hull')


def test_churn_flags_the_most_similar_of_two_dropped_jobs(tmp_path):
    """Ledger M-T10-4: two dropped jobs both similar enough: the new job is flagged a repeat of the closer one."""
    farther, closer, new = 'Fit the gun to the hull', 'Fit the gun to the hull deck', 'Fit the gun to the hull deck now'
    assert route.CHURN_SIMILARITY <= route.similar(new, farther) < route.similar(new, closer)
    crew(tmp_path)
    status(tmp_path, [farther, closer])
    status(tmp_path, [new])
    assert links_of(tmp_path) == [(3, 2, 'possible_repeat')]


def test_churn_never_reuses_the_dropped_job(tmp_path):
    crew(tmp_path)
    status(tmp_path, ['Fit the gun to the hull'])
    status(tmp_path, ['Fit the gun to the hull now'])
    rows = jobs_of(tmp_path)
    assert [row['id'] for row in rows] == [1, 2]
    assert rows[0]['closed_how'] == 'dropped' and rows[0]['title'] == 'Fit the gun to the hull'
    assert listed(tmp_path) == [(2, 'Fit the gun to the hull now')]


def test_dissimilar_rewrite_no_flag(tmp_path, capsys):
    crew(tmp_path)
    status(tmp_path, ['Fit the gun to the hull'])
    capsys.readouterr()
    status(tmp_path, ['Paint the deck red'])
    assert links_of(tmp_path) == []
    assert 'may repeat' not in capsys.readouterr().out


def test_import_next_keeps_leading_handle_rule(tmp_path):
    crew(tmp_path)
    status(tmp_path, ['Fit the gun'])
    with sessions._writing(project(tmp_path)) as conn:
        owner = store.key_of(conn, SID_A)
        store.import_next(conn, owner, ['j9: unknown handle', 'redo j1 now'], '', '2026-10-06T19:10:00Z')
    assert listed(tmp_path) == [(2, 'j9: unknown handle'), (3, 'redo j1 now')]  # a mention maps nowhere on import


def test_a_leading_handle_twice_still_refused(tmp_path):
    crew(tmp_path)
    status(tmp_path, ['Fit the gun'])
    with pytest.raises(Refusal, match='names j1 twice'):
        status(tmp_path, ['j1', 'j1: again'])

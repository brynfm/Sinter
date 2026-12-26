"""Decisions log and digest (j68 T6, spec 2026-11-10 D5, D7): `decided` records a decision a session took for the user
(any session; alone it lists the last 7 days); `digest` prints and writes what happened since a date or the last
digest: done by session, decided for you (taste first), to try, waits on you, week usage, the mode line (D2)."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import sessions
import sessions_accounts
import sessions_board
import sessions_digest
import sessions_store as store
import sessions_user_view
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, cli, coordinated, coordinator_file, crew, me, project
from sessions_base import State

DIGESTS = ('.claude', 'session-roles', 'digest')


def stamp(moment):
    return sessions._stamp(moment)


def local_name(moment, suffix=''):
    return f'{moment.astimezone():%Y-%m-%d-%H%M}{suffix}.md'


@pytest.fixture
def jobs(tmp_path):
    """guns (SID_A) j1 open, j2 closed done; ships (SID_B) j3 open."""
    crew(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        guns, ships = store.party(conn, SID_A, None), store.party(conn, SID_B, None)
        at = stamp(NOW - timedelta(hours=1))
        store.new_job(conn, guns, 'Recoil curve', 'build', at, 'command', current=False)
        store.new_job(conn, guns, 'Spread', 'build', at, 'command', current=False)
        store.new_job(conn, ships, 'Hull', 'build', at, 'command', current=False)
        store.close_job(conn, 2, 'done', at, 'command')
    return tmp_path


def decision_rows(root):
    with sessions._reading(project(root)) as conn:
        return [tuple(row) for row in conn.execute(
            'SELECT at, session, text, where_, taste, job FROM decisions ORDER BY id')]


def decide(root, text, where, taste=False, job=None, at=NOW, sid=SID_A):
    """A decision row as `decided` writes it, at a chosen time."""
    with sessions._writing(project(root)) as conn:
        store.add_decision(conn, stamp(at), sid, text, where, taste, job)


# -- decided ----------------------------------------------------------------------------------------

def test_decided_stores_a_row(jobs, capsys):
    assert cli(jobs, 'decided', 'Picked Postgres', '--where', 'docs/x.md', '--taste', '--job', 'j3',
               **me(jobs)) == 0
    assert decision_rows(jobs) == [(stamp(NOW), SID_A, 'Picked Postgres', 'docs/x.md', 1, 3)]


def test_decided_without_taste_or_job_stores_zero_and_null(jobs):
    assert cli(jobs, 'decided', 'Kept the old API', '--where', 'abc1234', **me(jobs)) == 0
    assert decision_rows(jobs) == [(stamp(NOW), SID_A, 'Kept the old API', 'abc1234', 0, None)]


def test_decided_needs_where(jobs, capsys):
    assert cli(jobs, 'decided', 'Picked Postgres', **me(jobs)) != 0
    assert '--where' in capsys.readouterr().out
    assert decision_rows(jobs) == []


def test_decided_refuses_a_closed_job(jobs, capsys):
    assert cli(jobs, 'decided', 'Picked Postgres', '--where', 'docs/x.md', '--job', 'j2', **me(jobs)) != 0
    assert 'j2 is closed' in capsys.readouterr().out
    assert decision_rows(jobs) == []


def test_decided_records_only_from_a_session(jobs, capsys):
    assert cli(jobs, 'decided', 'Picked Postgres', '--where', 'docs/x.md') != 0
    assert decision_rows(jobs) == []


def test_decided_alone_lists_the_last_seven_days_newest_first_taste_marked(jobs, capsys):
    decide(jobs, 'Too old', 'a.md', at=NOW - timedelta(days=8))
    decide(jobs, 'Picked Postgres', 'docs/x.md', taste=True, job=3, at=NOW - timedelta(days=2))
    decide(jobs, 'Kept the old API', 'abc1234', at=NOW - timedelta(days=1), sid=SID_B)
    capsys.readouterr()
    assert cli(jobs, 'decided', **me(jobs)) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert 'Kept the old API' in lines[0] and 'abc1234' in lines[0] and 'ships' in lines[0]
    assert 'taste' not in lines[0]
    assert 'Picked Postgres' in lines[1] and 'taste' in lines[1] and 'docs/x.md' in lines[1] and 'j3' in lines[1]


def test_decided_alone_works_from_the_terminal(jobs, capsys):
    decide(jobs, 'Picked Postgres', 'docs/x.md')
    assert cli(jobs, 'decided') == 0
    assert 'Picked Postgres' in capsys.readouterr().out


def test_decided_alone_with_nothing_says_so(jobs, capsys):
    assert cli(jobs, 'decided', **me(jobs)) == 0
    assert capsys.readouterr().out == 'No decisions in the last 7 days.\n'


# -- digest -----------------------------------------------------------------------------------------

def digest(root, capsys, *flags, now=NOW, env=None, state_of=alive):
    capsys.readouterr()
    assert sessions.run_digest(root, env if env is not None else me(root), now, *flags, state_of=state_of) == 0
    out = capsys.readouterr().out
    text, saved = out.rstrip('\n').rsplit('\n', 1)
    assert saved.startswith('Saved: .claude/session-roles/digest/')
    return text + '\n'


def section(text, heading):
    """The lines under `## heading`, to the blank line that ends it."""
    lines = text.splitlines()
    start = lines.index(f'## {heading}') + 1
    end = next((index for index in range(start, len(lines)) if not lines[index]), len(lines))
    return lines[start:end]


def test_digest_sections_in_order(jobs, capsys):
    text = digest(jobs, capsys, None)
    headings = [line for line in text.splitlines() if line.startswith('## ')]
    assert headings == ['## Done by session', '## Decided for you', '## To try', '## Waits on you',
                        '## Asked most (7 days)']  # j171 D5
    assert text.splitlines()[-2:] == ['Week usage: no reading', 'Mode: attended']


def test_digest_done_by_session_lists_done_jobs_in_the_window(jobs, capsys):
    with sessions._writing(project(jobs)) as conn:
        store.close_job(conn, 1, 'dropped', stamp(NOW), 'command')  # dropped: not done
        store.close_job(conn, 3, 'done', stamp(NOW - timedelta(days=9)), 'command')  # before the window
    assert section(digest(jobs, capsys, None), 'Done by session') == ['- guns: j2 Spread']


def test_digest_decided_for_you_puts_taste_first_each_with_where(jobs, capsys):
    decide(jobs, 'Kept the old API', 'abc1234', at=NOW - timedelta(hours=1))
    decide(jobs, 'Warm palette', 'docs/look.md', taste=True, job=1, at=NOW - timedelta(hours=2))
    lines = section(digest(jobs, capsys, None), 'Decided for you')
    decided = [line for line in lines if line.startswith('- ')]
    assert 'Warm palette' in decided[0] and 'taste' in decided[0] and 'docs/look.md' in decided[0]
    assert 'Kept the old API' in decided[1] and 'abc1234' in decided[1]
    assert any('reversible' in line for line in lines)


def test_digest_to_try_holds_try_asks_and_waits_holds_the_rest(jobs, capsys):
    env = me(jobs)
    sessions.run_ask(jobs, env, NOW, None, 'Try: the new recoil in the range', None, state_of=alive)
    sessions.run_ask(jobs, env, NOW, None, 'Which recoil curve?', None, state_of=alive)
    sessions.run_ask(jobs, env, NOW, 'python build.py --ship', 'ships the build', None, state_of=alive)
    text = digest(jobs, capsys, None)
    assert section(text, 'To try') == ['- the new recoil in the range (guns)']
    waits = section(text, 'Waits on you')
    assert waits[0] == 'Needs you: 3 (2 questions, 1 at the PC).' and waits[3:] == ['- 1 to try, above']
    assert 'Which recoil curve?' in waits[1]
    assert 'python build.py --ship' in waits[2]


def test_digest_empty_sections_say_none(jobs, capsys):
    text = digest(jobs, capsys, None)
    assert section(text, 'To try') == ['- none'] and section(text, 'Waits on you') == ['- none']


def test_digest_week_usage_from_the_account_in_use(jobs, capsys, tmp_path):
    reset = (NOW + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M:%SZ')
    anchor = sessions_accounts.anchor_of(reset)
    seen = stamp(NOW - timedelta(minutes=5))
    (tmp_path / 'accounts.json').write_text(json.dumps({
        'accounts': [{'anchor': anchor, 'state': 'tracked', 'firstSeen': seen, 'lastSeen': seen, 'at': seen,
                      'sevenDay': {'percentUsed': 42, 'resetsAt': reset}}],
        'newest': {'anchor': anchor, 'at': seen}}), encoding='utf-8')
    lines = digest(jobs, capsys, None).splitlines()
    assert lines[-2].startswith('Week usage: 42% used')


def test_digest_mode_line_carries_the_integrity_label(jobs, capsys):
    with sessions._writing(project(jobs)) as conn:
        store.set_setting(conn, 'mode', 'autonomous')
    assert digest(jobs, capsys, None).splitlines()[-1].startswith('Mode: autonomous (section missing)')


def test_digest_writes_the_printed_text_to_a_file(jobs, capsys):
    text = digest(jobs, capsys, None)
    path = project(jobs).joinpath(*DIGESTS, local_name(NOW))
    assert path.read_bytes() == text.encode('utf-8')
    assert b'\r\n' not in path.read_bytes()


def test_a_second_digest_in_the_same_minute_gets_suffix_2_and_both_are_kept(jobs, capsys):
    digest(jobs, capsys, None)
    digest(jobs, capsys, None)
    digest(jobs, capsys, None)
    folder = project(jobs).joinpath(*DIGESTS)
    assert sorted(path.name for path in folder.iterdir()) == sorted(
        [local_name(NOW), local_name(NOW, '-2'), local_name(NOW, '-3')])


def test_two_digests_the_same_day_are_both_kept(jobs, capsys):
    digest(jobs, capsys, None)
    digest(jobs, capsys, None, now=NOW + timedelta(minutes=30))
    folder = project(jobs).joinpath(*DIGESTS)
    assert sorted(path.name for path in folder.iterdir()) == [local_name(NOW),
                                                              local_name(NOW + timedelta(minutes=30))]


def test_since_last_with_no_mark_never_starts_at_another_chats_file(jobs, capsys):
    """A decision the board counted, older than another chat's digest file, would be left out and marked shown."""
    folder = project(jobs).joinpath(*DIGESTS)
    folder.mkdir(parents=True)
    (folder / local_name(NOW - timedelta(hours=2))).write_text('another chat\n', encoding='utf-8')
    decide(jobs, 'Before that file', 'a.md', at=NOW - timedelta(hours=3))
    assert any('Before that file' in line for line in section(digest(jobs, capsys, 'last'), 'Decided for you'))


def test_since_last_with_no_mark_starts_seven_days_back(jobs, capsys):
    decide(jobs, 'Six days ago', 'a.md', at=NOW - timedelta(days=6))
    decide(jobs, 'Eight days ago', 'b.md', at=NOW - timedelta(days=8))
    decided = section(digest(jobs, capsys, 'last'), 'Decided for you')
    assert any('Six days ago' in line for line in decided)
    assert not any('Eight days ago' in line for line in decided)


def test_since_a_date_starts_at_that_local_midnight(jobs, capsys):
    day = (NOW - timedelta(days=2)).astimezone()
    decide(jobs, 'Inside', 'a.md', at=datetime(day.year, day.month, day.day, 0, 30).astimezone())
    decide(jobs, 'Outside', 'b.md', at=datetime(day.year, day.month, day.day, 0, 0).astimezone() - timedelta(minutes=1))
    decided = section(digest(jobs, capsys, f'{day:%Y-%m-%d}'), 'Decided for you')
    assert any('Inside' in line for line in decided) and not any('Outside' in line for line in decided)


def test_since_refuses_what_is_neither_a_date_nor_last(jobs, capsys):
    with pytest.raises(sessions.Refusal):
        sessions.run_digest(jobs, me(jobs), NOW, 'yesterday')


def test_digest_runs_from_the_terminal(jobs, capsys):
    assert cli(jobs, 'digest') == 0
    assert '## Done by session' in capsys.readouterr().out


def test_digest_waits_on_you_keeps_a_closed_chats_asks(jobs, capsys):
    sessions.run_ask(jobs, me(jobs), NOW, None, 'Which recoil curve?', None, state_of=alive)
    sessions.run_ask(jobs, me(jobs, sid=SID_B, pid=101), NOW, None, 'Which hull?', None, state_of=alive)

    def guns_closed(pid, start):
        return State.RUNNING if pid != 100 else State.GONE

    waits = section(digest(jobs, capsys, None, state_of=guns_closed), 'Waits on you')
    assert waits[0].startswith('Needs you: 2 (')
    assert waits[1:] == ['- ships asks: Which hull?', '- guns asks: Which recoil curve?']


def test_digest_refuses_a_project_not_set_up(jobs, capsys):  # T6-M5
    (project(jobs) / '.claude' / 'rules' / 'sessions.md').unlink()
    with pytest.raises(sessions.Refusal, match='not set up'):
        sessions.run_digest(jobs, me(jobs), NOW, None, state_of=alive)


def test_digest_reads_set_up_from_the_one_agreement_path(jobs, capsys, monkeypatch):  # T6-M3
    monkeypatch.setattr(sessions_digest, 'AGREEMENT', Path('.claude') / 'rules' / 'elsewhere.md')
    with pytest.raises(sessions.Refusal, match='not set up'):
        sessions.run_digest(jobs, me(jobs), NOW, None, state_of=alive)


def test_decided_refuses_a_job_that_is_none(jobs, capsys):  # T6-M5
    assert cli(jobs, 'decided', 'Picked Postgres', '--where', 'docs/x.md', '--job', 'j99', **me(jobs)) != 0
    assert 'j99 is no job' in capsys.readouterr().out
    assert decision_rows(jobs) == []


def test_decided_where_without_a_decision_is_refused(jobs, capsys):  # T6-M5
    assert cli(jobs, 'decided', '--where', 'docs/x.md', **me(jobs)) != 0
    assert '--where, --taste and --job go with the decision' in capsys.readouterr().out


def test_decided_refuses_a_where_past_the_line_cap(jobs, capsys):  # T6-M6
    where = 'docs/' + 'x' * sessions.LINE_MAX
    assert cli(jobs, 'decided', 'Picked Postgres', '--where', where, **me(jobs)) != 0
    assert f'{sessions.LINE_MAX} characters' in capsys.readouterr().out
    assert decision_rows(jobs) == []


def test_a_non_ascii_decision_round_trips_to_the_list_and_the_digest(jobs, capsys):  # T6-M5
    what, where = 'Größe 12 gewählt: café ✓', 'docs/größe.md'
    assert cli(jobs, 'decided', what, '--where', where, **me(jobs)) == 0
    assert decision_rows(jobs)[0][2:4] == (what, where)
    capsys.readouterr()
    assert cli(jobs, 'decided', **me(jobs)) == 0
    assert f'{what} (where: {where};' in capsys.readouterr().out
    text = digest(jobs, capsys, None)
    assert any(what in line and where in line for line in section(text, 'Decided for you'))
    assert what in project(jobs).joinpath(*DIGESTS, local_name(NOW)).read_text(encoding='utf-8')


# -- what no digest of the coordinator has shown ----------------------------------------------------

@pytest.fixture
def held(jobs):
    """`jobs`, with terrain (SID_C, 102) the coordinator."""
    coordinated(jobs)
    coordinator_file(jobs, SID_C, 102, START + 102)
    return jobs


def holder_digest(root, capsys, since=None, now=NOW):
    return digest(root, capsys, since, now=now, env=me(root, sid=SID_C, pid=102))


def mark(root):
    with sessions._reading(project(root)) as conn:
        return store.get_setting(conn, 'digestShown')


def board(root, capsys, **options):
    capsys.readouterr()
    assert sessions_board.run_board(root, me(root), NOW, state_of=alive, **options) == 0
    return capsys.readouterr().out


def test_another_chats_digest_hides_nothing_from_the_coordinators_next_one(held, capsys):
    holder_digest(held, capsys, now=NOW - timedelta(hours=2))
    decide(held, 'Picked Postgres', 'docs/x.md', at=NOW - timedelta(hours=1))
    digest(held, capsys, None)  # guns: a newer digest file, and no mark
    assert mark(held) == {'at': stamp(NOW - timedelta(hours=2))}
    lines = section(holder_digest(held, capsys, now=NOW + timedelta(minutes=5)), 'Decided for you')
    assert any('Picked Postgres' in line for line in lines)


@pytest.mark.parametrize('days_back, moves', [(0, False), (5, True)])
def test_a_since_later_than_the_mark_does_not_hide_the_gap(held, capsys, days_back, moves):
    before = NOW - timedelta(days=2)
    holder_digest(held, capsys, now=before)
    holder_digest(held, capsys, since=f'{(NOW - timedelta(days=days_back)).astimezone():%Y-%m-%d}')
    assert mark(held) == {'at': stamp(NOW if moves else before)}


def test_digest_lists_taste_then_the_rest_and_counts_the_ok_lines(held, capsys):
    for hours, text, taste in ((5, 'land-ok guns abc', False), (4, 'Kept the old API', False), (3, 'push-ok abc', False),
                               (2, 'Warm palette', True), (1, 'land-ok ships def', False)):
        decide(held, text, 'a.md', taste=taste, at=NOW - timedelta(hours=hours), sid=SID_C)
    lines = section(digest(held, capsys, None), 'Decided for you')[1:]
    assert ['Warm palette' in lines[0], 'Kept the old API' in lines[1], lines[2:]] == [
        True, True, ['- 2 land-ok, 1 push-ok']]


def test_the_board_counts_what_was_decided_until_the_coordinators_digest(held, capsys):
    decide(held, 'Too old', 'a.md', at=NOW - timedelta(days=8))
    decide(held, 'land-ok guns abc', 'a.md', at=NOW - timedelta(hours=3))
    decide(held, 'Warm palette', 'a.md', taste=True, at=NOW - timedelta(hours=2))
    decide(held, 'Kept the old API', 'a.md', at=NOW - timedelta(hours=1))
    since = NOW - timedelta(days=7)
    line = f'Decided for you since {since.astimezone():%Y-%m-%d %H:%M}: 2, taste 1: digest'
    assert line in board(held, capsys).splitlines() and line in board(held, capsys, brief=True).splitlines()
    assert json.loads(board(held, capsys, as_json=True))['decidedSince'] == {
        'since': stamp(since), 'count': 2, 'taste': 1}
    holder_digest(held, capsys, now=NOW - timedelta(minutes=1))
    assert 'Decided for you' not in board(held, capsys)
    assert 'decidedSince' not in json.loads(board(held, capsys, as_json=True))


def test_the_board_of_an_outside_caller_has_no_decided_line(held, capsys, monkeypatch):
    decide(held, 'Picked Postgres', 'docs/x.md', at=NOW - timedelta(hours=1))
    monkeypatch.chdir(project(held))
    env = {'CLAUDE_CONFIG_DIR': str(held)}  # no session id

    def page(walk):
        monkeypatch.setattr(sessions_user_view, 'process_walk', lambda: walk)
        capsys.readouterr()
        assert sessions_board.run_board(held, env, NOW, state_of=alive) == 0
        return capsys.readouterr().out

    assert 'Decided for you' in page([])  # the user's own terminal
    assert 'Decided for you' not in page(None)  # nobody can say who asks


# -- the store --------------------------------------------------------------------------------------

def test_upgrade_13_to_14_keeps_rows_and_adds_decisions(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    conn.execute('DROP TABLE decisions')
    conn.execute('PRAGMA user_version = 13')
    owner = store.party(conn, SID_A, 'guns')
    store.new_job(conn, owner, 'Recoil curve', 'build', stamp(NOW), 'command', current=False)
    store.upgrade(conn, 13)
    assert store.version(conn) == store.SCHEMA_VERSION
    assert [row['title'] for row in conn.execute('SELECT title FROM jobs')] == ['Recoil curve']
    store.add_decision(conn, stamp(NOW), SID_A, 'Picked Postgres', 'docs/x.md', True, 1)
    assert conn.execute('SELECT taste, job FROM decisions').fetchone()[:] == (1, 1)


def test_upgrade_14_to_15_adds_key_flag_null_for_existing_rows(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    owner = store.party(conn, SID_A, 'guns')
    conn.execute('ALTER TABLE sessions DROP COLUMN key_flag')
    conn.execute('PRAGMA user_version = 14')
    store.upgrade(conn, 14)
    assert store.version(conn) == store.SCHEMA_VERSION  # through 15 (key_flag) and every later step
    assert conn.execute('SELECT key_flag FROM sessions WHERE id = ?', (owner,)).fetchone()[0] is None
    store.set_key_flag(conn, SID_B, True)
    store.set_key_flag(conn, SID_A, False)
    assert store.key_flags(conn) == {SID_A: False, SID_B: True}
    store.set_key_flag(conn, SID_A, None)
    assert store.key_flags(conn) == {SID_B: True}


def test_a_v14_file_opened_for_writing_is_backed_up_and_upgraded_with_key_flag_null(tmp_path):
    """M6: the real write path: the copy before the lock, the upgrade inside it, key_flag NULL for the old rows."""
    folder = project(tmp_path)
    path = folder / sessions.DATABASE
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = store.connect(path)
    store.begin_write(conn)
    store.create(conn)
    store.party(conn, SID_A, 'guns')
    conn.execute('ALTER TABLE sessions DROP COLUMN key_flag')
    conn.execute('PRAGMA user_version = 14')
    store.commit(conn)
    conn.close()
    with sessions._writing(folder) as writing:
        assert store.version(writing) == store.SCHEMA_VERSION
        assert writing.execute('SELECT key_flag FROM sessions').fetchone()[0] is None
    [backup] = (path.parent / 'backup').glob(f'pre-v{store.SCHEMA_VERSION}-*.db')
    copy = store.connect(backup)
    assert store.version(copy) == 14
    copy.close()
    with sessions._writing(folder) as again:  # a second open: nothing to upgrade, nothing to break
        assert store.key_flags(again) == {}


def test_open_project_leads_names_each_open_projects_lead(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    at = stamp(NOW)
    store.new_project(conn, 'One', store.party(conn, SID_A, None), '2026-10-01', None, '', at, 'session')
    store.new_project(conn, 'Two', store.party(conn, SID_B, None), '2026-10-01', None, '', at, 'session')
    store.new_project(conn, 'Three', None, '2026-10-01', None, '', at, 'session')
    store.change_project(conn, 2, at, 'command', 'closed', closed_at=at, closed_how='done')
    assert store.open_project_leads(conn) == {SID_A: 1}

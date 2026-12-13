"""merge --suggest (j235): read-only merge candidates for the coordinator. Pairs trading many handovers in the window;
sessions idle for days; the coordinator and core roles never listed; cap with `+K more`; the brief's one line.
Fixed clock NOW; every database under tmp_path."""
import hashlib
from datetime import timedelta

import pytest

import sessions
import sessions_merge_suggest as suggest
import sessions_store as store
from helpers import NOW, SID_A, START, alive, cli, coordinated, coordinator_file, me, project, write_record

SID_COORD = 'c0c0c0c0-1111-4222-8333-444455556666'


def stamp(days_ago, hours=0):
    return (NOW - timedelta(days=days_ago, hours=hours)).strftime('%Y-%m-%dT%H:%M:%SZ')


def database(root):
    """The project's database, open in a write transaction; made when missing."""
    conn = store.connect(project(root) / sessions.DATABASE)
    store.begin_write(conn)
    if store.version(conn) == 0:
        store.create(conn)
    return conn


def done(conn):
    store.commit(conn)
    conn.close()


def sid_of(number):
    return f'{number:08x}-aaaa-4bbb-8ccc-dddddddddddd'


def session(conn, number, name, status_days=None):
    """A live session row; `status_days`: its status line set that many days ago (None: no status)."""
    key = conn.execute('INSERT INTO sessions (conversation_id, has_file, name) VALUES (?, 1, ?)',
                       (sid_of(number), name)).lastrowid
    if status_days is not None:
        status(conn, key, status_days)
    return key


def status(conn, key, days_ago):
    conn.execute("INSERT OR REPLACE INTO statuses (session, doing, next, stuck, at) VALUES (?, 'work', '[]', '', ?)",
                 (key, stamp(days_ago)))


def start(conn, key, days_ago):
    conn.execute("INSERT INTO starts (session, position, day, task, at, started_by) VALUES (?, 0, '2026-10-01', 't', "
                 "?, 'session')", (key, stamp(days_ago)))


def job(conn, owner, days_ago, origin='queued', sender=None, closed=True):
    number = conn.execute("INSERT INTO jobs (owner, title, text, origin, origin_from, created_at, closed_at, "
                          "closed_how) VALUES (?, 'Fit the gun', 'text', ?, ?, ?, ?, ?)",
                          (owner, origin, sender, stamp(days_ago), stamp(days_ago) if closed else None,
                           'done' if closed else None)).lastrowid
    history(conn, number, days_ago)
    return number


def history(conn, number, days_ago):
    conn.execute("INSERT INTO job_history (job, stage, at, by) VALUES (?, 'intake', ?, 'command')",
                 (number, stamp(days_ago)))


def handovers(conn, sender, receiver, count, days_ago=1):
    for _ in range(count):
        job(conn, receiver, days_ago, origin='handover', sender=sender)


def lines(root):
    return suggest.suggestion_lines(project(root), NOW)


# -- pairs ------------------------------------------------------------------------------------------------------------

def test_a_pair_at_the_threshold_is_listed_both_ways_into_the_busier(tmp_path):
    conn = database(tmp_path)
    guns = session(conn, 1, 'guns', 0)
    sound = session(conn, 2, 'sound', 0)
    ui = session(conn, 3, 'ui', 0)
    handovers(conn, guns, sound, 3)
    handovers(conn, sound, guns, 2)
    handovers(conn, ui, guns, 1)  # guns: busier (6 in the window against 5)
    done(conn)
    assert lines(tmp_path) == ['guns <-> sound: handovers 3 / 2 in 14 d: in guns: merge --from sound']


def test_a_pair_below_the_threshold_is_not_listed(tmp_path):
    conn = database(tmp_path)
    guns, sound = session(conn, 1, 'guns', 0), session(conn, 2, 'sound', 0)
    handovers(conn, guns, sound, suggest.SUGGEST_HANDOVERS - 1)
    done(conn)
    assert lines(tmp_path) == []


def test_handovers_outside_the_window_are_ignored(tmp_path):
    conn = database(tmp_path)
    guns, sound = session(conn, 1, 'guns', 0), session(conn, 2, 'sound', 0)
    handovers(conn, guns, sound, 4)
    handovers(conn, sound, guns, 3, days_ago=suggest.SUGGEST_WINDOW_DAYS + 1)
    done(conn)
    assert lines(tmp_path) == []


def test_pairs_come_highest_total_first(tmp_path):
    conn = database(tmp_path)
    a, b, c, d = (session(conn, n, name, 0) for n, name in enumerate(('alpha', 'bravo', 'charlie', 'delta'), 1))
    handovers(conn, a, b, 5)
    handovers(conn, c, d, 7)
    done(conn)
    assert [line.split(':')[0] for line in lines(tmp_path)] == ['charlie <-> delta', 'alpha <-> bravo']


# -- idle -------------------------------------------------------------------------------------------------------------

def test_a_session_idle_seven_days_is_listed_and_six_is_not(tmp_path):
    conn = database(tmp_path)
    session(conn, 1, 'guns', suggest.SUGGEST_IDLE_DAYS)
    session(conn, 2, 'sound', suggest.SUGGEST_IDLE_DAYS - 1)
    done(conn)
    assert lines(tmp_path) == ['guns: idle 7 d: merge into a related session or close']


@pytest.mark.parametrize('kind', ['status', 'start', 'handover sent', 'handover received', 'job stage'])
def test_each_kind_of_activity_resets_idle(tmp_path, kind):
    conn = database(tmp_path)
    guns = session(conn, 1, 'guns', 30)
    other = session(conn, 2, 'sound', 0)
    if kind == 'status':
        status(conn, guns, 2)
    elif kind == 'start':
        start(conn, guns, 2)
    elif kind == 'handover sent':
        handovers(conn, guns, other, 1, days_ago=2)
    elif kind == 'handover received':
        handovers(conn, other, guns, 1, days_ago=2)
    else:
        number = job(conn, guns, 40)
        history(conn, number, 2)  # a stage change of an old job it owns
    done(conn)
    assert lines(tmp_path) == []


def test_an_idle_session_goes_into_its_handover_partner(tmp_path):
    conn = database(tmp_path)
    guns = session(conn, 1, 'guns', 30)
    sound = session(conn, 2, 'sound', 0)
    ui = session(conn, 3, 'ui', 0)
    handovers(conn, guns, sound, 2, days_ago=9)
    handovers(conn, ui, guns, 1, days_ago=10)
    done(conn)
    assert lines(tmp_path) == ['guns: idle 9 d: in sound: merge --from guns']


def test_an_idle_session_goes_into_its_partner_of_all_time_past_the_window(tmp_path):  # review I1
    conn = database(tmp_path)
    guns = session(conn, 1, 'guns', 20)
    sound = session(conn, 2, 'sound', 0)
    ui = session(conn, 3, 'ui', 0)
    handovers(conn, guns, sound, 3, days_ago=30)
    handovers(conn, sound, guns, 2, days_ago=25)
    handovers(conn, ui, guns, 1, days_ago=21)
    done(conn)
    assert lines(tmp_path) == ['guns: idle 20 d: in sound: merge --from guns']


def test_an_idle_session_with_no_partner_says_related_or_close(tmp_path):
    conn = database(tmp_path)
    session(conn, 1, 'guns', 20)
    done(conn)
    assert lines(tmp_path) == ['guns: idle 20 d: merge into a related session or close']


def test_jobs_queued_shown_when_any(tmp_path):
    conn = database(tmp_path)
    guns = session(conn, 1, 'guns', 10)
    session(conn, 2, 'sound', 12)
    job(conn, guns, 30, closed=False)
    job(conn, guns, 30, closed=False)
    job(conn, guns, 30)  # closed: not queued
    done(conn)
    assert lines(tmp_path) == ['sound: idle 12 d: merge into a related session or close',  # longest idle first
                               'guns: idle 10 d, 2 jobs queued: merge into a related session or close']


# -- excluded ---------------------------------------------------------------------------------------------------------

def test_the_coordinator_and_core_roles_are_never_listed(tmp_path):
    coordinated(tmp_path)
    conn = database(tmp_path)
    boss = conn.execute('INSERT INTO sessions (conversation_id, has_file, name) VALUES (?, 1, ?)',
                        (SID_COORD, 'lead')).lastrowid
    status(conn, boss, 30)
    tests = session(conn, 1, 'Tests', 30)
    manager = session(conn, 2, 'project-manager', 30)
    guns = session(conn, 3, 'guns', 0)
    handovers(conn, guns, boss, 6)
    handovers(conn, tests, guns, 6, days_ago=20)
    handovers(conn, guns, manager, 6)
    done(conn)
    coordinator_file(tmp_path, SID_COORD, 900, 1)
    assert lines(tmp_path) == []


def test_core_roles_by_tag_or_name_suffix_are_never_listed(tmp_path):  # j387 R12: core_role_of, not exact names
    conn = database(tmp_path)
    tagged = session(conn, 1, 'helper', 30)
    conn.execute('UPDATE sessions SET extra = ? WHERE id = ?', ('{"role": "security"}', tagged))
    session(conn, 2, 'game-tests', 30)
    session(conn, 3, 'Acme Project Manager', 30)
    session(conn, 4, 'acme_backup', 30)
    session(conn, 5, 'acme pm', 30)
    session(conn, 6, 'contests', 30)  # no word boundary: not tests
    session(conn, 7, 'Coordinator', 30)  # by name, though not the holder
    session(conn, 8, 'acme_project_manager', 30)  # review 4-m3: the underscore spelling
    junk = session(conn, 9, 'sound', 30)  # review 4-m1: a tag outside CORE_ROLES is no core role (ready agrees)
    conn.execute('UPDATE sessions SET extra = ? WHERE id = ?', ('{"role": "wizard"}', junk))
    done(conn)
    assert sorted(line.split(':')[0] for line in lines(tmp_path)) == ['contests', 'sound']


def test_merged_or_forgotten_sessions_are_not_listed(tmp_path):
    conn = database(tmp_path)
    session(conn, 1, 'guns', 30)
    conn.execute('UPDATE sessions SET has_file = 0')
    done(conn)
    assert lines(tmp_path) == []


# -- cap and text -----------------------------------------------------------------------------------------------------

def test_twelve_candidates_show_ten_lines_and_the_rest_as_more():
    found = [f'line {n}' for n in range(12)]
    assert suggest.shown(found) == [*found[:10], '+2 more']
    assert suggest.shown([]) == ['No merge candidates.']


def test_twelve_idle_sessions_print_ten_lines_and_more(tmp_path, capsys):
    conn = database(tmp_path)
    for number in range(12):
        session(conn, number + 10, f'part{number:02}', 8 + number)
    done(conn)
    write_record(tmp_path, 100, SID_A)
    capsys.readouterr()
    assert cli(tmp_path, 'merge', '--suggest', **me(tmp_path)) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 11 and out[0] == 'part11: idle 19 d: merge into a related session or close'
    assert out[-1] == '+2 more'


def test_suggest_never_writes_the_database(tmp_path, capsys):
    conn = database(tmp_path)
    guns, sound = session(conn, 1, 'guns', 0), session(conn, 2, 'sound', 20)
    handovers(conn, guns, sound, 5)
    done(conn)
    write_record(tmp_path, 100, SID_A)
    path = project(tmp_path) / sessions.DATABASE
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    assert cli(tmp_path, 'merge', '--suggest', **me(tmp_path)) == 0
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert 'guns <-> sound' in capsys.readouterr().out


def test_no_candidates_says_so(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    project(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'merge', '--suggest', **me(tmp_path)) == 0
    assert capsys.readouterr().out.strip() == 'No merge candidates.'


def test_suggest_takes_no_other_merge_words(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    with pytest.raises(SystemExit) as stop:
        cli(tmp_path, 'merge', '--suggest', '--from', 'guns', **me(tmp_path))
    assert stop.value.code == 2
    assert 'merge --suggest takes no --from' in capsys.readouterr().err


# -- the coordinator's brief ------------------------------------------------------------------------------------------

def brief(root, coordinator=True, declined=None):
    """The brief board for SID_A (pid 100); `coordinator`: SID_A holds the role."""
    env = me(root, SID_A, 100)
    write_record(root, 100, SID_A)
    if coordinator:
        coordinated(root)
        coordinator_file(root, SID_A, 100, START + 100)
    if declined:
        decline(root, declined)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    files = sessions.load_session_files(caller.root)
    return sessions.format_board(root, caller, directory, files, NOW, alive, brief=True, env=env).splitlines()


def test_the_brief_has_one_line_when_any_candidate(tmp_path):
    conn = database(tmp_path)
    session(conn, 1, 'guns', 20)
    session(conn, 2, 'sound', 9)
    done(conn)
    assert [line for line in brief(tmp_path) if 'Merge candidates' in line] == ['Merge candidates: 2: merge --suggest']


def test_the_brief_has_no_line_without_candidates(tmp_path):
    conn = database(tmp_path)
    session(conn, 1, 'guns', 0)
    done(conn)
    assert not [line for line in brief(tmp_path) if 'Merge candidates' in line]


def decline(root, line):
    agreement = project(root) / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text(agreement.read_text(encoding='utf-8') + f'\n## This project\n\n{line}\n', encoding='utf-8')


def candidates_lines(root, coordinator=True, declined=None):
    return [line for line in brief(root, coordinator, declined) if line.startswith('Session candidates')]


def test_staged_brief_omits_deferred_session_candidates(tmp_path):
    assert candidates_lines(tmp_path, declined=sessions.STAGED_PLAN) == []


def test_the_brief_counts_core_roles_neither_registered_nor_declined(tmp_path):  # j387 R13
    conn = database(tmp_path)
    session(conn, 1, 'acme tests', 0)
    done(conn)
    # pm and security; the coordinator holds its role
    assert candidates_lines(tmp_path, declined='Declined roles: backup (2026-12-01)') == ['Session candidates: 2: ready']


def test_the_brief_has_no_candidates_line_when_every_core_role_is_there_or_declined(tmp_path):
    conn = database(tmp_path)
    session(conn, 1, 'acme tests', 0)
    session(conn, 2, 'acme pm', 0)
    done(conn)
    assert candidates_lines(tmp_path, declined='Declined roles: backup (2026-12-01), security (2026-12-01)') == []


def test_a_brief_for_another_session_has_no_candidates_line(tmp_path):
    coordinated(tmp_path)  # no session holds the coordinator role: all five would be candidates
    assert candidates_lines(tmp_path, coordinator=False) == []


def never(*args, **kwargs):
    raise AssertionError('merge --suggest read')


def test_a_brief_for_another_session_does_no_suggest_read(tmp_path, monkeypatch):  # review M3
    conn = database(tmp_path)
    session(conn, 1, 'guns', 20)
    done(conn)
    monkeypatch.setattr(suggest, 'candidates', never)
    assert not [line for line in brief(tmp_path, coordinator=False) if 'Merge candidates' in line]


def test_the_digest_does_no_suggest_read(tmp_path, monkeypatch, capsys):  # review M4: digest untouched
    conn = database(tmp_path)
    session(conn, 1, 'guns', 20)
    done(conn)
    write_record(tmp_path, 100, SID_A)
    monkeypatch.setattr(suggest, 'candidates', never)
    assert sessions.run_digest(tmp_path, me(tmp_path), NOW, None, state_of=alive) == 0
    assert 'Merge candidates' not in capsys.readouterr().out

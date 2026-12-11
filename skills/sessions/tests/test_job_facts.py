"""Job facts (OpenRig pick 3): what a session's calls showed for its current job: a commit, a push that updated a
branch, a test run's total line. Only what the call's answer shows; a parse that fails records nothing."""
import os

import pytest

import sessions_jobs as jobs
import sessions_store as store
from helpers import SID_A

STAMP = '2026-11-04T10:00:00Z'
COMMITTED = '[main 1a2b3c4] Fit the gun\n 2 files changed, 10 insertions(+)\n'
PUSHED = 'To github.com:owner/repo.git\n   9f8e7d6..1a2b3c4  main -> main\n'
TESTED = 'PASS sessions 12.0 s\nREUSED guard\ntotal 12.0 s: 1 pass, 1 reused; flags: none\n'


@pytest.fixture
def db(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    owner = store.party(conn, SID_A, 'guns')
    job = store.new_job(conn, owner, 'Fit the gun', 'build', STAMP, 'mod', current=True)
    return conn, owner, tmp_path, job


def run(db, command, result, facts_only=False, gates=(), started=None):
    conn, owner, root, _ = db
    event = jobs.Event(kind='shell', command=command, result_text=result, facts_only=facts_only, started=started)
    return jobs.apply_event(conn, owner, event, STAMP, root, root, list(gates))


def facts(db, job=None):
    conn, _, _, current = db
    return store.job_facts(conn).get(current if job is None else job, {})


def test_a_commit_that_succeeded_is_recorded_with_its_hash(db):
    run(db, 'git add x && git commit -m "Fit the gun"', COMMITTED)
    assert facts(db)['committed'] == {'count': 1, 'last': '1a2b3c4'}


def test_a_commit_with_nothing_to_commit_records_nothing(db):
    run(db, 'git commit -m x', 'On branch main\nnothing to commit, working tree clean\n')
    assert facts(db) == {}


def test_a_push_is_recorded_only_when_its_answer_shows_a_branch_updated(db):
    run(db, 'git push origin main', 'Everything up-to-date\n')
    assert facts(db) == {}
    run(db, 'git push origin main', PUSHED)
    assert facts(db)['pushed'] == {'ref': 'main'}


def test_a_failed_push_records_nothing(db):
    run(db, 'git push origin main', 'To github.com:owner/repo.git\n ! [rejected]        main -> main (fetch first)\n'
                                     "error: failed to push some refs to 'github.com:owner/repo.git'\n")
    assert facts(db) == {}


def test_a_test_runs_total_line_is_recorded(db):
    run(db, 'python skills/testing/skill/testing.py run --since 6aa5d98', TESTED)
    assert facts(db)['tested'] == {'result': 'pass', 'counts': '1 pass, 1 reused'}
    run(db, 'python skills/testing/skill/testing.py run --since 6aa5d98', 'total 3.0 s: 1 fail, 0 reused; flags: none')
    assert facts(db)['tested'] == {'result': 'fail', 'counts': '1 fail, 0 reused'}


def test_a_command_only_echoed_records_nothing(db):
    run(db, 'echo git commit -m x; echo testing.py run', COMMITTED + TESTED)
    assert facts(db) == {}


def test_facts_attach_to_the_current_job_only(db):
    conn, owner, _, first = db
    second = store.new_job(conn, owner, 'Load the gun', 'build', STAMP, 'mod', current=True)
    run(db, 'git commit -m x', COMMITTED, facts_only=True)
    assert facts(db, second)['committed']['count'] == 1 and facts(db, first) == {}
    store.make_current(conn, first, STAMP)
    run(db, 'git commit -m x', COMMITTED)
    assert facts(db, second)['committed']['count'] == 1 and facts(db, first)['committed']['count'] == 1
    conn.execute('UPDATE jobs SET current = 0')  # no current job: nothing to attach to
    run(db, 'git commit -m x', COMMITTED)
    assert facts(db, second)['committed']['count'] == 1 and facts(db, first)['committed']['count'] == 1


def test_several_commits_count_and_keep_the_last_hash(db):
    run(db, 'git commit -m a', COMMITTED)
    run(db, 'git -C repo commit -m b', '[main 5d6e7f8] b\n')
    assert facts(db)['committed'] == {'count': 2, 'last': '5d6e7f8'}


def test_facts_only_moves_no_stage(db):
    conn, owner, root, job = db
    run(db, r'Scripts\gates.ps1 -All', '', facts_only=True, gates=[r'Scripts.gates\.ps1'])
    assert store.job(conn, job)['stage'] == 'build'


def test_the_text_boards_tags_name_each_fact_seen():
    assert jobs.fact_tags({}) == []
    assert jobs.fact_tags({'committed': {'count': 3, 'last': '1a2b3c4'}, 'pushed': {'ref': 'main'},
                           'tested': {'result': 'pass', 'counts': '1 pass'}}) == [
        'committed 3, last 1a2b3c4 · pushed main · tests pass']


def test_fact_tags_cuts_sha():
    sha = 'a' * 40
    assert jobs.fact_tags({'committed': {'count': 1, 'last': sha}}) == ['committed ' + 'a' * 12]
    assert jobs.fact_tags({'committed': {'count': 2, 'last': sha}}) == ['committed 2, last ' + 'a' * 12]
    assert jobs.fact_tags({'committed': {'count': 1, 'last': 'abc'}}) == ['committed abc']


def test_a_pulls_fetched_ref_lines_are_no_push(db):
    run(db, 'git pull --rebase origin main && git push origin main',
        'From github.com:owner/repo\n * branch            main       -> FETCH_HEAD\n'
        '   9f8e7d6..1a2b3c4  main       -> origin/main\nCONFLICT (content): Merge conflict in x\n')
    assert facts(db) == {}


def test_a_ref_line_naming_a_remotes_branch_is_no_push(db):
    run(db, 'git push origin main', 'To github.com:owner/repo.git\n   9f8e7d6..1a2b3c4  main -> origin/main\n')
    assert facts(db) == {}


def test_a_dry_run_push_records_nothing(db):
    run(db, 'git push --dry-run origin main', PUSHED)
    assert facts(db) == {}


def test_a_push_of_several_refs_names_its_branches_not_its_tags(db):
    run(db, 'git push --follow-tags origin main dev',
        'To github.com:owner/repo.git\n   9f8e7d6..1a2b3c4  main -> main\n'
        ' * [new branch]      dev -> dev\n * [new tag]         v1 -> v1\n')
    assert facts(db)['pushed'] == {'ref': 'main, dev'}


@pytest.mark.parametrize('redirect', ['> out.txt 2>&1', '>out.txt', '*> out.txt', '2>&1 | Out-File out.txt',
                                      '| Out-File -Encoding utf8 out.txt', '| tee out.txt', '> "out.txt"',
                                      '| Tee-Object -FilePath out.txt'])
def test_a_test_run_redirected_to_a_file_is_read_from_it(db, redirect):
    _, _, root, _ = db
    (root / 'out.txt').write_text(TESTED, encoding='utf-8')
    started = (os.path.getmtime(root / 'out.txt') - 5) * 1000
    run(db, f'python skills/testing/skill/testing.py run --since 6aa5d98 {redirect}', '', started=started)
    assert facts(db)['tested'] == {'result': 'pass', 'counts': '1 pass, 1 reused'}


def test_a_redirect_file_older_than_the_call_is_stale(db):
    _, _, root, _ = db
    (root / 'out.txt').write_text(TESTED, encoding='utf-8')
    started = (os.path.getmtime(root / 'out.txt') + 5) * 1000
    run(db, 'python testing.py run --since x > out.txt 2>&1', '', started=started)
    run(db, 'python testing.py run --since x > out.txt 2>&1', '')  # no start time: freshness unproven
    assert facts(db) == {}

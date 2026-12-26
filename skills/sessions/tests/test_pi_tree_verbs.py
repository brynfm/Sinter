"""Pi go / done on a real temp git project (git-heavy: target sessions-git): `go` says to rebase first while the tree
still holds landed commits (spec D7 G22); `done` records pi/<role>'s tip as a job fact (G9). Temp repos and temp state
only."""
from __future__ import annotations

import contextlib
import json
import shlex

import pytest

import outside_hook_core as core
import sessions
import sessions_land_branch as land_branch
import sessions_land_state as land_state
import sessions_outside
import sessions_outside_verbs  # go and done read _claim, _writing there
import sessions_pi_session
import sessions_pi_tree as pi_tree
from helpers import NOW, SID_C, START, coordinated, coordinator_file, crew, project, store, use_home
from land_helpers import git_ok
from outside_cases import go_env, pi_env

ROLE = 'mapper'
NAME = 'pi:mapper'
BRANCH = 'pi/' + ROLE
CHAT = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
STAMP = '2026-10-06T19:10:00Z'
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANT = {'name': NAME, 'count': 5, 'tasks': 'five jobs', 'granted': '2026-10-06T09:30:00Z', 'pid': None,
         'procStart': None}


@pytest.fixture
def board(tmp_path, monkeypatch):
    """A coordinated git project on `main` (commit A), its day open, `pi:mapper` joined with a real tree on pi/mapper,
    two open jobs, a grant for both. Returns (project folder, tree folder)."""
    monkeypatch.setenv('SINTER_AG_STATE', str(tmp_path / 'ag-state'))
    monkeypatch.setenv('PI_CODING_AGENT_DIR', str(tmp_path / 'pi-agent'))
    empty = tmp_path / 'gitconfig'
    empty.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(empty))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    git_ok(folder, 'init', '-q', '-b', 'main')
    for key, value in (('user.name', 'Tree Tester'), ('user.email', 'tree.tester@example.invalid'),
                       ('commit.gpgsign', 'false')):
        git_ok(folder, 'config', key, value)
    committed(folder, 'a.txt', 'A')
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={core.row_id(CHAT, core.PI_PREFIX): GRANT})
    with sessions._writing(folder) as conn:
        store.add_external(conn, NAME, STAMP)
    prefix = tmp_path / 'skill' / 'pi-command.json'
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    monkeypatch.setattr(sessions_pi_session, 'PREFIX_FILE', prefix)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    with sessions._writing(folder) as conn:
        key = store.key_of(conn, core.row_id(CHAT, core.PI_PREFIX))
        for title in ('Map the hull', 'Map the deck'):
            store.new_job(conn, key, title, 'intake', STAMP, 'command', False)
    return folder, folder / '.claude' / 'worktrees' / 'pi-mapper'


def pi(tmp_path, *argv):
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
           'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'), **pi_env(CHAT)}
    return sessions.main(['pi', 'session', *argv], go_env(env, NOW) if argv[0] == 'go' else env, NOW)


def committed(folder, name, message):
    (folder / name).write_text(message + '\n', encoding='utf-8')
    git_ok(folder, 'add', '--', name)
    git_ok(folder, 'commit', '-q', '-m', message)
    return git_ok(folder, 'rev-parse', 'HEAD')


def landed(folder, shas):
    path = land_branch.branch_record_path(land_state.common_dir(folder), ROLE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'landed': shas, 'pending': None}), encoding='utf-8')


def rebased_landing(folder, *shas):
    """The main branch moves first, then takes the shas as copies: a rebased landing."""
    committed(folder, 'm.txt', 'M')
    git_ok(folder, 'cherry-pick', *shas)
    landed(folder, [shas[-1]])


def noop_landing(folder, sha):
    git_ok(folder, 'merge', '-q', '--ff-only', sha)
    landed(folder, [sha])


def rebase_tree(tree):
    git_ok(tree, 'rebase', '-q', 'main')


def go(tmp_path, capsys, number=1):
    capsys.readouterr()
    code = pi(tmp_path, 'go', '--entry', f'j{number}')
    return code, capsys.readouterr().out


def done(tmp_path, capsys, number=1):
    capsys.readouterr()
    code = pi(tmp_path, 'done', f'j{number}')
    return code, capsys.readouterr().out


def facts(folder, number=1):
    with sessions._reading(folder) as conn:
        rows = conn.execute('SELECT kind, value FROM job_facts WHERE job = ? ORDER BY rowid', (number,)).fetchall()
    return [(row['kind'], row['value']) for row in rows]


def rebase_text(tree):
    return pi_tree.REBASE_FIRST.format(target='main', tree=shlex.quote(str(tree)), branch='main')


# -- go: the rebase line --------------------------------------------------------------------------

def test_go_rebase_line(board, tmp_path, capsys):
    folder, tree = board
    b = committed(tree, 'b.txt', 'B')
    rebased_landing(folder, b)
    code, out = go(tmp_path, capsys)
    assert code == 0 and out.startswith('Go')
    assert out.rstrip('\n').endswith(rebase_text(tree))
    rebase_tree(tree)  # the tree carries the target's copy now
    code, out = go(tmp_path, capsys, 2)
    assert code == 0 and 'rebase' not in out


def test_go_no_line_after_a_noop_landing(board, tmp_path, capsys):
    folder, tree = board
    noop_landing(folder, committed(tree, 'b.txt', 'B'))
    code, out = go(tmp_path, capsys)
    assert code == 0 and 'rebase' not in out
    rebase_tree(tree)  # a no-op rebase: still nothing to say
    code, out = go(tmp_path, capsys, 2)
    assert code == 0 and 'rebase' not in out


def test_go_line_when_the_tree_was_reset_to_an_ancestor_of_a_landed_sha(board, tmp_path, capsys):
    folder, tree = board
    b1 = committed(tree, 'b1.txt', 'B1')
    b2 = committed(tree, 'b2.txt', 'B2')
    rebased_landing(folder, b1, b2)
    git_ok(tree, 'reset', '-q', '--hard', b1)
    code, out = go(tmp_path, capsys)
    assert code == 0 and out.rstrip('\n').endswith(rebase_text(tree))


def test_go_git_failure_is_no_line(board, tmp_path, capsys):
    folder, tree = board
    rebased_landing(folder, committed(tree, 'b.txt', 'B'))
    (folder / '.git').rename(folder / '.git-away')
    code, out = go(tmp_path, capsys)
    assert code == 0 and out.startswith('Go') and 'rebase' not in out


def test_go_stop_prints_no_line(board, tmp_path, capsys):
    folder, tree = board
    rebased_landing(folder, committed(tree, 'b.txt', 'B'))
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={})  # no grant: not cleared
    code, out = go(tmp_path, capsys)
    assert code != 0 and 'rebase' not in out


# -- done: the tip fact ---------------------------------------------------------------------------

def started(tmp_path, capsys, number=1):
    assert go(tmp_path, capsys, number)[0] == 0


def test_done_tip_fact(board, tmp_path, capsys):
    folder, tree = board
    tip = committed(tree, 'b.txt', 'B')
    started(tmp_path, capsys)
    code, out = done(tmp_path, capsys)
    assert code == 0
    assert facts(folder) == [('committed', tip)]
    assert pi_tree.TIP_RECORDED.format(role=ROLE, short=tip[:12], id=1) in out
    assert len(tip) == 40 and tip[:12] in out and tip not in out


def test_done_tip_landed_is_no_fact(board, tmp_path, capsys):
    folder, tree = board
    b = committed(tree, 'b.txt', 'B')
    noop_landing(folder, b)  # in the record: landed
    started(tmp_path, capsys)
    code, out = done(tmp_path, capsys)
    assert code == 0 and facts(folder) == []
    assert pi_tree.TIP_NONE.format(role=ROLE, target='main') in out


def test_done_tip_ancestor_of_a_landed_sha_is_no_fact(board, tmp_path, capsys):
    folder, tree = board
    b1 = committed(tree, 'b1.txt', 'B1')
    b2 = committed(tree, 'b2.txt', 'B2')
    rebased_landing(folder, b1, b2)
    git_ok(tree, 'reset', '-q', '--hard', b1)
    started(tmp_path, capsys)
    code, out = done(tmp_path, capsys)
    assert code == 0 and facts(folder) == []
    assert pi_tree.TIP_NONE.format(role=ROLE, target='main') in out


@pytest.mark.parametrize('landing', [rebased_landing, noop_landing], ids=['rebased', 'noop'])
def test_done_commit_on_a_landed_one_is_recorded(board, tmp_path, capsys, landing):
    folder, tree = board
    landing(folder, committed(tree, 'b.txt', 'B'))
    c = committed(tree, 'c.txt', 'C')
    started(tmp_path, capsys)
    code, out = done(tmp_path, capsys)
    assert code == 0 and facts(folder) == [('committed', c)]
    assert pi_tree.TIP_RECORDED.format(role=ROLE, short=c[:12], id=1) in out


def test_done_not_ahead_is_no_fact(board, tmp_path, capsys):
    folder, tree = board
    started(tmp_path, capsys)
    code, out = done(tmp_path, capsys)
    assert code == 0 and facts(folder) == []
    assert pi_tree.TIP_NONE.format(role=ROLE, target='main') in out


@pytest.mark.parametrize('state, why', [
    ('main tree on an older commit', None), ('main tree on the tip itself', pi_tree.NO_BRANCH),
    ('landing record broken', pi_tree.NO_RECORD)])
def test_done_never_says_nothing_to_land_of_a_branch_it_cannot_judge(board, tmp_path, capsys, state, why):
    folder, tree = board
    tip = committed(tree, 'b.txt', 'B')
    started(tmp_path, capsys)
    if why == pi_tree.NO_RECORD:
        landed(folder, [])
        land_branch.branch_record_path(land_state.common_dir(folder), ROLE).write_text('{broken', encoding='utf-8')
    else:
        git_ok(folder, 'checkout', '-q', '--detach', tip if why else 'HEAD')
    code, out = done(tmp_path, capsys)
    said = (pi_tree.TIP_UNREAD.format(role=ROLE, why=why) if why
            else pi_tree.TIP_RECORDED.format(role=ROLE, short=tip[:12], id=1))
    assert code == 0 and said in out and 'nothing to land' not in out
    assert facts(folder) == ([] if why else [('committed', tip)])


def test_done_on_a_main_tree_at_an_older_commit_records_no_landed_work_as_new(board, tmp_path, capsys):
    folder, tree = board
    older = git_ok(folder, 'rev-parse', 'HEAD')
    git_ok(folder, 'merge', '-q', '--ff-only', committed(tree, 'b.txt', 'B'))
    git_ok(folder, 'checkout', '-q', '--detach', older)
    started(tmp_path, capsys)
    code, out = done(tmp_path, capsys)
    assert code == 0 and facts(folder) == []
    assert pi_tree.TIP_UNREAD.format(role=ROLE, why=pi_tree.NO_BRANCH) in out


def test_done_same_tip_on_two_jobs_and_on_a_reopened_one(board, tmp_path, capsys):
    folder, tree = board
    tip = committed(tree, 'b.txt', 'B')
    started(tmp_path, capsys, 1)
    assert done(tmp_path, capsys, 1)[0] == 0
    started(tmp_path, capsys, 2)
    code, out = done(tmp_path, capsys, 2)
    assert code == 0 and pi_tree.TIP_RECORDED.format(role=ROLE, short=tip[:12], id=2) in out
    assert facts(folder, 1) == [('committed', tip)] and facts(folder, 2) == [('committed', tip)]
    with sessions._writing(folder) as conn:
        store.reopen_job(conn, 1, STAMP, 'command')
    code, out = done(tmp_path, capsys, 1)
    assert code == 0 and pi_tree.TIP_KNOWN.format(role=ROLE, short=tip[:12], id=1) in out
    assert facts(folder, 1) == [('committed', tip)]


def test_briefing_done_line_asks_for_the_report_only():
    briefing = sessions_outside.PI.texts.briefing
    assert '- a job finished, report in F (scratch folder):' in briefing and 'rev-parse' not in briefing


def test_done_reads_the_target_before_its_write_transaction(board, tmp_path, capsys, monkeypatch):
    """Spec D7: git is read before the transaction (a hung git must not hold the database write lock)."""
    inside = []
    real_writing = sessions_outside._writing

    @contextlib.contextmanager
    def tracked(project):
        inside.append(True)
        try:
            with real_writing(project) as conn:
                yield conn
        finally:
            inside.pop()

    seen = []
    real_target = pi_tree.target_of
    monkeypatch.setattr(sessions_outside_verbs, '_writing', tracked)
    monkeypatch.setattr(pi_tree, 'target_of', lambda project: seen.append(bool(inside)) or real_target(project))
    started(tmp_path, capsys)
    code, out = done(tmp_path, capsys)
    assert code == 0 and pi_tree.TIP_NONE.format(role=ROLE, target='main') in out
    assert seen and not any(seen)

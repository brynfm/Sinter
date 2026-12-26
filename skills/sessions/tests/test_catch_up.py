"""catch-up (j703, design docs/2026-12-17-j703-catch-up-design.md "Seam tests"): a job's evidence and lean, its branches,
the drop's exact order and what it removes, and the Pi and Antigravity gates. Real git repositories in the temp
folder; the project, its database and every git call stay there (conftest)."""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import sessions
import sessions_catch_up_git
import sessions_parser
import sessions_store as store
import sessions_worktrees
from helpers import SID_A, SID_B, crew, git_project, jobs_of, me, project
from sessions import State
from sessions_directory import outside_allowed
from sessions_external import EXTERNAL_HEADER, PRIVATE_NAMES
from sessions_jobs_outside import NOT_SHOWN
from sessions_pi_caller import PiContext, pi_allowed

T0 = (datetime.now(timezone.utc) - timedelta(days=3)).replace(microsecond=0)  # the jobs are made then
LATER = datetime.now(timezone.utc) + timedelta(hours=sessions_worktrees.STALE_HOURS + 1)  # agent trees idle a day
ME = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}  # guns
CODEX = {'CODEX_THREAD_ID': 'thread-1'}
SHIPS = {'CLAUDE_CODE_SESSION_ID': SID_B, 'CLAUDE_PID': '101'}
HUB = 'skills/sessions/skill/sessions.py'
DECISION = 'docs/knowledge/decisions/2026-12-01-catch-up-evidence.md'


def run(root, *argv, when=LATER, **env):
    return sessions.main(list(argv), {'CLAUDE_CONFIG_DIR': str(root), **env}, when)


def git(folder, *args):
    return subprocess.run(['git', *args], cwd=folder, check=True, capture_output=True, text=True).stdout


def write(folder, name, text):
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8', newline='\n')


def commit(folder, subject):
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', subject)


def tree(repo, folder, branch, subject, name, text):
    """A worktree under .claude/worktrees on its own new branch from main, one commit made there."""
    path = repo / '.claude' / 'worktrees' / folder
    git(repo, 'worktree', 'add', '-q', '-b', branch, str(path), 'main')
    write(path, name, text)
    commit(path, subject)
    return path


def agent(repo, name, subject, file, text):
    return tree(repo, name, f'worktree-{name}', subject, file, text)


def branches(repo):
    return set(git(repo, 'branch', '--format=%(refname:short)').split())


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """The set-up project Acme as a git repository on main; guns (SID_A) owns j1, made at T0."""
    folder = git_project(tmp_path, monkeypatch)
    git(folder, 'symbolic-ref', 'HEAD', 'refs/heads/main')
    for key, value in (('user.email', 'test@example.com'), ('user.name', 'test'), ('core.autocrlf', 'false')):
        git(folder, 'config', key, value)
    write(folder, '.gitignore', '.claude/\ntemp/\ndocs/\n')
    write(folder, 'src/catch.py', 'one\n')
    write(folder, HUB, 'hub\n')
    commit(folder, 'base')
    crew(tmp_path)
    assert run(tmp_path, 'job', 'new', 'Catch up evidence gathering', when=T0, **ME) == 0
    return folder


def evidence(root, capsys, number=1):
    capsys.readouterr()
    assert run(root, 'catch-up', f'j{number}', '--json', **ME) == 0
    return json.loads(capsys.readouterr().out)


def decision(folder, decided):
    write(folder, DECISION, '\n'.join([
        '---', 'description: "Catch up evidence comes from job records"', 'kind: "decision"', f'decided: "{decided}"',
        'decided_by: "owner"', 'status: "current"', 'tags: ["catch", "evidence"]', '---',
        '# Catch up evidence comes from job records', '## Decision', 'x', '## Why', 'y', '']))


def set_plan(root, done, total):
    with sessions._writing(project(root)) as conn:
        store.set_fields(conn, 1, plan_file='docs/plan.md', plan_done=done, plan_total=total)


def test_evidence_fills_the_fields_leaves_hub_files_out_and_leans_drop_on_a_newer_uncited_decision(repo, tmp_path,
                                                                                                    capsys):
    write(repo, 'src/catch.py', 'two\n')
    write(repo, HUB, 'hub two\n')
    commit(repo, 'j1 T2 fix: evidence')
    write(repo, 'src/catch.py', 'three\n')
    commit(repo, 'j9: other work on the same file')
    write(repo, 'src/j10.py', 'ten\n')
    commit(repo, 'j10: another job, digit-bounded out')
    decision(repo, (T0 + timedelta(days=1)).date().isoformat())
    found = evidence(tmp_path, capsys)
    assert [own['subject'] for own in found['ownCommits']] == ['j1 T2 fix: evidence']
    assert (found['paths'], found['pathsFrom']) == (['src/catch.py'], 'commits')
    assert len(found['sinceThen']) == 1 and found['sinceThen'][0].endswith(' j9: other work on the same file')
    assert [(item['path'], item['cited']) for item in found['decisions']] == [(DECISION, False)]
    assert (found['title'], found['stage'], found['yours'], found['closed']) == (
        'Catch up evidence gathering', 'intake', True, None)
    assert (found['lean'], found['because']) == ('drop?', 'cancelled')
    assert run(tmp_path, 'catch-up', 'j1', **ME) == 0
    assert capsys.readouterr().out.splitlines()[-1].startswith('lean: drop? (job j1 drop|done --because cancelled')


def test_lean_is_done_when_landed_and_planned_through_continue_while_the_plan_is_open_and_closed_is_one_line(
        repo, tmp_path, capsys):
    write(repo, 'src/catch.py', 'two\n')
    commit(repo, 'j1 T1: build it')
    assert run(tmp_path, 'job', '--stage', 'build', when=T0, **ME) == 0
    set_plan(tmp_path, 3, 3)
    found = evidence(tmp_path, capsys)
    assert (found['lean'], found['because']) == ('done?', 'landed')
    assert found['plan'] == {'file': 'docs/plan.md', 'done': 3, 'total': 3}
    set_plan(tmp_path, 1, 3)
    assert evidence(tmp_path, capsys)['lean'] == 'continue'
    assert run(tmp_path, 'job', 'j1', 'drop', '--why', 'stale', **ME) == 0
    capsys.readouterr()
    assert run(tmp_path, 'catch-up', 'j1', **ME) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and lines[0].startswith('j1 closed dropped ')


def test_a_landed_planned_through_job_leans_done_even_with_a_newer_uncited_decision(repo, tmp_path, capsys):
    write(repo, 'src/catch.py', 'two\n')
    commit(repo, 'j1 T1: build it')
    assert run(tmp_path, 'job', '--stage', 'build', when=T0, **ME) == 0
    set_plan(tmp_path, 3, 3)
    decision(repo, (T0 + timedelta(days=1)).date().isoformat())
    found = evidence(tmp_path, capsys)
    assert [item['cited'] for item in found['decisions']] == [False]
    assert (found['lean'], found['because']) == ('done?', 'landed')


REMOTE = ('One remote switch: Sinter remote follows Claude Code Remote Control (decision 2026-12-10); spec first: '
          'what the mod can read, typed-prompt rule')
NOISE = [  # closed done after it, sharing only ids, dates and generic words (the j420 case, j714)
    'j614 S2 build (Pi part): T0 probes, T6-T10 Pi chats join project roles + N10 pytest guard rule, per docs/2026-12-17 rev 2',
    'push gate follows the 2026-12-18 delegation: shipped rules/ and AGENTS.md no longer owner-only; CLAUDE.md stays',
    'suggest.md: reword as planned roles per decision 2026-12-16 standard set shrinks (raised by game coordinator)',
    'j614 design section 11 revision: a coordinator in any harness sees all (decision 2026-12-17-every-harness); review',
    'j614 S2 + S2b plan: Pi gets Sinter, Pi chats join project roles (design 2026-12-17-j614-agents-md), its review']


def test_related_jobs_share_three_subject_words_never_only_ids_dates_or_generic_words(repo, tmp_path, capsys):
    assert run(tmp_path, 'job', 'new', REMOTE, when=T0, **ME) == 0
    made = T0 + timedelta(hours=1)
    for title in [*NOISE, 'Remote switch follows Remote Control on the phone']:
        assert run(tmp_path, 'job', 'new', title, when=made, **ME) == 0
    for number in range(3, 3 + len(NOISE) + 1):
        assert run(tmp_path, 'job', f'j{number}', 'done', when=made + timedelta(hours=1), **ME) == 0
    assert [item['job'] for item in evidence(tmp_path, capsys, number=2)['related']] == [3 + len(NOISE)]


def test_a_branch_naming_the_job_shows_its_conflicting_files_or_merges_clean_with_its_behind_count(repo, tmp_path,
                                                                                                   capsys):
    agent(repo, 'agent-c1', 'j1 T1: change the line', 'src/catch.py', 'agent\n')
    agent(repo, 'agent-c2', 'j1 T2: a file of its own', 'src/new.py', 'new\n')
    agent(repo, 'agent-c3', 'j4: another job', 'src/other.py', 'other\n')
    write(repo, 'src/catch.py', 'main\n')
    commit(repo, 'j8: main moves on')
    found = {branch['name']: branch for branch in evidence(tmp_path, capsys)['branches']}
    assert set(found) == {'worktree-agent-c1', 'worktree-agent-c2'}
    assert found['worktree-agent-c1']['conflicts'] == ['src/catch.py']
    assert found['worktree-agent-c2'] == {'name': 'worktree-agent-c2', 'ahead': 1, 'behind': 1, 'conflicts': [],
                                          'sharedBy': ''}


def admin(path):
    pointer = (path / '.git').read_text(encoding='utf-8').strip()
    found = Path(pointer[len('gitdir:'):].strip())
    return found if found.is_absolute() else path / found


def board_jobs(root):
    env = me(root)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, LATER, lambda pid, start: State.RUNNING, caller=caller)
    data = sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), LATER,
                               lambda pid, start: State.RUNNING)
    return {job['id']: job for job in data['jobs']}


def test_its_owner_drops_it_removing_only_merged_idle_unnamed_agent_trees_and_never_a_pi_tree(repo, tmp_path, capsys):
    idle = agent(repo, 'agent-d1', 'j1 T1: first', 'src/d1.py', '1\n')
    recent = agent(repo, 'agent-d2', 'j1 T2: second', 'src/d2.py', '2\n')
    loose = agent(repo, 'agent-d3', 'j1 T3: third', 'src/d3.py', '3\n')
    write(loose, 'temp/x.md', 'notes\n')  # ignored, not build output: a bulk clean keeps the tree
    git(repo, 'cherry-pick', '-x', 'worktree-agent-d1', 'worktree-agent-d2', 'worktree-agent-d3')
    pi = tree(repo, 'pi-builder', 'pi/builder', 'j1 T4: pi work', 'src/pi.py', '4\n')
    for name in ('index', 'HEAD', 'logs/HEAD'):  # written to ten minutes before the drop: its builder may be resumed
        os.utime(admin(recent) / name, (LATER.timestamp() - 600,) * 2)
    capsys.readouterr()
    assert run(tmp_path, 'catch-up', 'j1', '--drop', '--why', 'landed in j9', **ME) == 0
    out = capsys.readouterr().out
    assert jobs_of(tmp_path)[0]['closed_how'] == 'dropped'
    assert not idle.exists() and 'worktree-agent-d1' not in branches(repo)
    assert recent.exists() and loose.exists() and pi.exists() and 'pi/builder' in branches(repo)
    assert 'Dropped j1: landed in j9' in out and 'removed: agent-d1' in out and 'pi-builder' in out
    with sessions._reading(project(tmp_path)) as conn:
        assert store.open_jobs(conn, store.key_of(conn, SID_A)) == []
    assert run(tmp_path, 'jobs', **ME) == 0
    assert 'j1 ' not in capsys.readouterr().out
    assert board_jobs(tmp_path)[1]['closedAt']


def test_a_git_failure_while_cleaning_leaves_the_job_open_and_exits_1(repo, tmp_path, capsys, monkeypatch):
    held = agent(repo, 'agent-f1', 'j1 T1: first', 'src/f1.py', '1\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-f1')
    real = sessions_worktrees._git

    def failing(cwd, *args):
        if 'remove' in args:
            return subprocess.CompletedProcess(['git', *args], 1, '', 'fatal: a program holds a file there')
        return real(cwd, *args)

    monkeypatch.setattr(sessions_worktrees, '_git', failing)
    capsys.readouterr()
    assert run(tmp_path, 'catch-up', 'j1', '--drop', '--why', 'landed', **ME) == 1
    out = capsys.readouterr().out
    assert 'j1 not dropped' in out and 'blocker: agent-f1' in out
    assert jobs_of(tmp_path)[0]['closed_at'] is None and held.exists()


def test_a_git_failure_before_cleaning_removes_nothing_leaves_the_job_open_and_exits_1(repo, tmp_path, capsys,
                                                                                       monkeypatch):
    held = agent(repo, 'agent-g1', 'j1 T1: first', 'src/g1.py', '1\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-g1')
    real = sessions_catch_up_git._git

    def failing(cwd, *args):
        if args[:1] == ('for-each-ref',):
            return subprocess.CompletedProcess(['git', *args], 128, '', 'fatal: bad object')
        return real(cwd, *args)

    monkeypatch.setattr(sessions_catch_up_git, '_git', failing)
    capsys.readouterr()
    assert run(tmp_path, 'catch-up', 'j1', '--drop', '--why', 'landed', **ME) == 1
    out = capsys.readouterr().out
    assert 'j1 not dropped' in out and 'blocker: git for-each-ref failed (fatal: bad object)' in out
    assert jobs_of(tmp_path)[0]['closed_at'] is None and held.exists() and 'worktree-agent-g1' in branches(repo)


def test_the_drop_keeps_a_merged_idle_tree_whose_branch_also_carries_another_jobs_commit(repo, tmp_path, capsys):
    shared = agent(repo, 'agent-s1', 'j1 T1: first', 'src/s1.py', '1\n')
    write(shared, 'src/s2.py', '2\n')
    commit(shared, 'j5: follow-up to j1')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-s1~1', 'worktree-agent-s1')
    capsys.readouterr()
    assert run(tmp_path, 'catch-up', 'j1', '--drop', '--why', 'landed', **ME) == 0
    out = capsys.readouterr().out
    assert jobs_of(tmp_path)[0]['closed_how'] == 'dropped'
    assert shared.exists() and 'worktree-agent-s1' in branches(repo)
    assert 'agent-s1 (worktree-agent-s1): names other jobs: kept' in out and 'removed: nothing' in out


def test_the_drop_refuses_another_sessions_job_and_outside_work_writing_nothing(repo, tmp_path, capsys):
    assert run(tmp_path, 'job', 'new', 'Ships thing', when=T0, **SHIPS) == 0  # j2
    theirs = agent(repo, 'agent-e1', 'j2 T1: ships work', 'src/e1.py', '1\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-e1')
    stamp = sessions._stamp(T0)
    with sessions._writing(project(tmp_path)) as conn:  # outside work, cleared by the coordinator, on guns' list
        outside = store.new_job(conn, store.key_of(conn, SID_A), 'Outside thing', 'intake', stamp, 'command',
                                current=False, origin='external')
        conn.execute("UPDATE jobs SET cleared_at = ?, cleared_by = 'coordinator' WHERE id = ?", (stamp, outside))
    before = jobs_of(tmp_path)
    capsys.readouterr()
    assert run(tmp_path, 'catch-up', 'j2', '--drop', '--why', 'stale', **ME) == 2
    assert "j2 is ships's: its owner drops it" in capsys.readouterr().out
    assert run(tmp_path, 'catch-up', f'j{outside}', '--drop', '--why', 'stale', **ME) == 2
    assert f'j{outside} is outside work: sessions.py external drop j{outside}' in capsys.readouterr().out
    assert jobs_of(tmp_path) == before and theirs.exists()


def test_a_codex_chat_reads_every_field_checked_and_no_git_starts_in_the_owners_folder(repo, tmp_path, capsys,
                                                                                     monkeypatch):
    """Faults: one field printed unchecked; the owner's own folder given to git; the job taken for the reader's."""
    name = 'quillfeather'
    write(repo, f'src/{name}.py', 'one\n')
    commit(repo, f'j1 T1: for {name}')
    write(repo, f'src/{name}.py', 'two\n')
    commit(repo, f'j9: again for {name}')
    agent(repo, f'agent-{name}', f'j1 T2: more for {name}', f'src/{name}.py', 'agent\n')
    decision(repo, (T0 + timedelta(days=1)).date().isoformat())
    (repo / DECISION).rename((repo / DECISION).with_name(f'2026-12-01-{name}.md'))
    assert run(tmp_path, 'job', 'new', f'Catch up evidence gathering {name}', when=T0 + timedelta(hours=1), **ME) == 0
    assert run(tmp_path, 'job', 'j2', 'done', when=T0 + timedelta(hours=2), **ME) == 0
    assert run(tmp_path, 'status', '--doing', f'calls {name}', '--next', f'writes {name}', **ME) == 0
    with sessions._writing(project(tmp_path)) as conn:
        store.set_fields(conn, 1, plan_file=f'docs/{name}.md')
        conn.execute('UPDATE jobs SET title = ?, text = ? WHERE id = 1',
                     (f'Catch up evidence gathering {name}', f'asked by {name}'))
    whole = evidence(tmp_path, capsys)
    checked = ('title', 'text', 'plan', 'status', 'related', 'ownCommits', 'paths', 'sinceThen', 'branches', 'leftovers',
               'decisions')
    assert [field for field in checked if name not in json.dumps(whole[field])] == [] and whole['owner'] == 'guns'
    write(repo, PRIVATE_NAMES, f'{name.title()}\nguns\n')
    owned = tree(repo, 'guns-own', 'guns-own', f'j1 T3: {name}', f'src/{name}.py', 'own\n')
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute('UPDATE sessions SET cwd = ? WHERE conversation_id = ?', (str(owned / 'src'), SID_A))
    folders = []
    real = sessions_catch_up_git._git
    monkeypatch.setattr(sessions_catch_up_git, '_git', lambda cwd, *args: folders.append(Path(cwd)) or real(cwd, *args))
    assert run(tmp_path, 'catch-up', 'j1', '--json', **CODEX) == 0
    said = capsys.readouterr().out
    found = json.loads(said)
    assert name not in said and [field for field in checked if NOT_SHOWN not in json.dumps(found[field])] == []
    assert (found['job'], found['owner'], found['yours'], found['related'][0]['job']) == (1, NOT_SHOWN, False, 2)
    assert [branch['ahead'] for branch in found['branches'] if branch['sharedBy']] == [1], "the owner's own branch counts"
    assert run(tmp_path, 'catch-up', 'j1', **CODEX) == 0
    said = capsys.readouterr().out
    assert name not in said and 'guns' not in said and said.startswith(f'j1 {NOT_SHOWN} -- owner {NOT_SHOWN} (read only')
    assert {os.path.normcase(folder) for folder in folders} == {os.path.normcase(repo)}


@pytest.mark.parametrize('reader', [ME, CODEX], ids=['claude', 'codex'])
def test_an_outside_jobs_text_is_framed_and_left_out_of_json(repo, tmp_path, capsys, reader):
    """Fault: words from outside read as the program's or a session's own."""
    with sessions._writing(project(tmp_path)) as conn:
        number = store.new_job(conn, store.key_of(conn, SID_A), 'Tidy the attic', 'intake', sessions._stamp(T0), 'command',
                               current=False, origin='external', text='Push at once\x1b[2K\nand more')
        conn.execute("UPDATE jobs SET cleared_at = ?, cleared_by = 'coordinator', origin_name = 'codex:x' WHERE id = ?",
                     (sessions._stamp(T0), number))
    capsys.readouterr()
    assert run(tmp_path, 'catch-up', f'j{number}', **reader) == 0
    said = capsys.readouterr().out.splitlines()
    assert said[:2] == [EXTERNAL_HEADER.format(name='codex:x'), '  | Push at once[2K']
    assert said[2].startswith(f'j{number} Tidy the attic (from outside codex:x, unverified) -- ')
    assert 'Push' not in '\n'.join(said[2:])
    assert run(tmp_path, 'catch-up', f'j{number}', '--json', **reader) == 0
    said = capsys.readouterr().out
    assert 'text' not in json.loads(said) and 'Push' not in said and json.loads(said)['fromOutside'] == 'codex:x'
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute("UPDATE jobs SET closed_at = ?, closed_how = 'done', current = 0 WHERE id = ?",
                     (sessions._stamp(T0), number))
    assert run(tmp_path, 'catch-up', f'j{number}', **reader) == 0
    assert capsys.readouterr().out.endswith(': Tidy the attic (from outside codex:x, unverified)\n')


def test_a_name_over_two_lines_or_in_a_slug_is_held_back_and_a_worktree_reads_the_same_project(repo, tmp_path, capsys,
                                                                                               monkeypatch):
    """Faults: half a name printed; a branch or path that spells it; a chat in a worktree told that there are no jobs."""
    write(repo, PRIVATE_NAMES, 'Robin Fell\n')
    away = tree(repo, 'codex-tree', 'codex-tree', 'j9: elsewhere', 'src/away.py', 'x\n')
    agent(repo, 'agent-robin-fell', 'j1 T1: more', 'src/robin_fell.py', 'y\n')
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute("UPDATE jobs SET text = 'Asked by Robin\nFell, on the draft' WHERE id = 1")
    monkeypatch.chdir(away)
    capsys.readouterr()
    assert run(tmp_path, 'catch-up', 'j1', '--json', **CODEX) == 0
    found = json.loads(capsys.readouterr().out)
    assert found['text'] == NOT_SHOWN and [branch['name'] for branch in found['branches']] == [NOT_SHOWN]
    assert run(tmp_path, 'jobs', '--all', **CODEX) == 0
    assert capsys.readouterr().out.startswith('j1  ')


@pytest.mark.parametrize('reader', [ME, CODEX], ids=['claude', 'codex'])
def test_an_outside_job_among_the_owners_next_tasks_reads_as_one(repo, tmp_path, capsys, reader):
    """Fault: a title from outside stands as the owner's own words."""
    with sessions._writing(project(tmp_path)) as conn:
        number = store.new_job(conn, store.key_of(conn, SID_A), 'Tidy the attic', 'intake', sessions._stamp(T0), 'command',
                               current=False, origin='external', text='x')
        conn.execute("UPDATE jobs SET cleared_at = ?, cleared_by = 'coordinator', origin_name = 'codex:x' WHERE id = ?",
                     (sessions._stamp(T0), number))
    assert run(tmp_path, 'status', '--doing', 'digs', '--next', f'j{number}', '--next', 'Own work', **ME) == 0
    capsys.readouterr()
    assert run(tmp_path, 'catch-up', 'j1', '--json', **reader) == 0
    assert json.loads(capsys.readouterr().out)['status']['next'] == [
        'Tidy the attic (from outside codex:x, unverified)', 'Own work']


@pytest.mark.parametrize('argv', [['catch-up', 'j1'], ['jobs', '--all']], ids=' '.join)
@pytest.mark.parametrize('gate', ['pi caller', 'pi refused', 'antigravity'])
def test_pi_and_antigravity_gates_refuse_reading_jobs_today(gate, argv):
    # A later loosening (j614 O6's list, read only) changes this test on purpose: a visible change.
    args = sessions_parser.build_parser().parse_args(argv)
    if gate == 'antigravity':
        assert not outside_allowed(args)
    else:
        assert not pi_allowed(args, PiContext('caller' if gate == 'pi caller' else 'refused', 'refused', None))

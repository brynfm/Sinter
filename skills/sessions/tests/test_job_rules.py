"""Which stage a skill, plan script or gate command moves a session's job to, and which job (spec 2026-10-15
"Stage 2": what moves a stage, plan rules, J4, J5)."""
import re
import sys
from pathlib import Path

import pytest

import sessions_jobs as jobs
import sessions_store as store
from helpers import SID_A

STAMP = '2026-10-15T10:00:00Z'
GATES = [r'Scripts[\\/]gates\.ps1\b(?!.*-WhatIf).*-All\b', r'Scripts[\\/]netcheck\.ps1\b']


@pytest.fixture
def db(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    return conn, store.party(conn, SID_A, 'guns'), tmp_path


def skill(name, args=''):
    return jobs.Event(kind='skill', skill=name, args=args)


def shell(command, result=''):
    return jobs.Event(kind='shell', command=command, result_text=result)


def apply(db, event):
    conn, owner, root = db
    return jobs.apply_event(conn, owner, event, STAMP, root, root, GATES)


def current(db):
    conn, owner, _ = db
    return store.current_job(conn, owner)


def plan(root, name='plan.md', tasks=12, title='Fit the gun'):
    body = [f'# {title}', '', '```', '### Task 99: inside a fence', '```']
    body += [f'### Task {n}: step {n}' for n in range(1, tasks + 1)]
    (root / name).write_text('\n'.join(body) + '\n', encoding='utf-8')
    return name


@pytest.mark.parametrize('command, found', [
    ('bash "/c/Users/Robin/.claude/plugins/superpowers/skills/executing-plans/scripts/task-start" plan.md 3',
     [('task-start', ('plan.md', '3'))]),
    ("task-brief 'docs/my plan.md' 2", [('task-brief', ('docs/my plan.md', '2'))]),
    ('cd sub && bash scripts/task-start plan.md 1 2>&1 | tail -5', [('task-start', ('plan.md', '1'))]),
    ('task-done plan.md 3 abc123 -- python -m pytest tests -q', [('task-done', ('plan.md', '3', 'abc123'))]),
    ("python - <<'EOF'\ntask-start plan.md 1\nEOF", []),
    ('ls  # task-start plan.md 1', []),
    ('echo task-start plan.md 1', []),
    ('sh review-package plan.md abc HEAD; git log', [('review-package', ('plan.md', 'abc', 'HEAD'))]),
    ('bash scripts/task-start \\\n  plan.md 3', [('task-start', ('plan.md', '3'))]),
    ('bash -c "task-start plan.md 3"', [('task-start', ('plan.md', '3'))]),
    ('VAR=1 bash -x scripts/task-start plan.md 3', [('task-start', ('plan.md', '3'))]),
    ("python -c \"print('a<<b')\"\ntask-start plan.md 1", [('task-start', ('plan.md', '1'))]),
    ("cat <<< 'x'\ntask-start plan.md 1", [('task-start', ('plan.md', '1'))]),
    ('task-brief -C sub plan.md 3', [('task-brief', ('plan.md', '3'))]),  # superpowers 7.0.2: -C DIR first
    ('bash scripts/review-package -C sub plan.md abc HEAD', [('review-package', ('plan.md', 'abc', 'HEAD'))]),
])
def test_an_invocation_is_a_plan_script_in_command_position(tmp_path, command, found):
    assert [(i.script, i.args) for i in jobs.parse_shell(command, tmp_path).invocations] == found


def test_a_cd_before_an_invocation_is_where_its_plan_resolves(tmp_path):
    assert jobs.parse_shell('cd sub && task-start plan.md 1', tmp_path).invocations[0].folder == tmp_path / 'sub'


def test_a_dash_c_folder_is_where_its_plan_resolves_and_a_cd_before_it_counts(tmp_path):
    assert jobs.parse_shell('task-brief -C sub plan.md 3', tmp_path).invocations[0].folder == tmp_path / 'sub'
    found = jobs.parse_shell('cd a && review-package -C ../b plan.md abc HEAD', tmp_path).invocations[0]
    assert found.folder == tmp_path / 'b' and found.args == ('plan.md', 'abc', 'HEAD')


def test_dash_c_is_read_only_where_the_script_takes_it(tmp_path):
    # task-start and task-done (executing-plans) have no -C: their words stay as written.
    assert jobs.parse_shell('task-start -C sub plan.md 3', tmp_path).invocations[0].args == ('-C', 'sub', 'plan.md', '3')


@pytest.mark.parametrize('command, matched', [
    (r'Scripts\gates.ps1 -All', True),
    (r'& "Scripts\gates.ps1" -All -Verbose', True),
    (r'Scripts\gates.ps1 -All -WhatIf', False),
    (r'Scripts\gates.ps1 -WhatIf -All', False),
    (r'Scripts\netcheck.ps1', True),
    (r'Scripts\test.ps1 -Filter X', False),
    ("cat > x.txt <<'EOF'\nScripts\\netcheck.ps1\nEOF", False),
    ("$text = @'\nScripts\\netcheck.ps1\n'@", False),
    (r'git log  # Scripts\netcheck.ps1', False),
    (r'task-done plan.md 3 abc -- Scripts\gates.ps1 -All', False),
    (r'grep -rn "Scripts\gates.ps1 -All" docs/', False),
    (r'git commit -m "gates: Scripts\gates.ps1 -All green" -- x.md', False),
    (r'head -50 Scripts/netcheck.ps1', False),
    (r'Get-Content Scripts\netcheck.ps1 -TotalCount 60', False),
    (r'(Get-Item Scripts\netcheck.ps1).LastWriteTime', False),
    (r'wc -l Scripts/netcheck.ps1', False),
    (r'Copy-Item Scripts\netcheck.ps1 x', False),
    (r'code Scripts\netcheck.ps1', False),
    (r'.\Scripts\gates.ps1 -All', True),
    (r'C:\Dev\Acme\Scripts\netcheck.ps1 -LagMs 120', True),
    (r'pwsh -File Scripts\netcheck.ps1', True),
    (r'powershell -ExecutionPolicy Bypass -File Scripts\gates.ps1 -All', True),
    (r'Scripts\gates.ps1 -All -Verbose 2>&1 | Tee-Object x', True),
    (r'bash -c "Scripts/netcheck.ps1"', True),
    (r'Scripts\gates.ps1 -All; Scripts\other.ps1 -WhatIf', True),
    (r'Scripts\gates.ps1 -Verbose; Get-X -All', False),
    ("python -c \"print('a<<b')\"\nScripts\\netcheck.ps1", True),
])
def test_a_gate_pattern_meets_the_command_not_its_heredocs_comments_or_task_dones_test(tmp_path, command, matched):
    # R20, R36: a pattern counts only where its match starts in a command's command word, each command alone.
    assert jobs.parse_shell(command, tmp_path).meets(GATES) is matched


def test_a_plans_tasks_are_counted_outside_fences_and_its_title_read(tmp_path):
    assert jobs.plan_facts(tmp_path / plan(tmp_path, tasks=12)) == (12, 'Fit the gun')
    assert jobs.plan_facts(tmp_path / 'missing.md') == (None, None)


def test_a_plan_inside_the_project_is_kept_relative_with_slashes_and_one_outside_absolute(tmp_path):
    root = tmp_path / 'project'
    assert jobs.plan_file('docs/plan.md', root / 'docs' / '..', root)[0] == 'docs/plan.md'
    assert jobs.plan_file(str(root / 'docs' / 'plan.md'), tmp_path, root)[0] == 'docs/plan.md'
    assert jobs.plan_file('other/plan.md', tmp_path, root)[0] == (tmp_path / 'other' / 'plan.md').as_posix()


@pytest.mark.skipif(sys.platform != 'win32', reason="Git Bash's drive paths are Windows'")
def test_a_git_bash_drive_path_is_a_windows_path():
    assert jobs.windows_path('/c/Dev/Sinter/plan.md') == 'C:/Dev/Sinter/plan.md'


def test_a_relative_plan_the_folder_cannot_read_is_read_from_the_root(tmp_path):
    # R33: an earlier Bash call's `cd` moved the shell; the record's folder is elsewhere.
    (tmp_path / 'docs').mkdir()
    plan(tmp_path / 'docs')
    assert jobs.plan_file('docs/plan.md', tmp_path / 'elsewhere', tmp_path) == ('docs/plan.md',
                                                                                tmp_path / 'docs' / 'plan.md')


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows paths ignore case')
def test_a_plan_spelled_in_another_case_is_the_same_job(db):
    conn, owner, root = db
    name = plan(root)
    apply(db, shell(f'task-start {name} 1'))
    apply(db, shell(f'task-start {name.upper()} 2'))
    assert [(j['id'], j['plan_task']) for j in store.open_jobs(conn, owner)] == [(1, 2)]


@pytest.mark.parametrize('name, stage', sorted(jobs.SKILL_STAGES.items()))
def test_each_workflow_skill_starts_its_job_at_its_stage(db, name, stage):
    assert apply(db, skill(f'superpowers:{name}', 'A job')) == [f'j1: new at {stage}']


def test_a_workflow_skill_with_no_current_job_starts_one_at_its_stage_titled_by_its_arguments(db):
    assert apply(db, skill('superpowers:brainstorming', 'Jobs on the board\nmore')) == ['j1: new at spec']
    job = current(db)
    assert (job['title'], job['stage'], job['origin'], job['current']) == ('Jobs on the board', 'spec', 'request', 1)


def test_a_skill_with_no_arguments_starts_an_untitled_job(db):
    apply(db, skill('writing-plans'))
    assert current(db)['title'] == 'untitled (writing-plans)'
    assert jobs.UNTITLED.fullmatch(current(db)['title'])


def test_a_later_stage_moves_the_current_job_forward_and_an_unmapped_skill_nothing(db):
    apply(db, skill('brainstorming', 'A'))
    assert apply(db, skill('superpowers:writing-plans')) == ['j1: spec -> plan']
    assert apply(db, skill('superpowers:writing-plans')) == []
    assert apply(db, skill('frontend-design')) == []
    conn, _, _ = db
    assert [h['by'] for h in store.history(conn, 1)] == ['mod', 'command', 'mod']  # j478 B: its current row


def test_an_earlier_stage_skill_starts_a_new_job_and_sets_the_current_one_aside(db):
    apply(db, skill('executing-plans', 'Build A'))
    assert apply(db, skill('brainstorming', 'B')) == ['j2: new at spec']
    conn, _, _ = db
    assert store.job(conn, 1)['set_aside'] == STAMP and current(db)['id'] == 2


def test_a_build_skill_resumes_a_planned_job_at_review_or_gates_without_a_new_job(db):
    conn, owner, root = db
    apply(db, shell(f'task-start {plan(root)} 1'))
    store.set_stage(conn, 1, 'gates', STAMP, 'mod')
    assert apply(db, skill('executing-plans', 'resume')) == []
    assert (current(db)['id'], current(db)['stage']) == (1, 'gates')


def test_a_gate_then_task_start_on_the_same_plan_goes_back_to_build_at_its_task(db):
    conn, owner, root = db
    name = plan(root, tasks=12)
    apply(db, shell(f'task-start {name} 6'))
    assert apply(db, shell(r'Scripts\gates.ps1 -All')) == ['j1: build -> gates']
    assert apply(db, shell(f'task-start {name} 7')) == ['j1: gates -> build']
    job = current(db)
    assert (job['stage'], job['plan_task'], job['plan_total'], job['plan_file']) == ('build', 7, 12, 'plan.md')


def test_two_plans_alternating_are_two_jobs_each_with_its_own_progress(db):
    conn, owner, root = db
    first, second = plan(root, 'one.md', 4, 'One'), plan(root, 'two.md', 6, 'Two')
    apply(db, shell(f'task-start {first} 1'))
    apply(db, shell(f'task-start {second} 2'))
    assert apply(db, shell(f'task-brief {first} 3')) == ['j1: current']
    rows = {r['title']: r for r in store.open_jobs(conn, owner)}
    assert set(rows) == {'One', 'Two'}
    assert (rows['One']['current'], rows['One']['plan_task'], rows['One']['plan_done'],
            rows['One']['plan_total']) == (1, 3, 2, 4)
    assert (rows['Two']['current'], rows['Two']['plan_task'], rows['Two']['plan_total']) == (0, 2, 6)


def test_a_plan_attaches_to_a_current_job_that_has_none(db):
    apply(db, skill('writing-plans', 'Fit the gun'))
    conn, owner, root = db
    assert apply(db, shell(f'task-start {plan(root)} 1')) == ['j1: plan -> build']
    assert (current(db)['id'], current(db)['plan_file']) == (1, 'plan.md')


def test_task_done_counts_only_once_the_ledger_records_it(db):
    conn, owner, root = db
    name = plan(root)
    apply(db, shell(f'task-start {name} 3'))
    assert apply(db, shell(f'task-done {name} 3 abc -- pytest', 'tests failed')) == []
    assert current(db)['plan_done'] is None
    apply(db, shell(f'task-done {name} 3 abc -- pytest', '1 passed\nledger: Task 3: complete (commits a..b)'))
    assert (current(db)['plan_done'], current(db)['plan_task']) == (3, 3)


def test_task_done_after_a_gate_leaves_the_job_at_gates(db):
    # R22: only task-start and task-brief go back to build; a task-done after the last task's gates is no new work.
    conn, owner, root = db
    name = plan(root, tasks=3)
    apply(db, shell(f'task-start {name} 3'))
    apply(db, shell(r'Scripts\gates.ps1 -All'))
    assert apply(db, shell(f'task-done {name} 3 abc -- pytest', 'ledger: Task 3: complete')) == []
    assert (current(db)['stage'], current(db)['plan_done']) == ('gates', 3)


@pytest.mark.parametrize('tasks, started, moved', [(None, 4, False), (12, 6, False), (12, 12, True)])
def test_review_package_moves_a_job_to_review_only_after_its_last_task(db, tasks, started, moved):
    conn, owner, root = db
    name = plan(root, tasks=tasks or 0)  # None: a readable plan with no Task heading, total unknown (J19)
    apply(db, shell(f'task-start {name} {started}'))
    apply(db, shell(f'review-package {name} abc HEAD'))
    assert current(db)['stage'] == ('review' if moved else 'build')


def test_a_gate_with_no_current_job_moves_nothing(db):
    assert apply(db, shell(r'Scripts\netcheck.ps1')) == []
    assert current(db) is None


def test_a_task_that_is_no_number_moves_nothing(db):
    assert apply(db, shell(f'task-start {plan(db[2])} x')) == []
    assert current(db) is None


@pytest.mark.parametrize('word', ['nowhere.md', '$P', '"$PLAN"'])
def test_an_unreadable_plan_no_job_holds_makes_no_job(db, word):
    # j193: `task-brief $P 7` reached the rules unexpanded and made a job titled $P
    assert apply(db, shell(f'task-brief {word} 7')) == []
    assert current(db) is None
    conn, _, _ = db
    store.new_job(conn, db[1], 'No plan yet', 'plan', STAMP, 'command', current=True)
    assert apply(db, shell(f'task-start {word} 2')) == []
    assert current(db)['plan_file'] is None


def test_a_held_plan_that_goes_unreadable_still_counts_its_tasks(db):
    root = db[2]
    name = plan(root)
    apply(db, shell(f'task-start {name} 1'))
    (root / name).unlink()
    apply(db, shell(f'task-start {name} 2'))
    assert (current(db)['plan_task'], current(db)['plan_total']) == (2, 12)


def test_an_event_reads_only_its_known_fields():
    assert jobs.read_event({'kind': 'skill', 'skill': 'brainstorming', 'args': 'x'}) == jobs.Event(
        'skill', 'brainstorming', 'x')
    assert jobs.read_event({'kind': 'shell', 'command': 'ls', 'resultText': 'r'}) == jobs.Event(
        'shell', command='ls', result_text='r')
    assert jobs.read_event({'kind': 'skill'}) is None and jobs.read_event({'kind': 'other', 'skill': 'x'}) is None
    assert jobs.read_event([]) is None


def test_the_mods_lists_are_the_rules_lists():
    # R15: the mod filters by the same skill and script names the rules map.
    source = (Path(__file__).resolve().parents[3] / 'mods' / 'coordinator' / 'hooks' / 'jobs.ts').read_text(
        encoding='utf-8')

    def listed(name):
        return re.findall(r"'([^']+)'", re.search(rf'export const {name} = \[([^\]]*)\]', source).group(1))

    assert sorted(listed('MAPPED_SKILLS')) == sorted(jobs.SKILL_STAGES)
    assert listed('PLAN_SCRIPTS') == list(jobs.SCRIPTS)


def test_a_review_skill_after_the_gates_moves_nothing(db):
    # Final review I1, R35: the review after a checkpoint's gates is the same work, not a new job.
    conn, owner, root = db
    apply(db, shell(f'task-start {plan(root)} 2'))
    apply(db, shell(r'Scripts\gates.ps1 -All'))
    assert apply(db, skill('superpowers:requesting-code-review', 'Review stage 2')) == []
    assert [(j['id'], j['stage']) for j in store.open_jobs(conn, owner)] == [(1, 'gates')]


def test_a_fix_pass_after_the_review_comes_back_to_review_at_the_next_review_package(db):
    # Final review M6, R37: plan_task is the furthest task started, so a fix through task-start 2 keeps it at 3.
    conn, owner, root = db
    name = plan(root, tasks=3)
    for task in (1, 2, 3):
        apply(db, shell(f'task-start {name} {task}'))
    apply(db, shell(f'review-package {name} abc HEAD'))
    assert apply(db, shell(f'task-start {name} 2')) == ['j1: review -> build']
    assert apply(db, shell(f'review-package {name} abc HEAD')) == ['j1: build -> review']
    assert current(db)['plan_task'] == 3

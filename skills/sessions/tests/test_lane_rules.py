"""Lane rules (`.claude/lane-rules.json`): derived files a lane owns when it touches their sources (j208 T1, spec G6)."""
import json
from pathlib import Path

import pytest

import sessions
import sessions_batch
from helpers import NOW, fresh_repo, git
from sessions_batch import PlanCheck, _Stop, check_plan
from sessions_lanes import FileSpan, LaneRules, PlanTask, load_lane_rules, with_derived

TICK = chr(96)
NL = chr(10)
TRACKED = ('tools/alpha.py', 'tools/beta.py', 'tools/gen.py', 'tools/tests/test_alpha.py', 'tools/tests/test_beta.py')
GEN_ROW = {'file': 'tools/gen.py', 'from': ['tools/alpha.py', 'tools/beta.py']}


def code(text):
    return TICK + text + TICK


def task_block(task_id, *paths):
    return ['### Task ' + task_id + ': a piece', '', '**Files:**', *['- Modify: ' + code(path) for path in paths], '']


def plan_of(*blocks):
    lines = ['# A plan', '', 'Batch: Task 1, Task 2', '']
    for block in blocks:
        lines += block
    return NL.join(lines) + NL


TWO = plan_of(task_block('1', 'tools/alpha.py'), task_block('2', 'tools/beta.py'))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    folder = fresh_repo(tmp_path, monkeypatch)
    for path in TRACKED:
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text('x' + NL, encoding='utf-8')
    git(folder, 'add', '.')
    return folder


def put_rules(folder, data):
    (folder / '.claude').mkdir(exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data)
    (folder / '.claude' / 'lane-rules.json').write_text(text, encoding='utf-8')


def batch(tmp_path, *words):
    config = tmp_path / 'config'
    config.mkdir(exist_ok=True)
    return sessions.main(['batch', *words], {'CLAUDE_CONFIG_DIR': str(config)}, NOW)


def run(tmp_path, capsys, folder, text):
    (folder / 'plan.md').write_text(text, encoding='utf-8')
    capsys.readouterr()
    status = batch(tmp_path, 'plan.md')
    return status, capsys.readouterr().out


def make_task(*spans):
    return PlanTask('1', 1, '', tuple(spans), ())


def rows(*pairs):
    return LaneRules(tuple((file, tuple(entries)) for file, entries in pairs), ())


# -- load_lane_rules ----------------------------------------------------------------------------------------------------

def test_missing_file_empty_rules(tmp_path):
    assert load_lane_rules(tmp_path) == LaneRules((), ())


def test_good_file_loaded_with_a_bom(tmp_path):
    (tmp_path / '.claude').mkdir()
    text = json.dumps({'derived': [{'file': 'a/b.json', 'from': ['a/*.py', 'c/d.py']}], 'unwatched': ['docs/**']})
    (tmp_path / '.claude' / 'lane-rules.json').write_bytes(chr(0xFEFF).encode('utf-8') + text.encode('utf-8'))
    assert load_lane_rules(tmp_path) == LaneRules((('a/b.json', ('a/*.py', 'c/d.py')),), ('docs/**',))


BAD = [
    ('{not json', 'not valid JSON'),
    ('[]', 'must be a JSON object'),
    ('{"derived": [], "other": 1}', "unknown key 'other'"),
    ('{"derived": {}}', 'derived must be a list'),
    ('{"derived": ["x"]}', 'derived[0] must be an object holding exactly file and from'),
    ('{"derived": [{"file": "a/b"}]}', 'derived[0] must be an object holding exactly file and from'),
    ('{"derived": [{"file": "a/b", "from": ["x"], "more": 1}]}', 'derived[0] must be an object holding exactly'),
    ('{"derived": [{"file": 3, "from": ["x"]}]}', 'derived[0].file must be a string'),
    ('{"derived": [{"file": "a/b", "from": []}]}', 'derived[0].from must be a non-empty list of strings'),
    ('{"derived": [{"file": "a/b", "from": "x"}]}', 'derived[0].from must be a non-empty list of strings'),
    ('{"derived": [{"file": "a/b", "from": [1]}]}', 'derived[0].from must be a non-empty list of strings'),
    ('{"derived": [{"file": "ab", "from": ["x"]}]}', 'derived[0].file'),
    ('{"derived": [{"file": "a/*.json", "from": ["x"]}]}', 'derived[0].file'),
    ('{"derived": [{"file": "a/b?.json", "from": ["x"]}]}', 'derived[0].file'),
    ('{"derived": [{"file": "a/[b].json", "from": ["x"]}]}', 'derived[0].file'),
    ('{"unwatched": "docs/**"}', 'unwatched must be a list of strings'),
    ('{"unwatched": [1]}', 'unwatched must be a list of strings'),
]


@pytest.mark.parametrize('text, fault', BAD)
def test_bad_rules_raise(tmp_path, text, fault):
    (tmp_path / '.claude').mkdir()
    (tmp_path / '.claude' / 'lane-rules.json').write_text(text, encoding='utf-8')
    with pytest.raises(ValueError) as caught:
        load_lane_rules(tmp_path)
    assert fault in str(caught.value)
    assert NL not in str(caught.value)


def test_second_row_fault_names_its_index(tmp_path):
    (tmp_path / '.claude').mkdir()
    text = json.dumps({'derived': [GEN_ROW, {'file': 'x', 'from': ['y']}]})
    (tmp_path / '.claude' / 'lane-rules.json').write_text(text, encoding='utf-8')
    with pytest.raises(ValueError, match=r'derived\[1\]'):
        load_lane_rules(tmp_path)


# -- with_derived -------------------------------------------------------------------------------------------------------

def test_path_span_gains_derived():
    found = with_derived(make_task(FileSpan('Create', 'a/x.py', 4), FileSpan('Modify', 'a/y.py', 5)),
                         rows(('a/gen.json', ['a/y.py'])))
    assert found.files[-1] == FileSpan('Modify', 'a/gen.json', 5)
    assert len(found.files) == 3


def test_first_meeting_span_gives_the_line():
    found = with_derived(make_task(FileSpan('Modify', 'a/x.py', 4), FileSpan('Modify', 'a/y.py', 5)),
                         rows(('a/gen.json', ['a/*.py'])))
    assert found.files[-1] == FileSpan('Modify', 'a/gen.json', 4)


def test_glob_span_gains_derived():
    found = with_derived(make_task(FileSpan('Modify', 'a/**', 7)), rows(('b/gen.json', ['a/x.py'])))
    assert found.files[-1] == FileSpan('Modify', 'b/gen.json', 7)
    found = with_derived(make_task(FileSpan('Create', 'a/new_*.py', 8)), rows(('b/gen.json', ['a/*.py'])))
    assert found.files[-1] == FileSpan('Modify', 'b/gen.json', 8)


def test_covered_file_not_added():
    rules = rows(('a/gen.json', ['a/y.py']))
    named = make_task(FileSpan('Modify', 'a/y.py', 1), FileSpan('Modify', 'a/gen.json', 2))
    assert with_derived(named, rules).files == named.files
    covered = make_task(FileSpan('Modify', 'a/y.py', 1), FileSpan('Modify', 'a/**', 2))
    assert with_derived(covered, rules).files == covered.files


def test_no_meeting_span_unchanged():
    plain = make_task(FileSpan('Modify', 'a/x.py', 1))
    assert with_derived(plain, rows(('a/gen.json', ['a/y.py']))) == plain
    assert with_derived(plain, LaneRules((), ())) == plain


def test_rows_apply_in_order_each_once():
    found = with_derived(make_task(FileSpan('Modify', 'a/x.py', 3)),
                         rows(('a/one.json', ['a/x.py']), ('a/two.json', ['a/one.json']), ('a/one.json', ['a/x.py'])))
    assert [span.path for span in found.files] == ['a/x.py', 'a/one.json', 'a/two.json']


# -- the batch command --------------------------------------------------------------------------------------------------

def test_two_members_sharing_derived_refused(tmp_path, capsys, repo):
    put_rules(repo, {'derived': [GEN_ROW], 'unwatched': []})
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 1
    lines = [line for line in out.splitlines() if code('tools/gen.py') in line]
    assert len(lines) == 1 and lines[0].startswith('Batch 1: ')
    assert "Task 1's" in lines[0] and "Task 2's" in lines[0] and 'can name the same file' in lines[0]
    assert 'Run and land' not in out


def test_no_rules_same_plan_passes(tmp_path, capsys, repo):
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 0
    assert out.splitlines()[0].startswith('Batch 1: Task 1, Task 2: disjoint (2 paths)')


def test_bad_lane_rules_exit_2(tmp_path, capsys, repo):
    put_rules(repo, '{not json')
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 2
    assert out.startswith('.claude/lane-rules.json: ')
    assert 'Run and land' not in out


def test_derived_ignored_file_refused(tmp_path, capsys, repo):
    git(repo, 'rm', '-q', '--cached', 'tools/gen.py')
    (repo / '.gitignore').write_text('tools/gen.py' + NL, encoding='utf-8')
    put_rules(repo, {'derived': [{'file': 'tools/gen.py', 'from': ['tools/alpha.py']}]})
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 1
    assert "Task 1's Modify " + code('tools/gen.py') in out and 'is ignored by git' in out


def test_derived_untracked_file_refused(tmp_path, capsys, repo):
    put_rules(repo, {'derived': [{'file': 'tools/missing.py', 'from': ['tools/alpha.py']}]})
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 1
    assert code('tools/missing.py') in out and 'is not a tracked file' in out


def test_check_plan_parts(tmp_path, repo):
    put_rules(repo, {'derived': [{'file': 'tools/gen.py', 'from': ['tools/alpha.py']}]})
    (repo / 'plan.md').write_bytes(TWO.encode('utf-8'))
    found = check_plan(repo, Path('plan.md'))
    assert isinstance(found, PlanCheck)
    assert Path(found.top).resolve() == repo.resolve()
    assert found.plan_path == repo / 'plan.md'
    assert found.text == TWO
    assert [span.path for span in found.tasks[0].files] == ['tools/alpha.py', 'tools/gen.py']
    assert [span.path for span in found.tasks[1].files] == ['tools/beta.py']
    assert [batch.number for batch in found.batches] == [1]
    assert found.parse_refusals == []
    assert list(found.problems) == [1] and found.problems[1] == []
    assert found.test_paths is None
    assert found.rules == LaneRules((('tools/gen.py', ('tools/alpha.py',)),), ())


def test_check_plan_stops_on_bad_rules(tmp_path, repo):
    put_rules(repo, '[]')
    (repo / 'plan.md').write_text(TWO, encoding='utf-8')
    with pytest.raises(_Stop, match='^.claude/lane-rules.json: '):
        check_plan(repo, Path('plan.md'))


def test_run_batch_prints_from_check_plan(tmp_path, capsys, repo, monkeypatch):
    (repo / 'plan.md').write_text(TWO, encoding='utf-8')
    asked = []
    original = sessions_batch.check_plan

    def spy(folder, plan):
        asked.append(plan)
        return original(folder, plan)

    monkeypatch.setattr(sessions_batch, 'check_plan', spy)
    assert sessions_batch.run_batch(repo, Path('plan.md')) == 0
    assert asked == [Path('plan.md')]


# -- batch --lane-paths -------------------------------------------------------------------------------------------------

def commit(folder, message='change'):
    git(folder, '-c', 'user.name=Lane', '-c', 'user.email=lane@example.com', '-c', 'commit.gpgsign=false',
        'commit', '-q', '-m', message)
    return git(folder, 'rev-parse', 'HEAD').stdout.strip()


def test_lane_paths_derived_file_inside(tmp_path, capsys, repo):
    put_rules(repo, {'derived': [{'file': 'tools/gen.py', 'from': ['tools/alpha.py']}]})
    (repo / 'plan.md').write_text(TWO, encoding='utf-8')
    base = commit(repo, 'base')
    for path in ('tools/alpha.py', 'tools/gen.py'):
        (repo / path).write_text('y' + NL, encoding='utf-8')
        git(repo, 'add', path)
    commit(repo)
    capsys.readouterr()
    assert batch(tmp_path, '--lane-paths', 'plan.md', '1', base + '..HEAD') == 0
    assert capsys.readouterr().out.splitlines() == ["Within Task 1's files: 2 paths."]


def test_lane_paths_derived_file_outside_without_rules(tmp_path, capsys, repo):
    (repo / 'plan.md').write_text(TWO, encoding='utf-8')
    base = commit(repo, 'base')
    for path in ('tools/alpha.py', 'tools/gen.py'):
        (repo / path).write_text('y' + NL, encoding='utf-8')
        git(repo, 'add', path)
    commit(repo)
    capsys.readouterr()
    assert batch(tmp_path, '--lane-paths', 'plan.md', '1', base + '..HEAD') == 1
    assert 'tools/gen.py' in capsys.readouterr().out


def test_lane_paths_bad_rules_exit_2(tmp_path, capsys, repo):
    put_rules(repo, '{not json')
    (repo / 'plan.md').write_text(TWO, encoding='utf-8')
    base = commit(repo, 'base')
    capsys.readouterr()
    assert batch(tmp_path, '--lane-paths', 'plan.md', '1', base + '..HEAD') == 2
    assert capsys.readouterr().out.startswith('.claude/lane-rules.json: ')

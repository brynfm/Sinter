"""j207 T2a: the plan parser behind `sessions.py batch <plan.md>`: task sections, Files and Produces blocks, batch marks,
and the glob rules the overlap check uses. Fixtures are synthetic text in the shape of real plans."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import sessions_lanes
from sessions_lanes import Batch, FileSpan, glob_match, globs_overlap, parse_plan

TICK = chr(96)


def code(text):
    """Backtick a span (keeps the fixtures readable)."""
    return TICK + text + TICK


def plan(*lines):
    return chr(10).join(lines) + chr(10)


def only_task(text):
    tasks, batches, refusals = parse_plan(text)
    assert refusals == []
    assert len(tasks) == 1
    return tasks[0]


def spans(task):
    return [(span.verb, span.path) for span in task.files]


def test_list_form_files():
    text = plan(
        '# Some plan',
        '',
        '### Task 1: the first piece',
        '',
        '**Files:**',
        '- Create: ' + code('tools/make_thing.py') + ', ' + code('tools/template.md'),
        '- Modify: ' + code('.claude/tests.json') + ' (new target ' + code('thing') + ')',
        '- Test: ' + code('tools/tests/test_make_thing.py'),
        '',
        '**Interfaces:**',
    )
    task = only_task(text)
    assert task.id == '1'
    assert task.line == 3
    assert spans(task) == [('Create', 'tools/make_thing.py'), ('Create', 'tools/template.md'),
                           ('Modify', '.claude/tests.json'), ('Modify', 'thing'),
                           ('Test', 'tools/tests/test_make_thing.py')]
    assert [span.line for span in task.files] == [6, 6, 7, 7, 8]


def test_inline_form_files_last_verb():
    text = plan(
        '### Task 1a: wiring',
        '',
        '**Files:** Create ' + code('pkg/part.py') + ', ' + code('pkg/tests/test_part.py') + '. Modify '
        + code('pkg/main.py') + ' (map row, import),',
        'and ' + code('pkg/base.py') + ' beside the constant.',
        '**Interfaces:** nothing',
    )
    task = only_task(text)
    assert task.id == '1a'
    assert spans(task) == [('Create', 'pkg/part.py'), ('Create', 'pkg/tests/test_part.py'), ('Modify', 'pkg/main.py'),
                           ('Modify', 'pkg/base.py')]
    assert task.files[-1].line == 4


def test_nested_bullets_under_modify():
    text = plan(
        '### Task 3: pack it',
        '',
        '**Files:**',
        '- Create: ' + code('pack/skills/thing/SKILL.md'),
        '- Modify: ' + code('pack/manifest.json') + ':',
        '  - skill ' + code('thing') + ': files = ' + code('guide.md'),
        '  - list gains ' + code('other'),
        '- Test: ' + code('tests/test_pack.py'),
        '',
    )
    assert spans(only_task(text)) == [('Create', 'pack/skills/thing/SKILL.md'), ('Modify', 'pack/manifest.json'),
                                      ('Modify', 'thing'), ('Modify', 'guide.md'), ('Modify', 'other'),
                                      ('Test', 'tests/test_pack.py')]


def test_lines_suffix_stripped():
    text = plan(
        '### Task 2: edits',
        '**Files:** Modify ' + code('pkg/work.py:598') + ', ' + code('pkg/main.py:1-66') + ', ' + code('pkg/a.py'),
    )
    assert spans(only_task(text)) == [('Modify', 'pkg/work.py'), ('Modify', 'pkg/main.py'), ('Modify', 'pkg/a.py')]


def test_trailing_slash_is_glob():
    text = plan(
        '### Task 2: a folder',
        '**Files:** Modify ' + code('docs/guides/') + ' and ' + code('src/*.py'),
    )
    task = only_task(text)
    assert spans(task) == [('Modify', 'docs/guides/**'), ('Modify', 'src/*.py')]
    assert glob_match(task.files[0].path, 'docs/guides/a/b.md')
    assert not glob_match(task.files[0].path, 'docs/other.md')


def test_no_verb_refused():
    text = plan(
        '### Task 4: unclear',
        '**Files:**',
        '- ' + code('pkg/loose.py'),
        '- Modify: ' + code('pkg/kept.py'),
    )
    tasks, _batches, refusals = parse_plan(text)
    assert spans(tasks[0]) == [('Modify', 'pkg/kept.py')]
    assert len(refusals) == 1
    assert 'Line 3' in refusals[0] and 'pkg/loose.py' in refusals[0] and 'Task 4' in refusals[0]


def test_delete_move_as_modify():
    text = plan(
        '### Task 5: tidy',
        '**Files:**',
        '- Delete: ' + code('old/gone.py'),
        '- Move: ' + code('old/moved.py') + ' to ' + code('new/moved.py'),
    )
    assert spans(only_task(text)) == [('Modify', 'old/gone.py'), ('Modify', 'old/moved.py'),
                                      ('Modify', 'new/moved.py')]


def test_produces_bullets_and_inline():
    bullets = plan(
        '### Task 1: maker',
        '**Interfaces:**',
        '- Produces: ' + code('run_maker(root: Path) -> int') + ' and ' + code('MAKER_VERSION = 1'),
        '- Produces: ' + code('maker_format') + ' (front block)',
        '- Consumes: nothing',
        'Not a bullet: ' + code('stray_name'),
        '- [ ] Step 1: ' + code('test_after_stop'),
    )
    assert only_task(bullets).produces == ('run_maker', 'MAKER_VERSION', 'maker_format')
    inline = plan(
        '### Task 2a: parser',
        '**Interfaces ' + chr(0x2014) + ' Produces:** ' + code('@dataclass(frozen=True) class Span: verb: str')
        + '; ' + code('def read_plan(text: str) -> list[str]') + '; ' + code('pick_one(a: str) -> bool'),
        'Shapes to read: ' + code('not_produced'),
        '**Next:** ' + code('also_not'),
    )
    assert only_task(inline).produces == ('Span', 'read_plan', 'pick_one')


def test_produces_name_cut():
    names = ['@dataclass class Alpha', 'class Bravo(Base)', 'def charlie(x)', 'delta: int', 'echo = 3',
             'foxtrot[int]', 'golf more words', 'abc', '1234', '12_x', '@cache def hotel()']
    text = plan(
        '### Task 1: names',
        'Produces: ' + ', '.join(code(name) for name in names),
    )
    assert only_task(text).produces == ('Alpha', 'Bravo', 'charlie', 'delta', 'echo', 'foxtrot', 'golf',
                                        'hotel')


def test_last_task_stops_at_h2():
    text = plan(
        '## Tasks',
        '### Task 1: first',
        '**Files:** Modify ' + code('a.py'),
        '### Task 2: last',
        '**Files:** Modify ' + code('b.py'),
        '',
        '## Execution',
        '**Files:** Modify ' + code('outside.py'),
        'Produces: ' + code('outside_name'),
    )
    tasks, _batches, refusals = parse_plan(text)
    assert refusals == []
    assert [task.id for task in tasks] == ['1', '2']
    assert spans(tasks[1]) == [('Modify', 'b.py')]
    assert tasks[1].produces == ()
    assert 'Execution' not in tasks[1].section and 'outside' not in tasks[1].section
    assert tasks[0].section.startswith('### Task 1: first')


def test_unparsable_task_heading_refused():
    text = plan(
        '### Task A: lettered',
        '**Files:** Modify ' + code('a.py'),
        '### Task',
        '### Tasks overview',
        '### Task 7 fine',
        '### Task 8',
    )
    tasks, _batches, refusals = parse_plan(text)
    assert [task.id for task in tasks] == ['7', '8']
    assert len(refusals) == 2
    assert refusals[0].startswith('Line 1:') and 'Task A' in refusals[0]
    assert refusals[1].startswith('Line 3:')


def test_short_headings_and_marks_read_as_the_long_ones():
    text = plan('Batch: T1, Task 2a', '### T1: first', '**Files:** Modify ' + code('a.py') + ', create ' + code('b.py'),
                '### Task 2a: second', 'Files: ' + code('c.py'), '### T3. third',
                'Files: modify ' + code('d.py'), 'Produces: ' + code('make_part()'),
                '### T4.1: fourth', '### Tests', '## T5: outside')
    tasks, batches, refusals = parse_plan(text)
    assert [(task.id, task.section.count(chr(10))) for task in tasks] == [('1', 1), ('2a', 1), ('3', 2)]
    assert spans(tasks[0]) == [('Modify', 'a.py'), ('Modify', 'b.py')]  # the bold form keeps to capital verbs
    assert batches == [Batch(1, 1, ('1', '2a'))]
    assert len(refusals) == 2 and 'c.py' in refusals[0] and refusals[1].endswith('### T4.1: fourth')
    assert (spans(tasks[2]), tasks[2].produces) == ([('Modify', 'd.py')], ('make_part',))
    assert parse_plan('Batch: T1 and T2')[2] and parse_plan('**Batch:** T1, T2')[2]


def test_interfaces_as_a_word_ends_no_block_and_a_labelled_path_is_kept():
    text = plan('### T1: a piece', 'Files: modify ' + code('a.py'), '- Produces: ' + code('out/gen.json'),
                '- interfaces the CLI consumes: ' + code('beta_two()'),
                '- Interfaces, consumes: ' + code('other_one()'))
    task = only_task(text)
    assert (spans(task), task.produces) == ([('Modify', 'a.py'), ('Modify', 'out/gen.json')], ('beta_two',))


def test_plain_files_line_takes_verbs_in_either_case():
    text = plan('### T1: a piece', 'Files: create ' + code('a.py') + ', ' + code('b.py') + '; Modify ' + code('c.py:3') + ';',
                'tests ' + code('t/{d,e}.py') + '; delete ' + code('f.py') + '.', '', 'See ' + code('g.py'))
    assert spans(only_task(text)) == [('Create', 'a.py'), ('Create', 'b.py'), ('Modify', 'c.py'), ('Test', 't/d.py'),
                                      ('Test', 't/e.py'), ('Modify', 'f.py')]


def test_malformed_mark_refused():
    text = plan(
        '### Task 1: a',
        '### Task 2: b',
        '### Task 3: c',
        '',
        'Batch: Task 1, Task 2',
        'Batch: Task 1 and Task 3',
        'Batch: Task 2, Task 3.',
        'Batch:Task 2',
        'Batch: Task 3',
        '- Batch: Task 1, Task 3',
    )
    _tasks, batches, refusals = parse_plan(text)
    assert batches == [Batch(1, 5, ('1', '2')), Batch(5, 9, ('3',))]
    assert [refusal.split(':')[0] for refusal in refusals] == ['Line 6', 'Line 7', 'Line 8', 'Line 10']
    assert 'Batch: Task 1 and Task 3' in refusals[0]
    assert 'a batch mark starts its line' in refusals[3]  # the bullet form is a near miss (review N2)


def test_near_miss_mark_refused():
    # review N2: a bold, bullet, indented, quoted or lowercase mark is no mark; each refuses with the shape to write.
    for line in ('**Batch:** Task 1, Task 2', '**Batch**: Task 1, Task 2', '- Batch: Task 1, Task 2',
                 '  Batch: Task 1, Task 2', 'batch: Task 1, Task 2', '> Batch: Task 1, Task 2'):
        _tasks, batches, refusals = parse_plan(plan('### Task 1: a', '### Task 2: b', '', line))
        assert batches == [], line
        assert refusals == [f'Line 4: a batch mark starts its line: {code("Batch: Task <id>, Task <id>")}: '
                            f'{line.strip()}'], line
    for prose in ('Batch size: 3 tasks.', 'Batching: later.', '- ' + code('batch') + ': the command'):
        assert parse_plan(plan('### Task 1: a', prose))[2] == [], prose


def test_same_id_twice_in_mark_refused():
    text = plan(
        '### Task 1: a',
        '### Task 2: b',
        'Batch: Task 1, Task 2, Task 1',
    )
    _tasks, batches, refusals = parse_plan(text)
    assert batches == []
    assert len(refusals) == 1 and refusals[0].startswith('Line 3:') and 'Task 1' in refusals[0]


def test_batch_line_in_code_fence_ignored():
    fence = TICK * 3
    text = plan(
        '### Task 1: a',
        fence + 'text',
        'Batch: anything at all',
        '### Task 9: not a heading',
        '**Files:** Modify ' + code('fenced.py'),
        fence,
        '**Files:** Modify ' + code('real.py'),
        'Batch: Task 1',
    )
    tasks, batches, refusals = parse_plan(text)
    assert refusals == []
    assert [task.id for task in tasks] == ['1']
    assert spans(tasks[0]) == [('Modify', 'real.py')]
    assert batches == [Batch(1, 8, ('1',))]


def test_backtick_run_with_a_backtick_after_is_not_a_fence():
    # CommonMark: a backtick opener's info string holds no backtick, so this line is inline code (review I3).
    text = plan('### Task 1: a piece', '', TICK * 3 + 'x' + TICK * 3 + ' is inline code',
                '**Files:** Modify ' + code('tools/a.py'))
    assert spans(only_task(text)) == [('Modify', 'tools/a.py')]


def test_first_character_kept_without_a_bom():
    # review T2a-m1: only a real BOM is cut; a plan starting with its task heading keeps its first character.
    task = only_task(plan('### Task 1: first', '**Files:** Modify ' + code('tools/a.py')))
    assert (task.id, task.line, spans(task)) == ('1', 1, [('Modify', 'tools/a.py')])


def test_verb_on_the_files_line_does_not_reach_top_bullets():
    # review T2a-m7: a column-0 bullet is a new item; the verb on the **Files:** line does not carry into it.
    text = plan('### Task 1: a', '**Files:** Modify', '- ' + code('tools/a.py'), '- ' + code('tools/b.py'))
    assert parse_plan(text)[2] == [
        "Line 3: Task 1's Files name tools/a.py with no Create, Modify, Test, Delete or Move word before it",
        "Line 4: Task 1's Files name tools/b.py with no Create, Modify, Test, Delete or Move word before it"]


def test_crlf_and_bom_plan():
    text = plan(
        '### Task 1: a',
        '**Files:**',
        '- Create: ' + code('a.py'),
        '',
        '- Produces: ' + code('make_a(x)'),
        '### Task 2: b',
        '**Files:** Modify ' + code('b.py:3'),
        'Batch: Task 1, Task 2',
        'Batch: wrong',
    )
    expected = parse_plan(text)
    crlf = text.replace(chr(10), chr(13) + chr(10))
    assert chr(13) in crlf
    assert parse_plan(crlf) == expected
    assert parse_plan(chr(0xfeff) + crlf) == expected
    assert parse_plan(chr(0xfeff) + text) == expected
    assert expected[0][0].files == (FileSpan('Create', 'a.py', 3),)


# (pattern, path, matches) from testing.py's compile_glob: `**` whole segment, `**/` zero or more folders, trailing
# `/**` everything below (at least one character), `*` and `?` inside one segment, the whole path matched.
GLOB_CASES = [
    ('skills/sessions/**', 'skills/sessions/skill/a.py', True),
    ('skills/sessions/**', 'skills/sessions', False),
    ('skills/sessions/**', 'skills/sessionsx/a.py', False),
    ('**/test_*.py', 'test_a.py', True),
    ('**/test_*.py', 'a/b/test_a.py', True),
    ('a/**/b.py', 'a/b.py', True),
    ('a/**/b.py', 'a/x/y/b.py', True),
    ('a/**/b.py', 'ab.py', False),
    ('src/*.py', 'src/a.py', True),
    ('src/*.py', 'src/sub/a.py', False),
    ('src/?.py', 'src/a.py', True),
    ('src/?.py', 'src/ab.py', False),
    ('src/?.py', 'src//.py', False),
    ('a.b', 'aXb', False),
    ('a+b(c).py', 'a+b(c).py', True),
    ('**', 'any/path/at/all', True),
    ('src/a.py', 'src/a.py/more', False),
]


RUNNER = Path(__file__).resolve().parents[2] / 'testing' / 'skill' / 'testing.py'
RUNNER_CHECK = (
    'import json, sys; sys.path.insert(0, sys.argv[1]); import testing; '
    'print(json.dumps([testing.compile_glob(p).fullmatch(s) is not None for p, s, _ in json.load(sys.stdin)]))')


@pytest.fixture(scope='module')
def runner_answers():
    """testing.py's own compile_glob on GLOB_CASES, in a child process (loading it here would touch sys.modules)."""
    if not RUNNER.is_file():
        pytest.skip('testing.py is not beside this skill')
    ran = subprocess.run([sys.executable, '-c', RUNNER_CHECK, str(RUNNER.parent)], input=json.dumps(GLOB_CASES),
                         capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


@pytest.mark.parametrize('index', range(len(GLOB_CASES)))
def test_glob_rules_match_runner(index, runner_answers):
    pattern, path, matches = GLOB_CASES[index]
    assert glob_match(pattern, path) is matches
    assert runner_answers[index] is matches


def test_glob_case_blind_on_windows_only(monkeypatch):
    monkeypatch.setattr(sessions_lanes, 'WINDOWS', True)
    assert glob_match('Skills/*.PY', 'skills/a.py')
    assert globs_overlap('Docs/A.md', 'docs/a.md')
    monkeypatch.setattr(sessions_lanes, 'WINDOWS', False)
    assert not glob_match('Skills/*.PY', 'skills/a.py')
    assert not globs_overlap('Docs/A.md', 'docs/a.md')


def test_globs_overlap():
    assert globs_overlap('a/b.py', 'a/b.py')
    assert not globs_overlap('a/b.py', 'a/c.py')
    assert globs_overlap('a/**', 'a/b/c.py')
    assert globs_overlap('a/b/c.py', 'a/**')
    assert not globs_overlap('a/*.py', 'a/b/c.py')
    assert globs_overlap('a/**', 'a/b/*.md')
    assert globs_overlap('a/b/*.md', 'a/**')
    assert not globs_overlap('a/**', 'b/**')
    assert globs_overlap('**/x.py', 'b/**')


def test_step_line_ends_blocks():
    text = plan(
        '### Task 3: page',
        '**Files:** Modify ' + code('docs/page.md') + ' (one line)',
        '- [ ] Step 1: failing test ' + code('test_page_names_keys'),
        '### Task 4: maker',
        '**Interfaces ' + chr(0x2014) + ' Produces:** ' + code('make_page(text: str) -> str'),
        '- [x] Step 1: failing tests: ' + code('test_make_page_empty'),
        '  - [ ] Step 2: ' + code('test_nested_step'),
    )
    tasks, _batches, refusals = parse_plan(text)
    assert refusals == []
    assert spans(tasks[0]) == [('Modify', 'docs/page.md')]
    assert tasks[1].produces == ('make_page',)


def test_consumes_bullet_ends_produces():
    text = plan(
        '### Task 2: user',
        '**Interfaces:**',
        '- Produces: ' + code('make_report(x)'),
        '- **Consumes:** ' + code('other_name'),
        '- then ' + code('after_consumes'),
        '### Task 3: other',
        '- Produces: ' + code('third_name'),
        '- Consumes: ' + code('also_other'),
    )
    tasks, _batches, refusals = parse_plan(text)
    assert refusals == []
    assert [task.produces for task in tasks] == [('make_report',), ('third_name',)]


@pytest.mark.parametrize('span, name', [
    ('python skills/x.py --today', None),
    ('sessions.py batch <plan>', None),
    ('--today', None),
    ('tool --fast', None),
    ('@dataclass(frozen=True) class FileSpan: verb: str', 'FileSpan'),
    ('parse_plan(text: str) -> tuple[list[PlanTask], list[Batch], list[str]]', 'parse_plan'),
    ('<out>/routine-<name>/', None),
    ('.claude/tests.json', None),
    ('pack.names_file', 'names_file'),
    ('RUN_LIMIT = 3', 'RUN_LIMIT'),
    # review I2: dotted names and other languages' signatures; a keyword is never the name
    ('pack.names_file(sinter: Path) -> Path', 'names_file'),
    ('Parser.parse(text)', 'parse'),
    ('sessions_lanes.BATCH_MOST', 'BATCH_MOST'),
    ('export function decide(input: HookInput): Verdict', 'decide'),
    ('function renderBoard(state)', 'renderBoard'),
    ('const LANE_LIMIT = 3', 'LANE_LIMIT'),
    ('async def fetch_all(urls)', 'fetch_all'),
    ('pub fn parse_plan(text: &str) -> Plan', 'parse_plan'),
    ('void render_frame(Frame& frame)', 'render_frame'),
    ('struct LaneReport', 'LaneReport'),
    ('@staticmethod @cache def lookup(key)', 'lookup'),
    ('export', None),
    ('python -c "print(1)"', None),
    ('tools/build(x).py', None),
])
def test_produced_names_identifier_shaped(span, name):
    produced = only_task(plan('### Task 1: names', 'Produces: ' + code(span))).produces
    assert produced == (() if name is None else (name,))

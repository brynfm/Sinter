"""j207 T2b: checks B1-B5 behind `sessions.py batch <plan.md>`: whether a plan's `Batch:` mark is safe to run as
parallel lanes. Pure: tracked paths, ignored spans and test-target path lists come in as arguments. Fixtures are
synthetic text in the shape of real plans."""
import sessions_lanes
from sessions_lanes import BATCH_MOST, batch_problems, parse_plan

TICK = chr(96)
EN_DASH = chr(0x2013)

TRACKED = {
    'tools/alpha.py', 'tools/beta.py', 'tools/tests/test_alpha.py', 'tools/tests/test_beta.py',
    'lib/gamma.py', 'lib/tests/test_gamma.py', 'web/delta.ts', 'web/tests/delta.test.ts', 'docs/guide.md',
}


def code(text):
    return TICK + text + TICK


def task(task_id, files, *body):
    lines = ['### Task ' + task_id + ': a piece', '']
    if files:
        lines.append('**Files:**')
        lines += ['- ' + verb + ': ' + code(path) for verb, path in files]
        lines.append('')
    return [*lines, *body, '']


def alpha(task_id='1', *body):
    return task(task_id, [('Modify', 'tools/alpha.py'), ('Test', 'tools/tests/test_alpha.py')], *body)


def beta(task_id='2', *body):
    return task(task_id, [('Modify', 'tools/beta.py'), ('Test', 'tools/tests/test_beta.py')], *body)


def gamma(task_id='3', *body):
    return task(task_id, [('Modify', 'lib/gamma.py'), ('Test', 'lib/tests/test_gamma.py')], *body)


def delta(task_id='4', *body):
    return task(task_id, [('Modify', 'web/delta.ts'), ('Test', 'web/tests/delta.test.ts')], *body)


def plan(*blocks, marks=('Batch: Task 1, Task 2',)):
    lines = ['# A plan', '', *marks, '']
    for block in blocks:
        lines += block
    return chr(10).join(lines) + chr(10)


def check(text, tracked=TRACKED, ignored=(), test_paths=None):
    tasks, batches, refusals = parse_plan(text)
    assert refusals == []
    return batch_problems(tasks, batches, set(tracked), set(ignored), test_paths)


def line_of(text, needle, after=0):
    """1-based number of the first line holding needle, past line `after`."""
    for number, line in enumerate(text.split(chr(10)), start=1):
        if number > after and needle in line:
            return number
    raise AssertionError(needle)


def only(problems, number=1):
    assert set(problems) == {number}
    return problems[number]


# B1: overlap between members' spans

def test_b1_same_path():
    text = plan(alpha(), task('2', [('Modify', 'tools/alpha.py'), ('Test', 'tools/tests/test_beta.py')]))
    first = line_of(text, 'tools/alpha.py')
    second = line_of(text, 'tools/alpha.py', after=first)
    assert only(check(text)) == [f"Batch 1: Task 1's {code('tools/alpha.py')} (line {first}) and Task 2's "
                                 f"{code('tools/alpha.py')} (line {second}) can name the same file."]


def test_b1_glob_covers_path():
    text = plan(task('1', [('Modify', 'tools/*.py')]), beta())
    problems = only(check(text))
    assert len(problems) == 1
    assert problems[0].startswith(f"Batch 1: Task 1's {code('tools/*.py')} ")
    assert f"Task 2's {code('tools/beta.py')}" in problems[0]


def test_b1_glob_glob_prefix():
    text = plan(task('1', [('Modify', 'tools/')]), task('2', [('Test', 'tools/tests/test_*.py')]))
    problems = only(check(text))
    assert len(problems) == 1
    assert code('tools/**') in problems[0] and code('tools/tests/test_*.py') in problems[0]
    assert problems[0].endswith('can name the same file.')


# B2: references to another member

def test_b2_t_ref():
    text = plan(alpha(), beta('2', 'Builds on what T1 leaves behind.'))
    number = line_of(text, 'Builds on')
    assert only(check(text)) == [f"Batch 1: Task 2's section names Task 1 at line {number} ({code('T1')})."]


def test_b2_task_range():
    text = plan(alpha(), beta(), gamma('3', 'Reads what Tasks 1-2 write.'), marks=('Batch: Task 1, Task 2, Task 3',))
    problems = only(check(text))
    assert [problem.split(' at line ')[0] for problem in problems] == [
        "Batch 1: Task 3's section names Task 1", "Batch 1: Task 3's section names Task 2"]
    assert problems[0].endswith(f"({code('Tasks 1-2')}).")


def test_b2_t_range():
    for phrase in ('T1-T2', 'T1-2', 'T1 to T2', 'task 1 through task 2'):
        text = plan(alpha(), beta(), gamma('3', 'After ' + phrase + ' land.'), marks=('Batch: Task 1, Task 2, Task 3',))
        problems = only(check(text))
        assert len(problems) == 2, phrase
        assert 'names Task 1' in problems[0] and 'names Task 2' in problems[1], phrase


def test_b2_en_dash_range():
    text = plan(alpha(), beta(), gamma('3', 'After Tasks 1' + EN_DASH + '2 land.'),
                marks=('Batch: Task 1, Task 2, Task 3',))
    problems = only(check(text))
    assert len(problems) == 2
    assert 'names Task 1' in problems[0] and 'names Task 2' in problems[1]


def test_b2_and_list():
    for phrase in ('Tasks 1 and 2', 'T1, T2', 'T1 & T2', 'Task 1 or Task 2', 'T1+2'):
        text = plan(alpha(), beta(), gamma('3', 'Waits for ' + phrase + '.'), marks=('Batch: Task 1, Task 2, Task 3',))
        problems = only(check(text))
        assert len(problems) == 2, phrase
        assert 'names Task 1' in problems[0] and 'names Task 2' in problems[1], phrase
    # A joiner may be a run (`, and`, `and/or`, `(and`): a later bare number still counts (review I2).
    for phrase in ('Tasks 1, 2, and 3', 'Tasks 1, 2, or 3', 'Tasks 1 and/or 3', 'Task 1 (and 3)'):
        text = plan(gamma('3'), delta('4', 'Waits for ' + phrase + '.'), marks=('Batch: Task 3, Task 4',))
        problems = only(check(text))
        assert len(problems) == 1, phrase
        assert problems[0].startswith("Batch 1: Task 4's section names Task 3 at line "), phrase


def test_b2_slash_list_letters():
    for phrase in ('T2a/b', 'T2a/2b', 'Tasks 2a/T2b'):
        text = plan(alpha('2a'), beta('2b'), gamma('2c', 'Builds on ' + phrase + '.'),
                    marks=('Batch: Task 2a, Task 2b, Task 2c',))
        problems = only(check(text))
        assert len(problems) == 2, phrase
        assert 'names Task 2a' in problems[0] and 'names Task 2b' in problems[1], phrase


def test_b2_number_names_lettered_members():
    text = plan(alpha('2a', 'Task 2 as a whole lands after this.'), beta('2b'), marks=('Batch: Task 2a, Task 2b',))
    problems = only(check(text))
    assert len(problems) == 1
    assert problems[0].startswith("Batch 1: Task 2a's section names Task 2b at line ")


def test_b2_lettered_range_end_refused():
    text = plan(alpha(), beta(), gamma('3', 'See T1-2b.'), marks=('Batch: Task 1, Task 2, Task 3',))
    problems = only(check(text))
    assert len(problems) == 1
    assert problems[0] == (f"Batch 1: Task 3's section line {line_of(text, 'See T1')}: {code('T1-2b')} is a range "
                           f"with a lettered end; name each task.")


def test_b2_prose_task_word_ignored():
    text = plan(alpha(), beta('2', 'Each Task here is prose; a task: 1 more. ST1 and MT1 are codes, so is T-1.',
                              'Subtask 1 is a word too, as is Task one.'))
    assert check(text) == {1: []}


def test_b2_self_reference_ignored():
    text = plan(alpha('1', 'T1 does this; Task 1 again, and Tasks 1-1.'), beta())
    assert check(text) == {1: []}


def test_b2_unparsable_token_refused():
    text = plan(alpha(), beta('2', 'Uses the T5ab table and Task 3_old.'))
    number = line_of(text, 'Uses the')
    assert only(check(text)) == [
        f"Batch 1: Task 2's section line {number}: {code('T5ab')} does not read as a task reference.",
        f"Batch 1: Task 2's section line {number}: {code('Task 3_old')} does not read as a task reference."]


def test_b2_produces_name_used():
    producer = alpha('1', '**Interfaces:** Produces ' + code('build_lane(plan: str) -> Lane') + '.')
    text = plan(producer, beta('2', 'Calls build_lane on each plan.'))
    number = line_of(text, 'Calls build_lane')
    assert only(check(text)) == [f"Batch 1: Task 2's section uses {code('build_lane')} at line {number}, which "
                                 f"Task 1 produces."]
    whole_words = plan(producer, beta('2', 'Calls rebuild_lane and build_lanes, never the other.'))
    assert check(whole_words) == {1: []}


def test_b2_dotted_produced_name_used():
    # This repo's own Produces shape (review I2): the name is the dotted chain's last part, before the paren.
    producer = alpha('1', '**Interfaces ' + chr(0x2014) + ' Produces:** ' + code('pack.names_file(sinter: Path) -> Path'))
    text = plan(producer, beta('2', 'Calls names_file on the tree.'))
    number = line_of(text, 'Calls names_file')
    assert only(check(text)) == [f"Batch 1: Task 2's section uses {code('names_file')} at line {number}, which "
                                 f"Task 1 produces."]


def test_b2_plain_word_produced_name_refuses():
    # The parser keeps plain words a Produces line backticks; matching them refuses, the accepted safe direction.
    text = plan(alpha('1', '**Interfaces:** Produces ' + code('folder') + ' (a new layout).'),
                beta('2', 'Writes into the folder it makes.'))
    problems = only(check(text))
    assert len(problems) == 1
    assert problems[0].startswith(f"Batch 1: Task 2's section uses {code('folder')} at line ")


def test_b2_double_star_in_produces_no_refusal():
    text = plan(alpha('1', '**Interfaces:** Produces ' + code('tools/**') + ' (layout).'),
                beta('2', 'Leaves tools/** alone.'))
    assert check(text) == {1: []}


def test_b2_reference_split_by_a_wrap_spaces_or_a_parenthetical():
    # review I1: references read over joined continuation lines (numbered by the first), spaces or a tab after Task,
    # a parenthetical after an id skipped, a `)` between joiner and id (T2b-m3).
    shapes = [
        ['builds on what Task', '1 leaves behind.'],
        ['Runs after Tasks 3 and', '1 are closed.'],
        ['Runs after T3,', '1 and the rest.'],
        ['Needs Task  1 first.'],
        ['Needs Task' + chr(9) + '1 first.'],
        ['Runs after Tasks 3 (parser) and 1 (checks).'],
        ['- uses the result of Task', '  1 as wrapped bullet text.'],
        ['Runs after Task 3 ((or) 1).'],
    ]
    for body in shapes:
        text = plan(alpha(), beta('2', *body))
        problems = only(check(text))
        assert len(problems) == 1, body
        assert problems[0].startswith(
            f"Batch 1: Task 2's section names Task 1 at line {line_of(text, body[0])} "), (body, problems)


def test_b2_bullet_after_a_reference_line_is_not_joined():
    # A bullet starts its own line: `Task 1` and `3 files` never read as the range `Task 1 - 3`.
    text = plan(gamma('3'), delta('4', '- uses Task 1', '- 3 files'), marks=('Batch: Task 3, Task 4',))
    assert check(text) == {1: []}


def test_b2_relative_reference_refused():
    # review N5: a task named by its place hides a dependency the checker cannot resolve; it refuses.
    for phrase in ('previous task', 'prior task', 'next task', 'task above', 'preceding tasks', 'Earlier  Task'):
        text = plan(alpha(), beta('2', 'Builds on the ' + phrase + ' output.'))
        assert only(check(text)) == [f"Batch 1: Task 2's section line {line_of(text, 'Builds on')}: {code(phrase)} "
                                     f"names a task by its place; name the task by its id."], phrase
    text = plan(alpha(), beta('2', 'The next step reads a previous run; the taskbar above stays.'))
    assert check(text) == {1: []}


def test_b2_reference_after_a_longer_or_tilde_fence():
    # CommonMark fences (review I3): a run of 3+ backticks or tildes closes only on the same character, at least as
    # long; a heading-shaped line inside never cuts the section, so the reference after the fence still counts.
    for outer in (TICK * 4, '~~~'):
        body = ['Writes this file:', outer + 'markdown', '### Task 9: an example heading', TICK * 3 + 'bash',
                '# a comment', TICK * 3, outer, 'this needs Task 1 to be done.']
        text = plan(alpha(), beta('2', *body))
        number = line_of(text, 'this needs')
        assert only(check(text)) == [f"Batch 1: Task 2's section names Task 1 at line {number} ({code('Task 1')})."], outer


def test_files_and_produces_on_one_line_fail_safe():
    # review T2a-m4 ruling: a Produces span on the Files line reads as a file with no folder (B4); a column-0
    # `- Produces:` bullet inside a Files list has no verb (a parser refusal). Either way the batch refuses.
    one_line = '**Files:** Modify ' + code('tools/alpha.py') + '; Produces ' + code('build_lane(plan)')
    text = plan(task('1', [], one_line), beta('2', 'Calls build_lane on each plan.'))
    assert only(check(text)) == [f"Batch 1: Task 1's Modify {code('build_lane(plan)')} (line {line_of(text, one_line)}) "
                                 f"has no folder; name it from the repo root."]
    bullet = ['### Task 1: a piece', '', '**Files:**', '- Modify: ' + code('tools/alpha.py'),
              '- Produces: ' + code('build_lane(plan)'), '']
    assert parse_plan(chr(10).join(bullet))[2] == [
        "Line 5: Task 1's Files name build_lane(plan) with no Create, Modify, Test, Delete or Move word before it"]


# B3: the mark itself

def test_b3_unknown_id():
    text = plan(alpha(), beta(), marks=('Batch: Task 1, Task 9',))
    mark = line_of(text, 'Batch:')
    assert only(check(text)) == [f'Batch 1 (line {mark}): Task 9 has no task heading in the plan.']


def test_b3_two_marks_one_task():
    text = plan(alpha(), beta(), gamma(), marks=('Batch: Task 1, Task 2', 'Batch: Task 2, Task 3'))
    first = line_of(text, 'Batch: Task 1')
    second = line_of(text, 'Batch: Task 2')
    problems = check(text)
    assert problems[1] == [f'Batch 1 (line {first}): Task 2 is also in Batch 2 (line {second}).']
    assert problems[2] == [f'Batch 2 (line {second}): Task 2 is also in Batch 1 (line {first}).']


def test_b3_over_cap():
    assert BATCH_MOST == 3
    text = plan(alpha(), beta(), gamma(), delta(), marks=('Batch: Task 1, Task 2, Task 3, Task 4',))
    mark = line_of(text, 'Batch:')
    assert only(check(text)) == [f'Batch 1 (line {mark}): 4 members; a batch holds 2 to 3 tasks.']


def test_b3_single_member():
    text = plan(alpha(), beta(), marks=('Batch: Task 1',))
    mark = line_of(text, 'Batch:')
    assert only(check(text)) == [f'Batch 1 (line {mark}): 1 member; a batch holds 2 to 3 tasks.']


def test_b3_not_contiguous():
    text = plan(alpha(), beta(), gamma(), marks=('Batch: Task 3, Task 1',))
    mark = line_of(text, 'Batch:')
    assert only(check(text)) == [f'Batch 1 (line {mark}): Task 3, Task 1 are not next to each other in plan '
                                 f'order; Task 2 sits between.']


def test_b3_duplicate_heading():
    text = plan(alpha(), beta(), task('2', [('Modify', 'lib/gamma.py')]))
    first = line_of(text, '### Task 2')
    second = line_of(text, '### Task 2', after=first)
    mark = line_of(text, 'Batch:')
    assert only(check(text)) == [f'Batch 1 (line {mark}): Task 2 has 2 headings (lines {first}, {second}).']


# B4: spans against the tracked tree

def test_b4_modify_untracked():
    text = plan(task('1', [('Modify', 'tools/new.py')]), beta())
    number = line_of(text, 'tools/new.py')
    assert only(check(text)) == [f"Batch 1: Task 1's Modify {code('tools/new.py')} (line {number}) is not a "
                                 f"tracked file."]


def test_b4_test_untracked_says_create():
    text = plan(task('1', [('Modify', 'tools/alpha.py'), ('Test', 'tools/tests/test_new.py')]), beta())
    number = line_of(text, 'test_new.py')
    assert only(check(text)) == [f"Batch 1: Task 1's Test {code('tools/tests/test_new.py')} (line {number}) is not a "
                                 f"tracked file; new file: list it under Create."]


def test_b4_modify_glob_no_match():
    text = plan(task('1', [('Modify', 'tools/*.rs')]), beta())
    number = line_of(text, 'tools/*.rs')
    assert only(check(text)) == [f"Batch 1: Task 1's Modify {code('tools/*.rs')} (line {number}) matches no tracked "
                                 f"file."]


def test_b4_create_tracked():
    text = plan(task('1', [('Create', 'tools/alpha.py')]), beta())
    number = line_of(text, 'tools/alpha.py')
    assert only(check(text)) == [f"Batch 1: Task 1's Create {code('tools/alpha.py')} (line {number}) is already "
                                 f"tracked; list it under Modify."]


def test_b4_create_parent_missing():
    text = plan(task('1', [('Create', 'newdir/thing.py'), ('Create', 'tools/fresh.py'), ('Create', 'lib/tests/')]),
                beta())
    number = line_of(text, 'newdir/thing.py')
    assert only(check(text)) == [f"Batch 1: Task 1's Create {code('newdir/thing.py')} (line {number}): folder "
                                 f"{code('newdir')} holds no tracked file."]


def test_b4_create_glob_parent_missing():
    # A Create glob's folder = the path up to its first wildcard segment; it must hold a tracked file (review m1).
    text = plan(task('1', [('Create', 'newdir/*.py'), ('Create', 'lib/tests/*.py'), ('Create', 'lib/sub/')]),
                beta())
    first = line_of(text, 'newdir/*.py')
    second = line_of(text, 'lib/sub/')
    assert only(check(text)) == [
        f"Batch 1: Task 1's Create {code('newdir/*.py')} (line {first}): folder {code('newdir')} holds no tracked "
        f"file.",
        f"Batch 1: Task 1's Create {code('lib/sub/**')} (line {second}): folder {code('lib/sub')} holds no tracked "
        f"file."]


def test_b4_bare_name():
    text = plan(task('1', [('Modify', 'tools/alpha.py'), ('Modify', 'README.md')]), beta())
    number = line_of(text, 'README.md')
    assert only(check(text)) == [f"Batch 1: Task 1's Modify {code('README.md')} (line {number}) has no folder; name "
                                 f"it from the repo root."]


def test_b4_backslash_root_or_dotdot_span_refused():
    # review N4, T2c-m3: a backslash, a leading / or a .. segment can spell one file two ways; each refuses.
    cases = [('tools/sub' + chr(92) + 'x.py', ' holds a backslash; write it with / from the repo root.'),
             ('/x.py', ' starts with /; name it from the repo root.'),
             ('tools/../lib/new.py', ' holds a .. segment; name it from the repo root.')]
    for span, fault in cases:
        text = plan(task('1', [('Modify', 'tools/alpha.py'), ('Create', span)]), beta())
        number = line_of(text, code(span))
        assert only(check(text)) == [f"Batch 1: Task 1's Create {code(span)} (line {number}){fault}"], span


def test_b4_no_spans():
    text = plan(alpha(), task('2', [], 'Only prose here.'))
    heading = line_of(text, '### Task 2')
    assert only(check(text)) == [f'Batch 1: Task 2 (line {heading}) names no files; a batch member lists its files '
                                 f'under **Files:**.']


def test_b4_ignored_path_refused():
    text = plan(task('1', [('Modify', 'tools/alpha.py'), ('Create', 'temp/out.txt')]), beta())
    number = line_of(text, 'temp/out.txt')
    assert only(check(text, ignored={'temp/out.txt'})) == [
        f"Batch 1: Task 1's Create {code('temp/out.txt')} (line {number}) is ignored by git."]


# B5: test targets

def test_b5_same_target_refused():
    text = plan(alpha(), beta())
    targets = [['lib/*.py'], ['tools/alpha.py', 'tools/beta.py', 'tools/tests/*.py']]
    first = line_of(text, 'tools/alpha.py')
    second = line_of(text, 'tools/beta.py')
    assert only(check(text, test_paths=targets)) == [
        f"Batch 1: Task 1's {code('tools/alpha.py')} (line {first}) and Task 2's {code('tools/beta.py')} "
        f"(line {second}) fall under one test target (paths {code('tools/alpha.py')}, {code('tools/beta.py')}, "
        f"{code('tools/tests/*.py')}){sessions_lanes.SHARED}"]


def test_b5_catch_all_target_ignored():
    text = plan(alpha(), beta())
    assert check(text, test_paths=[['**']]) == {1: []}
    assert check(text, test_paths=[['**', 'tools/alpha.py']]) == {1: []}


def test_b5_component_folder_glob_refused():
    # `dir/**` is a component, not a catch-all: only the exact pattern `**` skips a target (review I1).
    text = plan(alpha(), beta())
    problems = only(check(text, test_paths=[['tools/**'], ['**/*.py']]))
    assert len(problems) == 2
    assert problems[0].endswith(f"fall under one test target (paths {code('tools/**')}){sessions_lanes.SHARED}")
    assert problems[1].endswith(f"fall under one test target (paths {code('**/*.py')}){sessions_lanes.SHARED}")


def test_clean_batch_no_problems():
    # The mark sits inside Task 1's section: its own line never counts as Task 1 naming Task 2.
    lines = ['# A plan', '', *alpha('1', 'Plain prose, then a fence:', '```', 'run it', '```'),
             'Batch: Task 1, Task 2', '', *beta(), *gamma()]
    text = chr(10).join(lines) + chr(10)
    assert check(text) == {1: []}
    targets = [['tools/alpha.py', 'tools/tests/test_alpha.py'], ['tools/beta.py', 'tools/tests/test_beta.py']]
    assert check(text, test_paths=targets) == {1: []}


def test_every_batch_has_a_key():
    text = plan(alpha(), beta(), gamma(), delta(), marks=('Batch: Task 1, Task 2', 'Batch: Task 3, Task 4'))
    assert check(text) == {1: [], 2: []}


def test_is_glob_public():
    assert sessions_lanes.is_glob('tools/*.py') and sessions_lanes.is_glob('a?.md')
    assert not sessions_lanes.is_glob('tools/alpha.py')


def test_b4_tracked_root_file_is_a_sound_span():
    # j500 A1: a tracked file at the repo root names itself; an untracked bare name still asks for its folder.
    tracked = TRACKED | {'catalog.py'}
    text = plan(task('1', [('Modify', 'tools/alpha.py'), ('Modify', 'catalog.py')]), beta())
    assert check(text, tracked=tracked) == {1: []}
    text = plan(task('1', [('Modify', 'tools/alpha.py'), ('Modify', 'catalg.py')]), beta())
    number = line_of(text, 'catalg.py')
    assert only(check(text, tracked=tracked)) == [f"Batch 1: Task 1's Modify {code('catalg.py')} (line {number}) has "
                                                  f"no folder; name it from the repo root."]

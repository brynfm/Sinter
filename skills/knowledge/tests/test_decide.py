"""knowledge.py decide (j194): an owner decision written as a note, the note it supersedes or amends marked, and no
failure leaving a partial or doubled state (spec D1, D2). Temp roots only; the worktree tests make their own repo."""
import os
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

import knowledge
import knowledge_decide
from knowledge_decide import NO_LIBRARY, DecideRefusal, DecideRequest, decide, slug_of
from knowledge_notes import read_note

DAY = '2026-11-26'
DECISIONS = 'docs/knowledge/decisions'
OLD = f'{DECISIONS}/2026-01-01-keep-a.md'
BOM = b'\xef\xbb\xbf'
GIT = shutil.which('git')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# A decision note as a person writes one: plain scalars, LF.
HAND = ('---\ndescription: Keep A.\ntags: [alpha]\nkind: decision\ndecided: 2026-01-01\ndecided_by: owner\n'
        'status: current\nsource: hand\nchecked: 2026-01-01\n---\n# Keep A\n\n## Decision\n\nKeep A.\n\n## Why\n\n'
        'Cheap.\n')


def run(capsys, *argv):
    code = knowledge.main(['decide', *argv])
    return code, capsys.readouterr().out.splitlines()


def short(title, *extra, tags='alpha,beta'):
    """decide's short form: --decision and --why, dated DAY."""
    return ['--title', title, '--tags', tags, '--decision', 'Do X.', '--why', 'Because Y.', '--date', DAY, *extra]


def snapshot(root: Path) -> dict[str, bytes]:
    """Every file under `root` but git's, with its bytes."""
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob('*')
            if path.is_file() and '.git' not in path.relative_to(root).parts}


def clean_check(capsys):
    """(check's exit, its error lines): stale, warn and budget lines warn only."""
    code = knowledge.main(['check'])
    lines = capsys.readouterr().out.splitlines()
    return code, [line for line in lines if not line.startswith(('stale: ', 'warn: ', 'budget: '))]


@pytest.fixture
def library(project, capsys):
    assert knowledge.main(['setup']) == 0
    capsys.readouterr()
    return project


def test_decide_writes_a_note_check_passes(library, capsys):
    code, out = run(capsys, *short('Keep the board: on one page'))
    path = f'{DECISIONS}/{DAY}-keep-the-board-on-one-page.md'
    assert (code, out) == (0, [path])
    assert (library / path).read_bytes().decode('utf-8') == (
        '---\n'
        'description: "Keep the board: on one page"\n'
        'tags: ["alpha", "beta"]\n'
        'kind: "decision"\n'
        f'decided: "{DAY}"\n'
        'decided_by: "owner"\n'
        'written_in: "unknown"\n'
        'status: "current"\n'
        'source: "hand"\n'
        f'checked: "{DAY}"\n'
        '---\n'
        '# Keep the board: on one page\n'
        '\n'
        '## Decision\n'
        '\n'
        'Do X.\n'
        '\n'
        '## Why\n'
        '\n'
        'Because Y.\n')
    assert f'{path} -- Keep the board: on one page -- decided {DAY}' in (
        library / 'docs/knowledge/INDEX.md').read_text(encoding='utf-8')
    assert clean_check(capsys) == (0, [])


def test_without_a_date_the_note_takes_today_and_a_refusal_raises(library):
    request = DecideRequest('Pick one', ['alpha'], None, 'A.', 'B.', None, [], None, None, None)
    path = decide(library, request, date(2027, 3, 4))
    assert path.name == '2027-03-04-pick-one.md' and path.is_file()
    assert 'decided: "2027-03-04"' in path.read_text(encoding='utf-8')
    with pytest.raises(DecideRefusal, match='already exists'):
        decide(library, request, date(2027, 3, 4))


@pytest.mark.parametrize('title, slug', [
    ('Keep A, not B!', 'keep-a-not-b'),
    ('  Café -- naming  ', 'cafe-naming'),
    ('word ' * 20, '-'.join(['word'] * 12)),  # cut at the last dash within 60 characters
    ('x' * 70, 'x' * 60),  # one long word: cut at 60
], ids=['punctuation', 'accent', 'cut-at-a-dash', 'one-long-word'])
def test_slug_is_lower_case_words_capped_at_60_cut_at_a_dash(title, slug):
    assert slug_of(title) == slug


def test_body_file_form_needs_decision_and_why_and_at_most_40_lines(library, write, capsys):
    good = '## Decision\n\nKeep A.\n\n## Why\n\nCheap.\n\n## Options weighed\n\n- B: dearer.\n'
    write('temp/good.md', good.replace('\n', '\r\n'))  # a CRLF body file: the note is LF
    code, out = run(capsys, '--title', 'Keep A', '--tags', 'alpha', '--body-file', 'temp/good.md', '--date', DAY)
    assert code == 0
    assert (library / out[0]).read_bytes().decode('utf-8').endswith('---\n# Keep A\n\n' + good)
    core = '## Decision\n\nKeep B.\n\n## Why\n\nCheap.\n'  # 7 lines; the note's body adds the H1 and a blank
    write('temp/no-why.md', '## Decision\n\nKeep B.\n')
    write('temp/empty-why.md', '## Decision\n\nKeep B.\n\n## Why\n\n')
    write('temp/41.md', core + 'x\n' * 32)
    write('temp/40.md', core + 'x\n' * 31)
    before = snapshot(library)
    for body, line in (('temp/no-why.md', 'body: no ## Why section (or nothing under it)'),
                       ('temp/empty-why.md', 'body: no ## Why section (or nothing under it)'),
                       ('temp/41.md', 'body: 41 lines with the H1 (max 40)')):
        assert run(capsys, '--title', 'Keep B', '--tags', 'alpha', '--body-file', body, '--date', DAY) == (1, [line])
    assert snapshot(library) == before
    code, out = run(capsys, '--title', 'Keep B', '--tags', 'alpha', '--body-file', 'temp/40.md', '--date', DAY)
    assert code == 0 and read_note(library, out[0]).lines == 51  # 11 frontmatter lines + 40


def test_where_paths_are_stored_from_the_project_root(library, capsys):  # review T2-m4
    code, [path] = run(capsys, *short('Keep A', '--where', './art/logo.png', '--where', str(library / 'docs' / 'x.md')))
    assert code == 0 and 'where: ["art/logo.png", "docs/x.md"]\n' in (library / path).read_text(encoding='utf-8')


def test_an_absolute_in_project_supersedes_is_accepted(library, write, capsys):  # review T2-m8
    write(OLD, HAND)
    code, [new] = run(capsys, *short('Use B', '--supersedes', str(library / OLD)))
    assert code == 0 and f'supersedes: "{OLD}"' in (library / new).read_text(encoding='utf-8')
    assert f'superseded_by: "{new}"' in (library / OLD).read_text(encoding='utf-8')


def test_a_name_taken_after_validation_is_refused_and_the_other_note_kept(library, capsys, monkeypatch):
    # review T2-m1: same title, same day, another session writes between the exists check and the write
    path = library / DECISIONS / f'{DAY}-keep-a.md'
    real = knowledge_decide.note_errors

    def racing(root, note, pending=None):
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'the other session\'s note\n')
        return real(root, note, pending)
    monkeypatch.setattr(knowledge_decide, 'note_errors', racing)
    assert run(capsys, *short('Keep A')) == (
        1, [f'{DECISIONS}/{DAY}-keep-a.md already exists: supersede or amend it, or pick another title'])
    assert path.read_bytes() == b'the other session\'s note\n'


def test_an_old_note_edited_after_validation_is_refused_and_kept(library, write, capsys, monkeypatch):
    # review T2-m1: a hand edit of the old note between its read and its replace is never lost
    write(OLD, HAND)
    assert knowledge.main(['index']) == 0
    capsys.readouterr()
    edited = HAND.replace('Cheap.', 'Cheap, and a hand edit.').encode('utf-8')
    real, done = knowledge_decide.note_errors, []

    def editing(root, note, pending=None):
        if not done:
            done.append((library / OLD).write_bytes(edited))
        return real(root, note, pending)
    monkeypatch.setattr(knowledge_decide, 'note_errors', editing)
    before = {**snapshot(library), OLD: edited}
    new = f'{DECISIONS}/{DAY}-use-b.md'
    assert run(capsys, *short('Use B', '--supersedes', OLD)) == (
        1, [f'{OLD} changed since decide read it: removed {new}; nothing changed'])
    assert snapshot(library) == before


def test_where_paths_are_stored_posix_and_by_names_the_decider(library, capsys):
    code, [path] = run(capsys, *short('Keep A', '--where', 'temp\\plan.md', '--where', 'docs/spec.md',
                                      '--by', 'coordinator'))
    text = (library / path).read_text(encoding='utf-8')
    assert 'decided_by: "coordinator"\n' in text and 'where: ["temp/plan.md", "docs/spec.md"]\n' in text
    assert clean_check(capsys) == (0, [])  # a missing where path warns only


def test_a_note_names_the_chat_that_wrote_it(library, capsys, monkeypatch):  # j745 (j744 i1): a forged note traces
    monkeypatch.setenv('CODEX_THREAD_ID', 'thread-7')
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'abc-123')
    code, [path] = run(capsys, *short('Keep A'))  # a Codex worker under a Claude chat: its own id, not the dispatcher's
    assert code == 0 and 'written_in: "codex:thread-7"\n' in (library / path).read_text(encoding='utf-8')
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'x"\nkind: forged')  # not an id: never a frontmatter line
    monkeypatch.delenv('CODEX_THREAD_ID')
    code, [path] = run(capsys, *short('Keep B'))
    assert code == 0 and 'written_in: "unknown"\n' in (library / path).read_text(encoding='utf-8')
    assert clean_check(capsys) == (0, [])


def test_supersede_marks_the_old_note_and_puts_the_banner_below_its_h1(library, capsys):
    _, [old] = run(capsys, *short('Keep A'))
    before = (library / old).read_bytes().decode('utf-8')
    code, [new] = run(capsys, *short('Use B, not A', '--supersedes', old.replace('/', '\\')))
    assert code == 0
    assert (library / old).read_bytes().decode('utf-8') == before.replace(
        'status: "current"\n', 'status: "superseded"\n').replace(
        '---\n# Keep A\n', f'superseded_by: "{new}"\n---\n# Keep A\n> Superseded by {new} ({DAY})\n')
    assert f'status: "current"\nsupersedes: "{old}"\nsource:' in (library / new).read_text(encoding='utf-8')
    assert clean_check(capsys) == (0, [])
    assert knowledge.main(['find', '--decisions', 'keep']) == 0
    assert capsys.readouterr().out.splitlines() == [
        f'{old} -- Keep A -- decided {DAY} -- superseded by {DAY}-use-b-not-a.md']


def test_amend_appends_and_a_second_amend_accumulates(library, capsys):
    _, [old] = run(capsys, *short('Keep A'))
    before = (library / old).read_bytes().decode('utf-8')
    _, [first] = run(capsys, *short('Keep A, also in B', '--amends', old))
    _, [second] = run(capsys, *short('Keep A, also in C', '--amends', old))
    assert (library / old).read_bytes().decode('utf-8') == before.replace(
        '---\n# Keep A\n', f'amended_by: ["{first}", "{second}"]\n---\n# Keep A\n'
        f'> Amended by {second} ({DAY})\n> Amended by {first} ({DAY})\n')
    assert f'amends: "{old}"' in (library / second).read_text(encoding='utf-8')
    assert clean_check(capsys) == (0, [])


def test_deferred_needs_reopen_when(library, capsys):
    before = snapshot(library)
    assert run(capsys, *short('Park X', '--deferred')) == (1, ['deferred needs a reopen trigger (--reopen-when)'])
    assert run(capsys, *short('Park X', '--deferred', '--reopen-when', '  ')) == (
        1, ['deferred needs a reopen trigger (--reopen-when)'])
    assert run(capsys, *short('Park X', '--reopen-when', 'Y ships')) == (1, ['--reopen-when needs --deferred'])
    assert snapshot(library) == before
    code, [path] = run(capsys, *short('Park X', '--deferred', '--reopen-when', 'Y ships'))
    text = (library / path).read_text(encoding='utf-8')
    assert 'status: "deferred"\nreopen_when: "Y ships"\n' in text
    assert text.endswith('## Why\n\nBecause Y.\n\n## Reopen when\n\nY ships\n')
    assert clean_check(capsys) == (0, [])


def _no_library(root, put):
    return short('Keep B'), NO_LIBRARY


def _punctuation_title(root, put):
    return short('?! -- ...'), 'title: "?! -- ..." needs ASCII letters or digits for its file name'


def test_body_file_outside_the_project_is_refused_unread(library, capsys, tmp_path_factory):
    outside = tmp_path_factory.mktemp('elsewhere') / 'body.md'
    outside.write_text('## Decision\n\nKeep C.\n\n## Why\n\nCheap.\n', encoding='utf-8')
    before = snapshot(library)
    for given in (str(outside), '../' + outside.parent.name + '/body.md'):
        code, out = run(capsys, '--title', 'Keep C', '--tags', 'alpha', '--body-file', given, '--date', DAY)
        assert code == 1 and out == [f'body file: {given} is outside the project; write it in the project (temp/)']
    assert snapshot(library) == before


def test_a_server_path_leaves_the_project_without_being_resolved(library, monkeypatch):
    def refuse(self, strict=False):
        raise AssertionError(f'resolved {self}')

    monkeypatch.setattr(Path, 'resolve', refuse)
    assert knowledge_decide.project_path(library, '//server/share/body.md') is None


def _non_ascii_title(root, put):  # review T2-m5: its letters fold to nothing
    return short('\u041b\u043e\u0433\u043e'), ('title: "\u041b\u043e\u0433\u043e" needs ASCII letters or digits '
                                       'for its file name')


def _body_file_without_decision(root, put):  # review T2-m8
    put('temp/body.md', '## Why\n\nB.\n')
    return (['--title', 'Keep B', '--tags', 'alpha', '--body-file', 'temp/body.md', '--date', DAY],
            'body: no ## Decision section (or nothing under it)')


def _body_file_and_decision(root, put):
    put('temp/body.md', '## Decision\n\nA.\n\n## Why\n\nB.\n')
    return short('Keep B', '--body-file', 'temp/body.md'), 'give --body-file or --decision and --why, not both'


def _no_body(root, put):
    return ['--title', 'Keep B', '--tags', 'alpha', '--date', DAY], 'no body: give --body-file, or --decision and --why'


def _half_short_form(root, put):
    return (['--title', 'Keep B', '--tags', 'alpha', '--decision', 'A.', '--date', DAY],
            'short form needs both --decision and --why')


def _long_description(root, put):
    return short('Keep B', '--description', 'd' * 161), 'description: 161 characters (max 160)'


def _long_trigger(root, put):
    return short('Keep B', '--deferred', '--reopen-when', 'r' * 161), 'reopen_when: 161 characters (max 160)'


def _two_line_description(root, put):
    return short('Keep B', '--description', 'one\ntwo'), 'description: must be one line'


def _old_without_h1(root, put):
    put(OLD, HAND.replace('# Keep A\n\n', ''))
    return short('Keep B', '--supersedes', OLD), f'supersedes: {OLD} has no H1 to put the banner under'


def _empty_title(root, put):
    return short('   '), 'title: empty'


def _long_title(root, put):
    return short('t' * 81), 'title: 81 characters (max 80)'


def _no_tags(root, put):
    return short('Keep B', tags=' , '), 'tags: none given (--tags a,b)'


def _bad_date(root, put):
    return short('Keep B', '--date', '2026-13-01'), 'date: 2026-13-01 is not YYYY-MM-DD'


def _missing_old(root, put):
    return (short('Keep B', '--supersedes', f'{DECISIONS}/missing.md'),
            f'supersedes: {DECISIONS}/missing.md is not a note in docs/knowledge/')


def _old_outside_library(root, put):
    put('README.md', HAND)
    return short('Keep B', '--amends', 'README.md'), 'amends: README.md is not a note in docs/knowledge/'


def _both_pointers(root, put):
    put(OLD, HAND)
    return short('Keep B', '--supersedes', OLD, '--amends', OLD), 'give --supersedes or --amends, not both'


def _old_not_a_decision(root, put):
    put('docs/knowledge/plain.md', '---\ndescription: A fact.\n---\n# Fact\n')
    return (short('Keep B', '--supersedes', 'docs/knowledge/plain.md'),
            'supersedes: docs/knowledge/plain.md is not a decision note (no kind: decision)')


def _already_superseded(root, put):
    successor = f'{DECISIONS}/2026-02-01-use-b.md'
    put(OLD, HAND.replace('status: current\n', f'status: superseded\nsuperseded_by: {successor}\n'))
    put(successor, HAND.replace('Keep A', 'Use B').replace('status: current\n',
                                                           f'status: current\nsupersedes: {OLD}\n'))
    return short('Use C', '--supersedes', OLD), f'supersedes: {OLD} is already superseded by {successor}'


def _old_not_utf8(root, put):
    put(OLD, HAND)
    (root / OLD).write_bytes((root / OLD).read_bytes().replace(b'Cheap.', b'Cheap \xff.'))
    return short('Keep B', '--amends', OLD), f'amends: {OLD} is not valid UTF-8'


def _old_frontmatter_unparsable(root, put):
    put(OLD, HAND.replace('tags: [alpha]', 'tags: [alpha'))
    return (short('Keep B', '--supersedes', OLD),
            f"supersedes: {OLD}: frontmatter does not parse (tags: flow list does not end with ']')")


def _old_amended_by_a_map(root, put):
    put(OLD, HAND.replace('status: current\n', 'status: current\namended_by: {a: b}\n'))
    return short('Keep B', '--amends', OLD), f'amends: {OLD}: amended_by is not a path or a list of paths'


def _existing_name(root, put):
    put(f'{DECISIONS}/{DAY}-keep-b.md', 'anything\n')
    return short('Keep B'), f'{DECISIONS}/{DAY}-keep-b.md already exists: supersede or amend it, or pick another title'


def _deferred_without_trigger(root, put):
    return short('Keep B', '--deferred'), 'deferred needs a reopen trigger (--reopen-when)'


def _new_note_fails_check(root, put):
    put('temp/body.md', '## Decision\n\nSee [the plan](missing.md).\n\n## Why\n\nB.\n')
    return (['--title', 'Keep B', '--tags', 'alpha', '--body-file', 'temp/body.md', '--date', DAY],
            f'not written: {DECISIONS}/{DAY}-keep-b.md: broken link: missing.md')


def _where_machine_path(root, put):
    return (short('Keep B', '--where', 'C:/Users/x/plan.md'),
            f'not written: {DECISIONS}/{DAY}-keep-b.md: where: C:/Users/x/plan.md is not project-relative '
            '(absolute, drive, ~ or ..)')


def _old_note_fails_check(root, put):
    put(OLD, HAND.replace('Cheap.', 'Cheap; see [x](gone.md).'))
    return short('Keep B', '--supersedes', OLD), f'not written: {OLD}: broken link: gone.md'


@pytest.mark.parametrize('case', [
    _no_library, _punctuation_title, _body_file_and_decision, _no_body, _half_short_form, _long_description,
    _long_trigger, _two_line_description, _old_without_h1, _empty_title, _long_title, _no_tags, _bad_date,
    _missing_old, _old_outside_library, _both_pointers, _old_not_a_decision, _already_superseded, _old_not_utf8,
    _old_frontmatter_unparsable, _old_amended_by_a_map, _existing_name, _deferred_without_trigger,
    _new_note_fails_check,
    _where_machine_path, _old_note_fails_check, _non_ascii_title, _body_file_without_decision,
], ids=lambda case: case.__name__.lstrip('_'))
def test_every_refusal_writes_nothing(project, write, capsys, case):
    if case is not _no_library:
        assert knowledge.main(['setup']) == 0
    argv, line = case(project, write)
    capsys.readouterr()
    before = snapshot(project)
    assert run(capsys, *argv) == (1, [line])
    assert snapshot(project) == before


def test_old_note_write_failing_removes_the_new_note(library, write, capsys, monkeypatch):
    write(OLD, HAND)
    assert knowledge.main(['index']) == 0
    capsys.readouterr()
    before = snapshot(library)
    real = knowledge_decide.write_inside

    def failing(root, path, data):
        if path.name == Path(OLD).name:
            raise OSError(28, 'No space left on device')
        real(root, path, data)
    monkeypatch.setattr(knowledge_decide, 'write_inside', failing)
    new = f'{DECISIONS}/{DAY}-use-b.md'
    assert run(capsys, *short('Use B', '--supersedes', OLD)) == (
        1, [f'{OLD} not written ([Errno 28] No space left on device): removed {new}; nothing changed'])
    assert snapshot(library) == before


@pytest.mark.parametrize('newline, bom', [(b'\r\n', b''), (b'\n', BOM), (b'\r\n', BOM)],
                         ids=['crlf', 'bom', 'crlf-bom'])
@pytest.mark.parametrize('mode', ['supersedes', 'amends'])
def test_crlf_and_bom_old_note_keeps_every_byte_outside_the_edited_lines(library, capsys, newline, bom, mode):
    lines = [b'---', 'description: "Keep A, café"'.encode('utf-8'), b'tags: [alpha]', b'kind: decision',
             b'decided: 2026-01-01', b'decided_by: owner', b'status: current', b'# a comment line', b'source: hand',
             b'checked: 2026-01-01', b'---', b'# Keep A  ', b'', b'## Decision', b'', b'Keep A.   ', b'\t',
             b'## Why', b'', 'Cheap \u2014 and \u00e9.'.encode('utf-8'), b'']
    (library / DECISIONS).mkdir(parents=True)
    (library / OLD).write_bytes(bom + newline.join(lines))
    code, [new] = run(capsys, *short('Use B', f'--{mode}', OLD))
    assert code == 0
    edited = list(lines)
    if mode == 'supersedes':
        edited[6] = b'status: "superseded"'
        edited[10:10] = [f'superseded_by: "{new}"'.encode()]  # before the closing ---; the H1 moves to 12
        edited[13:13] = [f'> Superseded by {new} ({DAY})'.encode()]
    else:
        edited[10:10] = [f'amended_by: ["{new}"]'.encode()]
        edited[13:13] = [f'> Amended by {new} ({DAY})'.encode()]
    assert (library / OLD).read_bytes() == bom + newline.join(edited)
    assert clean_check(capsys) == (0, [])


def test_an_h1_ending_the_file_gains_its_line_ending_and_the_banner_ends_the_file(library, capsys):
    lines = [b'---', b'description: Keep A.', b'kind: decision', b'decided: 2026-01-01', b'decided_by: owner',
             b'status: current', b'---', b'# Keep A']
    (library / DECISIONS).mkdir(parents=True)
    (library / OLD).write_bytes(b'\r\n'.join(lines))
    code, [new] = run(capsys, *short('Use B', '--supersedes', OLD))
    assert code == 0
    assert (library / OLD).read_bytes() == b'\r\n'.join(
        lines[:5] + [b'status: "superseded"', f'superseded_by: "{new}"'.encode(), b'---', b'# Keep A',
                     f'> Superseded by {new} ({DAY})'.encode()])
    assert clean_check(capsys) == (0, [])


def test_an_index_write_failing_after_the_note_names_it_and_keeps_the_note(library, capsys, monkeypatch):
    real = knowledge_decide.write_inside

    def failing(root, path, data):
        if path.name == 'INDEX.md':
            raise OSError(13, 'Permission denied')
        real(root, path, data)
    monkeypatch.setattr(knowledge_decide, 'write_inside', failing)
    path = f'{DECISIONS}/{DAY}-keep-a.md'
    assert run(capsys, *short('Keep A')) == (1, [
        f'wrote {path}; docs/knowledge/INDEX.md not written ([Errno 13] Permission denied): run knowledge.py index'])
    assert (library / path).is_file()


def test_an_index_write_failing_after_both_notes_names_both(library, write, capsys, monkeypatch):  # review T2-m2
    write(OLD, HAND)
    real = knowledge_decide.write_inside

    def failing(root, path, data):
        if path.name == 'INDEX.md':
            raise OSError(13, 'Permission denied')
        real(root, path, data)
    monkeypatch.setattr(knowledge_decide, 'write_inside', failing)
    new = f'{DECISIONS}/{DAY}-use-b.md'
    assert run(capsys, *short('Use B', '--supersedes', OLD)) == (1, [
        f'wrote {new} and {OLD}; docs/knowledge/INDEX.md not written ([Errno 13] Permission denied): '
        'run knowledge.py index'])


def test_a_new_note_that_cannot_be_removed_after_the_old_write_fails_is_named(library, write, capsys, monkeypatch):
    write(OLD, HAND)
    new = f'{DECISIONS}/{DAY}-use-b.md'
    real_write, real_unlink = knowledge_decide.write_inside, Path.unlink

    def failing_write(root, path, data):
        if path.name == Path(OLD).name:
            raise OSError(28, 'No space left on device')
        real_write(root, path, data)

    def failing_unlink(self, missing_ok=False):
        if self.name == Path(new).name:
            raise PermissionError(13, 'Permission denied')
        real_unlink(self, missing_ok)
    monkeypatch.setattr(knowledge_decide, 'write_inside', failing_write)
    monkeypatch.setattr(Path, 'unlink', failing_unlink)
    assert run(capsys, *short('Use B', '--supersedes', OLD)) == (1, [
        f'{OLD} not written ([Errno 28] No space left on device); {new} is written and could not be removed '
        '([Errno 13] Permission denied): delete it by hand'])
    assert (library / OLD).read_text(encoding='utf-8') == HAND


def test_a_check_failing_on_the_written_notes_is_named_as_a_bug(library, capsys, monkeypatch):
    real = knowledge_decide.note_errors
    monkeypatch.setattr(knowledge_decide, 'note_errors',
                        lambda root, note, pending=None: real(root, note, pending) if pending else ['x.md: forced'])
    path = f'{DECISIONS}/{DAY}-keep-a.md'
    assert run(capsys, *short('Keep A')) == (1, [f'wrote {path}, but check fails on it (a decide bug): x.md: forced'])
    assert (library / path).is_file()


def test_awkward_title_and_trigger_round_trip(library, capsys):
    title = 'Ship "fast" mode: A, B # not C \\ D'
    trigger = 'when "x": y, z # w \\ v'
    code, [path] = run(capsys, '--title', title, '--tags', 'fast,mode', '--decision', 'D.', '--why', 'W.',
                       '--date', DAY, '--deferred', '--reopen-when', trigger)
    assert (code, path) == (0, f'{DECISIONS}/{DAY}-ship-fast-mode-a-b-not-c-d.md')
    assert clean_check(capsys) == (0, [])
    note = read_note(library, path)
    assert (note.title, note.fields['description'], note.fields['reopen_when']) == (title, title, trigger)
    assert knowledge.main(['find', '--decisions', 'fast', 'mode']) == 0
    assert capsys.readouterr().out.splitlines() == [
        f'{path} -- {title} -- decided {DAY} -- deferred: reopen when {trigger}']


# --- linked git worktrees: a temp repo of the test's own, git config isolated --------------------------------------

@pytest.fixture
def git_repo(tmp_path, monkeypatch):
    """make(ignore) -> (main tree, linked worktree): a temp repo whose .gitignore holds `ignore`, one commit, and a
    worktree beside it. Global and system git config are off, so decide's own git calls see only this repo's."""
    if GIT is None:
        pytest.skip('git not installed')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    for variable in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE'):
        monkeypatch.delenv(variable, raising=False)
    for variable in ('GIT_AUTHOR_NAME', 'GIT_COMMITTER_NAME'):
        monkeypatch.setenv(variable, 'test')
    for variable in ('GIT_AUTHOR_EMAIL', 'GIT_COMMITTER_EMAIL'):
        monkeypatch.setenv(variable, 'test@example.invalid')

    def git(*args, cwd):
        subprocess.run([GIT, *args], cwd=cwd, check=True, capture_output=True, creationflags=NO_WINDOW)

    def make(ignore: str) -> tuple[Path, Path]:
        main, tree = tmp_path / 'main', tmp_path / 'tree'
        main.mkdir()
        git('init', '-q', cwd=main)
        (main / '.gitignore').write_text(ignore, encoding='utf-8')
        git('add', '.gitignore', cwd=main)
        git('commit', '-q', '-m', 'start', cwd=main)
        git('worktree', 'add', '-q', str(tree), cwd=main)
        return main, tree
    return make


def test_a_linked_worktree_with_an_ignored_library_refuses_and_names_the_main_tree(git_repo, monkeypatch, capsys):
    main, tree = git_repo('docs/\n')
    monkeypatch.chdir(tree)
    assert knowledge.main(['setup']) == 0
    capsys.readouterr()
    before = snapshot(tree)
    assert run(capsys, *short('Keep A')) == (1, [
        'a linked git worktree with docs/knowledge gitignored: notes written here are never seen from the main '
        f'tree; run decide there: {main.resolve()}'])
    assert snapshot(tree) == before
    monkeypatch.chdir(main)  # the main tree: ignored docs/ is its own library
    assert knowledge.main(['setup']) == 0
    capsys.readouterr()
    assert run(capsys, *short('Keep A')) == (0, [f'{DECISIONS}/{DAY}-keep-a.md'])


def test_a_linked_worktree_with_a_tracked_library_writes_there(git_repo, monkeypatch, capsys):
    main, tree = git_repo('temp/\n')
    monkeypatch.chdir(tree)
    assert knowledge.main(['setup']) == 0
    capsys.readouterr()
    assert run(capsys, *short('Keep A')) == (0, [f'{DECISIONS}/{DAY}-keep-a.md'])
    assert (tree / DECISIONS / f'{DAY}-keep-a.md').is_file()


def test_git_absent_or_timing_out_is_not_an_ignored_worktree(project, monkeypatch):  # review T2-m8
    monkeypatch.setattr(knowledge_decide.shutil, 'which', lambda name: None)
    assert knowledge_decide.ignored_worktree_main(project) is None
    monkeypatch.setattr(knowledge_decide.shutil, 'which', lambda name: 'git')

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired('git', knowledge_decide.GIT_SECONDS)
    monkeypatch.setattr(knowledge_decide.subprocess, 'run', slow)
    assert knowledge_decide.ignored_worktree_main(project) is None


def test_a_main_tree_whose_git_folder_is_not_dot_git_is_named_without_a_path(tmp_path, monkeypatch):
    # review T2-m3: a separate git dir or a bare repo: the common dir's parent is not the main tree
    common = tmp_path / 'store' / 'repo.git'

    def fake(root, *args):
        out = f'{common}/worktrees/tree\n{common}\n' if args[0] == 'rev-parse' else ''
        return subprocess.CompletedProcess(['git', *args], 0, out.encode('utf-8'), b'')
    monkeypatch.setattr(knowledge_decide, '_git', fake)
    assert knowledge_decide.ignored_worktree_main(tmp_path) == 'the main worktree'
    common = tmp_path / 'main' / '.git'
    assert knowledge_decide.ignored_worktree_main(tmp_path) == str((tmp_path / 'main').resolve())


def test_the_line_classifier_is_public():  # review T2-m7: decide imports no private name
    import knowledge_notes
    assert knowledge_decide.classified is knowledge_notes.classified
    assert not hasattr(knowledge_notes, '_classified')

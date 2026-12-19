"""Tests for `show`, staleness and `index` (j227 T2)."""
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

import knowledge
import knowledge_check as check_module
import knowledge_notes as notes
import knowledge_search as search

SCRIPT = Path(__file__).resolve().parents[1] / 'skill' / 'knowledge.py'
TODAY = date(2026, 10, 17)
BODY = '# Restore\nintro text\n## How to restore\nstep one\n### Detail\nfine print\n## Related\n- [x](x.md)\n'


def run(capsys, *argv):
    code = knowledge.main(list(argv))
    return code, capsys.readouterr().out


def only_note(project):
    [loaded] = notes.load_notes(project)
    return loaded


def test_show_prints_the_whole_note(note, project, capsys):
    path = note('x', 'Restore.', BODY, checked='2026-10-17')
    code, out = run(capsys, 'show', 'docs/knowledge/x.md')
    assert code == 0
    assert out == path.read_text(encoding='utf-8')


def test_show_section_prefix_case_insensitive(note, capsys):
    note('x', 'Restore.', BODY)
    code, out = run(capsys, 'show', 'docs/knowledge/x.md', '--section', 'how to')
    assert code == 0
    assert out == '## How to restore\nstep one\n### Detail\nfine print\n'


def test_show_section_ends_at_a_heading_of_the_same_or_higher_level(note, capsys):
    note('x', 'Restore.', BODY)
    assert run(capsys, 'show', 'docs/knowledge/x.md', '--section', 'Detail')[1] == '### Detail\nfine print\n'
    assert run(capsys, 'show', 'docs/knowledge/x.md', '--section', 'related')[1] == '## Related\n- [x](x.md)\n'
    assert run(capsys, 'show', 'docs/knowledge/x.md', '--section', '## Related')[1] == '## Related\n- [x](x.md)\n'


def test_show_prefers_the_exact_heading_over_an_earlier_prefix(note, capsys):
    note('x', 'Restore.', '# T\n## Related work\nlong\n## Related\nshort\n')
    assert run(capsys, 'show', 'docs/knowledge/x.md', '--section', 'related')[1] == '## Related\nshort\n'
    assert run(capsys, 'show', 'docs/knowledge/x.md', '--section', 'related w')[1] == '## Related work\nlong\n'


def test_show_missing_section_lists_headings_exit_1(note, capsys):
    note('x', 'Restore.', BODY)
    code, out = run(capsys, 'show', 'docs/knowledge/x.md', '--section', 'nope')
    assert code == 1
    assert out == 'no section "nope" in docs/knowledge/x.md; headings: Restore; How to restore; Detail; Related\n'
    note('bare', 'No headings.', 'text only\n')
    out = run(capsys, 'show', 'docs/knowledge/bare.md', '--section', 'nope')[1]
    assert out.endswith('headings: (none)\n')


def test_show_accepts_backslash_path(note, capsys):
    note('x', 'Restore.', BODY)
    code, out = run(capsys, 'show', 'docs\\knowledge\\x.md', '--section', 'related')
    assert code == 0 and out.startswith('## Related\n')


def test_show_a_section_of_an_area_file(write, capsys):
    write('.claude/rules/areas/net.md', '---\npaths: "src/net/**"\n---\n# Net\nintro\n'
                                        '## Never trust client time\nuse the server clock\n## Other\nx\n')
    code, out = run(capsys, 'show', '.claude/rules/areas/net.md', '--section', 'Never trust client time')
    assert (code, out) == (0, '## Never trust client time\nuse the server clock\n')


def test_show_unknown_and_outside_paths_exit_1(note, project, capsys):
    note('x', 'Restore.', BODY)
    assert run(capsys, 'show', 'docs/knowledge/missing.md') == (1, 'no such file: docs/knowledge/missing.md\n')
    assert run(capsys, 'show', 'docs/knowledge') == (1, 'no such file: docs/knowledge\n')
    outside = project.parent / 'outside.md'
    outside.write_text('secret', encoding='utf-8')
    for text in ('../outside.md', str(outside)):
        code, out = run(capsys, 'show', text)
        assert code == 1 and out == f'not inside the project: {text}\n'


def test_show_accepts_an_absolute_path_inside_the_project(note, project, capsys):
    path = note('x', 'Restore.', BODY)
    assert run(capsys, 'show', str(path), '--section', 'related')[1].startswith('## Related\n')


PROJECT_DOC = ('# Project\nrules, rules, rules\n## Gates\nrun them\n```\n# not a heading\n```\n### Detail\n'
               'fine print\n')


def long_body(lines: int) -> str:
    """A note body of exactly `lines` lines under one heading."""
    return '# Big\n' + ''.join(f'line {number}\n' for number in range(lines - 1))


def test_show_outlines_a_file_with_no_frontmatter_instead_of_dumping_it(write, capsys):
    write('CLAUDE.md', PROJECT_DOC)
    assert run(capsys, 'show', 'CLAUDE.md') == (
        0, '9 lines; use --section <heading>\n# Project\n## Gates\n### Detail\n')  # not the body, not the fenced `#`
    assert run(capsys, 'show', 'CLAUDE.md', '--section', 'gates') == (
        0, '## Gates\nrun them\n```\n# not a heading\n```\n### Detail\nfine print\n')


def test_show_outlines_a_file_whose_frontmatter_never_closes(write, capsys):
    write('open.md', '---\ndescription: "A."\n# Title\ntext\n')
    assert run(capsys, 'show', 'open.md') == (0, '4 lines; use --section <heading>\n# Title\n')


def test_show_outline_without_headings_says_so(write, capsys):
    write('plain.txt', 'just\r\ntext\r\n')
    assert run(capsys, 'show', 'plain.txt') == (0, '2 lines; use --section <heading>\n(no headings)\n')


def test_show_prints_a_note_of_150_lines_whole_and_outlines_one_of_151(note, capsys):
    whole = note('fits', 'Fits.', long_body(147))  # 3 frontmatter lines
    assert whole.read_text(encoding='utf-8').count('\n') == 150
    assert run(capsys, 'show', 'docs/knowledge/fits.md') == (0, whole.read_text(encoding='utf-8'))
    note('over', 'Over.', long_body(148))
    assert run(capsys, 'show', 'docs/knowledge/over.md') == (0, '151 lines; use --section <heading>\n# Big\n')
    assert run(capsys, 'show', 'docs/knowledge/over.md', '--section', 'big')[1].count('\n') == 148


def test_show_outlines_a_long_area_file_and_prints_a_short_one_whole(write, capsys):
    short = write('.claude/rules/areas/net.md', '---\npaths: "src/net/**"\n---\n# Net\nintro\n')
    assert run(capsys, 'show', '.claude/rules/areas/net.md') == (0, short.read_text(encoding='utf-8'))
    write('.claude/rules/areas/big.md', '---\npaths: "src/**"\n---\n' + long_body(160))
    assert run(capsys, 'show', '.claude/rules/areas/big.md') == (0, '163 lines; use --section <heading>\n# Big\n')


def test_show_puts_the_stale_line_before_the_outline(note, capsys):
    note('old', 'Old.', long_body(160), checked='2000-01-01', sources=['https://example.com/a'])
    first, second, third = run(capsys, 'show', 'docs/knowledge/old.md')[1].splitlines()
    assert re.fullmatch(r'STALE \(checked 2000-01-01; \d+ days\)', first)
    assert (second, third) == ('165 lines; use --section <heading>', '# Big')


def test_show_outlines_the_generated_index(note, capsys):
    note('x', 'Restore.')
    run(capsys, 'index')
    assert run(capsys, 'show', 'docs/knowledge/INDEX.md') == (
        0, '3 lines; use --section <heading>\n# Knowledge index (generated by knowledge.py index; do not edit)\n')


def test_stale_web_source(note, project):
    note('x', 'd', checked='2025-01-01', sources=['https://example.com/a'])
    assert search.stale(only_note(project), project, 180, TODAY) == 'STALE (checked 2025-01-01; 654 days)'
    note('x', 'd', checked='2026-10-01', sources=['https://example.com/a'])
    assert search.stale(only_note(project), project, 180, TODAY) is None
    note('x', 'd', checked='2026-04-20', sources=['https://example.com/a'])  # exactly 180 days is still fresh
    assert search.stale(only_note(project), project, 180, TODAY) is None
    assert search.stale(only_note(project), project, 179, TODAY) == 'STALE (checked 2026-04-20; 180 days)'
    note('x', 'd', checked='2025-01-01', sources=['HTTPS://Example.com/a'])  # a scheme is not case-sensitive
    assert search.stale(only_note(project), project, 180, TODAY) == 'STALE (checked 2025-01-01; 654 days)'


def test_age_alone_makes_only_a_web_source_stale(note, project):
    note('local-only', 'd', checked='2000-01-01', sources=['docs/a.md'])
    note('no-sources', 'd', checked='2000-01-01')
    note('no-checked', 'd', sources=['https://example.com/a'])
    note('bad-checked', 'd', checked='yesterday', sources=['https://example.com/a'])
    for loaded in notes.load_notes(project):
        assert search.stale(loaded, project, 180, TODAY) is None, loaded.path


def git(project, *args, when=None):
    env = dict(os.environ, **({} if when is None else {'GIT_COMMITTER_DATE': when, 'GIT_AUTHOR_DATE': when}))
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', *args],
                   cwd=project, check=True, capture_output=True, env=env)


@pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')
def test_stale_local_source_changed_after_checked(note, write, project):
    shutil.rmtree(project / '.git')
    git(project, 'init', '-q')
    for name in ('src.txt', 'other.txt', 'sub/deep.txt'):
        write(name, 'v1\n')
    git(project, 'add', 'src.txt', 'other.txt', 'sub/deep.txt')
    git(project, 'commit', '-q', '-m', 'first', when='2026-10-10T12:00:00')
    changed = 'STALE (checked 2026-10-01; 16 days)'
    note('x', 'd', checked='2026-10-01', sources=['src.txt'])
    assert search.stale(only_note(project), project, 180, TODAY) == changed
    note('x', 'd', checked='2026-10-01', sources=['docs/nothing.md', 'other.txt'])
    assert search.stale(only_note(project), project, 180, TODAY) == changed
    note('x', 'd', checked='2026-10-01', sources=['src.txt#anchor'])
    assert search.stale(only_note(project), project, 180, TODAY) == changed
    note('x', 'd', checked='2026-10-01', sources=['sub\\deep.txt'])
    assert search.stale(only_note(project), project, 180, TODAY) == changed
    for checked in ('2026-10-10', '2026-10-15'):  # checked on or after the change: fresh
        note('x', 'd', checked=checked, sources=['src.txt'])
        assert search.stale(only_note(project), project, 180, TODAY) is None
    note('x', 'd', checked='2026-10-01', sources=['docs/untracked.md'])
    assert search.stale(only_note(project), project, 180, TODAY) is None


def test_stale_local_source_is_not_stale_without_a_repository(note, project, monkeypatch):
    note('x', 'd', checked='2026-10-01', sources=['src.txt'])
    assert search.stale(only_note(project), project, 180, TODAY) is None  # the empty .git folder is no repository
    monkeypatch.setattr(shutil, 'which', lambda name: None)
    assert search.stale(only_note(project), project, 180, TODAY) is None  # and without git installed


# name: (checked, sources, stale?) for the history `commit_history` makes
CHECK_NOTES = {
    'file-changed': ('2026-10-11', ['src.txt'], True),
    'file-checked-the-day-it-changed': ('2026-10-12', ['src.txt'], False),
    'latest-of-several': ('2026-10-11', ['lib/a.py', 'src.txt'], True),
    'folder-changed': ('2026-10-11', ['lib'], True),
    'folder-with-slash-changed': ('2026-10-11', ['./lib/'], True),
    'folder-fresh': ('2026-10-14', ['lib/'], False),
    'glob-changed': ('2026-10-11', ['lib/*.py'], True),
    'glob-fresh': ('2026-10-14', ['lib/*.py'], False),
    'sibling-folder': ('2026-10-14', ['lib2'], True),
    'deleted': ('2026-10-11', ['gone.txt'], True),
    'renamed-away': ('2026-10-11', ['moved.txt'], True),
    'renamed-to': ('2026-10-11', ['renamed.txt'], True),
    'untracked': ('2026-10-01', ['docs/nothing.md'], False),
    'non-ascii-name': ('2026-10-01', ['café.txt'], True),
    'space-in-name': ('2026-10-01', ['my file.txt'], True),
    'anchor-and-backslash': ('2026-10-01', ['lib\\a.py#top'], True),
    'unusable-sources-hide-nothing': ('2026-10-01', ['../outside.txt', '..', 'C:/x.txt', '/abs.txt', 'src.txt'], True),
    'only-unusable-sources': ('2026-10-01', ['../outside.txt', 'C:/x.txt', '/abs.txt', '.', '#anchor'], False),
    'web-page-is-not-a-path': ('2026-10-16', ['https://example.com/a'], False),
}


def commit_history(project, write):
    """A real repository: 10-10 adds seven files; 10-12 changes src.txt and deletes gone.txt; 10-14 changes lib/b.py
    and renames moved.txt; 10-15 adds lib2/c.py, a folder whose name starts with lib's."""
    shutil.rmtree(project / '.git')
    git(project, 'init', '-q')
    start = ['src.txt', 'lib/a.py', 'lib/b.py', 'café.txt', 'my file.txt', 'gone.txt', 'moved.txt']
    for name in start:
        write(name, 'v1\n')
    git(project, 'add', *start)
    git(project, 'commit', '-q', '-m', 'first', when='2026-10-10T12:00:00')
    write('src.txt', 'v2\n')
    git(project, 'rm', '-q', 'gone.txt')
    git(project, 'add', 'src.txt')
    git(project, 'commit', '-q', '-m', 'second', when='2026-10-12T12:00:00')
    write('lib/b.py', 'v2\n')
    git(project, 'mv', 'moved.txt', 'renamed.txt')
    git(project, 'add', 'lib/b.py')
    git(project, 'commit', '-q', '-m', 'third', when='2026-10-14T12:00:00')
    git(project, 'add', str(write('lib2/c.py', 'v1\n')))
    git(project, 'commit', '-q', '-m', 'fourth', when='2026-10-15T12:00:00')


@pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')
def test_check_judges_every_note_with_one_git_call(note, write, project, monkeypatch):
    commit_history(project, write)
    for name, (checked, sources, _) in CHECK_NOTES.items():
        note(name, 'd', checked=checked, sources=sources)
    monkeypatch.chdir(project / 'lib')  # the paths are the project's, not the folder the command runs in
    log_calls = []
    real_run = subprocess.run

    def counting_run(command, *args, **kwargs):
        log_calls.append(command)
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, 'run', counting_run)
    errors, old, warnings = check_module.check(project, 180, TODAY)
    assert warnings == []
    assert len(log_calls) == 1 and 'log' in log_calls[0]
    assert {line.split(': ')[0] for line in old} == {f'docs/knowledge/{name}.md' for name, (_, _, stale) in
                                                     CHECK_NOTES.items() if stale}
    assert errors == ['docs/knowledge/INDEX.md: missing; run knowledge.py index']


def test_check_asks_git_once_for_all_local_sources_and_not_at_all_without_any(note, project, monkeypatch):
    sent = []

    def fake_run(command, **kwargs):
        sent.append(kwargs['input'].decode('utf-8').split('\n'))
        return subprocess.CompletedProcess(command, 0, stdout=b'', stderr=b'')

    monkeypatch.setattr(search.shutil, 'which', lambda name: 'git')
    monkeypatch.setattr(search.subprocess, 'run', fake_run)
    note('web', 'd', checked='2026-10-01', sources=['https://example.com/a'])
    note('no-sources', 'd', checked='2026-10-01')
    note('unchecked', 'd', sources=['src/x.py'])  # `stale` ignores a note without `checked`: nothing to ask
    check_module.check(project, 180, TODAY)
    assert sent == []
    for number in range(4):
        note(f'n{number}', 'd', checked='2026-10-01', sources=[f'src/{number}.py', 'shared.py', 'https://example.com'])
    check_module.check(project, 180, TODAY)
    assert len(sent) == 1
    assert sent[0][:2] == ['HEAD', '--']  # then each path once, in the order the notes name them
    assert sent[0][2:] == ['src/0.py', 'shared.py', 'src/1.py', 'src/2.py', 'src/3.py', '']


def test_stale_uses_the_changes_it_is_given_without_asking_git(note, project, monkeypatch):
    note('x', 'd', checked='2026-10-01', sources=['src.txt'])
    monkeypatch.setattr(search.shutil, 'which', lambda name: 'git')
    monkeypatch.setattr(search.subprocess, 'run', lambda *args, **kwargs: pytest.fail('git was asked'))
    loaded = only_note(project)
    changed = search.stale(loaded, project, 180, TODAY, {'src.txt': date(2026, 10, 12)})
    assert changed == 'STALE (checked 2026-10-01; 16 days)'
    assert search.stale(loaded, project, 180, TODAY, {'src.txt': date(2026, 10, 1)}) is None
    assert search.stale(loaded, project, 180, TODAY, {'other.txt': date(2026, 10, 12)}) is None
    assert search.stale(loaded, project, 180, TODAY, {}) is None


def test_local_sources_are_git_paths_inside_the_project():
    def sources(*values, **fields):
        frontmatter = {'checked': '2026-10-01', 'sources': list(values), **fields}
        return search.local_sources(notes.Note('x.md', 'x', frontmatter, [], '', [], 1))

    assert sources('src/a.py', './src//b.py', 'lib/', 'docs/../c.py', 'd.py#top', 'sub\\e.py', 'https://x',
                   'HTTP://y') == ['src/a.py', 'src/b.py', 'lib', 'c.py', 'd.py', 'sub/e.py']
    assert sources('.', '..', '../x', 'a/../../x', '/abs', '\\abs', 'C:/x', 'c:x', ':(top)x', ':/x', '#top', '',
                   'a\nb', 'a\rb', 'a\0b') == []  # git fails the whole `log` over any of these
    assert sources('src/a.py', checked='soon') == [] and sources('src/a.py', checked=None) == []


def test_source_changes_takes_the_newest_date_and_matches_names_in_any_case(project, monkeypatch):
    stdout = ('\x012026-10-12\0\nSrc/A.py\0\x01zzz\0\nsrc/b.py\0\x012026-13-45\0\nsrc/d.py\0'
              '\x012026-10-10\0\nSrc/A.py\0src/b.py\0').encode()  # a header that is no date hides its names
    monkeypatch.setattr(search.shutil, 'which', lambda name: 'git')
    monkeypatch.setattr(search.subprocess, 'run',
                        lambda *args, **kwargs: subprocess.CompletedProcess([], 0, stdout=stdout, stderr=b''))
    wanted = ['src/a.py', 'SRC', 'src/*.py', 'src/b.py', 'src/c.py', 'src/d.py', 'sr']
    assert search.source_changes(project, wanted) == {
        'src/a.py': date(2026, 10, 12), 'SRC': date(2026, 10, 12), 'src/*.py': date(2026, 10, 12),
        'src/b.py': date(2026, 10, 10)}  # 'sr' is no folder of src/; src/c.py never changed; src/d.py has no real date


def test_a_git_that_fails_to_run_or_answers_nonsense_marks_nothing_stale(note, project, monkeypatch):
    note('x', 'd', checked='2026-10-01', sources=['src.txt'])
    monkeypatch.setattr(search.shutil, 'which', lambda name: 'git')
    answers = [subprocess.CompletedProcess([], 128, stdout='\x012026-10-12\0\nsrc.txt\0'.encode(), stderr=b'fatal'),
               subprocess.CompletedProcess([], 0, stdout='\x01not-a-date\0\nsrc.txt\0'.encode(), stderr=b''),
               subprocess.CompletedProcess([], 0, stdout=b'\nsrc.txt\0', stderr=b'')]  # a name before any date
    for answer in answers:
        monkeypatch.setattr(search.subprocess, 'run', lambda *args, answer=answer, **kwargs: answer)
        assert search.stale(only_note(project), project, 180, TODAY) is None
    for failure in (OSError('no git'), subprocess.TimeoutExpired('git', 15)):
        def fail(*args, failure=failure, **kwargs):
            raise failure
        monkeypatch.setattr(search.subprocess, 'run', fail)
        assert search.stale(only_note(project), project, 180, TODAY) is None


def test_show_prints_stale_first_line(note, capsys):
    note('x', 'Old.', BODY, checked='2000-01-01', sources=['https://example.com/a'])
    code, out = run(capsys, 'show', 'docs/knowledge/x.md')
    lines = out.splitlines()
    assert code == 0
    assert re.fullmatch(r'STALE \(checked 2000-01-01; \d+ days\)', lines[0])
    assert lines[1] == '---'
    out = run(capsys, 'show', 'docs/knowledge/x.md', '--section', 'related')[1]
    assert re.fullmatch(r'STALE \(checked 2000-01-01; \d+ days\)\n## Related\n- \[x\]\(x\.md\)\n', out)


def test_show_prints_no_stale_line_for_a_fresh_note(note, capsys):
    note('x', 'Fresh.', BODY, checked=date.today().isoformat(), sources=['https://example.com/a'])
    assert not run(capsys, 'show', 'docs/knowledge/x.md')[1].startswith('STALE')


def test_index_deterministic_lf(note, project, capsys):
    note('b-second', 'Second.', checked='2026-10-17')
    note('a-first', 'First.')
    note('sub/c-third', 'Third, with: odd "chars".', checked='2026-10-01')
    assert run(capsys, 'index') == (0, 'wrote docs/knowledge/INDEX.md (3 notes)\n')
    first = (project / 'docs/knowledge/INDEX.md').read_bytes()
    assert run(capsys, 'index') == (0, 'docs/knowledge/INDEX.md unchanged (3 notes)\n')
    assert (project / 'docs/knowledge/INDEX.md').read_bytes() == first
    assert b'\r' not in first
    assert first.decode('utf-8') == (
        '# Knowledge index (generated by knowledge.py index; do not edit)\n\n'
        '- docs/knowledge/a-first.md -- First. -- -\n'
        '- docs/knowledge/b-second.md -- Second. -- 2026-10-17\n'
        '- docs/knowledge/sub/c-third.md -- Third, with: odd "chars". -- 2026-10-01\n')


def test_index_rewrites_when_a_note_changes_and_creates_the_folder(project, note, capsys):
    assert run(capsys, 'index') == (0, 'wrote docs/knowledge/INDEX.md (0 notes)\n')
    assert (project / 'docs/knowledge/INDEX.md').read_text(encoding='utf-8') == search.render_index([])
    note('x', 'First.')
    assert run(capsys, 'index')[1] == 'wrote docs/knowledge/INDEX.md (1 note)\n'
    note('x', 'Changed.')
    assert run(capsys, 'index')[1] == 'wrote docs/knowledge/INDEX.md (1 note)\n'
    assert 'Changed.' in (project / 'docs/knowledge/INDEX.md').read_text(encoding='utf-8')


def test_render_index_sorts_by_path_and_dashes_missing_fields(project, note):
    note('b', 'B.')
    note('a', 'A.', checked='2026-10-17')
    loaded = notes.load_notes(project)
    assert search.render_index(list(reversed(loaded))) == search.render_index(loaded)
    assert search.render_index([]) == '# Knowledge index (generated by knowledge.py index; do not edit)\n\n'


def decision_note(note, name, description, **fields):
    return note(f'decisions/{name}', description, '# T\n## Decision\nx\n## Why\ny\n', kind='decision',
                decided='2026-11-01', decided_by='owner', **fields)


def test_plain_find_and_index_show_superseded_by_on_a_decision(note, project, capsys):
    decision_note(note, '2026-11-01-old', 'Hosting on one vps.', status='superseded',
                  superseded_by='docs/knowledge/decisions/2026-11-20-new.md')
    decision_note(note, '2026-11-20-new', 'Hosting on two vps.',
                  supersedes='docs/knowledge/decisions/2026-11-01-old.md')
    old = ('docs/knowledge/decisions/2026-11-01-old.md -- Hosting on one vps. -- decided 2026-11-01 '
           '-- superseded by 2026-11-20-new.md')
    new = 'docs/knowledge/decisions/2026-11-20-new.md -- Hosting on two vps. -- decided 2026-11-01'
    run(capsys, 'index')
    index = (project / 'docs/knowledge/INDEX.md').read_text(encoding='utf-8')
    assert f'- {old}\n- {new}\n' in index
    code, out = run(capsys, 'find', 'one', 'vps')
    assert code == 0 and out.splitlines()[0] == old


def test_a_decision_line_shows_deferred_and_amended_pointers(note, project):
    decision_note(note, 'a', 'Defer the app.', status='deferred', reopen_when='the app has 100 users',
                  amended_by=['docs/knowledge/decisions/b.md', 'docs\\knowledge\\decisions\\c.md'])
    decision_note(note, 'd', 'Old way.', status='superseded', superseded_by='docs/knowledge/decisions/e.md',
                  amended_by=['docs/knowledge/decisions/f.md'])
    note('plain', 'Plain note.', checked='2026-10-17', kind='lesson')
    lines = [search.note_line(loaded) for loaded in notes.load_notes(project)]
    assert lines == [
        'docs/knowledge/decisions/a.md -- Defer the app. -- decided 2026-11-01 -- deferred: reopen when the app has '
        '100 users -- amended by b.md, c.md',
        'docs/knowledge/decisions/d.md -- Old way. -- decided 2026-11-01 -- amended by f.md -- superseded by e.md',
        'docs/knowledge/plain.md -- Plain note. -- 2026-10-17']


def test_a_decision_line_names_the_newest_two_amendments_and_counts_the_rest(note, project):
    # j194 final review M1: every amendment's name made the line unbounded; the longest fields stay under 700 bytes
    slug = '2026-11-01-' + 'x' * 60
    amended = [f'docs/knowledge/decisions/2026-11-{day:02}-{"y" * 60}.md' for day in range(2, 14)]
    decision_note(note, slug, 'd' * 160, status='deferred', reopen_when='r' * 160, amended_by=amended)
    line = search.note_line(notes.load_notes(project)[0])
    names = [path.rsplit('/', 1)[1] for path in amended]
    assert line.endswith(f' -- amended by {names[-2]}, {names[-1]} +10 more')
    assert len(line.encode('utf-8')) < 700
    assert names[0] not in line


def test_index_reads_a_crlf_index_as_unchanged(project, note, capsys):
    note('x', 'First.')
    run(capsys, 'index')
    index = project / 'docs/knowledge/INDEX.md'
    index.write_bytes(index.read_bytes().replace(b'\n', b'\r\n'))
    assert run(capsys, 'index')[1] == 'docs/knowledge/INDEX.md unchanged (1 note)\n'


def test_cli_runs_as_a_script_and_writes_utf8(note, project):
    note('cafe', 'Café au lait.', '# Café\n')
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    ran = subprocess.run([sys.executable, str(SCRIPT), 'find', 'café'], cwd=project, capture_output=True, env=env)
    assert ran.returncode == 0
    assert ran.stdout.decode('utf-8') == 'docs/knowledge/cafe.md -- Café au lait. -- -\n'
    ran = subprocess.run([sys.executable, str(SCRIPT), 'find', 'zzz'], cwd=project / 'docs', capture_output=True,
                         env=env)
    assert (ran.returncode, ran.stdout) == (1, b'nothing found: zzz\n')  # the project root is found from a subfolder


def test_parser_names_every_subcommand():
    parser = knowledge.build_parser()
    action = next(item for item in parser._actions if item.__class__.__name__ == '_SubParsersAction')
    assert sorted(action.choices) == ['budget', 'check', 'decide', 'find', 'fits', 'index', 'setup', 'show']

"""Tests for `check` (j227 T3): one test per error class, plus what must pass."""
from datetime import date, timedelta

import knowledge
import knowledge_check as check_module
import knowledge_notes as notes
import knowledge_search as search

TODAY = date(2026, 10, 17)
GOOD = '---\ndescription: "A note."\nchecked: 2026-10-17\n---\n# Title\nbody\n'


def reindex(project):
    path = project / 'docs' / 'knowledge' / 'INDEX.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(search.render_index(notes.load_notes(project)).encode('utf-8'))


def errors(project, days=180):
    """check's errors with INDEX.md freshly generated, so a test sees only the problem it makes."""
    reindex(project)
    return check_module.check(project, days, TODAY)[0]


def cli(capsys, *argv):
    code = knowledge.main(['check', *argv])
    return code, capsys.readouterr().out.splitlines()


def test_check_clean_tree_passes(write, note, project, capsys):
    note('a', 'First.', '# A\n[b](b.md) [web](https://example.com/x) [part](b.md#chosen-here) [here](#a)\n')
    note('b', 'Second.', '# B\n## Chosen here\nx\n')
    write('docs/knowledge/glossary.md', '# Glossary\n\n- **term** -- meaning; defined in docs/knowledge/a.md\n')
    write('.claude/rules/areas/net.md', '---\npaths: "src/net/**"\n---\n# Net\n')
    write('.claude/rules/sessions.md', '# Sessions\n')
    reindex(project)
    assert cli(capsys) == (0, [])


def test_check_frontmatter_problems(write, project):
    write('docs/knowledge/odd.md', '---\ndescription: ok\ntags:\n  - a\n---\n# Odd\n')
    write('docs/knowledge/bare.md', '# Bare\nno frontmatter\n')
    write('docs/knowledge/open.md', '---\ndescription: ok\n# Open\n')
    write('docs/knowledge/colon.md', '---\ndescription: a: b\n---\n# Colon\n')
    assert errors(project) == [
        'docs/knowledge/bare.md: no frontmatter',
        "docs/knowledge/colon.md: description: plain value holds ':'; quote it",
        'docs/knowledge/odd.md: tags: block or multi-line value',
        'docs/knowledge/open.md: frontmatter not closed (no second ---)']


def test_check_no_description(write, project):
    write('docs/knowledge/missing.md', '---\ntags: [a]\n---\n# Missing\n')
    write('docs/knowledge/empty.md', '---\ndescription:\n---\n# Empty\n')
    write('docs/knowledge/listed.md', '---\ndescription: [a, b]\n---\n# Listed\n')
    assert errors(project) == [
        'docs/knowledge/empty.md: no description',
        'docs/knowledge/listed.md: description: must be text, not a list or map',
        'docs/knowledge/missing.md: no description']


def test_check_bad_checked(write, project):
    for name, value in (('a', 'yesterday'), ('b', '2026-13-45'), ('c', '"2026-10-1"'), ('d', '[2026-10-17]')):
        write(f'docs/knowledge/{name}.md', f'---\ndescription: d\nchecked: {value}\n---\n')
    write('docs/knowledge/ok.md', GOOD)
    assert errors(project) == [
        'docs/knowledge/a.md: checked: not YYYY-MM-DD (yesterday)',
        'docs/knowledge/b.md: checked: not YYYY-MM-DD (2026-13-45)',
        'docs/knowledge/c.md: checked: not YYYY-MM-DD (2026-10-1)',
        'docs/knowledge/d.md: checked: not YYYY-MM-DD (a list or map)']


def test_check_status_and_source_values(write, project):
    write('docs/knowledge/bad.md', '---\ndescription: d\nstatus: draft\nsource: ai\n---\n')
    write('docs/knowledge/good.md', '---\ndescription: d\nstatus: current\nsource: generated\n---\n')
    write('docs/knowledge/hand.md', '---\ndescription: d\nsource: hand\n---\n')
    assert errors(project) == [
        'docs/knowledge/bad.md: status: "draft" is not current or superseded',
        'docs/knowledge/bad.md: source: "ai" is not hand or generated']


def test_check_superseded_needs_a_target_that_exists(write, project):
    def superseded(name, target=None):
        extra = '' if target is None else f'superseded_by: {target}\n'
        write(f'docs/knowledge/{name}.md', f'---\ndescription: d\nstatus: superseded\n{extra}---\n')

    write('docs/knowledge/new.md', GOOD)
    superseded('none')
    superseded('gone', 'docs/knowledge/zzz.md')
    superseded('root', 'docs/knowledge/new.md')
    superseded('sibling', 'new.md')
    superseded('wrongcase', 'NEW.md')
    assert errors(project) == [
        'docs/knowledge/gone.md: superseded_by: docs/knowledge/zzz.md does not exist',
        'docs/knowledge/none.md: superseded_by: missing (status is superseded)',
        'docs/knowledge/wrongcase.md: superseded_by: NEW.md does not exist']


def test_check_broken_link(write, project):
    write('README.md', '# Readme\n')
    write('docs/evidence/proof.md', '# Proof\n')
    write('docs/knowledge/x.md', GOOD + '[gone](gone.md) [up](../../README.md) [dir](../evidence/) '
                                 '[deep](../evidence/proof.md) [bad dir](../nope/proof.md) [file as dir](x.md/y)\n')
    assert errors(project) == [
        'docs/knowledge/x.md: broken link: gone.md',
        'docs/knowledge/x.md: broken link: ../nope/proof.md',
        'docs/knowledge/x.md: broken link: x.md/y']


def test_check_case_wrong_link(write, project):
    write('docs/knowledge/other.md', GOOD)
    write('docs/knowledge/x.md', GOOD + '[wrong](Other.md) [right](other.md)\n')
    assert errors(project) == ['docs/knowledge/x.md: broken link: Other.md (case differs: other.md)']


def test_check_links_skip_urls_and_fragments(write, project):
    write('docs/knowledge/other.md', GOOD)
    write('docs/knowledge/x.md', GOOD + '[x](https://a.b) [y](other.md#chosen-here) [z](#same-file) '
                                 '[m](mailto:a@b.c) [p](//a.b/c) [h](http://a.b/missing.md#frag)\n')
    assert errors(project) == []


def test_check_links_take_titles_angle_brackets_and_percent_escapes(write, project):
    write('docs/knowledge/my note.md', GOOD)
    write('docs/knowledge/x.md',
          GOOD + '[a](my%20note.md "A title") [b](<my%20note.md>) [c](my%20note.md)\n[d](nope.md "T")\n')
    assert errors(project) == ['docs/knowledge/x.md: broken link: nope.md']


def test_check_links_inside_code_are_not_links(write, project):
    write('docs/knowledge/x.md',
          GOOD + 'Use `[x](missing.md)` here.\n```\n[y](missing.md)\n```\n~~~md\n[z](missing.md)\n~~~\n')
    assert errors(project) == []


def test_check_note_over_150_lines(write, project):
    def filler(count):
        return ''.join(f'line {number}\n' for number in range(count))

    write('docs/knowledge/exact.md', GOOD + filler(144))  # GOOD is 6 lines
    write('docs/knowledge/over.md', GOOD + filler(145))
    assert errors(project) == ['docs/knowledge/over.md: 151 lines (max 150); split it']


def test_check_index_missing_and_stale(write, note, project):
    note('x', 'First.')
    assert check_module.check(project, 180, TODAY)[0] == ['docs/knowledge/INDEX.md: missing; run knowledge.py index']
    reindex(project)
    assert check_module.check(project, 180, TODAY)[0] == []
    note('x', 'Changed.')
    assert check_module.check(project, 180, TODAY)[0] == ['docs/knowledge/INDEX.md: stale; run knowledge.py index']
    note('y', 'Another.')
    reindex(project)
    (project / 'docs/knowledge/y.md').unlink()
    assert check_module.check(project, 180, TODAY)[0] == ['docs/knowledge/INDEX.md: stale; run knowledge.py index']


def test_check_index_with_crlf_line_endings_is_current(note, project):
    note('x', 'First.')
    reindex(project)
    index = project / 'docs/knowledge/INDEX.md'
    index.write_bytes(index.read_bytes().replace(b'\n', b'\r\n'))
    assert check_module.check(project, 180, TODAY)[0] == []


def test_check_glossary_bad_line(write, project):
    write('docs/knowledge/glossary.md', '# Glossary\n\n- **a** -- fine\nwrapped text\n- **b** -- also fine\n')
    assert errors(project) == [
        'docs/knowledge/glossary.md: line 4: not one glossary entry (- **term** -- meaning)']


def test_check_rule_paths_that_do_not_parse_would_load_everywhere(write, project):
    write('.claude/rules/areas/tabs.md', '---\npaths:\n\t- "a/**"\n---\n# Tabs\n')
    write('.claude/rules/doctrine/star.md', '---\npaths:\n  - **/*.ts\n---\n# Star\n')
    write('.claude/rules/loose.md', '---\npaths: **/*.py\n---\n# Loose\n')
    assert errors(project) == [
        '.claude/rules/areas/tabs.md: paths: does not parse; would load in every session',
        '.claude/rules/doctrine/star.md: paths: does not parse; would load in every session',
        '.claude/rules/loose.md: paths: does not parse; would load in every session']


def test_check_area_file_without_paths(write, project):
    write('.claude/rules/areas/bare.md', '# Bare\nno frontmatter\n')
    write('.claude/rules/areas/sub/deep.md', '---\ndescription: x\n---\n# Deep\n')
    write('.claude/rules/areas/fine.md', '---\npaths: "src/**"\n---\n# Fine\n')
    assert errors(project) == [
        '.claude/rules/areas/bare.md: no paths: loads in every session',
        '.claude/rules/areas/sub/deep.md: no paths: loads in every session']


def test_check_doctrine_and_sessions_md_accepted(write, project):
    write('CLAUDE.md', '# Project\n- [doctrine](.claude/rules/doctrine/perf.md)\n')
    write('.claude/rules/sessions.md', '# Sessions\n[nowhere](missing.md)\n')
    write('.claude/rules/knowledge.md', '<!-- marker -->\n# Knowledge\n')
    write('.claude/rules/doctrine/perf.md',
          '---\npaths:\n  - "Scripts/perf*.ps1"\n---\n# Perf\n[evidence](../../../docs/evidence/missing.md)\n')
    write('docs/knowledge/x.md', GOOD)
    assert errors(project) == []


def test_check_glossary_and_index_length_exempt(write, note, project):
    entries = ''.join(f'- **term {number}** -- meaning {number}\n' for number in range(200))
    write('docs/knowledge/glossary.md', '# Glossary\n\n' + entries)
    for number in range(160):
        note(f'n{number:03d}', 'A note.', '# N\n')
    assert (project / 'docs/knowledge/glossary.md').read_text(encoding='utf-8').count('\n') == 202
    assert errors(project) == []
    assert (project / 'docs/knowledge/INDEX.md').read_text(encoding='utf-8').count('\n') == 162


def test_check_stale_listed_not_failed(note, project, capsys):
    note('x', 'Old.', '# X\n', checked='2000-01-01', sources=['https://example.com/a'])
    reindex(project)
    code, lines = cli(capsys)
    assert code == 0
    assert len(lines) == 1 and lines[0].startswith('stale: docs/knowledge/x.md: STALE (checked 2000-01-01; ')


def test_check_days_decides_what_is_stale(note, project):
    checked = (date.today() - timedelta(days=100)).isoformat()
    note('x', 'Old.', '# X\n', checked=checked, sources=['https://example.com/a'])
    reindex(project)
    assert check_module.check(project, 180)[1] == []
    assert check_module.check(project, 50)[1] == [f'docs/knowledge/x.md: STALE (checked {checked}; 100 days)']


def test_check_prints_errors_first_then_stale_and_exits_1(write, note, project, capsys):
    note('old', 'Old.', '# Old\n', checked='2000-01-01', sources=['https://example.com/a'])
    write('docs/knowledge/bare.md', '# Bare\n')
    reindex(project)
    code, lines = cli(capsys)
    assert code == 1
    assert lines[0] == 'docs/knowledge/bare.md: no frontmatter'
    assert lines[1].startswith('stale: docs/knowledge/old.md: STALE (checked 2000-01-01; ')
    assert len(lines) == 2


def test_check_days_flag_on_the_command_line(note, project, capsys):
    checked = (date.today() - timedelta(days=100)).isoformat()
    note('x', 'Old.', '# X\n', checked=checked, sources=['https://example.com/a'])
    reindex(project)
    assert cli(capsys) == (0, [])
    code, lines = cli(capsys, '--days', '50')
    assert code == 0 and lines == [f'stale: docs/knowledge/x.md: STALE (checked {checked}; 100 days)']


def test_check_with_no_library_asks_for_the_index(project, capsys):
    assert cli(capsys) == (1, ['docs/knowledge/INDEX.md: missing; run knowledge.py index'])

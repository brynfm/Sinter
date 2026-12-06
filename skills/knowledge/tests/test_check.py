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


# --- decision notes (j194) ------------------------------------------------------------------------------------------

def decision(note, name, title='Logo uses the blue fox', **fields):
    """docs/knowledge/decisions/<name>.md, a valid decision note unless `fields` change it (None drops a key)."""
    values = {'kind': 'decision', 'decided': '2026-11-20', 'decided_by': 'owner', 'status': 'current',
              'source': 'hand', 'checked': '2026-11-20', 'tags': ['logo']}
    values.update(fields)
    return note(f'decisions/{name}', 'A decision.', f'# {title}\n## Decision\nx\n## Why\ny\n',
                **{key: value for key, value in values.items() if value is not None})


def test_a_valid_decision_note_passes(note, project, capsys):
    decision(note, 'a')
    decision(note, 'b', status='deferred', reopen_when='the app has 100 users', decided_by='coordinator')
    reindex(project)
    assert cli(capsys) == (0, [])


def test_a_deferred_decision_without_reopen_when_is_an_error(note, project):
    decision(note, 'a', status='deferred')
    decision(note, 'b', status='deferred', reopen_when='  ')
    decision(note, 'c', status='deferred', reopen_when='the app has users')
    assert errors(project) == ['docs/knowledge/decisions/a.md: reopen_when: missing (status is deferred)',
                               'docs/knowledge/decisions/b.md: reopen_when: missing (status is deferred)']


def test_decided_must_be_a_date_and_decided_by_owner_or_coordinator(note, project):
    decision(note, 'a', decided='last week')
    decision(note, 'b', decided='2026-13-45')
    decision(note, 'c', decided=None, decided_by=None)
    decision(note, 'd', decided_by='boss')
    decision(note, 'e', decided_by='coordinator')
    assert errors(project) == [
        'docs/knowledge/decisions/a.md: decided: not YYYY-MM-DD (last week)',
        'docs/knowledge/decisions/b.md: decided: not YYYY-MM-DD (2026-13-45)',
        'docs/knowledge/decisions/c.md: decided: missing (kind is decision)',
        'docs/knowledge/decisions/c.md: decided_by: missing (kind is decision)',
        'docs/knowledge/decisions/d.md: decided_by: "boss" is not owner or coordinator']


def test_deferred_is_a_status_only_for_decision_notes(write, note, project):
    write('docs/knowledge/plain.md', '---\ndescription: d\nstatus: deferred\n---\n# Plain\n')
    decision(note, 'a', status='deferred', reopen_when='later')
    decision(note, 'b', status='draft')
    assert errors(project) == [
        'docs/knowledge/decisions/b.md: status: "draft" is not current or deferred or superseded',
        'docs/knowledge/plain.md: status: "deferred" is not current or superseded (deferred: kind: decision only)']


def test_kind_other_than_decision_is_an_error(write, project):
    write('docs/knowledge/lesson.md', '---\ndescription: d\nkind: lesson\n---\n# Lesson\n')
    write('docs/knowledge/listed.md', '---\ndescription: d\nkind: [decision]\n---\n# Listed\n')
    assert errors(project) == ['docs/knowledge/lesson.md: kind: "lesson" is not decision',
                               'docs/knowledge/listed.md: kind: must be text, not a list or map']  # review T1-m2


def test_a_list_valued_back_pointer_or_a_map_valued_where_is_an_error(write, note, project):
    # j194 review T1-m3: once flattened or ignored silently
    decision(note, 'old', amended_by=['docs/knowledge/decisions/b.md'])
    decision(note, 'a', supersedes=['docs/knowledge/decisions/old.md'])
    decision(note, 'b', amends=['docs/knowledge/decisions/old.md'])
    write('docs/knowledge/decisions/c.md', '---\ndescription: "D."\nkind: decision\ndecided: 2026-11-20\n'
          'decided_by: owner\nstatus: current\nwhere: {art: x.png}\n---\n# T\n## Decision\nx\n## Why\ny\n')
    assert errors(project) == [
        'docs/knowledge/decisions/a.md: supersedes: must be one path, not a list or map',
        'docs/knowledge/decisions/b.md: amends: must be one path, not a list or map',
        'docs/knowledge/decisions/c.md: where: must be a path or a list of paths, not a map']


def test_a_supersedes_target_without_the_back_pointer_is_an_error(note, project):
    decision(note, 'old')
    decision(note, 'new', supersedes='docs/knowledge/decisions/old.md')
    decision(note, 'gone', supersedes='docs/knowledge/decisions/zzz.md')
    assert errors(project) == [
        'docs/knowledge/decisions/gone.md: supersedes: docs/knowledge/decisions/zzz.md does not exist',
        'docs/knowledge/decisions/new.md: supersedes: docs/knowledge/decisions/old.md does not point back '
        '(superseded_by is not docs/knowledge/decisions/new.md)']
    decision(note, 'gone', supersedes=None)
    decision(note, 'old', status='superseded', superseded_by='docs/knowledge/decisions/new.md')
    assert errors(project) == []
    decision(note, 'new', supersedes='old.md')  # from the note's folder; `\` accepted below
    decision(note, 'old', status='superseded', superseded_by='docs\\knowledge\\decisions\\new.md')
    assert errors(project) == []


def test_an_amends_target_without_the_back_pointer_is_an_error(note, project):
    """Two sessions amend one note; the second write drops the first's `amended_by` entry: check names it."""
    decision(note, 'old', amended_by=['docs/knowledge/decisions/first.md'])
    decision(note, 'first', amends='docs/knowledge/decisions/old.md')
    decision(note, 'second', amends='docs/knowledge/decisions/old.md')
    assert errors(project) == [
        'docs/knowledge/decisions/second.md: amends: docs/knowledge/decisions/old.md does not point back '
        '(amended_by lacks docs/knowledge/decisions/second.md)']
    decision(note, 'old', amended_by=['docs/knowledge/decisions/first.md', 'second.md'])
    assert errors(project) == []


def test_note_errors_counts_a_pending_note_as_written(note, project):
    """Two notes not yet on disk (decide's case) validate against each other through `pending`."""
    head = ('---\ndescription: "D."\nkind: decision\ndecided: 2026-11-20\ndecided_by: owner\nstatus: {status}\n'
            '{extra}---\n# T\n## Decision\nx\n## Why\ny\n')
    old_path, new_path = 'docs/knowledge/decisions/old.md', 'docs/knowledge/decisions/new.md'
    old = notes.note_from_text(old_path, head.format(status='superseded', extra=f'superseded_by: {new_path}\n'))
    new = notes.note_from_text(new_path, head.format(status='current', extra=f'supersedes: {old_path}\n'))
    assert notes.is_decision(old) and notes.is_decision(new)
    pending = {old_path: old, new_path: new}
    assert check_module.note_errors(project, new, pending) == []
    assert check_module.note_errors(project, old, pending) == []
    assert check_module.note_errors(project, new)[0].endswith(f'supersedes: {old_path} does not exist')
    assert check_module._note_errors is check_module.note_errors


def test_note_from_text_builds_the_note_read_note_does(write, project):
    text = '\ufeff---\r\ndescription: "D."\r\nkind: decision\r\n---\r\n# Title here\r\nbody\r\n'
    write('docs/knowledge/x.md', text)
    assert notes.note_from_text('docs/knowledge/x.md', text) == notes.read_note(project, 'docs/knowledge/x.md')
    assert not notes.is_decision(notes.note_from_text('docs/knowledge/y.md', '---\ndescription: d\n---\n'))


def test_where_absolute_drive_or_dotdot_is_an_error(write, note, project):
    write('art/ok.png', 'x')
    decision(note, 'a', where=['/etc/x.png', 'C:\\work\\x.png', '../outside.md', 'art/../../up.md', '~/x.png',
                               'art/ok.png', 'art\\ok.png'])
    problem = 'is not project-relative (absolute, drive, ~ or ..)'
    assert errors(project) == [f'docs/knowledge/decisions/a.md: where: {where} {problem}' for where in
                               ('/etc/x.png', 'C:\\work\\x.png', '../outside.md', 'art/../../up.md', '~/x.png')]


def test_a_missing_where_path_is_a_warn_line_not_an_error(write, note, project, capsys):
    write('art/ok.png', 'x')
    decision(note, 'a', where=['art/ok.png', 'art/gone.png'])
    reindex(project)
    line = 'docs/knowledge/decisions/a.md: where: art/gone.png does not exist'
    assert check_module.check(project, 180, TODAY)[2] == [line]
    assert cli(capsys) == (0, [f'warn: {line}'])


def test_check_warns_on_a_v1_standard_part(write, project, capsys):
    marker = '<!-- knowledge standard part v{}: refreshed by knowledge.py setup --refresh; edit the project part below -->'
    rule = '.claude/rules/knowledge.md'
    line = 'standard part v1 < v4: run knowledge.py setup --refresh'
    write(rule, marker.format(1) + '\nrules\n<!-- knowledge project part -->\n## This project\n')
    reindex(project)
    assert check_module.check(project, 180, TODAY)[2] == [line]
    assert cli(capsys) == (0, [f'warn: {line}'])  # a warning never fails the check
    write(rule, marker.format(2) + '\nrules\n<!-- knowledge project part -->\n## This project\n')
    assert check_module.check(project, 180, TODAY)[2] == ['standard part v2 < v4: run knowledge.py setup --refresh']
    write(rule, marker.format(3) + '\nrules\n<!-- knowledge project part -->\n## This project\n')
    assert check_module.check(project, 180, TODAY)[2] == ['standard part v3 < v4: run knowledge.py setup --refresh']
    write(rule, marker.format(4) + '\nrules\n<!-- knowledge project part -->\n## This project\n')
    assert check_module.check(project, 180, TODAY)[2] == []
    write(rule, '# no marker: a project that never ran setup\n')
    assert check_module.check(project, 180, TODAY)[2] == []


def test_check_reads_the_marker_setup_refreshes(write, project):  # review T3-m2: one regex, never two to drift
    import knowledge_setup
    assert check_module.STANDARD_LINE is knowledge_setup.STANDARD_LINE
    assert not hasattr(check_module, 'STANDARD_MARK')
    found = knowledge_setup.STANDARD_LINE.search(knowledge_setup.standard_part().encode('utf-8'))
    assert found is not None and int(found.group(1)) == knowledge_setup.STANDARD_VERSION

"""Tests for knowledge_notes (j227 T1): the frontmatter subset, notes, glossary and rule files."""
import pytest

import knowledge_notes as notes


def frontmatter(*lines: str) -> str:
    return '---\n' + '\n'.join(lines) + '\n---\nbody\n'


def test_subset_forms_parse():
    text = frontmatter('description: "a: b"', 'tags: [vault, ha]', 'versions: {vault: "1.18"}', 'checked: 2026-10-17')
    fields, problems, body = notes.parse_frontmatter(text)
    assert fields == {'description': 'a: b', 'tags': ['vault', 'ha'], 'versions': {'vault': '1.18'},
                      'checked': '2026-10-17'}
    assert problems == []
    assert body == 'body\n'


def test_quotes_escapes_and_plain_text_with_spaces():
    fields, problems, _ = notes.parse_frontmatter(frontmatter(
        r'one: "say \"hi\" and a \\ done"', "two: 'it''s: fine'", 'three: Vault HA - 3 or 5 voters',
        'four: ["a, b", \'c\', d]', 'five: {"k: 1": "x, y", other: z}', 'six: ""', r'seven: "C:\Dev"'))
    assert problems == []
    assert fields == {'one': 'say "hi" and a \\ done', 'two': "it's: fine", 'three': 'Vault HA - 3 or 5 voters',
                      'four': ['a, b', 'c', 'd'], 'five': {'k: 1': 'x, y', 'other': 'z'}, 'six': '',
                      'seven': 'C:\\Dev'}


def test_empty_list_map_and_value():
    fields, problems, _ = notes.parse_frontmatter(frontmatter('tags: []', 'versions: {}', 'checked:'))
    assert (fields, problems) == ({'tags': [], 'versions': {}, 'checked': ''}, [])


def test_block_list_is_a_problem():
    fields, problems, _ = notes.parse_frontmatter(frontmatter('description: ok', 'tags:', '  - a', '  - b'))
    assert problems == ['tags: block or multi-line value']
    assert 'tags' not in fields and fields == {'description': 'ok'}


def test_unquoted_colon_is_a_problem():
    fields, problems, _ = notes.parse_frontmatter(frontmatter('description: a: b'))
    assert len(problems) == 1 and problems[0].startswith('description: ') and "':'" in problems[0]
    assert fields == {}


def test_unknown_key_kept_no_problem():
    fields, problems, _ = notes.parse_frontmatter(frontmatter('description: x', 'owner: x'))
    assert fields == {'description': 'x', 'owner': 'x'} and problems == []


@pytest.mark.parametrize('lines, key, problem', [
    (['tags:', '- a'], 'tags', 'block or multi-line value'),
    (['description: >', '  folded', '  text'], 'description', 'block or multi-line value'),
    (['description: |'], 'description', 'block or multi-line value'),
    (['description: - a'], 'description', 'block or multi-line value'),
    (['description: "one', '  two"'], 'description', 'block or multi-line value'),
    (['tags: [a,', '  b]'], 'tags', 'block or multi-line value'),
    (['tags: [a, b'], 'tags', "flow list does not end with ']'"),
    (['tags: [a, , b]'], 'tags', 'empty list item'),
    (['tags: [[a], b]'], 'tags', "plain value holds '['; quote it"),
    (['tags: ["a]'], 'tags', 'unterminated quoted string'),
    (['versions: {vault: 1, ops}'], 'versions', "map item has no ': '"),
    (['versions: {vault:1}'], 'versions', "map item has no ': '"),
    (['versions: {vault: 1'], 'versions', "flow map does not end with '}'"),
    (['description: "open'], 'description', 'unterminated quoted string'),
    (['description: "a" b'], 'description', 'text after the closing quote'),
    (['description: *anchor'], 'description', "value starts with '*'; quote it"),
    (['description: a, b'], 'description', "plain value holds ','; quote it"),
    (['description: a # b'], 'description', "plain value holds '#'; quote it"),
    (['description: a {b}'], 'description', "plain value holds '{'; quote it"),
    (['checked: 2026-10-17 12:00'], 'checked', "plain value holds ':'; quote it"),
])
def test_each_form_outside_the_subset_is_one_problem_and_the_key_is_left_out(lines, key, problem):
    fields, problems, _ = notes.parse_frontmatter(frontmatter('other: fine', *lines))
    assert problems == [f'{key}: {problem}']
    assert fields == {'other': 'fine'}


def test_a_line_that_is_not_a_key_value_and_a_duplicate_key():
    fields, problems, _ = notes.parse_frontmatter(frontmatter('description: x', 'just text', 'tags: [a]', 'tags: [b]'))
    assert problems == ['line 3: not "key: value"', 'tags: duplicate key']
    assert fields == {'description': 'x', 'tags': ['a']}


def test_an_indented_line_with_no_key_above_it_is_a_problem():
    fields, problems, _ = notes.parse_frontmatter(frontmatter('  stray: indent', 'description: x'))
    assert problems == ['line 2: unexpected indentation'] and fields == {'description': 'x'}


def test_comments_and_blank_lines_in_the_block_are_ignored():
    fields, problems, _ = notes.parse_frontmatter(frontmatter('# note to self', '', 'description: x'))
    assert (fields, problems) == ({'description': 'x'}, [])


def test_no_frontmatter_and_unclosed_frontmatter():
    text = '# Title\nbody\n'
    assert notes.parse_frontmatter(text) == ({}, ['no frontmatter'], text)
    open_text = '---\ndescription: x\n# Title\n'
    assert notes.parse_frontmatter(open_text) == ({}, ['frontmatter not closed (no second ---)'], open_text)


def test_crlf_and_a_byte_order_mark_parse_like_lf():
    text = '\ufeff---\r\ndescription: x\r\ntags: [a, b]\r\n---\r\n# T\r\nbody\r\n'
    fields, problems, body = notes.parse_frontmatter(text)
    assert (fields, problems, body) == ({'description': 'x', 'tags': ['a', 'b']}, [], '# T\nbody\n')


def test_title_from_h1_else_filename(project, write):
    write('docs/knowledge/vault-ha.md', '---\ndescription: d\n---\nno heading here\n')
    write('docs/knowledge/etcd_quorum.md', '---\ndescription: d\n---\n```\n# not a heading\n```\n## Sub\n')
    write('docs/knowledge/other.md', '---\ndescription: d\n---\n# Vault HA\ntext\n')
    titles = {note.path: note.title for note in notes.load_notes(project)}
    assert titles == {'docs/knowledge/etcd_quorum.md': 'etcd quorum', 'docs/knowledge/other.md': 'Vault HA',
                      'docs/knowledge/vault-ha.md': 'vault ha'}


def test_a_note_holds_its_fields_body_headings_and_line_count(project, write):
    write('docs/knowledge/x.md', '---\ndescription: d\ntags: [a]\n---\n# X\ntext\n## Chosen here\nmore\n')
    [note] = notes.load_notes(project)
    assert note.path == 'docs/knowledge/x.md'
    assert note.fields == {'description': 'd', 'tags': ['a']} and note.problems == []
    assert note.body == '# X\ntext\n## Chosen here\nmore\n'
    assert note.headings == ['X', 'Chosen here']
    assert note.lines == 8


def test_a_note_without_a_final_newline_counts_its_last_line(project, write):
    write('docs/knowledge/x.md', 'one\ntwo')
    assert notes.load_notes(project)[0].lines == 2


def test_load_notes_skips_glossary_and_index(project, write):
    for name in ('glossary', 'INDEX', 'b', 'sub/c', 'sub/glossary', 'a'):
        write(f'docs/knowledge/{name}.md', f'---\ndescription: {name}\n---\n')
    write('docs/knowledge/readme.txt', 'not a note')
    write('docs/elsewhere.md', 'not in the library')
    assert [note.path for note in notes.load_notes(project)] == [
        'docs/knowledge/a.md', 'docs/knowledge/b.md', 'docs/knowledge/sub/c.md', 'docs/knowledge/sub/glossary.md']


def test_no_library_means_no_notes_glossary_or_rules(project):
    assert notes.load_notes(project) == []
    assert notes.load_glossary(project) == ([], [])
    assert notes.load_rules(project) == []


def test_a_note_that_is_not_utf8_is_a_problem_not_a_crash(project):
    path = project / 'docs' / 'knowledge' / 'x.md'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'---\ndescription: caf\xe9\n---\n')
    [note] = notes.load_notes(project)
    assert 'not valid UTF-8' in note.problems


def test_glossary_entries_and_bad_line(write, project):
    write('docs/knowledge/glossary.md',
          '# Glossary\n\n- **held ground** -- a point a faction owns; defined in docs/a.md\n'
          '- **quorum** -- majority of voters needed to\n  commit a write; defined in docs/b.md\n')
    entries, problems = notes.load_glossary(project)
    assert [(entry.term, entry.meaning, entry.line) for entry in entries] == [
        ('held ground', 'a point a faction owns; defined in docs/a.md', 3),
        ('quorum', 'majority of voters needed to', 4)]
    assert len(problems) == 1 and problems[0].startswith('line 5: ')


def test_glossary_allows_blank_lines_and_headings_only(write, project):
    write('docs/knowledge/glossary.md', '# Glossary\n\n## A\n\n- **a** -- first\n\n- plain bullet\n-- **b** -- no\n')
    entries, problems = notes.load_glossary(project)
    assert [entry.term for entry in entries] == ['a']
    assert [problem.split(':')[0] for problem in problems] == ['line 7', 'line 8']


def test_rule_paths_block_list_and_string(write, project):
    write('.claude/rules/areas/block.md', '---\npaths:\n  - "src/**"\n  - docs/*.md\n---\n# Block\ntext\n')
    write('.claude/rules/areas/string.md', '---\npaths: "a/**, b/*.py"\n---\n# String\n')
    write('.claude/rules/areas/tabs.md', '---\npaths:\n\t- "a/**"\n---\n# Tabs\n')
    write('.claude/rules/sessions.md', '# Sessions\nno frontmatter at all\n')
    write('.claude/rules/other.md', '---\ndescription: x\n---\n# Other\n')
    rules = {rule.path.rsplit('/', 1)[-1]: rule for rule in notes.load_rules(project)}
    assert rules['block.md'].paths == ['src/**', 'docs/*.md'] and rules['block.md'].problems == []
    assert rules['string.md'].paths == ['a/**', 'b/*.py'] and rules['string.md'].problems == []
    assert rules['tabs.md'].paths is None
    assert rules['tabs.md'].problems == ['paths: does not parse; would load in every session']
    assert rules['sessions.md'].paths is None and rules['sessions.md'].problems == []
    assert rules['other.md'].paths is None and rules['other.md'].problems == []


def test_rule_paths_other_valid_forms(write, project):
    write('.claude/rules/flow.md', '---\npaths: ["a/**", \'b/*.py\']\n---\n')
    write('.claude/rules/multi.md', '---\npaths: [\n  "a/**",\n  "b/**",\n  ]\n---\n')
    write('.claude/rules/flush.md', '---\npaths:\n- a/**\n- "b/**" # why\n---\n')
    write('.claude/rules/plain.md', '---\npaths: src/**/*.{ts,tsx}, docs/*.md\n---\n')
    write('.claude/rules/braces.md', '---\npaths: "src/**/*.{ts,tsx}, docs/*.md"\n---\n')
    write('.claude/rules/crlf.md', '---\r\npaths:\r\n  - "a/**"\r\n---\r\n# T\r\n')
    rules = {rule.path.rsplit('/', 1)[-1]: rule for rule in notes.load_rules(project)}
    assert {name: rule.problems for name, rule in rules.items()} == {name: [] for name in rules}
    assert rules['flow.md'].paths == ['a/**', 'b/*.py']
    assert rules['multi.md'].paths == ['a/**', 'b/**']
    assert rules['flush.md'].paths == ['a/**', 'b/**']
    assert rules['plain.md'].paths == ['src/**/*.{ts,tsx}', 'docs/*.md']
    assert rules['braces.md'].paths == ['src/**/*.{ts,tsx}', 'docs/*.md']
    assert rules['crlf.md'].paths == ['a/**']


@pytest.mark.parametrize('frontmatter_lines', [
    ['paths: **/*.ts'],                       # unquoted *: a YAML alias
    ['paths:', '  - **/*.ts'],
    ['paths: [**/*.ts]'],
    ['paths:', '    - "a/**"', '  - "b/**"'],               # items at different indents
    ['paths: "a/**'],
    ['paths:', '  - "a/**" b'],
    ['paths:', '  stray'],
    ['paths: {a: b}'],
    ['paths: a: b'],
])
def test_rule_paths_that_do_not_parse_load_everywhere(write, project, frontmatter_lines):
    write('.claude/rules/areas/x.md', '---\n' + '\n'.join(frontmatter_lines) + '\n---\n# X\n')
    [rule] = notes.load_rules(project)
    assert rule.problems == ['paths: does not parse; would load in every session']
    assert rule.paths is None


@pytest.mark.parametrize('frontmatter_lines', [['paths:'], ['paths: ""'], ['paths: []'], ['paths:', '# nothing']])
def test_rule_with_empty_paths_is_a_problem(write, project, frontmatter_lines):
    write('.claude/rules/areas/x.md', '---\n' + '\n'.join(frontmatter_lines) + '\n---\n# X\n')
    [rule] = notes.load_rules(project)
    assert rule.problems == ['paths: empty; would load in every session'] and rule.paths is None


def test_rule_frontmatter_never_closed_is_a_problem(write, project):
    write('.claude/rules/areas/x.md', '---\npaths:\n  - "a/**"\n# X\n')
    [rule] = notes.load_rules(project)
    assert rule.problems == ['frontmatter not closed (no second ---); would load in every session']
    assert rule.paths is None


def test_load_rules_recurses_in_path_order_and_splits_sections(write, project):
    write('.claude/rules/zeta.md', '# Zeta\n')
    write('.claude/rules/areas/net.md',
          '---\npaths: "src/**"\n---\n# Net\nintro\n## Never trust client time\nuse server\n')
    write('.claude/rules/doctrine/gameplay.md', '---\npaths:\n  - "g/**"\n---\n## A\n')
    write('.claude/rules/notes.txt', 'ignored')
    rules = notes.load_rules(project)
    assert [rule.path for rule in rules] == [
        '.claude/rules/areas/net.md', '.claude/rules/doctrine/gameplay.md', '.claude/rules/zeta.md']
    assert rules[0].sections == [('Net', 'intro'), ('Never trust client time', 'use server')]
    assert rules[2].paths is None and rules[2].sections == [('Zeta', '')]


def test_sections_split_on_any_heading_and_skip_code_fences():
    body = ('before\n# One\nfirst\n\n## Two ##\nsecond\n```\n# not a heading\n```\n### Three\n~~~\n## nor this\n~~~\n'
            '#nospace\n####### seven\n')
    assert notes.sections(body) == [
        ('One', 'first'), ('Two', 'second\n```\n# not a heading\n```'),
        ('Three', '~~~\n## nor this\n~~~\n#nospace\n####### seven')]
    assert [(block.level, block.heading, block.line) for block in notes.blocks(body)] == [
        (1, 'One', '# One'), (2, 'Two', '## Two ##'), (3, 'Three', '### Three')]


def test_a_longer_fence_closes_only_with_as_many_marks():
    body = '# A\n````\n```\n# inside\n````\n# B\n'
    assert [heading for heading, _ in notes.sections(body)] == ['A', 'B']


def test_project_root_walks_up_to_git(project):
    deep = project / 'a' / 'b'
    deep.mkdir(parents=True)
    assert notes.project_root(deep) == project.resolve()
    assert notes.project_root(project) == project.resolve()


def test_project_root_accepts_a_git_file(tmp_path):
    (tmp_path / '.git').write_text('gitdir: elsewhere\n')
    (tmp_path / 'sub').mkdir()
    assert notes.project_root(tmp_path / 'sub') == tmp_path.resolve()


def test_project_root_without_git_is_the_start(tmp_path):
    if any((parent / '.git').exists() for parent in tmp_path.resolve().parents):
        pytest.skip('the temp folder sits inside a git work tree')
    (tmp_path / 'sub').mkdir()
    assert notes.project_root(tmp_path / 'sub') == (tmp_path / 'sub').resolve()

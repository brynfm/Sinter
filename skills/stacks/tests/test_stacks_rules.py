"""The stacks entry rules module (skills/stacks/skill/stacks_rules.py): frontmatter reader, structural rules, links,
privacy rule. Shared by test_stacks.py (shipped entries) and stacks.py check (org entries). j460."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'skill'))
import stacks_rules as rules  # noqa: E402

PIECE_FIELDS = {'name': 'x', 'kind': 'piece', 'realm': 'web', 'status': 'proven', 'proven_by': 'a small site',
                'description': 'A piece.'}
PIECE_BODY = '\n'.join(f'{heading}\ntext\n' for heading in rules.SECTIONS['piece'])
STACK_FIELDS = {**PIECE_FIELDS, 'kind': 'stack'}
STACK_BODY = ('## Pick it when\ntext\n\n## Not for\ntext\n\n## Pieces\n- [x](../pieces/x.md) the piece\n\n'
              '## Roles\n- Builder (proven): builds\n\n## Tools\n- A tool (declined, 2026-01): why\n- B (tried): ok\n\n'
              '## Proven by\ntext\n\n## Gaps\ntext\n')


def test_split_front_reads_bom_and_crlf():
    assert rules.split_front('\ufeff---\r\nname: a\r\n---\r\nbody\r\n') == ({'name': 'a'}, 'body\n')


def test_split_front_keeps_colons_in_values():
    fields, body = rules.split_front('---\nname: a\ndescription: Use when: x\n---\n## H\n')
    assert fields == {'name': 'a', 'description': 'Use when: x'} and body == '## H\n'


@pytest.mark.parametrize('text', ['no frontmatter\n', '---\nname: a\nno closing line\n', '', '---\nname a\n---\nb\n'])
def test_split_front_without_frontmatter_raises(text):
    with pytest.raises(ValueError):
        rules.split_front(text)


def test_valid_entries_have_no_problem():
    assert rules.structural_problems(PIECE_FIELDS, PIECE_BODY, 'x', 'pieces') == []
    assert rules.structural_problems(STACK_FIELDS, STACK_BODY, 'x', 'stacks') == []


def piece_problems(**overrides):
    return rules.structural_problems({**PIECE_FIELDS, **overrides}, PIECE_BODY, 'x', 'pieces')


def test_structural_problems_each_rule():
    cases = [
        ({'name': 'other'}, 'name'),
        ({'realm': 'cloud'}, 'realm'),
        ({'status': 'maybe'}, 'status'),
        ({'status': 'gap', 'proven_by': ''}, 'status'),  # a gap is a need, never a piece
        ({'proven_by': ''}, 'proven_by'),  # proven needs a proof
        ({'status': 'suggested'}, 'proven_by'),  # a suggested entry has no proof
        ({'description': ''}, 'description'),
    ]
    for overrides, named in cases:
        problems = piece_problems(**overrides)
        assert len(problems) == 1 and named in problems[0], (overrides, problems)
    # kind says stack in the pieces folder: the kind problem comes first (the sections then mismatch too)
    problems = piece_problems(kind='stack')
    assert problems and 'kind' in problems[0]


def test_structural_problems_keys():
    fields = {key: value for key, value in PIECE_FIELDS.items() if key != 'realm'}
    problems = rules.structural_problems(fields, PIECE_BODY, 'x', 'pieces')
    assert len(problems) == 1 and 'realm' in problems[0]
    problems = rules.structural_problems({**PIECE_FIELDS, 'extra': 'y'}, PIECE_BODY, 'x', 'pieces')
    assert len(problems) == 1 and 'extra' in problems[0]


def test_structural_problems_kind_folder_mismatch_names_kind():
    problems = rules.structural_problems(PIECE_FIELDS, PIECE_BODY, 'x', 'stacks')
    assert len(problems) == 1 and 'kind' in problems[0]


def test_structural_problems_sections_in_order():
    swapped = PIECE_BODY.replace('## Pros', '## Tmp').replace('## Cons', '## Pros').replace('## Tmp', '## Cons')
    problems = rules.structural_problems(PIECE_FIELDS, swapped, 'x', 'pieces')
    assert len(problems) == 1 and 'sections' in problems[0]
    problems = rules.structural_problems(PIECE_FIELDS, PIECE_BODY + '\n## Extra\ntext\n', 'x', 'pieces')
    assert len(problems) == 1 and 'sections' in problems[0]


def test_structural_problems_stack_pieces_and_line_shapes():
    no_link = STACK_BODY.replace('- [x](../pieces/x.md) the piece', '- none')
    problems = rules.structural_problems(STACK_FIELDS, no_link, 'x', 'stacks')
    assert len(problems) == 1 and 'Pieces' in problems[0]
    bad_role = STACK_BODY.replace('- Builder (proven): builds', '- Builder builds')
    problems = rules.structural_problems(STACK_FIELDS, bad_role, 'x', 'stacks')
    assert len(problems) == 1 and 'Roles' in problems[0]
    bad_tool = STACK_BODY.replace('- B (tried): ok', '- B: ok')
    problems = rules.structural_problems(STACK_FIELDS, bad_tool, 'x', 'stacks')
    assert len(problems) == 1 and 'Tools' in problems[0]
    undated = STACK_BODY.replace('(declined, 2026-01)', '(declined)')
    problems = rules.structural_problems(STACK_FIELDS, undated, 'x', 'stacks')
    assert len(problems) == 1 and 'Tools' in problems[0]  # a declined tool says when
    empty = STACK_BODY.replace('- Builder (proven): builds\n', '')
    problems = rules.structural_problems(STACK_FIELDS, empty, 'x', 'stacks')
    assert len(problems) == 1 and 'Roles' in problems[0]


def test_legacy_roles_heading_is_an_alias_only_at_the_same_position():
    legacy = STACK_BODY.replace('## Roles', '## Sessions')
    assert rules.structural_problems(STACK_FIELDS, legacy, 'x', 'stacks') == []
    for replacement in ('## Sessions\n## Roles', '## Roles\n## Sessions', '## Roles\n## Roles', '## Sessions\n## Sessions'):
        bad = STACK_BODY.replace('## Roles', replacement)
        assert any('sections' in p for p in rules.structural_problems(STACK_FIELDS, bad, 'x', 'stacks'))
    for body in (legacy, STACK_BODY):
        malformed = body.replace('(proven): builds', 'without evidence')
        assert any('Roles' in p for p in rules.structural_problems(STACK_FIELDS, malformed, 'x', 'stacks'))


def test_structural_problems_wrong_sections_do_not_raise():
    problems = rules.structural_problems(STACK_FIELDS, 'no headings\n', 'x', 'stacks')
    assert any('sections' in problem for problem in problems)


def test_linked_names_both_kinds():
    body = 'a [p](../pieces/one-1.md) b [s](../stacks/two.md) c [x](https://e.com/pieces/no.md) [y](../other/z.md)'
    assert rules.linked_names(body) == [('pieces', 'one-1'), ('stacks', 'two')]


def test_privacy_problems_drive_path():
    assert rules.privacy_problems('see C:\\x\\y') and rules.privacy_problems('see D:/x')
    assert rules.privacy_problems('in /home/me') and rules.privacy_problems('Users/me')
    assert rules.privacy_problems('see https://example.com and http://a.b') == []
    assert rules.privacy_problems('plain text') == []


def test_split_front_duplicate_key_raises_naming_it():
    with pytest.raises(ValueError, match='name'):
        rules.split_front('---\nname: a\nname: b\n---\nbody\n')


def test_structural_problems_wrong_sections_still_report_missing_pieces_link():
    body = STACK_BODY.replace('## Not for\ntext\n\n', '').replace('- [x](../pieces/x.md) the piece', '- none')
    problems = rules.structural_problems(STACK_FIELDS, body, 'x', 'stacks')
    assert len(problems) == 2 and any('sections' in p for p in problems) and any('Pieces' in p for p in problems)
    problems = rules.structural_problems(STACK_FIELDS, 'no headings\n', 'x', 'stacks')
    assert len(problems) == 2 and any('Pieces' in p for p in problems)


def test_section_matches_the_exact_heading_line():
    body = '### Pieces\n- [x](../pieces/x.md)\n\n## Pieces\nreal\n\n## Next\nmore\n'
    assert rules.section(body, '## Pieces') == 'real\n'
    assert rules.section('### Pieces\nnot it\n', '## Pieces') == ''
    assert rules.section('## Pieces\nlast\n', '## Pieces') == 'last\n'

"""The security-test skill's text (j196): opt-in description, safety gates in order, tools left to the stacks piece."""
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / 'skill'
PIECE = SKILL.parent.parent / 'stacks' / 'skill' / 'pieces' / 'security-scanners.md'


def frontmatter(text: str) -> dict:
    head = text.split('---\n')[1]
    return dict(line.split(': ', 1) for line in head.strip().splitlines())


def test_skill_frontmatter_is_opt_in():
    fields = frontmatter((SKILL / 'SKILL.md').read_text(encoding='utf-8'))
    assert fields['name'] == 'security-test' and 0 < len(fields['description']) <= 300
    assert fields['description'].startswith('Use ONLY when') and 'security-audit' in fields['description']


def test_gates_come_in_order_before_the_run():
    text = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    marks = ['**G1 Ask.**', '**G2 Target.**', '**G3 Third parties.**', '**G4 Tools.**', '## Run']
    assert [text.index(mark) for mark in marks] == sorted(text.index(mark) for mark in marks)
    assert 'Never\n   the live site' in text or 'Never the live site' in text


def test_points_to_the_stacks_piece_and_the_run_record():
    text = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    assert 'pieces/security-scanners.md' in text and PIECE.is_file()
    assert '`docs/security/scan-runs.md`' in text
    assert '-rl 30' not in text  # settings live in the piece only

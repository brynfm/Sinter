"""The knowledge skill's text: SKILL.md short (its description sits in every session), a file per mode, and every
CLI command the text names exists."""
import argparse
import re
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / 'skill'
MODES = ('setup', 'research', 'capture', 'check')


def frontmatter(text: str) -> dict:
    head = text.split('---\n')[1]
    return dict(line.split(': ', 1) for line in head.strip().splitlines())


def test_skill_frontmatter():
    fields = frontmatter((SKILL / 'SKILL.md').read_text(encoding='utf-8'))
    assert fields['name'] == 'knowledge' and 0 < len(fields['description']) <= 300


def test_skill_body_under_3000():
    assert len((SKILL / 'SKILL.md').read_text(encoding='utf-8')) <= 3000


def test_each_mode_file_exists_and_skill_names_it():
    skill = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    for mode in MODES:
        assert (SKILL / f'{mode}.md').is_file() and f'{mode}.md' in skill, mode


def test_mode_files_name_cli_commands_that_exist():
    import knowledge
    action = next(a for a in knowledge.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    named = set()
    for path in [SKILL / 'SKILL.md', *(SKILL / f'{mode}.md' for mode in MODES)]:
        named |= set(re.findall(r'knowledge\.py (\w+)', path.read_text(encoding='utf-8')))
    assert named and named <= set(action.choices), named - set(action.choices)

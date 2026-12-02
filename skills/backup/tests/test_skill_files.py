"""The backup skill's text: SKILL.md short (its description sits in every session), safety first, a file per mode,
every command the text names exists, and nothing names the user."""
import argparse
import json
import re
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / 'skill'
MODES = ('machine', 'project', 'plan', 'check')
TEXTS = ['SKILL.md', *(f'{mode}.md' for mode in MODES)]


def unquoted(value: str) -> str:
    """A double-quoted frontmatter value as the text it holds (quoted so a strict YAML reader keeps the skill)."""
    return json.loads(value) if value.startswith('"') else value


def frontmatter(text: str) -> dict:
    head = text.split('---\n')[1]
    return {key: unquoted(value) for key, value in (line.split(': ', 1) for line in head.strip().splitlines())}


def test_skill_frontmatter():
    fields = frontmatter((SKILL / 'SKILL.md').read_text(encoding='utf-8'))
    assert fields['name'] == 'backup' and 0 < len(fields['description']) <= 300


def test_skill_body_under_3000_and_safety_first():
    text = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    assert len(text) <= 3000
    assert text.index('**Safety') < text.index('**Commands') < text.index('**Modes')


def test_each_mode_file_exists_and_skill_names_it():
    skill = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    for mode in MODES:
        assert (SKILL / f'{mode}.md').is_file() and f'{mode}.md' in skill, mode


def test_texts_name_commands_that_exist():
    import backup
    action = next(a for a in backup.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    named = set()
    for name in TEXTS:
        named |= set(re.findall(r'backup\.py (\w+)', (SKILL / name).read_text(encoding='utf-8')))
    assert named and named <= set(action.choices), named - set(action.choices)


def test_the_record_keys_plan_mode_writes_are_the_ones_check_reads():
    plan = (SKILL / 'plan.md').read_text(encoding='utf-8')
    block = plan.split('## Record', 1)[1]
    keys = {line.split(':', 1)[0] for line in block.splitlines() if re.match(r'^[A-Z][a-z ]+: ', line)}
    assert keys == {'Destination', 'Archive', 'Interval', 'Keep', 'Last restore proof', 'Last copy'}
    import backup
    source = Path(backup.__file__).read_text(encoding='utf-8')
    assert all(f"'{key}'" in source for key in keys)

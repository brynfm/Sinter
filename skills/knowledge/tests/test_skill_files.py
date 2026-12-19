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


def test_other_skills_name_knowledge_commands_that_exist():
    """j550 C4: the testing gate texts and the shared guide's gate row call knowledge.py budget."""
    import knowledge
    action = next(a for a in knowledge.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    skills = SKILL.parents[1]
    texts = [skills / 'testing' / 'skill' / 'adopt.md', skills / 'testing' / 'skill' / 'check.md',
             skills / 'new-project' / 'skill' / 'shared-guide.md']
    named = set()
    for path in texts:
        named |= set(re.findall(r'`(?:python "<)?knowledge\.py(?:>")? (\w+)', path.read_text(encoding='utf-8')))
    assert 'budget' in named and named <= set(action.choices), named - set(action.choices)


def test_shared_guide_capture_and_setup_are_read_only():
    def mode(name):
        return ' '.join((SKILL / name).read_text(encoding='utf-8').split())
    skill = mode('SKILL.md')
    assert 'defaults to CLAUDE.md' in skill and 'AGENTS.md only for an intact, owner-approved' in skill
    assert 'Never infer consent from an import' in skill and 'never edits either guide' in skill
    assert 'Propose guide changes to the owner' in mode('setup.md')
    assert 'suggest wording only' in mode('capture.md')
    assert 'default budget reads CLAUDE.md literally' in mode('check.md')


def test_capture_runs_fits_and_names_the_refusal_outcome():
    capture = (SKILL / 'capture.md').read_text(encoding='utf-8')
    assert 'knowledge.py fits' in capture and '--text-file' in capture
    assert 'refused: make room in the same file' in capture.replace('\n   ', ' ')

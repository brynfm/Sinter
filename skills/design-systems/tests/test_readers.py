"""The skills that read an adopted design system: redesign-page, website, the stacks piece; the chat variants leave it out."""
import re

from conftest import REPO
from design_system_core import REQUIRED_TOKENS

SKILLS = REPO / 'skills'


def read(path) -> str:
    return path.read_text(encoding='utf-8')


def css_block(text: str) -> str:
    return re.search(r'```css\n(.*?)```', text, re.DOTALL).group(1)


def test_reference_uses_the_d1_names():
    block = css_block(read(SKILLS / 'redesign-page' / 'skill' / 'REFERENCE.md'))
    for token in REQUIRED_TOKENS:
        assert f'{token}:' in block, token
    for old in ('--bg:', '--primary', '--fs-', '--border:'):
        assert old not in block, old
    assert '0049' not in read(SKILLS / 'redesign-page' / 'skill' / 'REFERENCE.md')


def test_redesign_page_checks_first_and_merges_to_local():
    text = read(SKILLS / 'redesign-page' / 'skill' / 'SKILL.md')
    for word in ('design_system.py', 'check', 'tokens.local.css', 'design_tokens'):
        assert word in text, word


def test_website_reads_the_adopted_one():
    text = read(SKILLS / 'website' / 'skill' / 'SKILL.md')
    build_step_1 = re.search(r'^1\. Pre-flight.*?(?=^2\. )', text, re.DOTALL | re.MULTILINE).group(0)
    assert 'design_system.py show' in build_step_1


def test_stacks_piece_points_to_design_systems():
    text = read(SKILLS / 'stacks' / 'skill' / 'pieces' / 'design-tokens-mirror.md')
    pick = re.search(r'## Pick it when\n(.*?)\n## ', text, re.DOTALL).group(1)
    assert 'design-systems' in pick and 'design_tokens.py' in pick


def test_chat_variants_leave_it_out():
    for skill in ('new-project', 'website'):
        text = read(REPO / 'chat' / 'skills' / skill / 'SKILL.md')
        assert 'design-systems' not in text and 'design_system.py' not in text, skill


def test_brief_template_and_reference_name_no_old_token():
    skill = SKILLS / 'redesign-page' / 'skill'
    template = read(skill / 'templates' / 'brief_template.md')
    assert '--surface-ground' in template
    assert 'design_system.py show' in template
    for text in (template, read(skill / 'REFERENCE.md')):
        for old in ('--bg', '--surface:', '--surface-2', '--border', '--primary', '--radius:', '`--surface`'):
            assert old not in text, old

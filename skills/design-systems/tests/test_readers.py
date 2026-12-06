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


def test_redesign_page_every_mode_starts_with_check():
    text = read(SKILLS / 'redesign-page' / 'skill' / 'SKILL.md')
    check, init_theme = text.index('design_system.py" check'), text.index('**INIT-THEME**')
    assert check < init_theme
    lead = text[text.rindex('\n\n', 0, check):init_theme]  # the paragraph holding the check line
    assert all(mode in lead for mode in ('INIT-THEME', 'BRIEF', 'MERGE'))
    assert text.count('design_system.py" check') == 1
    assert 're-adopt with those `--to`' in text


def test_new_project_look_step_names_the_asset_folder():
    text = read(SKILLS / 'new-project' / 'skill' / 'SKILL.md')
    look = re.search(r'^4\. \*\*Look:\*\*.*?(?=^5\. )', text, re.DOTALL | re.MULTILINE).group(0)
    assert "`--to` where the stack's app loads assets" in look
    assert '--to web=gui/assets --to python=gui' in look


def test_brief_template_fallback_root_has_every_d1_group():
    block = css_block(read(SKILLS / 'redesign-page' / 'skill' / 'templates' / 'brief_template.md'))
    for token in ('--warning-tint', '--danger-tint', '--success-tint', '--font-body', '--font-mono',
                  '--weight-regular', '--weight-bold', '--line-height'):
        assert f'{token}:' in block, token


def test_design_systems_skill_states_the_edit_rule_and_font_bump():
    text = read(SKILLS / 'design-systems' / 'skill' / 'SKILL.md')
    assert ("A project's adopted copies are never hand-edited: change the system (its build files; Sinter's: "
            'palette.json), release, re-adopt.') in text
    assert 'Generated token files are never hand-edited' not in text
    assert 'adding or removing a font needs a version bump' in text

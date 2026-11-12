from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# one game project's examples (fable review A-concept F23): a Python or IT colleague reads them as house style
PROJECT_EXAMPLES = ['bIsCrouched', 'FHealthPool', 'DT_WeaponStats', 'MaxRangeCm', 'Unreal', 'Blender', 'playtest', 'stops play']
NEUTRAL_FILES = ['rules/writing.md', 'rules/values.md', 'rules/working-with-the-user.md', 'rules/languages.md',
                 'skills/sessions/skill/coordinator.md']


def test_global_rules_hold_no_one_projects_examples():
    for path in NEUTRAL_FILES:
        text = (ROOT / path).read_text(encoding='utf-8')
        assert [name for name in PROJECT_EXAMPLES if name in text] == [], path


def test_humanizer_skill_only_for_a_page_or_more():
    text = ' '.join((ROOT / 'rules/writing.md').read_text(encoding='utf-8').split())
    assert 'Up to about 5 lines or 400 characters: the Never list above. A page or more: the humanizer skill' in text

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# one game project's examples (fable review A-concept F23): a Python or IT colleague reads them as house style
PROJECT_EXAMPLES = ['biscrouched', 'fhealthpool', 'dt_weaponstats', 'maxrangecm', 'unreal', 'blender', 'playtest',
                    'stops play', 'game', 'engine', 'network prediction']
NEUTRAL_FILES = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / 'rules').rglob('*.md')) + [
    'skills/sessions/skill/coordinator.md', 'chat/INSTRUCTIONS.md', 'chat/skills/working-habits/SKILL.md']
# said as key moments of any project, no examples
ALLOWED = {'rules/on-demand/testing.md': {'playtest', 'engine'}}
# writing.md and its chat mirror: the same thresholds
WRITING_COPIES = ['chat/skills/working-habits/SKILL.md']


def test_global_rules_hold_no_one_projects_examples():
    for path in NEUTRAL_FILES:
        text = (ROOT / path).read_text(encoding='utf-8').lower()
        # whole words: 'engine' must not hit 'engineer' (j100 review M3)
        found = {name for name in PROJECT_EXAMPLES if re.search(rf'\b{re.escape(name)}\b', text)}
        assert found <= ALLOWED.get(path, set()), path


def test_humanizer_skill_only_for_a_page_or_more():
    for path in WRITING_COPIES:
        text = ' '.join((ROOT / path).read_text(encoding='utf-8').split()).lower()
        assert '5 lines' in text and '400 characters' in text, path
        assert 'under a page' in text, path  # j91 M2: between 5 lines and a page has a rule too
        assert 'page or more' in text, path
        assert 'never the humanizer on text for' in text, path  # j91 M3: the humanizer, not the Never list

"""j460: no skill text outside skills/stacks/ and chat/ tells a session to read the stacks INDEX.md or
stacks/<name>.md directly: the stacks skill's script merges the organisation's entries and hides (spec
docs/2026-12-11-j460-org-stacks-design.md, Privacy guards)."""
# testing-select: reads agents/**/*.md, rules/**/*.md, skills/*/skill/**/*.md
import re

from helpers import ROOT

DIRECT_INDEX = re.compile(r'INDEX\.md')
DIRECT_ENTRY = re.compile(r'(?<![\w.])stacks/[a-z0-9<>-]+\.md')
SCRIPT = 'stacks.py'


def scanned() -> list:
    found = [p for p in (ROOT / 'skills').glob('*/skill/**/*.md') if p.relative_to(ROOT).parts[1] != 'stacks']
    found += (ROOT / 'rules').rglob('*.md')
    found += (ROOT / 'agents').rglob('*.md')
    return sorted(found)


def direct_reads(text: str) -> list[str]:
    return [line for line in text.splitlines()
            if DIRECT_ENTRY.search(line) or (DIRECT_INDEX.search(line) and 'stacks' in line)]


def test_no_skill_reads_stacks_index_directly():
    flagged = {p.relative_to(ROOT).as_posix(): direct_reads(p.read_text(encoding='utf-8')) for p in scanned()}
    assert {k: v for k, v in flagged.items() if v} == {}


def test_the_detector_flags_stacks_paths_only():
    assert direct_reads("the stacks skill's `INDEX.md` picks the stack")
    assert direct_reads('stacks skill, `stacks/<name>.md`, `## Roles`')
    assert direct_reads('stacks skill, `stacks/<name>.md`, `## Sessions`')
    assert direct_reads('read skills/stacks/skill/stacks/local-data-web-app.md')
    assert direct_reads('read ~/.claude/skills/stacks/stacks/x.md')
    assert not direct_reads('docs/knowledge/INDEX.md lists the notes')
    assert not direct_reads('open skills/stacks/skill/SKILL.md')
    assert not direct_reads('see pieces/security-scanners.md and skills/stacks/skill')
    assert not direct_reads('read `.claude/stacks.md` rules')


def test_other_skills_name_the_script():
    for rel in ('skills/new-project/skill/SKILL.md', 'skills/sessions/skill/suggest.md'):
        text = (ROOT / rel).read_text(encoding='utf-8')
        assert 'python "$HOME/.claude/skills/stacks/stacks.py"' in text, rel

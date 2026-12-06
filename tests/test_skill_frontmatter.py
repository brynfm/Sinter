"""Pi loads ~/.claude/skills with a strict YAML parser and silently skips a skill whose frontmatter breaks it (j240 D8):
an unquoted value holding `: ` or opening with a YAML indicator is that break. The check is the chat pack's strict
reader."""
import pytest

from sinterlib import chat_pack
from helpers import ROOT

SKILLS = sorted(ROOT.glob('skills/*/skill/SKILL.md'))
TAB = chr(9)
FENCE = chr(10) + '---' + chr(10)


def problems_of(text: str) -> list[str]:
    """The lines the chat pack's strict reader refuses (claude.ai reads SKILL.md as strictly): [] when it reads."""
    if chat_pack.frontmatter(text, strict=True) is not None:
        return []
    head = text[4:].partition(FENCE)[0] if text.startswith(FENCE[1:]) else ''
    bad = [line for line in head.splitlines() if chat_pack.frontmatter(FENCE[1:] + line + FENCE) is None]
    return bad or ['no flat frontmatter between --- fences']


@pytest.mark.parametrize('path', SKILLS, ids=lambda path: path.parent.parent.name)
def test_frontmatter_strict_safe(path):
    assert problems_of(path.read_text(encoding='utf-8')) == []


def test_the_check_catches_what_pi_skips():
    bad = ['description: Use when x: y', 'description: [a] b', 'description: *x', 'description: "a "b" c"',
           'description: "a\\qb"', "description: 'it's'", 'description: Notes:', 'description: a #b',
           'description: "open', 'description: - x', 'description: ? x', 'description: a:' + TAB + 'b',
           'description: a' + TAB + '#b']
    for line in bad:
        assert problems_of(f'---\nname: s\n{line}\n---\n'), line
    good = ['description: Use when x', 'description: "Use when x: y"', 'description: "say \\"hi\\": now"',
            "description: 'a: b ''c'''", 'description: a:b', 'description: use a "quote" in the middle']
    for line in good:
        assert problems_of(f'---\nname: s\n{line}\n---\n') == [], line

"""Pi loads ~/.claude/skills with a strict YAML parser and silently skips a skill whose frontmatter breaks it (j240 D8):
an unquoted value holding `: ` or opening with a YAML indicator is that break."""
import json

import pytest

from helpers import ROOT

SKILLS = sorted(ROOT.glob('skills/*/skill/SKILL.md'))
INDICATORS = '[{&*!|>%@#\'"`,?'  # a plain scalar may not open with these; ' and " open a quoted one, checked apart


def frontmatter_lines(text: str) -> list[str]:
    assert text.startswith('---\n'), 'no frontmatter'
    head, mark, _ = text[4:].partition('\n---\n')
    assert mark, 'frontmatter never closes'
    return head.splitlines()


def value_problem(value: str) -> str | None:
    """Why a strict YAML reader would misread or reject this value; None when it reads as written."""
    if not value:
        return None
    if value[0] == '"':
        try:
            return None if isinstance(json.loads(value), str) else 'double-quoted value is not a string'
        except ValueError:
            return 'double-quoted value is not valid (unescaped " or bad backslash, or never closed)'
    if value[0] == "'":
        inner = value[1:-1].replace("''", '')
        return None if len(value) >= 2 and value[-1] == "'" and "'" not in inner else 'single-quoted value is not valid'
    if value[0] in INDICATORS:
        return f'unquoted value starts with {value[0]!r}'
    if ': ' in value or value.endswith(':'):
        return 'unquoted value holds `: `'
    if ' #' in value:
        return 'unquoted value holds ` #` (a comment to YAML)'
    return None


def problems_of(text: str) -> list[str]:
    found = []
    for line in frontmatter_lines(text):
        if not line.strip() or line.startswith((' ', '\t', '-', '#')):
            continue  # a continuation, a list item, a comment
        key, colon, value = line.partition(':')
        if not colon:
            found.append(f'{line!r}: no key')
            continue
        problem = value_problem(value.strip())
        if problem:
            found.append(f'{key}: {problem}')
    return found


@pytest.mark.parametrize('path', SKILLS, ids=lambda path: path.parent.parent.name)
def test_frontmatter_strict_safe(path):
    assert problems_of(path.read_text(encoding='utf-8')) == []


def test_the_check_catches_what_pi_skips():
    bad = ['description: Use when x: y', 'description: [a] b', 'description: *x', 'description: "a "b" c"',
           'description: "a\\qb"', "description: 'it's'", 'description: Notes:', 'description: a #b', 'description: "open']
    for line in bad:
        assert problems_of(f'---\nname: s\n{line}\n---\n'), line
    good = ['description: Use when x', 'description: "Use when x: y"', 'description: "say \\"hi\\": now"',
            "description: 'a: b ''c'''", 'description: a:b', 'description: use a "quote" in the middle']
    for line in good:
        assert problems_of(f'---\nname: s\n{line}\n---\n') == [], line

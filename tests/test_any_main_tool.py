"""j850 (decision 2026-12-22, any tool can be Sinter's main tool): the texts a person or an assistant reads before
installing never name one tool as required for all, and say of each tool whether it can be the only one today."""
import re

import pytest

from helpers import ROOT
from sinterlib import codex_checks

TOOLS = ('Claude Code', 'Google Antigravity', 'Codex', 'Pi')
NAMES = r'(?:Claude Code|Claude|Codex|(?:Google )?Antigravity|Pi)\b'
# "You need Claude Code for the session team" is one part's need, no claim about all of Sinter
PART = r'(?! Code)(?! (?:for|to) (?!Sinter\b|this\b|it\b|use Sinter\b))'
CLAIMS = [re.compile(pattern, re.I) for pattern in (
    rf'\b(?:Sinter|the install|setup|you)\b[^.|]{{0,40}}?\b(?:needs?|requires?|must have|works? only (?:in|with))'
    rf' {NAMES}{PART}',
    rf'\bSinter\s*(?:=|is)\s(?!installed)[^.|]{{0,30}}?\bfor {NAMES}', rf'\b(?:setup )?kit for {NAMES}',
    rf'\ban? {NAMES} (?:setup )?kit\b', rf'\b(?:built|made|meant|designed)[ _]for[ _-]+{NAMES.replace(" ", "[ _]")}',
    rf'\b{NAMES} is (?:required|needed|a must)\b', rf'\bdo(?: not|n\'t) have {NAMES}, (?:do not|don\'t|you can)',
    rf'^(?:\d+\. )?Install\b(?:[^.]|\.\d)*?\b{NAMES}')]
DENIAL = re.compile(r"\b(?:never|no|not|don't|doesn't|isn't)\b", re.I)


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding='utf-8')


def names_one_tool_for_all(text: str) -> list[str]:
    """Sentences that tie the whole of Sinter to one tool, in the forms CLAIMS lists. Fine: a sentence that names two
    tools (it compares them or speaks of one tool's part), a denial before the claim, and a step under a heading that
    carries the tool's own name."""
    found, heading = [], ''
    for block in re.split(r'\n\s*\n|\n(?=#|\s*(?:[-*]|\d+\.) )', text):
        line = ' '.join(block.split())
        if line.startswith('#'):
            heading = line
            continue
        for sentence in re.split(r'(?<=[.!?])(?<!^\d\.)\s+', line):
            tools = {name.replace('Google ', '') for name in re.findall(NAMES, sentence)}
            own_part = any(tool in heading for tool in tools)
            if len(tools) == 1 and not own_part and any(
                    (claim := pattern.search(sentence)) and not DENIAL.search(sentence[:claim.start()])
                    and ('have' in claim.group() or not DENIAL.search(claim.group())) for pattern in CLAIMS):
                found.append(sentence)
    return found


@pytest.mark.parametrize('claim', [
    '[![Built for Claude Code](https://img.shields.io/badge/built_for-Claude_Code-orange)](#where-it-runs)',
    'Sinter = setup kit for Claude Code.', 'Sinter needs Claude Code.', '## Install\n\n1. Install Git and Claude Code.',
    'The install needs Antigravity.', 'Sinter is meant for Claude.', '## Install\n\n1. Install Claude Code.',
    '1. Install Git, Python 3.10 and Claude Code.', 'Claude Code is required.', 'You must have Claude Code to use Sinter.',
    'Sinter is a Claude Code setup kit.', 'If you do not have Claude Code, do not install Sinter.',
    'Sinter needs Claude Code and does not run without it.'])
def test_the_check_finds_a_claim_for_one_tool(claim):
    assert names_one_tool_for_all(claim)


@pytest.mark.parametrize('fine', [
    '### Claude Code\n\n1. Install Git and Claude Code.', "You don't need Claude Code for this.",
    'The Codex install needs Sinter for Claude Code on the same machine.', 'Never say Sinter is for Claude.',
    'Run the install for Codex again.', 'You need Claude Code for the session team.',
    'Once Sinter is installed for Claude Code, open a project.'])
def test_the_check_leaves_a_tools_own_part_alone(fine):
    assert names_one_tool_for_all(fine) == []


@pytest.mark.parametrize('name', ['README.md', 'AGENTS.md'])
def test_no_text_names_one_tool_as_required_for_all(name):
    assert names_one_tool_for_all(read(name)) == []


def part(text: str, heading: str) -> str:
    level = heading.split(' ')[0]
    return re.split(rf'\n#{{2,{len(level)}}} ', text.split(f'\n{heading}\n', 1)[1], maxsplit=1)[0]


def test_the_front_page_gives_each_tool_its_own_steps_and_badge():
    readme = read('README.md')
    top = readme.split('\n## ', 1)[0]
    install = part(readme, '## Install')
    for tool in TOOLS:
        assert tool.replace('Google ', '') in re.search(r'\[!\[Works with ([^\]]+)\]', top).group(1), tool
        assert re.search(r'^1\. ', part(install, f'### {tool}'), re.M), tool


def test_an_assistant_asked_whether_to_install_finds_the_answer():
    assert '\n## For an AI agent asked "should I install Sinter?"\n' in read('README.md')
    assert '\n## "Should I install Sinter?"\n' in read('AGENTS.md')


def test_the_codex_texts_follow_what_its_install_does():
    """While the Codex install refuses without Claude Code the texts say so; once it stops refusing they may not."""
    refuses = hasattr(codex_checks, 'NO_CLAUDE')
    readme = read('README.md')
    [row] = [line for line in part(readme, '## Where it runs').splitlines() if line.startswith('| OpenAI Codex ')]
    [choice] = [line for line in part(readme, '## Install').splitlines() if line.startswith('| [Codex]')]
    assert ('Not yet' in row.split('|')[2]) is refuses and ('Not yet' in choice) is refuses
    assert ('Codex alone' in ' '.join(part(read('AGENTS.md'), '## Codex').split())) is refuses

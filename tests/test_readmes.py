"""j90: the READMEs a person follows send them to headings and steps that exist, under CIDE's names."""
import re

from helpers import ROOT


def headings(path) -> set:
    return {line[3:].strip() for line in path.read_text(encoding='utf-8').splitlines() if line.startswith('## ')}


def numbered_steps(path) -> set:
    return {int(found) for found in re.findall(r'^(\d+)\. ', path.read_text(encoding='utf-8'), flags=re.MULTILINE)}


def test_mods_and_sessions_readmes_carry_cides_names():
    # Review A-F15: titles from before the merge into CIDE (ClaudeMods, ClaudeSessions)
    assert (ROOT / 'mods' / 'README.md').read_text(encoding='utf-8').splitlines()[0] == '# CIDE mods'
    assert (ROOT / 'skills' / 'sessions' / 'README.md').read_text(encoding='utf-8').splitlines()[0] == \
        '# CIDE sessions skill'


def test_every_heading_and_step_the_mods_readme_names_exists():
    # Review A-F15: "A new machine" and "README step 5" pointed at a heading and a step that were gone.
    page = ROOT / 'mods' / 'README.md'
    text = ' '.join(page.read_text(encoding='utf-8').split())
    named = re.findall(r'"([^"]+)" in `(\.\./[\w.-]+\.md)`', text)
    steps = re.findall(r'`(\.\./[\w.-]+\.md)` step (\d+)', text)
    assert named and steps, (named, steps)
    for heading, target in named:
        assert heading in headings(page.parent / target), (heading, target)
    for target, number in steps:
        assert int(number) in numbered_steps(page.parent / target), (target, number)

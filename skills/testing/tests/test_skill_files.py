"""The testing skill's text: SKILL.md short (its description sits in every session), a file per mode, every command
the text names exists, exit codes and the node order said, nothing names a user or a machine path; every machine
installs it."""
import argparse
import json
import re
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / 'skill'
SINTER = SKILL.parents[2]
MODES = ('adopt', 'check', 'speed')
TEXTS = ['SKILL.md', *(f'{mode}.md' for mode in MODES)]


def read(name: str) -> str:
    return (SKILL / name).read_text(encoding='utf-8')


def unquoted(value: str) -> str:
    """A double-quoted frontmatter value as the text it holds (quoted so a strict YAML reader keeps the skill)."""
    return json.loads(value) if value.startswith('"') else value


def frontmatter(text: str) -> dict:
    head = text.split('---\n')[1]
    return {key: unquoted(value) for key, value in (line.split(': ', 1) for line in head.strip().splitlines())}


def test_skill_frontmatter():
    fields = frontmatter(read('SKILL.md'))
    description = fields['description']
    assert fields['name'] == 'testing' and 0 < len(description) <= 400
    assert all(word in description for word in ('role', 'adopt', 'check')), description


def test_skill_body_under_3000():
    assert len(read('SKILL.md')) <= 3000


def test_each_mode_file_exists_and_skill_names_it():
    skill = read('SKILL.md')
    for mode in MODES:
        assert (SKILL / f'{mode}.md').is_file() and f'{mode}.md' in skill, mode


# pytest, git ls-files, git add, cargo, a Rust test binary, knowledge.py: not the runner's
FOREIGN_FLAGS = {'--junitxml', '--basetemp', '--eol', '--renormalize', '--workspace', '--report-time',
                 '--warn-only', '--decisions'}


def named_words(texts) -> tuple[set, set]:
    """(commands, flags) the texts name for the runner."""
    commands, flags = set(), set()
    for text in texts:
        commands |= set(re.findall(r'testing\.py"?\s+([a-z][\w-]*)', text))  # bare or `python "<dir>/testing.py" x`
        flags |= set(re.findall(r'(?<![\w-])(--[a-z][\w-]*)', text))
    return commands, flags


def unknown_words(texts) -> tuple[set, set]:
    """Named commands that are not subcommands; named flags no subparser has."""
    import testing
    action = next(a for a in testing.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    options = {flag for parser in action.choices.values() for a in parser._actions for flag in a.option_strings}
    commands, flags = named_words(texts)
    assert commands  # a regex that finds nothing would pass every text
    return commands - set(action.choices), flags - options - FOREIGN_FLAGS


def test_texts_name_commands_that_exist():
    assert unknown_words(read(name) for name in TEXTS) == (set(), set())


def test_a_wrong_command_or_flag_is_caught_in_either_form():
    planted = ['`testing.py run --since REF`', 'python "${CLAUDE_SKILL_DIR}/testing.py" chek-map --trackd']
    assert unknown_words(planted) == ({'chek-map'}, {'--trackd'})


def test_adopt_and_check_carry_the_rule_budget_target():
    """j550 C4: adopt writes the target into new maps; check finds a map without it, adds it warn-only, then
    drops the flag."""
    adopt, check = (' '.join(read(name).split()) for name in ('adopt.md', 'check.md'))
    assert '{"name": "knowledge-budget", "beside": true,' in adopt
    assert '"command": ["{python}", "{knowledge}", "budget"]' in adopt
    assert 'a map without the `knowledge-budget` target (adopt step 2) is a finding for this role' in check
    assert 'command ending `budget --warn-only`' in check
    assert 'prints `budget: within`: drop the flag' in check


def test_no_user_name_no_machine_path():
    texts = {name: read(name) for name in TEXTS}
    for name, text in texts.items():
        assert not re.search(r'robin', text, re.IGNORECASE), name
        assert not re.search(r'\b[A-Za-z]:[\\/]|/home/|/Users/|AppData', text), name


def test_every_machine_installs_the_skill():
    paths = sorted((SINTER / 'machines').glob('*.json'))
    assert paths
    for path in paths:
        skills = json.loads(path.read_text(encoding='utf-8'))['skills']
        assert 'testing' in skills and skills.index('testing') == skills.index('backup') + 1, path.name

"""The testing skill's text: SKILL.md short (its description sits in every session), a file per mode, every command
the text names exists, exit codes and the node order said, nothing names a user or a machine path; every machine
installs it; Sinter's own map loads and leaves no tracked file unmatched."""
import argparse
import io
import json
import re
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / 'skill'
SINTER = SKILL.parents[2]
MODES = ('adopt', 'check')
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


# pytest, git ls-files, git add, cargo, a Rust test binary: not the runner's
FOREIGN_FLAGS = {'--junitxml', '--basetemp', '--eol', '--renormalize', '--workspace', '--report-time'}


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


ROUTES = [('mods/sinter-extension/tsconfig.json', 'build'),  # build.test.mts copies it into its tree
          ('skills/sessions/docs/x.md', 'root'),  # tests/test_third_party.py: rglob('*.md') over skills/
          ('skills/sessions/tests/x.py', 'sessions'),
          ('mods/coordinator/hooks/board.ts', 'sessions')]  # board_contract.py reads it


def test_sinter_map_routes_outside_reads_to_their_target():
    import testing
    config = testing.load_config(SINTER)
    for path, target in ROUTES:
        assert target in testing.select(config, [path]).targets, (path, target)


def test_exit_codes_explained():
    lines = read('SKILL.md').splitlines()
    assert any(re.search(r'\b3\b', line) and 'unverified' in line and 'report' in line for line in lines)
    assert any(re.search(r'\b75\b', line) and 'held' in line for line in lines)


def test_no_user_name_no_machine_path():
    texts = {name: read(name) for name in TEXTS}
    texts['.claude/tests.json'] = (SINTER / '.claude' / 'tests.json').read_text(encoding='utf-8')
    for name, text in texts.items():
        assert not re.search(r'robin', text, re.IGNORECASE), name
        assert not re.search(r'\b[A-Za-z]:[\\/]|/home/|/Users/|AppData', text), name


def test_every_machine_installs_the_skill():
    paths = sorted((SINTER / 'machines').glob('*.json'))
    assert paths
    for path in paths:
        skills = json.loads(path.read_text(encoding='utf-8'))['skills']
        assert 'testing' in skills and skills.index('testing') == skills.index('backup') + 1, path.name


def test_sinter_map_loads_and_is_clean(monkeypatch):
    import testing
    config = testing.load_config(SINTER)
    assert config.targets and config.full.command is None  # the full tier runs every target
    monkeypatch.chdir(SINTER)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = testing.main(['check-map', '--tracked'])  # tracked only: another session's untracked file is theirs
    assert code == 0, out.getvalue() + err.getvalue()


def test_sinter_map_has_every_test_folder_and_file():
    """Explicit file lists go stale: every skill with tests has a target of its name, every node test file is in a
    command, and every file a command names exists."""
    import testing
    config = testing.load_config(SINTER)
    names = {target.name for target in config.targets}
    assert {path.parent.name for path in (SINTER / 'skills').glob('*/tests')} <= names
    argv = [element for target in config.targets for element in target.command]
    node_tests = [path.relative_to(SINTER).as_posix() for pattern in ('*.test.js', '*.test.mts')
                  for path in (SINTER / 'mods').glob(f'*/**/{pattern}') if 'node_modules' not in path.parts]
    assert node_tests and set(node_tests) <= set(argv), set(node_tests) - set(argv)
    for element in argv:
        if '/' in element and not element.startswith(('{', '-')):
            assert (SINTER / element).exists(), element


def test_skill_names_the_node_order():
    text = read('SKILL.md')
    order = [text.index('SINTER_NODE'), text.index('`node` on PATH'), text.index('VS Code')]
    assert order == sorted(order)
    assert 'ELECTRON_RUN_AS_NODE=1' in text and 'SINTER_TESTS_NOW' in text


def test_shared_guide_keeps_gate_scope_and_test_map():
    adopt = ' '.join(read('adopt.md').split())
    check = ' '.join(read('check.md').split())
    for mode in (adopt, check):
        assert 'CLAUDE.md' in mode and 'AGENTS.md only for an intact, owner-approved new-project pair' in mode
        assert 'original setup' in mode and 'pause guide edits' in mode
    assert '`Done means` and `How work is checked`' in adopt and 'reason in the same guide' in adopt
    assert 'Guide edits require owner approval' in adopt and '`.claude/tests.json`' in adopt
    assert 'testing rule still governs gate exceptions' in adopt

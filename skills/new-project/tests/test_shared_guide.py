"""Local new-project opt-in. The chat pack and unselected scaffolds retain their defaults."""
import re
from pathlib import Path

from test_agents_line import agents_line

SKILL = Path(__file__).resolve().parents[1] / 'skill'


def read(name):
    return (SKILL / name).read_text(encoding='utf-8')


def test_shared_guide_is_explicit_and_never_an_upgrade():
    entry = read('SKILL.md')
    assert entry.index('shared-guide.md') < entry.index('Resume check:') < entry.index('1. **Scaffold**')
    assert 'default remains the existing CLAUDE.md template' in entry
    assert 'owner explicitly chooses shared instructions for a new, empty project' in entry
    assert 'Include both files in the survey approval' in entry
    assert 'Never infer it from an import' in entry
    assert 'only for an explicitly approved pair' in read('design-phase.md')
    policy = ' '.join(read('shared-guide.md').split())
    for phrase in ("owner's explicit request", 'new, empty project', 'A nonempty folder',
                   'Create each file exclusively', 'An upgrade leaves all projects alone',
                   'Never reconstruct missing files', 'A matching filename or import alone proves nothing',
                   'preserves managed blocks byte for byte', 'Never reset the project'):
        assert phrase in policy, phrase


def test_exact_import_precedes_all_managed_writers():
    shared, wrapper = re.findall(r'^```markdown\n(.*?)^```$', read('shared-guide.md'), re.M | re.S)
    assert wrapper == '@AGENTS.md\n\n<!-- design-system:begin -->\n<!-- design-system:end -->\n'
    # j508 D8: the role line, exactly AGENTS_LINE, is the one deliberate `$HOME` path: checked without it
    role_lines = [line for line in shared.splitlines() if line.startswith('Before acting for a project role run ')]
    assert role_lines == [agents_line()]
    checked = shared.replace(role_lines[0], '')
    for reserved in ('@', 'CLAUDE.md', 'Confidential paths', '## Private paths', '## Privacy mode',
                     '## Decisions: autonomous project', '<!-- design-system:', '~/', '$HOME'):
        assert reserved not in checked, reserved
    assert shared.startswith('# <code name>\n')
    assert re.findall('^## .*$', shared, re.M) == ['## What it is', '## Names', '## How work is checked',
                                                  '## Done means', '## Architecture rules', '## Areas']
    for item in ('grants no permissions', 'active writer', 'suite-wide guard', 'by pathspec',
                 'Targeted tests', 'Full tests', 'unverified', '.claude/rules/areas/'):
        assert item in shared
    assert len(shared.encode()) + len(wrapper.encode()) < 32768


def test_shared_prose_does_not_relocate_project_state():
    policy = ' '.join(read('shared-guide.md').split())
    for mark in ('the normal licence checks', '.claude/tests.json', 'privacy question', 'knowledge core',
                 'CLAUDE.md slots and hashes', 'each by pathspec', 'Pause a conflicting writer',
                 'Use the ordinary setup for confidential or local-only design material'):
        assert mark in policy, mark
    assert 'beyond reading them' in read('adopt.md')


def test_paired_destinations_are_explicit_in_the_steps_that_write_them():
    skill = ' '.join(read('SKILL.md').split())
    phase = ' '.join(read('design-phase.md').split())
    scaffold = skill.split('1. **Scaffold**')[1].split('2. **Project design document:**')[0]
    assert 'replace only the CLAUDE.md template with both blocks' in scaffold
    assert 'A pair has no confidential-paths line' in scaffold
    assert 'Project guide (AGENTS.md for a pair, otherwise CLAUDE.md) "What it is" and `## Names`' in phase
    commit = phase.split('7. Commit by pathspec, each path named:')[1].split('## Resume')[0]
    assert '`CLAUDE.md`, `AGENTS.md` (approved pair only)' in commit
    assert 'Stage each reviewed path explicitly' in commit
    assert 'In all other layouts leave AGENTS.md alone' in commit
    assert scaffold.index('A pair has no confidential-paths line') < scaffold.index('copied after')
    assert 'the commit including both paths for a pair' in phase
    assert 'AGENTS.md Architecture rules for a pair, otherwise CLAUDE.md Architecture rules' in phase
    plan = skill.split('8. **First plan')[1].split('10. Commit by pathspec.')[0]
    assert 'in "How work is checked" (AGENTS.md for a pair, otherwise CLAUDE.md)' in plan
    assert 'update `## Names` in that same guide' in plan
    assert 'testing adopt steps 9-10 and check step 8' in plan
    assert '`.claude/tests.json`' in plan and '`sessions.py privacy scan`' in plan
    assert 'include each changed guide by name' in skill


def test_pair_preserves_default_guide_shape_and_safety():
    policy = ' '.join(read('shared-guide.md').split())
    shared = re.findall(r'^```markdown\n(.*?)^```$', read('shared-guide.md'), re.M | re.S)[0]
    default = read('templates/CLAUDE.md')
    assert re.findall(r'^## .*$', default, re.M) == re.findall(r'^## .*$', shared, re.M)
    assert '@AGENTS.md' not in default
    for phrase in ('Leave machine instructions and client settings untouched', 'Before the first run',
                   'deleting or overwriting real data', 'Only one session acts for that role at a time',
                   'No walking skeleton or test map until a script exists', 'stop before editing either guide'):
        assert phrase in policy, phrase

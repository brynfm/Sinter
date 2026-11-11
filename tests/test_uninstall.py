"""cide.py uninstall: only what the install record names comes out; the before-CIDE backup's files and values go back."""
import json
from datetime import datetime

from helpers import World
from cidelib import plan

FIRST = datetime(2026, 10, 15, 9, 30, 0)
SECOND = datetime(2026, 10, 16, 9, 30, 0)
LATER = datetime(2026, 10, 17, 9, 30, 0)
HOOK = {'type': 'command', 'command': 'python "{claude}/hooks/h.py"'}


def tree(world) -> dict:
    """Every file and folder under the config dir but cide/ (CIDE's backups stay) and settings.json (read as JSON)."""
    out = {}
    for path in sorted(world.claude.rglob('*')):
        rel = path.relative_to(world.claude).as_posix()
        if rel == 'cide' or rel.startswith('cide/') or rel == 'settings.json':
            continue
        out[rel] = path.read_bytes() if path.is_file() else 'folder'
    return out


def cide_with_a_skill(world):
    world.cide_file('skills/s/skill/SKILL.md', 'S')
    world.cide_file('skills/s/skill/a.py', 'A')
    world.cide_file('hooks/h.py', 'H')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']})
    world.shared({'env': {'A': '1'}, 'model': 'cide', 'hooks': {'SessionStart': [{'hooks': [HOOK]}]},
                  'enabledPlugins': {'p@m': True}})


def a_users_own_machine(world):
    world.live_file('CLAUDE.md', '# Mine\n\nMy own rules.\n')
    world.live_file('skills/mine/SKILL.md', 'M')
    world.settings({'env': {'B': 'theirs'}, 'model': 'mine'})


def test_uninstall_after_two_applies_leaves_the_machine_as_it_was(tmp_path):
    world = World(tmp_path)
    a_users_own_machine(world)
    start, start_settings = tree(world), world.settings()
    cide_with_a_skill(world)
    code, out = world.run('install', '--machine', 'home', '--apply', '--discard', 'CLAUDE.md',
                          '--discard', 'settings:model', now=FIRST)
    assert code == 0, out
    world.cide_file('skills/s/skill/a.py', 'A2')
    world.shared({'env': {'A': '2'}, 'model': 'cide', 'hooks': {'SessionStart': [{'hooks': [HOOK]}]},
                  'enabledPlugins': {'p@m': True}})
    code, out = world.run('install', '--apply', now=SECOND)
    assert code == 0, out
    (world.claude / 'skills/s/__pycache__').mkdir()
    (world.claude / 'skills/s/__pycache__/a.cpython-312.pyc').write_bytes(b'cache')
    code, out = world.run('uninstall', '--apply', now=LATER)
    assert code == 0, out
    assert tree(world) == start
    assert world.settings() == start_settings
    assert not plan.record_path(world.claude).exists()
    assert 'claude plugin uninstall p@m' in out
    assert (world.claude / 'cide' / 'backup').is_dir()  # the backups stay: the person's own copies


def test_uninstall_keeps_and_names_what_was_changed_since_install(tmp_path):
    world = World(tmp_path)
    cide_with_a_skill(world)
    assert world.run('install', '--machine', 'home', '--apply', now=FIRST)[0] == 0
    world.live_file('skills/s/a.py', 'my change')
    world.live_file('skills/s/notes.txt', 'mine, never installed')
    world.settings({**world.settings(), 'env': {'A': 'my value'}})
    code, out = world.run('uninstall', '--apply', now=LATER)
    assert code == 0, out
    assert world.live_bytes('skills/s/a.py') == b'my change'
    assert world.live_bytes('skills/s/notes.txt') == b'mine, never installed'
    assert world.live_bytes('skills/s/SKILL.md') is None and world.live_bytes('CLAUDE.md') is None
    assert 'kept     skills/s/a.py' in out and 'kept     settings:env.A' in out
    assert world.settings() == {'env': {'A': 'my value'}}


def test_uninstall_without_apply_writes_nothing(tmp_path):
    world = World(tmp_path)
    cide_with_a_skill(world)
    assert world.run('install', '--machine', 'home', '--apply', now=FIRST)[0] == 0
    before, settings = tree(world), world.settings()
    code, out = world.run('uninstall', now=LATER)
    assert code == 0, out
    assert 'remove   skills/s/SKILL.md' in out and 'cide.py uninstall --apply' in out
    assert tree(world) == before and world.settings() == settings and plan.record_path(world.claude).exists()


def test_uninstall_with_no_install_here_says_so(tmp_path):
    world = World(tmp_path)
    code, out = world.run('uninstall', now=LATER)
    assert code == 1 and 'not installed' in out


def test_uninstall_restores_from_the_before_cide_backup_not_a_later_one(tmp_path):
    world = World(tmp_path)
    a_users_own_machine(world)
    cide_with_a_skill(world)
    assert world.run('install', '--machine', 'home', '--apply', '--discard', 'CLAUDE.md', '--discard',
                     'settings:model', now=FIRST)[0] == 0
    world.cide_file('rules/one.md', '# One\n\nNewer.\n')  # the second apply backs up CIDE's own first CLAUDE.md
    assert world.run('install', '--apply', now=SECOND)[0] == 0
    assert world.run('uninstall', '--apply', now=LATER)[0] == 0
    assert world.live_bytes('CLAUDE.md') == b'# Mine\n\nMy own rules.\n'
    assert json.loads((world.claude / 'settings.json').read_text(encoding='utf-8'))['model'] == 'mine'

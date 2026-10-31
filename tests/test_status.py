import os
import shutil
import subprocess
import sys
from datetime import datetime

from helpers import ROOT, World

NOW = datetime(2026, 10, 15, 9, 30, 0)


def installed(world, files=None):
    for name, text in (files or {'SKILL.md': 'S'}).items():
        world.cide_file(f'skills/s/skill/{name}', text)
    world.machine({'root': 'C:/Dev', 'python': 'python', 'skills': ['s'], 'rules': ['one']})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0


def test_a_clean_machine_says_so_and_brief_says_nothing(tmp_path):
    world = World(tmp_path)
    installed(world)
    assert world.run('status')[1].strip() == 'This machine matches CIDE.'
    assert world.run('status', '--brief') == (0, '')


def test_each_list_gets_its_items(tmp_path):
    world = World(tmp_path)
    installed(world, {'SKILL.md': 'S', 'a.py': 'A', 'b.py': 'B', 'c.py': 'C', 'd.py': 'D'})
    world.live_file('skills/s/a.py', 'mine')                 # edited here
    world.cide_file('skills/s/skill/b.py', 'B2')             # newer in CIDE
    world.live_file('skills/s/c.py', 'mine')
    world.cide_file('skills/s/skill/c.py', 'C2')             # both
    (world.claude / 'skills/s/d.py').unlink()                # missing
    world.live_file('skills/other/SKILL.md', 'O')            # unknown skill
    world.live_file('skills/s/extra.txt', 'x')               # unknown file inside a managed skill
    world.live_file('hooks/mine.sh', 'x')                    # unknown hook script
    world.live_file('hooks/compact-handoff.log', 'log')      # not a script: ignored
    world.live_file('agents/mine.md', 'x')                   # unknown agent definition
    world.live_file('agents/notes.txt', 'x')                 # not a definition: ignored
    world.live_file('skills/synced/x/SKILL.md', 'x')         # unmanaged
    out = world.run('status', python_ok=False)[1]
    for expected in ('edited here, not in CIDE', 'skills/s/a.py', 'newer in CIDE, not installed', 'skills/s/b.py',
                     'changed on both sides', 'skills/s/c.py', 'recorded but missing here', 'skills/s/d.py',
                     'here but unknown to CIDE', 'skills/other', 'skills/s/extra.txt', 'hooks/mine.sh',
                     'agents/mine.md', '"python" does not run Python here'):
        assert expected in out
    assert 'compact-handoff.log' not in out and 'synced' not in out and 'notes.txt' not in out


def test_keep_local_quietens_status(tmp_path):
    world = World(tmp_path)
    installed(world)
    world.live_file('skills/engineering/x/SKILL.md', 'x')
    world.run('keep-local', 'skills/engineering')
    assert world.run('status', '--brief') == (0, '')


def test_brief_is_one_line_of_counts(tmp_path):
    world = World(tmp_path)
    installed(world, {'SKILL.md': 'S', 'a.py': 'A'})
    world.live_file('skills/s/a.py', 'mine')
    world.live_file('skills/other/SKILL.md', 'O')
    assert world.run('status', '--brief')[1].strip() == \
        'CIDE: 1 edited here, not in CIDE; 1 here but unknown to CIDE. Run: cide.py status'


def test_brief_never_fails_aloud(tmp_path):
    world = World(tmp_path)
    world.live_file('cide/installed.json', '{broken')
    assert world.run('status', '--brief') == (0, '')


def test_not_installed_says_how_to_start(tmp_path):
    assert 'install --machine NAME' in World(tmp_path).run('status')[1]


def test_the_notice_hook_prints_brief_and_nothing_when_clean(tmp_path):
    world = World(tmp_path)
    # The hook runs the installed copy of cidelib: the fake CIDE folder needs the real one at install.
    shutil.copytree(ROOT / 'cidelib', world.cide / 'cidelib', ignore=shutil.ignore_patterns('__pycache__'))
    installed(world)
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(world.claude), 'USERPROFILE': str(world.home), 'HOME': str(world.home)}
    hook = ROOT / 'hooks' / 'cide-notice.py'
    done = subprocess.run([sys.executable, str(hook)], input=b'{}', capture_output=True, env=env, timeout=30)
    assert done.returncode == 0 and done.stdout == b''
    world.live_file('skills/other/SKILL.md', 'O')
    done = subprocess.run([sys.executable, str(hook)], input=b'{}', capture_output=True, env=env, timeout=30)
    assert done.stdout.decode().startswith('CIDE: 1 here but unknown to CIDE')


def test_the_notice_hook_runs_nothing_from_the_cide_folder(tmp_path):
    """Security unit 6 F3: sandboxed Bash may write <cide>; the hook runs outside the sandbox."""
    world = World(tmp_path)
    shutil.copytree(ROOT / 'cidelib', world.cide / 'cidelib', ignore=shutil.ignore_patterns('__pycache__'))
    installed(world)
    assert (world.claude / 'cide/notice/cidelib/notice.py').is_file()
    marker = tmp_path / 'ran.txt'
    payload = f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n"
    for planted in ('cide.py', 'cidelib/__init__.py', 'cidelib/notice.py', 'cidelib/status.py', 'cidelib/config.py',
                    'json.py', 're.py', 'hashlib.py'):
        (world.cide / planted).write_text(payload, encoding='utf-8')
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(world.claude), 'USERPROFILE': str(world.home), 'HOME': str(world.home)}
    done = subprocess.run([sys.executable, str(ROOT / 'hooks' / 'cide-notice.py')], input=b'{}', capture_output=True,
                          env=env, cwd=world.cide, timeout=30)
    assert not marker.exists()
    assert done.stdout.decode().startswith('CIDE: ')  # planted files count as newer in CIDE: the check still ran


def test_the_notice_hook_prints_nothing_before_the_copy_exists(tmp_path):
    world = World(tmp_path)
    installed(world)
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(world.claude), 'USERPROFILE': str(world.home), 'HOME': str(world.home)}
    done = subprocess.run([sys.executable, str(ROOT / 'hooks' / 'cide-notice.py')], input=b'{}', capture_output=True,
                          env=env, timeout=30)
    assert done.returncode == 0 and done.stdout == b''

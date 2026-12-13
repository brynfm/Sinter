"""j786 D1: Sinter installed for a colleague: a zip in any folder ({sinter}), their own projects folder (--root), their own
machine list (--machine-file, recorded `local`), a version without git, the marketplace-policy line."""
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, World, installer
from sinterlib import apply as applying
from sinterlib import config, plan

NOW = datetime(2026, 10, 30, 10, 0, 0)
VERSION_LINE = '1a2b3c4 2026-10-30'
posix = config.posix


@pytest.fixture(autouse=True)
def no_managed_settings(monkeypatch):
    """Review M8: no managed folders unless a test injects its own (policy_world)."""
    monkeypatch.setattr(config, 'managed_folders', lambda: [])


def test_no_test_here_reads_the_hosts_managed_settings():
    """Review M8: a host whose managed file sets strictKnownMarketplaces or sandbox.enabled would put a line first, or
    refuse; a test that needs managed settings injects its own folder."""
    assert config.managed_folders() == []


def colleague_list(world, path=None, **extra) -> Path:
    """A local machine list as the setup writes it: a repo list's shape plus `base`, no `root`. Its kind, an empty
    windows list, is written when missing: a base must name one (j493), and every key here replaces the kind's."""
    data = {'base': 'windows', 'system': 'windows', 'python': 'python', 'skills': [], 'third_party': [],
            'rules': ['one'], 'settings': {}, **extra}
    if not (world.sinter / 'machines' / 'windows.json').exists():
        world.machine({}, 'windows')
    path = path or world.sinter / 'machine.local.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')
    return path


def tree(folder: Path) -> dict:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob('*'))
            if path.is_file()}


def local_world(tmp_path, **extra):
    """A colleague's machine installed from its own list; a decoy machines/local.json shows nothing reads it."""
    world = World(tmp_path)
    world.sinter_file('rules/two.md', '# Two\n\nB.\n')
    world.machine({'rules': ['two']}, name='local')
    source = colleague_list(world, **extra)
    code, out = world.run('install', '--machine-file', str(source), '--apply', now=NOW)
    assert code == 0, out
    return world


def first_line(world, *argv) -> str:
    code, out = world.run('install', *argv)
    assert code == 0, out
    return out.splitlines()[0]


# {sinter}: the mods marketplace follows the Sinter folder (F1)

def test_a_zip_in_a_folder_with_a_space_points_the_mods_marketplace_at_itself(tmp_path):
    world = World(tmp_path, sinter_name='my github/Sinter-main')
    shutil.copyfile(ROOT / 'settings' / 'shared.json', world.sinter / 'settings' / 'shared.json')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    path = world.settings()['extraKnownMarketplaces']['sinter-mods']['source']['path']
    assert path == f'{posix(tmp_path)}/my github/Sinter-main/mods'


def test_the_zip_layout_in_a_folder_with_a_space_installs_end_to_end(tmp_path):
    """F1 and review I3, as a colleague runs it: sinter.py from an unpacked zip (no git; `pack` adds VERSION) in a folder
    with a space, into a scratch config dir that already has its own CLAUDE.md."""
    sinter = tmp_path / 'my github' / 'Sinter-main'
    sinter.mkdir(parents=True)
    shutil.copyfile(ROOT / 'sinter.py', sinter / 'sinter.py')
    shutil.copytree(ROOT / 'sinterlib', sinter / 'sinterlib', ignore=shutil.ignore_patterns('__pycache__'))
    for rel, text in (('settings/shared.json', (ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8')),
                      ('machines/home.json', json.dumps({'root': '{home}/dev', 'rules': ['one']})),
                      ('rules/one.md', '# One\n\nText.\n'), ('VERSION', VERSION_LINE + '\n')):
        (sinter / rel).parent.mkdir(parents=True, exist_ok=True)
        (sinter / rel).write_text(text, encoding='utf-8')
    claude = tmp_path / 'scratch config'
    claude.mkdir()
    (claude / 'CLAUDE.md').write_text('# My own rules\n\nKeep answers short.\n', encoding='utf-8')
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(claude), 'HOME': str(tmp_path / 'someone'),
           'USERPROFILE': str(tmp_path / 'someone')}
    env.pop('SANDBOX_RUNTIME', None)

    def run(*argv, managed=()):
        """sinter.py run as its own script, its managed folders injected first (review M8): never the host's. The zip's
        sinterlib goes first on the path, so sinter.py's own import finds the patched module."""
        boot = ('import json, runpy, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); '
                'from sinterlib import config; folders = [Path(each) for each in json.loads(sys.argv[2])]; '
                'config.managed_folders = lambda: folders; script = str(Path(sys.argv[1]) / "sinter.py"); '
                'sys.argv = [script, *sys.argv[3:]]; runpy.run_path(script, run_name="__main__")')
        done = subprocess.run([sys.executable, '-c', boot, str(sinter), json.dumps([str(each) for each in managed]),
                               *argv], capture_output=True, text=True, encoding='utf-8', env=env, timeout=60,
                              cwd=tmp_path)
        return done.returncode, done.stdout + done.stderr

    policy = tmp_path / 'policy'
    policy.mkdir()
    (policy / 'managed-settings.json').write_text(json.dumps({'strictKnownMarketplaces': []}), encoding='utf-8')
    code, out = run('install', '--machine', 'home', managed=[policy])  # the injection reaches sinter.py (review M8)
    assert code == 0 and out.startswith(f'Marketplace policy ({posix(policy)}/managed-settings.json): '), out
    code, out = run('install', '--machine', 'home')
    assert code == 0, out
    assert '  edited   CLAUDE.md (no record):' in out
    assert f'settings:extraKnownMarketplaces.sinter-mods.source.path: "{posix(sinter)}/mods"' in out
    code, out = run('install', '--machine', 'home', '--apply', '--discard', 'CLAUDE.md')
    assert code == 0, out
    record = json.loads((claude / 'sinter' / 'installed.json').read_text(encoding='utf-8'))
    assert record['commit'] == VERSION_LINE and record['sinter'] == posix(sinter)
    code, out = run('status')
    assert out.splitlines()[0] == f'Sinter version {VERSION_LINE} (from its VERSION file).', out


def test_an_existing_claude_md_shows_as_edited_with_no_record(tmp_path):
    """Review I3: a plain Claude Code install's own CLAUDE.md; the setup asks per item from this line."""
    world = World(tmp_path)
    world.live_file('CLAUDE.md', '# My own rules\n\nKeep answers short.\n')
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and '  edited   CLAUDE.md (no record):' in out and '--discard CLAUDE.md' in out
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'CLAUDE.md (no record)' in out


# --root

def test_the_plan_first_line_names_the_projects_folder_and_its_source(tmp_path):
    world = World(tmp_path)
    home = posix(world.home)
    assert first_line(world, '--machine', 'home') == (
        f'Machine "home": Sinter {posix(world.sinter)} -> {home}/.claude; projects folder {home}/dev '
        '(from machines/home.json)')
    world.machine({'rules': ['one']})
    assert first_line(world, '--machine', 'home').endswith(
        f'; projects folder {home}/dev (from the default {{home}}/dev)')


def test_a_root_that_does_not_exist_is_refused_and_nothing_is_written(tmp_path):
    world = World(tmp_path)
    code, out = world.run('install', '--machine', 'home', '--root', str(tmp_path / 'no such'), '--apply', now=NOW)
    assert code == 1 and 'does not exist' in out and f'{posix(tmp_path)}/no such' in out, out
    assert not (world.claude / 'sinter').exists() and world.live_bytes('CLAUDE.md') is None


def test_a_root_is_recorded_wins_over_the_list_and_is_kept_until_a_new_one(tmp_path):
    world = World(tmp_path)
    world.machine({'root': 'C:/Elsewhere', 'rules': ['one']})
    world.shared({'env': {'PROJECTS': '{root}'}})
    projects = tmp_path / 'github'
    projects.mkdir()
    code, out = world.run('install', '--machine', 'home', '--root', str(projects))
    assert code == 0 and out.splitlines()[0].endswith(f'; projects folder {posix(projects)} (from --root)'), out
    assert f'sinter.py install --machine home --root "{posix(projects)}" --apply' in out
    code, out = world.run('install', '--machine', 'home', '--root', str(projects), '--apply', now=NOW)
    assert code == 0, out
    assert plan.load_record(world.claude).root == posix(projects)
    assert world.settings() == {'env': {'PROJECTS': posix(projects)}}
    assert first_line(world).endswith(f'; projects folder {posix(projects)} (from the install record)')
    assert 'Nothing to write.' in world.run('install')[1]
    assert world.run('install', '--apply', now=NOW)[0] == 0
    assert plan.load_record(world.claude).root == posix(projects)
    other = tmp_path / 'work repos'
    other.mkdir()
    assert world.run('install', '--root', str(other), '--apply', now=NOW)[0] == 0
    assert plan.load_record(world.claude).root == posix(other)
    assert world.settings() == {'env': {'PROJECTS': posix(other)}}


def test_a_root_that_is_a_file_is_refused_as_not_a_folder(tmp_path):
    """Review M1: a file is no projects folder, and it does exist."""
    world = World(tmp_path)
    named = world.sinter_file('notes.txt', 'x')
    code, out = world.run('install', '--machine', 'home', '--root', str(named), '--apply', now=NOW)
    assert code == 1 and f'{posix(named.resolve())} is not a folder' in out and 'does not exist' not in out, out
    assert not (world.claude / 'sinter').exists()


def test_a_root_is_recorded_resolved_without_dots_and_in_the_folders_own_case(tmp_path):
    """Review M2: `..` and a typed drive or folder case would turn every {root} setting into a replace line."""
    world = World(tmp_path)
    projects = tmp_path / 'github'
    projects.mkdir()
    code, out = world.run('install', '--machine', 'home', '--root', str(tmp_path / 'Sinter' / '..' / 'github'),
                          '--apply', now=NOW)
    assert code == 0, out
    assert plan.load_record(world.claude).root == posix(projects.resolve())
    if sys.platform == 'win32':  # a case-blind file system: the folder's own case, whatever was typed
        assert first_line(world, '--root', str(projects).lower()).endswith(
            f'; projects folder {posix(projects.resolve())} (from --root)')


@pytest.mark.skipif(sys.platform != 'win32', reason='drive letters are Windows')
def test_a_root_on_a_mapped_drive_is_recorded_as_typed(tmp_path, monkeypatch):
    """T1a-L1: resolve() turns a mapped drive into its UNC path, a subst drive into its target; the root then differs
    from the folder named. Faked: no real mapped drive."""
    world = World(tmp_path)
    projects = tmp_path / 'github'
    projects.mkdir()
    real = Path.resolve

    def mapped(self, strict=False):
        if os.path.normcase(os.path.abspath(self)) == os.path.normcase(str(projects)):
            return Path(r'\\sinter-test-server\projects\github')
        return real(self, strict)

    monkeypatch.setattr(Path, 'resolve', mapped)
    code, out = world.run('install', '--machine', 'home', '--root', str(projects), '--apply', now=NOW)
    assert code == 0, out
    assert plan.load_record(world.claude).root == posix(projects)


def test_an_empty_root_is_refused(tmp_path):
    """Review M3: `--root ""` was taken as the working folder."""
    world = World(tmp_path)
    for empty in ('', '  '):
        code, out = world.run('install', '--machine', 'home', '--root', empty, '--apply', now=NOW)
        assert code == 1 and '--root is empty' in out, out
    assert not (world.claude / 'sinter').exists()


def test_a_record_without_a_root_keeps_its_old_shape(tmp_path):
    """Owner-unchanged: an install with no --root writes no `root` key. `before_sinter`: the first apply's backup
    folder, for uninstall (j83 review M2). `projects_folder`: the folder the install used, for the notice hook and
    doctor (j104 review M1). `storeHelper`: the store helpers' release hashes, always an object (j248 T19, F6)."""
    world = World(tmp_path)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert list(json.loads((world.claude / 'sinter' / 'installed.json').read_text(encoding='utf-8'))) == [
        'machine', 'sinter', 'commit', 'files', 'settings', 'keep_local', 'before_sinter', 'projects_folder',
        'declined_pieces', 'storeHelper']  # j387 R14: this list leaves every core piece out


# --machine-file

def test_a_machine_file_is_copied_recorded_local_and_reused(tmp_path):
    world = World(tmp_path)
    source = colleague_list(world, tmp_path / 'notes' / 'my list.json')
    code, out = world.run('install', '--machine-file', str(source))
    assert code == 0, out
    assert out.splitlines()[0].startswith(f'Machine "local" ({posix(source)}, base windows): Sinter ')
    assert f'sinter.py install --machine-file "{posix(source)}" --apply' in out
    assert not (world.claude / 'sinter').exists()
    code, out = world.run('install', '--machine-file', str(source), '--apply', now=NOW)
    assert code == 0, out
    assert (world.claude / 'sinter' / 'machine.json').read_bytes() == source.read_bytes()
    assert plan.load_record(world.claude).machine == 'local'
    assert not (world.sinter / 'machines' / 'local.json').exists()
    source.unlink()
    code, out = world.run('install')
    assert code == 0 and 'Nothing to write.' in out, out
    assert out.splitlines()[0].startswith(
        f'Machine "local" ({posix(world.claude)}/sinter/machine.json, base windows): Sinter ')


def test_reapplying_a_machine_file_shows_the_copy_and_backs_up_the_old_one(tmp_path):
    """Review M4: what adopt or --sandbox wrote into <claude>/sinter/machine.json is replaced only with a plan line, and
    the old copy goes to the apply's backup folder."""
    world = World(tmp_path)
    source = colleague_list(world)
    local = world.claude / 'sinter' / 'machine.json'
    code, out = world.run('install', '--machine-file', str(source))
    assert code == 0 and f'  add      {posix(local)} (from {posix(source)})' in out.splitlines(), out
    assert world.run('install', '--machine-file', str(source), '--apply', now=NOW)[0] == 0
    copy = json.loads(local.read_text(encoding='utf-8'))
    local.write_text(json.dumps({**copy, 'settings': {'model': 'sonnet'}}), encoding='utf-8')  # as adopt writes it
    edited = local.read_bytes()
    code, out = world.run('install', '--machine-file', str(source))
    assert code == 0 and f'  replace  {posix(local)} (from {posix(source)})' in out.splitlines(), out
    assert 'Nothing to write.' not in out
    code, out = world.run('install', '--machine-file', str(source), '--apply', now=datetime(2026, 10, 30, 11, 0, 0))
    assert code == 0 and 'Written: 1 replace' in out, out
    assert local.read_bytes() == source.read_bytes()
    assert (world.claude / 'sinter' / 'backup' / '2026-10-30_110000' / 'sinter' / 'machine.json').read_bytes() == edited
    code, out = world.run('install', '--machine-file', str(source))
    assert code == 0 and 'machine.json (from' not in out and 'Nothing to write.' in out, out


def test_a_machine_file_with_machine_is_refused(tmp_path):
    world = World(tmp_path)
    source = colleague_list(world)
    code, out = world.run('install', '--machine', 'home', '--machine-file', str(source), '--apply', now=NOW)
    assert code == 1 and '--machine-file' in out, out
    assert not (world.claude / 'sinter').exists()


def test_a_machine_file_on_a_machine_recorded_home_is_refused_and_writes_nothing(tmp_path):
    """Review I2: one yes on the owner's machine must not re-record it `local`."""
    world = World(tmp_path)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    before = tree(world.claude)
    source = colleague_list(world)
    code, out = world.run('install', '--machine-file', str(source), '--apply', now=NOW)
    assert code == 1 and 'This machine is recorded as "home"; pass that name, or none.' in out, out
    assert tree(world.claude) == before


def test_a_missing_machine_file_is_refused(tmp_path):
    world = World(tmp_path)
    code, out = world.run('install', '--machine-file', str(tmp_path / 'gone.json'), '--apply', now=NOW)
    assert code == 1 and f'{posix(tmp_path)}/gone.json' in out and 'missing' in out, out
    assert not (world.claude / 'sinter').exists()


def test_the_machine_file_defaults_to_machine_local_json_which_git_ignores(tmp_path):
    world = World(tmp_path)
    code, out = world.run('install', '--machine-file')
    assert code == 1 and f'{posix(world.sinter)}/machine.local.json' in out, out
    colleague_list(world)
    code, out = world.run('install', '--machine-file')
    assert code == 0 and out.startswith(
        f'Machine "local" ({posix(world.sinter)}/machine.local.json, base windows): '), out
    ignored = [line.strip() for line in (ROOT / '.gitignore').read_text(encoding='utf-8').splitlines()]
    assert '/machine.local.json' in ignored


def test_a_first_install_names_the_machine_file_when_there_is_one(tmp_path):
    world = World(tmp_path)
    colleague_list(world)
    code, out = world.run('install')
    assert code == 1 and 'install --machine NAME' in out and 'install --machine-file' in out, out


def test_settings_remove_drops_a_shared_setting_after_the_merge(tmp_path):
    world = World(tmp_path)
    world.shared({'autoCompactWindow': 400000, 'attribution': {'commit': '', 'pr': ''}, 'env': {'A': '1', 'B': '2'},
                  'other': {'x': 1}, 'model': 'opus'})
    source = colleague_list(world, settings={'env': {'C': '3'}},
                            settings_remove=['autoCompactWindow', 'attribution', 'env.B', 'env.C', 'other.x',
                                             'not.there'])
    context = config.load(world.sinter, world.env, 'local', machine_file=source)
    assert config.desired_settings(context) == {'env': {'A': '1'}, 'model': 'opus'}
    world.settings({'autoCompactWindow': 200000})
    code, out = world.run('install', '--machine-file', str(source), '--apply', now=NOW)
    assert code == 0, out
    assert world.settings() == {'autoCompactWindow': 200000, 'env': {'A': '1'}, 'model': 'opus'}


def test_settings_remove_of_a_key_that_is_not_there_keeps_its_empty_parent(tmp_path):
    """Review M12: a key naming nothing is passed over, so the object it passes through stays."""
    world = World(tmp_path)
    world.shared({'env': {}, 'other': {'x': 1}, 'model': 'opus'})
    source = colleague_list(world, settings_remove=['env.NOTHING', 'other.y'])
    context = config.load(world.sinter, world.env, 'local', machine_file=source)
    assert config.desired_settings(context) == {'env': {}, 'other': {'x': 1}, 'model': 'opus'}


def test_a_relative_machine_file_is_named_in_full(tmp_path, monkeypatch):
    """Review M6: the plan's first line and its `Write it:` line name the same file."""
    world = World(tmp_path)
    colleague_list(world, tmp_path / 'mine.json')
    monkeypatch.chdir(tmp_path)
    code, out = world.run('install', '--machine-file', 'mine.json')
    assert code == 0, out
    assert out.splitlines()[0].startswith(f'Machine "local" ({posix(tmp_path)}/mine.json, base windows): '), out
    assert f'--machine-file "{posix(tmp_path)}/mine.json" --apply' in out


def test_a_local_machine_whose_list_is_gone_names_the_way_back(tmp_path):
    """Review M5: the recorded copy deleted; the refusal says how to restore it."""
    world = local_world(tmp_path)
    (world.claude / 'sinter' / 'machine.json').unlink()
    code, out = world.run('install')
    assert code == 1 and f'{posix(world.claude)}/sinter/machine.json' in out, out
    assert 'restore it: install --machine-file PATH' in out, out


def test_no_repo_list_uses_the_local_list_keys():
    """Reads the real repo: `base` and `settings_remove` are a local list's; `local` is no repo list's name."""
    for path in (ROOT / 'machines').glob('*.json'):
        data = json.loads(path.read_text(encoding='utf-8'))
        assert 'base' not in data and 'settings_remove' not in data, path.name
    assert not (ROOT / 'machines' / 'local.json').exists()


# The one machine-list seam: each of its four paths on a `local` machine

def test_seam_config_load_reads_the_local_list_when_the_record_says_local(tmp_path):
    world = local_world(tmp_path)
    record = plan.load_record(world.claude)
    local = world.claude / 'sinter' / 'machine.json'
    assert config.machine_source(record, world.sinter, world.claude) == (local, 'local')
    assert config.machine_source(record, world.sinter, world.claude, tmp_path / 'x.json') == (tmp_path / 'x.json', 'local')
    assert config.machine_source(plan.Record(), world.sinter, world.claude, None, 'home') == (
        world.sinter / 'machines' / 'home.json', 'home')
    context = config.load(world.sinter, world.env, record.machine, record)
    assert context.machine_path == local and context.machine['rules'] == ['one']
    assert world.live_bytes('CLAUDE.md') == b'# One\n\nText.\n'


def test_seam_install_sandbox_on_a_local_list_writes_the_local_list(tmp_path):
    world = local_world(tmp_path)
    world.sinter_file('rules/sandbox.md', '# Sandboxed\n')
    code, out = world.run('install', '--sandbox', '--apply', now=NOW)
    assert code == 0, out
    assert json.loads((world.claude / 'sinter' / 'machine.json').read_text(encoding='utf-8'))['rules'] == ['one', 'sandbox']
    assert json.loads((world.sinter / 'machines' / 'local.json').read_text(encoding='utf-8')) == {'rules': ['two']}
    # In one command with the file: the copy takes the rule, the colleague's own file is left as it was.
    fresh = World(tmp_path / 'fresh')
    fresh.sinter_file('rules/sandbox.md', '# Sandboxed\n')
    source = colleague_list(fresh)
    written = source.read_bytes()
    code, out = fresh.run('install', '--machine-file', str(source), '--sandbox', '--apply', now=NOW)
    assert code == 0, out
    assert json.loads((fresh.claude / 'sinter' / 'machine.json').read_text(encoding='utf-8'))['rules'] == ['one', 'sandbox']
    assert source.read_bytes() == written and not (fresh.sinter / 'machines' / 'local.json').exists()


def test_seam_status_names_the_local_list_in_its_python_hint(tmp_path):
    world = local_world(tmp_path)
    out = world.run('status', python_ok=False)[1]
    assert f'set "python" in {posix(world.claude)}/sinter/machine.json' in out, out
    assert 'machines/local.json' not in out
    assert world.run('status', '--brief') == (0, '')


def test_seam_context_reuses_the_local_list_and_keeps_the_record_guard(tmp_path):
    world = local_world(tmp_path)
    code, out = world.run('install')
    assert code == 0 and 'Nothing to write.' in out, out
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and 'recorded as "local"' in out


def test_one_list_path_one_list_line_a_root_flag_and_no_git_in_config(tmp_path):
    """Review M11: one of each where every reader finds it; the root's label is display text only; status reads
    NO_GIT from config, never from the writer module."""
    world = local_world(tmp_path)
    context = config.load(world.sinter, world.env, 'local', plan.load_record(world.claude))
    assert getattr(config, 'list_path', None) is not None and not hasattr(applying, '_list_path')
    assert config.list_path(context) == world.claude / 'sinter' / 'machine.json'
    assert config.list_line(context) == f'{posix(world.claude)}/sinter/machine.json, base windows'
    assert getattr(context, 'root_from_flag', None) is False
    flagged = config.load(world.sinter, world.env, 'home', root=str(tmp_path))
    assert flagged.root_from_flag is True and flagged.root_source == '--root'
    assert getattr(config, 'NO_GIT', None) == 'no git'
    assert 'sinterlib.apply' not in (ROOT / 'sinterlib' / 'status.py').read_text(encoding='utf-8')


def test_status_names_a_local_list_and_its_base(tmp_path):
    world = local_world(tmp_path)
    assert world.run('status')[1].splitlines() == [
        f'Machine list: {posix(world.claude)}/sinter/machine.json, base windows.', 'This machine matches Sinter.']


def test_adopt_of_claude_md_on_a_local_list_is_refused(tmp_path):
    world = local_world(tmp_path)
    world.live_file('CLAUDE.md', '# One\n\nText.\n# Mine\n\nM.\n')
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 1
    assert f"local list's rules are yours: drop or add them in {posix(world.claude)}/sinter/machine.json" in out, out
    assert not (world.sinter / 'rules' / 'mine.md').exists()


def test_adopt_on_a_local_list_writes_the_local_list_never_machines_local(tmp_path):
    world = local_world(tmp_path, settings={'env': {'X': '1'}})
    local = world.claude / 'sinter' / 'machine.json'
    world.settings({**world.settings(), 'env': {'X': '2'}})
    code, out = world.run('adopt', 'settings:env.X')
    assert code == 0 and f'into {posix(local)}' in out, out
    assert json.loads(local.read_text(encoding='utf-8'))['settings'] == {'env': {'X': '2'}}
    assert json.loads((world.sinter / 'machines' / 'local.json').read_text(encoding='utf-8')) == {'rules': ['two']}


def test_adopt_of_a_shared_setting_on_a_local_list_writes_the_local_list_never_shared_json(tmp_path):
    """Review I1: shared.json is every list's, and a zip update replaces it; the local list already wins over it."""
    world = World(tmp_path)
    world.shared({'model': 'opus', 'env': {'A': '1'}})
    shared = (world.sinter / 'settings' / 'shared.json').read_bytes()
    source = colleague_list(world)
    assert world.run('install', '--machine-file', str(source), '--apply', now=NOW)[0] == 0
    world.settings({'model': 'sonnet', 'env': {'A': '2'}})
    local = world.claude / 'sinter' / 'machine.json'
    for entry in ('model', 'env.A'):
        code, out = world.run('adopt', f'settings:{entry}')
        assert code == 0 and out.strip() == f'Adopted {entry} into {posix(local)}.', out
    assert json.loads(local.read_text(encoding='utf-8'))['settings'] == {'model': 'sonnet', 'env': {'A': '2'}}
    assert (world.sinter / 'settings' / 'shared.json').read_bytes() == shared
    code, out = world.run('install')
    assert code == 0 and 'Nothing to write.' in out, out


def edited_world(tmp_path, local: bool):
    """A setting and a skill file installed, then both edited here (two EDITED items); `model` changed on both
    sides."""
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.shared({'model': 'opus'})
    if local:
        source = colleague_list(world, skills=['s'], settings={'env': {'X': '1'}})
        assert world.run('install', '--machine-file', str(source), '--apply', now=NOW)[0] == 0
    else:
        world.machine({'system': 'windows', 'root': '{home}/dev', 'python': 'python', 'skills': ['s'],
                       'third_party': [], 'rules': ['one'], 'settings': {'env': {'X': '1'}}})
        assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.settings({**world.settings(), 'env': {'X': '2'}, 'model': 'sonnet'})
    world.shared({'model': 'haiku'})
    world.live_file('skills/s/SKILL.md', 'mine')
    world.live_file('skills/mine/SKILL.md', 'M')  # their own skill: here but unknown to Sinter
    return world


def edited_hints(world) -> dict:
    """Each place an edited item's route is named: the plan, the apply's refusal, status, keep-local's refusal."""
    plan_out = world.run('install')[1]
    apply_code, apply_out = world.run('install', '--apply', now=NOW)
    status_out = world.run('status')[1]
    keep_code, keep_out = world.run('keep-local', 'skills/s/SKILL.md')
    assert apply_code == 1 and keep_code == 1, (apply_out, keep_out)
    return {'plan': next(line for line in plan_out.splitlines() if line.startswith('Edited on this machine')),
            'apply': apply_out.strip(), 'status': status_out, 'keep': keep_out.strip()}


def test_edited_hints_on_a_repo_list_keep_their_text(tmp_path):
    hints = edited_hints(edited_world(tmp_path, local=False))
    route = "--discard <id> takes Sinter's version; adopt <id> keeps this machine's."
    assert hints['plan'].startswith(f'Edited on this machine: for each, {route} --discard '), hints['plan']
    assert hints['apply'].endswith(f'. For each: {route}'), hints['apply']
    assert ('edited here, not in Sinter (2):  [keep it: sinter.py adopt <id>; drop it: sinter.py install --apply '
            '--discard <id>]') in hints['status'], hints['status']
    assert ("changed on both sides (1):  [adopt overwrites Sinter's newer version (git shows it); --discard drops "
            "this machine's]") in hints['status'], hints['status']
    assert 'here but unknown to Sinter (1):  [sinter.py adopt <path>, or sinter.py keep-local <path>]' in hints['status']
    assert hints['keep'] == ("skills/s/SKILL.md is installed by Sinter (skills/s/SKILL.md): adopt <id> keeps this "
                             "machine's version; install --apply --discard <id> takes Sinter's.")


def test_edited_hints_on_a_local_list_name_the_route_that_works(tmp_path):
    """T1a-L2: a local list adopts a setting into itself and refuses a file adopt; every hint said `adopt <id>`."""
    world = edited_world(tmp_path, local=True)
    label = posix(world.claude / 'sinter' / 'machine.json')
    hints = edited_hints(world)
    route = (f"--discard <id> takes Sinter's version; to keep this machine's: a setting, adopt <id> (into {label}); a "
             f'skill\'s file, drop the skill from "skills" in {label}.')
    assert hints['plan'].startswith(f'Edited on this machine: for each, {route} --discard '), hints['plan']
    assert hints['apply'].endswith(f'. For each: {route}'), hints['apply']
    assert (f'edited here, not in Sinter (2):  [keep it: a setting, sinter.py adopt <id> (into {label}); a skill\'s '
            f'file, drop the skill from "skills" in {label}; drop it: sinter.py install --apply --discard <id>]'
            ) in hints['status'], hints['status']
    assert (f"changed on both sides (1):  [a setting: adopt <id> keeps this machine's (into {label}); --discard "
            f"<id> takes Sinter's]") in hints['status'], hints['status']
    assert ('here but unknown to Sinter (1):  [sinter.py keep-local <path> (a local list adopts no files)]'
            in hints['status']), hints['status']
    assert hints['keep'] == (f"skills/s/SKILL.md is installed by Sinter (skills/s/SKILL.md): install --apply --discard "
                             f'<id> takes Sinter\'s, or drop "s" from "skills" in {label}.')
    assert not [where for where, text in hints.items() if 'adopt <id> keeps this machine\'s.' in text or
                'adopt overwrites' in text]


def test_adopt_claude_md_on_a_local_list_names_discard_and_a_projects_claude_md(tmp_path):
    """Final review M8: the refusal named only the rules, nothing about the edit the user wanted to keep."""
    world = local_world(tmp_path)
    world.live_file('CLAUDE.md', 'mine\n')
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 1 and 'install --apply --discard CLAUDE.md' in out and "a project's CLAUDE.md" in out, out


def test_adopt_of_a_file_on_a_local_list_is_refused_and_writes_nothing_in_sinter(tmp_path):
    """Review I1: Sinter's skills, hooks and agents are every list's, as rules/ is; each refusal names the way that
    works: --discard for Sinter's own file (or dropping its skill), keep-local for the machine's own."""
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('hooks/guard.py', 'G')
    source = colleague_list(world, skills=['s'])
    assert world.run('install', '--machine-file', str(source), '--apply', now=NOW)[0] == 0
    local = world.claude / 'sinter' / 'machine.json'
    before_sinter, before_list = tree(world.sinter), local.read_bytes()
    world.live_file('skills/s/SKILL.md', 'mine')
    world.live_file('hooks/guard.py', 'mine')
    world.live_file('skills/new/SKILL.md', 'N')
    world.live_file('skills/s/extra.md', 'E')
    world.live_file('hooks/mine.py', 'M')
    world.live_file('agents/helper.md', 'H')
    lead = "A local list adopts no files: Sinter's skills, hooks and agents are every list's."
    expected = {
        'skills/s/SKILL.md': f"install --apply --discard skills/s/SKILL.md takes Sinter's version, or drop \"s\" from "
                             f'"skills" in {posix(local)}.',
        'skills/s': f"install --apply --discard <id> (each file the plan lists) takes Sinter's version, or drop \"s\" "
                    f'from "skills" in {posix(local)}.',
        'hooks/guard.py': "install --apply --discard hooks/guard.py takes Sinter's version.",
        'skills/new': "keep-local skills/new keeps it as this machine's own.",
        'skills/s/extra.md': "keep-local skills/s/extra.md keeps it as this machine's own.",
        'hooks/mine.py': "keep-local hooks/mine.py keeps it as this machine's own.",
        'agents/helper.md': "keep-local agents/helper.md keeps it as this machine's own.",
    }
    for item, route in expected.items():
        code, out = world.run('adopt', item)
        assert code == 1 and out.strip() == f'{lead} {route}', (item, out)
    assert tree(world.sinter) == before_sinter and local.read_bytes() == before_list
    assert world.run('keep-local', 'skills/new')[0] == 0  # the route it names works


def test_adopt_on_a_repo_list_writes_sinter_as_before(tmp_path):
    """Owner-unchanged (review I1): on a repo list adopt still writes Sinter's shared files and the list."""
    world = World(tmp_path)
    world.shared({'model': 'opus'})
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('hooks/guard.py', 'G')
    world.machine({'root': '{home}/dev', 'skills': ['s'], 'rules': ['one'], 'settings': {'env': {'X': '1'}}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.settings({'model': 'sonnet', 'env': {'X': '2'}})
    assert world.run('adopt', 'settings:model')[1].strip() == 'Adopted model into settings/shared.json.'
    assert world.run('adopt', 'settings:env.X')[1].strip() == 'Adopted env.X into machines/home.json.'
    world.live_file('skills/s/SKILL.md', 'mine')
    world.live_file('hooks/guard.py', 'mine')
    world.live_file('skills/new/SKILL.md', 'N')
    for item in ('skills/s/SKILL.md', 'hooks/guard.py', 'skills/new'):
        assert world.run('adopt', item)[0] == 0, item
    assert json.loads((world.sinter / 'settings' / 'shared.json').read_text(encoding='utf-8')) == {'model': 'sonnet'}
    listed = json.loads((world.sinter / 'machines' / 'home.json').read_text(encoding='utf-8'))
    assert listed['settings'] == {'env': {'X': '2'}} and listed['skills'] == ['s', 'new']
    assert (world.sinter / 'skills/s/skill/SKILL.md').read_bytes() == b'mine'
    assert (world.sinter / 'hooks/guard.py').read_bytes() == b'mine'
    assert (world.sinter / 'skills/new/skill/SKILL.md').read_bytes() == b'N'
    assert 'Nothing to write.' in world.run('install')[1]


# Version without git

def test_a_version_file_is_recorded_where_no_git_was_and_status_shows_it(tmp_path):
    world = World(tmp_path)
    world.sinter_file('VERSION', VERSION_LINE + '\n')
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert plan.load_record(world.claude).commit == VERSION_LINE
    assert world.run('status')[1].splitlines() == [f'Sinter version {VERSION_LINE} (from its VERSION file).',
                                                   'This machine matches Sinter.']


def test_a_download_zip_with_no_version_records_no_git_and_status_says_nothing_of_it(tmp_path):
    world = World(tmp_path)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert plan.load_record(world.claude).commit == 'no git'
    assert world.run('status')[1].strip() == 'This machine matches Sinter.'


@pytest.mark.skipif(shutil.which('git') is None, reason='needs git')
def test_a_clone_records_its_commit_and_a_zip_inside_another_repo_its_version(tmp_path):
    def git(folder, *argv):
        return subprocess.run(['git', '-C', str(folder), '-c', 'user.name=Someone', '-c', 'user.email=someone@example.com',
                               *argv], capture_output=True, text=True, check=True).stdout.strip()

    clone = tmp_path / 'clone'
    clone.mkdir()
    git(clone, 'init', '-q')
    git(clone, 'commit', '-q', '--allow-empty', '-m', 'one')
    assert applying.sinter_version(clone) == git(clone, 'rev-parse', 'HEAD')
    unpacked = clone / 'vendor' / 'Sinter-main'
    unpacked.mkdir(parents=True)
    (unpacked / 'VERSION').write_text(VERSION_LINE + '\n', encoding='utf-8')
    assert applying.sinter_version(unpacked) == VERSION_LINE


# The marketplace-policy line

MODS_MARKETPLACE = {'extraKnownMarketplaces': {'sinter-mods': {'source': {'source': 'directory', 'path': '{sinter}/mods'}}}}


def policy_world(tmp_path, monkeypatch, managed: dict):
    """A Sinter whose shared settings add the mods marketplace, and `managed` as this machine's only managed folder."""
    world = World(tmp_path, sinter_name='team tools/Sinter')
    world.shared(MODS_MARKETPLACE)
    folder = tmp_path / 'managed'
    for relative, data in managed.items():
        (folder / relative).parent.mkdir(parents=True, exist_ok=True)
        (folder / relative).write_text(json.dumps(data), encoding='utf-8')
    monkeypatch.setattr(config, 'managed_folders', lambda: [folder])
    return world


def test_a_marketplace_policy_without_sinters_mods_gets_one_plan_line(tmp_path, monkeypatch):
    for case, allowed in enumerate(([], [{'source': 'github', 'repo': 'anthropics/claude-plugins-official'}])):
        world = policy_world(tmp_path / str(case), monkeypatch,
                             {'managed-settings.json': {'strictKnownMarketplaces': allowed}})
        code, out = world.run('install', '--machine', 'home')
        assert code == 0, out
        lines = [line for line in out.splitlines() if 'strictKnownMarketplaces' in line]
        assert len(lines) == 1, out
        assert f'{posix(world.sinter)}/mods' in lines[0] and 'copies path' in lines[0]


def test_a_policy_that_lists_sinters_mods_or_no_policy_says_nothing(tmp_path, monkeypatch):
    cases = ({}, {'managed-settings.json': {'permissions': {}}},
             {'managed-settings.json': {'strictKnownMarketplaces': []},
              'managed-settings.d/10-team.json': {'strictKnownMarketplaces': [
                  {'source': 'directory', 'path': str(tmp_path / '2' / 'team tools' / 'Sinter' / 'mods') + os.sep}]}})
    for case, managed in enumerate(cases):
        world = policy_world(tmp_path / str(case), monkeypatch, managed)
        code, out = world.run('install', '--machine', 'home')
        assert code == 0 and 'strictKnownMarketplaces' not in out, out


def test_no_policy_line_when_the_list_leaves_the_mods_marketplace_out(tmp_path, monkeypatch):
    """Review M13: a local list that already took the copies path is not told to take it."""
    for case, remove in enumerate((['extraKnownMarketplaces'], ['extraKnownMarketplaces.sinter-mods'])):
        world = policy_world(tmp_path / str(case), monkeypatch,
                             {'managed-settings.json': {'strictKnownMarketplaces': []}})
        source = colleague_list(world, settings_remove=remove)
        code, out = world.run('install', '--machine-file', str(source))
        assert code == 0 and 'strictKnownMarketplaces' not in out, out


# sinter.py's own text (review M9, M10)

def test_sinter_py_usage_names_the_colleague_flags():
    sinter = installer()
    assert 'install --machine-file [PATH]' in sinter.__doc__ and '--root FOLDER' in sinter.__doc__


def test_sinter_py_usage_names_every_command():
    import re
    sinter = installer()
    source = (ROOT / 'sinter.py').read_text(encoding='utf-8')
    commands = re.findall(r"sub\.add_parser\('([a-z-]+)'", source)
    assert 'clear-allow' in commands and 'admin-kit' in commands and 'account-window' in commands
    assert [name for name in commands if f'sinter.py {name}' not in sinter.__doc__] == []


def test_an_old_python_gets_one_plain_line_before_sinterlib_loads(monkeypatch, capsys):
    """Final review: on 3.9 (Apple's python3) sinterlib died at import with a TypeError (a `str | None` field). The guard
    sits above the first sinterlib import; what runs before it parses on old Pythons."""
    import ast
    import runpy
    source = (ROOT / 'sinter.py').read_text(encoding='utf-8')
    assert 'sys.version_info < (3, 10)' in source, 'no guard'
    head = source[:source.index('from sinterlib')]
    assert source.index('sys.version_info < (3, 10)') < source.index('import dataclasses')  # 3.7+ module
    ast.parse(head, feature_version=(3, 7))
    ast.parse(source, feature_version=(3, 9))  # the whole file must reach the guard on 3.9
    monkeypatch.setattr(sys, 'version_info', (3, 9, 6, 'final', 0))
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(ROOT / 'sinter.py'), run_name='sinter_guard_test')
    assert ended.value.code == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and 'Python 3.9.6' in lines[0] and '3.10' in lines[0] and 'python.org' in lines[0], lines


def test_no_code_line_holds_a_collapsed_continuation():
    """Review M9: a line break with its indent squeezed into one line (`) +                     packs...`), which a
    shell's backslash handling can leave."""
    collapsed = re.compile(r'[-+*/,(=]\s{8,}\S')
    for path in [ROOT / 'sinter.py', *sorted((ROOT / 'sinterlib').glob('*.py'))]:
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            assert not collapsed.search(line.split('#')[0]), f'{path.name}:{number}: {line.strip()}'


# A Sinter folder that is a git worktree (review M7)

def test_a_sinter_in_a_git_worktree_plans_with_a_line_and_refuses_to_apply(tmp_path):
    """An apply from a dev worktree would point the live mods marketplace at that worktree, dangling once it goes."""
    world = World(tmp_path)
    main = tmp_path / 'main'
    world.sinter_file('.git', f'gitdir: {posix(main)}/.git/worktrees/agent-1\n')
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and out.splitlines()[0] == (
        f'Sinter {posix(world.sinter)} is a git worktree of {posix(main)}: this plan is for reading; --apply runs only '
        'from the main checkout, so the live marketplace never points at a worktree.'), out
    assert any(line.startswith('Machine "home"') for line in out.splitlines())
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and out.strip() == (
        f'Sinter {posix(world.sinter)} is a git worktree of {posix(main)}: install --apply runs only from the main '
        'checkout, so the live marketplace never points at a worktree. Nothing was written.'), out
    assert not (world.claude / 'sinter').exists() and world.live_bytes('CLAUDE.md') is None
    world.sinter_file('.git', 'gitdir: ../.git/modules/Sinter\n')  # a submodule: no worktree
    assert 'git worktree' not in world.run('install', '--machine', 'home')[1]
    (world.sinter / '.git').unlink()
    (world.sinter / '.git').mkdir()  # a main checkout
    assert 'git worktree' not in world.run('install', '--machine', 'home')[1]

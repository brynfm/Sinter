"""cide.py admin-kit (j38): what an admin receives. Real git over the real mods and .gitattributes; claude is stubbed,
so the validate step's own run is a key-gate check by hand. The text's claims about the mods are held to the source."""
import hashlib
import json
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, World
import cide
from cidelib import admin_kit, process
from cidelib.config import Refusal

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')

NOW = datetime(2026, 11, 2, 9, 0, 0)
PLUGINS = ('guard', 'coordinator', 'screen-share')
# What MODS.md lists. A new process call or a network call changes what the admin approves: update MODS.md, then this.
PROCESS_CALLS = {'guard': 1, 'coordinator': 6, 'screen-share': 1}
# plugins/mods/admin, 2026-11-02: a user's mod never runs on these where the built-in guard loads.
GUARDED = ('classic.', 'prompt.compose', 'prompt.section', 'prompt.context', 'prompt.attachment', 'skill.prompt',
           'attribution.text', 'session.compact', 'settings.read', 'session.append')


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', '-c', 'user.name=Test Person', '-c', 'user.email=test@example.com',
                           '-c', 'commit.gpgsign=false', *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def repo(tmp_path) -> Path:
    folder = tmp_path / 'Team Folder' / 'CIDE'
    (folder / 'mods').mkdir(parents=True)
    shutil.copytree(ROOT / 'mods' / '.claude-plugin', folder / 'mods' / '.claude-plugin')
    for name in PLUGINS:
        shutil.copytree(ROOT / 'mods' / name, folder / 'mods' / name, ignore=shutil.ignore_patterns('node_modules'))
    (folder / 'mods' / 'guard' / 'tests').mkdir(exist_ok=True)
    (folder / 'mods' / 'guard' / 'tests' / 'planted.test.ts').write_text('test\n', encoding='utf-8')
    (folder / 'mods' / 'other').mkdir()
    (folder / 'mods' / 'other' / 'not-listed.ts').write_text('x\n', encoding='utf-8')
    shutil.copyfile(ROOT / '.gitattributes', folder / '.gitattributes')
    git(folder, 'init', '-q')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    return folder


def built(tmp_path, claude=None) -> tuple[dict, str]:
    folder = repo(tmp_path)
    sha = git(folder, 'rev-parse', 'HEAD')[:7]
    admin_kit.build(folder, tmp_path / 'out', NOW, claude)
    prefix = f'cide-admin-kit-2026-11-02-{sha}/'
    with zipfile.ZipFile(tmp_path / 'out' / f'cide-admin-kit-2026-11-02-{sha}.zip') as archive:
        assert all(name.startswith(prefix) for name in archive.namelist())
        return {name.removeprefix(prefix): archive.read(name) for name in archive.namelist()}, sha


def test_the_kit_holds_the_text_settings_and_listed_plugins_only(tmp_path):
    files, sha = built(tmp_path)
    for name in ('README.md', 'MODS.md', 'POLICY-EFFECTS.md', 'VALIDATE.txt', 'SHA256SUMS', 'VERSION',
                 'marketplace/.claude-plugin/marketplace.json', 'marketplace/guard/hooks/register.ts',
                 'marketplace/coordinator/dashboard/index.html', 'marketplace/screen-share/hooks/register.tsx'):
        assert name in files, name
    assert not [name for name in files if '/tests/' in name or '/test/' in name or '.test.' in name]
    assert not [name for name in files if name.startswith('marketplace/other/')]
    assert files['VERSION'].decode() == f'2026-11-02-{sha}\n'
    assert f'2026-11-02-{sha}' in files['README.md'].decode() and '{{' not in files['MODS.md'].decode()


def test_settings_give_the_organization_route_for_every_system(tmp_path):
    files, _ = built(tmp_path)
    for system, folder in admin_kit.FOLDERS.items():
        main = json.loads(files[f'settings/{system}/10-cide-mods.json'])
        assert main['extraKnownMarketplaces'] == {'cide-mods': {'source': {'source': 'directory', 'path': folder}}}
        assert main['enabledPlugins'] == {f'{name}@cide-mods': True for name in PLUGINS}
        assert folder.startswith(('C:\\', '/'))
        # an allowlist where none exists locks out every marketplace; dropping the built-in guard is never advised
        assert set(main) == {'extraKnownMarketplaces', 'enabledPlugins'}
        entry = json.loads(files[f'settings/{system}/allowlist-entry.json'])
        assert entry == {'strictKnownMarketplaces': [{'source': 'directory', 'path': folder}]}


def test_each_plugin_is_listed_by_a_relative_path(tmp_path):
    files, _ = built(tmp_path)
    market = json.loads(files['marketplace/.claude-plugin/marketplace.json'])
    assert all(plugin['source'].startswith('./') for plugin in market['plugins'])


def test_a_plugin_not_listed_by_a_relative_path_refuses_the_kit(tmp_path):
    folder = repo(tmp_path)
    path = folder / 'mods' / '.claude-plugin' / 'marketplace.json'
    market = json.loads(path.read_text(encoding='utf-8'))
    market['plugins'][0]['source'] = {'source': 'github', 'repo': 'someone/guard'}
    path.write_text(json.dumps(market), encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'two')
    with pytest.raises(Refusal, match='relative path'):
        admin_kit.build(folder, tmp_path / 'out', NOW, None)


def test_sums_cover_every_other_file(tmp_path):
    files, _ = built(tmp_path)
    lines = files['SHA256SUMS'].decode().splitlines()
    named = {}
    for line in lines:
        digest, name = line.split('  ', 1)
        named[name] = digest
    assert set(named) == set(files) - {'SHA256SUMS'}
    assert all(hashlib.sha256(files[name]).hexdigest() == digest for name, digest in named.items())


def test_refused_while_a_shipped_path_is_changed_and_inside_the_clone(tmp_path):
    folder = repo(tmp_path)
    with pytest.raises(Refusal, match='inside the CIDE folder'):
        admin_kit.build(folder, folder / 'out', NOW, None)
    (folder / 'mods' / 'guard' / 'hooks' / 'register.ts').write_text('changed\n', encoding='utf-8')
    with pytest.raises(Refusal, match='uncommitted'):
        admin_kit.build(folder, tmp_path / 'out', NOW, None)


def test_no_claude_says_how_to_validate(tmp_path):
    files, _ = built(tmp_path)
    assert 'claude plugin validate marketplace' in files['VALIDATE.txt'].decode()


def test_a_failed_validation_refuses_the_kit_and_a_passed_one_is_scrubbed(tmp_path, monkeypatch):
    seen = []

    def passes(claude, target, cwd):
        seen.append(target)
        return process.Ran(0, f'Validating {target}\nValidation passed\n', '')

    monkeypatch.setattr(admin_kit, '_run_validate', passes)
    files, _ = built(tmp_path, claude='claude')
    text = files['VALIDATE.txt'].decode()
    assert len(seen) == 1 + len(PLUGINS) and 'Validation passed' in text
    assert str(tmp_path) not in text and 'Validating marketplace' in text

    monkeypatch.setattr(admin_kit, '_run_validate', lambda claude, target, cwd: process.Ran(1, 'Validation failed', ''))
    second = tmp_path / 'second'
    second.mkdir()
    with pytest.raises(Refusal, match='validate failed'):
        built(second, claude='claude')
    assert not (second / 'out').exists()


def mod_source(name: str) -> str:
    return ''.join(path.read_text(encoding='utf-8') for path in sorted((ROOT / 'mods' / name / 'hooks').glob('*.ts*'))
                   if '.test.' not in path.name)


def test_no_mod_hooks_an_event_the_built_in_guard_passes_over():
    # POLICY-EFFECTS.md tells the admin the kit is unneeded where only that guard applies.
    for name in PLUGINS:
        source = mod_source(name)
        for event in GUARDED:
            assert not re.search(rf"['\"]{re.escape(event)}", source), (name, event)


def test_the_text_lists_each_process_call_and_no_mod_uses_the_network():
    for name, count in PROCESS_CALLS.items():
        source = mod_source(name)
        assert len(re.findall(r'\$\.process\.run\(', source)) == count, name
        assert '$.http' not in source and not re.search(r'\bfetch\(', source), name


def test_the_text_names_what_an_admin_must_weigh():
    readme = (admin_kit.TEXT / 'README.md').read_text(encoding='utf-8')
    mods = (admin_kit.TEXT / 'MODS.md').read_text(encoding='utf-8')
    assert 'sessions.py' in readme and 'can submit a prompt' in readme and 'fonts from Google' in readme and '`gh`' in readme
    assert 'cleanupPeriodDays' in mods and 'toast.ps1' in mods
    assert (ROOT / 'mods' / 'coordinator' / 'scripts' / 'toast.ps1').is_file()
    assert 'fonts.googleapis.com' in (ROOT / 'mods' / 'coordinator' / 'dashboard' / 'index.html').read_text(
        encoding='utf-8')
    for name in PLUGINS:
        assert f'## {name}' in mods and f'`{name}`' in readme


def test_the_command_runs_through_cide_py(tmp_path, capsys, monkeypatch):
    folder = repo(tmp_path)
    monkeypatch.setattr(admin_kit, 'find_claude', lambda: None)
    code = cide.main(['admin-kit', '--out', str(tmp_path / 'given')], env=World(tmp_path / 'w').env, cide_dir=folder,
                     now=NOW)
    assert code == 0
    assert list((tmp_path / 'given').glob('cide-admin-kit-*.zip'))
    assert 'NOT validated' in capsys.readouterr().out

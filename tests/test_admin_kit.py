"""sinter.py admin-kit (j38): what an admin receives. Real git over the real mods and .gitattributes; claude is stubbed,
so the validate step's own run is a key-gate check by hand. The text's claims about the mods are held to the source."""
# testing-select: reads mods/coordinator/**/*, mods/guard/**/*
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, World, installer
from sinterlib import admin_kit, placeholders, process
from sinterlib.config import Refusal

sinter = installer()
pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')

NOW = datetime(2026, 11, 2, 9, 0, 0)
BUILT = []  # the repository each test takes a copy of, its objects in one pack
PLUGINS = ('guard', 'coordinator')
# What MODS.md lists. A new process call or a network call changes what the admin approves: update MODS.md, then this.
PROCESS_CALLS = {'guard': 2, 'coordinator': 7}
# plugins/mods/admin, 2026-11-02: a user's mod never runs on these where the built-in guard loads.
GUARDED = ('classic.', 'prompt.compose', 'prompt.section', 'prompt.context', 'prompt.attachment', 'skill.prompt',
           'attribution.text', 'session.compact', 'settings.read', 'session.append')


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', '-c', 'user.name=Test Person', '-c', 'user.email=test@example.com',
                           '-c', 'commit.gpgsign=false', *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture(scope='module', autouse=True)
def built_once(tmp_path_factory):
    BUILT.append(build_repo(tmp_path_factory.mktemp('built') / 'Sinter'))
    yield
    BUILT.clear()


def build_repo(folder: Path) -> Path:
    (folder / 'mods').mkdir(parents=True)
    shutil.copytree(ROOT / 'mods' / '.claude-plugin', folder / 'mods' / '.claude-plugin')
    for name in PLUGINS:
        shutil.copytree(ROOT / 'mods' / name, folder / 'mods' / name, ignore=shutil.ignore_patterns('node_modules'))
    (folder / 'mods' / 'guard' / 'tests').mkdir(exist_ok=True)
    (folder / 'mods' / 'guard' / 'tests' / 'planted.test.ts').write_text('test\n', encoding='utf-8')
    (folder / 'mods' / 'other').mkdir()
    (folder / 'mods' / 'other' / 'not-listed.ts').write_text('x\n', encoding='utf-8')
    shutil.copyfile(ROOT / '.gitattributes', folder / '.gitattributes')
    (folder / 'machines').mkdir()
    shutil.copyfile(ROOT / admin_kit.DENY_SOURCE, folder / admin_kit.DENY_SOURCE)
    git(folder, 'init', '-q')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    git(folder, 'repack', '-adq')
    return folder


def repo(tmp_path) -> Path:
    return shutil.copytree(BUILT[0], tmp_path / 'Team Folder' / 'Sinter')


def built(tmp_path, claude=None) -> tuple[dict, str]:
    folder = repo(tmp_path)
    sha = git(folder, 'rev-parse', 'HEAD')[:7]
    admin_kit.build(folder, tmp_path / 'out', NOW, claude)
    prefix = f'sinter-admin-kit-2026-11-02-{sha}/'
    with zipfile.ZipFile(tmp_path / 'out' / f'sinter-admin-kit-2026-11-02-{sha}.zip') as archive:
        assert all(name.startswith(prefix) for name in archive.namelist())
        return {name.removeprefix(prefix): archive.read(name) for name in archive.namelist()}, sha


def test_the_kit_holds_the_text_settings_and_listed_plugins_only(tmp_path):
    files, sha = built(tmp_path)
    for name in ('README.md', 'REQUESTER.md', 'MODS.md', 'POLICY-EFFECTS.md', 'CALLS.txt', 'VALIDATE.txt', 'SHA256SUMS', 'VERSION',
                 'marketplace/.claude-plugin/marketplace.json', 'marketplace/guard/hooks/register.ts',
                 'marketplace/coordinator/dashboard/index.html'):
        assert name in files, name
    assert not [name for name in files if '/tests/' in name or '/test/' in name or '.test.' in name]
    assert not [name for name in files if name.startswith('marketplace/other/')]
    assert files['VERSION'].decode() == f'2026-11-02-{sha}\n'
    assert f'2026-11-02-{sha}' in files['README.md'].decode() and '{{' not in files['MODS.md'].decode()


def test_settings_give_the_organization_route_for_every_system(tmp_path):
    files, _ = built(tmp_path)
    for system, folder in admin_kit.FOLDERS.items():
        main = json.loads(files[f'settings/{system}/10-sinter-mods.json'])
        assert main['extraKnownMarketplaces'] == {'sinter-mods': {'source': {'source': 'directory', 'path': folder}}}
        assert main['enabledPlugins'] == {f'{name}@sinter-mods': True for name in PLUGINS}
        assert folder.startswith(('C:\\', '/'))
        # an allowlist where none exists locks out every marketplace; dropping the built-in guard is never advised
        assert set(main) == {'extraKnownMarketplaces', 'enabledPlugins'}
        entry = json.loads(files[f'settings/{system}/allowlist-entry.json'])
        assert entry == {'strictKnownMarketplaces': [{'source': 'directory', 'path': folder}]}
        rules = json.loads(files[f'settings/{system}/permissions.json'])['permissions']
        assert 'Read(~/.claude/.credentials.json)' in rules['deny'] and 'mcp__coordinator__sessions' in rules['allow']
        # j277 T18 (review I1): Pi's private run folder at this system's default place, expanded for the kit
        assert f'Read({admin_kit.PI_STATE_DEFAULTS[system]}/private/**)' in rules['deny'], system
        assert not [rule for rule in rules['deny'] if '{pi_state_rule}' in rule]
        python = 'python' if system == 'windows' else 'python3'
        assert f'Bash({python} ~/.claude/skills/testing/testing.py *)' in rules['allow']


def test_each_plugin_is_listed_by_a_relative_path(tmp_path):
    files, _ = built(tmp_path)
    market = json.loads(files['marketplace/.claude-plugin/marketplace.json'])
    assert all(plugin['source'].startswith('./') for plugin in market['plugins'])
    assert [plugin['name'] for plugin in market['plugins']] == list(PLUGINS)  # a parked mod is never in the kit


def test_a_parked_mod_stays_listed_for_machines_moving_from_the_old_marketplace():
    # migrate_plugins installs every plugin the old marketplace had: an unlisted one would stop the whole move
    market = json.loads((ROOT / 'mods' / '.claude-plugin' / 'marketplace.json').read_text(encoding='utf-8'))
    assert {*PLUGINS, *admin_kit.PARKED} == {plugin['name'] for plugin in market['plugins']}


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
    with pytest.raises(Refusal, match='inside the Sinter folder'):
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
        return process.Ran(0, f'Validating {str(target).upper()}\n{target.as_posix()}\nValidation passed\n', '')

    monkeypatch.setattr(admin_kit, '_run_validate', passes)
    files, _ = built(tmp_path, claude='claude')
    text = files['VALIDATE.txt'].decode()
    assert len(seen) == 1 + len(PLUGINS) and 'Validation passed' in text
    assert tempfile.gettempdir().lower() not in text.lower() and 'Validating marketplace' in text

    monkeypatch.setattr(admin_kit, '_run_validate', lambda claude, target, cwd: process.Ran(1, 'Validation failed', ''))
    second = tmp_path / 'second'
    second.mkdir()
    with pytest.raises(Refusal, match='validate failed'):
        built(second, claude='claude')
    assert not (second / 'out').exists()


def test_a_claude_that_gives_no_verdict_leaves_the_kit_marked_not_run(tmp_path, monkeypatch):
    monkeypatch.setattr(admin_kit, '_run_validate', lambda claude, target, cwd: process.Ran(1, 'unknown command', ''))
    files, _ = built(tmp_path, claude='claude')
    assert files['VALIDATE.txt'].startswith(b'Not run')


def test_calls_list_what_the_validator_cuts_short(tmp_path):
    files, _ = built(tmp_path)
    calls = files['CALLS.txt'].decode()
    assert '$.prompt.submit' in calls and '$.session.send' in calls and '$.tool.register' in calls
    assert '$.http' not in calls


def test_an_out_folder_that_is_a_file_refuses(tmp_path):
    folder = repo(tmp_path)
    (tmp_path / 'taken').write_text('x', encoding='utf-8')
    with pytest.raises(Refusal, match='could not be written'):
        admin_kit.build(folder, tmp_path / 'taken', NOW, None)


def test_clear_allow_plans_then_backs_up_and_keeps_the_machine_list_and_all_else(tmp_path, capsys):
    world = World(tmp_path)
    world.machine({'system': 'windows', 'root': '{home}/dev', 'python': 'python', 'skills': [], 'third_party': [],
                   'rules': ['one'], 'settings': {'permissions': {'allow': ['Keep(this)']}}})

    def run(*args):
        return sinter.main(list(args), env=world.env, sinter_dir=world.sinter, now=NOW)

    assert run('install', '--machine', 'home', '--apply') == 0
    path = world.claude / 'settings.json'
    live = json.loads(path.read_text(encoding='utf-8'))
    live['permissions']['allow'] = ['Keep(this)', 'Bash(rm *)', 'Bash(curl *)']
    live['permissions']['deny'] = ['Read(x)']
    live['model'] = 'opus'
    before = json.dumps(live, indent=2)
    path.write_text(before, encoding='utf-8')
    capsys.readouterr()
    assert run('clear-allow') == 0
    assert 'Would remove 2 of 3' in capsys.readouterr().out and path.read_text(encoding='utf-8') == before
    assert run('clear-allow', '--apply') == 0
    after = json.loads(path.read_text(encoding='utf-8'))
    assert after['permissions'] == {'allow': ['Keep(this)'], 'deny': ['Read(x)']} and after['model'] == 'opus'
    backup = world.claude / 'settings.json.allow-backup-20261102-090000'
    assert backup.read_text(encoding='utf-8') == before
    live['permissions']['allow'] = ['Keep(this)', 'Other(x)']
    path.write_text(json.dumps(live), encoding='utf-8')
    assert run('clear-allow', '--apply') != 0  # never over an earlier backup
    assert backup.read_text(encoding='utf-8') == before and 'Other(x)' in path.read_text(encoding='utf-8')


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


def test_coordinator_note_reminder_pins_the_calling_project_and_session():
    mods = (admin_kit.TEXT / 'MODS.md').read_text(encoding='utf-8')
    assert '`sessions.py here --json`' in mods and 'unread note count' in mods
    register = (ROOT / 'mods/coordinator/hooks/register.ts').read_text(encoding='utf-8')
    call = ("$.process.run([python(), await sessionsScript($), 'here', '--json'], { "
            "cwd: root, env: { CLAUDE_CODE_SESSION_ID: id, CLAUDE_PID: live.pid, SINTER_CALLER: 'mod' }, timeoutMs: 3_000, })")
    assert ' '.join(register.split()).count(call) == 1


def test_only_the_named_hosts_are_addressed_in_the_mods():
    allowed = {'www.w3.org'}  # D-F16: the board's font is local, no font service
    for name in PLUGINS:
        for path in (ROOT / 'mods' / name).rglob('*'):
            if path.is_file() and not {'tests', 'test', 'node_modules'} & set(path.parts) and path.suffix in (
                    '.ts', '.tsx', '.js', '.html', '.css', '.ps1', '.json'):
                hosts = re.findall(r'https?://([\w.-]+)', path.read_text(encoding='utf-8', errors='replace'))
                assert not set(hosts) - allowed, path


def test_the_text_names_what_an_admin_must_weigh():
    readme = (admin_kit.TEXT / 'README.md').read_text(encoding='utf-8')
    mods = (admin_kit.TEXT / 'MODS.md').read_text(encoding='utf-8')
    assert 'sessions.py' in readme and 'can submit a prompt' in readme and '`gh`' in readme
    assert 'Google' not in readme and 'googleapis' not in mods
    # D-F16, review M4: the font fallback as it is: installed, bundled where the page can read it, system; no network.
    for text in (readme, mods):
        assert 'installed JetBrains Mono' in text and 'system monospace font' in text
        assert 'loads nothing from the internet' in text
    assert 'side bar' in mods
    assert 'cleanupPeriodDays' in mods and 'toast.ps1' in mods
    assert (ROOT / 'mods' / 'coordinator' / 'scripts' / 'toast.ps1').is_file()
    assert 'https://' not in (ROOT / 'mods' / 'coordinator' / 'dashboard' / 'index.html').read_text(encoding='utf-8')
    for name in PLUGINS:
        assert f'## {name}' in mods and f'`{name}`' in readme


def test_the_command_runs_through_sinter_py(tmp_path, capsys, monkeypatch):
    folder = repo(tmp_path)
    monkeypatch.setattr(admin_kit, 'find_claude', lambda: None)
    code = sinter.main(['admin-kit', '--out', str(tmp_path / 'given')], env=World(tmp_path / 'w').env, sinter_dir=folder,
                     now=NOW)
    assert code == 0
    assert list((tmp_path / 'given').glob('sinter-admin-kit-*.zip'))
    assert 'NOT validated' in capsys.readouterr().out


def test_no_list_adds_a_line_saying_names_were_not_checked_and_a_list_adds_none(tmp_path):
    folder = repo(tmp_path)
    line = f'Private names not checked: no {admin_kit.pack.PRIVATE_NAMES}.'
    assert line in admin_kit.build(folder, tmp_path / 'one', NOW, None)
    (folder / admin_kit.pack.PRIVATE_NAMES).write_text('secret-game\n', encoding='utf-8')
    (folder / '.gitignore').write_text(f'{admin_kit.pack.PRIVATE_NAMES}\n', encoding='utf-8')
    git(folder, 'add', '.gitignore')
    git(folder, 'commit', '-q', '-m', 'ignore')
    assert line not in admin_kit.build(folder, tmp_path / 'two', NOW, None)


def test_a_list_without_deny_rules_refuses_with_a_plain_line(tmp_path):
    folder = repo(tmp_path)
    source = folder / admin_kit.DENY_SOURCE
    data = json.loads(source.read_text(encoding='utf-8'))
    del data['settings']['permissions']['deny']
    source.write_text(json.dumps(data), encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'no deny')
    with pytest.raises(Refusal, match='deny'):
        admin_kit.build(folder, tmp_path / 'out', NOW, None)


def test_a_deny_that_is_not_a_list_refuses_the_kit(tmp_path):
    folder = repo(tmp_path)
    (folder / admin_kit.DENY_SOURCE).write_text(json.dumps({'settings': {'permissions': {'deny': 'x'}}}),
                                                encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'two')
    with pytest.raises(Refusal, match='deny list'):
        admin_kit._permissions(folder, 'windows')


def test_the_kit_pi_state_default_is_where_pi_state_lands_here(tmp_path):
    # admin_kit.PI_STATE_DEFAULTS are constants: this system's one must equal migrate_plan.pi_state's default
    home = tmp_path / 'home'
    env = {'USERPROFILE': str(home), 'HOME': str(home)}
    if os.name == 'nt':
        env['LOCALAPPDATA'] = str(home / 'AppData' / 'Local')  # Windows' default place for it
    system = 'windows' if os.name == 'nt' else 'macos' if sys.platform == 'darwin' else 'linux'
    assert placeholders.pi_state_rule_value(env) == admin_kit.PI_STATE_DEFAULTS[system]
    assert set(admin_kit.PI_STATE_DEFAULTS) == set(admin_kit.FOLDERS)


def deny_repo(tmp_path, deny):
    folder = repo(tmp_path)
    (folder / admin_kit.DENY_SOURCE).write_text(json.dumps({'settings': {'permissions': {'deny': deny}}}),
                                                encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'deny')
    return folder


def test_a_brace_glob_deny_passes_into_the_kit_untouched(tmp_path):
    rule = 'Read(**/*.{pem,key})'
    folder = deny_repo(tmp_path, [rule, 'Read({pi_state_rule}/private/**)'])
    deny = admin_kit._permissions(folder, 'linux')['permissions']['deny']
    assert deny == [rule, f'Read({admin_kit.PI_STATE_DEFAULTS["linux"]}/private/**)']


def test_an_unknown_placeholder_in_a_deny_refuses_the_kit(tmp_path):
    folder = deny_repo(tmp_path, ['Read({nowhere}/x)'])
    with pytest.raises(Refusal, match=r'\{nowhere\}'):
        admin_kit._permissions(folder, 'windows')


# j460: the kit carries how an organisation adds its own stacks.
TEMPLATE_FILES = ('org.json', 'README.md', 'stacks/example-platform-app.md', 'pieces/example-cluster-deploy.md')


def _stacks_script():
    import importlib.util
    path = ROOT / 'skills' / 'stacks' / 'skill' / 'stacks.py'
    sys.path.insert(0, str(path.parent))
    try:
        spec = importlib.util.spec_from_file_location('stacks_under_test', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


def test_kit_carries_org_stacks_template(tmp_path):
    files, _ = built(tmp_path)
    for name in TEMPLATE_FILES:
        assert f'org-stacks-template/{name}' in files, name
    assert json.loads(files['org-stacks-template/org.json'])['hide'] == []
    assert any(name == 'SHA256SUMS' for name in files) and 'org-stacks-template/org.json' in files['SHA256SUMS'].decode()


def test_kit_template_is_tracked_files_only(tmp_path, monkeypatch):
    # final review M6: an ignored or untracked file in the template folder (Thumbs.db, editor swap) stays out
    text = tmp_path / 'text-clone' / 'admin_kit_text'
    shutil.copytree(admin_kit.TEXT, text)
    git(text, 'init', '-q')
    (text / '.gitignore').write_text('Thumbs.db\n', encoding='utf-8')
    git(text, 'add', '-A')
    git(text, 'commit', '-q', '-m', 'text')
    (text / admin_kit.TEMPLATE / 'Thumbs.db').write_bytes(b'ignored')
    (text / admin_kit.TEMPLATE / 'pieces' / 'draft.md.swp').write_bytes(b'untracked')
    monkeypatch.setattr(admin_kit, 'TEXT', text)
    files, _ = built(tmp_path)
    template = sorted(name for name in files if name.startswith('org-stacks-template/'))
    assert template == sorted(f'org-stacks-template/{name}' for name in TEMPLATE_FILES)


def test_template_passes_check_but_examples(tmp_path, monkeypatch):
    monkeypatch.delenv('SINTER_ORG_STACKS', raising=False)
    copy = tmp_path / 'template'
    shutil.copytree(admin_kit.TEXT / 'org-stacks-template', copy)
    problems, warnings = _stacks_script().check(copy, {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')})
    assert warnings == [], warnings
    assert len(problems) == 2, problems
    assert all('example-' in problem for problem in problems), problems


def test_permissions_allow_stacks_script(tmp_path):
    for system in admin_kit.FOLDERS:
        rules = admin_kit._permissions(repo(tmp_path / system), system)['permissions']['allow']
        python = 'python' if system == 'windows' else 'python3'
        assert f'Bash({python} ~/.claude/skills/stacks/stacks.py *)' in rules
        assert f'Bash({python} ~/.claude/skills/testing/testing.py *)' in rules


def test_policy_effects_names_stacks_rule():
    text = (admin_kit.TEXT / 'POLICY-EFFECTS.md').read_text(encoding='utf-8')
    assert 'skills/stacks/stacks.py' in text and 'unverified' in text
    row = next(line for line in text.splitlines() if 'skills/stacks/stacks.py' in line)
    # review I1: sessions type other forms than the rule's, so the rule may match none of them
    assert '"$HOME/.claude/skills/stacks/stacks.py"' in row and '${CLAUDE_SKILL_DIR}' in row
    assert 'may match neither' in row and "test runner's rule" in row
    assert 'Sinter ships no allow rules' not in text


def test_kit_text_org_stacks_section():
    readme = (admin_kit.TEXT / 'README.md').read_text(encoding='utf-8')
    requester = (admin_kit.TEXT / 'REQUESTER.md').read_text(encoding='utf-8')
    assert '## Organisation stacks' in readme and 'org-stacks-template' in readme
    for text in (readme, requester):
        assert 'SINTER_ORG_STACKS' in text
    section = readme.split('## Organisation stacks', 1)[1].split('\n## ', 1)[0]
    step = requester.split('## 8. Organisation stacks', 1)[1]
    for term in ('`env`', '~/', 'additionalDirectories', 'network share', 'plain terminal', 'stacks.py check',
                 'Sinter clone', 'second repository'):
        assert term in section, term
    assert 'additionalDirectories' in section and 'writable' in section and 'does not stop them' not in section
    assert 'deny list' in section and 'until you add its name' in section  # new shipped entries show until hidden
    for term in ('`!`', 'coder_script', 'external auth', 'SINTER_URL', 'stacks.py check', 'Sinter clone',
                 'deny list', 'second repository', '`python` on Windows'):
        assert term in step, term
    template = (admin_kit.TEXT / 'org-stacks-template' / 'README.md').read_text(encoding='utf-8')
    for text in (section, step, template):  # final review I1: warnings never fail a CI run
        assert '`warning:`' in ' '.join(text.split()) and 'do not fail' in ' '.join(text.split())
    for text in (section, step):
        assert 'not yet tried' in text  # the web second repository and `!` mode
    assert 'before the Sinter one' not in step and 'only Sinter' in step

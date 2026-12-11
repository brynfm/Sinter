import re
from pathlib import Path

import pytest

from helpers import World
from sinterlib import config, placeholders


def ctx(world, name='home'):
    return config.load(world.sinter, world.env, name)


def test_placeholders_expand_through_objects_and_lists(tmp_path):
    world = World(tmp_path)
    context = ctx(world)
    home = config.posix(world.home)
    assert context.values == {'claude': f'{home}/.claude', 'home': home, 'python': 'python', 'root': f'{home}/dev',
                              'sinter': config.posix(world.sinter),
                              'pi_state_rule': placeholders.pi_state_rule_value(world.env)}
    assert config.expand({'a': ['{root}/Sinter', 7]}, context.values) == {'a': [f'{home}/dev/Sinter', 7]}
    assert config.expand('{sinter}/mods', context.values) == f'{config.posix(world.sinter)}/mods'


def test_a_linux_home_works_on_windows_too(tmp_path):
    world = World(tmp_path)
    world.env = {'HOME': '/home/x'}
    world.machine({'system': 'linux', 'root': '{home}/dev', 'python': 'python3', 'rules': ['one']})
    assert ctx(world).values == {'claude': '/home/x/.claude', 'home': '/home/x', 'python': 'python3',
                                 'root': '/home/x/dev', 'sinter': config.posix(world.sinter),
                                 'pi_state_rule': placeholders.pi_state_rule_value(world.env)}


def test_claude_config_dir_is_honoured(tmp_path):
    world = World(tmp_path)
    world.env['CLAUDE_CONFIG_DIR'] = str(tmp_path / 'elsewhere')
    assert ctx(world).claude == tmp_path / 'elsewhere'


def test_unexpand_restores_path_placeholders_longest_first_never_python(tmp_path):
    context = ctx(World(tmp_path))
    home = context.values['home']
    assert config.unexpand(f'python "{home}/.claude/x.py"', context.values) == 'python "{claude}/x.py"'
    assert config.unexpand(f'{context.values["sinter"]}/mods', context.values) == '{sinter}/mods'
    assert config.unexpand(f'{home}/dev/other', context.values) == '{root}/other'


def test_shared_settings_register_no_marketplace_beyond_sinter_mods_and_retire_the_dropped_one():
    """Owner 2026-11-11: only the official marketplace (built in, never registered) and sinter-mods. ponytail was
    registered once and used by nothing: machines that have it lose it through sinter:retire (j96)."""
    import json
    shared = json.loads((Path(__file__).resolve().parents[1] / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    assert set(shared['extraKnownMarketplaces']) == {'sinter-mods'}
    assert 'extraKnownMarketplaces.ponytail' in shared['sinter:retire']['settings']


def test_the_owners_layout_keeps_its_marketplace_path():
    """D1 owner-unchanged: root C:/Dev with Sinter at C:/Dev/Sinter gives the path `{root}/Sinter/mods` gave. Reads the real
    shared.json: its path is `{sinter}/mods`, so a Sinter folder anywhere else points at itself (F1)."""
    import json
    from pathlib import Path
    shared = json.loads((Path(__file__).resolve().parents[1] / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    path = shared['extraKnownMarketplaces']['sinter-mods']['source']['path']
    assert path == '{sinter}/mods'
    values = {'claude': 'C:/Users/someone/.claude', 'home': 'C:/Users/someone', 'python': 'python', 'root': 'C:/Dev',
              'sinter': 'C:/Dev/Sinter'}
    assert config.expand(path, values) == 'C:/Dev/Sinter/mods'


def test_machine_settings_merge_over_shared_and_retire_is_split_off(tmp_path):
    world = World(tmp_path)
    world.shared({'env': {'A': '1', 'B': '2'}, 'sinter:retire': {'hooks': ['old'], 'files': []}})
    world.machine({'root': 'C:/Dev', 'rules': ['one'], 'settings': {'env': {'B': '3'}}})
    context = ctx(world)
    assert config.desired_settings(context) == {'env': {'A': '1', 'B': '3'}}
    assert context.retire == {'hooks': ['old'], 'files': [], 'settings': []}


WORKTREE_HOOKS = {'WorktreeCreate': 'worktree-create.py', 'WorktreeRemove': 'worktree-remove.py'}


@pytest.mark.parametrize('kind', ['windows', 'linux', 'macos'])
def test_a_kind_list_adds_the_worktree_hooks_and_every_shared_hook_survives(tmp_path, kind):
    """j188: the kind lists' settings.hooks merge over shared.json's event by event (config.deep_merge): the real files,
    merged, hold every shared event's hooks unchanged and the two worktree hooks, no matcher."""
    import json
    from helpers import ROOT
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    machine = json.loads((ROOT / 'machines' / f'{kind}.json').read_text(encoding='utf-8'))
    world = World(tmp_path)
    world.shared(shared)
    world.machine({**machine, 'root': '{home}/dev'})
    context = ctx(world)
    hooks = config.desired_settings(context)['hooks']
    for event, groups in config.expand(shared['hooks'], context.values).items():
        assert hooks[event] == groups, event
    assert 'SessionStart' in hooks and set(hooks) == set(shared['hooks']) | set(WORKTREE_HOOKS)
    for event, script in WORKTREE_HOOKS.items():
        command = f'{context.values["python"]} "{context.values["claude"]}/hooks/{script}"'
        assert hooks[event] == [{'hooks': [{'type': 'command', 'command': command, 'timeout': 300}]}], event


@pytest.mark.parametrize('kind', ['cloud', 'linux-sandbox'])
def test_the_cloud_and_sandbox_lists_run_no_worktree_hook(kind):
    import json
    from helpers import ROOT
    machine = json.loads((ROOT / 'machines' / f'{kind}.json').read_text(encoding='utf-8'))
    assert not set(WORKTREE_HOOKS) & set(machine.get('settings', {}).get('hooks', {}))


def test_a_bad_machine_name_is_refused(tmp_path):
    with pytest.raises(config.Refusal, match='machine name'):
        ctx(World(tmp_path), '../x')


def test_split_parts_cuts_at_level_one_and_two_headings_outside_fences():
    text = 'pre\n# A\na\n```\n# not a heading\n```\n## B\nb\n### C stays in B\n'
    parts = config.split_parts(text)
    assert [heading for heading, _ in parts] == ['', '# A', '## B']
    assert ''.join(chunk for _, chunk in parts) == text


def test_rules_assemble_in_the_machines_order_with_lf(tmp_path):
    world = World(tmp_path)
    world.sinter_file('rules/two.md', b'# Two\r\n\r\nB.\r\n')
    world.machine({'root': 'C:/Dev', 'rules': ['two', 'one']})
    assert config.assemble_rules(ctx(world)) == b'# Two\n\nB.\n# One\n\nText.\n'


def test_desired_lists_skills_skill_md_last_then_hooks_then_claude_md(tmp_path):
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('skills/s/skill/z.py', 'Z')
    world.sinter_file('skills/s/skill/__pycache__/z.cpython-313.pyc', 'junk')
    world.sinter_file('skills/s/skill/.mypy_cache/CACHEDIR.TAG', 'junk')
    world.sinter_file('skills/s/skill/.pytest_cache/v/x', 'junk')
    world.sinter_file('third-party/pack/t/SKILL.md', 'T')
    world.sinter_file('third-party/pack/LICENSE', 'MIT')
    world.sinter_file('hooks/h.py', 'H')
    world.sinter_file('hooks/legacy/old.ps1', 'old')
    world.sinter_file('agents/worker.md', 'W')
    world.sinter_file('agents/README.txt', 'not a definition')
    world.sinter_file('agents/drafts/later.md', 'not installed')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'third_party': ['pack'], 'rules': ['one']})
    wants = config.desired(ctx(world))
    assert list(wants) == ['skills/s/z.py', 'skills/s/SKILL.md', 'skills/t/SKILL.md', 'hooks/h.py',
                           'agents/worker.md', 'CLAUDE.md']
    assert wants['agents/worker.md'] == config.Want(b'W', 'agents/worker.md')
    assert wants['skills/s/z.py'] == config.Want(b'Z', 'skills/s/skill/z.py')
    assert wants['CLAUDE.md'].source == 'rules'


def test_a_missing_skill_pack_or_rule_part_is_refused_by_name(tmp_path):
    world = World(tmp_path)
    for machine, name in (({'skills': ['ghost']}, 'Skill "ghost"'), ({'third_party': ['gone']}, 'pack "gone"'),
                          ({'rules': ['nope']}, 'Rule part "nope"')):
        world.machine({'root': 'C:/Dev', 'rules': ['one'], **machine})
        with pytest.raises(config.Refusal, match=name):
            config.desired(ctx(world))


def test_one_skill_name_from_two_places_is_refused(tmp_path):
    world = World(tmp_path)
    world.sinter_file('skills/t/skill/SKILL.md', 'mine')
    world.sinter_file('third-party/pack/t/SKILL.md', 'theirs')
    world.machine({'root': 'C:/Dev', 'skills': ['t'], 'third_party': ['pack'], 'rules': ['one']})
    with pytest.raises(config.Refusal, match='both'):
        config.desired(ctx(world))


def test_every_machine_installs_the_phase_skills_and_every_listed_skill_exists():
    """Analysis and design spec: one framework, so every machine installs both phase skills; a listed skill with no
    skills/<name>/skill/SKILL.md would install nothing. Reads the real repo, not a World."""
    import json
    from pathlib import Path
    sinter = Path(__file__).resolve().parents[1]
    machines = sorted((sinter / 'machines').glob('*.json'))
    assert machines
    for machine in machines:
        skills = json.loads(machine.read_text(encoding='utf-8'))['skills']
        assert {'project-analysis', 'project-design', 'production-change', 'project-report',
                'project-tracker'} <= set(skills), machine.name
        for name in skills:
            assert (sinter / 'skills' / name / 'skill' / 'SKILL.md').is_file(), (machine.name, name)


def test_a_skills_includes_install_inside_it_before_skill_md_from_their_own_place(tmp_path):
    """j357 (CIDE #7): the board page ships with the sessions skill, so `board --publish` needs no repo path."""
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('skills/s/includes.json', '{"dashboard/app.js": "mods/m/dashboard/app.js"}')
    world.sinter_file('mods/m/dashboard/app.js', 'A')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']})
    wants = config.desired(ctx(world))
    assert list(wants)[:2] == ['skills/s/dashboard/app.js', 'skills/s/SKILL.md']
    assert wants['skills/s/dashboard/app.js'] == config.Want(b'A', 'mods/m/dashboard/app.js')


def test_an_include_outside_the_skill_or_missing_is_refused_by_name(tmp_path):
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('mods/m/app.js', 'A')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']})
    for includes, said in (('{"../x.js": "mods/m/app.js"}', '../x.js'), ('{"/x.js": "mods/m/app.js"}', '/x.js'),
                           ('{"x.js": "mods/m/gone.js"}', 'mods/m/gone.js'), ('{"x.js": "../outside.js"}', '../outside.js'),
                           ('["x.js"]', 'includes.json')):
        world.sinter_file('skills/s/includes.json', includes)
        with pytest.raises(config.Refusal, match=re.escape(said)):
            config.desired(ctx(world))


def test_every_skills_includes_name_files_that_exist():
    """The real repo: an include whose source moved would refuse every install."""
    import json
    from pathlib import Path
    sinter = Path(__file__).resolve().parents[1]
    for includes in (sinter / 'skills').glob('*/includes.json'):
        for source in json.loads(includes.read_text(encoding='utf-8')).values():
            assert (sinter / source).is_file(), (includes.parent.name, source)


def test_the_global_rule_names_the_autonomous_project_override():
    # j68 D3 (wording approved by the user): a project's decision section overrides "ask the user only real decisions".
    text = (Path(__file__).resolve().parent.parent / 'rules' / 'working-with-the-user.md').read_text(encoding='utf-8')
    assert ('A project whose CLAUDE.md has `Decisions: autonomous project`: its lead and coordinator answer design '
            'choices, taste calls and spec/plan approval; the user keeps what that section lists.') in ' '.join(text.split())


def neutral_tokens(monkeypatch, old, today):
    """machine_tokens' old and today's (placeholder, marketplace, extension) set to neutral names."""
    from sinterlib import machine_tokens
    for name, value in zip(('OLD_PLACEHOLDER', 'OLD_MARKETPLACE', 'OLD_EXTENSION'), old):
        monkeypatch.setattr(machine_tokens, name, value)
    for name, value in zip(('PLACEHOLDER', 'MARKETPLACE', 'EXTENSION'), today):
        monkeypatch.setattr(machine_tokens, name, value)
    return machine_tokens


OLD_TOKENS = ('oldname', 'oldp-mods', 'oldp.oldp')
TODAYS_TOKENS = ('newname', 'newp-mods', 'newp.newp')


def test_machine_list_old_tokens_map_with_notice(tmp_path, monkeypatch):
    """A list written under an earlier product name loads with today's tokens, object keys included, one note naming
    its file (neutral)."""
    machine_tokens = neutral_tokens(monkeypatch, OLD_TOKENS, TODAYS_TOKENS)
    world = World(tmp_path)
    world.machine({'root': 'C:/Dev', 'vscode_extensions': ['oldp.oldp', 'oldp.oldp-x'],
                   'settings_remove': ['enabledPlugins.gone@oldp-mods'],
                   'settings': {'enabledPlugins': {'guard@oldp-mods': True, 'other@elsewhere': True},
                                'extraKnownMarketplaces': {'oldp-mods': {'source': {'path': '{oldname}/mods'}}}}})
    context = ctx(world)
    settings = context.machine['settings']
    assert settings['enabledPlugins'] == {'guard@newp-mods': True, 'other@elsewhere': True}
    assert settings['extraKnownMarketplaces'] == {'newp-mods': {'source': {'path': '{newname}/mods'}}}
    assert context.machine['settings_remove'] == ['enabledPlugins.gone@newp-mods']
    assert context.machine['vscode_extensions'] == ['newp.newp', 'oldp.oldp-x']
    assert machine_tokens.tokens_note(context) == machine_tokens.MACHINE_TOKENS_NOTE.format(file=context.tokens_mapped)
    assert context.tokens_mapped.endswith('home.json')


def test_the_old_marketplace_maps_as_a_whole_key_only_under_extra_known_marketplaces(tmp_path, monkeypatch):
    """Review T3-N2: the old marketplace name as a key elsewhere (a person's own settings object) stays as written;
    under extraKnownMarketplaces it reads as today's (neutral)."""
    neutral_tokens(monkeypatch, OLD_TOKENS, TODAYS_TOKENS)
    world = World(tmp_path)
    world.machine({'root': 'C:/Dev', 'settings': {'own': {'oldp-mods': 1},
                                                  'extraKnownMarketplaces': {'oldp-mods': {'source': 'x'}}}})
    settings = ctx(world).machine['settings']
    assert settings['own'] == {'oldp-mods': 1}
    assert settings['extraKnownMarketplaces'] == {'newp-mods': {'source': 'x'}}


def test_an_old_plugin_key_in_a_machine_file_is_read_as_todays(tmp_path, monkeypatch):
    """install --machine-file with a list copied before the rename: its plugin keys mean today's mods; where the same
    file names today's key too, today's value wins (neutral)."""
    import json
    neutral_tokens(monkeypatch, OLD_TOKENS, TODAYS_TOKENS)
    world = World(tmp_path)
    own = tmp_path / 'mine.json'
    own.write_text(json.dumps({'root': 'C:/Dev', 'settings': {'enabledPlugins': {
        'guard@oldp-mods': True, 'board@oldp-mods': False, 'board@newp-mods': True}}}), encoding='utf-8')
    context = config.load(world.sinter, world.env, 'local', machine_file=own)
    assert context.machine['settings']['enabledPlugins'] == {'guard@newp-mods': True, 'board@newp-mods': True}
    assert context.tokens_mapped == config.posix(own)


def test_an_old_plugin_key_in_the_local_list_still_turns_the_mod_off(tmp_path, monkeypatch):
    """machine.local.json written before the rename turns a mod off under its old key, the repo list names today's
    key: the person's value wins, and the note names the local list only (neutral)."""
    import json
    neutral_tokens(monkeypatch, OLD_TOKENS, TODAYS_TOKENS)
    world = World(tmp_path)
    world.machine({'root': 'C:/Dev', 'settings': {'enabledPlugins': {'guard@newp-mods': True, 'board@newp-mods': True}}})
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps(
        {'base': 'home', 'settings': {'enabledPlugins': {'guard@oldp-mods': False}}}))
    context = ctx(world)
    assert context.machine['settings']['enabledPlugins'] == {'guard@newp-mods': False, 'board@newp-mods': True}
    assert context.tokens_mapped == config.posix(world.sinter / config.LOCAL_LIST_DEFAULT)


def test_old_tokens_equal_to_todays_load_as_is_without_a_note(tmp_path, monkeypatch):
    """Before the rename old == today's: the reader changes nothing and says nothing (neutral)."""
    machine_tokens = neutral_tokens(monkeypatch, OLD_TOKENS, OLD_TOKENS)
    world = World(tmp_path)
    settings = {'enabledPlugins': {'guard@oldp-mods': True}, 'mods': {'path': '{oldname}/mods'}}
    world.machine({'root': 'C:/Dev', 'vscode_extensions': ['oldp.oldp'], 'settings': settings})
    context = ctx(world)
    assert (context.machine['vscode_extensions'], context.machine['settings']) == (['oldp.oldp'], settings)
    assert context.tokens_mapped == '' and machine_tokens.tokens_note(context) is None


def test_a_retired_extension_id_shows_the_note_and_stays_for_extensions(tmp_path, monkeypatch):
    """A retired id is an old name: the note shows; the id stays as written, extensions.RETIRED reads it (neutral)."""
    machine_tokens = neutral_tokens(monkeypatch, OLD_TOKENS, TODAYS_TOKENS)
    monkeypatch.setattr(machine_tokens, 'OLD_RETIRED_EXTENSIONS', ('oldp.gone',))
    world = World(tmp_path)
    world.machine({'root': 'C:/Dev', 'vscode_extensions': ['oldp.gone', 'oldp.gone-x']})
    context = ctx(world)
    assert context.machine['vscode_extensions'] == ['oldp.gone', 'oldp.gone-x']
    assert context.tokens_mapped.endswith('home.json') and machine_tokens.tokens_note(context)


def test_the_tokens_note_heads_install_and_status(tmp_path, monkeypatch):
    """install (beside RENAMED) and status print the note as their first line (neutral)."""
    machine_tokens = neutral_tokens(monkeypatch, OLD_TOKENS, TODAYS_TOKENS)
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.machine({'root': 'C:/Dev', 'python': 'python', 'skills': ['s'], 'rules': ['one'],
                   'settings_remove': ['enabledPlugins.gone@oldp-mods']})
    mapped = ctx(world).tokens_mapped
    assert mapped.endswith('home.json')
    note = machine_tokens.MACHINE_TOKENS_NOTE.format(file=mapped)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and out.splitlines()[0] == note, out
    assert world.run('install', '--machine', 'home', '--apply')[0] == 0
    assert world.run('status')[1].splitlines()[0] == note


def test_a_list_naming_todays_names_loads_as_is_and_retired_ids_stay_for_extensions(tmp_path):
    """Today's placeholder, marketplace and extension (from their owners) are never read as other names, before or
    after the rename; retired ids stay as written (extensions.RETIRED reads them as today's extension) and show the
    note."""
    import json
    from sinterlib import extensions, machine_tokens
    from sinterlib.old_names import OLD_RETIRED_EXTENSIONS
    manifest = Path(__file__).resolve().parents[1] / 'mods' / '.claude-plugin' / 'marketplace.json'
    marketplace = json.loads(manifest.read_text(encoding='utf-8'))['name']
    world = World(tmp_path)
    own = [name for name, value in ctx(world).values.items() if value == config.posix(world.sinter)]
    assert len(own) == 1
    settings = {'enabledPlugins': {'guard@' + marketplace: True}, 'mods': {'path': '{' + own[0] + '}/mods'}}
    world.machine({'root': 'C:/Dev', 'vscode_extensions': [extensions.SINTER_EXTENSION], 'settings': settings})
    context = ctx(world)
    assert (context.machine['vscode_extensions'], context.machine['settings']) == ([extensions.SINTER_EXTENSION], settings)
    assert context.tokens_mapped == '' and machine_tokens.tokens_note(context) is None
    assert (machine_tokens.PLACEHOLDER, machine_tokens.MARKETPLACE, machine_tokens.EXTENSION) == (
        own[0], marketplace, extensions.SINTER_EXTENSION)
    assert extensions.RETIRED[:len(OLD_RETIRED_EXTENSIONS)] == OLD_RETIRED_EXTENSIONS  # the id before the rename follows
    needed = [extensions.SINTER_EXTENSION, *OLD_RETIRED_EXTENSIONS]
    world.machine({'root': 'C:/Dev', 'vscode_extensions': needed})
    context = ctx(world)
    assert context.machine['vscode_extensions'] == needed and context.tokens_mapped.endswith('home.json')


def test_a_list_without_old_tokens_has_no_note(tmp_path):
    world = World(tmp_path)
    from sinterlib import machine_tokens
    world.machine({'root': 'C:/Dev', 'settings': {'enabledPlugins': {'guard@other-mods': True}}})
    context = ctx(world)
    assert context.tokens_mapped == '' and machine_tokens.tokens_note(context) is None



@pytest.mark.parametrize('value', ['~', '~/.claude', '.claude', 'x/claude', '.\\x', 'C:x', '$HOME/.claude'])
def test_a_relative_claude_config_dir_refuses_and_names_the_fix(tmp_path, value):
    # j462: Claude Code uses CLAUDE_CONFIG_DIR as written (no ~ expansion, cwd-relative): installing would write
    # where Claude Code looks only from one folder; refuse instead of guessing.
    with pytest.raises(config.Refusal) as refused:
        config.require_absolute_config({'CLAUDE_CONFIG_DIR': value, 'HOME': str(tmp_path)})
    assert repr(value) in str(refused.value) and 'absolute' in str(refused.value)


@pytest.mark.parametrize('value', ['/home/x/.claude', 'C:/Users/x/.claude', 'C:\\Users\\x\\.claude',
                                   'c:/x', '\\\\server\\share', '\\\\?\\C:\\x'])
def test_an_absolute_claude_config_dir_is_accepted_on_any_system(value):
    config.require_absolute_config({'CLAUDE_CONFIG_DIR': value})
    config.require_absolute_config({})


def test_install_and_status_refuse_a_relative_config_dir_reading_paths_does_not(tmp_path, monkeypatch):
    world = World(tmp_path)
    monkeypatch.chdir(tmp_path)
    world.env['CLAUDE_CONFIG_DIR'] = '~/.claude'
    code, out = world.run('install', '--machine', 'home')
    assert code == 1 and "CLAUDE_CONFIG_DIR is '~/.claude'" in out and 'Nothing was written' in out
    code, out = world.run('status')
    assert code == 1 and 'CLAUDE_CONFIG_DIR' in out
    ag_record = world.home / '.gemini' / 'sinter' / 'installed.json'  # Claude's record unseen: never fall to Antigravity
    ag_record.parent.mkdir(parents=True)
    ag_record.write_text('{"machine": "home", "files": {}}', encoding='utf-8')
    code, out = world.run('status')
    assert code == 1 and 'CLAUDE_CONFIG_DIR' in out
    assert config.harness_dirs(world.env, config.CLAUDE)[0] == Path('~/.claude')  # reading paths never refuses
    assert not (tmp_path / '~').exists()


def test_migrate_plan_refuses_a_relative_config_dir_with_one_line(tmp_path, monkeypatch):
    world = World(tmp_path)
    monkeypatch.chdir(tmp_path)
    world.env['CLAUDE_CONFIG_DIR'] = 'cfg'
    code, out = world.run('migrate')
    assert code == 1 and out.startswith("CLAUDE_CONFIG_DIR is 'cfg'") and 'Traceback' not in out

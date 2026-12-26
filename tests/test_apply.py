import json
import os
import stat
from datetime import datetime

import pytest

from helpers import World
from sinterlib import config, plan

NOW = datetime(2026, 10, 15, 9, 30, 0)


def skill(world, files):
    for name, text in files.items():
        world.sinter_file(f'skills/s/skill/{name}', text)
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']})


def test_install_without_apply_writes_nothing(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'add      skills/s/SKILL.md' in out
    assert world.live_bytes('skills/s/SKILL.md') is None and not (world.claude / 'sinter').exists()


def test_apply_writes_the_plan_skill_md_last_and_the_record_last(tmp_path, monkeypatch):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S', 'a.py': 'A'})
    world.shared({'env': {'A': '1'}})
    order = []
    from sinterlib import apply as applying
    real = applying.write_bytes
    monkeypatch.setattr(applying, 'write_bytes', lambda path, data: (order.append(path.name), real(path, data)))
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert order == ['a.py', 'SKILL.md', 'settings.json', 'CLAUDE.md', 'installed.json']
    assert world.settings() == {'env': {'A': '1'}}
    record = plan.load_record(world.claude)
    assert record.machine == 'home' and set(record.files) == {'skills/s/SKILL.md', 'skills/s/a.py', 'CLAUDE.md'}
    assert 'Nothing to write.' in world.run('install')[1]


def test_the_record_keeps_the_projects_folder_the_install_used(tmp_path):
    # j104 review M1: the notice hook and doctor read it, so a root held in a local list or under an old name counts
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    record = plan.load_record(world.claude)
    assert record.projects_folder == 'C:/Dev' and record.root == ''


def test_machine_is_required_until_the_first_apply_and_cannot_change_silently(tmp_path):
    world = World(tmp_path)
    code, out = world.run('install')
    assert code == 1 and '--machine NAME' in out and '--machine-file' not in out
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.machine({'root': 'C:/Dev', 'rules': ['one']}, name='work')
    code, out = world.run('install', '--machine', 'work')
    assert code == 1 and 'recorded as "home"' in out


def test_edited_in_place_refuses_the_whole_apply_until_discarded(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S', 'a.py': 'A'})
    world.live_file('skills/s/a.py', 'mine')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'skills/s/a.py (no record)' in out
    assert world.live_bytes('skills/s/SKILL.md') is None
    code, out = world.run('install', '--machine', 'home', '--apply', '--discard', 'skills/s/a.py', now=NOW)
    assert code == 0 and world.live_bytes('skills/s/a.py') == b'A'
    backup = world.claude / 'sinter' / 'backup' / '2026-10-15_093000'
    assert (backup / 'skills' / 's' / 'a.py').read_bytes() == b'mine'


def test_a_discard_naming_nothing_in_the_plan_is_refused(tmp_path):
    world = World(tmp_path)
    code, out = world.run('install', '--machine', 'home', '--apply', '--discard', 'nope', now=NOW)
    assert code == 1 and 'nope' in out


def test_settings_are_backed_up_merged_and_unowned_keys_survive(tmp_path):
    world = World(tmp_path)
    world.shared({'env': {'A': '1'}})
    world.settings({'env': {'B': 'theirs'}, 'permissions': {'allow': ['x']}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert world.settings() == {'env': {'B': 'theirs', 'A': '1'}, 'permissions': {'allow': ['x']}}
    backup = world.claude / 'sinter' / 'backup' / '2026-10-15_093000' / 'settings.json'
    assert json.loads(backup.read_text(encoding='utf-8')) == {'env': {'B': 'theirs'}, 'permissions': {'allow': ['x']}}


def test_apply_plans_afresh_and_keeps_what_others_wrote(tmp_path):
    world = World(tmp_path)
    world.shared({'env': {'A': '1'}})
    world.run('install', '--machine', 'home')            # the plan Robin read
    world.settings({'effortLevel': 'xhigh', 'env': {'A': '2'}})  # another session writes meanwhile
    code, out = world.run('install', '--apply', '--machine', 'home', now=NOW)
    assert code == 1 and 'settings:env.A (no record)' in out
    assert world.settings() == {'effortLevel': 'xhigh', 'env': {'A': '2'}}


def test_an_interrupted_apply_converges_on_the_next_run(tmp_path, monkeypatch):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S', 'a.py': 'A'})
    world.shared({'env': {'A': '1'}})
    from sinterlib import apply as applying
    real = applying.write_bytes

    def failing(path, data):
        if path.name == 'settings.json':
            raise OSError('locked')
        real(path, data)
    monkeypatch.setattr(applying, 'write_bytes', failing)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'locked' in out
    monkeypatch.setattr(applying, 'write_bytes', real)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert world.live_bytes('skills/s/a.py') == b'A' and world.settings() == {'env': {'A': '1'}}


def test_removals_and_retired_items_go_after_the_backup(tmp_path):
    world = World(tmp_path)
    world.shared({'sinter:retire': {'files': ['{claude}/hooks/old.ps1']}})
    world.live_file('hooks/old.ps1', 'old')
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert world.live_bytes('hooks/old.ps1') is None
    assert (world.claude / 'sinter' / 'backup' / '2026-10-15_093000' / 'hooks' / 'old.ps1').read_bytes() == b'old'


def test_a_retired_settings_key_goes_after_the_backup_and_sinter_mods_stays(tmp_path):
    world = World(tmp_path)
    world.shared({'sinter:retire': {'settings': ['extraKnownMarketplaces.ponytail']}})
    sinter_mods = {'source': {'source': 'directory', 'path': 'p'}}
    before = {'extraKnownMarketplaces': {'ponytail': {'source': {'source': 'github', 'repo': 'x/ponytail'}},
                                         'sinter-mods': sinter_mods}}
    world.settings(before)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert world.settings() == {'extraKnownMarketplaces': {'sinter-mods': sinter_mods}}
    backup = world.claude / 'sinter' / 'backup' / '2026-10-15_093000' / 'settings.json'
    assert json.loads(backup.read_text(encoding='utf-8')) == before


def test_one_install_leaves_no_retired_object_when_it_holds_a_key_the_record_does_not_own(tmp_path):
    # j96 M1: recorded leaves + an extra sibling key; a sibling marketplace stays.
    world = World(tmp_path)
    world.shared({'sinter:retire': {'settings': ['extraKnownMarketplaces.ponytail']}})
    path = ['extraKnownMarketplaces', 'ponytail', 'source']
    world.live_file('sinter/installed.json', plan.record_json(plan.Record(machine='home', settings={
        'extraKnownMarketplaces.ponytail.source.source': {'path': path + ['source'], 'hook': False, 'value': 'github'},
        'extraKnownMarketplaces.ponytail.source.repo': {'path': path + ['repo'], 'hook': False, 'value': 'x/ponytail'}})))
    other = {'source': {'source': 'github', 'repo': 'x/other'}}
    world.settings({'extraKnownMarketplaces': {'ponytail': {'source': {'source': 'github', 'repo': 'x/ponytail'},
                                                            'autoUpdate': True}, 'ponytail-x': other}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert world.settings() == {'extraKnownMarketplaces': {'ponytail-x': other}}


def test_only_twenty_backups_are_kept(tmp_path):
    world = World(tmp_path)
    for day in range(25):
        (world.claude / 'sinter' / 'backup' / f'2026-09-{day + 1:02d}_000000').mkdir(parents=True)
    world.shared({'env': {'A': '1'}})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    kept = sorted(path.name for path in (world.claude / 'sinter' / 'backup').iterdir())
    assert len(kept) == 20 and kept[-1] == '2026-10-15_093000'


def test_twenty_five_applies_keep_the_first_backup_the_one_from_before_sinter(tmp_path):
    world = World(tmp_path)
    world.live_file('CLAUDE.md', '# Mine\n')
    for count in range(25):
        world.shared({'env': {'A': str(count)}})
        flags = ['--machine', 'home', '--discard', 'CLAUDE.md'] if count == 0 else []
        assert world.run('install', '--apply', *flags, now=datetime(2026, 10, 1, 0, count, 0))[0] == 0
    kept = sorted(path.name for path in (world.claude / 'sinter' / 'backup').iterdir())
    assert len(kept) == 21 and kept[0] == '2026-10-01_000000' and kept[-1] == '2026-10-01_002400'
    assert (world.claude / 'sinter' / 'backup' / kept[0] / 'CLAUDE.md').read_bytes() == b'# Mine\n'


def test_a_machine_installed_before_the_mark_keeps_its_oldest_backup(tmp_path):
    world = World(tmp_path)
    world.shared({'env': {'A': '0'}})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    for day in range(25):
        (world.claude / 'sinter' / 'backup' / f'2026-09-{day + 1:02d}_000000').mkdir(parents=True)
    for folder in (world.claude / 'sinter' / 'backup').iterdir():
        for mark in folder.glob('BEFORE-SINTER*'):
            mark.unlink()  # an install from before this version marked nothing
    world.shared({'env': {'A': '1'}})
    world.run('install', '--apply', now=datetime(2026, 10, 16, 0, 0, 0))
    kept = sorted(path.name for path in (world.claude / 'sinter' / 'backup').iterdir())
    assert len(kept) == 21 and kept[0] == '2026-09-01_000000'


def test_adopt_copies_an_edit_back_into_sinter_and_the_record(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.live_file('skills/s/SKILL.md', 'better')
    code, out = world.run('adopt', 'skills/s/SKILL.md')
    assert code == 0 and (world.sinter / 'skills/s/skill/SKILL.md').read_bytes() == b'better'
    assert 'Nothing to write.' in world.run('install')[1]


def test_adopt_of_an_unknown_skill_makes_it_sinters_and_this_machines(tmp_path):
    world = World(tmp_path)
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.live_file('skills/new/SKILL.md', 'N')
    world.live_file('skills/new/__pycache__/x.pyc', 'junk')
    assert world.run('adopt', 'skills/new')[0] == 0
    assert (world.sinter / 'skills/new/skill/SKILL.md').read_bytes() == b'N'
    assert not (world.sinter / 'skills/new/skill/__pycache__').exists()
    assert 'new' in json.loads((world.sinter / 'machines/home.json').read_text())['skills']


def test_adopt_of_an_agent_definition_puts_it_in_sinters_agents_and_installs_it(tmp_path):
    world = World(tmp_path)
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.live_file('agents/worker.md', 'W')
    assert world.run('adopt', 'agents/worker.md')[0] == 0
    assert (world.sinter / 'agents/worker.md').read_bytes() == b'W'
    assert 'Nothing to write.' in world.run('install')[1]


def test_adopt_of_a_settings_value_restores_placeholders(tmp_path):
    world = World(tmp_path)
    world.shared({'mods': {'path': '{root}/Sinter/mods'}})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.settings({'mods': {'path': 'C:/Dev/Sinter2/mods'}})
    world.machine({'root': 'C:/Dev', 'rules': ['one']})
    assert world.run('adopt', 'settings:mods.path')[0] == 0
    assert json.loads((world.sinter / 'settings/shared.json').read_text())['mods']['path'] == '{root}/Sinter2/mods'


def test_skill_overrides_merge_per_leaf_and_adopt_never_takes_the_machines_own(tmp_path):
    """j92: shared.json turns some skills off; a machine's own skillOverrides leaves stay on install and stay out of
    shared.json on adopt."""
    world = World(tmp_path)
    world.shared({'skillOverrides': {'tdd': 'off'}})
    world.settings({'skillOverrides': {'grilling': 'off', 'teach': 'off'}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert world.settings() == {'skillOverrides': {'grilling': 'off', 'teach': 'off', 'tdd': 'off'}}
    world.settings({'skillOverrides': {'grilling': 'off', 'teach': 'off', 'tdd': 'name-only'}})
    world.machine({'root': 'C:/Dev', 'rules': ['one']})
    assert world.run('adopt', 'settings:skillOverrides.tdd')[0] == 0
    code, out = world.run('adopt', 'settings:skillOverrides.grilling')
    assert code == 1 and 'owns no settings entry' in out
    shared = json.loads((world.sinter / 'settings/shared.json').read_text())
    assert shared['skillOverrides'] == {'tdd': 'name-only'}


def test_adopt_of_a_hook_entry_is_refused(tmp_path):
    world = World(tmp_path)
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    code, out = world.run('adopt', 'settings:hooks.SessionStart.compact:x')
    assert code == 1 and 'by hand' in out


def test_adopt_claude_md_sends_changed_parts_home_and_new_headings_to_new_parts(tmp_path):
    world = World(tmp_path)
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.live_file('CLAUDE.md', b'# One\r\n\r\nChanged.\r\n# Two new\r\n\r\nT.\r\n')  # an editor saving CRLF
    assert world.run('adopt', 'CLAUDE.md')[0] == 0
    assert (world.sinter / 'rules/one.md').read_bytes() == b'# One\n\nChanged.\n'
    assert (world.sinter / 'rules/two-new.md').read_bytes() == b'# Two new\n\nT.\n'
    assert json.loads((world.sinter / 'machines/home.json').read_text())['rules'] == ['one', 'two-new']
    # Plan review I2: the record holds the live file's own bytes, so the next install converges (LF written).
    assert 'replace  CLAUDE.md' in world.run('install')[1]


def test_adopt_takes_windows_backslashes(tmp_path):
    world = World(tmp_path)
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.live_file('skills/new/SKILL.md', 'N')
    assert world.run('adopt', 'skills\\new')[0] == 0
    assert (world.sinter / 'skills/new/skill/SKILL.md').read_bytes() == b'N'


def test_adopt_of_a_new_file_in_a_pack_skill_goes_to_the_pack(tmp_path):
    # Final review I1: it went to skills/tdd/skill/ and onto the machine list, and then "comes from both" refused
    # every later command.
    world = World(tmp_path)
    world.sinter_file('third-party/pack/tdd/SKILL.md', 'T')
    world.machine({'root': 'C:/Dev', 'third_party': ['pack'], 'rules': ['one']})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.live_file('skills/tdd/extra.md', 'E')
    assert world.run('adopt', 'skills/tdd/extra.md')[0] == 0
    assert (world.sinter / 'third-party/pack/tdd/extra.md').read_bytes() == b'E'
    assert not (world.sinter / 'skills/tdd').exists()
    assert 'tdd' not in json.loads((world.sinter / 'machines/home.json').read_text()).get('skills', [])
    assert 'Nothing to write.' in world.run('install')[1]


def test_adopt_claude_md_drops_deleted_sections_and_follows_renames_and_order(tmp_path):
    # Final review I2: a deleted or renamed section said "already matches" and install put the old text back.
    world = World(tmp_path)
    world.sinter_file('rules/two.md', '# Two\n\nB.\n')
    world.sinter_file('rules/three.md', '# Three\n\nC.\n')
    world.machine({'root': 'C:/Dev', 'rules': ['one', 'two', 'three']})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.live_file('CLAUDE.md', '# One renamed\n\nText.\n# Three\n\nC.\n')  # Two deleted, One renamed
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 0 and 'Dropped' in out and 'two' in out
    assert json.loads((world.sinter / 'machines/home.json').read_text())['rules'] == ['one-renamed', 'three']
    assert (world.sinter / 'rules/two.md').is_file()  # another machine may still use it
    assert 'Nothing to write.' in world.run('install')[1]


def test_adopt_claude_md_never_overwrites_another_machines_part(tmp_path):
    world = World(tmp_path)
    world.sinter_file('rules/two-new.md', '# Something else\n\nTheirs.\n')
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    world.live_file('CLAUDE.md', '# One\n\nText.\n# Two new\n\nT.\n')
    assert world.run('adopt', 'CLAUDE.md')[0] == 0
    assert (world.sinter / 'rules/two-new.md').read_bytes() == b'# Something else\n\nTheirs.\n'
    assert (world.sinter / 'rules/two-new-2.md').read_bytes() == b'# Two new\n\nT.\n'
    assert 'Nothing to write.' in world.run('install')[1]


def test_adopt_refuses_a_path_outside_the_config_dir(tmp_path):
    world = World(tmp_path)
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    (world.home / 'x.md').write_text('x')
    code, out = world.run('adopt', '../x.md')
    assert code == 1 and 'outside' in out


def test_keep_local_refuses_a_path_sinter_manages(tmp_path):
    # Final review minor: it was recorded and changed nothing; status still listed the file and install still blocked.
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    for path in ('skills/s', 'skills/s/SKILL.md', 'CLAUDE.md', 'skills'):
        code, out = world.run('keep-local', path)
        assert code == 1 and 'adopt' in out, path
    assert plan.load_record(world.claude).keep_local == []


def test_a_home_with_a_space_installs_and_reads_clean(tmp_path):
    # Review Focus 2 end to end (the settings test covers the expansion only).
    world = World(tmp_path, home_name='A B')
    world.sinter_file('hooks/h.py', 'H')
    world.shared({'hooks': {'SessionStart': [{'matcher': 'compact', 'hooks': [
        {'type': 'command', 'command': '{python} "{claude}/hooks/h.py"', 'timeout': 30}]}]}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    command = world.settings()['hooks']['SessionStart'][0]['hooks'][0]['command']
    assert command == f'python "{config.posix(world.claude)}/hooks/h.py"' and world.live_bytes('hooks/h.py') == b'H'
    assert world.run('status')[1].splitlines() == ['This machine matches Sinter.', 'Main tool: Claude Code.']


@pytest.mark.skipif(os.name == 'nt', reason='POSIX file modes; Windows keeps only a read-only flag')
def test_installed_files_get_the_usual_mode_not_owner_only(tmp_path):
    # Final review minor: mkstemp makes 0600 and os.replace kept it, so every installed file was owner-only on Linux.
    from sinterlib import apply as applying
    old = os.umask(0o022)
    try:
        new = tmp_path / 'new.txt'
        applying.write_bytes(new, b'x')
        kept = tmp_path / 'kept.sh'
        kept.write_bytes(b'a')
        os.chmod(kept, 0o755)
        applying.write_bytes(kept, b'b')
    finally:
        os.umask(old)
    assert stat.S_IMODE(new.stat().st_mode) == 0o644
    assert stat.S_IMODE(kept.stat().st_mode) == 0o755


def test_a_script_is_installed_runnable(tmp_path):
    # j361: install wrote every new file 0644 on Linux, so a copied skill's own scripts (superpowers' task-start,
    # run as `scripts/task-start`) were refused. A file starting `#!` gets execute bits where it has read bits.
    from sinterlib import apply as applying
    old = os.umask(0o022)
    try:
        assert applying._mode(tmp_path / 'task-start', b'#!/usr/bin/env bash\n') & 0o111 == 0o111
        assert applying._mode(tmp_path / 'notes.md', b'# notes\n') & 0o111 == 0  # Windows: umask keeps no bits
    finally:
        os.umask(old)


def test_a_temp_file_a_day_old_is_swept_and_a_fresh_one_kept(tmp_path):
    import os
    import time
    world = World(tmp_path)
    world.shared({'env': {'A': '1'}})
    old = world.live_file('settings.json.abc.tmp', 'x')
    fresh = world.live_file('settings.json.def.tmp', 'y')
    theirs = world.live_file('other.tmp', 'z')
    then = time.time() - 25 * 3600
    os.utime(old, (then, then))
    os.utime(theirs, (then, then))
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert not old.exists() and fresh.exists() and theirs.exists()


def test_keep_local_is_recorded(tmp_path):
    world = World(tmp_path)
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert world.run('keep-local', 'skills/engineering')[0] == 0
    assert plan.load_record(world.claude).keep_local == ['skills/engineering']


def test_adopt_of_a_new_file_in_a_skill_with_includes_goes_to_its_own_folder(tmp_path):
    """j357: an include's source is elsewhere in Sinter; the skill's own folder still comes from its SKILL.md."""
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('skills/s/includes.json', '{"dashboard/app.js": "mods/m/dashboard/app.js"}')
    world.sinter_file('mods/m/dashboard/app.js', 'A')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert (world.claude / 'skills/s/dashboard/app.js').read_bytes() == b'A'
    world.live_file('skills/s/extra.md', 'E')
    assert world.run('adopt', 'skills/s/extra.md')[0] == 0
    assert (world.sinter / 'skills/s/skill/extra.md').read_bytes() == b'E'


def test_a_plugin_change_says_to_reload_the_vs_code_window_not_only_reload_plugins(tmp_path):
    # CIDE #14 (macOS, 2026-10-19): after a first install /reload-plugins left the mods unloaded; Reload Window
    # loaded them
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    world.shared({'enabledPlugins': {'guard@sinter-mods': True}})
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert 'A marketplace or plugin changed: in VS Code run "Developer: Reload Window"' in out
    assert '/reload-plugins can miss a newly installed mod' in out
    assert 'Claude Code 2.1.339 and later load a new plugin in open sessions by themselves' in out  # j575


def test_own_md_installs_once_and_adopt_sends_its_sections_back_to_it(tmp_path):
    world = World(tmp_path)
    world.live_file('sinter/own.md', '# Mine\n\nMy rules.\n')
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert 'Nothing to write' in world.run('install', '--apply', now=NOW)[1]
    world.live_file('CLAUDE.md', '# One\n\nText.\n# Mine\n\nMy rules, better.\n')
    listed = (world.sinter / 'machines/home.json').read_bytes()
    assert world.run('adopt', 'CLAUDE.md')[0] == 0
    assert world.live_bytes('sinter/own.md') == b'# Mine\n\nMy rules, better.\n'
    assert sorted(path.name for path in (world.sinter / 'rules').iterdir()) == ['one.md']
    assert (world.sinter / 'machines/home.json').read_bytes() == listed
    assert 'replace  CLAUDE.md' not in world.run('install')[1]


def test_a_dropped_skill_leaves_no_folder_of_caches_and_status_stays_quiet(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S', 'lib/a.py': 'A'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.live_file('skills/s/__pycache__/x.pyc', 'cache')
    world.live_file('skills/s/lib/__pycache__/a.pyc', 'cache')
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one']})
    assert world.run('install', '--apply', now=NOW)[0] == 0
    assert not (world.claude / 'skills' / 's').exists() and (world.claude / 'skills').is_dir()
    assert world.run('status', '--brief')[1] == ''


def test_a_dropped_skill_folder_holding_a_persons_file_stays_and_status_lists_it(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.live_file('skills/s/mine.txt', 'mine')
    world.live_file('skills/s/__pycache__/x.pyc', 'cache')
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one']})
    assert world.run('install', '--apply', now=NOW)[0] == 0
    assert world.live_bytes('skills/s/mine.txt') == b'mine'
    assert 'skills/s' in world.run('status')[1]


def test_status_passes_over_a_skill_folder_holding_only_caches(tmp_path):
    world = World(tmp_path)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.live_file('skills/old/__pycache__/x.pyc', 'cache')
    assert world.run('status', '--brief')[1] == ''


@pytest.mark.parametrize('own', ['mine\n# Mine\n\nMy rules.\n', 'just my notes, no heading\n'])
def test_an_own_md_not_starting_with_a_heading_is_refused_by_install_and_adopt(tmp_path, own):
    world = World(tmp_path)
    world.live_file('sinter/own.md', own)
    for argv in (('install', '--machine', 'home'), ('install', '--machine', 'home', '--apply')):
        code, out = world.run(*argv, now=NOW)
        assert code == 1 and 'sinter/own.md' in out and 'start it with a "# " heading' in out, out
    assert world.live_bytes('CLAUDE.md') is None
    world.live_file('sinter/own.md', '# Mine\n\nMy rules.\n')
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.live_file('sinter/own.md', own)
    world.live_file('CLAUDE.md', '# One\n\nText.\n' + own)
    rules = {path.name: path.read_bytes() for path in (world.sinter / 'rules').iterdir()}
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 1 and 'start it with a "# " heading' in out, out
    assert {path.name: path.read_bytes() for path in (world.sinter / 'rules').iterdir()} == rules
    assert world.live_bytes('sinter/own.md') == own.encode('utf-8')


def test_adopt_refuses_an_own_md_heading_a_rule_also_has(tmp_path):
    world = World(tmp_path)
    world.live_file('sinter/own.md', '# One\n\nMy override.\n')
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    listed = (world.sinter / 'machines/home.json').read_bytes()
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 1 and '"# One"' in out and 'rule one' in out, out
    assert (world.sinter / 'machines/home.json').read_bytes() == listed
    assert world.live_bytes('sinter/own.md') == b'# One\n\nMy override.\n'


def test_a_first_apply_never_writes_into_a_backup_folder_already_there(tmp_path):
    world = World(tmp_path)
    taken = world.claude / 'sinter' / 'backup' / NOW.strftime('%Y-%m-%d_%H%M%S')
    taken.mkdir(parents=True)
    (taken / 'CLAUDE.md').write_bytes(b'# Sinter, from an uninstall\n')
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    assert not (taken / 'BEFORE-SINTER.txt').exists()
    assert (taken.with_name(taken.name + '_2') / 'BEFORE-SINTER.txt').is_file()


def test_a_dropped_skill_with_nested_folders_leaves_no_folder_and_status_matches(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S', 'references/a.md': 'A', 'scripts/deep/b.py': 'B'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one']})
    assert world.run('install', '--apply', now=NOW)[0] == 0
    assert not (world.claude / 'skills' / 's').exists() and (world.claude / 'skills').is_dir()
    code, out = world.run('status')
    assert 'unknown' not in out and 'skills/s' not in out, out


def test_a_persons_file_in_a_dropped_skills_nested_folder_keeps_the_folders_and_status_lists_it(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S', 'references/a.md': 'A', 'scripts/b.py': 'B'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.live_file('skills/s/references/mine.md', 'mine')
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one']})
    assert world.run('install', '--apply', now=NOW)[0] == 0
    assert world.live_bytes('skills/s/references/mine.md') == b'mine'
    assert not (world.claude / 'skills/s/scripts').exists() and not (world.claude / 'skills/s/references/a.md').exists()
    assert 'skills/s' in world.run('status')[1]


def test_status_passes_over_skill_folders_empty_all_the_way_down(tmp_path):
    world = World(tmp_path)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    (world.claude / 'skills/old/references').mkdir(parents=True)
    (world.claude / 'skills/old/scripts/deep').mkdir(parents=True)
    (world.claude / 'skills/bare').mkdir()
    assert world.run('status', '--brief')[1] == ''
    assert 'unknown' not in world.run('status')[1]


def test_a_dropped_skill_folder_that_is_a_link_is_left_and_its_target_untouched(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S', 'references/a.md': 'A'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'keep.txt').write_text('keep')
    (world.claude / 'skills/s/references/a.md').unlink()
    (world.claude / 'skills/s/references').rmdir()
    try:
        (world.claude / 'skills/s/references').symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('no symlink right on this machine')
    world.machine({'root': 'C:/Dev', 'skills': [], 'rules': ['one']})
    world.run('install', '--apply', now=NOW)
    assert (outside / 'keep.txt').read_text() == 'keep'
    assert (world.claude / 'skills/s/references').is_symlink()


LATER = datetime(2026, 10, 15, 9, 31, 0)


def backup_folder(world, when=NOW, suffix=''):
    return world.claude / 'sinter' / 'backup' / (when.strftime('%Y-%m-%d_%H%M%S') + suffix)


def manifest(world, when=NOW, suffix='') -> dict:
    return json.loads((backup_folder(world, when, suffix) / 'apply.json').read_text(encoding='utf-8'))


def test_a_first_apply_writes_a_manifest_with_no_record_before(tmp_path):
    # j172 D5: the manifest a later rollback reads; a first apply's says there was no record
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    path = backup_folder(world) / 'apply.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    assert path.read_bytes() == (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    assert data['record_before'] is None and data['from_commit'] is None
    assert data['to_commit'] == plan.load_record(world.claude).commit
    assert data['items'][0] == {'id': 'skills/s/SKILL.md', 'kind': 'file', 'action': 'add', 'old_sha': None,
                                'new_sha': plan.sha(b'S')}
    assert data['items'][-1]['id'] == 'CLAUDE.md' and data['items'][-1]['action'] == 'add'


def test_the_manifest_lists_each_file_write_in_write_order(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S', 'a.py': 'A', 'b.py': 'B'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    before = (world.claude / 'sinter' / 'installed.json').read_bytes()
    world.sinter_file('skills/s/skill/a.py', 'A2')
    (world.sinter / 'skills' / 's' / 'skill' / 'b.py').unlink()
    world.sinter_file('skills/s/skill/c.py', 'C')
    assert world.run('install', '--apply', now=LATER)[0] == 0
    data = manifest(world, LATER)
    assert data['record_before'].encode('utf-8') == before
    assert data['from_commit'] == data['to_commit'] == plan.load_record(world.claude).commit
    assert data['items'] == [
        {'id': 'skills/s/a.py', 'kind': 'file', 'action': 'replace', 'old_sha': plan.sha(b'A'),
         'new_sha': plan.sha(b'A2')},
        {'id': 'skills/s/c.py', 'kind': 'file', 'action': 'add', 'old_sha': None, 'new_sha': plan.sha(b'C')},
        {'id': 'skills/s/b.py', 'kind': 'file', 'action': 'remove', 'old_sha': plan.sha(b'B'), 'new_sha': None}]


def test_the_manifest_keeps_the_record_before_byte_for_byte(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    record = world.claude / 'sinter' / 'installed.json'
    odd = json.dumps(json.loads(record.read_text(encoding='utf-8')), indent=4).replace('\n', '\r\n') + '\r\n'
    record.write_bytes(odd.encode('utf-8'))  # another writer's layout: kept as it is
    world.sinter_file('skills/s/skill/SKILL.md', 'S2')
    assert world.run('install', '--apply', now=LATER)[0] == 0
    assert manifest(world, LATER)['record_before'].encode('utf-8') == odd.encode('utf-8')


def test_the_manifest_holds_each_changed_setting_before_and_after(tmp_path):
    world = World(tmp_path)
    world.shared({'env': {'A': '1', 'B': 'x', 'D': 'same'}, 'permissions': {'allow': ['one']}})
    world.settings({'theirs': True})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.shared({'env': {'A': '2', 'C': 'new', 'D': 'same'}, 'permissions': {'allow': ['one', 'two']}})
    assert world.run('install', '--apply', now=LATER)[0] == 0
    found = {item['id']: item for item in manifest(world, LATER)['items'] if item['kind'] == 'setting'}

    def entry(path, **values):
        return {'id': 'settings:' + '.'.join(path), 'kind': 'setting', 'path': path, 'hook': False, **values}
    assert found == {'settings:env.A': entry(['env', 'A'], old='1', new='2'),
                     'settings:env.B': entry(['env', 'B'], old='x'),
                     'settings:env.C': entry(['env', 'C'], new='new'),
                     'settings:permissions.allow': entry(['permissions', 'allow'], old=['one'], new=['one', 'two'])}


def test_the_manifest_holds_the_machine_list_copy_when_written(tmp_path):
    world = World(tmp_path)
    source = tmp_path / 'mine.json'
    mine = {'base': 'home', 'system': 'windows', 'python': 'python', 'skills': [], 'third_party': [],
            'rules': ['one'], 'settings': {}}
    source.write_text(json.dumps(mine), encoding='utf-8')
    assert world.run('install', '--machine-file', str(source), '--apply', now=NOW)[0] == 0
    first = source.read_bytes()
    lists = [item for item in manifest(world)['items'] if item['kind'] == 'machine_list']
    assert lists == [{'id': 'sinter/machine.json', 'kind': 'machine_list', 'old_sha': None, 'new_sha': plan.sha(first)}]
    source.write_text(json.dumps({**mine, 'rules': []}), encoding='utf-8')
    code, out = world.run('install', '--machine-file', str(source), '--apply', now=LATER)
    assert code == 0, out
    data = manifest(world, LATER)
    assert data['items'][-1] == {'id': 'sinter/machine.json', 'kind': 'machine_list', 'old_sha': plan.sha(first),
                                 'new_sha': plan.sha(source.read_bytes())}
    assert (backup_folder(world, LATER) / 'sinter' / 'machine.json').read_bytes() == first


def test_applies_in_one_second_each_get_a_new_backup_folder(tmp_path):
    # j172 M5: a rollback reads one apply's manifest, so no apply writes into another's folder
    world = World(tmp_path)
    world.shared({'env': {'A': '0'}})
    for count in range(3):
        world.shared({'env': {'A': str(count)}})
        flags = ['--machine', 'home'] if count == 0 else []
        assert world.run('install', '--apply', *flags, now=NOW)[0] == 0
    names = sorted(path.name for path in (world.claude / 'sinter' / 'backup').iterdir())
    assert names == ['2026-10-15_093000', '2026-10-15_093000_2', '2026-10-15_093000_3']
    assert manifest(world, suffix='_3')['items'] == [
        {'id': 'settings:env.A', 'kind': 'setting', 'path': ['env', 'A'], 'hook': False, 'old': '1', 'new': '2'}]


def test_an_unmarked_folder_of_the_same_second_is_never_written_into(tmp_path):
    world = World(tmp_path)
    world.shared({'env': {'A': '1'}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    taken = backup_folder(world, LATER)
    taken.mkdir()
    (taken / 'note.txt').write_text('an uninstall', encoding='utf-8')
    world.shared({'env': {'A': '2'}})
    assert world.run('install', '--apply', now=LATER)[0] == 0
    assert sorted(path.name for path in taken.iterdir()) == ['note.txt']
    assert (backup_folder(world, LATER, '_2') / 'apply.json').is_file()


def failing_on(name):
    from sinterlib import apply as applying
    real = applying.write_bytes

    def failing(path, data):
        if path.name == name:
            raise OSError('locked')
        real(path, data)
    return failing


def test_an_interrupted_apply_says_check_fail_where_it_stopped_and_keeps_its_manifest(tmp_path, monkeypatch):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    world.shared({'env': {'A': '1'}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.shared({'env': {'A': '2'}})
    world.sinter_file('skills/s/skill/SKILL.md', 'S2')
    from sinterlib import apply as applying
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    code, out = world.run('install', '--apply', now=LATER)
    assert code == 1
    assert out.splitlines()[-1] == ('Check: FAIL: stopped at settings.json: locked. Run the same install again, '
                                    'or sinter.py rollback.')
    assert world.live_bytes('skills/s/SKILL.md') == b'S2'  # the part written before the stop
    assert [item['id'] for item in manifest(world, LATER)['items']] == ['skills/s/SKILL.md', 'settings:env.A']


def test_an_interrupted_first_apply_names_no_rollback(tmp_path, monkeypatch):
    # a first install has no record to go back to: rollback would refuse, so the line never names it
    world = World(tmp_path)
    world.shared({'env': {'A': '1'}})
    from sinterlib import apply as applying
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1
    assert out.splitlines()[-1] == 'Check: FAIL: stopped at settings.json: locked. Run the same install again.'
    assert manifest(world)['record_before'] is None


def test_an_apply_that_writes_and_checks_clean_ends_check_pass(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass'


THIRD = datetime(2026, 10, 15, 9, 32, 0)


def own_list(tmp_path):
    source = tmp_path / 'mine.json'
    source.write_text(json.dumps({'base': 'home', 'system': 'windows', 'python': 'python', 'skills': [],
                                  'third_party': [], 'rules': ['one'], 'settings': {}}), encoding='utf-8')
    return source


def test_a_sandbox_apply_with_a_list_file_holds_the_rule_in_the_manifests_list_item(tmp_path):
    # j172 I1: the sandbox rule goes into the local list inside the apply, so new_sha is the live list's
    world = World(tmp_path)
    world.sinter_file('rules/sandbox.md', '# Sandboxed\n')
    code, out = world.run('install', '--machine-file', str(own_list(tmp_path)), '--sandbox', '--apply', now=NOW)
    assert code == 0, out
    live = world.claude / 'sinter' / 'machine.json'
    assert json.loads(live.read_text(encoding='utf-8'))['rules'] == ['one', 'sandbox']
    lists = [item for item in manifest(world)['items'] if item['kind'] == 'machine_list']
    assert lists == [{'id': 'sinter/machine.json', 'kind': 'machine_list', 'old_sha': None,
                      'new_sha': plan.sha(live.read_bytes())}]


def test_a_sandbox_apply_on_the_recorded_local_list_is_a_manifest_item_with_its_old_bytes(tmp_path):
    world = World(tmp_path)
    world.sinter_file('rules/sandbox.md', '# Sandboxed\n')
    assert world.run('install', '--machine-file', str(own_list(tmp_path)), '--apply', now=NOW)[0] == 0
    live = world.claude / 'sinter' / 'machine.json'
    before = live.read_bytes()
    code, out = world.run('install', '--sandbox', '--apply', now=LATER)
    assert code == 0, out
    assert json.loads(live.read_text(encoding='utf-8'))['rules'] == ['one', 'sandbox']
    lists = [item for item in manifest(world, LATER)['items'] if item['kind'] == 'machine_list']
    assert lists == [{'id': 'sinter/machine.json', 'kind': 'machine_list', 'old_sha': plan.sha(before),
                      'new_sha': plan.sha(live.read_bytes())}]
    assert (backup_folder(world, LATER) / 'sinter' / 'machine.json').read_bytes() == before


def test_an_interrupted_apply_that_wrote_nothing_names_no_rollback(tmp_path, monkeypatch):
    # j172 I2: no folder of its own, so rollback would undo the apply before it
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.sinter_file('skills/s/skill/SKILL.md', 'S2')
    assert world.run('install', '--apply', now=LATER)[0] == 0
    from sinterlib import apply as applying
    monkeypatch.setattr(applying, 'write_bytes', failing_on('installed.json'))
    code, out = world.run('install', '--apply', now=THIRD)
    assert code == 1
    assert out.splitlines()[-1] == 'Check: FAIL: stopped at sinter/installed.json: locked. Run the same install again.'
    assert not backup_folder(world, THIRD).exists()


def another_session_writes_settings(world, monkeypatch, settings_text):
    """While SKILL.md is written, another session rewrites settings.json (review M1)."""
    from sinterlib import apply as applying
    real = applying.write_bytes

    def write(path, data):
        if path.name == 'SKILL.md':
            (world.claude / 'settings.json').write_text(settings_text(), encoding='utf-8')
        real(path, data)
    monkeypatch.setattr(applying, 'write_bytes', write)


def test_a_settings_change_made_while_the_files_are_written_is_kept(tmp_path, monkeypatch):
    # j172 M1: settings.json read again just before its write; the early read kept for the refusal and `old`
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    world.shared({'env': {'A': '1'}})
    world.settings({'theirs': True})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.shared({'env': {'A': '2'}})
    world.sinter_file('skills/s/skill/SKILL.md', 'S2')
    another_session_writes_settings(world, monkeypatch,
                                    lambda: json.dumps({**world.settings(), 'model': 'theirs'}, indent=2))
    code, out = world.run('install', '--apply', now=LATER)
    assert code == 0, out
    assert world.settings()['model'] == 'theirs' and world.settings()['env']['A'] == '2'
    assert world.settings()['theirs'] is True
    assert [item.get('old') for item in manifest(world, LATER)['items'] if item['kind'] == 'setting'] == ['1']


def test_a_settings_file_unreadable_at_its_write_stops_the_apply_there(tmp_path, monkeypatch):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    world.shared({'env': {'A': '1'}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    world.shared({'env': {'A': '2'}})
    world.sinter_file('skills/s/skill/SKILL.md', 'S2')
    another_session_writes_settings(world, monkeypatch, lambda: '{not json')
    from sinterlib import apply as applying
    undo, asked = applying.undo_command, []
    monkeypatch.setattr(applying, 'undo_command', lambda ctx, made: asked.append(made) or undo(ctx, made))
    code, out = world.run('install', '--apply', now=LATER)
    assert code == 1
    assert len(asked) == 1  # review T13a M5: the stopped line asks once (each call reads the manifest)
    last = out.splitlines()[-1]
    assert last.startswith('Check: FAIL: stopped at settings.json: The settings file cannot be read: '), last
    assert last.endswith('. Run the same install again, or sinter.py rollback.') and 'Nothing was written' not in last
    assert (world.claude / 'settings.json').read_text(encoding='utf-8') == '{not json'


def test_a_retried_first_apply_names_the_first_folder_as_before_sinter(tmp_path, monkeypatch):
    # j172 M5: the retry's own folder holds Sinter's part-written files; the true originals are in the first one
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    world.shared({'env': {'A': '1'}})
    world.settings({'theirs': True})
    from sinterlib import apply as applying
    real = applying.write_bytes
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 1
    assert world.live_bytes('skills/s/SKILL.md') == b'S'  # part written: a retry's folder would hold it as original
    monkeypatch.setattr(applying, 'write_bytes', real)
    code, out = world.run('install', '--machine', 'home', '--apply', now=LATER)
    assert code == 0, out
    assert plan.load_record(world.claude).before_sinter == backup_folder(world).name
    assert (backup_folder(world, LATER) / 'skills' / 's' / 'SKILL.md').read_bytes() == b'S'


def test_a_first_apply_after_an_uninstall_names_its_own_folder_as_before_sinter(tmp_path):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    code, out = world.run('uninstall', '--apply', now=LATER)
    assert code == 0, out
    assert world.run('install', '--machine', 'home', '--apply', now=THIRD)[0] == 0
    assert plan.load_record(world.claude).before_sinter == backup_folder(world, THIRD).name


def test_a_discarded_edit_puts_the_live_value_in_the_manifest_not_the_recorded_one(tmp_path):
    # j172 review M6: `old` is the live entry before the write
    world = World(tmp_path)
    world.shared({'env': {'A': '1'}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    settings = world.settings()
    settings['env']['A'] = 'mine'
    world.settings(settings)
    world.shared({'env': {'A': '2'}})
    code, out = world.run('install', '--apply', '--discard', 'settings:env.A', now=LATER)
    assert code == 0, out
    assert manifest(world, LATER)['items'] == [
        {'id': 'settings:env.A', 'kind': 'setting', 'path': ['env', 'A'], 'hook': False, 'old': 'mine', 'new': '2'}]


def test_a_stop_at_the_very_first_live_write_leaves_the_manifest(tmp_path, monkeypatch):
    world = World(tmp_path)
    skill(world, {'SKILL.md': 'S'})
    from sinterlib import apply as applying
    monkeypatch.setattr(applying, 'write_bytes', failing_on('SKILL.md'))
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1
    assert out.splitlines()[-1] == 'Check: FAIL: stopped at skills/s/SKILL.md: locked. Run the same install again.'
    assert world.live_bytes('skills/s/SKILL.md') is None
    assert manifest(world)['items'][0]['id'] == 'skills/s/SKILL.md'


def test_old_first_backup_mark_marks_a_backup(tmp_path, monkeypatch):
    """A first-apply folder an old install marked still counts: listed, and kept by the prune."""
    from sinterlib import apply as applying
    monkeypatch.setattr(applying, 'FIRST_BACKUP_MARK', 'NEWMARK.txt')
    monkeypatch.setattr(applying, 'FORMER_FIRST_BACKUP_MARK', 'OLDMARK.txt')
    world = World(tmp_path)
    root = world.claude / 'sinter' / 'backup'
    for day in range(1, 26):
        (root / f'2026-09-{day:02d}_000000').mkdir(parents=True)
    (root / '2026-09-03_000000' / 'OLDMARK.txt').write_text('old', encoding='utf-8')
    (root / '2026-09-05_000000' / 'NEWMARK.txt').write_text('new', encoding='utf-8')
    assert [path.name for path in applying.marked_backups(world.claude)] == ['2026-09-03_000000', '2026-09-05_000000']
    applying.prune_backups(world.claude)
    kept = sorted(path.name for path in root.iterdir())
    assert len(kept) == 22 and '2026-09-03_000000' in kept and '2026-09-05_000000' in kept

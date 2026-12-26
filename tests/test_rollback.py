"""sinter.py rollback (j172 D5): the newest backup folder's apply undone from its own manifest; a second one redoes it."""
import json
import os
from datetime import datetime

from helpers import World, held

NOW = datetime(2026, 10, 15, 9, 30, 0)
LATER = datetime(2026, 10, 15, 9, 31, 0)
LATEST = datetime(2026, 10, 15, 9, 32, 0)
LAST = datetime(2026, 10, 15, 9, 33, 0)
STAMP = '%Y-%m-%d_%H%M%S'
CLAUDE_MD_TEXT = '# One\n\nText.\n'
NOTHING = 'The last change here was {what}: nothing to roll back (sinter.py uninstall removes Sinter).'


def state(world) -> dict:
    """Every file and folder under the config dir but the backups and the main tool's name (the user's choice, which a
    rollback leaves): path -> bytes (a folder: None)."""
    root = world.claude / 'sinter' / 'backup'
    choice = world.claude / 'sinter' / 'main-tool.txt'
    return {path.relative_to(world.claude).as_posix(): path.read_bytes() if path.is_file() else None
            for path in world.claude.rglob('*') if path not in (root, choice) and root not in path.parents}


def backups(world) -> list:
    root = world.claude / 'sinter' / 'backup'
    return sorted(path.name for path in root.iterdir()) if root.is_dir() else []


def folder(world, when, suffix=''):
    return world.claude / 'sinter' / 'backup' / (when.strftime(STAMP) + suffix)


def manifest(world, when, suffix='') -> dict:
    return json.loads((folder(world, when, suffix) / 'apply.json').read_text(encoding='utf-8'))


def failing_on(name):
    from sinterlib import apply as applying
    real = applying.write_bytes

    def failing(path, data):
        if path.name == name:
            raise OSError('locked')
        real(path, data)
    return failing


def first_install(world, when=NOW):
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('skills/s/skill/a.py', 'A')
    world.sinter_file('skills/s/skill/b.py', 'B')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']})
    world.shared({'env': {'A': '1', 'B': 'x'}, 'permissions': {'allow': ['one']}})
    world.settings({'theirs': True})
    code, out = world.run('install', '--machine', 'home', '--apply', now=when)
    assert code == 0, out
    return state(world)


def change_sinter(world):
    """Every kind of item: a replaced, an added and a removed file, a new skill, CLAUDE.md, a changed, a removed and
    an added setting, a list-valued owned setting."""
    world.sinter_file('skills/s/skill/a.py', 'A2')
    world.sinter_file('skills/s/skill/c.py', 'C')
    (world.sinter / 'skills' / 's' / 'skill' / 'b.py').unlink()
    world.sinter_file('skills/t/skill/SKILL.md', 'T')
    world.machine({'root': 'C:/Dev', 'skills': ['s', 't'], 'rules': ['one']})
    world.sinter_file('rules/one.md', CLAUDE_MD_TEXT.replace('Text.', 'Text two.'))
    world.shared({'env': {'A': '2', 'C': 'new'}, 'permissions': {'allow': ['one', 'two']}})


def two_installs(world, first=NOW, second=LATER) -> tuple:
    """(state after the first install, after the second)."""
    before = first_install(world, first)
    change_sinter(world)
    code, out = world.run('install', '--apply', now=second)
    assert code == 0, out
    after = state(world)
    assert after != before
    return before, after


def test_a_rollback_puts_every_kind_of_item_back_byte_for_byte(tmp_path):
    world = World(tmp_path)
    before, _ = two_installs(world)
    assert world.live_bytes('skills/t/SKILL.md') == b'T' and world.live_bytes('skills/s/b.py') is None
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 0, out
    lines = out.splitlines()
    assert lines[0].startswith('Undo the install of 2026-10-15_093100 (') and lines[-1] == 'Check: pass'
    assert state(world) == before  # added file and skill folder gone, replaced and removed back, settings, record
    assert world.settings()['theirs'] is True
    assert 'Extensions and the side bar are outside the install record: rollback leaves them as they are.' in lines


def test_a_rollback_puts_the_machine_list_copy_back_byte_for_byte(tmp_path):
    world = World(tmp_path)
    source = tmp_path / 'mine.json'
    mine = {'base': 'home', 'system': 'windows', 'python': 'python', 'skills': [], 'third_party': [],
            'rules': ['one'], 'settings': {}}
    source.write_text(json.dumps(mine), encoding='utf-8')
    assert world.run('install', '--machine-file', str(source), '--apply', now=NOW)[0] == 0
    before = state(world)
    source.write_text(json.dumps({**mine, 'rules': [], 'settings': {'env': {'X': '1'}}}), encoding='utf-8')
    code, out = world.run('install', '--machine-file', str(source), '--apply', now=LATER)
    assert code == 0, out
    assert state(world) != before
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 0, out
    assert state(world) == before


def test_a_rollback_without_apply_writes_nothing(tmp_path):
    world = World(tmp_path)
    _, after = two_installs(world)
    names = backups(world)
    code, out = world.run('rollback', now=LATEST)
    assert code == 0, out
    lines = out.splitlines()
    assert lines[0].startswith('Undo the install of 2026-10-15_093100 (')
    assert any(line.split() == ['remove', 'skills/t/SKILL.md'] for line in lines)
    assert any(line.split() == ['put', 'back', 'settings:permissions.allow'] for line in lines)
    assert any(line.startswith('The next install puts ') for line in lines)
    assert lines[-1] == 'Roll it back: sinter.py rollback --apply'
    assert state(world) == after and backups(world) == names


def test_a_record_written_since_by_an_install_that_wrote_no_file_is_named(tmp_path):
    world = World(tmp_path)  # final M2: rollback targets the last install that wrote a file; the later record goes too
    version = world.sinter / 'VERSION'
    version.write_text('a' * 40 + ' 2026-10-15\n', encoding='utf-8')
    first_install(world)
    change_sinter(world)
    version.write_text('b' * 40 + ' 2026-10-15\n', encoding='utf-8')
    assert world.run('install', '--apply', now=LATER)[0] == 0
    version.write_text('c' * 40 + ' 2026-10-15\n', encoding='utf-8')
    code, out = world.run('install', '--apply', now=LATEST)
    assert code == 0 and 'Nothing to write; the record is up to date.' in out, out
    assert backups(world)[-1] == folder(world, LATER).name
    line = ('The record was written again since that change, at ccccccc, by an install that wrote no file: the '
            'rollback puts back the record from before that change.')
    for args in (('rollback',), ('rollback', '--apply')):
        code, out = world.run(*args, now=LAST)
        lines = out.splitlines()
        assert code == 0 and line in lines, out
        assert 'The next install puts ccccccc back. To stay back: git checkout aaaaaaa' in lines, out
    code, out = world.run('rollback', now=LAST)  # the redo: its record is the one the rollback replaced
    assert code == 0 and line not in out.splitlines(), out


def test_a_canary_is_never_told_to_install_with_unproven(tmp_path, monkeypatch):
    from sinterlib import proven
    world = World(tmp_path)  # final M8: the install gate never applies on a canary
    version = world.sinter / 'VERSION'
    version.write_text('a' * 40 + ' 2026-10-15\n', encoding='utf-8')
    first_install(world)
    change_sinter(world)
    world.machine({'root': 'C:/Dev', 'skills': ['s', 't'], 'rules': ['one'], 'canary': True})
    version.write_text('b' * 40 + ' 2026-10-15\n', encoding='utf-8')
    assert world.run('install', '--apply', now=LATER)[0] == 0
    monkeypatch.setattr(proven, 'origin_good', lambda sinter: 'b' * 40)
    monkeypatch.setattr(proven, '_is_ancestor', lambda sinter, older, newer: False)
    code, out = world.run('rollback', now=LATEST)
    assert code == 0 and 'The next install puts bbbbbbb back. To stay back: git checkout aaaaaaa' in out.splitlines(), out


def test_a_discard_goes_with_apply_and_names_an_item_of_the_rollback(tmp_path):
    world = World(tmp_path)
    _, after = two_installs(world)
    names = backups(world)
    assert world.run('rollback', '--discard', 'skills/s/a.py', now=LATEST) == (1, '--discard goes with --apply.\n')
    code, out = world.run('rollback', '--apply', '--discard', 'skills/s/nope.py', now=LATEST)
    assert code == 1 and 'skills/s/nope.py' in out
    assert state(world) == after and backups(world) == names


def test_a_file_edited_since_the_install_refuses_until_discarded_and_the_edit_is_kept(tmp_path):
    world = World(tmp_path)
    before, _ = two_installs(world)
    world.live_file('skills/s/a.py', 'mine')
    names = backups(world)
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 1 and 'skills/s/a.py' in out and 'nothing was written' in out
    assert backups(world) == names and world.live_bytes('skills/s/a.py') == b'mine'
    code, out = world.run('rollback', '--apply', '--discard', 'skills/s/a.py', now=LATEST)
    assert code == 0, out
    assert state(world) == before
    assert (folder(world, LATEST) / 'skills' / 's' / 'a.py').read_bytes() == b'mine'


def test_an_owned_setting_edited_since_the_install_refuses_until_discarded(tmp_path):
    world = World(tmp_path)
    before, _ = two_installs(world)
    live = world.settings()
    live['permissions']['allow'].append('mine')
    world.settings(live)
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 1 and 'settings:permissions.allow' in out and 'nothing was written' in out
    assert world.settings()['permissions']['allow'] == ['one', 'two', 'mine']
    code, out = world.run('rollback', '--apply', '--discard', 'settings:permissions.allow', now=LATEST)
    assert code == 0, out
    assert state(world) == before


def test_a_removed_path_made_again_refuses_until_discarded(tmp_path):
    world = World(tmp_path)
    before, _ = two_installs(world)
    world.live_file('skills/s/b.py', 'mine')
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 1 and 'skills/s/b.py' in out and 'nothing was written' in out
    code, out = world.run('rollback', '--apply', '--discard', 'skills/s/b.py', now=LATEST)
    assert code == 0, out
    assert state(world) == before


def test_a_removed_path_made_again_as_a_folder_refuses_even_with_discard(tmp_path):
    # T2 M2: a file cannot be written over a folder, and the folder is the user's: refused before any write
    world = World(tmp_path)
    _, after = two_installs(world)
    world.live_file('skills/s/b.py/mine.txt', 'mine')
    after['skills/s/b.py'], after['skills/s/b.py/mine.txt'] = None, b'mine'
    names = backups(world)
    code, out = world.run('rollback', now=LATEST)
    assert code == 0 and 'skills/s/b.py' in out.split('Not a file now')[1], out
    for extra in ([], ['--discard', 'skills/s/b.py']):
        code, out = world.run('rollback', '--apply', *extra, now=LATEST)
        assert code == 1 and out.startswith('Not a file now, so nothing was written: skills/s/b.py.'), out
        assert state(world) == after and backups(world) == names


def test_a_keep_local_mark_made_since_the_install_is_named_as_going(tmp_path):
    # T2 M4: keep-local rewrites the record without a backup; the record put back drops the mark
    world = World(tmp_path)
    before, _ = two_installs(world)
    assert world.run('keep-local', 'skills/mine')[0] == 0
    line = ('The record put back drops keep-local marks made since that change: skills/mine. Mark each again after: '
            'sinter.py keep-local <path>.')
    for extra in ([], ['--apply']):
        code, out = world.run('rollback', *extra, now=LATEST)
        assert code == 0 and line in out.splitlines(), out
    assert state(world) == before


def test_a_newest_folder_without_a_manifest_is_refused(tmp_path):
    # an older Sinter's install: its folder holds no apply.json, and it wrote the record after making the folder
    world = World(tmp_path)
    _, after = two_installs(world)
    older = folder(world, LATEST)
    older.mkdir()
    (older / 'skills').mkdir()
    record = world.claude / 'sinter' / 'installed.json'
    made = older.stat().st_mtime
    os.utime(record, (made + 60, made + 60))
    code, out = world.run('rollback', '--apply', now=LAST)
    assert code == 1 and 'an install by older Sinter' in out and older.as_posix() in out, out
    assert 'Nothing was written' in out
    assert state(world) == after


def test_a_newest_folder_a_change_stopped_in_before_its_manifest_is_looked_past(tmp_path):
    # Final M3: killed between making its folder and writing apply.json, so it wrote nothing live
    world = World(tmp_path)
    before, _ = two_installs(world)
    stopped = folder(world, LATEST)
    stopped.mkdir()
    (stopped / 'skills').mkdir()
    record = world.claude / 'sinter' / 'installed.json'
    made = stopped.stat().st_mtime
    os.utime(record, (made - 60, made - 60))
    code, out = world.run('rollback', now=LAST)
    assert code == 0 and f'Skipped {stopped.as_posix()}' in out, out
    code, out = world.run('rollback', '--apply', now=LAST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert out.splitlines()[0].startswith('Undo the install of 2026-10-15_093100 (')
    assert state(world) == before


def test_an_uninstall_stopped_part_way_is_never_looked_past(tmp_path, monkeypatch):
    # its folder holds no apply.json and the record stays, but it wrote live files: its mark refuses
    world = World(tmp_path)
    two_installs(world)
    from sinterlib import apply as applying
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    assert world.run('uninstall', '--apply', now=LATEST)[0] == 1
    monkeypatch.undo()
    after = state(world)
    code, out = world.run('rollback', '--apply', now=LAST)
    assert code == 1 and 'an uninstall stopped part way' in out and folder(world, LATEST).as_posix() in out, out
    assert state(world) == after


def test_a_backup_that_cannot_be_written_stops_the_install_and_leaves_no_folder(tmp_path, monkeypatch):
    # Final M3: an OSError making the backup (disk full) is a Check: FAIL line; the half folder goes
    world = World(tmp_path)
    before = first_install(world)
    change_sinter(world)
    names = backups(world)
    from sinterlib import apply as applying

    def full(data):
        raise OSError('disk full')
    monkeypatch.setattr(applying, 'prune_backups', full)
    code, out = world.run('install', '--apply', now=LATER)
    assert code == 1
    assert out.splitlines()[-1] == ('Check: FAIL: stopped at backup: disk full. Nothing was written. Run the same '
                                    'install again.'), out
    assert backups(world) == names and state(world) == before


def test_a_first_install_is_refused(tmp_path):
    world = World(tmp_path)
    after = first_install(world)
    code, out = world.run('rollback', '--apply', now=LATER)
    assert (code, out) == (1, NOTHING.format(what='a first install') + '\n')
    assert state(world) == after


def test_a_first_install_stopped_part_way_is_named_as_such(tmp_path, monkeypatch):
    world = World(tmp_path)  # final M6: no record yet, so uninstall would say Sinter is not installed
    from sinterlib import apply as applying
    real = applying.write_bytes
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    try:
        first_install(world)
    except AssertionError:
        pass
    monkeypatch.setattr(applying, 'write_bytes', real)
    assert not (world.claude / 'sinter' / 'installed.json').exists()
    stopped = state(world)
    code, out = world.run('rollback', '--apply', now=LATER)
    assert (code, out) == (1, 'A first install stopped part way: run the same install again.\n')
    assert state(world) == stopped


def test_an_uninstall_is_refused(tmp_path):
    world = World(tmp_path)
    two_installs(world)
    code, out = world.run('uninstall', '--apply', now=LATEST)
    assert code == 0, out
    after = state(world)
    code, out = world.run('rollback', '--apply', now=LAST)
    assert (code, out) == (1, NOTHING.format(what='an uninstall') + '\n')
    assert state(world) == after


def test_an_antigravity_record_is_refused(tmp_path):
    world = World(tmp_path)
    record = world.home / '.gemini' / 'sinter' / 'installed.json'
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({'machine': 'home', 'harness': 'antigravity'}), encoding='utf-8')
    code, out = world.run('rollback', '--apply', now=NOW)
    assert (code, out) == (1, 'rollback does not work for Antigravity yet. Nothing was written.\n')


def test_a_damaged_record_is_put_back_by_a_rollback(tmp_path):
    world = World(tmp_path)  # final M5: rollback reads the record as bytes only; it is the command that mends it
    before, _ = two_installs(world)
    record = world.claude / 'sinter' / 'installed.json'
    record.write_bytes(b'{"machine": "home", broken')
    code, out = world.run('install', now=LATEST)
    assert code == 1, out  # the parsed load still refuses everything else
    code, out = world.run('rollback', now=LATEST)
    assert code == 0 and out.splitlines()[-1] == 'Roll it back: sinter.py rollback --apply', out
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert state(world) == before


def test_no_record_is_refused(tmp_path):
    world = World(tmp_path)
    code, out = world.run('rollback', now=NOW)
    assert code == 1 and out.startswith('Sinter is not installed here: no install record at ')
    assert not (world.claude / 'sinter').exists()


def test_an_interrupted_rollback_finishes_on_the_next_run_and_the_next_redoes(tmp_path, monkeypatch):
    world = World(tmp_path)
    before, after = two_installs(world)
    from sinterlib import apply as applying
    real = applying.write_bytes
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 1
    assert out.splitlines()[-1] == ('Check: FAIL: stopped at settings.json: locked. Run sinter.py rollback --apply '
                                    'again to finish.')
    stopped = state(world)  # T2 M6: reverse order, the record last: CLAUDE.md back, settings.json and after it not
    assert stopped['CLAUDE.md'] == before['CLAUDE.md'] != after['CLAUDE.md']
    for each in ('settings.json', 'sinter/installed.json', 'skills/s/a.py'):
        assert stopped[each] == after[each] != before[each], each
    monkeypatch.setattr(applying, 'write_bytes', real)
    code, out = world.run('rollback', '--apply', now=LAST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert state(world) == before
    code, out = world.run('rollback', '--apply', now=LAST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert state(world) == after


def test_an_install_after_a_stopped_rollback_refuses_until_it_is_finished(tmp_path, monkeypatch):
    world = World(tmp_path)  # final M1: else the half-reverted files plan as edited and adopt offers the old bytes
    two_installs(world)
    from sinterlib import apply as applying
    real = applying.write_bytes
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 1, out
    monkeypatch.setattr(applying, 'write_bytes', real)
    stopped = state(world)
    refusal = (f'A rollback stopped part way ({folder(world, LATEST)}): finish it first with sinter.py rollback --apply. '
               f'Nothing was written.\n')
    for args in (('install',), ('install', '--apply')):
        code, out = world.run(*args, now=LAST)
        assert (code, out) == (1, refusal), args
        assert state(world) == stopped
    with held(monkeypatch, folder(world, LATEST) / applying.MANIFEST):  # held: no sign that nothing was stopped
        code, out = world.run('install', '--apply', now=LAST)
    assert code == 1 and f'{applying.MANIFEST} is there but cannot be read' in out, out
    assert state(world) == stopped
    code, out = world.run('rollback', '--apply', now=LAST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    code, out = world.run('install', now=LAST)
    assert code == 0 and 'stopped part way' not in out, out


def test_finishing_a_stopped_rollback_over_an_edit_keeps_the_edit(tmp_path, monkeypatch):
    # T2 M5: --discard while finishing; the user's settings.json kept in the stopped rollback's discarded/
    world = World(tmp_path)
    before, _ = two_installs(world)
    from sinterlib import apply as applying
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    assert world.run('rollback', '--apply', now=LATEST)[0] == 1
    monkeypatch.undo()
    live = world.settings()
    live['permissions']['allow'].append('mine')
    world.settings(live)
    mine = (world.claude / 'settings.json').read_bytes()
    code, out = world.run('rollback', '--apply', now=LAST)
    assert code == 1 and 'settings:permissions.allow' in out and 'nothing was written' in out, out
    code, out = world.run('rollback', '--apply', '--discard', 'settings:permissions.allow', now=LAST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert f'Finishing the rollback stopped part way: {folder(world, LATEST).as_posix()}' in out.splitlines()
    assert state(world) == before
    assert (folder(world, LATEST) / 'discarded' / 'settings.json').read_bytes() == mine


def test_hook_entries_added_removed_and_replaced_go_back(tmp_path):
    # T2 M5: a hook entry, keyed by its command, is Sinter's most common setting
    world = World(tmp_path)

    def hook(name, timeout=30):
        return {'type': 'command', 'command': f'{{python}} "{{claude}}/hooks/{name}.py"', 'timeout': timeout}
    for name in ('h', 'g', 'k'):
        world.sinter_file(f'hooks/{name}.py', name.upper())
    world.shared({'hooks': {'SessionStart': [{'matcher': 'compact', 'hooks': [hook('h'), hook('g')]}]}})
    world.settings({'hooks': {'SessionStart': [{'matcher': 'startup', 'hooks': [{'type': 'command',
                                                                                 'command': 'mine'}]}]}})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    before = state(world)
    world.shared({'hooks': {'SessionStart': [{'matcher': 'compact', 'hooks': [hook('h', 60), hook('k')]}]}})
    assert world.run('install', '--apply', now=LATER)[0] == 0
    after = state(world)
    hooks = sorted((item['id'].split('/hooks/')[1], 'old' in item, 'new' in item)
                   for item in manifest(world, LATER)['items'] if item.get('hook'))
    assert hooks == [('g.py"', True, False), ('h.py"', True, True), ('k.py"', False, True)]
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert state(world) == before
    assert world.settings()['hooks']['SessionStart'][0]['hooks'] == [{'type': 'command', 'command': 'mine'}]
    assert world.run('rollback', '--apply', now=LAST)[0] == 0 and state(world) == after


def test_a_rollback_undoes_the_part_an_interrupted_install_wrote(tmp_path, monkeypatch):
    world = World(tmp_path)
    before = first_install(world)
    change_sinter(world)
    from sinterlib import apply as applying
    real = applying.write_bytes
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    code, out = world.run('install', '--apply', now=LATER)
    assert code == 1 and out.splitlines()[-1].startswith('Check: FAIL: stopped at settings.json'), out
    assert world.live_bytes('skills/s/a.py') == b'A2'
    monkeypatch.setattr(applying, 'write_bytes', real)
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert state(world) == before


def test_stopped_installs_run_again_then_rolled_back_are_undone_whole(tmp_path, monkeypatch):
    # Final I1: each retry carries the stopped run's written items (a chain of two stops),
    # so one rollback puts back the machine as it was before the FIRST attempt; a second redoes the finished install.
    world = World(tmp_path)
    before = first_install(world)
    change_sinter(world)
    from sinterlib import apply as applying
    real = applying.write_bytes
    monkeypatch.setattr(applying, 'write_bytes', failing_on('c.py'))
    code, out = world.run('install', '--apply', now=LATER)
    assert code == 1 and out.splitlines()[-1].startswith('Check: FAIL: stopped at skills/s/c.py'), out
    assert world.live_bytes('skills/s/a.py') == b'A2'
    monkeypatch.setattr(applying, 'write_bytes', real)
    monkeypatch.setattr(applying, 'write_bytes', failing_on('settings.json'))
    code, out = world.run('install', '--apply', now=LATEST)
    assert code == 1 and out.splitlines()[-1].startswith('Check: FAIL: stopped at settings.json'), out
    assert 'Finishing the install stopped part way (' in out and world.live_bytes('skills/s/b.py') is None
    monkeypatch.setattr(applying, 'write_bytes', real)
    code, out = world.run('install', '--apply', now=LAST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    after = state(world)
    assert (folder(world, LAST) / 'INSTALLED.txt').is_file() and not (folder(world, LATEST) / 'INSTALLED.txt').exists()
    code, out = world.run('rollback', '--apply', now=datetime(2026, 10, 15, 9, 34, 0))
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert state(world) == before  # a.py A, b.py back, c.py and skill t gone, settings, CLAUDE.md, the record
    code, out = world.run('rollback', '--apply', now=datetime(2026, 10, 15, 9, 35, 0))
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert state(world) == after


def test_a_second_rollback_redoes_the_install(tmp_path):
    world = World(tmp_path)
    before, after = two_installs(world)
    assert world.run('rollback', '--apply', now=LATEST)[0] == 0
    assert state(world) == before
    code, out = world.run('rollback', now=LAST)
    assert out.splitlines()[0] == ('Redo the install of 2026-10-15_093100 (this undoes the rollback of '
                                   '2026-10-15_093200)')
    code, out = world.run('rollback', '--apply', now=LAST)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert state(world) == after
    assert world.run('rollback', now=LAST)[1].splitlines()[0].startswith('Undo the install of 2026-10-15_093100 (')


def test_rollbacks_in_the_same_second_get_their_own_folders(tmp_path):
    world = World(tmp_path)
    before, after = two_installs(world, NOW, NOW)
    assert world.run('rollback', '--apply', now=NOW)[0] == 0
    assert state(world) == before
    assert world.run('rollback', '--apply', now=NOW)[0] == 0
    assert state(world) == after
    stamp = NOW.strftime(STAMP)
    assert backups(world) == [stamp, stamp + '_2', stamp + '_3', stamp + '_4']
    assert manifest(world, NOW, '_3')['rollback']['of'] == stamp + '_2'
    assert manifest(world, NOW, '_4')['rollback']['of'] == stamp + '_3'


def test_names_and_times_out_of_order_refuse(tmp_path):
    # a clock set back (daylight saving's end): the newest name may not be the newest folder (M7)
    world = World(tmp_path)
    _, after = two_installs(world)
    names = backups(world)
    made = (folder(world, NOW) / 'apply.json').stat().st_mtime
    for path in (folder(world, LATER), folder(world, LATER) / 'apply.json'):
        os.utime(path, (made - 3600, made - 3600))
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 1 and 'clock' in out and 'Nothing was written' in out
    assert state(world) == after and backups(world) == names


def test_any_folder_made_after_the_newest_name_refuses(tmp_path):
    # T2 M1: the clock fell back after two changes; the newest two names still agree, an older name is newest
    world = World(tmp_path)
    two_installs(world)
    assert world.run('rollback', '--apply', now=LATEST)[0] == 0
    after, names = state(world), backups(world)
    made = (folder(world, LATEST) / 'apply.json').stat().st_mtime
    os.utime(folder(world, NOW) / 'apply.json', (made + 3600, made + 3600))
    code, out = world.run('rollback', '--apply', now=LAST)
    assert code == 1 and 'clock' in out and folder(world, NOW).name in out and 'Nothing was written' in out, out
    assert state(world) == after and backups(world) == names


def test_a_write_that_does_not_hold_fails_the_check(tmp_path, monkeypatch):
    world = World(tmp_path)
    two_installs(world)
    from sinterlib import apply as applying
    real = applying.write_bytes
    monkeypatch.setattr(applying, 'write_bytes',
                        lambda path, data: real(path, data + b'!' if path.name == 'a.py' else data))
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 1
    assert out.splitlines()[-2:] == ['Not as the rollback wrote it: skills/s/a.py', 'Check: FAIL']


def test_old_manifest_ids_read(tmp_path, monkeypatch):
    """A backup an old install made names the machine list by its old folder: rollback reads it as the current one."""
    from sinterlib import rollback
    monkeypatch.setattr(rollback, 'FORMER_IDS', {'oldname/machine.json': rollback.MACHINE_ID,
                                                 'oldname/installed.json': rollback.RECORD_ID})
    world = World(tmp_path)
    source = tmp_path / 'mine.json'
    mine = {'base': 'home', 'system': 'windows', 'python': 'python', 'skills': [], 'third_party': [],
            'rules': ['one'], 'settings': {}}
    source.write_text(json.dumps(mine), encoding='utf-8')
    assert world.run('install', '--machine-file', str(source), '--apply', now=NOW)[0] == 0
    before = state(world)
    source.write_text(json.dumps({**mine, 'rules': [], 'settings': {'env': {'X': '1'}}}), encoding='utf-8')
    assert world.run('install', '--machine-file', str(source), '--apply', now=LATER)[0] == 0
    changed = state(world)
    assert changed != before
    newest = folder(world, LATER)
    manifest_file = newest / 'apply.json'
    data = json.loads(manifest_file.read_text(encoding='utf-8'))
    listed = [item for item in data['items'] if item['kind'] == 'machine_list']
    assert [item['id'] for item in listed] == [rollback.MACHINE_ID]
    listed[0]['id'] = 'oldname/machine.json'  # as the old install wrote it
    manifest_file.write_text(json.dumps(data), encoding='utf-8')
    (newest / 'oldname').mkdir()
    (newest / rollback.MACHINE_ID).replace(newest / 'oldname' / 'machine.json')
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 0, out
    assert state(world) == before

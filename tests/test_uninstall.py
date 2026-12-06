"""sinter.py uninstall: only what the install record names comes out; the before-Sinter backup's files and values go back."""
import json
from datetime import datetime

from helpers import World
from sinterlib import plan

FIRST = datetime(2026, 10, 15, 9, 30, 0)
SECOND = datetime(2026, 10, 16, 9, 30, 0)
LATER = datetime(2026, 10, 17, 9, 30, 0)
HOOK = {'type': 'command', 'command': 'python "{claude}/hooks/h.py"'}


def tree(world) -> dict:
    """Every file and folder under the config dir but sinter/ (Sinter's backups stay) and settings.json (read as JSON)."""
    out = {}
    for path in sorted(world.claude.rglob('*')):
        rel = path.relative_to(world.claude).as_posix()
        if rel == 'sinter' or rel.startswith('sinter/') or rel == 'settings.json':
            continue
        out[rel] = path.read_bytes() if path.is_file() else 'folder'
    return out


def sinter_with_a_skill(world):
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('skills/s/skill/a.py', 'A')
    world.sinter_file('hooks/h.py', 'H')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']})
    world.shared({'env': {'A': '1'}, 'model': 'sinter', 'hooks': {'SessionStart': [{'hooks': [HOOK]}]},
                  'enabledPlugins': {'p@m': True}})


def a_users_own_machine(world):
    world.live_file('CLAUDE.md', '# Mine\n\nMy own rules.\n')
    world.live_file('skills/mine/SKILL.md', 'M')
    world.settings({'env': {'B': 'theirs'}, 'model': 'mine'})


def test_uninstall_after_two_applies_leaves_the_machine_as_it_was(tmp_path):
    world = World(tmp_path)
    a_users_own_machine(world)
    start, start_settings = tree(world), world.settings()
    sinter_with_a_skill(world)
    code, out = world.run('install', '--machine', 'home', '--apply', '--discard', 'CLAUDE.md',
                          '--discard', 'settings:model', now=FIRST)
    assert code == 0, out
    world.sinter_file('skills/s/skill/a.py', 'A2')
    world.shared({'env': {'A': '2'}, 'model': 'sinter', 'hooks': {'SessionStart': [{'hooks': [HOOK]}]},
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
    assert (world.claude / 'sinter' / 'backup').is_dir()  # the backups stay: the person's own copies


def test_uninstall_keeps_and_names_what_was_changed_since_install(tmp_path):
    world = World(tmp_path)
    sinter_with_a_skill(world)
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
    sinter_with_a_skill(world)
    assert world.run('install', '--machine', 'home', '--apply', now=FIRST)[0] == 0
    before, settings = tree(world), world.settings()
    code, out = world.run('uninstall', now=LATER)
    assert code == 0, out
    assert 'remove   skills/s/SKILL.md' in out and 'sinter.py uninstall --apply' in out
    assert tree(world) == before and world.settings() == settings and plan.record_path(world.claude).exists()


def test_uninstall_with_no_install_here_says_so(tmp_path):
    world = World(tmp_path)
    code, out = world.run('uninstall', now=LATER)
    assert code == 1 and 'not installed' in out


def test_uninstall_restores_from_the_before_sinter_backup_not_a_later_one(tmp_path):
    world = World(tmp_path)
    a_users_own_machine(world)
    sinter_with_a_skill(world)
    assert world.run('install', '--machine', 'home', '--apply', '--discard', 'CLAUDE.md', '--discard',
                     'settings:model', now=FIRST)[0] == 0
    world.sinter_file('rules/one.md', '# One\n\nNewer.\n')  # the second apply backs up Sinter's own first CLAUDE.md
    assert world.run('install', '--apply', now=SECOND)[0] == 0
    assert world.run('uninstall', '--apply', now=LATER)[0] == 0
    assert world.live_bytes('CLAUDE.md') == b'# Mine\n\nMy own rules.\n'
    assert json.loads((world.claude / 'settings.json').read_text(encoding='utf-8'))['model'] == 'mine'


def installed_before_the_mark(world):
    """A machine an older Sinter installed: no backup marked as from before Sinter, no folder name in the record."""
    for marked in (world.claude / 'sinter' / 'backup').glob('*/BEFORE-SINTER.txt'):
        marked.unlink()
    path = plan.record_path(world.claude)
    data = json.loads(path.read_text(encoding='utf-8'))
    data.pop('before_sinter', None)
    path.write_text(json.dumps(data), encoding='utf-8')


def test_an_install_from_before_the_mark_with_few_backups_restores_from_the_first(tmp_path):
    world = World(tmp_path)
    a_users_own_machine(world)
    sinter_with_a_skill(world)
    assert world.run('install', '--machine', 'home', '--apply', '--discard', 'CLAUDE.md', '--discard',
                     'settings:model', now=FIRST)[0] == 0
    installed_before_the_mark(world)
    code, out = world.run('uninstall', '--apply', now=LATER)
    assert code == 0, out
    assert world.live_bytes('CLAUDE.md') == b'# Mine\n\nMy own rules.\n'
    assert world.settings()['model'] == 'mine'


def test_an_install_from_before_the_mark_with_pruned_backups_restores_nothing(tmp_path):
    world = World(tmp_path)
    a_users_own_machine(world)
    sinter_with_a_skill(world)
    assert world.run('install', '--machine', 'home', '--apply', '--discard', 'CLAUDE.md', '--discard',
                     'settings:model', now=FIRST)[0] == 0
    installed_before_the_mark(world)
    for day in range(21):  # Sinter-era backups: an older Sinter pruned the first apply's
        folder = world.claude / 'sinter' / 'backup' / f'2026-09-{day + 1:02d}_000000'
        folder.mkdir(parents=True)
        (folder / 'settings.json').write_bytes((world.claude / 'settings.json').read_bytes())
        (folder / 'CLAUDE.md').write_bytes(world.live_bytes('CLAUDE.md'))
    code, out = world.run('uninstall', '--apply', now=LATER)
    assert code == 0, out
    assert world.live_bytes('CLAUDE.md') is None and world.live_bytes('hooks/h.py') is None
    assert 'restore ' not in out and '2026-09-01_000000' in out
    assert 'hooks' not in world.settings() and 'enabledPlugins' not in world.settings()


def test_uninstall_prints_the_logon_task_delete_itself_not_a_script_it_removes(tmp_path, monkeypatch):
    from sinterlib import uninstall
    monkeypatch.setattr(uninstall, 'WINDOWS', True)
    world = World(tmp_path)
    world.sinter_file('skills/sessions/skill/SKILL.md', 'S')
    world.sinter_file('skills/sessions/skill/sessions.py', 'P')
    world.machine({'root': 'C:/Dev', 'skills': ['sessions'], 'rules': ['one']})
    assert world.run('install', '--machine', 'home', '--apply', now=FIRST)[0] == 0
    for argv in (('uninstall',), ('uninstall', '--apply')):
        code, out = world.run(*argv, now=LATER)
        assert code == 0, out
        assert 'schtasks /Delete /TN "Sinter restore ' in out and 'restore --task' not in out
        assert 'sessions.py" ' not in out


def test_uninstall_uses_the_before_sinter_backup_the_record_names(tmp_path):
    world = World(tmp_path)
    a_users_own_machine(world)
    sinter_with_a_skill(world)
    early = world.claude / 'sinter' / 'backup' / '2026-09-01_000000'  # a failed first attempt's, marked
    early.mkdir(parents=True)
    (early / 'BEFORE-SINTER.txt').write_text('x', encoding='utf-8')
    (early / 'CLAUDE.md').write_bytes(b'# Not mine\n')
    assert world.run('install', '--machine', 'home', '--apply', '--discard', 'CLAUDE.md', '--discard',
                     'settings:model', now=FIRST)[0] == 0
    record = json.loads(plan.record_path(world.claude).read_text(encoding='utf-8'))
    assert record['before_sinter'] == '2026-10-15_093000'
    assert world.run('uninstall', '--apply', now=LATER)[0] == 0
    assert world.live_bytes('CLAUDE.md') == b'# Mine\n\nMy own rules.\n'


def test_a_kept_file_names_where_its_before_sinter_copy_is(tmp_path):
    world = World(tmp_path)
    a_users_own_machine(world)
    sinter_with_a_skill(world)
    assert world.run('install', '--machine', 'home', '--apply', '--discard', 'CLAUDE.md', '--discard',
                     'settings:model', now=FIRST)[0] == 0
    world.live_file('CLAUDE.md', '# Edited after install\n')
    code, out = world.run('uninstall', now=LATER)
    assert code == 0, out
    assert ('kept     CLAUDE.md (changed since install: yours now; before Sinter: '
            'sinter/backup/2026-10-15_093000/CLAUDE.md)') in out


def test_a_folder_that_cannot_go_is_named_and_uninstall_finishes(tmp_path, monkeypatch):
    from sinterlib import apply

    def locked(folder):
        raise PermissionError(f'locked: {folder}')
    world = World(tmp_path)
    sinter_with_a_skill(world)
    assert world.run('install', '--machine', 'home', '--apply', now=FIRST)[0] == 0
    monkeypatch.setattr(apply.shutil, 'rmtree', locked)
    code, out = world.run('uninstall', '--apply', now=LATER)
    assert code == 0, out
    assert 'Not removed (in use?): ' in out and '/skills/s; delete it by hand' in out
    assert not plan.record_path(world.claude).exists() and world.live_bytes('hooks/h.py') is None


EMPTY_RECORD = ('The install record is empty: nothing to uninstall safely. sinter.py install rebuilds the record; '
                'sinter.py status shows what is here.')


def test_uninstall_refuses_an_empty_record_with_or_without_a_machine_name(tmp_path):
    # j172 D6: an empty record would restore the before-Sinter copy over a machine it knows nothing of
    world = World(tmp_path)
    world.live_file('skills/mine/SKILL.md', 'M')
    for machine in ('home', ''):
        world.live_file('sinter/installed.json', plan.record_json(plan.Record(machine=machine)))
        for flags in ((), ('--apply',)):
            code, out = world.run('uninstall', *flags, now=LATER)
            assert (code, out.strip()) == (1, EMPTY_RECORD)
            assert (world.claude / 'sinter' / 'installed.json').is_file() and world.live_bytes('skills/mine/SKILL.md')
    assert not (world.claude / 'sinter' / 'backup').exists()


def test_uninstall_refuses_a_damaged_record(tmp_path):
    world = World(tmp_path)
    world.live_file('sinter/installed.json', '{"machine": "home", "files": {')
    code, out = world.run('uninstall', '--apply', now=LATER)
    record = (world.claude / 'sinter' / 'installed.json').as_posix()
    assert code == 1 and out.startswith(f'The install record cannot be read: {record} (')
    assert (world.claude / 'sinter' / 'installed.json').is_file() and not (world.claude / 'sinter' / 'backup').exists()


def test_uninstall_finds_old_logon_task(tmp_path, monkeypatch):
    """A logon task an earlier product name set up is listed and named too (neutral prefixes)."""
    from types import SimpleNamespace
    from sinterlib import uninstall
    monkeypatch.setattr(uninstall, 'WINDOWS', True)
    monkeypatch.setattr(uninstall, 'TASK_PREFIX', 'Newp restore ')
    monkeypatch.setattr(uninstall, 'OLD_TASK_PREFIX', 'Oldp restore ')
    record = SimpleNamespace(files={'skills/sessions/sessions.py': 'x'}, settings={})
    lines = uninstall._by_hand(tmp_path / '.claude-work', record)
    text = '\n'.join(lines)
    assert 'findstr /C:"Newp restore " /C:"Oldp restore "' in text
    assert 'schtasks /Delete /TN "Newp restore <project> (work)" /F' in text
    assert 'schtasks /Delete /TN "Oldp restore <project> (work)" /F' in text


def test_uninstall_names_one_logon_task_while_the_names_are_equal(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from sinterlib import uninstall
    monkeypatch.setattr(uninstall, 'WINDOWS', True)
    monkeypatch.setattr(uninstall, 'OLD_TASK_PREFIX', uninstall.TASK_PREFIX)
    lines = uninstall._by_hand(tmp_path / '.claude', SimpleNamespace(files={'skills/sessions/sessions.py': 'x'}, settings={}))
    task = [line for line in lines if 'schtasks /Delete' in line]
    assert len(task) == 1 and task[0].count('schtasks /Delete') == 1 and ' or ' not in task[0]
    assert 'findstr /C:"' + uninstall.TASK_PREFIX + '" shows' in task[0]


def test_old_before_mark_and_field_read(tmp_path, monkeypatch):
    """A record and backup an old install made: its field names the folder, its mark makes the folder genuine."""
    from sinterlib import apply as applying
    from sinterlib import uninstall
    monkeypatch.setattr(applying, 'FIRST_BACKUP_MARK', 'NEWMARK.txt')
    monkeypatch.setattr(applying, 'FORMER_FIRST_BACKUP_MARK', 'OLDMARK.txt')
    monkeypatch.setattr(plan, 'FORMER_RECORD_FIELDS', {'before_old': 'before_sinter'})
    world = World(tmp_path)
    root = world.claude / 'sinter' / 'backup'
    first, later = root / '2026-10-15_093000', root / '2026-10-16_093000'
    for folder in (first, later):
        folder.mkdir(parents=True)
    (first / 'OLDMARK.txt').write_text('old', encoding='utf-8')
    (later / 'NEWMARK.txt').write_text('new', encoding='utf-8')
    path = plan.record_path(world.claude)
    path.write_text(json.dumps({'machine': 'home', 'before_old': first.name}), encoding='utf-8')
    record = plan.load_record(world.claude)
    assert uninstall.before_sinter(world.claude, record) == (first, '')
    path.write_text(json.dumps({'machine': 'home'}), encoding='utf-8')
    assert uninstall.before_sinter(world.claude, plan.load_record(world.claude)) == (first, '')  # oldest marked, old mark
    (first / 'OLDMARK.txt').unlink()
    assert uninstall.before_sinter(world.claude, plan.load_record(world.claude)) == (later, '')

"""T13 (spec R4, M6, M9; plan rev 4.2 I-1): the installer and an old install. T13a: an unmigrated old install (an old
record, no current record, no MIGRATED_MARK in the new folder: one rule with migrate's plan) is refused, naming migrate,
by every command writing under the state folder; status, doctor and uninstall say the old-install line first and read
the record translated. Homes from old_home only (assert_old() first). In-process installs fake
`extensions.run_command` (R2-I2: install.py never runs); a call out of migrate fails the test."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import ROOT, confined_exists, installer_kwargs, load_installer
from old_home import build_old_home
from test_migrate_apply import FakeSessions
from test_migrate_plugins import FakeClaude, _checkout
from test_rename_after import MAP, rename
from sinterlib import antigravity, config, doctor, extensions, migrate, migrate_plan, migrate_plugins, migrate_quiet
from sinterlib import apply as applying
from sinterlib import harness as harnessing
from sinterlib import migrate_end, migrate_install, migrate_rollback, migrate_store, migrate_view, old_install, packs
from sinterlib import plan as planning
from sinterlib import rollback as rolling
from sinterlib import rule_assembly
from sinterlib import status as statusing
from sinterlib import uninstall as uninstalling
from sinterlib.migrate import PENDING_FILE
from sinterlib.migrate_quiet import Proc
from sinterlib.migrate_store import RECORD_FILE
from sinterlib.old_names import (
    MIGRATED_MARK, MIGRATION_DIR, NEW_AG_PLUGIN, NEW_ENV_PREFIX, NEW_INSTALLER, NEW_MARKETPLACE, NEW_RECORD_KEY,
    NEW_STATE, OLD_AG_PLUGIN, OLD_ENV_PREFIX, OLD_MARKETPLACE, OLD_STATE)

LINE = f'old install: run `{NEW_INSTALLER} migrate`'  # the setup skill and README point to this text (carry 6)
NOW = datetime(2026, 12, 6, 12, 0, 0)
STAMP = '20261206-120000'
OLD_COMMIT = 'a' * 40
MACHINE_FILE = '<machine file>'  # in WRITERS: the path of a machine list made per test
KEPT = 'agents/helper.md'
OLD_NOTICE_ID = f'{OLD_STATE}/notice/notice.py'  # old_home's notice copy, as an old record lists it
INSTALLER_ROWS = [row for row in MAP.state_sites if row[2].startswith('installer')]
WRITERS = [  # MAP installer row (its module, a word of its pattern) -> commands writing there; a new row fails until named
    (applying, 'backup', [['install', '--apply'], ['adopt', 'rules/one.md']]),
    (harnessing, 'installed.json', [['install', '--machine', 'home', '--apply']]),  # the record paths moved here (T1)
    (config, 'ctx.data', [['install', '--apply'], ['keep-local', KEPT]]),
    (rule_assembly, 'OWN_RULES_FILE', [['install', '--apply'], ['adopt', 'rules/one.md']]),
    (config, 'machine.json', [['install', '--machine-file', MACHINE_FILE, '--apply']]),
    (config, 'plugins', [['install', '--harness', config.ANTIGRAVITY, '--apply']]),
    (harnessing, 'plugins', [['install', '--harness', config.ANTIGRAVITY, '--apply']]),
    (doctor, 'machine.json', [['install', '--machine-file', MACHINE_FILE, '--apply']]),  # doctor reads install's copy
    (packs, 'packs-checked', [['packs']]),
    (planning, 'installed.json', [['install', '--machine', 'home'], ['keep-local', KEPT]]),
    (rolling, 'backup', [['rollback'], ['rollback', '--apply']]),
    (uninstalling, 'backup', [['uninstall', '--apply']]),
]


@pytest.fixture(autouse=True)
def seams(monkeypatch):
    """No outside program: no editor (install.py never runs), no agy, no machine-wide folder; migrate's call-outs fail."""
    def never(*args, **kwargs):
        raise AssertionError(f'an outside call was made: {args}')

    monkeypatch.setattr(extensions, 'run_command', lambda command, timeout=None: 0)
    monkeypatch.setattr(extensions, 'code_command', lambda ctx: None)
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: 'python')
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])
    monkeypatch.setattr(config, 'managed_folders', lambda: [])
    for module, name in ((migrate_plan, 'RUN_SESSIONS'), (migrate_plugins, 'RUN_CLAUDE'),
                         (migrate_quiet, 'LIST_PROCESSES'), (migrate_rollback, 'RUN_EDITOR')):
        monkeypatch.setattr(module, name, never)


def _write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode('utf-8'))
    return path


def _home(root: Path):
    """An old home, then a checkout naming its recorded machine: a status or an install could run on it."""
    built = build_old_home(root)
    built.assert_old()
    checkout = built.checkout
    _write(checkout / 'machines' / 'home.json', {'system': 'windows', 'root': '{home}/dev', 'python': 'python',
                                                 'skills': [], 'third_party': [], 'rules': ['one'], 'settings': {}})
    _write(checkout / 'settings' / 'shared.json', {})
    _write(checkout / 'rules' / 'one.md', b'# One\n\nText.\n')
    return built, checkout


def _run(built, checkout, *argv) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = load_installer().main(list(argv), env=built.env, now=NOW, python_ok=lambda command: True,
                                     **installer_kwargs(checkout))
    return code, out.getvalue()


def _tree(root: Path) -> dict[str, bytes | None]:
    """Every file's bytes and every folder under `root`: a write or a made folder shows."""
    return {path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
            for path in sorted(root.rglob('*'))}


def _doctor(built) -> dict:
    probes = doctor.Probes(env=built.env, home=built.home, run=lambda args, env, timeout: None,
                           which=lambda name: None, drives=lambda: [], linux_roots=(), cwd=lambda: built.project,
                           network=lambda path: False, temp_roots=(), exists=confined_exists(built.root),
                           realpath=lambda text: text)  # no real mount, parent or symlink lookup
    return doctor.survey(built.checkout, probes)


def _site(module) -> str:
    return Path(module.__file__).relative_to(ROOT).as_posix()


def _row_id(index: int, row) -> str:
    return f'{Path(row[0]).stem}-{index}'


@pytest.mark.parametrize('row', INSTALLER_ROWS or [None],
                         ids=[_row_id(index, row) for index, row in enumerate(INSTALLER_ROWS)] or ['none'])
def test_every_writing_subcommand_refuses_on_old_install(tmp_path, row):
    assert row is not None and len(INSTALLER_ROWS) > 0, 'MAP state_sites lists no installer row'
    path, pattern, _reason = row
    mapped = MAP.map_path(path)
    assert (ROOT / mapped).is_file(), f'state_sites row names a missing file: {path} -> {mapped}'
    rewritten = rename.rewrite_text(pattern, MAP, path)[0]
    named = [commands for module, word, commands in WRITERS if _site(module) == mapped and word in rewritten]
    assert len(named) == 1, f'name the commands writing at {mapped} ({rewritten}) in WRITERS'
    built, checkout = _home(tmp_path / 'machine')
    machine_file = _write(tmp_path / 'own-list.json', {'system': 'windows', 'rules': ['one']})
    before = _tree(built.root)
    for argv in named[0]:
        argv = [str(machine_file) if part == MACHINE_FILE else part for part in argv]
        code, out = _run(built, checkout, *argv)
        assert code == 1 and LINE in out, (argv, out)
        assert _tree(built.root) == before, argv


def test_install_refuses_old_install_names_migrate(tmp_path):
    built, checkout = _home(tmp_path)
    before = _tree(built.root)
    record = (built.claude / OLD_STATE / 'installed.json').as_posix()
    for argv in (['install', '--machine', 'home'], ['install', '--apply'], ['adopt', 'rules/one.md'], ['rollback'],
                 ['install', '--harness', config.ANTIGRAVITY, '--machine', 'home', '--apply']):
        code, out = _run(built, checkout, *argv)
        assert code == 1 and out.startswith(LINE) and ' migrate' in out, (argv, out)
        assert record in out or argv[1:3] == ['--harness', config.ANTIGRAVITY], (argv, out)
        assert _tree(built.root) == before, argv


def test_status_on_old_install_says_migrate(tmp_path):
    built, checkout = _home(tmp_path)
    before = _tree(built.root)
    code, out = _run(built, checkout, 'status')
    lines = out.splitlines()
    assert code == 0 and lines[0] == LINE, out
    assert len(lines) > 2 and not any('is not installed here' in line for line in lines), out  # ran on the translated record
    assert _run(built, checkout, 'status', '--brief') == (0, LINE + '\n')
    _code, out = _run(built, checkout, 'status', '--harness', config.ANTIGRAVITY)
    assert out.splitlines()[0] == LINE, out
    assert _tree(built.root) == before


def test_uninstall_plan_on_old_install_waits_for_migrate(tmp_path):
    """Review T13a M1: the before-Sinter backup sits in the old folder, so a plan read here would claim nothing is
    restored: the plan names migrate first and says its plan after migrate names what is restored."""
    built, checkout = _home(tmp_path)
    assert list((built.claude / OLD_STATE / 'backup').iterdir())  # the old home's before-Sinter backup
    helper = _write(built.claude / KEPT, b'# helper\n')
    old = built.claude / OLD_STATE / 'installed.json'
    record = json.loads(old.read_text(encoding='utf-8'))
    record['files'] = {KEPT: hashlib.sha256(helper.read_bytes()).hexdigest()}
    _write(old, record)
    before = _tree(built.root)
    code, out = _run(built, checkout, 'uninstall')
    assert code == 0 and out.splitlines() == [LINE, old_install.UNINSTALL_WAITS], out
    assert 'nothing is restored' not in out
    code, out = _run(built, checkout, 'uninstall', '--apply')
    assert code == 1 and LINE in out, out
    assert _tree(built.root) == before


def test_old_install_names_the_record_file_as_migrate_does():
    """Review T13a M4: one name for `installed.json` (migrate_store's RECORD_FILE is the stamp folder's record.json)."""
    assert old_install.INSTALLED_FILE == migrate_store.INSTALLED_FILE and not hasattr(old_install, 'RECORD_FILE')


def test_status_doctor_read_the_old_state_folder(tmp_path):
    """Review T13a M2: on an old install status and doctor read the machine list copy, own.md and Antigravity's plugin
    where the old install keeps them (the one rule decides); status exits 0, the line first."""
    built, checkout = _home(tmp_path)
    shutil.copytree(ROOT / antigravity.HARNESS_SOURCE, checkout / antigravity.HARNESS_SOURCE)  # Antigravity's status
    _board_core(checkout)
    old = built.claude / OLD_STATE
    record = json.loads((old / 'installed.json').read_text(encoding='utf-8'))
    record['machine'] = config.LOCAL  # an install from --machine-file: its list is the copy in the state folder
    del record['projects_folder']  # doctor then finds the root in that list
    record.pop('root', None)  # an install given --root records it too: none here
    _write(old / 'installed.json', record)
    listed = _write(built.home / 'listed' / 'keep.txt', b'x').parent
    _write(old / 'machine.json', {'system': 'windows', 'root': '{home}/listed', 'python': 'python', 'skills': [],
                                  'third_party': [], 'rules': ['one'], 'settings': {}})
    _write(old / config.OWN_RULES_FILE, b'# Mine\n\nMy own rules.\n')
    before = _tree(built.root)
    code, out = _run(built, checkout, 'status')
    assert code == 0 and out.splitlines()[0] == LINE, out
    ctx = config.load(checkout, built.env, config.LOCAL, planning.load_record(built.claude))
    assert ctx.machine_path == old / 'machine.json' and config.own_rules(ctx) == old / config.OWN_RULES_FILE
    assert b'My own rules.' in config.assemble_rules(ctx)
    found = _doctor(built)
    assert any(folder['path'] == listed.as_posix() and 'recorded root' in folder['why']
               for folder in found['folders']), found['folders']
    assert found['antigravity']['plugin'] == 'installed', found['antigravity']  # under the old plugin name
    code, out = _run(built, checkout, 'status', '--harness', config.ANTIGRAVITY)
    plugin = (built.gemini / 'config' / 'plugins' / OLD_AG_PLUGIN).as_posix()
    assert code == 0 and out.splitlines()[0] == LINE and f'({plugin})' in out, out
    assert _tree(built.root) == before


def test_old_install_requires_no_marker_status_doctor_install_agree(tmp_path):
    """I-6 (rev 4.2 I-1): one rule. Before migrate (old record, no marker) everything says old install; after migrate
    and uninstall (old record kept, marker kept, no current record) nothing does, and install plans a fresh install."""
    built, checkout = _home(tmp_path)
    assert planning.old_record(built.claude) is not None and planning.old_record(built.gemini) is not None
    assert migrate_plan.old_install(built.env)
    assert _run(built, checkout, 'status')[1].splitlines()[0] == LINE
    found = _doctor(built)
    assert list(found)[0] == 'old_install' and found['old_install'] == LINE
    assert found['claude_dir']['record_machine'] == 'home'  # the old record, read
    code, out = _run(built, checkout, 'install', '--machine', 'home')
    assert code == 1 and out.startswith(LINE), out
    for parent in (built.claude, built.gemini):  # migrate copied and marked; uninstall took the current record
        _write(parent / NEW_STATE / MIGRATED_MARK, STAMP.encode('utf-8'))
        assert (parent / OLD_STATE / 'installed.json').is_file()
    assert planning.old_record(built.claude) is None and planning.old_record(built.gemini) is None
    assert migrate_plan.old_install(built.env) == []
    code, out = _run(built, checkout, 'status')
    assert code == 0 and LINE not in out and 'not installed' in out, out
    assert 'old_install' not in _doctor(built)
    code, out = _run(built, checkout, 'install', '--machine', 'home')
    assert code == 0 and LINE not in out, out


def test_rollback_advice_names_migrate_rollback(tmp_path, monkeypatch):
    """Spec M6: a migration's own install is undone only by `migrate --rollback` (plain rollback refuses it), so
    install's Check: FAIL advice names that; any other install's names plain rollback."""
    claude = tmp_path / 'claude'
    made = claude / NEW_STATE / 'backup' / '2026-12-06_120000'
    _write(made / applying.MANIFEST, {'record_before': '{}', 'from_commit': OLD_COMMIT, 'to_commit': 'b' * 40,
                                      'items': []})
    ctx = SimpleNamespace(harness=config.CLAUDE, claude=claude, data=claude)
    monkeypatch.setattr(statusing, '_check', lambda ctx, python_ok: (['a cause'], [], True))
    assert applying.undo_command(ctx, made) == f'{NEW_INSTALLER} rollback'
    assert f'Undo this install: {NEW_INSTALLER} rollback, then --apply.' in statusing.check_lines(ctx, True, made)
    _write(claude / OLD_STATE / 'installed.json', {'machine': 'home', 'commit': OLD_COMMIT})
    _write(claude / NEW_STATE / MIGRATED_MARK, STAMP.encode('utf-8'))
    _write(claude / MIGRATION_DIR / STAMP / RECORD_FILE, {})
    wanted = f'{NEW_INSTALLER} migrate --rollback {STAMP}'
    assert applying.undo_command(ctx, made) == wanted  # the newest install starts from the old record's commit
    lines = statusing.check_lines(ctx, True, made)
    assert f'Undo this install: {wanted}.' in lines and lines[-1] == statusing.CHECK_FAIL, lines
    _write(claude / OLD_STATE / 'installed.json', {'machine': 'home', 'commit': 'c' * 40})
    assert applying.undo_command(ctx, made) == f'{NEW_INSTALLER} rollback'
    _write(claude / MIGRATION_DIR / STAMP / PENDING_FILE, {'harnesses': [config.CLAUDE]})
    assert applying.undo_command(ctx, made) == wanted  # its install has not finished yet


# --- T13b: the coming install seen at plan time (M2a, M3 last line, M5) ---

@pytest.fixture
def plan_seams(monkeypatch, tmp_path):
    """migrate's call-outs faked as test_migrate_apply fakes them; install's view stays real (INSTALL_REFUSALS,
    INSTALL_PREDICTED: the seams under test)."""
    faked = SimpleNamespace(sessions=FakeSessions(), claude=FakeClaude())
    monkeypatch.setattr(migrate_plan, 'RUN_SESSIONS', faked.sessions)
    monkeypatch.setattr(migrate_plugins, 'RUN_CLAUDE', faked.claude)
    monkeypatch.setattr(migrate_quiet, 'LIST_PROCESSES', lambda: [Proc(os.getpid(), 0, 'python.exe', 'python', None)])
    monkeypatch.setattr(migrate_plan, 'REAL_HOME', lambda: tmp_path / 'real' / 'home')
    monkeypatch.setattr(migrate_plan, 'FREE_DISK', lambda path: ('one volume', 1 << 50))
    monkeypatch.setattr(migrate_plan, 'FIND_CLAUDE', lambda env: tmp_path / 'bin' / 'claude')
    return faked


def _board_core(checkout: Path) -> None:
    """The board hook's core (j361): the plugin install ships it from skills/sessions/skill/ beside the hook."""
    for _rel, source in antigravity.BOARD_FILES:
        (checkout / source).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / source, checkout / source)


def _view_home(root: Path):
    """_home's old home and checkout, the checkout serving the new marketplace too: migrate could run on it. Both
    records list what their install wrote: the Antigravity plugin files, the old notice copy (review T13b M-1)."""
    built, checkout = _home(root)
    shutil.copytree(ROOT / antigravity.HARNESS_SOURCE, checkout / antigravity.HARNESS_SOURCE)  # Antigravity's source
    _board_core(checkout)
    plugin = built.gemini / 'config' / 'plugins' / OLD_AG_PLUGIN
    record_file = built.gemini / OLD_STATE / 'installed.json'
    record = json.loads(record_file.read_text(encoding='utf-8'))
    record['files'] = {path.name: _sha(path.read_bytes()) for path in plugin.iterdir()}  # as its install recorded
    _write(record_file, record)
    record_file = built.claude / OLD_STATE / 'installed.json'
    record = json.loads(record_file.read_text(encoding='utf-8'))
    record['files'] = {OLD_NOTICE_ID: _sha((built.claude / OLD_NOTICE_ID).read_bytes())}
    _write(record_file, record)
    return built, _checkout(checkout, built.plugins)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _under(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def test_plan_refuses_edited_item_nothing_moved(tmp_path, plan_seams):
    built, checkout = _view_home(tmp_path / 'machine')
    old = built.claude / OLD_STATE / 'installed.json'
    record = json.loads(old.read_text(encoding='utf-8'))
    record['files'] = {'rules/one.md': _sha(b'# One\n\nAs installed.\n')}
    _write(old, record)
    _write(built.claude / 'rules' / 'one.md', b'# One\n\nEdited by hand.\n')
    before = _tree(built.root)
    _lines, refusals = migrate_plan.migrate_plan(built.env, checkout, None)
    assert any('rules/one.md' in line and 'edited' in line for line in refusals), refusals
    assert _tree(built.root) == before
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 1
    assert 'rules/one.md' in out.getvalue() and _tree(built.root) == before  # nothing moved, no stamp folder


def _recorded_files(built, files: dict[str, bytes]) -> None:
    """Files the old Claude install wrote and recorded (unedited: install removes the ones it no longer ships)."""
    record_file = built.claude / OLD_STATE / 'installed.json'
    record = json.loads(record_file.read_text(encoding='utf-8'))
    for item_id, data in files.items():
        record['files'][item_id] = _sha(data)
        _write(built.claude / item_id, data)
    _write(record_file, record)


def _foreign_lines(refusals: list[str]) -> list[str]:
    return [line for line in refusals if 'not an installed file' in line]


def test_plan_refuses_a_foreign_old_named_file_nothing_moved(tmp_path, plan_seams):
    """Review I3: a file of the person's own named with the old name, under a folder install writes into, fails the
    check after install for good: the plan names it before any change."""
    built, checkout = _view_home(tmp_path / 'machine')
    _recorded_files(built, {'rules/one.md': b'# One\n'})
    assert _foreign_lines(_refusals(built, checkout)) == []
    strays = [_write(built.claude / 'rules' / f'{OLD_STATE}-mine.md', b'# my own notes\n'),
              _write(built.claude / f'{OLD_STATE}-notes.md', b'at the top\n')]
    before = _tree(built.root)
    lines = _foreign_lines(_refusals(built, checkout))
    assert len(lines) == 2 and all('move it out' in line for line in lines), lines
    assert all(any(str(stray) + ':' in line for line in lines) for stray in strays), lines
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 1
    assert all(str(stray) in out.getvalue() for stray in strays) and _tree(built.root) == before


def test_plan_passes_old_named_files_install_removes(tmp_path, plan_seams):
    """Install removes an old-named file it recorded and prunes the skill folder it leaves holding only caches: no
    refusal. A file of the person's own in that folder keeps it: refused, file and folder named."""
    built, checkout = _view_home(tmp_path / 'machine')
    skill = f'skills/setup-{OLD_STATE}'
    _recorded_files(built, {f'{skill}/SKILL.md': b'# Setup\n', f'{skill}/tool/run.py': b'print()\n'})
    _write(built.claude / skill / 'tool' / '__pycache__' / f'run_{OLD_STATE}.cpython-313.pyc', b'\0')
    assert _foreign_lines(_refusals(built, checkout)) == []
    mine = _write(built.claude / skill / 'mine.md', b'# mine\n')
    lines = _foreign_lines(_refusals(built, checkout))
    assert any(str(mine) in line for line in lines) and any(str(built.claude / skill) + ':' in line for line in lines)


def test_plan_refuses_a_foreign_old_named_file_in_the_antigravity_plugin(tmp_path, plan_seams):
    built, checkout = _view_home(tmp_path / 'machine')
    stray = _write(built.gemini / 'config' / 'plugins' / OLD_AG_PLUGIN / 'skills' / f'{OLD_STATE}-mine' / 'SKILL.md',
                   b'# mine\n')
    assert any(str(stray) in line for line in _foreign_lines(_refusals(built, checkout)))


def test_plan_scan_skips_a_migrated_harness(tmp_path, plan_seams):
    """Migrated: the plan is a no-op, never refused for a file install's check names (verify keeps that check)."""
    built, checkout = _view_home(tmp_path / 'machine')
    _recorded_files(built, {'rules/one.md': b'# One\n'})
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 0
    stray = _write(built.claude / 'rules' / f'{OLD_STATE}-mine.md', b'# mine\n')
    assert _foreign_lines(_refusals(built, checkout)) == []
    assert any(str(stray) in line for line in migrate_view.verify_after_install(built.env))


def test_install_predicted_covers_both_harnesses(tmp_path):
    built, checkout = _view_home(tmp_path / 'machine')
    assert built.antigravity
    predicted = migrate_plan.INSTALL_PREDICTED(built.env, checkout)
    plugin = built.gemini / 'config' / 'plugins' / NEW_AG_PLUGIN
    write_roots = {config.CLAUDE: (built.claude, built.claude / NEW_STATE), config.ANTIGRAVITY: (plugin, None)}
    for harness, (root, state) in write_roots.items():
        items = [path for path in predicted if _under(path, root) and not (state and _under(path, state))]
        assert items, (harness, predicted)
    assert built.claude / config.CLAUDE_MD in predicted  # the install adds it (the rules render into it)
    for parent in (built.claude, built.gemini):  # every apply writes its record under <data parent>/<new state>/
        assert planning.record_path(parent) in predicted and _under(planning.record_path(parent), parent / NEW_STATE)
    old_notice = built.claude / OLD_NOTICE_ID
    assert old_notice in predicted  # spec M4.3: install removes the old notice copy its old record lists
    assert not any(_under(path, built.claude / OLD_STATE) or _under(path, built.gemini / OLD_STATE)
                   for path in predicted if path != old_notice)


def test_saved_set_includes_install_predicted_files(tmp_path, plan_seams):
    built, checkout = _view_home(tmp_path / 'machine')
    predicted = migrate_plan.INSTALL_PREDICTED(built.env, checkout)
    assert predicted
    plan = migrate_plan.build_plan(built.env, checkout, STAMP)
    assert plan.refusals == [] and set(predicted) <= set(plan.sources.files)
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 0
    saved = migrate_store.read_saved(built.claude / MIGRATION_DIR / STAMP)
    assert all(str(path) in saved.files for path in predicted), predicted
    for absent in (built.claude / config.CLAUDE_MD, planning.record_path(built.claude),
                   planning.record_path(built.gemini)):
        assert saved.files[str(absent)].present is False, absent  # absent at save: recorded absent (rollback deletes)
    assert saved.files[str(built.claude / OLD_NOTICE_ID)].present is True  # install removes it: rollback restores it


def _refusals(built, checkout) -> list[str]:
    return migrate_plan.migrate_plan(built.env, checkout, None)[1]


def _machine_list(checkout: Path, **changes) -> None:
    listed = checkout / 'machines' / 'home.json'
    _write(listed, {**json.loads(listed.read_text(encoding='utf-8')), **changes})


def test_plan_refuses_a_stopped_rollback_in_the_old_folder(tmp_path, plan_seams):
    """Review T13b I-2: install refuses over a rollback stopped part way (apply.stopped_rollback, the newest backup
    folder); the state copy brings the old backup/ over, so the view runs that rule on the old folder: refused first."""
    built, checkout = _view_home(tmp_path / 'machine')
    stopped = _write(built.claude / OLD_STATE / 'backup' / '2026-11-02_100000' / applying.MANIFEST, {'rollback': {}})
    before = _tree(built.root)
    assert any('stopped part way' in line and str(stopped.parent) in line for line in _refusals(built, checkout))
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 1
    assert _tree(built.root) == before
    _write(stopped.parent / applying.ROLLBACK_DONE_MARK, b'done\n')  # that rollback finished: no refusal
    assert not any('stopped part way' in line for line in _refusals(built, checkout))


def test_plan_reads_own_rules_from_the_old_folder(tmp_path, plan_seams):
    """Review T13b M-2: own.md read where install reads it after the copy (the old folder until then)."""
    built, checkout = _view_home(tmp_path / 'machine')
    _write(built.claude / OLD_STATE / config.OWN_RULES_FILE, b'loose text\n# Own\n')
    assert any(config.OWN_RULES_FILE in line and 'first heading' in line for line in _refusals(built, checkout))


def test_plan_runs_install_extensions_check(tmp_path, plan_seams):
    """Review T13b M-2: install's `vscode_extensions` refusal (extensions.plan) is met at plan time."""
    built, checkout = _view_home(tmp_path / 'machine')
    _machine_list(checkout, vscode_extensions='one')
    assert any('"vscode_extensions"' in line for line in _refusals(built, checkout))


def test_plan_edited_setting_says_set_it_back(tmp_path, plan_seams):
    """Review T13b M-4: an edited settings entry is set back to its recorded value, never moved aside."""
    built, checkout = _view_home(tmp_path / 'machine')
    record_file = built.claude / OLD_STATE / 'installed.json'
    record = json.loads(record_file.read_text(encoding='utf-8'))
    record['settings'] = {'env.NEUTRAL_KEY': {'path': ['env', 'NEUTRAL_KEY'], 'value': '1', 'hook': False}}
    _write(record_file, record)
    live = json.loads((built.claude / 'settings.json').read_text(encoding='utf-8'))
    _write(built.claude / 'settings.json', {**live, 'env': {**live.get('env', {}), 'NEUTRAL_KEY': '2'}})
    lines = [line for line in _refusals(built, checkout) if 'settings:env.NEUTRAL_KEY' in line]
    assert len(lines) == 1 and 'set it back to the recorded value' in lines[0] and '"1"' in lines[0], lines
    assert 'Move each aside' not in lines[0]


def _skill_home(root: Path):
    """_view_home whose list installs one skill: install's file lands in a folder absent at save, `<claude>/skills/`
    there already (a skill of the user's own)."""
    built, checkout = _view_home(root)
    name = f'setup-{NEW_STATE}'
    _write(checkout / 'skills' / name / 'skill' / 'SKILL.md', b'# Setup\n')
    _machine_list(checkout, skills=[name])
    _write(built.claude / 'skills' / 'own' / 'SKILL.md', b'# My own skill\n')
    return built, checkout, built.claude / 'skills' / name


def _rollback(built, checkout, check_only: bool = False) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = migrate_rollback.migrate_rollback(built.env, checkout, STAMP, check_only, True, _never, now=NOW)
    return code, out.getvalue()


def test_rollback_removes_the_folder_install_made(tmp_path, plan_seams):
    """Review T13b I-3: saved.json records the folder absent at save (absent_dirs); rollback deletes install's file
    (saved absent), then the folder, empty. The user's skills/ stays."""
    built, checkout, folder = _skill_home(tmp_path / 'machine')
    assert folder / 'SKILL.md' in migrate_plan.INSTALL_PREDICTED(built.env, checkout)
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 0
    saved = migrate_store.read_saved(built.claude / MIGRATION_DIR / STAMP)
    assert str(folder) in saved.absent_dirs and str(folder.parent) not in saved.absent_dirs
    _write(folder / 'SKILL.md', b'# Setup\n')  # install --apply's write
    code, out = _rollback(built, checkout)
    assert code == 0, out
    assert not folder.exists() and (folder.parent / 'own' / 'SKILL.md').is_file()


def test_held_state_folder_after_rollback_migrates_again(tmp_path, plan_seams):
    """Review T13b I-3, M2d: `<claude>/<new state>/` held only tests/ before migrate; install's notice copy makes a
    folder there. Rollback removes it: tests/ alone again, a second migrate plans."""
    built, checkout = _view_home(tmp_path / 'machine')
    _write(checkout / 'sinterlib' / 'one.py', b'# a module the notice copy takes\n')
    _write(built.claude / NEW_STATE / 'tests' / 'slug' / 'record.jsonl', b'{}\n')
    notice = built.claude / NEW_STATE / 'notice' / 'sinterlib' / 'one.py'
    assert notice in migrate_plan.INSTALL_PREDICTED(built.env, checkout)
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 0
    saved = migrate_store.read_saved(built.claude / MIGRATION_DIR / STAMP)
    assert str(built.claude / NEW_STATE / 'notice') in saved.absent_dirs
    _write(notice, b'# a module the notice copy takes\n')  # install --apply's write
    code, out = _rollback(built, checkout)
    assert code == 0, out
    assert sorted(path.name for path in (built.claude / NEW_STATE).iterdir()) == ['tests']
    assert _refusals(built, checkout) == []


class Killed(BaseException):
    """migrate --apply dying at a crash point: no `except Exception` in migrate catches it."""


def _half_run(root: Path, monkeypatch):
    """_view_home after migrate --apply died right after its state step: the new folders hold the untranslated
    record copy and the marker; record, settings, plugins, names and end never ran."""
    built, checkout = _view_home(root)

    def point(step: str, when: str) -> None:
        if (step, when) == ('state', 'after'):
            raise Killed(step)

    monkeypatch.setattr(migrate_store, 'CRASH_POINT', point)
    with contextlib.redirect_stdout(io.StringIO()), pytest.raises(Killed):
        migrate.migrate_apply(built.env, checkout, NOW, STAMP, None)
    monkeypatch.setattr(migrate_store, 'CRASH_POINT', lambda step, when: None)
    return built, checkout


def test_half_run_migrate_is_an_old_install(tmp_path, plan_seams, monkeypatch):
    """Spec line 110, review T13a I-1: an unfinished migrate counts as an old install. Past its state step the current
    record and the marker exist, so only the half run tells: every writer refuses naming migrate's own way out, and
    status, uninstall's plan and doctor say it first."""
    built, checkout = _half_run(tmp_path / 'machine', monkeypatch)
    assert planning.old_record(built.claude) is None and migrate_plan.half_runs(built.env)  # record rule alone: missed
    way_out = f'migrate --rollback {STAMP}'
    machine_file = _write(tmp_path / 'own-list.json', {'system': 'windows', 'rules': ['one']})
    before = _tree(built.root)
    for argv in (['install', '--machine', 'home'], ['install', '--machine', 'home', '--apply'],
                 ['install', '--machine-file', str(machine_file), '--apply'],
                 ['install', '--harness', config.ANTIGRAVITY, '--machine', 'home', '--apply'],
                 ['adopt', 'rules/one.md'], ['keep-local', KEPT], ['rollback'], ['rollback', '--apply'], ['packs'],
                 ['uninstall', '--apply']):
        code, out = _run(built, checkout, *argv)
        assert code == 1 and way_out in out.splitlines()[0] and 'Nothing was written' in out, (argv, out)
        assert _tree(built.root) == before, argv
    code, out = _run(built, checkout, 'status')
    assert way_out in out.splitlines()[0], out
    code, out = _run(built, checkout, 'status', '--brief')
    assert code == 0 and way_out in out, out
    code, out = _run(built, checkout, 'uninstall')
    assert code == 0 and way_out in out.splitlines()[0] and 'nothing is restored' not in out, out
    found = _doctor(built)
    assert list(found)[0] == 'old_install' and way_out in found['old_install'], found.get('old_install')
    assert _tree(built.root) == before


def test_uninstall_plan_on_a_half_run_says_its_line_only(tmp_path, plan_seams, monkeypatch):
    """Review T13a-N1: UNINSTALL_WAITS only with a live old record (test_uninstall_plan_on_old_install_waits_for_migrate:
    its before-Sinter backup sits in the old folder). A half run alone prints migrate's half-run line only."""
    built, checkout = _half_run(tmp_path / 'machine', monkeypatch)
    assert old_install.find(built.env, config.CLAUDE).record is None
    half = [migrate_plan.half_run_line(stamp) for stamp in migrate_plan.half_runs(built.env)]
    assert len(half) == 1 and f'migrate --rollback {STAMP}' in half[0]
    code, out = _run(built, checkout, 'uninstall')
    assert code == 0 and out.splitlines() == half, out


def test_finished_rollback_and_finished_migrate_are_no_half_run(tmp_path, plan_seams, monkeypatch):
    """A finished rollback closes its stamp: the machine is the old install again (its record alone says so, the
    line names migrate); a finished migrate is no old install at all: status, doctor and install's plan go ahead."""
    built, checkout = _half_run(tmp_path / 'machine', monkeypatch)
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate_rollback.migrate_rollback(built.env, checkout, STAMP, False, True, _never, now=NOW) == 0
    assert migrate_plan.half_runs(built.env) == []
    code, out = _run(built, checkout, 'status')
    assert code == 0 and out.splitlines()[0] == LINE and 'migrate --rollback' not in out, out
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, '20261206-130000', None) == 0
    assert old_install.find(built.env, config.CLAUDE) is None and old_install.find(built.env, config.ANTIGRAVITY) is None
    code, out = _run(built, checkout, 'status')
    assert LINE not in out and 'migrate --rollback' not in out, out
    assert 'old_install' not in _doctor(built)
    code, out = _run(built, checkout, 'install', '--machine', 'home')
    assert LINE not in out and 'migrate --rollback' not in out, out


def _never(prompt: str) -> str:
    raise AssertionError(f'asked for a typed yes: {prompt}')


def _migrated_claude(root: Path) -> tuple[dict[str, str], Path]:
    """A Claude home as migrate and install leave it: the current record, the marker, the old folder kept (frozen)."""
    home = root / 'home'
    claude = home / '.claude'
    env = {'USERPROFILE': str(home), 'HOME': str(home), 'CLAUDE_CONFIG_DIR': str(claude),
           'LOCALAPPDATA': str(root / 'local'), 'APPDATA': str(root / 'appdata')}
    _write(claude / NEW_STATE / 'installed.json', {'machine': 'home', NEW_RECORD_KEY: (root / 'checkout').as_posix(),
                                                   'commit': OLD_COMMIT, 'files': {'rules/one.md': 'x'},
                                                   'settings': {}})
    _write(claude / NEW_STATE / MIGRATED_MARK, STAMP.encode('utf-8'))
    _write(claude / 'rules' / 'one.md', b'# One\n')
    _write(claude / 'settings.json', {'env': {NEW_ENV_PREFIX + 'SHARE': '1'}})
    _write(claude / OLD_STATE / 'installed.json', {'machine': 'home'})  # the old folder, kept until clean
    _write(claude / NEW_STATE / 'backup' / STAMP / f'{OLD_STATE}-notes.md', b'frozen\n')  # a backup: frozen
    _write(claude / 'rules' / f'de{OLD_STATE}.md', b'# a word holding the letters, not the name\n')
    return env, claude


def test_verify_lists_old_paths_under_claude(tmp_path):
    env, claude = _migrated_claude(tmp_path)
    assert migrate_view.verify_after_install(env) == []
    recorded = f'skills/setup-{OLD_STATE}/SKILL.md'
    record = json.loads((claude / NEW_STATE / 'installed.json').read_text(encoding='utf-8'))
    record['files'][recorded] = 'y'
    _write(claude / NEW_STATE / 'installed.json', record)
    _write(claude / recorded, b'# the old setup skill\n')
    stray = claude / 'rules' / f'{OLD_STATE}-extra.md'
    _write(stray, b'# left over\n')
    _write(claude / 'settings.json', {'env': {OLD_ENV_PREFIX + 'SHARE': '1'}})
    lines = migrate_view.verify_after_install(env)
    assert any(recorded in line for line in lines), lines  # recorded, and live under {claude}
    assert any(str(stray) in line for line in lines), lines
    assert any(str(claude / 'settings.json') in line and OLD_ENV_PREFIX in line for line in lines), lines
    assert not any(f'de{OLD_STATE}' in line or 'backup' in line or str(claude / OLD_STATE) in line
                   for line in lines), lines


def test_verify_compares_options_of_installed_plugins_only(tmp_path):
    """Review T13b I-1: verify's options map is M4.5 (v)'s, built from the saved installed_plugins.json; a stale
    config of a plugin no longer installed is never configured, so never a FAIL."""
    env, claude = _migrated_claude(tmp_path)
    settings, installed = claude / 'settings.json', claude / 'plugins' / 'installed_plugins.json'
    live = json.loads(settings.read_text(encoding='utf-8'))
    _write(settings, {'pluginConfigs': {f'stale@{OLD_MARKETPLACE}': {'options': {'a': 1}},
                                        f'kept@{OLD_MARKETPLACE}': {'options': {'b': 2}}}})
    _write(installed, {'version': 2, 'plugins': {f'kept@{OLD_MARKETPLACE}': [{'scope': 'user'}]}})
    migrate_store.save_copies(claude / MIGRATION_DIR / STAMP, migrate_store.SavedSources(files=[settings, installed]))
    _write(settings, {**live, 'pluginConfigs': {f'kept@{NEW_MARKETPLACE}': {'options': {'b': 2}}}})
    assert migrate_view.verify_after_install(env) == []
    _write(settings, {**live, 'pluginConfigs': {f'kept@{NEW_MARKETPLACE}': {'options': {'b': 3}}}})
    lines = migrate_view.verify_after_install(env)
    assert len(lines) == 1 and f'kept@{NEW_MARKETPLACE}' in lines[0], lines


def test_verify_old_state_token_only_under_a_config_folder(tmp_path):
    """Review T13b M-3: the old state folder counts in a settings file under a config folder only; a checkout folder
    named with the old name (a marketplace source path) is none."""
    env, claude = _migrated_claude(tmp_path)
    source = {'source': 'directory', 'path': f'C:/Dev/{OLD_STATE}/mods'}
    _write(claude / 'settings.json', {'extraKnownMarketplaces': {NEW_MARKETPLACE: {'source': source}}})
    assert migrate_view.verify_after_install(env) == []
    for written in (f'~/.claude/{OLD_STATE}/handoffs/**', f'{claude.as_posix()}/{OLD_STATE}/x',
                    f'~\\.gemini\\{OLD_STATE}\\y'):
        _write(claude / 'settings.json', {'permissions': {'allow': [f'Edit({written})']}})
        lines = migrate_view.verify_after_install(env)
        assert len(lines) == 1 and str(claude / 'settings.json') in lines[0], (written, lines)


def test_verify_old_name_only_inside_write_roots(tmp_path):
    """Ruling T14a-C2: a recorded checkout, root, project or interpreter path holding the old name is never a FAIL
    (a checkout folder keeps the old name on many machines); an old path under <claude> or an old marketplace id is."""
    env, claude = _migrated_claude(tmp_path / f'c--dev-{OLD_STATE}')
    checkout = (tmp_path / 'Dev' / OLD_STATE.upper()).as_posix()
    home = Path(env['HOME']).as_posix()
    record_file = claude / NEW_STATE / 'installed.json'
    record = json.loads(record_file.read_text(encoding='utf-8'))
    hook = {'path': ['hooks'], 'hook': True, 'value': None}
    record.update({NEW_RECORD_KEY: checkout, 'root': f'{checkout}/projects', 'projects_folder': f'{checkout}/projects'})
    record['settings'] = {
        f'hooks.SessionStart.startup:"{checkout}/.venv/python.exe" "{claude.as_posix()}/hooks/notice.py"': hook,
        f'hooks.Stop.stop:python "{checkout}\\hooks\\stop.py"': hook,
        f'hooks.Stop.home:python {home}/.claude/hooks/home.py': hook,
        f'extraKnownMarketplaces.{NEW_MARKETPLACE}.source.path': hook}
    _write(record_file, record)
    assert migrate_view.verify_after_install(env) == []
    for key in (f'hooks.Stop.old:python "{claude.as_posix()}/{OLD_STATE}/notice/notice.py"',
                f'hooks.Stop.old:python "{claude}\\hooks\\{OLD_STATE}-notice.py"',
                f'hooks.Stop.old:python ~/.claude/{OLD_STATE}/notice.py',
                f'hooks.Stop.old:python {home}/.gemini/{OLD_STATE}/notice.py',
                f'enabledPlugins.guard@{OLD_MARKETPLACE}'):
        _write(record_file, {**record, 'settings': {**record['settings'], key: hook}})
        lines = migrate_view.verify_after_install(env)
        assert len(lines) == 1 and 'records' in lines[0] and key in lines[0], (key, lines)


def test_verify_unquoted_path_right_after_the_key_colon(tmp_path):
    """Review I5 (T14b-m1): an interpreter under an old-named checkout, unquoted right after a settings id's colon, is
    outside the write roots: no FAIL; an old path under <claude> in that place still is one."""
    env, claude = _migrated_claude(tmp_path)
    checkout = (tmp_path / 'Dev' / OLD_STATE.upper()).as_posix()
    record_file = claude / NEW_STATE / 'installed.json'
    record = json.loads(record_file.read_text(encoding='utf-8'))
    hook = {'path': ['hooks'], 'hook': True, 'value': None}
    record['settings'] = {
        f'hooks.SessionStart.startup:{checkout}/.venv/Scripts/python.exe "{claude.as_posix()}/hooks/notice.py"': hook,
        f'hooks.Stop.stop:{checkout}\\.venv\\Scripts\\python.exe {claude.as_posix()}/hooks/stop.py': hook,
        f'hooks.Stop.posix:/opt/{OLD_STATE}/bin/python {claude.as_posix()}/hooks/stop.py': hook}
    _write(record_file, record)
    assert migrate_view.verify_after_install(env) == []
    for key in (f'hooks.Stop.old:{claude.as_posix()}/{OLD_STATE}/notice.py',
                f'hooks.Stop.old:~/.claude/{OLD_STATE}/notice.py'):
        _write(record_file, {**record, 'settings': {**record['settings'], key: hook}})
        lines = migrate_view.verify_after_install(env)
        assert len(lines) == 1 and 'records' in lines[0] and key in lines[0], (key, lines)


def test_verify_goes_alone(tmp_path):
    """Review T13b M-6: `--verify` with another mode flag refuses, exit 1, nothing done."""
    built, checkout = _home(tmp_path / 'machine')
    before = _tree(built.root)
    for flag in ('--apply', '--clean'):
        code, out = _run(built, checkout, 'migrate', '--verify', flag)
        assert code == 1 and '--verify goes alone' in out and flag in out, (flag, out)
    assert _tree(built.root) == before


def test_rehearse_verify_refuses_root_outside_dir(tmp_path, monkeypatch):
    folder = tmp_path / 'rehearse'
    built, checkout = _home(folder / 'machine')
    monkeypatch.setattr(migrate_plan, 'REAL_HOME', lambda: tmp_path / 'real' / 'home')
    opened: list[Path] = []
    monkeypatch.setattr(migrate_view, 'OPEN_DATABASE', opened.append)
    outside = tmp_path / 'real-projects'
    record = json.loads((built.claude / OLD_STATE / 'installed.json').read_text(encoding='utf-8'))
    shutil.rmtree(built.claude / OLD_STATE)  # cleaned: the record is read from the new folder (R3 I-1)
    for parent in (built.claude, built.gemini):
        _write(parent / NEW_STATE / MIGRATED_MARK, STAMP.encode('utf-8'))
    tokens = _write(built.claude / NEW_STATE / 'tokens.db', b'')
    _write(built.claude / NEW_STATE / 'installed.json', {**record, 'projects_folder': outside.as_posix()})
    code, out = _run(built, checkout, 'migrate', '--verify', '--rehearse', str(folder))
    assert code == 1 and str(outside) in out and opened == [], out  # refused before any database opens
    _write(built.claude / NEW_STATE / 'installed.json', {**record, 'projects_folder': built.projects.as_posix()})
    monkeypatch.setattr(migrate_plan, 'RUN_SESSIONS', lambda args, env: (0, '[]'))
    code, out = _run(built, checkout, 'migrate', '--verify', '--rehearse', str(folder))
    assert opened == [tokens] and 'REHEARSAL' in out.splitlines()[0], out


def test_uninstall_after_migrate_keeps_state_until_clean(tmp_path):
    """Review T13a M6: after migrate the new state folder holds the marker; deleted by hand before `migrate --clean`
    removed the old folder, the machine reads as an old install again. Uninstall's advice waits for clean."""
    _env, claude = _migrated_claude(tmp_path)
    record = planning.load_record(claude)
    lines = uninstalling.main(claude, claude, record, False, NOW)
    kept = [line for line in lines if line.startswith('Kept:')]
    assert len(kept) == 1 and 'migrate --clean' in kept[0] and 'by hand' in kept[0], lines
    done = uninstalling.main(claude, claude, record, True, NOW)
    assert any(line.startswith('Uninstalled. Kept:') and 'migrate --clean' in line for line in done), done
    shutil.rmtree(claude / OLD_STATE)  # clean ran: plain advice again
    kept = [line for line in uninstalling.format_plan(claude, claude, record, [], '') if line.startswith('Kept:')]
    assert len(kept) == 1 and 'migrate --clean' not in kept[0] and 'by hand' in kept[0], kept


# --- T13c1: the install after migrate (M9 (b), M5, R5) ---

def _migrated(root: Path):
    """_view_home after migrate --apply: both harnesses' installs pending."""
    built, checkout = _view_home(root)
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 0
    assert sorted(_pending(built)) == sorted(config.SWEPT_HARNESSES)
    return built, checkout


def _stamp_dir(built) -> Path:
    return built.claude / MIGRATION_DIR / STAMP


def _pending(built) -> list[str]:
    return json.loads((_stamp_dir(built) / PENDING_FILE).read_text(encoding='utf-8'))['harnesses']


def _listed(built) -> list[str]:
    """What a migrate rollback would lose now (M6), against the current end.json."""
    stamp_dir = _stamp_dir(built)
    saved = migrate_store.read_saved(stamp_dir)
    return migrate_store.listing(saved, migrate_store.CreatedList(stamp_dir), migrate_store.NewDirs(stamp_dir).paths(),
                                 migrate_store.read_end(stamp_dir), migrate_store.verb_restored(saved))


def _install(built, checkout, *flags, now=NOW) -> tuple[int, str]:
    # Antigravity's install names no machine: its record holds the list it was given (config.LOCAL), as migrate prints
    machine = [] if '--harness' in flags else ['--machine', 'home']
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = load_installer().main(['install', *machine, *flags, '--apply'], env=built.env, now=now,
                                     python_ok=lambda command: True, **installer_kwargs(checkout))
    return code, out.getvalue()


def test_install_success_rewrites_end_then_clears_pending(tmp_path, plan_seams):
    """M9 (b): the Claude install while pending: end.json takes its writes (none listed after it) and the commit its
    record holds (M-8), then Claude's flag clears; Antigravity's stays."""
    built, checkout = _migrated(tmp_path / 'machine')
    record_file = built.claude / NEW_STATE / 'installed.json'
    before = record_file.read_bytes()
    code, out = _install(built, checkout)
    assert code == 0 and out.splitlines()[-1] == statusing.CHECK_PASS, out
    made = applying.backup_folders(built.claude)[-1]
    assert record_file.read_bytes() != before and (made / applying.MANIFEST).is_file()  # install wrote
    assert _listed(built) == []  # none of it listed
    end = migrate_store.read_end(_stamp_dir(built))
    assert end.install_commit == json.loads(record_file.read_text(encoding='utf-8'))['commit']
    assert _pending(built) == [config.ANTIGRAVITY]


def test_end_rewrite_carries_foreign_writes(tmp_path, plan_seams):
    """I-3 b: writes after migrate that install did not make (a changed handoff, a new file) stay listed after the
    install's end rewrite; only install's own entries changed."""
    built, checkout = _migrated(tmp_path / 'machine')
    handoff = next((built.claude / NEW_STATE / 'handoffs').rglob('handoff.md'))
    _write(handoff, b'# Handoff\n\nNext: written after migrate.\n')
    foreign = _write(built.claude / NEW_STATE / 'foreign.txt', b'written after migrate\n')
    assert _listed(built) == sorted([str(handoff), str(foreign)])
    code, out = _install(built, checkout)
    assert code == 0, out
    assert _listed(built) == sorted([str(handoff), str(foreign)]) and _pending(built) == [config.ANTIGRAVITY]


def test_pending_per_harness(tmp_path, plan_seams):
    """I-5: the Claude install clears Claude's flag only; the Antigravity install then clears its own, and its writes
    (plugin folder, record under ~/.gemini) are not listed either."""
    built, checkout = _migrated(tmp_path / 'machine')
    assert _install(built, checkout)[0] == 0
    assert _pending(built) == [config.ANTIGRAVITY]
    record_file = built.gemini / NEW_STATE / 'installed.json'
    before = record_file.read_bytes()
    code, out = _install(built, checkout, '--harness', config.ANTIGRAVITY)
    assert code == 0 and out.splitlines()[-1] == statusing.CHECK_PASS, out
    assert record_file.read_bytes() != before
    assert _pending(built) == [] and _listed(built) == []


@pytest.mark.parametrize('how', ['update', 'clear', 'missing'])
def test_end_rewrite_failure_keeps_pending(tmp_path, plan_seams, monkeypatch, how):
    """T13c-m1: the end rewrite or the flag clear fails: Check: FAIL, both flags kept, end.json as it was; end.json
    gone names the rollback (another install fails the same way)."""
    built, checkout = _migrated(tmp_path / 'machine')
    stamp_dir = _stamp_dir(built)
    end_file = stamp_dir / migrate_store.END_FILE
    end_before = end_file.read_bytes()

    def fail(*args, **kwargs):
        raise OSError('disk full')

    if how == 'update':
        monkeypatch.setattr(migrate_install, 'update_end', fail)
    elif how == 'clear':
        monkeypatch.setattr(migrate_install, 'clear_pending', fail)
    else:
        end_file.unlink()
    code, out = _install(built, checkout)
    assert code == 1 and out.splitlines()[-1] == statusing.CHECK_FAIL, out
    assert sorted(_pending(built)) == sorted(config.SWEPT_HARNESSES)
    if how == 'missing':
        assert f'run `migrate --rollback {STAMP}`' in out and 'run the same install again' not in out, out
        assert not end_file.exists()
        return
    assert 'could not finish taking this install' in out and 'run the same install again' in out, out
    assert how == 'clear' or end_file.read_bytes() == end_before


@pytest.mark.parametrize('how', ['check', 'stop', 'verify'])
def test_install_failure_keeps_pending_and_end(tmp_path, plan_seams, monkeypatch, how):
    """Check: FAIL (its own cause, or migrate --verify's: M5) or a stop part way: the flag stays, end.json unchanged."""
    built, checkout = _migrated(tmp_path / 'machine')
    end_file = _stamp_dir(built) / migrate_store.END_FILE
    end_before = end_file.read_bytes()
    if how == 'check':
        monkeypatch.setattr(statusing, '_check', lambda ctx, python_ok: (['a cause'], [], False))
    elif how == 'stop':
        real = applying.write_bytes

        def stop(path, data):
            if path.name == 'installed.json':
                raise OSError('disk full')
            real(path, data)
        monkeypatch.setattr(applying, 'write_bytes', stop)
    else:
        _write(built.claude / f'{OLD_STATE}-notes.md', b'an old name at the top of the config folder\n')
    code, out = _install(built, checkout)
    assert code == 1 and statusing.CHECK_FAIL in out, out
    if how == 'verify':
        assert f'{OLD_STATE}-notes.md' in out, out
    assert sorted(_pending(built)) == sorted(config.SWEPT_HARNESSES) and end_file.read_bytes() == end_before


def test_install_clears_pending_and_cleans(tmp_path, plan_seams):
    """R5: install calls migrate --clean on every run: the migration's install says when the old folders go (the
    window counts from its end rewrite); a later install, the window passed, removes them and the stamp folder. While
    another harness's install is pending, clean leaves both (review N3)."""
    built, checkout = _migrated(tmp_path / 'machine')
    stamp_dir = _stamp_dir(built)
    code, out = _install(built, checkout)
    assert code == 0 and _pending(built) == [config.ANTIGRAVITY], out
    assert f'left {stamp_dir} and the old state folders it replaced: install pending for {config.ANTIGRAVITY}' in out
    assert out.splitlines()[-1] == statusing.CHECK_PASS
    code, out = _install(built, checkout, '--harness', config.ANTIGRAVITY)
    assert code == 0 and _pending(built) == [], out
    assert f'kept {stamp_dir} and the old state folders it replaced until' in out, out
    assert out.splitlines()[-1] == statusing.CHECK_PASS
    code, out = _install(built, checkout, now=NOW + timedelta(days=migrate_end.CLEAN_AFTER_DAYS))
    assert code == 0 and out.splitlines()[-1] == statusing.CHECK_PASS, out
    assert not stamp_dir.exists() and not (built.claude / OLD_STATE).exists(), out
    assert f'removed {built.claude / OLD_STATE}' in out


def test_old_setup_skill_removed_by_install_after_migrate(tmp_path, plan_seams):
    """The old install's setup skill (recorded) goes with the install after migrate, the new one lands, the user's
    own skill stays; neither write is listed."""
    built, checkout, folder = _skill_home(tmp_path / 'machine')
    old_skill = _write(built.claude / 'skills' / f'setup-{OLD_STATE}' / 'SKILL.md', b'# Old setup\n')
    record_file = built.claude / OLD_STATE / 'installed.json'
    record = json.loads(record_file.read_text(encoding='utf-8'))
    record['files'][old_skill.relative_to(built.claude).as_posix()] = _sha(old_skill.read_bytes())
    _write(record_file, record)
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 0
    code, out = _install(built, checkout)
    assert code == 0 and out.splitlines()[-1] == statusing.CHECK_PASS, out
    assert not old_skill.parent.exists() and (folder / 'SKILL.md').is_file()
    assert (built.claude / 'skills' / 'own' / 'SKILL.md').is_file()
    assert _listed(built) == []


def test_uninstall_then_install_after_migrate_is_fresh(tmp_path, plan_seams):
    """Carry 3 (I-6): after migrate and an uninstall (the new records gone, the markers kept) install acts as a fresh
    install: no old-install line, a first backup (marked), a new record. Its writes take the end state; the Antigravity
    record's removal, not install's, stays listed."""
    built, checkout = _migrated(tmp_path / 'machine')
    for parent in (built.claude, built.gemini):
        (parent / NEW_STATE / 'installed.json').unlink()
    code, out = _install(built, checkout)
    assert code == 0 and LINE not in out and out.splitlines()[-1] == statusing.CHECK_PASS, out
    assert applying.has_first_mark(applying.backup_folders(built.claude)[-1])
    assert (built.claude / NEW_STATE / 'installed.json').is_file()
    assert _listed(built) == [str(built.gemini / NEW_STATE / 'installed.json')]


# --- T13c2: a killed or failed install after migrate, then migrate --rollback (S M6, M9; carries 4, 9) ---

KILL_POINTS = ('before-manifest', 'after-manifest', 'mid-items', 'before-done-mark', 'before-flag-cleared')
OLD_BACKUP_STAMP = '2026-11-02_100000'  # an old install after old_home's first one: the old rollback has a plan
OLD_ITEM = 'rules/old.md'  # that install's one write


def _machine_tree(built) -> dict[str, str | None]:
    """What rollback must leave: every file under the fake machine (home, local, appdata, projects, checkout) by
    sha256, every folder as None. Left out: the migration folder (rollback keeps its stamp folder: its own record) and
    the session-roles SQLite sidecars; sessions.db by CONTENT_HASH (the names verb rewrites its file, rows kept)."""
    skip = built.claude / MIGRATION_DIR
    found: dict[str, str | None] = {}
    for path in sorted(built.root.rglob('*')):
        if path == skip or skip in path.parents:
            continue
        if 'session-roles' in path.parts and path.name.endswith((*migrate_store.SQLITE_SIDECARS, '-journal')):
            continue
        key = path.relative_to(built.root).as_posix()
        if path.is_dir():
            found[key] = None
        else:
            found[key] = migrate_store.content_hash(path) if path.name == 'sessions.db' else _sha(path.read_bytes())
    return found


def _path_states(paths: list[Path]) -> dict[str, str | None]:
    return {str(path): _sha(path.read_bytes()) if path.is_file() else 'folder' if path.is_dir() else None
            for path in paths}


def _install_killed(built, checkout, point: str) -> list[Path]:
    """install --apply after migrate dying at `point` (Killed: install's and apply's handlers miss it); the patch
    undone after. Returns the paths apply.write_bytes was called with."""
    seen: list[Path] = []
    real_write = applying.write_bytes

    def write(path, data):
        seen.append(path)
        if point == 'after-manifest' or (point == 'mid-items' and len(seen) == 2):
            raise Killed(point)
        real_write(path, data)
        if point == 'before-done-mark' and path == planning.record_path(built.claude):
            raise Killed(point)

    def backup(*args, **kwargs):
        real_backup(*args, **kwargs)
        raise Killed(point)  # the backup folder made, its manifest not written

    def clear(stamp_dir, harness):
        raise Killed(point)  # end.json took the install's writes; the flag not cleared yet

    real_backup = applying._backup
    module, name, fake = {'before-manifest': (applying, '_backup', backup),
                          'before-flag-cleared': (migrate_install, 'clear_pending', clear)}.get(
        point, (applying, 'write_bytes', write))
    real = getattr(module, name)
    setattr(module, name, fake)
    try:
        with pytest.raises(Killed):
            _install(built, checkout)
    finally:
        setattr(module, name, real)
    return seen


def _before_migrate(built, checkout):
    """The tree, install's predicted paths' states, and the new state folders (absent): before migrate --apply."""
    predicted = migrate_plan.INSTALL_PREDICTED(built.env, checkout)
    new_folders = [built.claude / NEW_STATE, built.gemini / NEW_STATE]
    assert predicted and not any(folder.exists() for folder in new_folders)
    tree, states = _machine_tree(built), _path_states(predicted)
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 0
    return tree, predicted, states, new_folders


def _assert_restored(built, tree, predicted, states, new_folders) -> None:
    assert _path_states(predicted) == states  # copied back or deleted
    assert not any(folder.exists() for folder in new_folders)
    assert _machine_tree(built) == tree
    assert migrate_rollback.RollbackRecord(_stamp_dir(built)).finished()


@pytest.mark.parametrize('point', KILL_POINTS)
def test_install_killed_at_each_point_then_rollback_restores(tmp_path, plan_seams, point):
    """S M9, M6: the install after migrate dies at `point`; both flags stay. migrate --rollback --accept-loss puts the
    machine back as before migrate: install's predicted paths copied back or deleted, the new state folders gone. The
    list installs a skill too: install writes two files before its record."""
    built, checkout, _folder = _skill_home(tmp_path / 'machine')
    tree, predicted, states, new_folders = _before_migrate(built, checkout)
    seen = _install_killed(built, checkout, point)
    record = planning.record_path(built.claude)
    if point == 'mid-items':  # one live write done, the next one killed, the record not reached
        assert seen[0] != record and seen[1] != record and _under(seen[0], built.claude), seen
    newest = applying.backup_folders(built.claude)[-1]  # what the kill left (T13c1 notes)
    assert (newest / applying.MANIFEST).is_file() == (point != 'before-manifest'), point
    assert (newest / applying.INSTALL_DONE_MARK).is_file() == (point == 'before-flag-cleared'), point
    assert (seen[-1:] == [record]) == (point == 'before-done-mark'), seen  # the record written, then killed
    end = migrate_store.read_end(_stamp_dir(built))
    assert (end.install_commit is not None) == (point == 'before-flag-cleared'), point
    assert sorted(_pending(built)) == sorted(config.SWEPT_HARNESSES)
    code, out = _rollback(built, checkout)
    assert code == 0, out
    _assert_restored(built, tree, predicted, states, new_folders)


def test_install_check_fail_abort_restores(tmp_path, plan_seams, monkeypatch):
    """The install after migrate wrote all of it, then Check: FAIL: the flag stays. The user gives the migration up:
    migrate --rollback --accept-loss puts the machine back as before migrate (the skill folder install made gone)."""
    built, checkout, _folder = _skill_home(tmp_path / 'machine')
    tree, predicted, states, new_folders = _before_migrate(built, checkout)
    monkeypatch.setattr(statusing, '_check', lambda ctx, python_ok: (['a cause'], [], False))
    code, out = _install(built, checkout)
    assert code == 1 and statusing.CHECK_FAIL in out, out
    assert (applying.backup_folders(built.claude)[-1] / applying.INSTALL_DONE_MARK).is_file()  # it wrote all
    assert sorted(_pending(built)) == sorted(config.SWEPT_HARNESSES)
    code, out = _rollback(built, checkout)
    assert code == 0, out
    _assert_restored(built, tree, predicted, states, new_folders)


def _old_install_backup(built) -> None:
    """A later old install (its backup folder: manifest, done mark) writing OLD_ITEM: the old `rollback` plans its undo.
    The record written after its manifest (rollback skips a backup newer than the record)."""
    folder = built.claude / OLD_STATE / 'backup' / OLD_BACKUP_STAMP
    record_file = built.claude / OLD_STATE / 'installed.json'
    live = _write(built.claude / OLD_ITEM, b'# Old\n')
    manifest = {'record_before': record_file.read_text(encoding='utf-8'), 'from_commit': '0' * 40,
                'to_commit': OLD_COMMIT, 'items': [{'id': OLD_ITEM, 'kind': 'file', 'action': 'add', 'old_sha': None,
                                                    'new_sha': _sha(live.read_bytes())}]}
    _write(folder / applying.MANIFEST, manifest)
    _write(folder / applying.INSTALL_DONE_MARK, b'This install finished.\n')
    made = (folder / applying.MANIFEST).stat().st_mtime
    os.utime(record_file, (made + 10, made + 10))


def _old_rollback_plan(built, checkout, scratch: Path) -> list[str]:
    """The old installer's `rollback` plan: rollback's plan over a copy of the old state folder read as its own folder
    (copytree keeps mtimes: the plan orders by them); no migration root."""
    data = scratch / 'data'
    shutil.rmtree(data, ignore_errors=True)
    shutil.copytree(built.claude / OLD_STATE, planning.record_path(data).parent)
    try:
        return rolling.main(built.claude, data, checkout, False, [], NOW, migration=scratch / 'none',
                            harness=config.CLAUDE)
    except config.Refusal as error:
        return [f'refused: {error}']


def test_apply_install_rollback_tree_equal(tmp_path, plan_seams):
    """S M6: migrate --apply, both harness installs (Check: pass, nothing pending, nothing listed), then migrate
    --rollback (no typed yes): the whole fake machine and the project sessions.db equal before migrate, created.json's
    paths gone, the old install's own `rollback` plans the same. The list installs a skill (a folder install makes)."""
    built, checkout, _folder = _skill_home(tmp_path / 'machine')
    _old_install_backup(built)
    plan = _old_rollback_plan(built, checkout, tmp_path / 'old-plan')
    assert plan[0].startswith(f'Undo the install of {OLD_BACKUP_STAMP}') and any(OLD_ITEM in line for line in plan), plan
    tree, predicted, states, new_folders = _before_migrate(built, checkout)
    for flags in ((), ('--harness', config.ANTIGRAVITY)):
        code, out = _install(built, checkout, *flags)
        assert code == 0 and out.splitlines()[-1] == statusing.CHECK_PASS, out
    assert _pending(built) == [] and _listed(built) == []
    created = migrate_store.CreatedList(_stamp_dir(built)).paths()
    assert created
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = migrate_rollback.migrate_rollback(built.env, checkout, STAMP, False, False, _never, now=NOW)
    assert code == 0, out.getvalue()
    assert not any(os.path.lexists(path) for path in created)
    _assert_restored(built, tree, predicted, states, new_folders)
    assert _old_rollback_plan(built, checkout, tmp_path / 'old-plan') == plan


def test_apply_then_install_then_rollback_restores(tmp_path, plan_seams):
    """Carry 4 (T10b C-1): migrate --apply, the Claude install, then plain migrate --rollback: install's writes are in
    the end state, so nothing is listed and no typed yes is asked; Antigravity's flag pending is no bar. The machine is
    as before migrate."""
    built, checkout = _view_home(tmp_path / 'machine')
    tree, predicted, states, new_folders = _before_migrate(built, checkout)
    code, out = _install(built, checkout)
    assert code == 0 and _pending(built) == [config.ANTIGRAVITY], out
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = migrate_rollback.migrate_rollback(built.env, checkout, STAMP, False, False, _never, now=NOW)
    assert code == 0, out.getvalue()
    _assert_restored(built, tree, predicted, states, new_folders)


def test_rollback_removes_a_bytecode_only_folder_then_migrates_again(tmp_path, plan_seams):
    """Carry 9, M2d: install's notice copy ran, so Python left `__pycache__` folders of *.pyc in
    `<claude>/<new state>/notice/` (absent at save). Rollback deletes install's file, then the caches (Python makes
    them again) and the folders: tests/ alone again, and a second migrate runs."""
    built, checkout = _view_home(tmp_path / 'machine')
    _write(checkout / 'sinterlib' / 'one.py', b'# a module the notice copy takes\n')
    _write(built.claude / NEW_STATE / 'tests' / 'slug' / 'record.jsonl', b'{}\n')
    notice = built.claude / NEW_STATE / 'notice'
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, STAMP, None) == 0
    assert str(notice) in migrate_store.read_saved(_stamp_dir(built)).absent_dirs
    _write(notice / 'sinterlib' / 'one.py', b'# a module the notice copy takes\n')  # install --apply's write
    _write(notice / '__pycache__' / 'notice.cpython-313.pyc', b'bytecode')
    _write(notice / 'sinterlib' / '__pycache__' / 'one.cpython-313.pyc', b'bytecode')
    code, out = _rollback(built, checkout)
    assert code == 0, out
    assert sorted(path.name for path in (built.claude / NEW_STATE).iterdir()) == ['tests']
    assert _refusals(built, checkout) == []
    with contextlib.redirect_stdout(io.StringIO()):
        assert migrate.migrate_apply(built.env, checkout, NOW, '20261206-130000', None) == 0


def test_a_database_on_a_share_is_opened_by_the_empty_authority_uri(monkeypatch):
    """j661: SQLite refuses file://server/...; a share needs file:////server/.... resolve stubbed: no network."""
    opened = []

    class Refused(Exception):
        pass

    def connect(target, **_):
        opened.append(target)
        raise Refused

    monkeypatch.setattr(migrate_view.sqlite3, 'connect', connect)
    monkeypatch.setattr(Path, 'resolve', lambda self, strict=False: self)
    with pytest.raises(Refused):
        migrate_view._open_read_only(Path('//server/share/claude/tokens.db'))
    assert opened == ['file:////server/share/claude/tokens.db?mode=ro']

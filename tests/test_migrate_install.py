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
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import ROOT, installer_kwargs, load_installer
from old_home import build_old_home
from test_rename_after import MAP, rename
from sinterlib import antigravity, config, doctor, extensions, migrate_plan, migrate_plugins, migrate_quiet
from sinterlib import apply as applying
from sinterlib import migrate_rollback, packs
from sinterlib import plan as planning
from sinterlib import rollback as rolling
from sinterlib import status as statusing
from sinterlib import uninstall as uninstalling
from sinterlib.migrate import PENDING_FILE
from sinterlib.migrate_store import RECORD_FILE
from sinterlib.old_names import MIGRATED_MARK, MIGRATION_DIR, NEW_INSTALLER, NEW_STATE, OLD_STATE

LINE = f'old install: run `{NEW_INSTALLER} migrate`'  # the setup skill and README point to this text (carry 6)
NOW = datetime(2026, 12, 6, 12, 0, 0)
STAMP = '20261206-120000'
OLD_COMMIT = 'a' * 40
MACHINE_FILE = '<machine file>'  # in WRITERS: the path of a machine list made per test
KEPT = 'agents/helper.md'
INSTALLER_ROWS = [row for row in MAP.state_sites if row[2].startswith('installer')]
WRITERS = [  # MAP installer row (its module, a word of its pattern) -> commands writing there; a new row fails until named
    (applying, 'backup', [['install', '--apply'], ['adopt', 'rules/one.md']]),
    (config, 'installed.json', [['install', '--machine', 'home', '--apply']]),
    (config, 'ctx.data', [['install', '--apply'], ['keep-local', KEPT]]),
    (config, 'machine.json', [['install', '--machine-file', MACHINE_FILE, '--apply']]),
    (config, 'plugins', [['install', '--harness', config.ANTIGRAVITY, '--apply']]),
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
                           which=lambda name: None, drives=lambda: [], linux_roots=(), cwd=lambda: built.project)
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


def test_uninstall_reads_old_record(tmp_path):
    built, checkout = _home(tmp_path)
    helper = _write(built.claude / KEPT, b'# helper\n')
    old = built.claude / OLD_STATE / 'installed.json'
    record = json.loads(old.read_text(encoding='utf-8'))
    record['files'] = {KEPT: hashlib.sha256(helper.read_bytes()).hexdigest()}
    _write(old, record)
    before = _tree(built.root)
    code, out = _run(built, checkout, 'uninstall')
    lines = out.splitlines()
    assert code == 0 and lines[0] == LINE, out
    assert f'(machine "home", from {built.checkout.as_posix()})' in lines[1], out  # the checkout key, translated
    assert any(line.split() == ['remove', KEPT] for line in lines), out
    code, out = _run(built, checkout, 'uninstall', '--apply')
    assert code == 1 and LINE in out, out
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

"""The window script (scripts/sinter_window.py, loaded by path: it lives on main, outside the rename) against this
tree's real CLI (T14 part b): every BRANCH_COMMANDS template parses with sinter.py's and sessions.py's own parsers;
the window's quiet rules and migrate's give the same blockers; the window's own listing and undo code read real
migrate runs (in-process through the window's RUN seam, argv from its templates) the way the spec says (R2-I5,
W4-I2, W4-I3). Homes from old_home only (assert_old() first, in _home); seams from the earlier migrate tests."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import ROOT, installer_kwargs, load_installer
from test_migrate_apply import OUTSIDE_PID, STAMP, _home, seams  # noqa: F401 (seams: autouse)
from test_migrate_end import _open_rollback
from test_migrate_rollback import _foreign, _rollback, undo_seams  # noqa: F401 (undo_seams: autouse)
from test_migrate_steps import NOW, _apply, _stamp_dir, _tree, crash  # noqa: F401 (crash: autouse)
from sinterlib import migrate_end as end_side
from sinterlib import migrate_plan, migrate_quiet
from sinterlib.migrate_plan import REHEARSAL_LINE, ROLLBACK_FILE
from sinterlib.migrate_quiet import Proc
from sinterlib.migrate_rollback import NOTHING_TO_UNDO, STOPPED, RollbackRecord
from sinterlib.old_names import MIGRATION_DIR, NEW_INSTALLER, NEW_STATE, OLD_STATE

WINDOW_SCRIPT = ROOT / 'scripts' / 'sinter_window.py'
SESSIONS_SCRIPT = ROOT / 'skills' / 'sessions' / 'skill' / 'sessions.py'
# The window copy this branch started from (W3, main fb1137d; LF bytes): its templates predate W4 (`--in-run`,
# `--restamp`, no `end_check`), which this branch's migrate dropped. The rebase onto main brings W4's copy; this
# skip then ends by itself (any other copy runs every test).
PRE_W4_WINDOW = 'fb6ce4c9456b87d30f661cae0c3c709464b5db82a538ca04159d5a376a590efd'
LATER_STAMP = '20261216-120000'
MACHINE = 'home'
PID = re.compile(r'pid (\d+)')


def _window_digest() -> str:
    return hashlib.sha256(WINDOW_SCRIPT.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


if _window_digest() == PRE_W4_WINDOW:
    pytest.skip('CANNOT RUN: scripts/sinter_window.py is the pre-W4 copy (main fb1137d); the rebase onto main brings '
                "the window these tests read", allow_module_level=True)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve the module by name
    spec.loader.exec_module(module)
    return module


window = _load('window_contract_window', WINDOW_SCRIPT)


def _sessions_parser():
    sys.path.insert(0, str(SESSIONS_SCRIPT.parent))  # sessions.py imports its sibling modules
    try:
        return _load('window_contract_sessions', SESSIONS_SCRIPT).build_parser()
    finally:
        sys.path.remove(str(SESSIONS_SCRIPT.parent))


def _values(tmp_path: Path, rehearse: Path | None) -> dict:
    return {'stamp': STAMP, 'old': str(tmp_path / 'Old'), 'new': str(tmp_path / 'New'), 'machine': MACHINE,
            'rehearse': str(rehearse) if rehearse is not None else None}


# --- templates against the parsers (I3, R2-I1) ---

def test_window_commands_parse(tmp_path):
    """Each template, placeholders filled, both `{rehearse}` forms, parses with the parser of the program it names;
    the program is this tree's file; migrate's mode flags land where migrate reads them."""
    parsers = {NEW_INSTALLER: load_installer().build_parser(**installer_kwargs(ROOT)),
               'skills/sessions/skill/sessions.py': _sessions_parser()}
    rehearse = tmp_path / 'dir'
    for key, template in window.BRANCH_COMMANDS.items():
        for folder in (None, rehearse):
            extra = (('--history',),) if key == 'rename_project' else ()
            for more in ((), *extra):
                argv = window.fill((*template, *more), _values(tmp_path, folder))
                assert argv[0] in parsers and (ROOT / argv[0]).is_file(), (key, argv)
                try:
                    args = parsers[argv[0]].parse_args(argv[1:])
                except SystemExit as error:
                    raise AssertionError(f'{key}: {argv} does not parse (exit {error.code})') from None
                assert not any('{' in item for item in argv), (key, argv)
                if args.command == 'migrate':
                    assert args.rehearse == (str(folder) if folder is not None else None), (key, argv)
                    assert (args.rollback == STAMP) == key.startswith('rollback'), (key, argv)
                    assert args.end == key.startswith('end') and args.check == key.endswith('_check'), (key, argv)
                    assert args.accept_loss == (key in ('rollback_accept', 'end')), (key, argv)
                    # review T14b-m3: apply's own flags and verify's mode land where migrate reads them too
                    assert args.apply == (key == 'apply') and args.verify == (key == 'verify'), (key, argv)
                    assert args.moved_from == (str(tmp_path / 'Old') if key == 'apply' else None), (key, argv)
                    assert args.stamp == (STAMP if key in ('plan', 'apply', 'end_check', 'end') else None), (key, argv)
                elif args.command == 'install':
                    assert args.apply and args.machine == (MACHINE if key == 'install' else None), (key, argv)
                    assert getattr(args, 'harness', None) == ('antigravity' if key == 'install_ag' else None) or (
                        key == 'install' and getattr(args, 'harness', None) in (None, 'claude')), (key, argv)


# --- quiet rules (M1 vs F1; m19) ---

def _blocking(lines: list[str]) -> set[int]:
    return {int(found[1]) for line in lines if (found := PID.search(line))}


def test_window_and_migrate_quiet_rules_agree(tmp_path):
    """The same process list: the window's F1 and migrate's M1 block the same processes, scoped and unscoped, minus
    the window's own checkout rule."""
    built, checkout = _home(tmp_path)
    claude, home, local = built.claude.as_posix(), built.home.as_posix(), built.local.as_posix()
    rows = [
        (100, 0, 'python.exe', 'python window', None),  # own tree
        (101, 100, 'claude.exe', 'claude', None),  # own tree: exempt
        (200, 1, 'claude.exe', 'claude', None),
        (201, 1, 'Code.exe', 'C:/Programs/VS Code/Code.exe', None),
        (202, 1, 'Code - Insiders.exe', 'code-insiders', None),
        (203, 1, 'agy.exe', 'agy', None),
        (204, 1, 'Antigravity.exe', 'antigravity', None),
        (205, 1, 'node.exe', 'node C:/npm/node_modules/@anthropic-ai/claude-code/cli.js', None),
        (206, 1, 'python.exe', f'python {claude}/{OLD_STATE}/hooks/notice.py', None),
        (207, 1, 'bash.exe', 'bash', f'{home}/.gemini/{OLD_STATE}'),
        (208, 1, 'python.exe', f'python "{local}/{OLD_STATE}/pi/run.py"', None),
        (209, 1, 'python.exe', f'python {claude}/{OLD_STATE}-other/x.py', None),  # a longer name: neither
        (210, 1, 'notepad.exe', 'notepad', None),
        (211, 1, 'python.exe', 'python tool.py', str(checkout)),  # the window's checkout rule only
        (212, 1, 'claude.exe', f'claude --add-dir {built.root.as_posix()}/projects', None),  # names the scope
        (213, 1, 'electron', '/usr/share/visual studio code/electron --type=main', None),  # window rule, T14b
        (214, 1, 'node.exe', 'node C:/npm/node_modules/@anthropic-ai/sdk/x.js', None),  # window rule, T14b
        # main ff1e997 closed these window gaps (T14b): both sides block them
        (301, 1, 'Code Helper (Renderer).exe', 'code helper', None),
        (302, 1, 'Antigravity Helper.exe', 'antigravity helper', None),
        (303, 1, 'python.exe', f'python {claude}/{NEW_STATE}/x.py', None),  # the new state folder
        (304, 1, 'python.exe', f'python {claude}/{OLD_STATE},x', None),  # a comma after the folder
    ]
    own = {100, 101}
    roots = window.Roots.from_env(built.env, checkout)
    checkout_rule, window_gaps = {211}, set()
    for scope in (None, built.root):
        window_lines = window.quiet_blockers(roots, [window.Proc(*row) for row in rows], own, env=built.env,
                                             scope=scope)
        folders = [path for state in migrate_plan.state_folders(built.env) for path in (state.old, state.new)]
        migrate_lines = migrate_quiet.quiet_blockers([Proc(*row) for row in rows], own, folders,
                                                     migrate_quiet.open_runs_in(migrate_plan.pi_state(built.env)),
                                                     scope=scope)
        window_blocks, migrate_blocks = _blocking(window_lines), _blocking(migrate_lines)
        assert window_blocks - checkout_rule - window_gaps == migrate_blocks - window_gaps, (scope, window_lines,
                                                                                            migrate_lines)
        assert window_blocks <= migrate_blocks | checkout_rule, (scope, window_lines, migrate_lines)
        assert window_blocks >= checkout_rule | {206, 207, 208}, (scope, window_lines)
        assert not window_blocks & {100, 101, 209, 210}, (scope, window_lines)
        assert migrate_blocks >= {303, 304}, (scope, migrate_lines)
    assert window_blocks == {206, 207, 208, 211, 212, 303, 304}  # scoped: only processes naming the scope


# --- the window's own code reading real migrate runs (R2-I5, W4-I2, W4-I3) ---

class InProcess:
    """window.RUN for `sinter.py`: this tree's installer main in-process on the fake home; the window's argv as is."""

    def __init__(self, built, checkout) -> None:
        self.built, self.checkout, self.calls, self.results = built, checkout, [], []

    def __call__(self, args, cwd=None, env=None, timeout=None) -> subprocess.CompletedProcess[str]:
        assert Path(args[1]).name == NEW_INSTALLER, args
        self.calls.append(list(args[2:]))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = load_installer().main(list(args[2:]), env=self.built.env, now=NOW,
                                         **installer_kwargs(self.checkout))
        self.results.append(subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue()))
        return self.results[-1]


def _run(built, checkout, monkeypatch, rehearse: Path | None = None):
    """The parts of window.Run its listing and undo steps read: argv from BRANCH_COMMANDS, child through _child."""
    process = InProcess(built, checkout)
    monkeypatch.setattr(window, 'RUN', process)
    roots = window.Roots.from_env(built.env, checkout)
    values = {'stamp': STAMP, 'old': str(roots.checkout), 'new': str(roots.new_checkout), 'machine': MACHINE,
              'rehearse': str(rehearse) if rehearse is not None else None}

    def argv(key: str) -> list[str]:
        return window.fill(window.BRANCH_COMMANDS[key], values)
    return SimpleNamespace(roots=roots, stamp=STAMP, env=built.env, argv=argv, process=process,
                           child=lambda key, echo=True: window._child(checkout, argv(key), built.env, echo))


def test_window_stamp_folder_is_migrates():
    assert (window.MIGRATION_FOLDER, window.ROLLBACK_FILE) == (MIGRATION_DIR, ROLLBACK_FILE)
    assert window.NOTHING_TO_UNDO in NOTHING_TO_UNDO and (window.OLD_STATE, window.NEW_STATE) == (OLD_STATE, NEW_STATE)


def test_rollback_accept_nothing_done_exits_zero(tmp_path, monkeypatch):
    """No migration under the stamp: `rollback_accept` exits 0 saying nothing to undo; the window's undo step is done
    (R2-I5) and wrote nothing."""
    built, checkout = _home(tmp_path)
    run = _run(built, checkout, monkeypatch)
    before = _tree(tmp_path)
    ran = run.child('rollback_accept')
    assert ran.returncode == 0 and window.NOTHING_TO_UNDO in ran.stdout, ran
    window._undo_migrate(run)
    assert _tree(tmp_path) == before


def test_rollback_after_finished_exits_zero(tmp_path, monkeypatch):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    run = _run(built, checkout, monkeypatch)
    window._undo_migrate(run)
    assert RollbackRecord(_stamp_dir(built)).finished()
    before = _tree(tmp_path)
    window._undo_migrate(run)  # a rerun of the undo row: finished = done, nothing written
    assert _tree(tmp_path) == before


def test_rollback_check_on_open_rollback_writes_nothing(tmp_path, crash, monkeypatch):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    foreign = _foreign(built)
    _open_rollback(built, checkout, crash, point=('rollback:created', 'before'))
    run = _run(built, checkout, monkeypatch)
    before = _tree(tmp_path)
    assert str(foreign) in window._listing(run, 'rollback_check')
    assert _tree(tmp_path) == before and RollbackRecord(_stamp_dir(built)).open()


def test_apply_refused_while_rollback_open(tmp_path, crash, monkeypatch):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    _open_rollback(built, checkout, crash)
    run = _run(built, checkout, monkeypatch)
    before = _tree(tmp_path)
    ran = run.child('apply')
    assert run.argv('apply')[:4] == [NEW_INSTALLER, 'migrate', '--stamp', STAMP]
    assert ran.returncode == 1 and f'migrate --rollback {STAMP}' in ran.stdout, ran
    assert _tree(tmp_path) == before


def test_window_end_then_check_lists_nothing(tmp_path, monkeypatch):
    """F9: `end_check` lists the write since migrate, `end --accept-loss` takes it, `end_check` then lists nothing."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    foreign = _foreign(built)
    run = _run(built, checkout, monkeypatch)
    assert window._listing(run, 'end_check') == [str(foreign)]
    assert run.child('end').returncode == 0
    assert window._listing(run, 'end_check') == []
    assert window._listing(run, 'rollback_check') == []


@pytest.mark.parametrize('rehearsed', [False, True])
def test_window_parse_listed_reads_real_check_output(tmp_path, capsys, rehearsed):
    """rev 4.2 I-5: real `--rollback --check` and `--end --check` stdout after a foreign write (T10 functions,
    check_only): parse_listed returns exactly the listed paths; REHEARSAL_LINE first in the rehearse form."""
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    rehearse = folder if rehearsed else None
    assert _apply(built, checkout, rehearse=rehearse) == 0
    foreign = _foreign(built)
    for check in (lambda: _rollback(built, checkout, check=True, rehearse=rehearse),
                  lambda: end_side.migrate_end(built.env, checkout, STAMP, True, False, None, rehearse, now=NOW)):
        capsys.readouterr()
        before = _tree(tmp_path)
        assert check() == 0
        out = capsys.readouterr().out
        assert window.parse_listed(out) == [str(foreign)], out
        first = out.splitlines()[0]
        assert first == REHEARSAL_LINE.format(dir=folder.resolve()) if rehearsed else first == 'LISTED 1', out
        assert _tree(tmp_path) == before


def test_window_reads_listed_zero_on_nothing_to_undo(tmp_path, monkeypatch):
    """W4-I2: real `--rollback --check` with no record, and after a finished rollback: the window's listing is
    empty, no StepFailed."""
    built, checkout = _home(tmp_path)
    run = _run(built, checkout, monkeypatch)
    assert window._listing(run, 'rollback_check') == []
    assert _apply(built, checkout) == 0 and _rollback(built, checkout, accept=True) == 0
    assert window._listing(run, 'rollback_check') == []


def test_rollback_accept_exit_codes_match_window(tmp_path, seams, crash, monkeypatch):
    """W4-I3: a refusal before migrate's rollback record -> exit 1, no rollback.json -> the window's Refused; a
    failure after it -> exit 2 and the stop line, rollback.json present -> StepFailed, the undo stays open (the
    window maps exit 1 with rollback.json to StepFailed too: the exit code is pinned here, T14b-m2)."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    run = _run(built, checkout, monkeypatch)
    rollback_file = _stamp_dir(built) / ROLLBACK_FILE
    seams.procs.append(Proc(OUTSIDE_PID, 1, 'claude.exe', 'claude', None))
    assert run.child('rollback_accept').returncode == 1 and not rollback_file.exists()
    with pytest.raises(window.Refused):
        window._undo_migrate(run)
    assert run.process.results[-1].returncode == 1
    seams.procs.pop()
    failed = []

    def disk_error(step, when):
        if (step, when) == ('rollback:created', 'before') and not failed:
            failed.append(step)
            raise OSError('disk gone')
    crash.observe = disk_error
    with pytest.raises(window.StepFailed):
        window._undo_migrate(run)
    ran = run.process.results[-1]
    assert ran.returncode == 2, ran
    assert STOPPED.format(step='created', stamp=STAMP) in ran.stdout + ran.stderr, ran
    assert failed and rollback_file.exists() and RollbackRecord(_stamp_dir(built)).open()
    window._undo_migrate(run)  # the undo row again: migrate finishes its rollback
    assert RollbackRecord(_stamp_dir(built)).finished()

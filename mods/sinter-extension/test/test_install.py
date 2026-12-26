"""install.py: packs the one Sinter extension (board and look) as a .vsix and hands it to VS Code's own command line.

    python -m pytest sinter-extension/test/test_install.py
"""
import datetime
import importlib.util
import json
import os
import re
import shlex
import subprocess

import pytest
import shutil
import sys
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOARD = HERE.parent
sys.path.insert(0, str(BOARD))

import install  # noqa: E402

REAL_INSTALL_FONTS = install.install_fonts if hasattr(install, 'install_fonts') else None

THEMES = json.loads((BOARD.parent / 'build' / 'palette.json').read_text(encoding='utf-8'))['themes']
THEME_FILES = sorted('themes/sinter' + ('' if key == 'sinter' else '-' + key) + '-color-theme.json' for key in THEMES)
VSIX = '{http://schemas.microsoft.com/developer/vsx-schema/2011}'
# One core file list: scripts/sinter_workspace.py FILES (tests/test_sinter_workspace.py ties it to the folder).
ZED_SPEC = importlib.util.spec_from_file_location('sinter_workspace_for_pack', BOARD.parents[1] / 'scripts/sinter_workspace.py')
zed_copy = importlib.util.module_from_spec(ZED_SPEC)
ZED_SPEC.loader.exec_module(zed_copy)
CORE_FILES = ['workspace/' + name for name in zed_copy.FILES if name not in zed_copy.STARTERS]
WORKSPACE_FILES = ['workspace.js', 'refreshPacing.js', 'roleBriefs.js', 'workspaceRuntime.js', 'workspaceRoles.js',
                   'resources/workspace/roles.js',
                   'workspaceReasons.js', *CORE_FILES,
                   'themeColors.js', 'projectArtHost.js', 'appearance.js', 'themeFiles.js', 'themeStudio.js', 'themeSurfaces.js',
                   'resources/workspace/lightside.svg', 'resources/workspace/darkside.svg',
                   'resources/workspace/projectArt.js', 'resources/studio/index.html', 'resources/studio/client.js',
                   'resources/studio/studio.css',
                   'projectPicker.js', 'resources/project/index.html', 'resources/project/client.js', 'resources/project/starter.css',
                   'connections.js',
                   'machine.js', 'resources/machine/index.html',
                   'resources/machine/client.js', 'resources/machine/machine.css',
                   'resources/connections/index.html', 'resources/connections/client.js', 'resources/connections/connections.css',
                   'gallery.js', 'resources/gallery/index.html', 'resources/gallery/client.js', 'resources/gallery/gallery.css',
                   'resources/workspace/index.html', 'resources/workspace/client.js', 'resources/workspace/workspace.css']


def test_the_core_list_has_the_shipped_core_files():
    # Guards the derived list against an emptied or duplicated FILES: these core files must ship in both routes.
    assert len(CORE_FILES) == len(set(CORE_FILES))
    assert {'workspace/start.py', 'workspace/tools.py', 'workspace/starter_menu.py', 'workspace/machine.py',
            'workspace/board_viewer/live.py', 'workspace/apu-families.json'} <= set(CORE_FILES)


def test_extension_and_zed_copy_ship_the_same_starters():
    """Both routes take starters from scripts/sinter_starter_files.py; the extension adds a workspace/ prefix."""
    assert install.starter_inputs() == {
        'workspace/' + name: zed_copy.source_for(name) for name in zed_copy.FILES if name in zed_copy.STARTERS}


@pytest.fixture(autouse=True)
def fonts_installed(monkeypatch):
    """main never installs fonts into this computer from a test: the calls are recorded instead."""
    calls = []
    monkeypatch.setattr(install, 'install_fonts', lambda **kwargs: calls.append(kwargs) or ['JetBrains Mono Regular'],
                        raising=False)
    return calls


def names(vsix):
    with zipfile.ZipFile(vsix) as archive:
        return sorted(archive.namelist())


def test_packs_the_extension_and_nothing_else():
    assert install.packed_files(BOARD) == sorted([
        'CHANGELOG.md', 'README.md', 'archiveSetting.js', 'asks.js', 'atomic.js', 'board.js', 'boardBeat.js', 'extension.js', 'focusback.js', 'look.js', 'main.js', 'offers.js', 'olderWindow.js', 'openrequests.js', 'ownfolder.js', 'package.json', 'packed.json',
        'pythonProgram.js', 'reopen.js', 'resources/necks-dark.svg', 'viewPlaces.js',
        'resources/necks-light.svg', 'resources/necks-mono.svg', 'resources/necks.png', 'pressAsk.js', 'route.js', 'seatAsk.js', 'seatBackup.js', 'seatMove.js', 'seatPress.js', 'seen.js', 'sinterLevel.js', 'sinterUpdate.js', 'terminalEnv.js',
        'updateRun.js', *THEME_FILES, 'waiting.js', *WORKSPACE_FILES])  # fonts: the system's


def test_leaves_out_tests_caches_packages_dot_files_and_itself(tmp_path):
    folder = tmp_path / 'board'
    shutil.copytree(BOARD, folder, ignore=shutil.ignore_patterns('__pycache__'))
    (folder / '__pycache__').mkdir()
    (folder / '__pycache__' / 'install.cpython-313.pyc').write_bytes(b'')
    (folder / 'sinter.vsix').write_bytes(b'')
    (folder / '.DS_Store').write_bytes(b'')
    assert install.packed_files(folder) == install.packed_files(BOARD)


def test_the_vsix_holds_the_extension_under_extension(tmp_path):
    vsix = tmp_path / 'board.vsix'
    install.build_vsix(BOARD, vsix)
    assert names(vsix) == sorted([
        '[Content_Types].xml', 'extension.vsixmanifest', 'extension/CHANGELOG.md', 'extension/README.md', 'extension/board.js', 'extension/boardBeat.js', 'extension/extension.js',
        'extension/focusback.js', 'extension/look.js', 'extension/main.js', 'extension/offers.js', 'extension/olderWindow.js', 'extension/openrequests.js', 'extension/ownfolder.js', 'extension/package.json', 'extension/packed.json', 'extension/waiting.js',
        'extension/archiveSetting.js', 'extension/asks.js', 'extension/atomic.js', 'extension/pythonProgram.js', 'extension/reopen.js', 'extension/pressAsk.js', 'extension/route.js', 'extension/seatAsk.js', 'extension/seatBackup.js', 'extension/seatMove.js', 'extension/seatPress.js', 'extension/seen.js',
        'extension/sinterLevel.js', 'extension/sinterUpdate.js', 'extension/terminalEnv.js', 'extension/updateRun.js',
        'extension/viewPlaces.js',
        'extension/resources/necks-dark.svg',
        'extension/resources/necks-light.svg', 'extension/resources/necks-mono.svg', 'extension/resources/necks.png',
        *('extension/' + name for name in [*THEME_FILES, *WORKSPACE_FILES, *install.starter_inputs(), *install.palette_inputs()])])
    with zipfile.ZipFile(vsix) as archive:
        assert archive.read('extension/package.json') == (BOARD / 'package.json').read_bytes()
        for name in WORKSPACE_FILES:
            assert archive.read('extension/' + name) == (BOARD / name).read_bytes()
        colours = install.palette_inputs()
        assert set(colours) == {'resources/studio/palette.json', 'resources/studio/theme-template.json'}
        for name, path in colours.items():
            assert archive.read('extension/' + name) == (BOARD.parent / 'build' / path.name).read_bytes()
        files = install.starter_inputs()
        assert len(files) == 14
        assert {Path(f).stem for f in files if '/stacks/stacks/' in f} == {
            p.stem for p in (BOARD.parents[1] / 'skills/stacks/skill/stacks').glob('*.md')}
        for name, path in files.items():
            assert archive.read('extension/' + name) == path.read_bytes()
        content = ElementTree.fromstring(archive.read('[Content_Types].xml'))
        assert {Path(name).suffix for name in [*install.packed_files(BOARD), *files]} <= {
            entry.attrib['Extension'] for entry in content}


def test_the_manifest_names_the_extension_from_package_json(tmp_path):
    vsix = tmp_path / 'board.vsix'
    install.build_vsix(BOARD, vsix)
    with zipfile.ZipFile(vsix) as archive:
        root = ElementTree.fromstring(archive.read('extension.vsixmanifest'))
    identity = root.find(f'{VSIX}Metadata/{VSIX}Identity')
    package = json.loads((BOARD / 'package.json').read_text(encoding='utf-8'))
    assert (identity.get('Publisher'), identity.get('Id'), identity.get('Version')) == ('sinter', 'sinter', package['version'])
    engine = root.find(f"{VSIX}Metadata/{VSIX}Properties/{VSIX}Property[@Id='Microsoft.VisualStudio.Code.Engine']")
    assert engine.get('Value') == '^1.94.0'


def test_installed_extension_explains_where_to_start(tmp_path):
    vsix = tmp_path / 'sinter.vsix'
    install.build_vsix(BOARD, vsix)
    with zipfile.ZipFile(vsix) as archive:
        guide = archive.read('extension/README.md').decode()
        package = json.loads(archive.read('extension/package.json'))
        manifest = ElementTree.fromstring(archive.read('extension.vsixmanifest'))
        assets = manifest.findall(f'{VSIX}Assets/{VSIX}Asset')
        assert any(a.get('Type') == 'Microsoft.VisualStudio.Services.Content.Details'
                   and a.get('Path') == 'extension/README.md' for a in assets)
        for container in package['contributes']['viewsContainers']['activitybar']:
            assert archive.read('extension/' + container['icon']).startswith(b'<svg')
    for label in ('Sinter: Open Workspace', 'Activity Bar', 'Theme Studio', 'Terminal board', 'Ctrl+K'):
        assert label in guide
    for theme_row in package['contributes']['themes']:
        assert theme_row['label'] in guide


def test_every_module_the_extension_requires_is_packed():
    packed = install.packed_files(BOARD)
    for name in [n for n in packed if n.endswith('.js')]:
        for required in re.findall(r"require\('\./([^']+)'\)", (BOARD / name).read_text(encoding='utf-8')):
            assert required in packed, f'{name} requires ./{required}, which is not packed'


def test_finds_code_on_the_path_first():
    found = install.find_code('win32', which=lambda name: 'C:/bin/code.cmd', exists=lambda path: True, env={})
    assert found == 'C:/bin/code.cmd'


def test_finds_code_where_each_system_installs_it():
    def where(platform, env):
        return install.find_code(platform, which=lambda name: None, exists=lambda path: True, env=env)

    assert where('win32', {'LOCALAPPDATA': 'C:/Users/me/AppData/Local'}).replace('\\', '/') == \
        'C:/Users/me/AppData/Local/Programs/Microsoft VS Code/bin/code.cmd'
    assert where('darwin', {}) == '/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code'
    assert where('linux', {}) == '/usr/share/code/bin/code'


def test_no_code_anywhere_is_none():
    assert install.find_code('linux', which=lambda name: None, exists=lambda path: False, env={}) is None


class Runs:
    """Stands in for VS Code's command line: answers `--list-extensions` with `listed` (stdout only when asked for as
    text), each verb with its code in `codes` (a `('--uninstall-extension', id)` key wins); records every argv; packs
    only on `--install-extension`."""
    def __init__(self, listed=(), codes=None):
        self.argv, self.listed, self.packed, self.timeouts = [], list(listed), None, []
        self.codes = {'--list-extensions': 0, '--uninstall-extension': 0, '--install-extension': 0, **(codes or {})}

    def __call__(self, argv, **kwargs):
        self.argv.append(argv)
        self.timeouts.append(kwargs.get('timeout'))
        verb = argv[1]
        if verb == '--install-extension':
            self.packed = names(argv[2])
        code = self.codes.get((verb, argv[2]) if len(argv) > 2 else verb, self.codes[verb])
        if isinstance(code, BaseException):
            raise code
        asked = kwargs.get('capture_output') and kwargs.get('text')
        stdout = '\n'.join(self.listed) + '\n' if verb == '--list-extensions' and asked else None
        return type('Done', (), {'returncode': code, 'stdout': stdout})()

    def kinds(self):
        return [f'{argv[1]} {argv[2]}' if argv[1] == '--uninstall-extension' else argv[1] for argv in self.argv]

    def installs(self):
        return [argv for argv in self.argv if argv[1] == '--install-extension']


class Packs(Runs):
    def __call__(self, argv, **kwargs):
        done = super().__call__(argv, **kwargs)
        if argv[1] == '--install-extension':
            self.all = getattr(self, 'all', []) + [self.packed]
        return done


CODE = lambda name: '/usr/bin/code'  # noqa: E731


def test_installs_one_package_and_the_fonts(capsys, fonts_installed):
    run = Packs()
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 0
    assert run.argv[0] == ['/usr/bin/code', '--list-extensions'] and len(run.installs()) == 1
    argv = run.installs()[0]
    assert argv[0] == '/usr/bin/code' and argv[1] == '--install-extension' and argv[3] == '--force' and len(argv) == 4
    assert argv[2].endswith('.vsix') and not Path(argv[2]).exists()  # the package was temporary
    assert 'extension/main.js' in run.packed and 'extension/themes/sinter-color-theme.json' in run.packed
    assert len(fonts_installed) == 1
    assert 'Reload' in capsys.readouterr().out


def test_every_part_installs_the_one_package(capsys, fonts_installed):
    # This machine takes the fonts too; a remote host, from a VS Code terminal connected to it, the package alone.
    look = Packs()
    assert install.main(['--part', 'look'], run=look, which=lambda name: '/usr/bin/code', platform='linux', env={}) == 0
    assert len(look.all) == 1 and 'extension/main.js' in look.all[0]
    assert len(fonts_installed) == 1 and 'Sinter' in capsys.readouterr().out
    board = Packs()
    assert install.main(['--part', 'board'], run=board, which=lambda name: '/usr/bin/code', platform='linux', env={}) == 0
    assert len(board.all) == 1 and 'extension/main.js' in board.all[0]
    assert len(fonts_installed) == 1  # no fonts on a remote host: nothing there draws text
    assert 'Sinter' not in capsys.readouterr().out


def test_a_failed_install_fails():
    run = Runs(codes={'--install-extension': 1})
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 1
    assert len(run.installs()) == 1


# -- spec D6: sinter.sinter replaces cide.claude-board and cide.cide-look; the installer removes them once, first

LISTED_LOOK = install.RETIRED[1].upper()  # code may list an id in other casing: matched case-folded

def test_install_removes_the_retired_ids_first(capsys):
    run = Runs(listed=['cide.claude-board', LISTED_LOOK, 'ms-python.python'])
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 0
    assert run.kinds() == ['--list-extensions', '--uninstall-extension cide.claude-board',
                           f'--uninstall-extension {LISTED_LOOK}', '--install-extension']
    out = capsys.readouterr().out
    assert 'Removed the old cide.claude-board' in out and f'Removed the old {LISTED_LOOK}' in out


def test_the_id_before_the_rename_is_removed_after_the_two_old_packages_then_sinter_installs(capsys):
    run = Runs(listed=[install.OLD_EXTENSION, 'cide.claude-board', 'ms-python.python'])
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 0
    assert run.kinds() == ['--list-extensions', '--uninstall-extension cide.claude-board',
                           f'--uninstall-extension {install.OLD_EXTENSION}', '--install-extension']
    assert f'Removed the old {install.OLD_EXTENSION}' in capsys.readouterr().out


def test_an_old_id_equal_to_the_current_one_is_not_retired():
    assert install.retired_ids('same.id', 'same.id', ('a.one',)) == ('a.one',)
    assert install.retired_ids('new.id', 'old.id', ('a.one',)) == ('a.one', 'old.id')
    assert install.OLD_EXTENSION != install.SINTER_EXTENSION and install.OLD_EXTENSION in install.RETIRED


def test_nothing_retired_goes_straight_to_the_install():
    run = Runs(listed=['ms-python.python'])
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 0
    assert run.kinds() == ['--list-extensions', '--install-extension']


def test_a_failed_board_removal_stops_before_installing(capsys):
    # cide.claude-board holds the same view ids as sinter.sinter: never both installed.
    run = Runs(listed=['cide.claude-board'], codes={('--uninstall-extension', 'cide.claude-board'): 1})
    assert install.main(['--code', 'code-server'], run=run, which=CODE, platform='linux', env={}) == 1
    assert run.installs() == []
    assert 'code-server --uninstall-extension cide.claude-board' in capsys.readouterr().err


def test_a_failed_look_removal_still_installs_sinter(capsys):
    run = Runs(listed=['cide.cide-look'], codes={('--uninstall-extension', 'cide.cide-look'): 1})
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 1
    assert len(run.installs()) == 1
    captured = capsys.readouterr()
    assert 'code --uninstall-extension cide.cide-look' in captured.err and 'Reload' in captured.out


def test_removals_follow_retired_order_not_the_listed_order():
    run = Runs(listed=[LISTED_LOOK, 'cide.claude-board'])
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 0
    assert run.kinds() == ['--list-extensions', '--uninstall-extension cide.claude-board',
                           f'--uninstall-extension {LISTED_LOOK}', '--install-extension']


def test_near_miss_ids_are_never_removed():
    near_look = 'acme.' + install.RETIRED[1].partition('.')[2]  # the retired look id under another publisher
    run = Runs(listed=['cide.claude-board-dev', near_look, 'acme.claude-board', 'sinter.sinter'])
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 0
    assert run.kinds() == ['--list-extensions', '--install-extension']


def test_retired_done_neither_lists_nor_removes():
    # sinter.py install --apply has removed them already, its own failures said once.
    run = Runs(listed=['cide.claude-board', 'cide.cide-look'])
    assert install.main(['--retired-done'], run=run, which=CODE, platform='linux', env={}) == 0
    assert run.kinds() == ['--install-extension']


def test_a_hand_run_command_quotes_a_path_with_spaces(capsys):
    code = 'C:/Apps/Microsoft VS Code/bin/code.cmd'
    shown = f'& "{code}"' if os.name == 'nt' else shlex.quote(code)  # PowerShell runs a quoted path only after `&`
    run = Runs(listed=['cide.cide-look'], codes={('--uninstall-extension', 'cide.cide-look'): 1})
    assert install.main(['--code', code], run=run, which=CODE, platform='linux', env={}) == 1
    assert f'remove it by hand: {shown} --uninstall-extension cide.cide-look' in capsys.readouterr().err


def test_a_failed_list_stops_before_installing(capsys):
    run = Runs(codes={'--list-extensions': 1})
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 1
    err = capsys.readouterr().err
    assert run.installs() == [] and 'VS Code could not list its extensions (exit 1).' in err
    assert 'must be gone first' not in err  # never installed, maybe: the stop line claims nothing about it


def test_the_hand_run_list_and_removals_have_a_timeout():
    run = Runs(listed=['cide.claude-board'])
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 0
    assert run.timeouts[:2] == [install.CODE_TIMEOUT_SECONDS] * 2


def test_a_list_that_times_out_is_a_failed_list(capsys):
    run = Runs(codes={'--list-extensions': subprocess.TimeoutExpired(['code'], 1)})
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 1
    err = capsys.readouterr().err
    assert run.installs() == [] and 'VS Code could not list its extensions (exit -1).' in err


def test_a_removal_that_times_out_is_a_failed_removal(capsys):
    run = Runs(listed=['cide.claude-board'],
               codes={('--uninstall-extension', 'cide.claude-board'): subprocess.TimeoutExpired(['code'], 1)})
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 1
    err = capsys.readouterr().err
    assert run.installs() == []
    assert 'could not remove the old cide.claude-board (exit -1); remove it by hand: code --uninstall-extension' in err


def test_removals_done_then_a_failed_install_says_to_run_it_again(capsys):
    run = Runs(listed=['cide.claude-board'], codes={'--install-extension': 1})
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 1
    assert ('VS Code could not install the package (exit 1); the old extensions are removed; run the install again.'
            in capsys.readouterr().err)


def test_a_failed_install_with_nothing_removed_says_only_that(capsys):
    run = Runs(codes={'--install-extension': 1})
    assert install.main([], run=run, which=CODE, platform='linux', env={}) == 1
    err = capsys.readouterr().err
    assert 'VS Code could not install the package (exit 1).' in err and 'removed' not in err


@pytest.mark.parametrize('command, found, windows, expected', [
    ('code', None, True, 'code'),  # the bare name ran: PATH finds it
    ('code-server', None, False, 'code-server'),
    ('/usr/bin/code', '/usr/bin/code', False, 'code'),  # the one on PATH, found by its full path
    ('/opt/bin/code-server', '/opt/bin/code-server', False, 'code-server'),
    ('/opt/vscode/bin/code', '/usr/bin/code', False, '/opt/vscode/bin/code'),  # another than PATH's: its path
    ('/opt/VS Code/bin/code', None, False, "'/opt/VS Code/bin/code'"),
    ('C:/Apps/Microsoft VS Code/bin/code.cmd', None, True, '& "C:/Apps/Microsoft VS Code/bin/code.cmd"'),
    ('C:/Apps/VSCode/bin/code.cmd', 'D:/Other/code.cmd', True, '& "C:/Apps/VSCode/bin/code.cmd"'),
])
def test_a_hand_run_command_line_pastes_into_this_systems_shell(command, found, windows, expected):
    assert install.shown(command, which=lambda name: found, windows=windows) == expected


def test_the_one_on_path_prints_as_code_on_windows_too():
    path = 'C:/Users/u/AppData/Local/Programs/Microsoft VS Code/bin/code.cmd'
    assert install.shown(path, which=lambda name: path if name == 'code' else None, windows=True) == 'code'


def test_without_code_it_says_so_and_installs_nothing(capsys):
    run = Runs()
    code = install.main([], run=run, which=lambda name: None, platform='linux', env={}, exists=lambda path: False)
    assert code == 1 and run.argv == []
    assert '--code' in capsys.readouterr().err


def test_vsix_only_writes_the_package_and_runs_nothing(tmp_path):
    run = Runs()
    for argv in (['--vsix'], ['--part', 'look', '--vsix']):
        out = tmp_path / f'{len(argv)}.vsix'
        assert install.main([*argv, str(out)], run=run, which=lambda name: None, platform='linux', env={}) == 0
        assert run.argv == [], argv
        assert {'extension/main.js', 'extension/themes/sinter-color-theme.json'} <= set(names(out)), argv


def test_code_named_on_the_command_line_wins():
    run = Runs()
    install.main(['--code', '/opt/vscode/bin/code'], run=run, which=lambda name: '/usr/bin/code', platform='linux', env={})
    assert run.argv[0][0] == '/opt/vscode/bin/code'


# -- the look: Sinter and JetBrains Mono ---------------------------------------------------------

def board_tokens():
    css = (BOARD.parent / 'coordinator' / 'dashboard' / 'style.css').read_text(encoding='utf-8')
    return dict(re.findall(r'--([a-z-]+):\s*(#[0-9a-f]{6})\s*;', css.split('[data-theme')[0]))  # Sinter's, not a plain theme's


def theme():
    return json.loads((BOARD / 'themes' / 'sinter-color-theme.json').read_text(encoding='utf-8'))


def test_the_package_is_sinter_sinter_with_the_board_and_the_themes():
    # Runs where Claude Code runs (workspace); a remote host without Sinter: runs here as UI, the themes only, the board
    # view hidden by main.js's sinter.boardElsewhere (spec D6).
    package = json.loads((BOARD / 'package.json').read_text(encoding='utf-8'))
    assert (package['publisher'], package['name']) == ('sinter', 'sinter')
    assert package['main'] == './main.js' and package['extensionKind'] == ['workspace', 'ui']
    # j528: onWebviewPanel brings back the board's editor tab after a window reload.
    assert package['activationEvents'] == ['onView:claudeBoard.view', 'onView:sinter.sessions', 'onWebviewPanel:sinter.board',
                                           'onStartupFinished']
    assert 'browser' not in package
    contributes = package['contributes']
    assert sorted(entry['path'] for entry in contributes['themes']) == ['./' + name for name in THEME_FILES]
    for entry, (key, spec) in zip(contributes['themes'], THEMES.items(), strict=True):
        assert entry['label'] == ('Sinter' if key == 'sinter' else 'Sinter ' + spec['label'])
        assert entry['uiTheme'] == ('vs' if spec['kind'] == 'light' else 'vs-dark')
    assert all((BOARD / each['path']).is_file() for each in contributes['themes'])
    assert theme()['name'] == 'Sinter' and theme()['type'] == 'dark'
    assert contributes['views']['claudeBoard'][0] == {
        'type': 'webview', 'id': 'claudeBoard.view', 'name': 'Board', 'when': '!sinter.boardElsewhere'}
    enabled = 'isWindows && isWorkspaceTrusted && !remoteName && workspaceFolderCount == 1 && !virtualWorkspace'
    assert contributes['viewsContainers']['activitybar'] == [
        {'id': 'sinter', 'title': 'Sinter', 'icon': 'resources/necks-mono.svg'}]
    assert contributes['viewsContainers']['secondarySidebar'][0]['id'] == 'claudeBoard'
    assert contributes['views']['sinter'] == [
        {'id': 'sinter.sessions', 'name': 'Sinter · Chats and roles', 'when': enabled}]
    assert contributes['menus']['commandPalette'] == [
        *({'command': 'sinter.workspace.' + command, 'when': enabled}
          for command in ('open', 'continue', 'claude', 'new', 'resume', 'find', 'board', 'gallery',
                          'connections', 'machine', 'studio', 'refresh')),
        {'command': 'sinter.workspace.project', 'when': 'isWindows && isWorkspaceTrusted && !remoteName && workspaceFolderCount <= 1 && !virtualWorkspace'},
        *({'command': 'sinter.workspace.' + command, 'when': 'false'} for command in ('end', 'rename')),
        {'command': 'claudeBoard.openInBrowser', 'when': '!sinter.boardElsewhere'},
        {'command': 'claudeBoard.openRoadmap', 'when': '!sinter.boardElsewhere'},
        {'command': 'claudeBoard.openGuide'},
        {'command': 'claudeBoard.openInEditor', 'when': '!sinter.boardElsewhere'},
        *({'command': f'sinter.{command}', 'when': '!sinter.boardElsewhere'} for command in ('seat.move', 'seat.backup', 'board.move')),
        {'command': 'sinter.sessions.move', 'when': enabled},
        {'command': 'sinter.views.reset'}]
    # j528: the board as an editor tab, VS Code's move picker for the board and the chats list, and a reset.
    assert {'command': 'claudeBoard.openInEditor', 'when': 'view == claudeBoard.view', 'group': 'navigation'} in (
        contributes['menus']['view/title'])
    assert {'command': 'sinter.seat.move', 'when': 'view == claudeBoard.view'} in contributes['menus']['view/title']
    for command, title in (('claudeBoard.openInEditor', 'Open Board in Editor Tab'),
                           ('sinter.seat.move', "Move the Coordinator's Seat\u2026"), ('sinter.seat.backup', 'Pick the Backup Coordinator\u2026'),
                           ('sinter.board.move', 'Move Board\u2026'),
                           ('sinter.sessions.move', 'Move Chats and Roles\u2026'),
                           ('sinter.views.reset', 'Reset Sinter View Places')):
        entry = next(each for each in contributes['commands'] if each['command'] == command)
        assert (entry['title'], entry['category']) == (title, 'Sinter')
    assert {'command': 'claudeBoard.openGuide', 'when': 'view == claudeBoard.view', 'group': 'navigation'} in (
        contributes['menus']['view/title'])
    assert {'command': 'claudeBoard.openGuide', 'title': 'Open the Sinter guide in the browser',
            'category': 'Session board', 'icon': '$(book)'} in contributes['commands']
    assert list(contributes['configuration']['properties']) == ['claudeBoard.dashboardFolder', 'claudeBoard.notify']
    assert package['categories'] == ['Themes', 'Other']


def test_sinter_dark_takes_the_boards_palette():
    # The Claude chat panel reads these (sideBar.background, foreground, descriptionForeground, button, links,
    # errors): the sessions look like the board.
    tokens, colors = board_tokens(), theme()['colors']
    assert {key: colors[key] for key in ('sideBar.background', 'editorWidget.background', 'editor.foreground',
                                         'foreground', 'descriptionForeground', 'focusBorder', 'textLink.foreground',
                                         'errorForeground', 'widget.border', 'editorWarning.foreground')} == {
        'sideBar.background': tokens['scrim'], 'editorWidget.background': tokens['raised'],
        'editor.foreground': tokens['text-dim'], 'foreground': tokens['text-dim'],
        'descriptionForeground': tokens['text-muted'], 'focusBorder': tokens['accent'],
        'textLink.foreground': tokens['accent'], 'errorForeground': tokens['red'], 'widget.border': tokens['outline'],
        'editorWarning.foreground': tokens['amber']}
    # j105: the board's ground is the side bar's; the editor and the panel sit one step from it, so the panes part.
    ground = json.loads((BOARD.parent / 'build' / 'palette.json').read_text(encoding='utf-8'))['roles']['ground']['sinter']
    assert colors['editor.background'] == colors['panel.background'] == ground != colors['sideBar.background']
    assert all(re.fullmatch(r'#[0-9a-f]{6}([0-9a-f]{2})?', value) for value in colors.values())


def test_the_fonts_ship_with_their_open_font_licence():
    assert sorted(path.name for path in (BOARD / 'fonts').iterdir()) == [
        'Inter-OFL.txt', 'Inter-Regular.ttf', 'Inter-SemiBold.ttf', 'JetBrainsMono-Bold.ttf', 'JetBrainsMono-Regular.ttf',
        'OFL.txt']
    for licence in ('OFL.txt', 'Inter-OFL.txt'):
        assert 'SIL Open Font License, Version 1.1' in (BOARD / 'fonts' / licence).read_text(encoding='utf-8')


def test_windows_fonts_go_to_the_users_font_folder_and_are_registered(tmp_path):
    registered = []
    added = REAL_INSTALL_FONTS(platform='win32', env={'LOCALAPPDATA': str(tmp_path)}, home=tmp_path,
                               register=lambda name, path: registered.append((name, path)))
    folder = tmp_path / 'Microsoft' / 'Windows' / 'Fonts'
    assert added == ['JetBrains Mono Regular', 'JetBrains Mono Bold']
    assert (folder / 'JetBrainsMono-Regular.ttf').read_bytes() == (BOARD / 'fonts' / 'JetBrainsMono-Regular.ttf').read_bytes()
    assert registered == [('JetBrains Mono Regular (TrueType)', str(folder / 'JetBrainsMono-Regular.ttf')),
                          ('JetBrains Mono Bold (TrueType)', str(folder / 'JetBrainsMono-Bold.ttf'))]
    registered.clear()
    assert REAL_INSTALL_FONTS(platform='win32', env={'LOCALAPPDATA': str(tmp_path)}, home=tmp_path,
                              register=lambda name, path: registered.append((name, path))) == []  # already there
    assert len(registered) == 2  # registered again: harmless, and mends a copy that was never registered


def test_mac_and_linux_fonts_go_to_the_users_font_folder(tmp_path):
    runs = []
    assert REAL_INSTALL_FONTS(platform='darwin', env={}, home=tmp_path, run=runs.append) == [
        'JetBrains Mono Regular', 'JetBrains Mono Bold']
    assert (tmp_path / 'Library' / 'Fonts' / 'JetBrainsMono-Bold.ttf').is_file() and runs == []
    REAL_INSTALL_FONTS(platform='linux', env={}, home=tmp_path, run=runs.append)
    assert (tmp_path / '.local' / 'share' / 'fonts' / 'JetBrainsMono-Regular.ttf').is_file()
    assert runs == [['fc-cache', '-f', str(tmp_path / '.local' / 'share' / 'fonts')]]


def test_the_look_line_says_once_and_where_to_pick_sinter():
    assert 'Sinter' in install.LOOK
    assert 'once' in install.LOOK
    assert 'restart VS Code' in install.LOOK
    assert 'Preferences: Color Theme' in install.LOOK


def test_installing_also_installs_the_fonts_and_says_how_to_use_the_look(capsys, fonts_installed):
    assert install.main([], run=Runs(), which=lambda name: '/usr/bin/code', platform='linux', env={}) == 0
    assert fonts_installed == [{'platform': 'linux', 'env': {}}]
    out = capsys.readouterr().out
    assert 'Sinter' in out and 'once' in out and 'restart VS Code' in out  # the look sets itself (j397)


def test_a_vsix_only_run_installs_no_fonts(tmp_path, fonts_installed):
    install.main(['--vsix', str(tmp_path / 'b.vsix')], run=Runs(), which=lambda name: None, platform='linux', env={})
    assert fonts_installed == []


def test_the_changelog_has_an_unreleased_section_and_the_current_version():
    # j517: builders add lines under Unreleased; a release renames it to the package.json version
    log = (BOARD / 'CHANGELOG.md').read_text(encoding='utf-8')
    version = json.loads((BOARD / 'package.json').read_text(encoding='utf-8'))['version']
    headings = [line for line in log.splitlines() if line.startswith('## ')]
    assert headings[0] == '## Unreleased'
    assert any(line.startswith(f'## {version} (') for line in headings), version


def test_a_changed_extension_has_a_new_version():
    """An install compares versions alone: files changed under an old version would reach no machine."""
    version = json.loads((BOARD / 'package.json').read_text(encoding='utf-8'))['version']
    packed = json.loads((BOARD / 'packed.json').read_text(encoding='utf-8'))
    if packed != {'version': version, 'sha256': install.package_digest(BOARD)}:
        try:
            strays = install.untracked(BOARD)
        except install.ReleaseRefused:  # no git here: the steps still help
            strays = []
        pytest.fail(f"The extension's files changed since version {packed.get('version')} (stack and new-project files "
                    'that ship in it included). Add a line under Unreleased in mods/sinter-extension/CHANGELOG.md, then: '
                    'python mods/sinter-extension/install.py --release'
                    + (f'. Not tracked by git: {", ".join(strays)}' if strays else ''))


LOG = '# Changelog\n\n## Unreleased\n\n### Fixed\n\n- One fix.\n\n## 1.2.3 (2026-01-01)\n\n- Old.\n'
EMPTY_LOG = LOG.replace('- One fix.\n\n', '')
DAY = datetime.date(2026, 2, 3)


@pytest.fixture
def small(tmp_path, monkeypatch):
    """A small extension with one starter, one palette and one font file, in a git repository of its own; install.py's
    own folder points at it."""
    for name in [name for name in os.environ if name.startswith('GIT_')]:  # a hook's: they name the real repository
        monkeypatch.delenv(name)
    folder = tmp_path / 'extension'
    (folder / 'test').mkdir(parents=True)
    (folder / 'fonts').mkdir()
    for name, content in {'package.json': '{\n  "name": "sinter",\n  "publisher": "sinter",\n  "version": "1.2.3"\n}\n', 'CHANGELOG.md': LOG,
                          'main.js': 'one\ntwo\n', 'main.ts': 'one', 'test/main.test.js': 'one', 'fonts/one.ttf': 'one\n'}.items():
        (folder / name).write_bytes(content.encode())
    for name in ('starter.md', 'palette.json'):
        (tmp_path / name).write_bytes(b'one\n')
    monkeypatch.setattr(install, 'HERE', folder)
    monkeypatch.setattr(install, 'starter_inputs', lambda: {'workspace/starter.md': tmp_path / 'starter.md'})
    monkeypatch.setattr(install, 'palette_inputs', lambda: {'resources/palette.json': tmp_path / 'palette.json'})
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    subprocess.run(['git', '-C', str(tmp_path), 'add', '.'], check=True, capture_output=True)
    return folder


def contents(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob('*') if path.is_file()}


def test_the_digest_follows_what_is_packed(small, monkeypatch):
    before = install.package_digest(small)
    for name in ('main.ts', 'test/main.test.js', 'packed.json'):
        (small / name).write_bytes(b'other')
    (small / 'main.js').write_bytes(b'one\r\ntwo\r\n')
    assert install.package_digest(small) == before
    for path in (small / 'main.js', small / 'fonts/one.ttf', small.parent / 'starter.md', small.parent / 'palette.json'):
        kept = path.read_bytes()
        path.write_bytes(b'other\n')
        assert install.package_digest(small) != before, path.name
        path.write_bytes(kept)
    for name, changed in (('CONTENT_TYPES', 'other'), ('manifest', lambda package: 'other')):
        with monkeypatch.context() as patched:
            patched.setattr(install, name, changed)
            assert install.package_digest(small) != before, name
    (small / 'main.js').write_bytes(b'\0\n')
    binary = install.package_digest(small)
    (small / 'main.js').write_bytes(b'\0\r\n')
    assert install.package_digest(small) != binary  # a binary file's bytes count as they are


@pytest.mark.parametrize('end', ['\n', '\r\n'])
def test_a_release_raises_the_version_dates_the_lines_and_records_the_files(small, end):
    for name in ('package.json', 'CHANGELOG.md'):
        (small / name).write_bytes((small / name).read_bytes().replace(b'\n', end.encode()))
    names_before = set(contents(small))
    assert install.release(small, today=DAY) == '1.2.4'
    after = contents(small)
    assert after['package.json'].decode() == '{\n  "name": "sinter",\n  "publisher": "sinter",\n  "version": "1.2.4"\n}\n'.replace('\n', end)
    assert after['CHANGELOG.md'].decode() == LOG.replace(
        '## Unreleased\n', '## Unreleased\n\n## 1.2.4 (2026-02-03)\n').replace('\n', end)
    assert json.loads(after['packed.json']) == {'version': '1.2.4', 'sha256': install.package_digest(small)}
    assert set(after) == names_before | {'packed.json'}  # no temp file left


def test_release_on_the_command_line_takes_minor_and_installs_nothing(small, capsys):
    run = Runs()
    assert install.main(['--release', 'minor'], run=run) == 0
    assert 'Released 1.3.0.' in capsys.readouterr().out
    assert run.argv == []


@pytest.mark.parametrize('log, changed, said', [(LOG, False, 'nothing changed since version 1.2.4'),
                                                (EMPTY_LOG, True, 'no line under Unreleased'),
                                                ('# Changelog\n', True, 'no line under Unreleased')])
def test_a_refused_release_says_why_and_writes_nothing(small, capsys, log, changed, said):
    install.release(small, today=DAY)
    if changed:
        (small / 'CHANGELOG.md').write_bytes(log.encode())
    before = contents(small)
    assert install.main(['--release'], run=Runs()) == 1
    error = capsys.readouterr().err
    assert said in error and error.count('\n') == 1
    assert contents(small) == before


def refused(small, capsys):
    """--release's one line on a refusal that left every file as it was."""
    before = contents(small)
    assert install.main(['--release'], run=Runs()) == 1
    error = capsys.readouterr().err
    assert error.count('\n') == 1 and contents(small) == before
    return error


def test_a_file_git_does_not_track_is_never_sealed(small, capsys):
    for number in range(6):
        (small / f'stray{number}.log').write_bytes(b'x')
    (small.parent / '.gitignore').write_bytes(b'*.log\n')
    error = refused(small, capsys)
    assert 'stray0.log, stray1.log, stray2.log, stray3.log, stray4.log and 1 more' in error and '`git add`' in error
    for path in small.glob('*.log'):
        path.unlink()
    subprocess.run(['git', '-C', str(small.parent), 'rm', '-q', '--cached', 'starter.md'], check=True)
    assert '../starter.md' in refused(small, capsys)  # a bundled file counts too


def test_no_release_when_git_is_missing_or_fails(small, capsys, monkeypatch):
    with monkeypatch.context() as patched:
        patched.setattr(install.shutil, 'which', lambda name: None)
        assert 'git was not found' in refused(small, capsys)
    monkeypatch.setenv('GIT_DIR', str(small / 'nowhere'))
    assert 'git could not list' in refused(small, capsys)


def test_a_release_that_cannot_write_leaves_every_file(small, capsys, monkeypatch):
    def full(*args):
        raise OSError('disk full')

    monkeypatch.setattr(install.shutil, 'copymode', full)
    assert 'disk full. Every file is as it was.' in refused(small, capsys)


def test_a_failed_second_swap_puts_the_first_file_back(small, capsys, monkeypatch):
    real, swaps = os.replace, []

    def replace(source, target):
        swaps.append(Path(target).name)
        if len(swaps) == 2:
            raise PermissionError('held open')
        real(source, target)

    monkeypatch.setattr(install.os, 'replace', replace)
    os.chmod(small / 'package.json', 0o444)  # its temp file takes the mode: read-only, and still removed
    try:
        assert 'held open. Every file is as it was.' in refused(small, capsys)
    finally:
        os.chmod(small / 'package.json', 0o644)
    assert swaps == ['CHANGELOG.md', 'package.json']


def test_asking_what_git_tracks_starts_nothing_the_config_names(small, tmp_path):
    mark, command = tmp_path / 'started', ['git', '-C', str(tmp_path)]
    subprocess.run([*command, 'config', 'core.fsmonitor', f"sh -c 'echo x >> {mark.as_posix()}'"], check=True)
    subprocess.run(['git', '-C', str(tmp_path), 'ls-files'], check=True, capture_output=True)
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
    assert install.untracked(small) == [] and not mark.exists()

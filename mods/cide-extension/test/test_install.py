"""install.py: packs the side bar and the look as .vsix files and hands them to VS Code's own command line.

    python -m pytest cide-extension/test/test_install.py
"""
import json
import re

import pytest
import shutil
import sys
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOARD = HERE.parent
LOOK = BOARD.parent / 'cide-look'  # j101: the theme and fonts, installed where VS Code runs
sys.path.insert(0, str(BOARD))

import install  # noqa: E402

REAL_INSTALL_FONTS = install.install_fonts if hasattr(install, 'install_fonts') else None

VSIX = '{http://schemas.microsoft.com/developer/vsx-schema/2011}'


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
    assert install.packed_files(BOARD) == ['board.js', 'extension.js', 'package.json', 'resources/board.svg']
    assert install.packed_files(LOOK) == ['extension.js', 'package.json', 'themes/cide-color-theme.json',
                                          'themes/cide-dark-color-theme.json',
                                          'themes/cide-light-color-theme.json']  # fonts: the system's


def test_leaves_out_tests_caches_packages_dot_files_and_itself(tmp_path):
    folder = tmp_path / 'board'
    shutil.copytree(BOARD, folder, ignore=shutil.ignore_patterns('__pycache__'))
    (folder / '__pycache__').mkdir()
    (folder / '__pycache__' / 'install.cpython-313.pyc').write_bytes(b'')
    (folder / 'claude-board.vsix').write_bytes(b'')
    (folder / '.DS_Store').write_bytes(b'')
    assert install.packed_files(folder) == install.packed_files(BOARD)


def test_the_vsix_holds_the_extension_under_extension(tmp_path):
    vsix = tmp_path / 'board.vsix'
    install.build_vsix(BOARD, vsix)
    assert names(vsix) == sorted([
        '[Content_Types].xml', 'extension.vsixmanifest', 'extension/board.js', 'extension/extension.js',
        'extension/package.json', 'extension/resources/board.svg'])
    with zipfile.ZipFile(vsix) as archive:
        assert archive.read('extension/package.json') == (BOARD / 'package.json').read_bytes()


def test_the_manifest_names_the_extension_from_package_json(tmp_path):
    vsix = tmp_path / 'board.vsix'
    install.build_vsix(BOARD, vsix)
    with zipfile.ZipFile(vsix) as archive:
        root = ElementTree.fromstring(archive.read('extension.vsixmanifest'))
    identity = root.find(f'{VSIX}Metadata/{VSIX}Identity')
    package = json.loads((BOARD / 'package.json').read_text(encoding='utf-8'))
    assert (identity.get('Publisher'), identity.get('Id'), identity.get('Version')) == ('cide', 'claude-board', package['version'])
    engine = root.find(f"{VSIX}Metadata/{VSIX}Properties/{VSIX}Property[@Id='Microsoft.VisualStudio.Code.Engine']")
    assert engine.get('Value') == '^1.94.0'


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
    def __init__(self, returncode=0):
        self.argv = []
        self.returncode = returncode
        self.packed = None

    def __call__(self, argv, **kwargs):
        self.argv.append(argv)
        self.packed = names(argv[2])
        return type('Done', (), {'returncode': self.returncode})()


class Packs(Runs):
    def __call__(self, argv, **kwargs):
        done = super().__call__(argv, **kwargs)
        self.all = getattr(self, 'all', []) + [self.packed]
        return done


def test_installs_through_code_the_look_then_the_board(capsys):
    run = Packs()
    assert install.main([], run=run, which=lambda name: '/usr/bin/code', platform='linux', env={}) == 0
    assert len(run.argv) == 2
    for argv in run.argv:
        assert argv[0] == '/usr/bin/code' and argv[1] == '--install-extension' and argv[3] == '--force'
        assert argv[2].endswith('.vsix') and not Path(argv[2]).exists()  # the package was temporary
    look, board = run.all
    assert 'extension/themes/cide-color-theme.json' in look and 'extension/extension.js' in board
    assert 'Reload' in capsys.readouterr().out


def test_a_part_alone(capsys, fonts_installed):
    # The machine VS Code runs on takes the look; a remote host, from a VS Code terminal connected to it, the board.
    look = Packs()
    assert install.main(['--part', 'look'], run=look, which=lambda name: '/usr/bin/code', platform='linux', env={}) == 0
    assert len(look.all) == 1 and 'extension/themes/cide-color-theme.json' in look.all[0]
    assert len(fonts_installed) == 1 and 'CIDE' in capsys.readouterr().out
    board = Packs()
    assert install.main(['--part', 'board'], run=board, which=lambda name: '/usr/bin/code', platform='linux', env={}) == 0
    assert len(board.all) == 1 and 'extension/extension.js' in board.all[0]
    assert len(fonts_installed) == 1  # no fonts on a remote host: nothing there draws text
    assert 'CIDE' not in capsys.readouterr().out


def test_a_failed_install_fails():
    assert install.main([], run=Runs(returncode=1), which=lambda name: '/usr/bin/code', platform='linux', env={}) == 1


def test_without_code_it_says_so_and_installs_nothing(capsys):
    run = Runs()
    code = install.main([], run=run, which=lambda name: None, platform='linux', env={}, exists=lambda path: False)
    assert code == 1 and run.argv == []
    assert '--code' in capsys.readouterr().err


def test_vsix_only_writes_the_package_and_runs_nothing(tmp_path):
    run = Runs()
    out = tmp_path / 'claude-board.vsix'
    assert install.main(['--vsix', str(out)], run=run, which=lambda name: None, platform='linux', env={}) == 0
    assert run.argv == [] and 'extension/extension.js' in names(out)  # the board's, unless --part look
    look = tmp_path / 'cide-look.vsix'
    assert install.main(['--part', 'look', '--vsix', str(look)], run=run, which=lambda name: None, platform='linux',
                        env={}) == 0
    assert run.argv == [] and 'extension/themes/cide-color-theme.json' in names(look)


def test_code_named_on_the_command_line_wins():
    run = Runs()
    install.main(['--code', '/opt/vscode/bin/code'], run=run, which=lambda name: '/usr/bin/code', platform='linux', env={})
    assert run.argv[0][0] == '/opt/vscode/bin/code'


# -- the look: CIDE and JetBrains Mono ---------------------------------------------------------

def board_tokens():
    css = (BOARD.parent / 'coordinator' / 'dashboard' / 'style.css').read_text(encoding='utf-8')
    return dict(re.findall(r'--([a-z-]+):\s*(#[0-9a-f]{6})\s*;', css.split('[data-theme')[0]))  # CIDE's, not a plain theme's


def theme():
    return json.loads((LOOK / 'themes' / 'cide-color-theme.json').read_text(encoding='utf-8'))


def test_the_look_extension_contributes_cide_dark_and_runs_where_vs_code_does():
    # j101: a UI extension, so a remote window draws it from the local machine, and its one-time apply (j397) writes
    # that machine's user settings; the board, a workspace extension, runs on the remote host beside Claude Code and
    # contributes no theme.
    package = json.loads((LOOK / 'package.json').read_text(encoding='utf-8'))
    assert package['contributes']['themes'] == [
        {'label': 'CIDE', 'uiTheme': 'vs-dark', 'path': './themes/cide-color-theme.json'},
        {'label': 'CIDE Light', 'uiTheme': 'vs', 'path': './themes/cide-light-color-theme.json'},
        {'label': 'CIDE Dark', 'uiTheme': 'vs-dark', 'path': './themes/cide-dark-color-theme.json'}]
    assert package['extensionKind'] == ['ui'] and package['main'] == './extension.js' and 'browser' not in package
    assert theme()['name'] == 'CIDE' and theme()['type'] == 'dark'
    board = json.loads((BOARD / 'package.json').read_text(encoding='utf-8'))
    assert 'themes' not in board['contributes'] and board['extensionKind'] == ['workspace']


def test_cide_dark_takes_the_boards_palette():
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
    ground = json.loads((BOARD.parent / 'build' / 'palette.json').read_text(encoding='utf-8'))['roles']['ground']['cide']
    assert colors['editor.background'] == colors['panel.background'] == ground != colors['sideBar.background']
    assert all(re.fullmatch(r'#[0-9a-f]{6}([0-9a-f]{2})?', value) for value in colors.values())


def test_the_fonts_ship_with_their_open_font_licence():
    assert sorted(path.name for path in (BOARD / 'fonts').iterdir()) == [
        'JetBrainsMono-Bold.ttf', 'JetBrainsMono-Regular.ttf', 'OFL.txt']
    assert 'SIL Open Font License, Version 1.1' in (BOARD / 'fonts' / 'OFL.txt').read_text(encoding='utf-8')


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


def test_the_look_line_says_once_and_where_to_pick_cide():
    assert 'CIDE' in install.LOOK
    assert 'once' in install.LOOK
    assert 'restart VS Code' in install.LOOK
    assert 'Preferences: Color Theme' in install.LOOK


def test_installing_also_installs_the_fonts_and_says_how_to_use_the_look(capsys, fonts_installed):
    assert install.main([], run=Runs(), which=lambda name: '/usr/bin/code', platform='linux', env={}) == 0
    assert fonts_installed == [{'platform': 'linux', 'env': {}}]
    out = capsys.readouterr().out
    assert 'CIDE' in out and 'once' in out and 'restart VS Code' in out  # the look sets itself (j397)


def test_a_vsix_only_run_installs_no_fonts(tmp_path, fonts_installed):
    install.main(['--vsix', str(tmp_path / 'b.vsix')], run=Runs(), which=lambda name: None, platform='linux', env={})
    assert fonts_installed == []

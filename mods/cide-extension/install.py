"""Install CIDE's two VS Code parts: pack each as a .vsix, then hand it to VS Code's own command line
(`code --install-extension`), which registers it as any extension.

- The look (../cide-look): CIDE, a UI extension, and JetBrains Mono (SIL Open Font License 1.1,
  ../cide-look/fonts/OFL.txt) for this user. Goes where VS Code runs: the machine whose window you look at.
- The board (this folder): the session board side bar, a workspace extension. Goes where Claude Code runs: this
  machine, or a remote host from a VS Code terminal connected to it (its `code` installs there).

    python install.py                       both: VS Code and Claude Code on this machine
    python install.py --part look           the look alone: VS Code here, Claude Code on a remote host
    python install.py --part board          the board alone: run on the remote host, in a VS Code terminal
    python install.py [--part look] --vsix PATH   pack only, to PATH (the board's unless --part look)
    python install.py --code PATH           use this VS Code command line; default `code` on PATH, else where VS
                                            Code installs it on this system

Python 3 alone, any system. Reload the VS Code window after installing.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

HERE = Path(__file__).resolve().parent
LOOK_DIR = HERE.parent / 'cide-look'
LEFT_OUT_FOLDERS = {'test', '__pycache__', 'node_modules', 'fonts'}  # fonts install to the system, not the vsix
LEFT_OUT_FILES = {'install.py', 'tsconfig.json'}
LEFT_OUT_SUFFIXES = {'.vsix', '.ts'}  # the TypeScript sources: the generated .js beside each ships

CONTENT_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension=".json" ContentType="application/json"/>
<Default Extension=".js" ContentType="application/javascript"/>
<Default Extension=".svg" ContentType="image/svg+xml"/>
<Default Extension=".vsixmanifest" ContentType="text/xml"/>
</Types>
"""

# Where VS Code puts its command line when it is not on PATH, per system.
CODE_PLACES = {
    'win32': ['{LOCALAPPDATA}/Programs/Microsoft VS Code/bin/code.cmd', '{ProgramFiles}/Microsoft VS Code/bin/code.cmd'],
    'darwin': ['/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code'],
    'linux': ['/usr/share/code/bin/code', '/snap/bin/code'],
}


def packed_files(folder):
    """The extension's files, relative, `/`-separated, sorted: all but tests, caches, packages, dot-files, this
    script and the TypeScript sources."""
    files = []
    for path in sorted(Path(folder).rglob('*')):
        relative = path.relative_to(folder)
        if not path.is_file() or any(part.startswith('.') or part in LEFT_OUT_FOLDERS for part in relative.parts):
            continue
        if relative.name in LEFT_OUT_FILES or relative.suffix in LEFT_OUT_SUFFIXES:
            continue
        files.append(relative.as_posix())
    return files


def manifest(package):
    """extension.vsixmanifest for a package.json; VS Code reads the identity from package.json itself."""
    engine = package.get('engines', {}).get('vscode', '*')
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id={quoteattr(package['name'])} Version={quoteattr(package['version'])} Publisher={quoteattr(package['publisher'])} />
    <DisplayName>{escape(package.get('displayName', package['name']))}</DisplayName>
    <Description xml:space="preserve">{escape(package.get('description', ''))}</Description>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value={quoteattr(engine)} />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def build_vsix(folder, out):
    folder = Path(folder)
    package = json.loads((folder / 'package.json').read_text(encoding='utf-8'))
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', CONTENT_TYPES)
        archive.writestr('extension.vsixmanifest', manifest(package))
        for name in packed_files(folder):
            archive.write(folder / name, f'extension/{name}')


def outside_start(found, env):
    """`found`, or None when it is in the starting folder and PATH does not list that: Python 3.10, 3.11 on Windows
    search that folder first."""
    if not found or Path(found).resolve().parent != Path.cwd().resolve():
        return found
    listed = [Path(entry) for entry in env.get('PATH', '').split(os.pathsep) if entry]
    return found if any(entry.is_absolute() and entry.resolve() == Path.cwd().resolve() for entry in listed) else None


def find_code(platform, which=shutil.which, exists=os.path.isfile, env=os.environ):
    found = outside_start(which('code'), env)
    if found:
        return found
    key = 'win32' if platform.startswith('win') else 'darwin' if platform == 'darwin' else 'linux'
    for place in CODE_PLACES[key]:
        try:
            path = place.format(**env)
        except KeyError:
            continue
        if exists(path):
            return path.replace('/', '\\') if key == 'win32' else path  # cmd.exe reads `/` as a switch
    return None


FONTS = (('JetBrainsMono-Regular.ttf', 'JetBrains Mono Regular'), ('JetBrainsMono-Bold.ttf', 'JetBrains Mono Bold'))
LOOK = ('The look: CIDE, and JetBrains Mono in the Claude chat, set themselves once when VS Code next starts or '
        'reloads, where you have not picked a theme or chat font yourself; otherwise pick CIDE in Preferences: '
        'Color Theme. A font just installed shows after you restart VS Code.')


def _register_windows(name, path):
    """A per-user font is listed in HKCU by its full path, or Windows never loads it."""
    import winreg  # Windows only
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows NT\CurrentVersion\Fonts', 0,
                            winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, path)


def install_fonts(platform=sys.platform, env=os.environ, home=None, register=_register_windows, run=subprocess.run):
    """JetBrains Mono into this user's font folder, no admin rights; a copy already there is left. Windows: each
    registered every time (mends a copy never registered); Linux: fc-cache. Returns the fonts newly copied."""
    home = Path(home) if home is not None else Path.home()
    key = 'win32' if platform.startswith('win') else 'darwin' if platform == 'darwin' else 'linux'
    folder = {'win32': lambda: Path(env['LOCALAPPDATA']) / 'Microsoft' / 'Windows' / 'Fonts',
              'darwin': lambda: home / 'Library' / 'Fonts', 'linux': lambda: home / '.local' / 'share' / 'fonts'}[key]()
    folder.mkdir(parents=True, exist_ok=True)
    added = []
    for file, name in FONTS:
        source, target = LOOK_DIR / 'fonts' / file, folder / file
        if not target.is_file() or target.read_bytes() != source.read_bytes():
            shutil.copyfile(source, target)
            added.append(name)
        if key == 'win32':
            register(f'{name} (TrueType)', str(target))
    if added and key == 'linux':
        try:
            run(['fc-cache', '-f', str(folder)])
        except OSError:
            pass  # no fontconfig: the font still loads at the next login
    return added


# Each part: its folder, its package's file name, and what it is called in a message. The look first: a window
# reloaded after the board alone would still show the old theme.
PARTS = {'look': (LOOK_DIR, 'cide-look.vsix', 'the look'), 'board': (HERE, 'claude-board.vsix', 'the side bar')}


def main(argv, run=subprocess.run, which=shutil.which, platform=sys.platform, env=os.environ, exists=os.path.isfile):
    parser = argparse.ArgumentParser(description="Install CIDE's VS Code parts: the look and the session board.")
    parser.add_argument('--part', choices=['both', 'look', 'board'], default='both',
                        help='look: where VS Code runs; board: where Claude Code runs; both (default): one machine')
    parser.add_argument('--vsix', help="write the package here and stop (the board's unless --part look)")
    parser.add_argument('--code', help="VS Code's command line")
    args = parser.parse_args(argv)
    if args.vsix:
        build_vsix(PARTS['look' if args.part == 'look' else 'board'][0], args.vsix)
        print(f'Wrote {args.vsix}. Install it with: code --install-extension {args.vsix}')
        return 0
    code = args.code or find_code(platform, which=which, exists=exists, env=env)
    if code is None:
        print("VS Code's command line (`code`) was not found. Name it with --code PATH.", file=sys.stderr)
        return 1
    parts = ['look', 'board'] if args.part == 'both' else [args.part]
    for part in parts:
        folder, name, said = PARTS[part]
        with tempfile.TemporaryDirectory() as temp:
            vsix = str(Path(temp) / name)
            build_vsix(folder, vsix)
            done = run([code, '--install-extension', vsix, '--force'])
        if done.returncode != 0:
            print(f'VS Code could not install {said} (exit {done.returncode}).', file=sys.stderr)
            return 1
    added = []
    if 'look' in parts:
        try:
            added = install_fonts(platform=platform, env=env)
        except OSError as error:
            print(f'The look is installed, but JetBrains Mono could not be: {error}', file=sys.stderr)
            return 1
    print('Installed. Reload the VS Code window (Developer: Reload Window)'
          + ('; the board is in the secondary side bar.' if 'board' in parts else '.'))
    if added:
        print(f"Fonts installed for this user: {', '.join(added)}.")
    if 'look' in parts:
        print(LOOK)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

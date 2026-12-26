"""Install Sinter's one VS Code package, sinter.sinter (this folder: the session board side bar and the Sinter themes): pack
it as a .vsix, then hand it to VS Code's own command line (`code --install-extension`), which registers it as any
extension. It runs where Claude Code runs; a remote host without it still gets the themes from this machine's copy.
On this machine JetBrains Mono (SIL Open Font License 1.1, fonts/OFL.txt) installs for this user too. A remote host:
run `--part board` there, in a VS Code terminal connected to it (its `code` installs there): the package, no fonts.
First it removes the packages sinter.sinter replaces (RETIRED, spec D6: the two it took over and its own id from
before the rename), when VS Code lists them; `sinter.py install --apply` has done that itself and passes --retired-done.

    python install.py                       the package and the fonts: this machine
    python install.py --part board          the package alone: run on a remote host, in a VS Code terminal
    python install.py --part look           the same as the default
    python install.py --vsix PATH           pack only, to PATH
    python install.py --release [minor]     no install: raise the version (patch by default), date the changelog's
                                            Unreleased lines and record what is packed (packed.json)
    python install.py --code PATH           use this VS Code command line; default `code` on PATH, else where VS
                                            Code installs it on this system
    python install.py --retired-done        skip removing the old packages (sinter.py install --apply did)

Python 3 alone, any system. Reload the VS Code window after installing.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from xml.sax.saxutils import escape, quoteattr

HERE = Path(__file__).resolve().parent
PACKED = 'packed.json'  # the released version and package_digest; sinterlib/extensions.py compares a machine's copy
PACKAGE = 'sinter.vsix'  # the package's file name while it is handed to `code`
SINTER_EXTENSION = 'sinter.sinter'
OLD_EXTENSION = 'cide.cide'  # the id before the rename (rename map reader); sinterlib/old_names.py holds the same


def retired_ids(current, old, base):
    """`base` plus the id the product had before the rename; an old id equal to the current one is never retired."""
    return base + ((old,) if old != current else ())


RETIRED = retired_ids(SINTER_EXTENSION, OLD_EXTENSION, ('cide.claude-board', 'cide.cide-look'))  # sinter.sinter replaces these: removed before it installs
CLASHING = 'cide.claude-board'  # same view container and view ids as sinter.sinter: never both installed
# sinterlib/extensions.py holds the same ids (a test keeps them equal)
GIT_TIMEOUT_SECONDS = 20
CODE_TIMEOUT_SECONDS = 600  # each hand-run list or removal: sinterlib/extensions.py INSTALL_TIMEOUT_SECONDS (a test keeps
# them equal); a hung `code` must not hold the install
LEFT_OUT_FOLDERS = {'test', '__pycache__', 'node_modules', 'fonts'}  # fonts install to the system, not the vsix
LEFT_OUT_FILES = {'install.py', 'tsconfig.json'}
LEFT_OUT_SUFFIXES = {'.vsix', '.ts'}  # the TypeScript sources: the generated .js beside each ships

CONTENT_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension=".json" ContentType="application/json"/>
<Default Extension=".js" ContentType="application/javascript"/>
<Default Extension=".py" ContentType="text/x-python"/>
<Default Extension=".md" ContentType="text/markdown"/>
<Default Extension=".css" ContentType="text/css"/>
<Default Extension=".html" ContentType="text/html"/>
<Default Extension=".png" ContentType="image/png"/>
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
    for path in Path(folder).rglob('*'):
        relative = path.relative_to(folder)
        if not path.is_file() or any(part.startswith('.') or part in LEFT_OUT_FOLDERS for part in relative.parts):
            continue
        if relative.name in LEFT_OUT_FILES or relative.suffix in LEFT_OUT_SUFFIXES:
            continue
        files.append(relative.as_posix())
    # Sort final archive names. Path compares components, so a workspace/
    # directory would otherwise sort ahead of the sibling workspace.js.
    return sorted(files)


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
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def starter_inputs():
    """Include the canonical project planner and shipped stack data in this self-contained release."""
    sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
    try:
        from sinter_starter_files import STARTERS, checked
    finally:
        sys.path.pop(0)
    return {'workspace/' + name: checked(source) for name, source in STARTERS.items()}


def palette_inputs():
    """Ship the same colour data as the editor and page builders without vendoring a second copy."""
    inputs = {}
    for name in ('palette.json', 'theme-template.json'):
        source = HERE.parent / 'build' / name
        if (not source.is_file() or source.resolve(strict=True) != source or source.stat().st_nlink != 1
                or not 0 < source.stat().st_size <= 1024 * 1024):
            raise ValueError('Expected a regular palette input.')
        inputs['resources/studio/' + name] = source
    return inputs


def packed_inputs(folder):
    """{name in the package: source path} of everything packed: the one list build_vsix and package_digest share."""
    files = {name: Path(folder) / name for name in packed_files(folder)}
    bundled = {**starter_inputs(), **palette_inputs()}
    if files.keys() & bundled.keys():
        raise ValueError('Unexpected copy of a bundled starter or theme file.')
    return {**files, **bundled}


def generated_entries(package):
    """{entry in the package: text} of the two entries made here, not copied from a file."""
    return {'[Content_Types].xml': CONTENT_TYPES, 'extension.vsixmanifest': manifest(package)}


def released_inputs(folder):
    """{name: source path} of every file one version stands for: the packed ones less PACKED, and the fonts, which
    install beside the package."""
    fonts = {f'fonts/{path.name}': path for path in (Path(folder) / 'fonts').glob('*')
             if path.is_file() and not path.name.startswith('.')}
    return {name: path for name, path in {**packed_inputs(folder), **fonts}.items() if name != PACKED}


def package_digest(folder, replaced=None) -> str:
    """sha256 over released_inputs and generated_entries; a text file's CRLF counts as LF, so any checkout gives the
    same. `replaced`: {name: bytes} counted in place of the file on disk."""
    replaced = replaced or {}
    entries = {name: replaced[name] if name in replaced else path.read_bytes()
               for name, path in released_inputs(folder).items()}
    entries.update({name: text.encode('utf-8') for name, text in generated_entries(
        json.loads(entries['package.json'].decode('utf-8'))).items()})
    digest = hashlib.sha256()
    for name, content in sorted(entries.items()):
        if b'\0' not in content:
            content = content.replace(b'\r\n', b'\n')
        for part in (name.encode('utf-8'), content):
            digest.update(len(part).to_bytes(8, 'big') + part)
    return digest.hexdigest()


# This file stands alone, so not by sinterlib/git_start.py: reading the index starts what core.fsmonitor names.
GIT_OFF = ('-c', 'core.fsmonitor=false', '-c', f'core.hooksPath={os.path.abspath(__file__)}/none')


class ReleaseRefused(Exception):
    """One plain line; nothing was written."""


def untracked(folder) -> list:
    """The released files git does not track, relative to `folder`: no other checkout has them, so sealing one makes
    the digest wrong everywhere else. ReleaseRefused when git cannot tell."""
    folder = Path(folder).resolve()
    names = sorted(Path(os.path.relpath(path.resolve(), folder)).as_posix() for path in released_inputs(folder).values())
    git = outside_start(shutil.which('git'), os.environ)
    if git is None:
        raise ReleaseRefused('Not released: git was not found, and it says which files belong to Sinter.')
    try:
        listed = subprocess.run([git, *GIT_OFF, '--literal-pathspecs', '-C', str(folder), 'ls-files', '-z', '--',
                                 *names],
                                capture_output=True, stdin=subprocess.DEVNULL, timeout=GIT_TIMEOUT_SECONDS,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired):
        listed = None
    if listed is None or listed.returncode != 0:
        raise ReleaseRefused('Not released: git could not list the files it tracks here.')
    tracked = set(os.fsdecode(listed.stdout).split('\0'))
    return [name for name in names if name not in tracked]


def raised(version, part):
    """The next version; `part` is patch or minor."""
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ReleaseRefused(f'Not released: package.json has version {version!r}, not three numbers.')
    major, minor, patch = map(int, version.split('.'))
    return f'{major}.{minor + 1}.0' if part == 'minor' else f'{major}.{minor}.{patch + 1}'


def dated_changelog(text, version, today):
    """The changelog with a `## <version> (<today>)` heading put above the Unreleased lines."""
    heading = re.search(r'^## Unreleased[ \t]*(\r?\n)', text, re.MULTILINE)
    body = re.split(r'^## ', text[heading.end():], maxsplit=1, flags=re.MULTILINE)[0] if heading else ''
    if not any(line.strip() and not line.startswith('#') for line in body.splitlines()):
        raise ReleaseRefused('Not released: CHANGELOG.md has no line under Unreleased. Add one that says what changed.')
    end = heading.group(1)
    return f'{text[:heading.end()]}{end}## {version} ({today.isoformat()}){end}{text[heading.end():]}'


def replace_files(folder, contents):
    """Write every new file beside its target first, then swap them in. A failure puts back what was swapped and
    raises ReleaseRefused."""
    written, swapped = [], []
    try:
        for name, content in contents.items():
            target = folder / name
            with tempfile.NamedTemporaryFile(dir=folder, prefix=f'.{name}.', delete=False) as handle:  # a dot-file: never packed
                written.append((Path(handle.name), target))
                handle.write(content)
            if target.exists():
                shutil.copymode(target, handle.name)
            else:
                os.chmod(handle.name, 0o644)  # a temp file is the owner's alone
        for temporary, target in written:
            old = target.read_bytes() if target.exists() else None
            os.replace(temporary, target)
            swapped.append((target, old))
    except OSError as error:
        stuck = put_back(swapped)
        after = f'Put back by hand: {", ".join(stuck)}.' if stuck else 'Every file is as it was.'
        raise ReleaseRefused(f'Not released: {error}. {after}') from error
    finally:
        for temporary, _ in written:
            if temporary.exists():
                os.chmod(temporary, stat.S_IRUSR | stat.S_IWUSR)  # Windows never deletes a read-only file
                temporary.unlink()


def put_back(swapped) -> list:
    """Restore each (target, old bytes or None for a new file); the names that could not be."""
    stuck = []
    for target, old in swapped:
        try:
            if old is None:
                target.unlink()
                continue
            kept = stat.S_IMODE(target.stat().st_mode)
            os.chmod(target, kept | stat.S_IWUSR)
            target.write_bytes(old)
            os.chmod(target, kept)
        except OSError:
            stuck.append(target.name)
    return stuck


def release(folder, part='patch', today=None) -> str:
    """Raise package.json's version, date the Unreleased lines, record both in PACKED. Returns the new version."""
    folder = Path(folder)
    package = (folder / 'package.json').read_bytes().decode('utf-8')
    changelog = (folder / 'CHANGELOG.md').read_bytes().decode('utf-8')
    version = json.loads(package)['version']
    old_record = (folder / PACKED).read_bytes() if (folder / PACKED).is_file() else b''
    try:
        recorded = json.loads(old_record)
    except ValueError:
        recorded = None
    if recorded == {'version': version, 'sha256': package_digest(folder)}:
        raise ReleaseRefused(f'Not released: nothing changed since version {version}.')
    strays = untracked(folder)
    if strays:
        more = f' and {len(strays) - 5} more' if len(strays) > 5 else ''
        raise ReleaseRefused(f'Not released: git does not track {", ".join(strays[:5])}{more}. `git add` what belongs '
                             'in the extension; move the rest out of its folder.')
    new = raised(version, part)
    changed = {'CHANGELOG.md': dated_changelog(changelog, new, today or datetime.date.today()).encode('utf-8')}
    text = re.sub(r'("version"\s*:\s*")' + re.escape(version) + '"', lambda found: f'{found[1]}{new}"', package, count=1)
    if json.loads(text) != {**json.loads(package), 'version': new}:
        raise ReleaseRefused("Not released: the first \"version\" in package.json is not the package's own.")
    changed['package.json'] = text.encode('utf-8')
    record = json.dumps({'version': new, 'sha256': package_digest(folder, changed)}) + '\n'
    end = '\r\n' if b'\r\n' in old_record else '\n'
    changed[PACKED] = record.replace('\n', end).encode('utf-8')
    replace_files(folder, changed)
    return new


def build_vsix(folder, out):
    folder = Path(folder)
    package = json.loads((folder / 'package.json').read_text(encoding='utf-8'))
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, text in generated_entries(package).items():
            archive.writestr(name, text)
        for name, path in sorted(packed_inputs(folder).items()):
            archive.write(path, f'extension/{name}')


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
LOOK = ('The look: Sinter, and JetBrains Mono in the Claude chat, set themselves once when VS Code next starts or '
        'reloads, where you have not picked a theme or chat font yourself; otherwise pick Sinter in Preferences: '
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
        source, target = HERE / 'fonts' / file, folder / file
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


BARE_NAMES = ('code', 'code-server')  # VS Code's and code-server's command lines, as PATH finds them


def shown(command: str, which=shutil.which, windows=os.name == 'nt') -> str:
    """A command line as pasted into this system's shell: its bare name when that ran or PATH finds this same file;
    else on Windows `& "<path>"` (PowerShell runs a quoted path only after `&`), elsewhere shell-quoted."""
    name = (PureWindowsPath if windows else PurePosixPath)(command).name
    stem = name.rsplit('.', 1)[0] if windows and '.' in name else name
    if stem.casefold() in BARE_NAMES:
        found = command if name == command else which(stem)
        if found and os.path.normcase(os.path.abspath(found)) == os.path.normcase(os.path.abspath(command)):
            return stem
    return f'& "{command}"' if windows else shlex.quote(command)


def _ran(run, argv, **kwargs):
    """run's result, or one with exit -1 when it cannot start or outlasts CODE_TIMEOUT_SECONDS."""
    try:
        return run(argv, timeout=CODE_TIMEOUT_SECONDS, **kwargs)
    except (subprocess.TimeoutExpired, OSError):
        return subprocess.CompletedProcess(argv, -1, '', '')


LIST_FAILED = ('sinter.sinter was not installed: without that list, an old cide.claude-board (the same views) cannot be '
               'ruled out. Run the install again.')
CLASHING_STAYED = 'sinter.sinter was not installed: the old cide.claude-board, which holds the same views, must be gone first.'


def remove_retired(code: str, run, which=shutil.which) -> tuple[list, list, str]:
    """Uninstall each RETIRED id VS Code lists (as listed: its case), in RETIRED's order (CLASHING first). (done
    lines, problem lines, stop line): a stop line = the list failed or CLASHING stayed, so sinter.sinter must not install;
    a cide.cide-look left behind is only a problem."""
    listed = _ran(run, [code, '--list-extensions'], capture_output=True, text=True)
    if listed.returncode != 0:
        return [], [f'VS Code could not list its extensions (exit {listed.returncode}).'], LIST_FAILED
    names = (listed.stdout or '').split()
    done, problems, stop = [], [], ''
    for name in [name for old in RETIRED for name in names if name.casefold() == old]:
        removed = _ran(run, [code, '--uninstall-extension', name])
        if removed.returncode == 0:
            done.append(f'Removed the old {name} (replaced by sinter.sinter).')
        else:
            problems.append(f'VS Code could not remove the old {name} (exit {removed.returncode}); remove it by '
                            f'hand: {shown(code, which=which)} --uninstall-extension {name}')
            stop = stop or (CLASHING_STAYED if name.casefold() == CLASHING else '')
    return done, problems, stop


def main(argv, run=subprocess.run, which=shutil.which, platform=sys.platform, env=os.environ, exists=os.path.isfile):
    parser = argparse.ArgumentParser(description="Install Sinter's VS Code package: the session board and the themes.")
    parser.add_argument('--part', choices=['both', 'look', 'board'], default='both',
                        help='board: a remote host (no fonts); look or both (default): this machine, with JetBrains Mono')
    parser.add_argument('--vsix', help='write the package here and stop')
    parser.add_argument('--release', nargs='?', const='patch', choices=['patch', 'minor'],
                        help='raise the version, date the changelog, record what is packed, and stop (default: patch)')
    parser.add_argument('--code', help="VS Code's command line")
    parser.add_argument('--retired-done', action='store_true',
                        help='skip removing the old cide.claude-board, cide.cide-look: sinter.py install --apply did')
    args = parser.parse_args(argv)
    if args.release:
        try:
            print(f'Released {release(HERE, args.release)}. Commit package.json, CHANGELOG.md and {PACKED}.')
        except ReleaseRefused as refused:
            print(refused, file=sys.stderr)
            return 1
        return 0
    if args.vsix:
        build_vsix(HERE, args.vsix)
        print(f'Wrote {args.vsix}. Install it with: code --install-extension {args.vsix}')
        return 0
    code = args.code or find_code(platform, which=which, exists=exists, env=env)
    if code is None:
        print("VS Code's command line (`code`) was not found. Name it with --code PATH.", file=sys.stderr)
        return 1
    removed, problems, stop = ([], [], '') if args.retired_done else remove_retired(code, run, which=which)
    for line in removed:
        print(line)
    for line in problems:
        print(line, file=sys.stderr)
    if stop:
        print(stop, file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as temp:
        vsix = str(Path(temp) / PACKAGE)
        build_vsix(HERE, vsix)
        done = run([code, '--install-extension', vsix, '--force'])
    if done.returncode != 0:
        again = '; the old extensions are removed; run the install again' if removed else ''
        print(f'VS Code could not install the package (exit {done.returncode}){again}.', file=sys.stderr)
        return 1
    fonts = args.part != 'board'  # a remote host draws no text: no fonts there
    added = []
    if fonts:
        try:
            added = install_fonts(platform=platform, env=env)
        except OSError as error:
            print(f'The package is installed, but JetBrains Mono could not be: {error}', file=sys.stderr)
            return 1
    print('Installed. Reload the VS Code window (Developer: Reload Window); the board is in the secondary side bar.')
    if added:
        print(f"Fonts installed for this user: {', '.join(added)}.")
    if fonts:
        print(LOOK)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

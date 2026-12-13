"""Export a reviewed Studio palette or the built-in Zed theme family. No profile, editor, installer or network access.

python -I -B -S scripts/sinter_theme.py INPUT.json --out NEW_DIRECTORY [--apply]
python -I -B -S scripts/sinter_theme.py --zed-builtins --out NEW_DIRECTORY [--apply]
Use a trusted private local parent. A failed export leaves any partial files for inspection.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import ctypes
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import zipfile


BUILD = Path(__file__).resolve().parents[1] / 'mods' / 'build'
LIMIT = 4096
PAIRS = tuple((a, b, limit) for fg, bg, limit in (
    ('strong text muted', 'ground chrome raised hover select onfill', 4.5),
    ('accent amber green violet teal red', 'ground chrome raised', 4.5),
    ('onfill', 'accent accentbright amber red', 4.5),
    ('active complete queued urgent', 'ground chrome plot', 3),
    ('amber text strong muted', 'pendingwash attentionwash', 4.5),
    ('accent', 'onfill', 4.5), ('strong', 'plot', 4.5), ('disabled', 'chrome', 4.5),
) for a in fg.split() for b in bg.split())


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate JSON key.')
    return result


def _light(color: str) -> float:
    value = .05
    for pos, weight in zip((1, 3, 5), (.2126, .7152, .0722)):
        s = int(color[pos:pos+2], 16) / 255
        value += weight * (s / 12.92 if s <= .04045 else ((s + .055) / 1.055) ** 2.4)
    return value


def _record(raw: bytes) -> tuple[dict, str]:
    """One record, no import or ID reassignment. The host owns collection uniqueness."""
    if (type(raw) is not bytes or len(raw) > LIMIT or b'\\' in raw
            or not re.fullmatch(rb'[\x09\x0a\x0d\x20-\x7e]+', raw)):
        raise ValueError('Expected plain unescaped ASCII JSON of at most 4096 bytes.')
    try:
        theme = json.loads(raw, object_pairs_hook=_object)
    except (ValueError, RecursionError):
        raise ValueError('Invalid or duplicate JSON.') from None
    registry = json.loads((BUILD / 'palette.json').read_bytes())
    bases = registry['themes']
    if (not isinstance(theme, dict) or theme.keys() != {'version', 'id', 'base', 'name', 'colors'}
            or type(theme['version']) is not int or theme['version'] != 1
            or not isinstance(theme['id'], str) or not re.fullmatch('custom-[0-9a-f]{16}', theme['id'])
            or not isinstance(theme['base'], str) or theme['base'] not in bases
            or not isinstance(theme['name'], str)
            or not re.fullmatch('[A-Za-z0-9](?:[A-Za-z0-9 -]{0,38}[A-Za-z0-9-])?', theme['name'])):
        raise ValueError('Invalid Studio v1 theme.')
    reserved = {entry['label'].lower() for entry in bases.values()}
    if ' '.join(theme['name'].lower().split()) in reserved | {'sinter ' + s for s in reserved if s != 'sinter'}:
        raise ValueError('Choose a name distinct from the built-in themes.')
    _check_colors(theme['colors'], registry['roles'])
    return theme, bases[theme['base']]['kind']


def _check_colors(colors: dict, roles: dict) -> None:
    if (not isinstance(colors, dict) or colors.keys() != roles.keys()
            or any(not isinstance(v, str) or not re.fullmatch('#[A-Fa-f0-9]{6}', v) for v in colors.values())):
        raise ValueError('Expected every palette role exactly once with a six-digit RGB value.')
    light = {role: _light(value) for role, value in colors.items()}
    for fg, bg, limit in PAIRS:
        a, b = light[fg], light[bg]
        if max(a, b) / min(a, b) < limit:
            raise ValueError(f'Insufficient contrast between {fg} and {bg}. Minimum {limit}:1.')


def validate(raw: bytes) -> dict:
    return _record(raw)[0]


def _json(value) -> bytes:
    return (json.dumps(value, indent=2) + '\n').encode()


def _editor(theme: dict, kind: str) -> dict:
    # Substitute only validated hex in the fixed, shipped template, then set metadata.
    text = (BUILD / 'theme-template.json').read_text('utf-8')
    text = re.sub(r'\{([a-z]+)\}', lambda m: theme['colors'][m[1]], text)
    data = json.loads(text)
    if data.keys() != {'$schema', 'name', 'type', 'semanticHighlighting', 'colors', 'tokenColors'}:
        raise ValueError('Unexpected editor template.')
    return dict(data, name=theme['name'], type=kind)


def _vsix(key: str, editor: dict) -> bytes:
    """Static contributes.themes only. No tree walk or file names from the record."""
    name = editor['name']
    contribution = dict(label=name, uiTheme='vs' if editor['type'] == 'light' else 'vs-dark',
                        path='./themes/theme.json')
    pkg = dict(name=key, displayName=name, publisher='local-theme', version='1.0.0',
               engines={'vscode': '^1.94.0'}, categories=['Themes'], contributes={'themes': [contribution]})
    types = b'''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="json" ContentType="application/json"/>
  <Default Extension="vsixmanifest" ContentType="text/xml"/>
</Types>'''
    # Name and key admit no XML metacharacters.
    manifest = f'''<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" Id="{key}" Version="{pkg['version']}" Publisher="{pkg['publisher']}"/>
    <DisplayName>{name}</DisplayName>
    <Description xml:space="preserve">Color theme</Description>
    <Categories>Themes</Categories>
    <Properties><Property Id="Microsoft.VisualStudio.Code.Engine" Value="{pkg['engines']['vscode']}"/></Properties>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
  <Dependencies/>
  <Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/></Assets>
</PackageManifest>'''
    result = io.BytesIO()
    with zipfile.ZipFile(result, 'w') as archive:
        for path, body in (('[Content_Types].xml', types), ('extension.vsixmanifest', manifest.encode()),
                           ('extension/package.json', _json(pkg)), ('extension/themes/theme.json', _json(editor))):
            info = zipfile.ZipInfo(path)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, body)
    return result.getvalue()


def _zed_entry(theme: dict, editor: dict) -> dict:
    """Build the editable colour roles shared by personal and bundled Zed themes."""
    roles = theme['colors']
    style = {key: roles[role] for role, keys in {
        'ground': 'background editor.background editor.gutter.background terminal.background tab.active_background',
        'chrome': 'surface.background panel.background tab_bar.background status_bar.background title_bar.background',
        'raised': 'element.background editor.active_line.background elevated_surface.background tab.inactive_background',
        'outline': 'border pane_group.border', 'hover': 'element.hover ghost_element.hover',
        'select': 'element.selected ghost_element.selected',
        'text': 'text icon editor.foreground terminal.foreground editor.active_line_number',
        'muted': 'text.muted icon.muted terminal.dim_foreground', 'disabled': 'text.disabled editor.line_number',
        'accent': 'text.accent icon.accent border.focused border.selected link_text.hover info',
        'red': 'error deleted', 'green': 'success created', 'amber': 'warning modified',
    }.items() for key in keys.split()}
    for color in 'black red green yellow blue magenta cyan white'.split():
        for prefix, suffix in (('', ''), ('bright_', 'Bright')):
            style['terminal.ansi.' + prefix + color] = editor['colors']['terminal.ansi' + suffix + color.title()]
    style['players'] = [{'cursor': roles['accent'], 'selection': editor['colors']['editor.selectionBackground']}]
    style['syntax'] = {key: {'color': roles[role]} for key, role in {
        'keyword': 'accent', 'comment': 'muted', 'type': 'teal', 'function': 'strong', 'number': 'violet',
        'string': 'green', 'variable': 'text', 'constant': 'violet', 'operator': 'muted'}.items()}
    return dict(name=theme['name'], appearance=editor['type'], style=style)


def _family(name: str, author: str, themes: list[dict]) -> bytes:
    return _json({'$schema': 'https://zed.dev/schema/themes/v0.2.0.json', 'name': name,
                  'author': author, 'themes': themes})


def zed_builtins() -> bytes:
    """One static Zed family in registry order. Read only the shipped palette and editor template."""
    try:
        registry = json.loads((BUILD / 'palette.json').read_bytes(), object_pairs_hook=_object)
        themes, roles = registry['themes'], registry['roles']
        if not isinstance(themes, dict) or next(iter(themes), None) != 'sinter' or not isinstance(roles, dict):
            raise ValueError('Invalid built-in theme registry.')
        names = set()
        family = []
        for key, spec in themes.items():
            label, kind = spec['label'], spec['kind']
            if (not re.fullmatch('[a-z][a-z0-9-]*', key) or kind not in ('dark', 'light')
                    or not re.fullmatch('[A-Za-z][A-Za-z0-9]*(?: [A-Za-z0-9]+)*', label)
                    or label.casefold() in names):
                raise ValueError('Invalid or duplicate built-in theme.')
            names.add(label.casefold())
            colors = {role: values[key] for role, values in roles.items()}
            _check_colors(colors, roles)
            record = {'name': 'Sinter' if key == 'sinter' else 'Sinter ' + label, 'colors': colors}
            family.append(_zed_entry(record, _editor(record, kind)))
    except (KeyError, TypeError, RecursionError):
        raise ValueError('Incomplete built-in theme registry.') from None
    return _family('Sinter', 'Sinter', family)


def render(raw: bytes) -> dict[str, bytes]:
    theme, kind = _record(raw)
    editor = _editor(theme, kind)
    return {'theme.vsix': _vsix(theme['id'], editor), 'theme.zed.json': _family(theme['name'], '', [_zed_entry(theme, editor)]),
            'theme.sinter.json': raw}


def _components(path: Path):
    return path.parts[1:]


def _path(path: Path) -> Path:
    if not path.is_absolute():
        if path.anchor:
            raise ValueError('Ambiguous relative path.')
        path = Path.cwd() / path
    if not path.name or path.anchor.startswith(('//', '\\\\')):
        raise ValueError('Choose a local file or folder.')
    for part in _components(path):
        if (part.startswith('.') or part.endswith((' ', '.')) or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
                or re.fullmatch(r'con|prn|aux|nul|(?:com|lpt)[1-9¹²³]', part.split('.')[0].rstrip(), re.I)
                or part.casefold() in {'appdata', 'extensions', 'library', 'program files', 'programdata',
                                       'windows', 'node_modules', 'profiles', 'settings', 'config', 'history'}):
            raise ValueError('Use a plain local folder outside profile and installation directories.')
    return path


def _plain(path: Path) -> os.stat_result:
    if os.name == 'nt' and ctypes.windll.kernel32.GetFileAttributesW(str(path)) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('Reparse point or unknown attributes.')
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or not info.st_ino
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Links and unknown files are unsupported.')
    return info


def _pin(stack: ExitStack, path: Path, parent: int | None) -> int | None:
    """Windows pins against rename. Linux uses directory-relative operations on known local filesystems."""
    fd = None
    if os.name == 'nt':
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        if not re.fullmatch('[A-Za-z]:', path.drive) or kernel.GetDriveTypeW(path.anchor) != 3:
            raise ValueError('Choose a fixed drive.')
        create = kernel.CreateFileW
        create.restype = ctypes.c_void_p
        # List directory, share read only, OPEN_EXISTING, BACKUP_SEMANTICS | OPEN_REPARSE_POINT.
        handle = create(str(path), 1, 1, None, 3, 0x02200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        stack.callback(kernel.CloseHandle, ctypes.c_void_p(handle))
        if kernel.GetFileAttributesW(str(path)) & stat.FILE_ATTRIBUTE_REPARSE_POINT or path.resolve(strict=True) != path:
            raise ValueError('Links and aliases are unsupported.')
    elif sys.platform.startswith('linux'):
        fd = os.open(path if parent is None else path.name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        stack.callback(os.close, fd)
        fs = (ctypes.c_long * 64)()
        if (ctypes.CDLL(None).fstatfs(fd, fs) != 0
                or fs[0] & 0xffffffff not in {0xef53, 0x58465342, 0x9123683e, 0x01021994, 0x794c7630}):
            raise ValueError('Unsupported filesystem.')
    else:
        raise ValueError('Unknown local filesystem.')
    info = _plain(path)
    if not stat.S_ISDIR(info.st_mode) or (fd is not None and not os.path.samestat(info, os.fstat(fd))):
        raise ValueError('Directory changed.')
    return fd


def _parent(stack: ExitStack, path: Path) -> int | None:
    fd = None
    for part in reversed(path.parents):
        fd = _pin(stack, part, fd)
    return fd


def _read(src: Path) -> bytes:
    if (src.suffix.lower() != '.json' or src.stem.lower().startswith(
            ('auth', 'history', 'settings', 'credentials', 'secrets', 'config', 'package', 'profile'))):
        raise ValueError('Select one exported Studio JSON file.')
    with ExitStack() as stack:
        parent = _parent(stack, src)
        info = _plain(src)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= LIMIT:
            raise ValueError('Expected a small regular theme file.')
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
        fd = os.open(src if parent is None else src.name, flags, dir_fd=parent)
        stack.callback(os.close, fd)
        if not os.path.samestat(info, os.fstat(fd)):
            raise ValueError('Input changed.')
        raw = os.read(fd, LIMIT + 1)
        after = os.fstat(fd)
        if (len(raw) != info.st_size or after.st_nlink != 1 or after.st_size != info.st_size
                or after.st_mtime_ns != info.st_mtime_ns or not os.path.samestat(info, _plain(src))):
            raise ValueError('Input changed.')
        return raw


def _save(out: Path, parent: int | None, files: dict[str, bytes]) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    for name, data in files.items():
        path = out / name
        fd = os.open(path if parent is None else name, flags, 0o600, dir_fd=parent)
        try:
            if os.write(fd, data) != len(data):
                raise OSError('Incomplete file.')
            os.fsync(fd)
            info = os.fstat(fd)
            if info.st_nlink != 1 or info.st_size != len(data) or not os.path.samestat(info, _plain(path)):
                raise OSError('Output changed.')
        finally:
            os.close(fd)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Export a Studio palette or all built-in Zed colours.',
                                     allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('input', type=Path, nargs='?', help='reviewed Studio theme JSON')
    source.add_argument('--zed-builtins', action='store_true', help='export the bundled Zed theme family')
    parser.add_argument('--out', type=Path, required=True, help='new directory in an existing local folder')
    parser.add_argument('--apply', action='store_true', help='write the files once')
    args = parser.parse_args(argv)
    created = False
    try:
        out = _path(args.out)
        if args.zed_builtins:
            family = zed_builtins()
            files = {'sinter.zed.json': family}
            label = f"{len(json.loads(family)['themes'])} built-in Zed themes"
        else:
            files = render(_read(_path(args.input)))
            label = json.loads(files['theme.sinter.json'])['name']
        with ExitStack() as stack:
            parent = _parent(stack, out)
            try:
                out.lstat()
            except FileNotFoundError:
                pass
            else:
                raise ValueError('Destination exists.')
            print(f'{label} passed {len(PAIRS)} contrast checks per theme.')
            print(f'New directory {out}')
            for name, body in files.items():
                print(f'  {name}  {len(body)} bytes')
            if not args.apply:
                print('Preview only. No files written.')
                return 0
            os.mkdir(out if parent is None else out.name, 0o700, dir_fd=parent)
            created = True
            initial = _plain(out)
            fd = _pin(stack, out, parent)
            if not os.path.samestat(initial, _plain(out)) or any(out.iterdir()):
                raise ValueError('Destination changed.')
            _save(out, fd, files)
            if not os.path.samestat(initial, _plain(out)) or {p.name for p in out.iterdir()} != files.keys():
                raise ValueError('Destination changed.')
        print('Exported locally.')
        return 0
    except (ValueError, OSError) as error:
        message = str(error) if type(error) is ValueError else 'Check local paths, permissions and input.'
        if created:
            message += ' Partial output may remain. Inspect the destination.'
        print(message, file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

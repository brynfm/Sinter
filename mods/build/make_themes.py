"""Editor themes, standalone pages and the design system, from one palette by role name.

The ordered themes in palette.json supply page labels, editor names and colour schemes.
A styled entry also supplies build/skins/<key>/{dashboard,roadmap}.css, scoped here to that choice.
Generate the package contributions and inline choices so each page needs only its own app.js.

palette.json: `roles` (role -> a colour per theme), `page` (CSS token -> role; role + alpha; or per theme either one),
`type` (font `stacks`; per theme the `body` stack and `bold` weight), `general` (token -> value, the same in every
theme: space, font size, radius), `design-system` (name, version, description, `tokens`: the design system's colour
token, the same forms as `page`). Each page block also gets `--font`, `--bold`, `--font-mono` and general's `--space-*`.
A role without a #rrggbb colour for a theme, or one nothing reads, is refused (exit 2, nothing written).
theme-template.json: the VS Code theme, each colour `{role}` or `{role}aa` (aa = alpha).
Writes sinter-extension/themes/*.json and, in coordinator/dashboard/style.css, coordinator/roadmap/style.css and
sinter-extension/waiting.ts (the board view's waiting page style), the text from the begin marker to the end marker.
Also writes the design system under design-system/sinter/: build/tokens.css (with a light-device block), build/design_tokens.py and the manifest
design-system.json (hashes of both build files and the fonts, the guidance file names). Version rule: a changed build
file with the same palette.json design-system.version is refused (exit 2): raise the version, then run.
Run after changing the palette or the template, then build (waiting.js is built from waiting.ts); never edit an
output (guidance/*.md is hand-written, the one exception).

    python make_themes.py           write what changed
    python make_themes.py --check   write nothing; exit 1 when a file differs from what a run would write
    --root <folder>                 another mods folder (the tests' copy)

sinter-extension/test/contrast.test.js judges the themes, tokens.test.js the page tokens and the drift."""
import argparse
import base64
import hashlib
import json
import re
import sys
from pathlib import Path

MODS = Path(__file__).resolve().parent.parent
PACKAGE = 'sinter-extension/package.json'
CHOICES = ('coordinator/dashboard/header.ts', 'coordinator/roadmap/app.ts', 'sinter-extension/board.ts')
SKINS_BEGIN = '/* skins:begin (generated: make_themes.py) */'
SKINS_END = '/* skins:end */'
PAGES = ('coordinator/dashboard/style.css', 'coordinator/roadmap/style.css')
# The board view's waiting page (no board folder yet, so no style.css to load): the same tokens, inside its style text.
# It runs no script: the theme is read off the body as VS Code marks it, the same pick as the page's themeForVsCode.
WAITING = 'sinter-extension/waiting.ts'
# The waiting page loads no font file: a family that only ships bundled (never installed) is left out of its stack.
WAITING_LEAVES_OUT = ('Inter',)
BEGIN = '/* tokens:begin (generated: make_themes.py) */'
END = '/* tokens:end */'
DESIGN_SYSTEM = 'design-system/sinter'
FONTS = 'sinter-extension/fonts'  # the design system's fonts: ship from here, never copied into design-system/
DEVICE_LIGHT = ':root:not([data-theme])'  # under @media (prefers-color-scheme: light): no theme picked, a light device
# (family, file, weight): every face the design system bundles; Inter for reading (j308 P6), JetBrains Mono for labels.
FONT_FACES = (('JetBrains Mono', 'JetBrainsMono-Regular.ttf', '400'), ('JetBrains Mono', 'JetBrainsMono-Bold.ttf', '700'),
              ('Inter', 'Inter-Regular.ttf', '400'), ('Inter', 'Inter-SemiBold.ttf', '600'))
PLACEHOLDER = re.compile(r'\{([a-z]+)\}([0-9a-f]{2})?')
HEX = re.compile(r'#[0-9a-f]{6}')


class Refused(Exception):
    """An input this script will not build from; nothing is written."""


def editor_name(key: str, spec: dict) -> str:
    return 'Sinter' if key == 'sinter' else 'Sinter ' + spec['label']


def theme_file(key: str) -> str:
    return ('sinter' if key == 'sinter' else 'sinter-' + key) + '-color-theme.json'


def contributions(package: str, themes: dict) -> str:
    """Only regenerate contributes.themes. Leave the rest of package.json byte for byte."""
    rows = [dict(label=editor_name(key, spec), uiTheme='vs' if spec['kind'] == 'light' else 'vs-dark',
                 path='./themes/' + theme_file(key)) for key, spec in themes.items()]
    original = json.loads(package)
    expected = original.get('contributes', {})
    if not isinstance(expected.get('themes'), list):
        raise Refused(f'{PACKAGE}: missing contributes.themes')
    expected['themes'] = rows
    body = ',\n'.join('      { ' + json.dumps(row)[1:-1] + ' }' for row in rows)
    result, count = re.subn(r'("themes": \[)[^\]]*\]', lambda m: m[1] + '\n' + body + '\n    ]', package)
    if count != 1 or json.loads(result) != original:
        raise Refused(f'{PACKAGE}: cannot locate contributes.themes')
    return result


def choices(source: str, themes: dict, name: str) -> str:
    """Page key, button text, editor label. Keep the same tuple in each standalone script."""
    rows = [[key, spec['label'], editor_name(key, spec)] for key, spec in themes.items()]
    marker = '// Generated by make_themes.py'
    result, count = re.subn(r'(?m)^( *)const THEMES = .* ' + re.escape(marker) + r'(?=\r?$)',
                            lambda m: m[1] + 'const THEMES = ' + json.dumps(rows) + ' ' + marker, source)
    if count != 1:
        raise Refused(f'{name}: expected one generated THEMES declaration')
    return result


def check_skin(rules: str, path: Path) -> None:
    """A fragment must stay inside its generated theme selector, even when the net brace count is zero."""
    pairs = {'{': '}', '[': ']', '(': ')'}
    stack = []
    # Skip complete strings, comments and escaped characters. A lone opener would swallow the next theme.
    syntax = re.compile(r'''/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\\.|/\*|[{}()\[\]"'\\]''', re.S)
    for match in syntax.finditer(rules):
        token = match.group()
        if token in pairs:
            stack.append(pairs[token])
        elif token in pairs.values():
            if not stack or stack.pop() != token:
                raise Refused(f'{path}: unexpected {token} in skin')
        elif token in ('/*', '"', "'", '\\'):
            raise Refused(f'{path}: unterminated skin token')
    if stack:
        raise Refused(f'{path}: missing {stack[-1]} in skin')


# Fixed artwork shared with the local Workspace. Pages ship as three files. Only these two
# reviewed images can be embedded. Skin fragments and palette input cannot select a path or URL.
PANORAMAS = {
    'lightside': '9d5d1fefe39cec939b070f40c1a028f1eaf875666f22109f39b72c00bd3496a6',
    'darkside': '446dd7535ff92fcb0fb01c977d90a397d6d4df9c542e65c4de75218722995c0d',
}


def panorama(root: Path, name: str) -> str:
    digest = PANORAMAS.get(name)
    if digest is None:
        return ''
    path = root / 'sinter-extension' / 'resources' / 'workspace' / (name + '.svg')
    if path.resolve() != root.resolve() / path.relative_to(root) or not path.is_file() or path.stat().st_size > 65536:
        raise Refused(f'Unexpected panorama for {name}')
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != digest:
        raise Refused(f'Unexpected panorama for {name}')
    uri = base64.b64encode(data).decode('ascii')
    return f'  --panorama: url("data:image/svg+xml;base64,{uri}");\n'


def skins(root: Path, themes: dict, page: str) -> str:
    parts = [SKINS_BEGIN]
    keys = [key for key, spec in themes.items() if spec.get('styled')]
    if keys:
        shared = ', '.join(f'[data-theme="{key}"]' for key in keys)
        scopes = {'': f':root:is({shared})', **{key: f':root[data-theme="{key}"]' for key in keys}}
        for folder, selector in scopes.items():
            path = root / 'build' / 'skins' / folder / (Path(page).parent.name + '.css')
            rules = read(path).replace('\r\n', '\n').strip()
            check_skin(rules, path)
            if re.search(r'#[0-9a-fA-F]{3,8}\b|(?:rgba?|hsla?|url)\(', rules):
                raise Refused(f'{path.name}: use palette roles for colours and local page markup')
            inside = '\n'.join('  ' + line if line else '' for line in rules.splitlines())
            parts.append(f'{selector} {{\n{panorama(root, folder)}{inside}\n}}')
    return '\n'.join([*parts, SKINS_END])


def role_colour(roles: dict, role: str, theme: str, where: str) -> str:
    entry = roles.get(role) if isinstance(role, str) else None
    colour = entry.get(theme) if isinstance(entry, dict) else None
    if not isinstance(colour, str) or not HEX.fullmatch(colour):
        raise Refused(f'{where}: role {role!r} has no #rrggbb colour for {theme} in palette.json')
    return colour


def coloured(node, roles: dict, theme: str):
    """The template with every `{role}` / `{role}aa` string replaced by that theme's colour."""
    if isinstance(node, dict):
        return {key: coloured(value, roles, theme) for key, value in node.items()}
    if isinstance(node, list):
        return [coloured(value, roles, theme) for value in node]
    if not isinstance(node, str) or '{' not in node:
        return node
    found = PLACEHOLDER.fullmatch(node)
    if not found:
        raise Refused(f'theme-template.json: {node!r} is neither {{role}} nor {{role}}aa')
    return role_colour(roles, found.group(1), theme, 'theme-template.json') + (found.group(2) or '')


def roles_read(template, page: dict) -> set[str]:
    """Every role the template or a token spec (`page`: any token -> spec) names."""
    if isinstance(template, dict):
        template = list(template.values())
    if isinstance(template, list):
        found = set().union(*(roles_read(value, {}) for value in template))
    else:
        placeholder = PLACEHOLDER.fullmatch(template) if isinstance(template, str) else None
        found = {placeholder.group(1)} if placeholder else set()
    for spec in page.values():
        found.update(spec_roles(spec))
    return found


def spec_roles(spec) -> list[str]:
    """The roles one token spec names: a role, role + alpha, or per theme either one."""
    if isinstance(spec, dict):
        return [role for key, value in spec.items() if key != 'alpha' for role in spec_roles(value)]
    return [spec] if isinstance(spec, str) else []


def theme_text(template: dict, roles: dict, theme: str, name: str, kind: str) -> str:
    made = coloured(template, roles, theme)
    made['name'], made['type'] = name, kind
    return json.dumps(made, indent=2) + '\n'


def token_value(spec, palette: dict, theme: str, token: str) -> str:
    roles = palette['roles']
    where = f'palette.json page {token}'
    if isinstance(spec, str):
        return role_colour(roles, spec, theme, where)
    if isinstance(spec, dict) and set(spec) == {'role', 'alpha'}:
        alpha = spec['alpha']
        if isinstance(alpha, bool) or not isinstance(alpha, (int, float)) or not 0 <= alpha <= 1:
            raise Refused(f'{where}: alpha {alpha!r} is not a number from 0 to 1')
        colour = role_colour(roles, spec['role'], theme, where)
        red, green, blue = (int(colour[at:at + 2], 16) for at in (1, 3, 5))
        return f'rgba({red}, {green}, {blue}, {alpha})'
    if isinstance(spec, dict) and set(spec) == set(palette['themes']):
        chosen = spec[theme]  # one level only: a role or role + alpha, never another per-theme object
        if isinstance(chosen, str) or (isinstance(chosen, dict) and set(chosen) == {'role', 'alpha'}):
            return token_value(chosen, palette, theme, token)
    raise Refused(f'{where}: a role, {{"role", "alpha"}}, or per theme either one')


def type_tokens(palette: dict, theme: str) -> tuple[str, str]:
    """The theme's body font stack and bold weight, from palette `type` (checked by check_palette)."""
    typed = palette['type']
    return typed['stacks'][typed['body'][theme]], typed['bold'][theme]


def token_block(palette: dict, selectors: dict | None = None, leave_out: tuple[str, ...] = ()) -> str:
    """A block, markers included: one rule per theme, the same tokens in each. `selectors`: theme -> selector, else
    both pages' own. `leave_out`: font families dropped from --font (the page cannot load them)."""
    rules = []
    for theme, spec in palette['themes'].items():
        kind = spec['kind']
        selector = ':root' if theme == 'sinter' else f':root[data-theme="{theme}"]'
        lines = [f'  {token}: {token_value(spec, palette, theme, token)};'
                 for token, spec in palette['page'].items()]
        font, bold = type_tokens(palette, theme)
        for family in leave_out:
            font = font.replace(f'"{family}", ', '')
        lines += [f'  --font: {font};', f'  --bold: {bold};', f'  --font-mono: {palette["type"]["stacks"]["mono"]};']
        lines += [f'  {token}: {value};' for token, value in palette['general'].items() if token.startswith('--space-')]
        rules.append('\n'.join([f'{selectors[theme] if selectors else selector} {{', *lines, f'  color-scheme: {kind};', '}']))
    return '\n'.join([BEGIN, *rules, END])


def with_block(css: str, block: str, name: str, begin: str = BEGIN, end: str = END) -> str:
    """The style file with its generated block replaced; refuses unless each marker is there once, begin first."""
    if css.count(begin) != 1 or css.count(end) != 1 or css.index(begin) > css.index(end):
        raise Refused(f'{name}: needs exactly one "{begin}" and, after it, one "{end}"')
    return css[:css.index(begin)] + block + css[css.index(end) + len(end):]


def design_tokens(palette: dict, theme: str) -> dict[str, str]:
    """The design system's tokens for a theme, in output order: colours, fonts, bold, then the general layer."""
    system = palette['design-system']
    made = {token: token_value(spec, palette, theme, f'design-system {token}')
            for token, spec in system['tokens'].items()}
    font, bold = type_tokens(palette, theme)
    made['--font-body'], made['--font-mono'], made['--weight-bold'] = font, palette['type']['stacks']['mono'], bold
    made.update(palette['general'])
    return made


def header(palette: dict) -> str:
    return f'Design system {palette["design-system"]["name"]}: generated by mods/build/make_themes.py from mods/build/palette.json; never edit.'


def tokens_css(palette: dict) -> str:
    faces = [f'@font-face {{\n  font-family: "{family}";\n  src: url("fonts/{file}") format("truetype");\n'
             f'  font-weight: {weight};\n  font-display: swap;\n}}' for family, file, weight in FONT_FACES]
    rules, kinds = [], {}
    for theme, spec in palette['themes'].items():
        kind = spec['kind']
        selector = ':root' if theme == 'sinter' else f'[data-theme="{theme}"]'
        lines = [f'  {token}: {value};' for token, value in design_tokens(palette, theme).items()]
        rules.append('\n'.join([f'{selector} {{', *lines, f'  color-scheme: {kind};', '}']))
        kinds[theme] = kind
    # No data-theme set: a light device gets the light tokens, so an adopting page follows the device without script.
    device = [f'    {token}: {value};' for token, value in design_tokens(palette, 'light').items()]
    rules.append('\n'.join([f'@media (prefers-color-scheme: light) {{', f'  {DEVICE_LIGHT} {{', *device,
                             f'    color-scheme: {kinds["light"]};', '  }', '}']))
    return '\n\n'.join([f'/* {header(palette)} */', *faces, *rules]) + '\n'


def constant_name(token: str) -> str:
    return token[2:].upper().replace('-', '_')


def design_tokens_py(palette: dict) -> str:
    themes = {theme: {constant_name(token): value for token, value in design_tokens(palette, theme).items()}
              for theme in palette['themes']}
    default = next(iter(palette['themes']))
    constants = [f'{name} = {value!r}' for name, value in themes[default].items()]
    return '\n'.join([f'"""{header(palette)}"""', '', f'DEFAULT_THEME = {default!r}', '', *constants, '',
                      f'THEMES = {json.dumps(themes, indent=4)}', ''])


def content_hash(data: bytes) -> str:
    """sha256 of the content with CRLF read as LF (core.autocrlf on Windows); one rule, kept in step with the skill's."""
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()


def font_hashes(root: Path) -> dict[str, str]:
    """The fonts folder as the manifest lists it; OS litter skipped, the same rule as the skill's is_litter."""
    litter = ('thumbs.db', 'desktop.ini')
    return {f'fonts/{path.name}': content_hash(path.read_bytes()) for path in sorted((root / FONTS).glob('*'))
            if path.is_file() and not path.name.startswith('.') and path.name.lower() not in litter}


def manifest_text(root: Path, palette: dict, files: dict[str, str], fonts: dict[str, str]) -> str:
    system = palette['design-system']
    guidance = sorted(path.name for path in (root / DESIGN_SYSTEM / 'guidance').glob('*.md'))
    manifest = {
        'name': system['name'], 'version': system['version'], 'description': system['description'], 'shipped': True,
        'platforms': {'web': 'build/tokens.css', 'python': 'build/design_tokens.py'},
        'files': files, 'released': system['version'],
        'guidance': [f'guidance/{name}' for name in guidance],
        'fonts': {'files': fonts, 'licence': ['fonts/OFL.txt', 'fonts/Inter-OFL.txt']},  # JetBrains Mono's, Inter's
    }
    return json.dumps(manifest, indent=2) + '\n'


def check_palette(palette: dict) -> None:
    """The parts the design system and the pages read, or Refused naming the key at fault."""
    if not all(isinstance(palette.get(part), dict) for part in ('roles', 'page', 'type', 'general', 'design-system')):
        raise Refused('palette.json needs "roles", "page", "type", "general" and "design-system"')
    typed, themes = palette['type'], palette.get('themes')
    if not isinstance(themes, dict) or next(iter(themes), None) != 'sinter' or 'light' not in themes:
        raise Refused('palette.json themes: Sinter must come first and light must be present')
    labels = set()
    for key, spec in themes.items():
        if not re.fullmatch(r'[a-z][a-z0-9-]*', key) or not isinstance(spec, dict) or spec.get('kind') not in ('light', 'dark'):
            raise Refused(f'palette.json themes: invalid key or kind for {key!r}')
        label = spec.get('label')
        if not isinstance(label, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9 ]*', label) or label.lower() in labels:
            raise Refused(f'palette.json themes: invalid or duplicate label for {key!r}')
        labels.add(label.lower())
    if themes['sinter']['kind'] != 'dark' or themes['light']['kind'] != 'light':
        raise Refused('palette.json themes: incorrect device defaults')
    stacks = typed.get('stacks')
    if not isinstance(stacks, dict) or not isinstance(stacks.get('mono'), str):
        raise Refused('palette.json type.stacks: needs a "mono" stack')
    for part in ('body', 'bold'):
        if not isinstance(typed.get(part), dict) or any(not isinstance(typed[part].get(theme), str) for theme in themes):
            raise Refused(f'palette.json type.{part}: needs a text for each of {", ".join(themes)}')
    for theme in themes:
        if typed['body'][theme] not in stacks or not isinstance(stacks[typed['body'][theme]], str):
            raise Refused(f'palette.json type.body.{theme}: {typed["body"][theme]!r} names no stack in type.stacks')
    for token, value in palette['general'].items():
        if not isinstance(value, str) or any(mark in value for mark in ';{}'):
            raise Refused(f'palette.json general {token}: needs a text value without ; {{ }}')
    system = palette['design-system']
    if not all(isinstance(system.get(key), str) for key in ('name', 'version', 'description')) \
            or not isinstance(system.get('tokens'), dict):
        raise Refused('palette.json design-system: needs name, version, description (texts) and tokens (an object)')


def read(path: Path) -> str:
    return path.read_bytes().decode('utf-8')  # bytes: a line ending is never translated


def outputs(root: Path) -> dict[str, str]:
    """Every output file (path under root, as posix) -> its whole new text. Raises before anything is written."""
    try:
        palette = json.loads(read(root / 'build' / 'palette.json'))
        template = json.loads(read(root / 'build' / 'theme-template.json'))
        pages = {page: read(root / page) for page in PAGES}
        waiting = read(root / WAITING)
    except (OSError, ValueError) as error:
        raise Refused(f'cannot read an input: {error}') from error
    if not isinstance(template, dict):
        raise Refused('theme-template.json: needs an object')
    check_palette(palette)
    themes = palette['themes']
    made = {f'sinter-extension/themes/{theme_file(key)}':
            theme_text(template, palette['roles'], key, editor_name(key, spec), spec['kind'])
            for key, spec in themes.items()}
    block = token_block(palette)
    try:
        made[PACKAGE] = contributions(read(root / PACKAGE), themes)
        for name in CHOICES:
            made[name] = choices(read(root / name), themes, name)
        for page, css in pages.items():
            base = with_block(css, block, page)
            made[page] = with_block(base, skins(root, themes, page), page, SKINS_BEGIN, SKINS_END)
    except (OSError, ValueError) as error:
        raise Refused(f'cannot read a theme input: {error}') from error
    selectors = {key: f'body[data-vscode-theme-name="{editor_name(key, spec)}"]' for key, spec in themes.items()}
    selectors.update(sinter='body', light='body.vscode-light')
    made[WAITING] = with_block(waiting, token_block(palette, selectors, WAITING_LEAVES_OUT), WAITING)
    # A role nothing reads is a colour nobody will keep in step with the rest: out, or in use.
    named = {**palette['page'], **{f'design-system {token}': spec for token, spec in palette['design-system']['tokens'].items()}}
    spare = sorted(set(palette['roles']) - roles_read(template, named))
    if spare:
        raise Refused(f'palette.json: role {spare[0]!r} is read by neither theme-template.json nor a page token')
    made.update(design_system_outputs(root, palette))
    return made


def design_system_outputs(root: Path, palette: dict) -> dict[str, str]:
    """The design system's build files and manifest; refused when build files or fonts changed under the same version."""
    build = {f'{DESIGN_SYSTEM}/build/tokens.css': tokens_css(palette),
             f'{DESIGN_SYSTEM}/build/design_tokens.py': design_tokens_py(palette)}
    files = {name.removeprefix(f'{DESIGN_SYSTEM}/'): content_hash(text.encode('utf-8')) for name, text in build.items()}
    fonts = font_hashes(root)
    version = palette['design-system']['version']
    try:
        released = json.loads(read(root / DESIGN_SYSTEM / 'design-system.json'))
    except OSError:
        released = None
    except ValueError as error:
        raise Refused(f'{DESIGN_SYSTEM}/design-system.json: cannot read: {error}') from error
    if isinstance(released, dict) and released.get('version') == version:
        released_fonts = released.get('fonts')
        released_fonts = released_fonts.get('files') if isinstance(released_fonts, dict) else None
        if released.get('files') != files or released_fonts != fonts:
            raise Refused(f'design-system {palette["design-system"]["name"]}: build files or fonts changed but '
                          f'palette.json design-system.version is still {version}: raise it')
    return {f'{DESIGN_SYSTEM}/design-system.json': manifest_text(root, palette, files, fonts), **build}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--check', action='store_true', help='write nothing; exit 1 when a file would change')
    parser.add_argument('--root', type=Path, default=MODS, help='the mods folder (default: this one)')
    options = parser.parse_args(argv)
    try:
        made = outputs(options.root)
    except Refused as refused:
        print(refused, file=sys.stderr)
        return 2
    drifted = [name for name, text in made.items()
               if not (options.root / name).is_file() or read(options.root / name) != text]
    for name, text in made.items():
        if name in drifted and not options.check:
            (options.root / name).parent.mkdir(parents=True, exist_ok=True)
            (options.root / name).write_bytes(text.encode('utf-8'))
        print(f'{"same" if name not in drifted else "drifted" if options.check else "written"}: {name}')
    return 1 if drifted and options.check else 0


if __name__ == '__main__':
    sys.exit(main())

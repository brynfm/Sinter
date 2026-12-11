"""Sinter, Sinter Light and Sinter Dark, both pages' colour tokens, and Sinter's design system, from one palette by role name.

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
import hashlib
import json
import re
import sys
from pathlib import Path

MODS = Path(__file__).resolve().parent.parent
# palette key, theme file, VS Code name, type (also the page's color-scheme), the page's selector
THEMES = (
    ('sinter', 'sinter-color-theme.json', 'Sinter', 'dark', ':root'),
    ('light', 'sinter-light-color-theme.json', 'Sinter Light', 'light', ':root[data-theme="light"]'),
    ('dark', 'sinter-dark-color-theme.json', 'Sinter Dark', 'dark', ':root[data-theme="dark"]'),
)
PAGES = ('coordinator/dashboard/style.css', 'coordinator/roadmap/style.css')
# The board view's waiting page (no board folder yet, so no style.css to load): the same tokens, inside its style text.
# It runs no script: the theme is read off the body as VS Code marks it, the same pick as the page's themeForVsCode.
WAITING = 'sinter-extension/waiting.ts'
# The waiting page loads no font file: a family that only ships bundled (never installed) is left out of its stack.
WAITING_LEAVES_OUT = ('Inter',)
WAITING_SELECTORS = {'sinter': 'body', 'light': 'body.vscode-light', 'dark': 'body[data-vscode-theme-name="Sinter Dark"]'}
BEGIN = '/* tokens:begin (generated: make_themes.py) */'
END = '/* tokens:end */'
DESIGN_SYSTEM = 'design-system/sinter'
FONTS = 'sinter-extension/fonts'  # the design system's fonts: ship from here, never copied into design-system/
# The design system's own selectors (D1): the default theme on :root, each further theme by data-theme.
DS_SELECTORS = {'sinter': ':root', 'light': '[data-theme="light"]', 'dark': '[data-theme="dark"]'}
DEVICE_LIGHT = ':root:not([data-theme])'  # under @media (prefers-color-scheme: light): no theme picked, a light device
# (family, file, weight): every face the design system bundles; Inter for reading (j308 P6), JetBrains Mono for labels.
FONT_FACES = (('JetBrains Mono', 'JetBrainsMono-Regular.ttf', '400'), ('JetBrains Mono', 'JetBrainsMono-Bold.ttf', '700'),
              ('Inter', 'Inter-Regular.ttf', '400'), ('Inter', 'Inter-SemiBold.ttf', '600'))
PLACEHOLDER = re.compile(r'\{([a-z]+)\}([0-9a-f]{2})?')
HEX = re.compile(r'#[0-9a-f]{6}')


class Refused(Exception):
    """An input this script will not build from; nothing is written."""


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


def token_value(spec, roles: dict, theme: str, token: str) -> str:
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
    if isinstance(spec, dict) and set(spec) == {key for key, *_ in THEMES}:
        chosen = spec[theme]  # one level only: a role or role + alpha, never another per-theme object
        if isinstance(chosen, str) or (isinstance(chosen, dict) and set(chosen) == {'role', 'alpha'}):
            return token_value(chosen, roles, theme, token)
    raise Refused(f'{where}: a role, {{"role", "alpha"}}, or per theme either one')


def type_tokens(palette: dict, theme: str) -> tuple[str, str]:
    """The theme's body font stack and bold weight, from palette `type` (checked by check_palette)."""
    typed = palette['type']
    return typed['stacks'][typed['body'][theme]], typed['bold'][theme]


def token_block(palette: dict, selectors: dict | None = None, leave_out: tuple[str, ...] = ()) -> str:
    """A block, markers included: one rule per theme, the same tokens in each. `selectors`: theme -> selector, else
    both pages' own. `leave_out`: font families dropped from --font (the page cannot load them)."""
    rules = []
    for theme, _file, _name, kind, selector in THEMES:
        lines = [f'  {token}: {token_value(spec, palette["roles"], theme, token)};'
                 for token, spec in palette['page'].items()]
        font, bold = type_tokens(palette, theme)
        for family in leave_out:
            font = font.replace(f'"{family}", ', '')
        lines += [f'  --font: {font};', f'  --bold: {bold};', f'  --font-mono: {palette["type"]["stacks"]["mono"]};']
        lines += [f'  {token}: {value};' for token, value in palette['general'].items() if token.startswith('--space-')]
        rules.append('\n'.join([f'{selectors[theme] if selectors else selector} {{', *lines, f'  color-scheme: {kind};', '}']))
    return '\n'.join([BEGIN, *rules, END])


def with_block(css: str, block: str, name: str) -> str:
    """The style file with its generated block replaced; refuses unless each marker is there once, begin first."""
    if css.count(BEGIN) != 1 or css.count(END) != 1 or css.index(BEGIN) > css.index(END):
        raise Refused(f'{name}: needs exactly one "{BEGIN}" and, after it, one "{END}"')
    return css[:css.index(BEGIN)] + block + css[css.index(END) + len(END):]


def design_tokens(palette: dict, theme: str) -> dict[str, str]:
    """The design system's tokens for a theme, in output order: colours, fonts, bold, then the general layer."""
    system = palette['design-system']
    made = {token: token_value(spec, palette['roles'], theme, f'design-system {token}')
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
    for theme, _file, _name, kind, _selector in THEMES:
        lines = [f'  {token}: {value};' for token, value in design_tokens(palette, theme).items()]
        rules.append('\n'.join([f'{DS_SELECTORS[theme]} {{', *lines, f'  color-scheme: {kind};', '}']))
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
              for theme, *_ in THEMES}
    default = THEMES[0][0]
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
    typed, themes = palette['type'], [key for key, *_ in THEMES]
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
    made = {f'sinter-extension/themes/{file}': theme_text(template, palette['roles'], theme, name, kind)
            for theme, file, name, kind, _selector in THEMES}
    block = token_block(palette)
    made.update({page: with_block(css, block, page) for page, css in pages.items()})
    made[WAITING] = with_block(waiting, token_block(palette, WAITING_SELECTORS, WAITING_LEAVES_OUT), WAITING)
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

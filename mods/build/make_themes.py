"""CIDE, CIDE Light and CIDE Dark, and both pages' colour tokens, from one palette by role name.

palette.json: `roles` (role -> a colour per theme), `page` (CSS token -> role; a role per theme; or role + alpha).
A role without a #rrggbb colour for a theme, or one nothing reads, is refused (exit 2, nothing written).
theme-template.json: the VS Code theme, each colour `{role}` or `{role}aa` (aa = alpha).
Writes cide-look/themes/*.json and, in coordinator/dashboard/style.css, coordinator/roadmap/style.css and
vscode-board/extension.ts (its waiting page's style), the text from the begin marker to the end marker. Run after
changing the palette or the template, then build (extension.js is built from extension.ts); never edit an output.

    python make_themes.py           write what changed
    python make_themes.py --check   write nothing; exit 1 when a file differs from what a run would write
    --root <folder>                 another mods folder (the tests' copy)

cide-look/test/contrast.test.js judges the themes, tokens.test.js the page tokens and the drift."""
import argparse
import json
import re
import sys
from pathlib import Path

MODS = Path(__file__).resolve().parent.parent
# palette key, theme file, VS Code name, type (also the page's color-scheme), the page's selector
THEMES = (
    ('cide', 'cide-color-theme.json', 'CIDE', 'dark', ':root'),
    ('light', 'cide-light-color-theme.json', 'CIDE Light', 'light', ':root[data-theme="light"]'),
    ('dark', 'cide-dark-color-theme.json', 'CIDE Dark', 'dark', ':root[data-theme="dark"]'),
)
PAGES = ('coordinator/dashboard/style.css', 'coordinator/roadmap/style.css')
# The board view's waiting page (no board folder yet, so no style.css to load): the same tokens, inside its style text.
# It runs no script: the theme is read off the body as VS Code marks it, the same pick as the page's themeForVsCode.
WAITING = 'vscode-board/extension.ts'
WAITING_SELECTORS = {'cide': 'body', 'light': 'body.vscode-light', 'dark': 'body[data-vscode-theme-name="CIDE Dark"]'}
BEGIN = '/* tokens:begin (generated: make_themes.py) */'
END = '/* tokens:end */'
MONO = '"JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace'
SANS = '"Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif'
# CIDE is the monospace look; the plain themes take the system's font and a lighter bold.
TYPOGRAPHY = {'cide': {'--font': MONO, '--bold': '700'}, 'light': {'--font': SANS, '--bold': '600'},
             'dark': {'--font': SANS, '--bold': '600'}}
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
    """Every role the template or a page token names."""
    if isinstance(template, dict):
        template = list(template.values())
    if isinstance(template, list):
        found = set().union(*(roles_read(value, {}) for value in template))
    else:
        placeholder = PLACEHOLDER.fullmatch(template) if isinstance(template, str) else None
        found = {placeholder.group(1)} if placeholder else set()
    for spec in page.values():
        named = [value for key, value in spec.items() if key != 'alpha'] if isinstance(spec, dict) else [spec]
        found.update(role for role in named if isinstance(role, str))
    return found


def theme_text(template: dict, roles: dict, theme: str, name: str, kind: str) -> str:
    made = coloured(template, roles, theme)
    made['name'], made['type'] = name, kind
    return json.dumps(made, indent=2) + '\n'


def token_value(spec, roles: dict, theme: str, token: str) -> str:
    where = f'palette.json page {token}'
    if isinstance(spec, str):
        return role_colour(roles, spec, theme, where)
    if isinstance(spec, dict) and set(spec) == {'role', 'alpha'}:
        colour = role_colour(roles, spec['role'], theme, where)
        red, green, blue = (int(colour[at:at + 2], 16) for at in (1, 3, 5))
        return f'rgba({red}, {green}, {blue}, {spec["alpha"]})'
    if isinstance(spec, dict) and set(spec) == {key for key, *_ in THEMES}:
        return role_colour(roles, spec[theme], theme, where)
    raise Refused(f'{where}: a role, a role per theme, or {{"role", "alpha"}}')


def token_block(palette: dict, selectors: dict | None = None) -> str:
    """A block, markers included: one rule per theme, the same tokens in each. `selectors`: theme -> selector, else
    both pages' own."""
    rules = []
    for theme, _file, _name, kind, selector in THEMES:
        lines = [f'  {token}: {token_value(spec, palette["roles"], theme, token)};'
                 for token, spec in palette['page'].items()]
        lines += [f'  {token}: {value};' for token, value in TYPOGRAPHY[theme].items()]
        rules.append('\n'.join([f'{selectors[theme] if selectors else selector} {{', *lines, f'  color-scheme: {kind};', '}']))
    return '\n'.join([BEGIN, *rules, END])


def with_block(css: str, block: str, name: str) -> str:
    """The style file with its generated block replaced; refuses unless each marker is there once, begin first."""
    if css.count(BEGIN) != 1 or css.count(END) != 1 or css.index(BEGIN) > css.index(END):
        raise Refused(f'{name}: needs exactly one "{BEGIN}" and, after it, one "{END}"')
    return css[:css.index(BEGIN)] + block + css[css.index(END) + len(END):]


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
    if not all(isinstance(palette.get(part), dict) for part in ('roles', 'page')) or not isinstance(template, dict):
        raise Refused('palette.json needs "roles" and "page"; theme-template.json an object')
    made = {f'cide-look/themes/{file}': theme_text(template, palette['roles'], theme, name, kind)
            for theme, file, name, kind, _selector in THEMES}
    block = token_block(palette)
    made.update({page: with_block(css, block, page) for page, css in pages.items()})
    made[WAITING] = with_block(waiting, token_block(palette, WAITING_SELECTORS), WAITING)
    # A role nothing reads is a colour nobody will keep in step with the rest: out, or in use.
    spare = sorted(set(palette['roles']) - roles_read(template, palette['page']))
    if spare:
        raise Refused(f'palette.json: role {spare[0]!r} is read by neither theme-template.json nor a page token')
    return made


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
            (options.root / name).write_bytes(text.encode('utf-8'))
        print(f'{"same" if name not in drifted else "drifted" if options.check else "written"}: {name}')
    return 1 if drifted and options.check else 0


if __name__ == '__main__':
    sys.exit(main())

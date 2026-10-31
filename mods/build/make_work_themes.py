"""CIDE Work Light (blue accent) and CIDE Work Dark (green accent), made from CIDE Dark's own keys so all three carry the
same settings. Run after changing CIDE Dark; cide-look/test/contrast.test.js judges all three."""
import json
import re
from pathlib import Path

THEMES = Path(__file__).resolve().parent.parent / 'cide-look' / 'themes'
HEX = re.compile(r'#[0-9a-fA-F]{6}')

LIGHT = {
    '#050505': '#ffffff', '#0d0d0d': '#f6f7f9', '#151515': '#e9ebef', '#161616': '#eef0f3', '#242832': '#dfe4ea',
    '#2f3542': '#d0d7de', '#2a2a2a': '#d0d5db', '#ffffff': '#14171a', '#c2c2c2': '#2f353d', '#808080': '#5f6773',
    '#8b93a7': '#5c6470', '#4a4a4a': '#a3a9b2', '#9fb3c8': '#0b5cc2', '#ffdd7c': '#8a5a00', '#f96c59': '#c62828',
    '#9cc9a4': '#166b2e', '#b9a4cc': '#6f42c1', '#93c4c4': '#0f7470', '#ff9a8c': '#a61b1b', '#c0e3c6': '#116329',
    '#ffe9a8': '#6f4700', '#c4d2e0': '#0a4a9c', '#d6c8e3': '#5a32a3', '#bfe0e0': '#0b5f5b',
}
DARK = {
    '#050505': '#15191e', '#0d0d0d': '#1b2027', '#151515': '#262c34', '#161616': '#20262d', '#242832': '#2c333c',
    '#2f3542': '#38414c', '#2a2a2a': '#38404a', '#ffffff': '#f2f4f7', '#c2c2c2': '#cdd3da', '#808080': '#98a1ac',
    '#8b93a7': '#a2abb6', '#4a4a4a': '#59626d', '#9fb3c8': '#3fb950', '#ffdd7c': '#e3b341', '#f96c59': '#ff7b72',
    '#9cc9a4': '#7ee787', '#b9a4cc': '#d2a8ff', '#93c4c4': '#79c0ff', '#ff9a8c': '#ffa198', '#c0e3c6': '#aff5b4',
    '#ffe9a8': '#f2cc60', '#c4d2e0': '#7ee787', '#d6c8e3': '#e2c5ff', '#bfe0e0': '#a5d6ff',
}
# Text on an accent fill reads light on the blue and dark on the green; strings stay apart from green keywords.
LIGHT_KEYS: dict[str, str] = {}
DARK_KEYS: dict[str, str] = {}
DARK_STRING = '#a5d6ff'


def recolour(value: str, palette: dict[str, str]) -> str:
    return HEX.sub(lambda found: palette.get(found.group().lower(), found.group()), value)


def made(source: dict, name: str, kind: str, palette: dict[str, str], keys: dict[str, str]) -> dict:
    theme = json.loads(recolour(json.dumps(source), palette))
    theme['name'], theme['type'] = name, kind
    theme['colors'].update(keys)
    return theme


def main() -> None:
    text = (THEMES / 'cide-dark-color-theme.json').read_text(encoding='utf-8')
    source = json.loads(text)
    light = made(source, 'CIDE Work Light', 'light', LIGHT, LIGHT_KEYS)
    dark = made(source, 'CIDE Work Dark', 'dark', DARK, DARK_KEYS)
    for rule in dark['tokenColors']:
        if 'string' in rule['scope'] and rule['settings'].get('foreground'):
            rule['settings']['foreground'] = DARK_STRING
    outputs = {'cide-work-light-color-theme.json': light, 'cide-work-dark-color-theme.json': dark}
    for filename, theme in outputs.items():
        (THEMES / filename).write_text(json.dumps(theme, indent=2) + '\n', encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()

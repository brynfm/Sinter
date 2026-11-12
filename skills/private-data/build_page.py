"""Builds the stand-in maker page from its parts: shell.html + SheetJS (script 1) + maker.js (script 2).

`python skills/private-data/build_page.py` writes the page and page.json under skill/;
`--check` rebuilds in memory and exits 1 naming each differing file. `--root` = another tree (tests).
Any other argument -> exit 2, nothing written.
Stdlib only. Output bytes computed first, then written; LF; no BOM; same inputs -> same bytes.
"""
import base64
import hashlib
import json
import re
import sys
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
SHELL = 'skills/private-data/page/shell.html'
MAKER = 'skills/private-data/page/maker.js'
SHEETJS = 'third-party/sheetjs/xlsx.mini.min.js'
SOURCE = 'third-party/sheetjs/SOURCE.md'
PAGE = 'skills/private-data/skill/stand-in-maker.html'
PAGE_JSON = 'skills/private-data/skill/page.json'
PAGE_NAME = 'stand-in-maker.html'
PLACEHOLDERS = (b'<script>/*SHEETJS*/</script>', b'<script>/*MAKER*/</script>', b'content="/*CSP*/"')


class BuildError(Exception):
    """An input the page must not be built from."""


def sha256_base64(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode('ascii')


def read_part(root: Path, relative: str) -> bytes:
    try:
        return (root / relative).read_bytes()
    except OSError as error:
        raise BuildError(f'cannot read {relative}: {error.strerror}') from None


def check_inlinable(name: str, data: bytes, allow_cr: bool = False) -> None:
    """Script text must not end its element early; the page is LF only."""
    if re.search(rb'</script', data, re.IGNORECASE) or re.search(rb'<script', data, re.IGNORECASE):
        raise BuildError(f'{name} holds a script tag')
    if b'\x00' in data or (b'\r' in data and not allow_cr):
        raise BuildError(f'{name} holds NUL or CR')


def build(root: Path) -> dict[str, bytes]:
    """Relative path -> bytes of the page and page.json. Raises BuildError on a bad input."""
    shell = read_part(root, SHELL)
    maker = read_part(root, MAKER)
    sheetjs = read_part(root, SHEETJS)
    source = read_part(root, SOURCE).decode('utf-8')
    for name, data in ((SHELL, shell), (MAKER, maker)):
        if b'\r' in data:
            raise BuildError(f'{name} holds CR')
    check_inlinable(MAKER, maker)
    check_inlinable(SHEETJS, sheetjs)
    for placeholder in PLACEHOLDERS:
        if shell.count(placeholder) != 1:
            raise BuildError(f'{SHELL} must hold {placeholder.decode()} exactly once')
    if shell.index(PLACEHOLDERS[0]) > shell.index(PLACEHOLDERS[1]):
        raise BuildError(f'{SHELL}: SheetJS script must come before the maker script')
    if shell.count(b'<script') != 2:
        raise BuildError(f'{SHELL} must hold exactly the two script placeholders')
    recorded = re.search(r'xlsx\.mini\.min\.js sha256 ([0-9a-f]{64})', source)
    version_line = re.search(r'^Version: (\S+)', source, re.MULTILINE)
    if not recorded or not version_line:
        raise BuildError(f'{SOURCE} lacks the sha256 or Version line')
    sheetjs_sha256 = hashlib.sha256(sheetjs).hexdigest()
    if sheetjs_sha256 != recorded.group(1):
        raise BuildError(f'{SHEETJS} differs from the sha256 recorded in {SOURCE}')
    version_match = re.search(rb"^const VERSION = '([^']+)';", maker, re.MULTILINE)
    if not version_match:
        raise BuildError(f'{MAKER} lacks const VERSION')
    version = version_match.group(1).decode('ascii')
    if shell.count(b'<p>Maker version ' + version.encode('ascii') + b'</p>') != 1:
        raise BuildError(f'{SHELL} footer must read "<p>Maker version {version}</p>" once')
    styles = re.findall(rb'<style>(.*?)</style>', shell, re.DOTALL)
    if len(styles) != 1 or shell.count(b'<style') != 1:
        raise BuildError(f'{SHELL} must hold exactly one style block')
    policy = ("default-src 'none'; script-src 'sha256-%s' 'sha256-%s'; style-src 'sha256-%s'; img-src data:; "
              "form-action 'none'; base-uri 'none'" % (sha256_base64(sheetjs), sha256_base64(maker),
                                                       sha256_base64(styles[0]))).encode('ascii')
    # Policy into the shell first: a later replace over the whole page would also rewrite placeholder text inside a
    # script and break its hash. Neither script holds `<script` (checked above), so the script replaces stay in the shell.
    page = shell.replace(PLACEHOLDERS[2], b'content="' + policy + b'"')
    page = page.replace(PLACEHOLDERS[0], b'<script>' + sheetjs + b'</script>')
    page = page.replace(PLACEHOLDERS[1], b'<script>' + maker + b'</script>')
    for name, script in ((SHEETJS, sheetjs), (MAKER, maker)):
        if page.count(b'<script>' + script + b'</script>') != 1:
            raise BuildError(f'{name} is not inlined exactly as read')
    info = {'name': PAGE_NAME, 'version': version, 'bytes': len(page), 'sha256': hashlib.sha256(page).hexdigest(),
            'sheetjs': {'version': version_line.group(1), 'sha256': sheetjs_sha256}}
    return {PAGE: page, PAGE_JSON: (json.dumps(info, indent=2) + '\n').encode('utf-8')}


def main(argv: list[str]) -> int:
    check = False
    root = DEFAULT_ROOT
    remaining = list(argv)
    while remaining:  # any argument but --check and --root <folder> -> exit 2 before anything is written
        argument = remaining.pop(0)
        if argument == '--check':
            check = True
        elif argument == '--root' and remaining:
            root = Path(remaining.pop(0))
        elif argument == '--root':
            print('--root needs a folder')
            return 2
        else:
            print(f'build_page: unknown argument {argument!r}; use --check, --root <folder>')
            return 2
    try:
        outputs = build(root)
    except BuildError as error:
        print(f'build_page: {error}')
        return 1
    if check:
        differing = [relative for relative, data in outputs.items()
                     if not (root / relative).is_file() or (root / relative).read_bytes() != data]
        for relative in differing:
            print(f'differs: {relative}')
        return 1 if differing else 0
    for relative, data in outputs.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(f'wrote {relative} ({len(data)} bytes)')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

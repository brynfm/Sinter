"""The Pi extension's copies of the guard mod's command check (j363 spec D1): mods/guard/hooks/command.ts, crash.ts
(the failure count, D2) and every file they import, byte for byte, in skills/sessions/skill/pi/sinter-session/guard/ (the extension loads them there;
`pi install-session` ships that folder). The mod sources are the one rule source: edit them, then run
`python skills/sessions/tests/pi_guard_copies.py` to refresh the copies (`--check`: list what differs, write nothing).
test_pi_guard_copies.py fails while any copy differs."""
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / 'mods' / 'guard' / 'hooks'
COPY = ROOT / 'skills' / 'sessions' / 'skill' / 'pi' / 'sinter-session' / 'guard'
ROOTS = ('broadpytest.ts', 'command.ts', 'crash.ts')  # broadpytest.ts, crash.ts: index.ts imports them; command.ts does not
# `import|export [type] {..}|* as x|x[, {..}] from 'x'`, `import 'x'`: the module named, at a line's start.
IMPORT = re.compile(r"""^\s*(?:import|export)\s+(?:type\s+)?(?:(?:\{[^}]*\}|\*(?:\s+as\s+\w+)?|\w+(?:\s*,\s*"""
                    r"""(?:\{[^}]*\}|\*\s+as\s+\w+))?)\s+from\s+)?['"]([^'"]+)['"]""", re.MULTILINE)
LOCAL = re.compile(r'^\./([\w.-]+\.ts)$')


def copy_list() -> list[str]:
    """ROOTS and their imports, followed through: names in SOURCE. A module from outside (not `./x.ts`, not
    `node:`) is refused: the copies run in Pi, which has no mod kit."""
    found: list[str] = []
    todo = list(ROOTS)
    while todo:
        name = todo.pop(0)
        if name in found:
            continue
        found.append(name)
        for module in IMPORT.findall((SOURCE / name).read_text(encoding='utf-8')):
            local = LOCAL.match(module)
            if local:
                todo.append(local.group(1))
            elif not module.startswith('node:'):
                raise ValueError(f'{name} imports {module}: the Pi copies can load only ./*.ts and node: modules')
    return sorted(found)


def problems() -> list[str]:
    """What differs between the copies and the mod sources; empty when they match."""
    wanted = copy_list()
    have = sorted(path.name for path in COPY.glob('*')) if COPY.is_dir() else []
    out = [f'extra copy {name}' for name in have if name not in wanted]
    for name in wanted:
        copy = COPY / name
        if not copy.is_file():
            out.append(f'missing copy {name}')
        elif copy.read_bytes() != (SOURCE / name).read_bytes():
            out.append(f'stale copy {name}')
    return out


def _write(path: Path, data: bytes) -> None:
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.')
    try:
        with os.fdopen(handle, 'wb') as out:
            out.write(data)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def refresh() -> list[str]:
    """Writes every copy from its source, removes copies no source wants; returns what changed."""
    changed = problems()
    wanted = copy_list()
    COPY.mkdir(parents=True, exist_ok=True)
    for path in COPY.glob('*'):
        if path.name not in wanted:
            path.unlink()
    for name in wanted:
        data = (SOURCE / name).read_bytes()
        if not (COPY / name).is_file() or (COPY / name).read_bytes() != data:
            _write(COPY / name, data)
    return changed


if __name__ == '__main__':
    found = problems() if '--check' in sys.argv[1:] else refresh()
    print('\n'.join(found) or 'copies match')
    sys.exit(1 if found and '--check' in sys.argv[1:] else 0)

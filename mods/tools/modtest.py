"""Named test files of a mod, without its others: `python mods/tools/modtest.py mods/coordinator register-tick`.

`claude plugin test` takes a folder only. So it gets a copy of the mod whose other test files are left out. The copy
keeps the mod folder's name: the mod's own paths hold it, and tests look for it."""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

TEST_FILE = re.compile(r'\.test\.tsx?$')
RAN = re.compile(rb'^Ran (\d+) tests? across (\d+) files?\b', re.MULTILINE)


def test_files(mod: Path) -> list[str]:
    return sorted(p.relative_to(mod).as_posix() for p in mod.rglob('*') if p.is_file() and TEST_FILE.search(p.name))


def find(mod: Path, files: Sequence[str], name: str) -> str | None:
    """The test file `name` means: its path in the mod or the repository, its file name, or that without .test.ts."""
    wanted = name.replace('\\', '/')
    inside = wanted.split(f'{mod.name}/', 1)[-1]
    hits = [f for f in files if f == inside or wanted in (Path(f).name, TEST_FILE.sub('', Path(f).name))]
    return hits[0] if len(hits) == 1 else None


def run(mod: Path, names: Sequence[str], claude: Callable[[Path], tuple[int, bytes]]) -> int:
    """`claude` runs a folder's tests: its exit code and output."""
    mod = mod.resolve()
    files = test_files(mod)
    found = {name: find(mod, files, name) for name in names}
    unknown = [name for name, file in found.items() if file is None]
    if unknown:
        print(f'not one test file: {", ".join(unknown)}; {mod.name} has: {", ".join(files)}', file=sys.stderr)
        return 2
    chosen = set(found.values())

    def others(folder: str, entries: list[str]) -> list[str]:
        here = Path(folder).relative_to(mod)
        return [e for e in entries if TEST_FILE.search(e) and (here / e).as_posix() not in chosen]

    with tempfile.TemporaryDirectory(prefix='sinter-modtest-', ignore_cleanup_errors=True) as temp:
        copy = Path(temp) / mod.name
        shutil.copytree(mod, copy, ignore=others)
        code, output = claude(copy)
    print(output.decode('utf-8', 'replace'), flush=True)
    ran = RAN.search(output)
    if code == 0 and (ran is None or int(ran[1]) == 0 or int(ran[2]) != len(chosen)):
        print(f'FAILED: exit 0, yet no count of tests run in {len(chosen)} file(s)', file=sys.stderr)
        return 1
    return code


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Run the named test files of a mod, without its others.')
    parser.add_argument('mod', type=Path)
    parser.add_argument('files', nargs='+')
    args = parser.parse_args(argv)
    program = shutil.which('claude')
    if program is None:
        print('cannot run: claude is not on PATH', file=sys.stderr)
        return 1

    def claude(folder: Path) -> tuple[int, bytes]:
        done = subprocess.run([program, 'plugin', 'test', str(folder)], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout

    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8', errors='replace')
    return run(args.mod, args.files, claude)


if __name__ == '__main__':
    sys.exit(main())

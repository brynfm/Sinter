"""Hand out stand-in-maker.html only when its sha256 matches page.json.

Usage: python hand_out.py [folder]
Folder default: /mnt/user-data/outputs when it exists, else the working folder.
Exit 0: copied and re-hashed. Exit 1: one plain line, nothing left behind.
"""

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

PAGE_NAME = 'stand-in-maker.html'
OUTPUTS_FOLDER = Path('/mnt/user-data/outputs')
VERSION_PATTERN = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')
SHA_PATTERN = re.compile(r'[0-9a-f]{64}')
DAMAGED = ('This copy of the page is damaged or changed. Do not use it. '
           'Take stand-in-maker.html from the pack folder, beside HOW-TO.md.')


def hand_out(skill: Path, folder: Path) -> tuple[int, str]:
    """Copy the page into `folder` when its hash holds; (exit code, the one line to print)."""
    if not folder.is_dir():
        return 1, f'No such folder: {folder}.'
    try:
        facts = json.loads((skill / 'page.json').read_text('utf-8'))
        expected, version = facts['sha256'], facts['version']
        if not (isinstance(expected, str) and SHA_PATTERN.fullmatch(expected)
                and isinstance(version, str) and VERSION_PATTERN.fullmatch(version)):
            return 1, DAMAGED
        page = (skill / PAGE_NAME).read_bytes()
    except (OSError, ValueError, KeyError, TypeError):
        return 1, DAMAGED
    if hashlib.sha256(page).hexdigest() != expected:
        return 1, DAMAGED
    # temp name in the same folder, hashed after writing, then one atomic replace: never a half-written page
    temp_name = None
    try:
        handle, temp_name = tempfile.mkstemp(dir=folder, prefix='.stand-in-maker-', suffix='.tmp')
        with os.fdopen(handle, 'wb') as temp_file:
            temp_file.write(page)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        if hashlib.sha256(Path(temp_name).read_bytes()).hexdigest() != expected:
            Path(temp_name).unlink()
            return 1, DAMAGED
        shutil.copymode(skill / PAGE_NAME, temp_name)  # mkstemp makes it owner-only; a copy keeps the source's mode
        os.replace(temp_name, folder / PAGE_NAME)
        temp_name = None
    except OSError:
        if temp_name is not None:
            try:
                Path(temp_name).unlink()
            except OSError:
                pass
        return 1, f'Could not write {PAGE_NAME} into {folder}.'
    return 0, f'Handed out {PAGE_NAME} ({len(page)} bytes, version {version}). Checked: unchanged.'


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) > 1:
        print('Usage: python hand_out.py [folder]')
        return 1
    if args:
        folder = Path(args[0])
    else:
        folder = OUTPUTS_FOLDER if OUTPUTS_FOLDER.is_dir() else Path.cwd()
    code, line = hand_out(Path(__file__).resolve().parent.parent, folder)
    print(line)
    return code


if __name__ == '__main__':
    sys.exit(main())

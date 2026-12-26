"""Which machine list an install for Codex, Antigravity or Pi reads: Sinter's for this system by name, read from the
clone at each run, so an update brings its changes; or the user's own copy."""
import hashlib
import os
from dataclasses import replace
from pathlib import Path

from sinterlib import codex, process
from sinterlib.config import LOCAL, TOOL_LISTS, Refusal, local_list, posix
from sinterlib.harness import TOOL_NAMES
from sinterlib.own_command import sinter_command

SYSTEMS = {'win32': 'windows', 'darwin': 'macos', 'linux': 'linux'}
GIT_TIMEOUT_SECONDS = 30
NO_LIST = ('Sinter has no {label} list for this system ({platform}): write your own and name it: '
           '{command}. Nothing was written.')
NOW_BY_NAME = ("Machine list: Sinter's own ({name}) from now on, so an update brings its changes. Your copy was "
               'the same.')
KEPT = ("Machine list: your own copy, {path}, stays in use; an update does not change it. For Sinter's list instead, "
        'add --machine {name}.')


def default_name(tool: str) -> str | None:
    """`<tool>-<system>`; None on a system without a list."""
    system = SYSTEMS.get(codex._platform())
    return f'{tool}-{system}' if system else None


def flags(tool: str, machine: str | None, name: str) -> list[str]:
    """The list as `Write it:` repeats it. `machine`: what was typed, kept (the record may still say another); else none
    where a bare install reads `name` anyway."""
    return [] if not machine and name in (LOCAL, default_name(tool)) else [f'--machine {name}']


def _shipped_once(sinter: Path, tool: str, data: bytes) -> bool:
    """`data` is one of Sinter's lists for `tool` as shipped now or in any commit (by git's own content id)."""
    data = data.replace(b'\r\n', b'\n')
    if any(path.read_bytes().replace(b'\r\n', b'\n') == data for path in (sinter / TOOL_LISTS[tool]).glob('machine-*.json')):
        return True
    content_id = hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()
    ran = process.run_git(sinter, 'log', '--format=', '--raw', '--no-abbrev', '--no-renames', '--',
                          f'{TOOL_LISTS[tool]}/machine-*.json', timeout=GIT_TIMEOUT_SECONDS, env=os.environ)
    return ran is not None and ran.code == 0 and content_id in ran.out


def settle(sinter: Path, tool: str, record, data: Path, machine: str | None, machine_file) -> tuple:
    """(record, plan lines): the record naming the list this install of `tool` reads. `machine`, `machine_file`: the flags."""
    name = default_name(tool)
    if machine_file is not None:  # from Sinter's list to the user's own
        return (replace(record, machine=LOCAL) if name and record.machine == name else record), []
    if not record.machine:
        if not machine and name is None:
            raise Refusal(NO_LIST.format(label=TOOL_NAMES[tool], platform=codex._platform(),
                                         command=sinter_command(f'install --harness {tool} --machine-file PATH')))
        return replace(record, machine=machine or name), []
    if machine and machine == name:
        return replace(record, machine=name), []
    copy = local_list(data)
    if record.machine != LOCAL or name is None or machine or not copy.is_file():
        return record, []
    if _shipped_once(sinter, tool, copy.read_bytes()):
        return replace(record, machine=name), [NOW_BY_NAME.format(name=name)]
    return record, [KEPT.format(path=posix(copy), name=name)]

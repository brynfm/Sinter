"""VS Code extensions (j293): those a machine needs (`vscode_extensions` in machines/<name>.json) against VS Code's own
list of installed ones. `install` shows the step; `--apply` installs what is missing (a marketplace id through
`code --install-extension`, CIDE's own through the board's installer) and updates CIDE's own when CIDE's is newer. One
installed but not needed is listed and removed only when the user names it (`--remove-extension ID`): another project
of theirs may use it. A machine with no list has no step."""
import importlib.util
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from cidelib.config import Refusal, posix, read_json
from cidelib.process import which_outside_start

INSTALL, UPDATE, EXTRA = 'install', 'update', 'extra'
INSTALLER = 'mods/vscode-board/install.py'
OWN = {'cide.claude-board': ('mods/vscode-board', 'board'), 'cide.cide-look': ('mods/cide-look', 'look')}
LIST_FOLDERS = ('.vscode', '.vscode-server')  # VS Code's own, then a remote host's (VS Code Remote): first found
INSTALL_TIMEOUT_SECONDS = 600  # CIDE's own: builds its .vsix, then installs it
MARKETPLACE_TIMEOUT_SECONDS = 120  # a marketplace id: blocked egress must not hold an unattended install (j48 2b)
# A remote host's install: the look is a ui extension and its fonts are the system's, so both go on the computer that
# draws the window (CIDE j397: installed only on the host, the theme never showed). Said by install and --apply.
LOOK_ELSEWHERE = ('This is a remote host (VS Code Remote): the look (CIDE, JetBrains Mono) goes on the computer '
                  'whose VS Code window you look at. There, in its CIDE clone: python mods/vscode-board/install.py '
                  '--part look, then Developer: Reload Window; the look sets itself once.')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


@dataclass(frozen=True)
class Step:
    id: str
    action: str
    why: str = ''


@dataclass(frozen=True)
class Extensions:
    needed: tuple
    found: Path | None  # VS Code's list of installed extensions; None: none here
    steps: tuple


def _installed(home: Path) -> tuple:
    """VS Code's list and its {id: version}; (None, {}) when there is no list here."""
    for folder in LIST_FOLDERS:
        path = home / folder / 'extensions' / 'extensions.json'
        if path.is_file():
            data = read_json(path, "VS Code's list of installed extensions")
            entries = data if isinstance(data, list) else []
            return path, {entry['identifier']['id']: str(entry.get('version', '')) for entry in entries
                          if isinstance(entry, dict) and isinstance(entry.get('identifier'), dict)
                          and isinstance(entry['identifier'].get('id'), str)}
    return None, {}


def _version(text: str) -> tuple:
    """'0.10.0' -> (0, 10, 0); a part's leading digits only ('2-beta' -> 2)."""
    parts = []
    for piece in text.split('.'):
        digits = piece[:len(piece) - len(piece.lstrip('0123456789'))]
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _own_version(ctx, key: str) -> str | None:
    path = ctx.cide / OWN[key][0] / 'package.json'
    return str(read_json(path, f'{posix(path)}').get('version', '')) if path.is_file() else None


def plan(ctx) -> Extensions | None:
    needed = ctx.machine.get('vscode_extensions')
    if needed is None:
        return None
    if not isinstance(needed, list) or not all(isinstance(name, str) and name for name in needed):
        raise Refusal(f'"vscode_extensions" in machines/{ctx.machine_name}.json must be a list of extension ids.')
    found, live = _installed(Path(ctx.values['home']))
    if found is None:
        return Extensions(tuple(needed), None, ())
    here = {name.lower(): version for name, version in live.items()}
    steps = []
    for name in needed:
        key = name.lower()
        if key not in here:
            steps.append(Step(name, INSTALL))
        elif key in OWN and (cide := _own_version(ctx, key)) and _version(cide) > _version(here[key]):
            steps.append(Step(name, UPDATE, f'{here[key]} here; CIDE has {cide}'))
    wanted = {name.lower() for name in needed}
    steps += [Step(name, EXTRA) for name in sorted(live, key=str.lower) if name.lower() not in wanted]
    return Extensions(tuple(needed), found, tuple(steps))


def _remote(ctx, extensions: Extensions) -> bool:
    """A remote host: its machine list says `"remote": true`, or the only VS Code list here is VS Code Server's."""
    return ctx.machine.get('remote') is True or (
        extensions.found is not None and extensions.found.parent.parent.name == LIST_FOLDERS[1])


def pending(extensions: Extensions | None) -> bool:
    return extensions is not None and any(step.action in (INSTALL, UPDATE) for step in extensions.steps)


def format_lines(ctx, extensions: Extensions | None) -> list:
    if extensions is None:
        return []
    look = [f'  look     {LOOK_ELSEWHERE}'] if _remote(ctx, extensions) else []
    if extensions.found is None:
        return [f'  VS Code: no list of installed extensions here ({" or ".join(LIST_FOLDERS)}/extensions under '
                f'{posix(ctx.values["home"])}); skipped.'] + look
    lines = []
    for step in extensions.steps:
        if step.action == EXTRA:
            lines.append(f'  extra    VS Code {step.id}: not needed here; remove it on your yes: --apply '
                         f'--remove-extension {step.id}')
        else:
            lines.append(f'  {step.action:<8} VS Code {step.id}' + (f' ({step.why})' if step.why else ''))
    to_do = sum(1 for step in extensions.steps if step.action in (INSTALL, UPDATE))
    lines.append(f'  same     {len(extensions.needed) - to_do} of {len(extensions.needed)} VS Code extensions needed '
                 f'here')
    return lines + look


def check_removals(extensions: Extensions | None, remove: list):
    """Refuse a --remove-extension that names no extra: before anything is written."""
    extras = {step.id.lower() for step in extensions.steps if step.action == EXTRA} if extensions else set()
    wrong = [name for name in remove if name.lower() not in extras]
    if wrong:
        raise Refusal('Not an extra VS Code extension here: ' + ', '.join(wrong) + '. Nothing was written.')


def run_command(command: list, timeout: int = INSTALL_TIMEOUT_SECONDS) -> int:
    try:
        return subprocess.run(command, capture_output=True, timeout=timeout,
                              creationflags=NO_WINDOW).returncode
    except (OSError, subprocess.SubprocessError):
        return -1


def code_command(ctx) -> str | None:
    """VS Code's command line: the board installer's search (PATH, then where VS Code installs it)."""
    installer = ctx.cide / INSTALLER
    if not installer.is_file():
        return which_outside_start('code')
    spec = importlib.util.spec_from_file_location('cide_vscode_installer', installer)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.find_code(sys.platform)


def apply(ctx, extensions: Extensions | None, remove: list) -> tuple:
    """Install, update, and remove what the user named. Lines to print, and False only when CIDE's own extension or a
    named --remove-extension failed (j48 spec 2a-b: no command line, or a marketplace one that would not install, is a
    line and install carries on)."""
    if extensions is None or extensions.found is None:
        return [], True
    names = {name.lower() for name in remove}
    adding = [step for step in extensions.steps if step.action in (INSTALL, UPDATE)]
    removing = [step for step in extensions.steps if step.action == EXTRA and step.id.lower() in names]
    if not adding and not removing:
        return [], True
    code = code_command(ctx)
    if code is None:
        return ["VS Code's command line (`code`) was not found; run these where it is: " + '; '.join(
            [f'code --install-extension {step.id}' for step in adding if step.id.lower() not in OWN]
            + [f'python {INSTALLER} --part {OWN[step.id.lower()][1]}' for step in adding if step.id.lower() in OWN]
            + [f'code --uninstall-extension {step.id}' for step in removing])], True
    lines, ok = [], True
    for step in adding:
        own = OWN.get(step.id.lower())
        if own:
            command = ctx.values['python'].split() + [str(ctx.cide / INSTALLER), '--part', own[1], '--code', code]
            result = run_command(command, INSTALL_TIMEOUT_SECONDS)
            ok = ok and result == 0
            lines.append(f'Installed VS Code {step.id}' if result == 0 else
                         f'VS Code could not install {step.id} (exit {result}).')
        else:
            result = run_command([code, '--install-extension', step.id], MARKETPLACE_TIMEOUT_SECONDS)
            lines.append(f'Installed VS Code {step.id}' if result == 0 else
                         f'Could not install {step.id} in VS Code: install it there by hand (CIDE carries on).')
    for step in removing:
        result = run_command([code, '--uninstall-extension', step.id])
        ok = ok and result == 0
        lines.append(f'Removed VS Code {step.id}' if result == 0 else
                     f'VS Code could not remove {step.id} (exit {result}).')
    lines.append('Reload each VS Code window to start or stop them.')
    if adding and _remote(ctx, extensions):
        lines.append(LOOK_ELSEWHERE)
    return lines, ok

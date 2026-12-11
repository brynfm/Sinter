"""Install of the privacy git hooks (j277 T6; spec D7): marked shims `pre-commit`, `commit-msg`, `pre-push`, each running
privacy_hooks.py with the Python that installed it (both paths baked, sh-quoted: spaces and quotes work). Where git
runs hooks from (`git rev-parse --git-path hooks`):
- git's own folder: the shim is the hook. A foreign hook there is never overwritten: after yes it gains a chain block
  running the shim kept in `<git common dir>/sinter-hooks/<name>` (shim gone -> that hook fails: closed).
- a folder in the work tree (husky, `.githooks`; may be tracked): shim in `<git common dir>/sinter-hooks/<name>`; after
  yes the hook gains one path-free guarded line: a clone without the shim commits as before (I7).
Every write: the file's bytes still as planned (else refused), temp + replace. privacy_hooks re-exports these names;
mode autonomous (sessions_claude_md) installs pre-push through them. Stdlib only: never a sessions module."""
from __future__ import annotations

import contextlib
import difflib
import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

HOOKS = ('pre-commit', 'commit-msg', 'pre-push')
MARKER = '# sinter privacy-hook'  # line 2 of our shim: install rewrites it, uninstall removes it
OLD_MARKER = '# sinter prepush-scan'  # mode autonomous's pre-push hook before j277: read as ours
HOOKS_PY = Path(__file__).with_name('privacy_hooks.py')
SHIM_FOLDER = 'sinter-hooks'  # in the git common dir: shared by worktrees, outside the work tree
GUARDED_LINE = ('h="$(git rev-parse --git-common-dir)/sinter-hooks/{name}"; if [ -x "$h" ]; then "$h" "$@" || exit $?; '
                'fi')
CHAIN_LINE = '"$(git rev-parse --git-common-dir)/sinter-hooks/{name}" "$@" || exit $?'
GUARD_NOTE = "# sinter privacy-hook guard: runs this clone's privacy hook when it has one; a clone without it passes"
CHAIN_NOTE = '# sinter privacy-hook chain: the privacy hook runs first; uninstall removes these lines'
CHANGED = 'changed under me, run again'
FIX = 'install the hooks again: sessions.py privacy on (an autonomous project: switch mode autonomous again)'
NO_GIT = 'git cannot say where this repository runs its hooks (not a git repository, or git missing)'
SHELLS = frozenset({'sh', 'bash', 'dash', 'zsh', 'ksh', 'ash'})
ASKED = frozenset({'chain', 'tracked-line'})
DONE = {'write': 'wrote', 'chain': 'chained the privacy hook into', 'tracked-line': 'added the guarded line to',
        'edit': 'took the privacy lines out of'}
BAKED = re.compile(r"^(py|hooks)='((?:[^']|'\\'')*)'$", re.MULTILINE)
_UNREADABLE = object()


class HooksRefused(Exception):
    """The hooks cannot be installed as asked; the message says why and the fix."""


class NotShell(HooksRefused):
    """A foreign hook in another language: no line of ours can go in it."""


@dataclass(frozen=True)
class Change:
    """One planned file write; `before` = the bytes planned over (None = no file)."""
    path: Path
    kind: Literal['write', 'chain', 'tracked-line', 'edit']
    before: bytes | None
    after: bytes


@dataclass(frozen=True)
class Place:
    hooks: Path  # the folder git runs hooks from
    shims: Path  # <git common dir>/sinter-hooks
    in_tree: bool  # hooks folder inside the work tree (husky, .githooks)


def sh_quoted(text: str) -> str:
    """Single-quoted for sh: `$`, backticks and `"` stay literal; a `'` becomes `'\\''`."""
    return "'" + text.replace("'", "'\\''") + "'"


def shim_text(name: str, python: str, hooks_py: Path) -> str:
    """The hook git runs (or the chain/guarded line runs): the baked Python on the baked privacy_hooks.py."""
    return (f'#!/bin/sh\n{MARKER}\n'
            f"# Sinter's {name} hook (privacy hooks; an autonomous project's push scan); each install rewrites it.\n"
            f'py={sh_quoted(Path(python).as_posix())}\nhooks={sh_quoted(Path(hooks_py).as_posix())}\n'
            'if [ ! -f "$py" ] || [ ! -f "$hooks" ]; then\n'
            f'  echo "sinter {name}: refused, $py or $hooks is missing (Python or Sinter moved). Fix: {FIX}" >&2\n'
            '  exit 2\nfi\n'
            f'exec "$py" "$hooks" {name} "$@"\n')


def guard_block(name: str) -> str:
    return '\n'.join(_block(GUARD_NOTE, GUARDED_LINE.format(name=name), name))


def chain_block(name: str) -> str:
    return '\n'.join(_block(CHAIN_NOTE, CHAIN_LINE.format(name=name), name))


def _block(note: str, line: str, name: str) -> list[str]:
    """pre-push: git's ref lines read once, fed to ours, then fed again to the rest of the hook (git-lfs reads them).
    Unindented: a heredoc's closing word starts its line."""
    if name != 'pre-push':
        return [note, line]
    replay = ['exec 0<<SINTER_REFS', '$sinter_refs', 'SINTER_REFS']
    return [note, 'sinter_refs=$(cat)', *replay, line, *replay]


def is_ours(data: bytes | None) -> bool:
    """Our shim (line 2 the marker, old marker too); a hook holding only our chain or guarded line is not."""
    if data is None:
        return False
    lines = data.decode('utf-8', 'replace').splitlines()
    return len(lines) > 1 and lines[1].strip() in (MARKER, OLD_MARKER)


def baked(data: bytes) -> dict[str, str]:
    """The shim's baked paths: `py`, `hooks` (an older hook has none)."""
    return {key: value.replace("'\\''", "'") for key, value in BAKED.findall(data.decode('utf-8', 'replace'))}


def place_of(root: Path) -> Place:
    """Where git runs this repo's hooks from, and whether that folder is in the work tree."""
    found = _rev_parse(root, '--is-bare-repository', '--git-path', 'hooks', '--git-common-dir', '--absolute-git-dir')
    if found is None or len(found) != 4:
        raise HooksRefused(NO_GIT)
    bare, hooks, common, git_dir = found
    hooks_path, common_path = (root / hooks).resolve(), (root / common).resolve()
    top = _rev_parse(root, '--show-toplevel') if bare == 'false' else None
    in_tree = top is not None and hooks_path.is_relative_to(Path(top[0]).resolve()) and not any(
        hooks_path.is_relative_to(inside) for inside in (common_path, Path(git_dir).resolve()))
    return Place(hooks_path, common_path / SHIM_FOLDER, in_tree)


def _rev_parse(root: Path, *args: str) -> list[str] | None:
    try:
        done = subprocess.run(['git', 'rev-parse', *args], cwd=root, capture_output=True)
    except OSError:
        return None
    lines = done.stdout.decode('utf-8', 'surrogateescape').splitlines()
    return lines if done.returncode == 0 and lines else None


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise HooksRefused(f'{path} cannot be read ({type(error).__name__}): fix it, then run again') from error


def install_plan(root: Path, hooks: Iterable[str] = HOOKS, python: str | None = None,
                 hooks_py: Path = HOOKS_PY) -> list[Change]:
    """The writes that make `hooks` run ours; [] when they already do. HooksRefused: git cannot say, Python or
    privacy_hooks.py missing, a foreign hook that is not a sh script."""
    python = sys.executable if python is None else python
    if not python or not Path(python).is_file():
        raise HooksRefused(f'the Python to bake ({python or "none"}) is missing: run the install with an installed Python')
    if not Path(hooks_py).is_file():
        raise HooksRefused(f'{hooks_py} is missing: install Sinter again (sinter.py install), then run again')
    place, changes = place_of(root), []
    for name in hooks:
        hook, current = place.hooks / name, _read(place.hooks / name)
        shim = shim_text(name, python, hooks_py).encode('utf-8')
        if not place.in_tree and (current is None or is_ours(current)):
            changes += _write(hook, current, shim)
            continue
        side = place.shims / name
        changes += _write(side, _read(side), shim)
        if not place.in_tree:  # a foreign hook in git's own folder
            if current is not None and CHAIN_LINE.format(name=name).encode() not in current:
                changes.append(Change(hook, 'chain', current, _inserted(hook, current, chain_block(name))))
        elif current is None:
            changes.append(Change(hook, 'tracked-line', None, f'#!/bin/sh\n{guard_block(name)}\n'.encode('utf-8')))
        elif is_ours(current):  # our full shim in the work tree (pre-j277 autonomous) held home paths
            changes.append(Change(hook, 'write', current, f'#!/bin/sh\n{guard_block(name)}\n'.encode('utf-8')))
        elif GUARDED_LINE.format(name=name).encode() not in current:
            changes.append(Change(hook, 'tracked-line', current, _inserted(hook, current, guard_block(name))))
    return changes


def _write(path: Path, current: bytes | None, data: bytes) -> list[Change]:
    if current == data:
        return []
    if current is not None and not is_ours(current):
        raise HooksRefused(f'{path} is not ours: move it away, then run again')
    return [Change(path, 'write', current, data)]


def _inserted(hook: Path, data: bytes, block: str) -> bytes:
    """`block` right after the shebang (no shebang: git runs it with sh, block on top). Refused for another language."""
    first, newline, rest = data.partition(b'\n')
    if not first.startswith(b'#!'):
        return block.encode('utf-8') + b'\n' + data
    words = first[2:].decode('utf-8', 'replace').split()
    program = words[0].rsplit('/', 1)[-1] if words else 'sh'
    if program == 'env':
        program = next((word for word in words[1:] if not word.startswith('-')), '')
    if program not in SHELLS:
        raise NotShell(f'{hook} is not a sh script (it runs {program or "nothing"}): Sinter cannot add its lines; '
                           f'make it run the privacy hook first by hand ({CHAIN_LINE.format(name=hook.name)})')
    return first + (newline or b'\n') + block.encode('utf-8') + b'\n' + rest


def diff_text(change: Change) -> str:
    """The change as a unified diff, for the yes question."""
    before = (change.before or b'').decode('utf-8', 'replace').splitlines(keepends=True)
    after = change.after.decode('utf-8', 'replace').splitlines(keepends=True)
    return ''.join(difflib.unified_diff(before, after, str(change.path), str(change.path)))


def _current(path: Path) -> object:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        return _UNREADABLE  # equals no plan: refused


def apply_changes(changes: list[Change], yes: Callable[[Change], bool]) -> list[str]:
    """Each change, one line said. Any file no longer as planned -> nothing written ("changed under me"). `chain` and
    `tracked-line` only after `yes`; each file checked again right before its temp + replace."""
    stale = [change for change in changes if _current(change.path) != change.before]
    if stale:
        return [f'{change.path}: {CHANGED}' for change in stale]
    said = []
    for change in changes:
        if change.kind in ASKED and not yes(change):
            said.append(f'{change.path}: kept as it was ({change.kind} not confirmed)')
            continue
        if _current(change.path) != change.before:
            said.append(f'{change.path}: {CHANGED}')
            continue
        _replace(change.path, change.after, executable=change.before is None or change.kind == 'write')
        said.append(f'{DONE[change.kind]} {change.path}')
    return said


def _replace(path: Path, data: bytes, executable: bool) -> None:
    """Temp file beside, then replace: never a half-written hook. A foreign hook keeps its mode bits."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = 0o755 if executable else stat.S_IMODE(path.stat().st_mode)
    temp = path.with_name(f'.{path.name}.sinter-{os.getpid()}.tmp')
    try:
        temp.write_bytes(data)
        if sys.platform != 'win32':
            temp.chmod(mode)
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise


def install(root: Path, yes: Callable[[Change], bool], hooks: Iterable[str] = HOOKS, python: str | None = None,
            hooks_py: Path = HOOKS_PY) -> list[str]:
    return apply_changes(install_plan(root, hooks, python, hooks_py), yes)


def uninstall(root: Path, hooks: Iterable[str] = HOOKS) -> list[str]:
    """Ours only: our shims go, our chain block leaves a foreign hook. A guarded line in a work-tree hook stays (it
    passes without the shim; the folder may be shared)."""
    place, said = place_of(root), []
    for name in hooks:
        hook = place.hooks / name
        current = _read(hook)
        block = chain_block(name).encode('utf-8') + b'\n'
        if is_ours(current):
            said.append(_remove(hook, current))
        elif current is not None and block in current:
            said += apply_changes([Change(hook, 'edit', current, current.replace(block, b'', 1))], lambda change: True)
        elif current is not None and GUARDED_LINE.format(name=name).encode() in current:
            said.append(f'kept {hook}: its guarded line passes without the shim (take it out by hand if wanted)')
        side = place.shims / name
        shim = _read(side)
        if is_ours(shim):
            said.append(_remove(side, shim))
    return said


def _remove(path: Path, before: bytes | None) -> str:
    if _current(path) != before:
        return f'{path}: {CHANGED}'
    path.unlink()
    return f'removed {path}'


def hook_state(root: Path, name: str) -> Literal['ours', 'foreign', 'absent']:
    """`ours`: git runs our shim for `name`, as the hook or through our chain or guarded line. HooksRefused: git
    cannot say where hooks live."""
    place = place_of(root)
    try:
        current = _read(place.hooks / name)
        if current is None:
            return 'absent'
        return 'ours' if is_ours(current) or (_runs_shim(current, name) and is_ours(_read(place.shims / name))) \
            else 'foreign'
    except HooksRefused:
        return 'foreign'


def _runs_shim(data: bytes, name: str) -> bool:
    return any(line.format(name=name).encode() in data for line in (GUARDED_LINE, CHAIN_LINE))


def hooks_active(root: Path, hooks: Iterable[str] = HOOKS) -> tuple[bool, str]:
    """(True, 'hooks active') when git runs each hook's shim and the shim's baked Python and privacy_hooks.py exist;
    else False and the first problem with its fix (spec D8 (1))."""
    try:
        place = place_of(root)
        for name in hooks:
            problem = _inactive(place, name)
            if problem:
                return False, f'{name}: {problem}; fix: {FIX}'
    except HooksRefused as refused:
        return False, str(refused)
    return True, 'hooks active'


def _inactive(place: Place, name: str) -> str | None:
    path = place.hooks / name
    data = _read(path)
    if data is None:
        return f'no hook at {path}'
    if not is_ours(data):
        if not _runs_shim(data, name):
            return f'{path} is not ours and does not run ours'
        path = place.shims / name
        data = _read(path)
        if data is None or not is_ours(data):
            return f'no shim at {path}'
    if sys.platform != 'win32' and not os.access(path, os.X_OK):
        return f'{path} is not executable'
    paths = baked(data)
    if set(paths) != {'py', 'hooks'}:
        return f'{path} is an older hook'
    missing = [value for value in (paths['py'], paths['hooks']) if not Path(value).is_file()]
    return f'{missing[0]} is missing' if missing else None

"""Install of the privacy git hooks (j277 T6; spec D7): marked shims `pre-commit`, `commit-msg`, `pre-push`, each running
privacy_hooks.py with the Python that installed it (both paths baked, sh-quoted: spaces and quotes work). Sinter's
folder can move; the launcher stays, so where it leads to this install's file it is baked too, for when that file is
gone. Where git runs hooks from (`git rev-parse --git-path hooks`):
- git's own folder: the shim is the hook. A foreign hook there is never overwritten: after yes it gains a chain block
  running the shim kept in `<git common dir>/sinter-hooks/<name>` (shim gone -> that hook fails: closed).
- a folder in the work tree (husky, `.githooks`; may be tracked): shim in `<git common dir>/sinter-hooks/<name>`; after
  yes the hook gains one path-free guarded line: a clone without the shim commits as before (I7). husky v9 (git runs
  its generated `.husky/_`): the line goes in the tracked `.husky/<name>` its stubs run.
- a folder outside both (a global core.hooksPath: other repos run it too): refused, nothing written there; the guarded
  lines are printed to add by hand, then the install writes this repo's shims only.
A hook that is a symlink is never written through or over: refused, lines printed (NotShell).
Every write: the file's bytes still as planned (else refused), temp + replace. privacy_hooks re-exports these names;
mode autonomous (sessions_claude_md) installs pre-push through them. Stdlib only: never a sessions module."""
from __future__ import annotations

import contextlib
import difflib
import os
import re
import runpy
import stat
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

HOOKS = ('pre-commit', 'commit-msg', 'pre-push')
MARKER = '# sinter privacy-hook'  # line 2 of our shim: install rewrites it, uninstall removes it
OLD_MARKER = '# sinter prepush-scan'  # mode autonomous's pre-push hook before j277: read as ours
HOOKS_PY = Path(__file__).with_name('privacy_hooks.py')
LAUNCHER = '.agents/sinter/run.py'  # under home (harness/launcher/run.py): finds Sinter's folder at each run
LAUNCHED = 'sessions/privacy_hooks.py'  # what the shim asks it for
CLAUDE_HOOKS = '.claude/skills/sessions/privacy_hooks.py'  # under home: Claude Code's install writes no launcher
RENEW = 'renew'  # privacy_hooks.py's own word beside git's hook names
SHIM_FOLDER = 'sinter-hooks'  # in the git common dir: shared by worktrees, outside the work tree
GUARDED_LINE = ('h="$(git rev-parse --git-common-dir)/sinter-hooks/{name}"; if [ -x "$h" ]; then "$h" "$@" || exit $?; '
                'fi')
CHAIN_LINE = '"$(git rev-parse --git-common-dir)/sinter-hooks/{name}" "$@" || exit $?'
GUARD_NOTE = "# sinter privacy-hook guard: runs this clone's privacy hook when it has one; a clone without it passes"
CHAIN_NOTE = '# sinter privacy-hook chain: the privacy hook runs first; uninstall removes these lines'
CHANGED = 'changed under me, run again'
FIX = 'install the hooks again: sessions.py privacy on (an autonomous project: switch mode autonomous again)'
# The shim's way out once Sinter is gone for good (FIX needs Sinter; final-a M3).
GONE = 'or, Sinter removed for good: delete this hook ($0) and the sinter lines that run it'
NO_GIT = 'git cannot say where this repository runs its hooks (not a git repository, or git missing)'
SHARED = 'hooks folder {hooks} is shared by other repos'
SHELLS = frozenset({'sh', 'bash', 'dash', 'zsh', 'ksh', 'ash'})
ASKED = frozenset({'chain', 'tracked-line'})
DONE = {'write': 'wrote', 'chain': 'chained the privacy hook into', 'tracked-line': 'added the guarded line to',
        'edit': 'took the privacy lines out of', 'file': 'wrote'}
BAKED = re.compile(r"^(py|hooks|run)='((?:[^']|'\\'')*)'$", re.MULTILINE)
NOT_EXECUTABLE = ' is not executable'
_UNREADABLE = object()


class HooksRefused(Exception):
    """The hooks cannot be installed as asked; the message says why and the fix."""


class NotShell(HooksRefused):
    """A foreign hook no line of ours can go in (another language, a symlink): the person adds the lines by hand."""


class SharedHooks(HooksRefused):
    """The hooks folder is outside this repo: other repos run it too, so nothing is written there."""


@dataclass(frozen=True)
class Change:
    """One planned file write; `before` = the bytes planned over (None = no file). `file` = a plain file (privacy
    mark: config, .gitignore, settings): never made executable."""
    path: Path
    kind: Literal['write', 'chain', 'tracked-line', 'edit', 'file']
    before: bytes | None
    after: bytes


@dataclass(frozen=True)
class Place:
    hooks: Path  # the folder git runs hooks from
    scripts: Path  # the folder whose `<name>` takes our shim or line: `hooks`, or husky v9's `.husky` (hooks = `.husky/_`)
    shims: Path  # <git common dir>/sinter-hooks
    in_tree: bool  # hooks folder inside the work tree (husky, .githooks)
    shared: bool  # hooks folder outside the work tree and the git dir: other repos run it too

    @property
    def guarded(self) -> bool:
        """The hooks take the guarded line (a repo or clone without the shim passes), never the shim or a chain."""
        return self.in_tree or self.shared


def sh_quoted(text: str) -> str:
    """Single-quoted for sh: `$`, backticks and `"` stay literal; a `'` becomes `'\\''`."""
    return "'" + text.replace("'", "'\\''") + "'"


def launched(launcher: Path, env: Mapping[str, str]) -> Path | None:
    """The privacy_hooks.py that `launcher` runs in `env`, asked of the launcher itself: a copy of its rule could
    differ. None: gone, damaged, or it refuses (no install, several)."""
    try:
        return runpy.run_path(str(launcher))['script_path'](LAUNCHED, dict(env))
    except (Exception, SystemExit):  # a damaged one may end itself
        return None


def _launcher_for(hooks_py: Path) -> Path | None:
    """The launcher where it leads to `hooks_py` itself, else None: never for a clone's or a test's file. Asked without
    CLAUDE_CONFIG_DIR: a commit from a terminal that lacks it must find the same."""
    launcher = Path.home() / LAUNCHER
    found = launched(launcher, {})
    return launcher if found is not None and _same_file(found, hooks_py) else None


def _same_file(one: Path, other: Path) -> bool:
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def _python_name() -> str:
    return 'python' if sys.platform == 'win32' else 'python3'


def renew_command() -> str:
    """As a person can paste it in any project; `$HOME` stays as it is, so it holds no home path."""
    return f'{_python_name()} "$HOME/{LAUNCHER}" {LAUNCHED} {RENEW}'


def shim_text(name: str, python: str, hooks_py: Path) -> str:
    """The hook git runs (or the chain/guarded line runs): the baked Python on the baked privacy_hooks.py, or, that file
    gone, on the launcher where one leads to it now."""
    launcher = _launcher_for(hooks_py)
    head = (f'#!/bin/sh\n{MARKER}\n'
            f"# Sinter's {name} hook (privacy hooks; an autonomous project's push scan); each install rewrites it.\n"
            f'py={sh_quoted(Path(python).as_posix())}\nhooks={sh_quoted(Path(hooks_py).as_posix())}\n')
    if launcher is not None:
        return f'{head}run={sh_quoted(launcher.as_posix())}\n{_either(name)}'
    return (f'{head}if [ ! -f "$py" ] || [ ! -f "$hooks" ]; then\n'
            f'  echo "sinter {name}: refused, $py or $hooks is missing (Python or Sinter moved). Fix: {FIX}; {GONE}" >&2\n'
            '  exit 2\nfi\n'
            f'exec "$py" "$hooks" {name} "$@"\n')


def _either(name: str) -> str:
    """The baked file first: the launcher follows CLAUDE_CONFIG_DIR, so in another account's session it would run that
    account's scan, which may be older. An empty file (a power cut, a full disk) would end with 0: refused, and an
    empty baked one never goes to the launcher, which would lead back to it. The refusal names the one command that
    works with the files that are there."""
    claude = (Path.home() / CLAUDE_HOOKS).as_posix()
    python = _python_name()
    return (f'claude={sh_quoted(claude)}\n'
            f'if [ -f "$py" ] && [ -s "$hooks" ]; then exec "$py" "$hooks" {name} "$@"; fi\n'
            'if [ -f "$py" ] && [ ! -e "$hooks" ] && [ -s "$run" ]; then\n'
            f'  exec "$py" "$run" {LAUNCHED} {name} "$@"\nfi\n'
            'if [ -f "$py" ]; then gone="Sinter ($hooks)"; else gone="Python ($py)"; fi\n'
            'if [ -s "$hooks" ]; then script="\\"$hooks\\""\n'
            'elif [ -e "$hooks" ]; then script=\n'
            f'elif [ -s "$run" ]; then script="\\"$run\\" {LAUNCHED}"\n'
            'elif [ -s "$claude" ]; then script="\\"$claude\\""\n'
            'else script=; fi\n'
            f'if [ -n "$script" ]; then fix="Run this in the project\'s folder: {python} $script {RENEW}"\n'
            'else fix="Install Sinter again, then try once more"; fi\n'
            f'echo "sinter {name}: refused, $gone is missing or empty. $fix; {GONE}" >&2\nexit 2\n')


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
    """The shim's baked paths: `py`, `hooks`, and `run` where it knows the launcher (an older hook has none)."""
    return {key: value.replace("'\\''", "'") for key, value in BAKED.findall(data.decode('utf-8', 'replace'))}


def place_of(root: Path) -> Place:
    """Where git runs this repo's hooks from: its git dir, its work tree, or a folder shared with other repos."""
    found = _rev_parse(root, '--is-bare-repository', '--git-path', 'hooks', '--git-common-dir', '--absolute-git-dir')
    if found is None or len(found) != 4:
        raise HooksRefused(NO_GIT)
    bare, hooks, common, git_dir = found
    hooks_path, common_path = (root / hooks).resolve(), (root / common).resolve()
    shims = common_path / SHIM_FOLDER
    if os.path.normcase(shims.resolve()) != os.path.normcase(shims):
        raise HooksRefused(f'{shims} is a link: Sinter keeps its hooks in a folder of its own there. Remove the link, '
                           'then run again')
    top = _rev_parse(root, '--show-toplevel') if bare == 'false' else None
    in_git = any(hooks_path.is_relative_to(inside) for inside in (common_path, Path(git_dir).resolve()))
    in_tree = not in_git and top is not None and hooks_path.is_relative_to(Path(top[0]).resolve())
    husky = in_tree and hooks_path.name == '_' and ((hooks_path / 'h').is_file() or hooks_path.parent.name == '.husky')
    return Place(hooks_path, hooks_path.parent if husky else hooks_path, shims, in_tree,
                 shared=not in_git and not in_tree)


def _rev_parse(root: Path, *args: str) -> list[str] | None:
    # Never by git_start: it points core.hooksPath at nothing, and `--git-path hooks` answers that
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
    place, changes, by_hand = place_of(root), [], []
    for name in hooks:
        hook, side = place.scripts / name, place.shims / name
        current, shim = _read(hook), shim_text(name, python, hooks_py).encode('utf-8')
        if place.shared and not _holds(current, GUARDED_LINE, name):  # a folder other repos run: nothing written
            by_hand.append(name)
            continue
        if not place.guarded and (current is None or is_ours(current)):
            hook_changes = _write(hook, current, shim)
        else:
            changes += _write(side, _read(side), shim)
            hook_changes = [] if place.shared else _hook_lines(place, hook, name, current)
        if hook_changes and hook.is_symlink():  # a replace would drop the link; through it edits a tracked script
            raise NotShell(f'{hook} is a link: Sinter writes neither through it nor over it. {_by_hand(place, name)}')
        changes += hook_changes
    if by_hand:
        raise SharedHooks('\n'.join([
            f'{SHARED.format(hooks=place.hooks)}: Sinter writes nothing there. To run the privacy hooks in this repo, '
            'add these lines by hand (a repo without its own privacy hook passes them), then run the install again.',
            *(f'{place.hooks / name}, right after its shebang line (a new file: #!/bin/sh first):\n{guard_block(name)}'
              for name in by_hand)]))
    return changes


def _holds(data: bytes | None, line: str, name: str) -> bool:
    return data is not None and _runs_line(data, line.format(name=name))


def _runs_line(data: bytes, line: str) -> bool:
    """`line` starts a line (after blanks): inside a comment or an echo it runs nothing (final-a M2)."""
    return any(raw.lstrip().startswith(line.encode()) for raw in data.splitlines())


def _hook_lines(place: Place, hook: Path, name: str, current: bytes | None) -> list[Change]:
    """A foreign hook in git's own folder: the chain block (asked). A work-tree hook: the guarded line (asked; our old
    full shim there held home paths: rewritten to the path-free stub)."""
    if not place.in_tree:
        return [] if _holds(current, CHAIN_LINE, name) else [
            Change(hook, 'chain', current, _inserted(hook, current or b'', chain_block(name)))]
    stub = f'#!/bin/sh\n{guard_block(name)}\n'.encode('utf-8')
    if current is None or is_ours(current):
        return [Change(hook, 'tracked-line' if current is None else 'write', current, stub)]
    return [] if _holds(current, GUARDED_LINE, name) else [
        Change(hook, 'tracked-line', current, _inserted(hook, current, guard_block(name)))]


def _by_hand(place: Place, name: str) -> str:
    block = (guard_block if place.guarded else chain_block)(name)
    return f'Add these lines right after its shebang line by hand, then run the install again:\n{block}'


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
        _replace(change.path, change.after,
                 executable=change.kind == 'write' or (change.before is None and change.kind != 'file'))
        said.append(f'{DONE[change.kind]} {change.path}')
    return said


def _replace(path: Path, data: bytes, executable: bool) -> None:
    """Temp file beside, then replace: never a half-written hook. A foreign hook keeps its mode bits."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = 0o755 if executable else stat.S_IMODE(path.stat().st_mode) if path.exists() else None  # new plain file: umask
    temp = path.with_name(f'.{path.name}.sinter-{os.getpid()}.tmp')
    try:
        temp.unlink(missing_ok=True)
        with open(temp, 'xb') as handle:  # its name can be guessed: a link waiting there is not followed
            handle.write(data)
        if sys.platform != 'win32' and mode is not None:
            temp.chmod(mode)
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise


def install(root: Path, yes: Callable[[Change], bool], hooks: Iterable[str] = HOOKS, python: str | None = None,
            hooks_py: Path = HOOKS_PY) -> list[str]:
    return apply_changes(install_plan(root, hooks, python, hooks_py), yes)


def renew(root: Path) -> list[str]:
    """Writes again the hooks of ours that git runs here, one line each; [] = none. Turns nothing on; a change install
    would ask about (another's hook) is left out."""
    place = place_of(root)
    names = [name for name in HOOKS if _state(place, name) == 'ours']
    changes = [change for change in install_plan(root, names) if change.kind not in ASKED]
    stale = [line for line in apply_changes(changes, lambda change: False) if line.endswith(CHANGED)]
    if stale:
        raise HooksRefused('\n'.join(stale))
    written = {change.path.name for change in changes}
    return [f'{name}: {"written again" if name in written else "up to date already"}' for name in names]


def uninstall(root: Path, hooks: Iterable[str] = HOOKS) -> list[str]:
    """Ours only: our shims go, our chain block leaves a foreign hook. A guarded line in a work-tree hook stays (it
    passes without the shim). Nothing written in a shared hooks folder or through a link. A side shim a hook still
    runs (our chain line pasted by hand, or the edit refused) stays: removed, every commit or push would fail."""
    place, said = place_of(root), []
    for name in hooks:
        hook = place.scripts / name
        current = _read(hook)
        block = chain_block(name).encode('utf-8') + b'\n'
        if place.shared and (is_ours(current) or (current is not None and _runs_shim(current, name))):
            said.append(f'kept {hook}: {SHARED.format(hooks=place.hooks)} (take Sinter\'s lines out by hand if wanted)')
        elif is_ours(current):
            said.append(_remove(hook, current))
        elif current is not None and block in current and hook.is_symlink():
            said.append(f'kept {hook}: a link (take Sinter\'s lines out of the file it points to by hand)')
        elif current is not None and block in current:
            said += apply_changes([Change(hook, 'edit', current, current.replace(block, b'', 1))], lambda change: True)
        elif _holds(current, GUARDED_LINE, name):
            said.append(f'kept {hook}: its guarded line passes without the shim (take it out by hand if wanted)')
        side = place.shims / name
        shim = _read(side)
        if not is_ours(shim):
            continue
        if _holds(_read(hook), CHAIN_LINE, name):
            said.append(f'kept {side}: {hook} still runs it, take its lines out first')
        else:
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
    return _state(place_of(root), name)


def _state(place: Place, name: str) -> Literal['ours', 'foreign', 'absent']:
    try:
        current = _read(place.scripts / name)
        if current is None:
            return 'absent'
        return 'ours' if is_ours(current) or (_runs_shim(current, name) and is_ours(_read(place.shims / name))) \
            else 'foreign'
    except HooksRefused:
        return 'foreign'


def _runs_shim(data: bytes, name: str) -> bool:
    return any(_runs_line(data, line.format(name=name)) for line in (GUARDED_LINE, CHAIN_LINE))


def hooks_active(root: Path, hooks: Iterable[str] = HOOKS) -> tuple[bool, str]:
    """(True, 'hooks active') when git runs each hook's shim and that finds its Python and a privacy_hooks.py; else
    False and the first problem with its fix (spec D8 (1))."""
    try:
        place = place_of(root)
        for name in hooks:
            problem = _inactive(place, name)
            if problem:
                return False, f'{name}: {problem}; fix: {_fix(place, name, problem)}'
    except HooksRefused as refused:
        return False, str(refused)
    return True, 'hooks active'


def _fix(place: Place, name: str, problem: str) -> str:
    if problem.endswith(NOT_EXECUTABLE):  # renew compares bytes alone
        return f'chmod +x "{problem.removesuffix(NOT_EXECUTABLE)}"'
    can_renew = _state(place, name) == 'ours' and (Path.home() / LAUNCHER).is_file()
    return f"run this in the project's folder: {renew_command()}" if can_renew else FIX


def _inactive(place: Place, name: str) -> str | None:
    runs, path = place.hooks / name, place.scripts / name  # git runs `runs`; `path` holds our shim or line (husky)
    data = _read(path)
    if place.shared and not _holds(data, GUARDED_LINE, name):
        return f'{SHARED.format(hooks=place.hooks)}: add the guarded line by hand (the install prints it)'
    if data is None:
        return f'no hook at {path}'
    if runs != path and _read(runs) is None:
        return f'no hook at {runs}'
    if not _executable(runs):
        return f'{runs}{NOT_EXECUTABLE}'
    if not is_ours(data):
        if not _runs_shim(data, name):
            return f'{path} is not ours and does not run ours'
        path = place.shims / name
        data = _read(path)
        if data is None or not is_ours(data):
            return f'no shim at {path}'
        if not _executable(path):
            return f'{path}{NOT_EXECUTABLE}'
    return _finds_none(path, baked(data))


def _finds_none(path: Path, paths: dict[str, str]) -> str | None:
    if set(paths) not in ({'py', 'hooks'}, {'py', 'hooks', 'run'}):
        return f'{path} is an older hook'
    if not Path(paths['py']).is_file():
        return f'{paths["py"]} is missing'
    hooks = Path(paths['hooks'])
    if hooks.is_file():
        return None if 'run' not in paths or hooks.stat().st_size else f'{hooks} is empty'
    launcher = Path.home() / LAUNCHER  # only this one is asked: the hook may be another person's, naming any file
    if 'run' in paths and Path(paths['run']) == launcher and launched(launcher, os.environ) is not None:
        return None
    return f'{paths["hooks"]} is missing'


def _executable(path: Path) -> bool:
    """git skips a hook without its execute bit ("hook was ignored"); Windows has none."""
    return sys.platform == 'win32' or os.access(path, os.X_OK)

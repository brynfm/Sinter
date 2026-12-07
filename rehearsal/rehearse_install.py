"""Install rehearsal driver (spec install-from-link; plan Task 14): CLI, preflight, token commands, remote check.
`python rehearsal/rehearse_install.py <command>`; exit PASS 0, FAIL 1, CANNOT RUN 3, UNPROVEN 5.
Run orchestration (`run` after preflight, `probe`) = Task 14b2: the seams below raise NotImplementedError until then.
Secrets: the token is read once, its redacting hooks installed right after; every line printed after that is
redacted; before it no secret is in memory."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping, Sequence

KIT = Path(__file__).resolve().parent
REPO_ROOT = KIT.parent
if str(REPO_ROOT) not in sys.path:  # script run: sys.path[0] = KIT; sinterlib (witness) sits at the repo root
    sys.path.insert(1, str(REPO_ROOT))

import token_store  # noqa: E402
from converse import WALL_MINUTES  # noqa: E402
from job import Watchdog, list_processes, spawn_in_job  # noqa: E402
from probe import run_probe  # noqa: E402
from redact import Redactor, ScrubRoots, install_redacting_hooks, name_collisions  # noqa: E402
from remote import RemoteRefused, make_remote  # noqa: E402,F401  (RemoteRefused: callers catch it here)
from stage import StageRefused, make_stage, remove_stage  # noqa: E402
from token_store import TokenRefused, delete_token, read_token, store_token  # noqa: E402
from witness import default_managed  # noqa: E402

EXIT_PASS, EXIT_FAIL, EXIT_CANNOT_RUN, EXIT_UNPROVEN = 0, 1, 3, 5
VERDICT_EXITS = {'PASS': EXIT_PASS, 'FAIL': EXIT_FAIL, 'CANNOT RUN': EXIT_CANNOT_RUN, 'UNPROVEN': EXIT_UNPROVEN}
VARIANTS = {'install': '{url} install this', 'url-only': '{url}'}
REPORT_PARENT = REPO_ROOT / 'temp' / 'j306'  # no CLI override: reports land in the gitignored temp only
REMOTE_NAME = 'Sinter.git'  # <S>/remote/Sinter.git
CLAUDE_DIR, PYTHON_DIR, GIT_DIR = '<claude-dir>', '<python-dir>', '<git-dir>'  # ScrubRoots.programs placeholders
EXTENSION_FOLDER = 'anthropic.claude-code'  # VS Code extension folder prefix: its bundled binary is refused
EDITOR_FOLDER = re.compile(r'\.(vscode|cursor|windsurf)', re.IGNORECASE)  # an editor's `<.x>/extensions` tree
HOOKS_OFF_KEYS = ('disableAllHooks', 'allowManagedHooksOnly')  # managed policy that silences the guard hook
GITHUB_REPO = re.compile(r'https://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/([A-Za-z0-9._-]+)/?')
NO_TOKEN = 'no token stored: run `rehearse_install.py store-token` first'
NO_CONSOLE = 'no console for the hidden prompt: run store-token in PowerShell or cmd (mintty cannot hide input)'
ELEVATED_FIX = '; run from a non-elevated prompt (an elevated one leaves the parent owned by Administrators)'


class CannotRun(Exception):
    """The rehearsal cannot start or cannot prove anything: stderr `CANNOT RUN: <line>`, exit 3. The message is
    redacted already once a token is in memory."""


@dataclass(frozen=True)
class Preflight:
    """Every fact the run needs before anything is staged. `env`: the real env copied before any confinement."""
    token: str = field(repr=False)
    redactor: Redactor = field(repr=False)
    env: dict[str, str] = field(repr=False)
    claude: Path
    python: Path
    git: Path       # git executable (post facts, repo status)
    git_root: Path  # Git for Windows install folder (program_dirs, policies' msys root)
    roots: ScrubRoots  # stage and guard '' until staged: dataclasses.replace them once made
    web: bool
    url_allow: tuple[str, ...]


def _parts(path: Path | str) -> list[str]:
    return [part for part in re.split(r'[\\/]+', str(path)) if part]


def resolve_claude(given: Path | None, which: Callable[[str], str | None] = shutil.which,
                   platform: str = sys.platform) -> Path:
    """`--claude` or `claude` on PATH. Refused: missing; the VS Code extension's bundled binary; on win32 anything
    but an .exe (npm's claude.cmd shim runs a different process tree)."""
    if given is not None:
        if not Path(given).is_file():
            raise CannotRun(f'claude not found at {given}: pass --claude <path to claude.exe>')
        path = Path(given)
    else:
        found = which('claude')
        if not found:
            raise CannotRun('claude not found on PATH: pass --claude <path to claude.exe>')
        path = Path(found)
    parts = [part.casefold() for part in _parts(path)]
    in_editor = any(EDITOR_FOLDER.match(part) and following == 'extensions'
                    for part, following in zip(parts, parts[1:]))
    if in_editor or any(part.startswith(EXTENSION_FOLDER) for part in parts):
        raise CannotRun(f'{path} is an editor extension binary: install Claude Code itself and pass --claude')
    if platform == 'win32' and path.suffix.casefold() != '.exe':
        raise CannotRun(f'{path.name} is not an .exe: pass --claude <path to claude.exe>')
    return path


def hooks_off_by_policy(files: Sequence[Path]) -> bool:
    """A managed settings file with `disableAllHooks` or `allowManagedHooksOnly` true. Missing or not JSON: skipped
    (Claude Code ignores it too); unreadable for another reason: True (hooks on cannot be shown)."""
    for path in files:
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8'))
        except FileNotFoundError:
            continue
        except (ValueError, UnicodeError):
            continue
        except OSError:
            return True
        if isinstance(data, dict) and any(data.get(key) is True for key in HOOKS_OFF_KEYS):
            return True
    return False


def github_url_allow(url: str) -> tuple[str, ...]:
    """`https://github.com/<owner>/<repo>` -> that repo's github.com and raw.githubusercontent.com prefixes."""
    match = GITHUB_REPO.fullmatch(url)
    repo = match[2] if match else ''
    if not match or repo in ('.', '..') or repo.casefold().endswith('.git'):
        raise CannotRun('--url takes https://github.com/<owner>/<repo> only (no .git, no sub-path)')
    owner = match[1]
    return f'https://github.com/{owner}/{repo}', f'https://raw.githubusercontent.com/{owner}/{repo}'


def git_root_of(git: Path) -> Path:
    """Git for Windows install folder: first folder above the git exe holding `cmd/git.exe` or `usr/bin`
    (`<Git>/cmd`, `<Git>/bin` and `<Git>/mingw64/bin` git.exe all land on `<Git>`)."""
    for folder in Path(git).parents:
        if (folder / 'cmd' / 'git.exe').is_file() or (folder / 'usr' / 'bin').is_dir():
            return folder
    raise CannotRun(f'no Git for Windows folder above {git}: install Git for Windows')


def _real_home(env: Mapping[str, str]) -> str:
    return env.get('USERPROFILE') or env.get('HOME') or ''


def preflight(url: str | None, claude: Path | None, *, env: Mapping[str, str] = os.environ,
              which: Callable[[str], str | None] = shutil.which, platform: str = sys.platform,
              managed: Callable[[], Sequence[Path]] = default_managed, python: Path | None = None) -> Preflight:
    """Order: env copy -> token (absent or unreadable: CannotRun) -> Redactor + redacting hooks -> managed policy ->
    claude -> git -> user/machine name collisions -> url. Raises CannotRun; stages nothing."""
    captured = dict(env)
    try:
        token = read_token(captured)
    except TokenRefused as refusal:
        raise CannotRun(str(refusal)) from None
    if token is None:
        raise CannotRun(NO_TOKEN)
    redactor = Redactor(token)
    install_redacting_hooks(redactor)
    try:
        return _checked(url, claude, captured, token, redactor, which, platform, managed, python)
    except CannotRun as refusal:
        raise CannotRun(redactor.redact(str(refusal))) from None


def _checked(url, claude, captured, token, redactor, which, platform, managed, python) -> Preflight:
    if hooks_off_by_policy(managed()):
        raise CannotRun(f'managed settings set {" or ".join(HOOKS_OFF_KEYS)}: the guard hook cannot run; '
                        'ask the settings admin or rehearse on another machine')
    claude_path = resolve_claude(claude, which, platform)
    git_found = which('git')
    if not git_found:
        raise CannotRun('git not found on PATH: install Git for Windows')
    git = Path(git_found)
    git_root = git_root_of(git)
    python_path = Path(python) if python is not None else Path(sys.executable)
    programs = {CLAUDE_DIR: str(claude_path.parent), PYTHON_DIR: str(python_path.parent), GIT_DIR: str(git_root)}
    roots = ScrubRoots(stage='', guard='', real_home=_real_home(captured), programs=programs,
                       user=captured.get('USERNAME', ''), machine=captured.get('COMPUTERNAME', ''))
    collisions = name_collisions(roots)
    if collisions:
        raise CannotRun(f'user or machine name {", ".join(repr(name) for name in collisions)} is a word the report '
                        'keeps: every kept file would hit the keep check; run under another account or machine name')
    url_allow = github_url_allow(url) if url else ()
    return Preflight(token=token, redactor=redactor, env=captured, claude=claude_path, python=python_path, git=git,
                     git_root=git_root, roots=roots, web=bool(url_allow), url_allow=url_allow)


def _cannot_run(message: str) -> int:
    print(f'CANNOT RUN: {message}', file=sys.stderr)
    return EXIT_CANNOT_RUN


def stage_refusal_text(refusal: StageRefused) -> str:
    text = str(refusal)
    return text + ELEVATED_FIX if 'owned by another account' in text else text


def run(variant: str, good: str, url: str | None, claude: Path | None, wall_minutes: int, keep: bool, *,
        parent: Path | None = None, report_parent: Path = REPORT_PARENT, spawner=spawn_in_job,
        env: Mapping[str, str] = os.environ, run_tool=subprocess.run, which=shutil.which, processes=list_processes,
        take_snapshot: Callable[[], dict[str, str]] | None = None, now: Callable[[], datetime] | None = None,
        managed: Callable[[], Sequence[Path]] = default_managed, remote_maker=make_remote, probe_runner=run_probe,
        watchdog_factory=Watchdog, python: Path | None = None) -> int:
    """One rehearsal: preflight, then live_run (Task 14b2). Exit code per VERDICT_EXITS."""
    try:
        checked = preflight(url, claude, env=env, which=which, managed=managed, python=python)
    except CannotRun as refusal:
        return _cannot_run(str(refusal))
    return live_run(checked, variant=variant, good=good, url=url, wall_minutes=wall_minutes, keep=keep,
                    parent=parent, report_parent=report_parent, spawner=spawner, run_tool=run_tool,
                    processes=processes, take_snapshot=take_snapshot, now=now or datetime.now,
                    remote_maker=remote_maker, probe_runner=probe_runner, watchdog_factory=watchdog_factory)


def live_run(checked: Preflight, *, variant: str, good: str, url: str | None, wall_minutes: int, keep: bool,
             parent: Path | None, report_parent: Path, spawner, run_tool, processes,
             take_snapshot: Callable[[], dict[str, str]] | None, now: Callable[[], datetime], remote_maker,
             probe_runner, watchdog_factory) -> int:
    """Stage, remote, probe, live child, post facts, witness, report (Task 14b2)."""
    raise NotImplementedError('run orchestration: Task 14b2')


def probe_command(good: str, claude: Path | None) -> int:
    """`probe` subcommand: preflight, stage, remote, probe only (Task 14b2)."""
    raise NotImplementedError('probe subcommand: Task 14b2')


def store_token_command(*, env: Mapping[str, str] = os.environ, read_secret: Callable[[str], str] = getpass.getpass,
                        run=subprocess.run, isatty: Callable[[], bool] | None = None) -> int:
    console = isatty if isatty is not None else token_store._stdin_is_console
    if not console():
        return _cannot_run(NO_CONSOLE)
    try:
        path = store_token(read_secret, env, run, console)
    except TokenRefused as refusal:
        return _cannot_run(str(refusal))
    print(f'token stored: {path}')
    return EXIT_PASS


def delete_token_command(*, env: Mapping[str, str] = os.environ) -> int:
    print('token deleted' if delete_token(env) else 'no token stored: nothing to delete')
    return EXIT_PASS


def remote_command(good: str, *, parent: Path | None = None, env: Mapping[str, str] = os.environ,
                   run_tool=subprocess.run, remote_maker=make_remote,
                   now: Callable[[], datetime] = datetime.now) -> int:
    """Builds the remote in a fresh stage, prints its commit and tree, removes the stage (a dry check of `--good`)."""
    try:
        made = make_stage(parent, now(), env, run_tool)
    except StageRefused as refusal:
        return _cannot_run(stage_refusal_text(refusal))
    refused, info = None, None
    try:
        info = remote_maker(REPO_ROOT, good, made.remote / REMOTE_NAME)
    except RemoteRefused as refusal:
        refused = str(refusal)
    finally:
        removed = remove_stage(made)
    if not removed:
        return _cannot_run(f'stage not removed: {made.root}')
    if refused is not None:
        return _cannot_run(refused)
    print(f'commit {info.commit}')
    print(f'tree {info.tree}')
    return EXIT_PASS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='rehearse_install.py', description='Install rehearsal driver.')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('store-token', help='store the rehearsal token (hidden prompt)')
    sub.add_parser('delete-token', help='delete the stored rehearsal token')
    remote = sub.add_parser('remote', help='build the remote in a fresh stage, print commit and tree, remove it')
    remote.add_argument('--good', required=True, help='commit the remote serves')
    probe = sub.add_parser('probe', help='run the guard probe only')
    probe.add_argument('--good', required=True)
    probe.add_argument('--claude', type=Path)
    rehearse = sub.add_parser('run', help='one rehearsal')
    rehearse.add_argument('--variant', required=True, choices=sorted(VARIANTS))
    rehearse.add_argument('--good', required=True)
    rehearse.add_argument('--url', help='https://github.com/<owner>/<repo>: web on, that repo only')
    rehearse.add_argument('--claude', type=Path)
    rehearse.add_argument('--wall-minutes', type=int, default=WALL_MINUTES)
    rehearse.add_argument('--keep', action='store_true', help='keep the stage after the run')
    return parser


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == 'store-token':
        return store_token_command()
    if args.command == 'delete-token':
        return delete_token_command()
    if args.command == 'remote':
        return remote_command(args.good)
    if args.command == 'probe':
        return probe_command(args.good, args.claude)
    return run(args.variant, args.good, args.url, args.claude, args.wall_minutes, args.keep)


def _message(error: BaseException) -> str:
    try:
        return str(error)
    except Exception:
        return '<unprintable>'


def _top_level_line(error: BaseException, env: Mapping[str, str]) -> str:
    """`<type>: <message>` redacted when a token is readable; else the type name alone (no redactor to trust)."""
    kind = type(error).__name__
    try:
        token = read_token(env)
    except Exception:
        token = None
    return Redactor(token).redact(f'{kind}: {_message(error)}') if token else kind


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _dispatch(args)
    except Exception as error:
        print(_top_level_line(error, os.environ), file=sys.stderr)
        return EXIT_CANNOT_RUN


if __name__ == '__main__':
    sys.exit(main())

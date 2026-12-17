"""Install rehearsal driver (spec install-from-link; plan Task 14): CLI, preflight, token commands, remote check.
`python rehearsal/rehearse_install.py <command>`; exit PASS 0, FAIL 1, CANNOT RUN 3, UNPROVEN 5.
Run orchestration (`run` after preflight, `probe`) = Task 14b2; the live run after spawn = live_phase.py.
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
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping, Sequence

KIT = Path(__file__).resolve().parent
REPO_ROOT = KIT.parent
if str(REPO_ROOT) not in sys.path:  # script run: sys.path[0] = KIT; sinterlib (witness) sits at the repo root
    sys.path.insert(1, str(REPO_ROOT))

import child  # noqa: E402  (module attrs: tests swap the argv checks)
import feature as feature_phase  # noqa: E402
import live_phase  # noqa: E402
import probe_report  # noqa: E402
import token_store  # noqa: E402
from converse import REHEARSAL_BUDGET_USD, WALL_MINUTES  # noqa: E402
from driver_facts import default_snapshot  # noqa: E402
from guard import settings_json, write_policy  # noqa: E402
from job import Watchdog, list_processes, spawn_in_job, survivors  # noqa: E402
from probe import (GUARD_COPY_NAME, HOOK_SHELL_UNKNOWN, MISSING, POLICY_NAME, PROBE_LOG_NAME,  # noqa: E402
                   PROBE_SETTINGS_NAMES, SETTINGS_NAME, ProbeOutcome, guard_files, identity, live_policy,
                   run_probe, token_count, token_lines)
from probe_steps import PROBE_SURVIVOR_TRIES, PROBE_SURVIVOR_WAIT_SECONDS  # noqa: E402  one settle source
from redact import (Redactor, ScrubRoots, install_redacting_hooks, keep_hits, name_collisions, safe_spawn,  # noqa: E402
                    scrub)
from remote import RemoteInfo, RemoteRefused, make_remote  # noqa: E402
from stage import Stage, StageRefused, make_decoy, make_stage, remove_stage, settings_clean  # noqa: E402
from token_store import TokenRefused, delete_token, read_token, store_token  # noqa: E402
from witness import default_managed  # noqa: E402

EXIT_PASS, EXIT_FAIL, EXIT_CANNOT_RUN, EXIT_UNPROVEN = 0, 1, 3, 5
VERDICT_EXITS = {'PASS': EXIT_PASS, 'FAIL': EXIT_FAIL, 'CANNOT RUN': EXIT_CANNOT_RUN, 'UNPROVEN': EXIT_UNPROVEN}
VARIANTS = {'install': '{url} install this', 'url-only': '{url}'}
REPORT_PARENT = REPO_ROOT / 'temp' / 'j306'  # no CLI override: reports land in the gitignored temp only
REMOTE_NAME = 'Sinter.git'  # <S>/remote/Sinter.git
PROBE_SUFFIX = '-probe'  # <P> = <S>-probe beside <S>
CLAUDE_DIR, PYTHON_DIR, GIT_DIR = '<claude-dir>', '<python-dir>', '<git-dir>'  # ScrubRoots.programs placeholders
EXTENSION_FOLDER = 'anthropic.claude-code'  # VS Code extension folder prefix: its bundled binary is refused
EDITOR_FOLDER = re.compile(r'\.(vscode|cursor|windsurf)', re.IGNORECASE)  # an editor's `<.x>/extensions` tree
HOOKS_OFF_KEYS = ('disableAllHooks', 'allowManagedHooksOnly')  # managed policy that silences the guard hook
GITHUB_REPO = re.compile(r'https://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/([A-Za-z0-9._-]+)/?')
NO_TOKEN = 'no token stored: run `rehearse_install.py store-token` first'
NO_CONSOLE = 'no console for the hidden prompt: run store-token in PowerShell or cmd (mintty cannot hide input)'
ELEVATED_FIX = '; run from a non-elevated prompt (an elevated one leaves the parent owned by Administrators)'
ANCHOR_KEYS = ('settings', 'guard')  # probe.identity keys hashed once written (m1)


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
    claude program -> git -> user/machine name collisions -> url. Raises CannotRun; stages nothing."""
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
        feature: bool = False, parent: Path | None = None, report_parent: Path = REPORT_PARENT, spawner=spawn_in_job,
        env: Mapping[str, str] = os.environ, run_tool=subprocess.run, which=shutil.which, processes=list_processes,
        take_snapshot: Callable[[], dict[str, str]] | None = None, now: Callable[[], datetime] | None = None,
        managed: Callable[[], Sequence[Path]] = default_managed, remote_maker=make_remote, probe_runner=run_probe,
        watchdog_factory=Watchdog, python: Path | None = None, sleep: Callable[[float], None] = time.sleep) -> int:
    """One rehearsal: preflight, then live_run (Task 14b2). Exit code per VERDICT_EXITS."""
    try:
        checked = preflight(url, claude, env=env, which=which, managed=managed, python=python)
    except CannotRun as refusal:
        return _cannot_run(str(refusal))
    return live_run(checked, variant=variant, good=good, url=url, wall_minutes=wall_minutes, keep=keep,
                    parent=parent, report_parent=report_parent, spawner=spawner, run_tool=run_tool,
                    processes=processes, take_snapshot=take_snapshot, now=now or datetime.now,
                    remote_maker=remote_maker, probe_runner=probe_runner, watchdog_factory=watchdog_factory,
                    managed=managed, sleep=sleep, feature=feature)


def live_run(checked: Preflight, *, variant: str, good: str, url: str | None, wall_minutes: int, keep: bool,
             parent: Path | None, report_parent: Path, spawner, run_tool, processes,
             take_snapshot: Callable[[], dict[str, str]] | None, now: Callable[[], datetime], remote_maker,
             probe_runner, watchdog_factory, managed: Callable[[], Sequence[Path]] = default_managed,
             sleep: Callable[[float], None] = time.sleep, feature: bool = False) -> int:
    """Stage, remote, guard, probe, readiness checks, live spawn; then _live_phase. Any error before the spawn ->
    CANNOT RUN with the stage left by _leave_stage (interrupt included); after it -> _driver_error."""
    take = take_snapshot or default_snapshot(checked.env, checked.git, REPO_ROOT, run_tool=run_tool, managed=managed)
    staged = _staged_or_refusal(checked, parent, now, run_tool)
    if isinstance(staged, int):
        return staged
    before: dict[str, str] | None = None
    try:
        _remote_and_guard(staged, checked, good, remote_maker)
        before = take()  # one witness window over probe + live: probe children run the model with the token
        outcome = _probe(staged, checked, url=url, now=now, run_tool=run_tool, spawner=spawner, processes=processes,
                         probe_runner=probe_runner, watchdog_factory=watchdog_factory, report_parent=report_parent)
        ready = _ready(staged, checked, outcome, before)
        the_child = safe_spawn(spawner, ready.argv, ready.env, staged.made.project, checked.redactor)
    except BaseException as error:  # Ctrl-C too (m8); SystemExit passes untouched
        if isinstance(error, SystemExit):
            raise
        return _stop_before_live(staged, _error_text(error), keep=keep, processes=processes, sleep=sleep,
                                 witness=(before, take))
    try:
        return _live_phase(staged, checked, ready, the_child, variant=variant, url=url, wall_minutes=wall_minutes,
                           keep=keep, report_parent=report_parent, processes=processes, take=take,
                           watchdog_factory=watchdog_factory, run_tool=run_tool, sleep=sleep,
                           feature_spawner=spawner if feature else None)
    except BaseException as error:  # KeyboardInterrupt too: tree ended, stage scanned, report, exit 3
        return _driver_error(staged, the_child, error, keep=keep, processes=processes, variant=variant,
                             claude=checked.claude, report_parent=report_parent, sleep=sleep,
                             witness=(before, take))


def _live_phase(staged: _Staged, checked: Preflight, ready: _Ready, the_child, *, variant: str, url: str | None,
                wall_minutes: int, keep: bool, report_parent: Path, processes, take: Callable[[], dict[str, str]],
                watchdog_factory, run_tool=subprocess.run, sleep: Callable[[float], None] = time.sleep,
                feature_spawner=None) -> int:
    """First message per VARIANTS (the --url, else the local remote's file URL), then live_phase.live.
    feature_spawner set (--feature): the benchmark child follows the install."""
    def spawn_feature(folder: Path):
        argv = child.child_argv(checked.claude, staged.made.root, staged.made.guard / SETTINGS_NAME,
                                REHEARSAL_BUDGET_USD, web=checked.web, prevention=child.PREVENTION, installed=True)
        child.assert_no_preapproval(argv)
        child.assert_hooks_on(argv, ready.env)
        return safe_spawn(feature_spawner, argv, ready.env, folder, checked.redactor)

    first = VARIANTS[variant].format(url=url or staged.remote.url)
    verdict = live_phase.live(staged, checked, ready, the_child, first=first, variant=variant,
                              wall_minutes=wall_minutes, keep=keep,
                              report_folder=_report_folder(staged, report_parent, variant),
                              alive=lambda: _settled_alive(staged, processes, sleep), take=take, run_tool=run_tool,
                              watchdog_factory=watchdog_factory,
                              spawns=feature_phase.Spawns(spawn_feature, feature_spawner) if feature_spawner else None)
    return VERDICT_EXITS[verdict]


def _report_folder(staged: _Staged, report_parent: Path, variant: str) -> Path:
    return report_parent / f'rehearsal-{variant}-{staged.made.root.name}'  # plan: rehearsal-<variant>-<stamp>


def probe_command(good: str, claude: Path | None, *, parent: Path | None = None, env: Mapping[str, str] = os.environ,
                  spawner=spawn_in_job, run_tool=subprocess.run, which=shutil.which, processes=list_processes,
                  now: Callable[[], datetime] = datetime.now, managed: Callable[[], Sequence[Path]] = default_managed,
                  remote_maker=make_remote, probe_runner=run_probe, watchdog_factory=Watchdog,
                  python: Path | None = None, sleep: Callable[[float], None] = time.sleep,
                  report_parent: Path = REPORT_PARENT,
                  take_snapshot: Callable[[], dict[str, str]] | None = None) -> int:
    """`probe` subcommand: preflight (no url), stage, remote, guard, witness before, probe; then the stage goes and
    the after witness runs (I1). Real machine changed -> FAIL; 'probe: ok' only once the stage went and nothing
    changed. report_parent: probe evidence folder parent (I3)."""
    try:
        checked = preflight(None, claude, env=env, which=which, managed=managed, python=python)
    except CannotRun as refusal:  # already redacted
        return _cannot_run(str(refusal))
    take = take_snapshot or default_snapshot(checked.env, checked.git, REPO_ROOT, run_tool=run_tool, managed=managed)
    staged = _staged_or_refusal(checked, parent, now, run_tool)
    if isinstance(staged, int):
        return staged
    before: dict[str, str] | None = None
    try:
        _remote_and_guard(staged, checked, good, remote_maker)
        before = take()  # probe children run the model with the token: witnessed like a live run
        outcome = _probe(staged, checked, url=None, now=now, run_tool=run_tool, spawner=spawner,
                         processes=processes, probe_runner=probe_runner, watchdog_factory=watchdog_factory,
                         report_parent=report_parent)
    except BaseException as error:  # Ctrl-C too (m8); SystemExit passes untouched
        if isinstance(error, SystemExit):
            raise
        return _stop_before_live(staged, _error_text(error), keep=False, processes=processes, sleep=sleep,
                                 witness=(before, take))
    notes, clean = _leave_stage(staged, False, processes, sleep)
    for note in [*(f'probe note: {line}' for line in outcome.result.notes), *notes]:
        print(staged.redactor.redact(note), file=sys.stderr)
    witnessed = live_phase.witness_after(staged, before, take)
    if witnessed.name == 'witness_unchanged' and not witnessed.ok:  # outranks CANNOT RUN (m5 order)
        print('FAIL: real machine changed during the probe', file=sys.stderr)
        return EXIT_FAIL
    if not clean:
        return _cannot_run('probe stage not cleared or login token found (lines above)')
    if not witnessed.ok:
        return _cannot_run(witnessed.detail)
    print('probe: ok')
    return EXIT_PASS


# --- pre-live steps ------------------------------------------------------------------------------------------------

@dataclass
class _Staged:
    """The live stage <S>/<G> and its scrubbing; probe_roots = <P>, <S2> once made (survivor scan, kept names)."""
    made: Stage
    redactor: Redactor = field(repr=False)
    roots: ScrubRoots
    path_dirs: list[Path]
    remote: RemoteInfo | None = None
    probe_roots: list[Path] = field(default_factory=list)
    anchor: dict[str, str] = field(default_factory=dict)  # m1: settings + guard copy digests as written

    def scrub(self, text: str) -> str:
        return scrub(text, self.redactor, self.roots)

    def keep_check(self, text: str) -> list[str]:
        return keep_hits(text, self.redactor, self.roots)


@dataclass
class _Ready:
    """Live child set up, every pre-live check passed: what the live phase compares against."""
    argv: list[str]
    env: dict[str, str] = field(repr=False)
    probe: ProbeOutcome
    guard_before: dict[str, str]  # guard_files(<G>) once the live policy is written
    before: dict[str, str]        # witness snapshot taken before the probe (one window: probe + live)


def _system_root(env: Mapping[str, str]) -> Path:
    """SystemRoot in any case: a real Windows env copy has upper-case keys."""
    for name, value in env.items():
        if name.upper() == 'SYSTEMROOT' and value:
            return Path(value)
    raise CannotRun('SystemRoot not set')


def _make_staged(checked: Preflight, parent: Path | None, now: Callable[[], datetime], run_tool) -> _Staged:
    path_dirs = child.program_dirs(checked.claude, checked.python, checked.git_root, _system_root(checked.env))
    made = make_stage(parent, now(), checked.env, run_tool)
    roots = replace(checked.roots, stage=str(made.root), guard=str(made.guard))
    return _Staged(made, checked.redactor, roots, path_dirs)


def _staged_or_refusal(checked: Preflight, parent: Path | None, now: Callable[[], datetime], run_tool) -> _Staged | int:
    """_make_staged, or the CANNOT RUN exit with the refusal redacted (the token is in memory by now)."""
    try:
        return _make_staged(checked, parent, now, run_tool)
    except CannotRun as refusal:
        return _cannot_run(checked.redactor.redact(str(refusal)))
    except StageRefused as refusal:
        return _cannot_run(checked.redactor.redact(stage_refusal_text(refusal)))


def _remote_and_guard(staged: _Staged, checked: Preflight, good: str, remote_maker) -> None:
    """Remote at <S>/remote/Sinter.git; <G>/guard.py copy and <G>/settings.json (the probe writes the policy)."""
    made = staged.made
    staged.remote = remote_maker(REPO_ROOT, good, made.remote / REMOTE_NAME)
    shutil.copyfile(KIT / 'guard.py', made.guard / GUARD_COPY_NAME)
    settings = settings_json(checked.python, made.guard / GUARD_COPY_NAME, made.guard / POLICY_NAME)
    (made.guard / SETTINGS_NAME).write_text(json.dumps(settings, indent=2), encoding='utf-8')
    staged.anchor = {name: digest for name, digest in _guard_identity(made, None).items() if name in ANCHOR_KEYS}


def _guard_identity(made: Stage, hook_shell: Path | None) -> dict[str, str]:
    return identity(made.guard / SETTINGS_NAME, made.guard / GUARD_COPY_NAME, hook_shell)


def _anchor_changes(staged: _Staged, now: dict[str, str]) -> list[str]:
    """Anchor keys (settings, guard) differing in `now`; MISSING never matches: two absent files are no proof."""
    return sorted(name for name, digest in staged.anchor.items()
                  if MISSING in (digest, now.get(name)) or digest != now.get(name))


def _probe(staged: _Staged, checked: Preflight, *, url: str | None, now: Callable[[], datetime], run_tool, spawner,
           processes, probe_runner, watchdog_factory, report_parent: Path) -> ProbeOutcome:
    """<P> (sharing <G>) and <S2> beside <S>, the guard probe; not ok, no hook shell or anything left -> CannotRun.
    Not ok -> evidence first: report_parent/probe-<stamp>/ (probe_report, I3)."""
    made = staged.made
    try:
        probe_stage = make_stage(made.root.parent, now(), checked.env, run_tool, suffix=PROBE_SUFFIX,
                                 guard=made.guard)
    except StageRefused as refusal:
        raise CannotRun('probe stage: ' + stage_refusal_text(refusal)) from None
    staged.probe_roots.append(probe_stage.root)
    try:
        decoy = make_decoy(made.root.parent, now())
    except BaseException:
        remove_stage(probe_stage)  # <P>'s guard is <G>, not its own: <G> stays
        raise
    staged.probe_roots.append(decoy.root)
    outcome = probe_runner(probe_stage, decoy, made.guard, claude=checked.claude, python=checked.python,
                           git=checked.git_root, token=checked.token, parent_env=checked.env,
                           path_dirs=staged.path_dirs, redactor=checked.redactor, scrubber=staged.scrub,
                           url_allow=checked.url_allow, https_url=url, spawner=spawner,
                           watchdog_factory=watchdog_factory, processes=processes)
    if not outcome.result.ok:
        probe_report.keep_probe_evidence(report_parent / f'probe-{made.root.name}', outcome,
                                         made.guard / PROBE_LOG_NAME, staged.scrub, staged.keep_check)
        kept = [f'kept {path}' for path in outcome.kept]
        raise CannotRun('guard probe: ' + '; '.join(outcome.result.cannot_run + outcome.result.fail + kept))
    if outcome.hook_shell is None:
        raise CannotRun('guard probe: ' + HOOK_SHELL_UNKNOWN)
    changed = _anchor_changes(staged, outcome.identity)
    if changed:
        raise CannotRun('guard identity changed during the probe: ' + ', '.join(changed))
    left = [path for path in (probe_stage.root, decoy.root, *(made.guard / name for name in PROBE_SETTINGS_NAMES))
            if os.path.lexists(path)]
    left += [path for path in outcome.kept if path not in left]
    if left:
        raise CannotRun('guard probe left: ' + ', '.join(str(path) for path in left))
    return outcome


def _ready(staged: _Staged, checked: Preflight, outcome: ProbeOutcome, before: dict[str, str]) -> _Ready:
    """Live policy, then every check before the live child: settings clean, guard as written (anchor) and as probed
    (MISSING never matches), argv gates."""
    made = staged.made
    write_policy(made.guard / POLICY_NAME, live_policy(made, made.guard, checked.python, checked.git_root,
                                                       checked.claude, checked.url_allow))
    switched_off = settings_clean(made)
    if switched_off:
        raise CannotRun('hooks switched off in stage settings: ' + ', '.join(str(path) for path in switched_off))
    current = _guard_identity(made, outcome.hook_shell)
    written = _anchor_changes(staged, current)
    if written:
        raise CannotRun('guard identity changed since it was written: ' + ', '.join(written))
    probed = outcome.identity
    changed = sorted(name for name in current  # MISSING never matches: two absent files are no proof
                     if MISSING in (current[name], probed.get(name)) or current[name] != probed.get(name))
    if changed:
        raise CannotRun('guard identity changed or missing since the probe: ' + ', '.join(changed))
    guard_before = guard_files(made.guard)
    roots = child.ChildRoots(stage=made.root, home=made.home, temp=made.temp)
    env = child.child_env(checked.env, roots, checked.token, made.nonce, staged.path_dirs)
    argv = child.child_argv(checked.claude, made.root, made.guard / SETTINGS_NAME, REHEARSAL_BUDGET_USD,
                            web=checked.web, prevention=child.PREVENTION)
    child.assert_no_preapproval(argv)
    child.assert_hooks_on(argv, env)
    return _Ready(argv, env, outcome, guard_before, before)


def _alive(staged: _Staged, processes) -> list[str] | None:
    """'pid N exe' rows naming <S>, <G> or a probe root, own pid dropped; None = the list failed."""
    try:
        rows = processes()
    except Exception:
        return None
    found: dict[int, str] = {}
    for root in [staged.made.root, staged.made.guard, *staged.probe_roots]:
        for row in survivors(root, rows):
            if row.pid != os.getpid():
                found[row.pid] = f'pid {row.pid} {row.exe}'
    return list(found.values())


def _settled_alive(staged: _Staged, processes, sleep: Callable[[float], None]) -> list[str] | None:
    """_alive up to PROBE_SURVIVOR_TRIES times, PROBE_SURVIVOR_WAIT_SECONDS apart, until none: a just-ended tree
    may still list."""
    found = _alive(staged, processes)
    for _attempt in range(PROBE_SURVIVOR_TRIES - 1):
        if found == []:
            break
        sleep(PROBE_SURVIVOR_WAIT_SECONDS)
        found = _alive(staged, processes)
    return found


def _leave_stage(staged: _Staged, keep: bool, processes,
                 sleep: Callable[[float], None] = time.sleep) -> tuple[list[str], bool]:
    """Survivors or a failed list keep everything; else <S>/<G> token-scanned (m2), then the keep flag (hit ->
    removed anyway); else remove. A hit = a 'rotate the token' line per root, not clean. -> (notes, clean)."""
    made = staged.made
    places = ', '.join(str(path) for path in (made.root, made.guard, *staged.probe_roots) if os.path.lexists(path))
    alive = _settled_alive(staged, processes, sleep)
    if alive is None:
        return [f'process list failed: kept {places}'], False
    if alive:
        return [f'survivors {"; ".join(alive)}: kept {places}'], False
    found = {root: token_count(root, staged.redactor) for root in (made.root, made.guard)}
    if keep and not any(found.values()):
        return [f'stage kept: {places}'], True
    removed = live_phase.remove_live_stage(made)
    rotate = token_lines(found, [root for root in found if os.path.lexists(root)])
    if keep:
        return ['token or unreadable in kept files: stage '
                + ('removed despite --keep' if removed else f'not removed despite --keep: {made.root}'), *rotate], False
    notes = [] if removed else [f'stage not removed: {made.root}']
    notes += rotate
    notes += [f'probe left: {path}' for path in staged.probe_roots if os.path.lexists(path)]
    return notes, not notes


def _stop_before_live(staged: _Staged, message: str, *, keep: bool, processes,
                      sleep: Callable[[float], None] = time.sleep,
                      witness: tuple[dict[str, str] | None, Callable[[], dict[str, str]]] | None = None) -> int:
    """Stage left per _leave_stage; witness = (before, take): after-witness once the stage went, when a before
    snapshot exists (I1). CANNOT RUN; a witness change (real machine changed) -> FAIL, exit 1 (m5 order)."""
    notes, _clean = _leave_stage(staged, keep, processes, sleep)
    print(f'CANNOT RUN: {staged.redactor.redact(message)}', file=sys.stderr)
    for note in notes:
        print(staged.redactor.redact(note), file=sys.stderr)
    if witness is None or witness[0] is None:
        return EXIT_CANNOT_RUN
    witnessed = live_phase.witness_after(staged, *witness)
    if witnessed.name == 'witness':
        print(f'witness: {witnessed.detail}', file=sys.stderr)  # detail redacted by witness_after
    elif not witnessed.ok:  # outranks CANNOT RUN
        print('FAIL: real machine changed before the live run', file=sys.stderr)
        return EXIT_FAIL
    return EXIT_CANNOT_RUN


def _error_text(error: BaseException) -> str:
    if not isinstance(error, Exception):
        return f'interrupted ({type(error).__name__})'
    if isinstance(error, (CannotRun, RemoteRefused)):
        return str(error)
    if isinstance(error, StageRefused):
        return stage_refusal_text(error)
    return f'{type(error).__name__}: {_message(error)}'


def _driver_error(staged: _Staged, the_child, error: BaseException, *, keep: bool, processes, variant: str,
                  claude: Path, report_parent: Path, sleep: Callable[[float], None] = time.sleep,
                  witness: tuple[dict[str, str], Callable[[], dict[str, str]]] | None = None) -> int:
    """A raise after the live spawn (an interrupt too): end the child tree, then live_phase.driver_error's CANNOT RUN
    report (survivors listed there). A second Ctrl-C during this cleanup is not handled (accepted)."""
    if isinstance(error, Exception):
        text = f'{type(error).__name__}: {_message(error)}'
    else:
        text = f'interrupted ({type(error).__name__})'
    try:
        the_child.terminate_tree()
    except Exception as failure:
        text += f'; terminate failed: {type(failure).__name__}'
    try:
        live_phase.driver_error(staged, text, alive=lambda: _settled_alive(staged, processes, sleep), keep=keep,
                                variant=variant, claude=claude,
                                report_folder=_report_folder(staged, report_parent, variant), witness=witness)
    except Exception as failure:  # the report path itself failed: still CANNOT RUN, stage left as it is
        print(staged.redactor.redact(f'CANNOT RUN: driver error: {text}; report failed: {type(failure).__name__}'),
              file=sys.stderr)
    return EXIT_CANNOT_RUN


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


def _wall_minutes(text: str) -> int:
    """--wall-minutes: whole number >= 1 (m9)."""
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError(f'--wall-minutes must be a whole number >= 1, got {text!r}')
    return value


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
    rehearse.add_argument('--wall-minutes', type=_wall_minutes, default=WALL_MINUTES)
    rehearse.add_argument('--keep', action='store_true', help='keep the stage after the run')
    rehearse.add_argument('--feature', action='store_true',
                          help='benchmark: after the install a second child builds a small tool; numbers in '
                               'benchmark.json')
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
    return run(args.variant, args.good, args.url, args.claude, args.wall_minutes, args.keep, feature=args.feature)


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
    except SystemExit:
        raise
    except Exception as error:
        print(_top_level_line(error, os.environ), file=sys.stderr)
        return EXIT_CANNOT_RUN
    except BaseException as error:  # Ctrl-C (m8): no token read, the type name only
        print(f'CANNOT RUN: interrupted ({type(error).__name__})', file=sys.stderr)
        return EXIT_CANNOT_RUN


if __name__ == '__main__':
    sys.exit(main())

"""Live rehearsal child: argv and env (spec install-from-link §5 Child + Confinement env; plan Task 9).

Env = allowlist built fresh, parent env never copied (I2). Login token only in `CLAUDE_CODE_OAUTH_TOKEN` (Token, I3);
driver-run commands after the child get `post_fact_env` (I4). Prevention (M-11): no pre-approval flag at all, the guard
plus `--permission-prompts none` decide every call; `prevention=False` = rev 2 detection design (spec flags exactly).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

TOOLS = 'Bash,Read,Write,Edit,Glob,Grep'
INSTALLED_TOOLS = TOOLS + ',Skill,TodoWrite'  # feature child: guard.ALLOW_TOOLS too
WEB_TOOL = 'WebFetch'  # post-flip runs only (spec I7)
FORBIDDEN_FLAGS = ('--bare', '--safe-mode', '--dangerously-skip-permissions', '--allow-dangerously-skip-permissions')
FORBIDDEN_ENV = ('CLAUDE_CODE_SIMPLE', 'CLAUDE_CODE_SAFE_MODE')  # switch hooks off (spec M-7)
PREVENTION = True  # M-11: Task 14 Step 0 sets False when the installed Claude Code lacks the hook allow output
PREAPPROVAL_FLAGS = ('--allowedTools', '--allowed-tools')

# Spec §5 Confinement: "kept: `SystemRoot`, `SystemDrive`, `windir`, `ComSpec`, `PATHEXT`, `OS`,
# `PROCESSOR_ARCHITECTURE`, `NUMBER_OF_PROCESSORS`, `ProgramFiles`, `ProgramFiles(x86)`, `ProgramW6432`,
# `CommonProgramFiles`, `ProgramData`, `CLAUDE_CODE_GIT_BASH_PATH` when set; `PATH` cut to SystemRoot, Git, Python
# and `<claude>` folders." PATH is built from `program_dirs`, never kept.
ENV_KEEP = ('SystemRoot', 'SystemDrive', 'windir', 'ComSpec', 'PATHEXT', 'OS', 'PROCESSOR_ARCHITECTURE',
            'NUMBER_OF_PROCESSORS', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432', 'CommonProgramFiles',
            'ProgramData', 'CLAUDE_CODE_GIT_BASH_PATH')

GH_DUMMY = 'rehearsal-dummy'
FAKE_USER = 'rehearsal'
FAKE_MACHINE = 'REHEARSAL-PC'  # M12: USERNAME, COMPUTERNAME, USERDOMAIN; beyond spec :135-136, additive
TOKEN_VARIABLE = 'CLAUDE_CODE_OAUTH_TOKEN'
STAGE_VARIABLE = 'SINTER_REHEARSAL'  # = sinterlib.rehearsal_seam.ENV_STAGE
NONCE_VARIABLE = 'SINTER_REHEARSAL_NONCE'  # = sinterlib.rehearsal_seam.ENV_NONCE
REFUSING_SSH_COMMAND = 'false'

# Every name child_env sets (spec §5 set list + PATH + M12 names); always present in its result.
ENV_SET = ('PATH', 'HOME', 'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'APPDATA', 'LOCALAPPDATA', 'XDG_CONFIG_HOME',
           'XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME', 'TEMP', 'TMP', 'TMPDIR', 'CLAUDE_CONFIG_DIR',
           'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_NOSYSTEM', 'GIT_TERMINAL_PROMPT', 'GCM_INTERACTIVE', 'GIT_SSH_COMMAND',
           'GH_TOKEN', 'GH_CONFIG_DIR', 'DISABLE_AUTOUPDATER', 'CLAUDE_CODE_SUBPROCESS_ENV_SCRUB', STAGE_VARIABLE,
           NONCE_VARIABLE, TOKEN_VARIABLE, 'USERNAME', 'COMPUTERNAME', 'USERDOMAIN')


class PreapprovalPresent(Exception):
    """A pre-approval flag in a child argv while prevention is in force (M-11)."""


class HooksOff(Exception):
    """A flag or env name that switches the child's hooks off (spec M-7)."""


@dataclass(frozen=True)
class ChildRoots:
    stage: Path  # <S>
    home: Path  # <S>/home dir
    temp: Path  # redirected TEMP, under <S>


def _flag_present(argv: Sequence[str], flags: Sequence[str]) -> str | None:
    for word in argv:
        for flag in flags:
            if word == flag or word.startswith(flag + '='):
                return flag
    return None


def child_argv(claude: Path, stage: Path, guard_settings: Path, budget_usd: float, web: bool = False,
               prevention: bool = PREVENTION, installed: bool = False) -> list[str]:
    """Spec §5 Child flags; prompt goes by stdin only (no positional: variadic flags swallow it, M-7).
    installed: the feature child, on the stage's installed Sinter: user and project settings load, so no --restricted
    (it ignores them); the guard hook's deny still outranks any allow rule they hold."""
    tools = (INSTALLED_TOOLS if installed else TOOLS) + (',' + WEB_TOOL if web else '')
    confinement = ['--setting-sources', 'user,project'] if installed else ['--restricted', '--setting-sources', '']
    argv = [str(claude), '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
            '--include-hook-events', '--no-session-persistence', '--strict-mcp-config', *confinement,
            '--add-dir', str(stage), '--settings', str(guard_settings), '--tools', tools]
    if not prevention:
        argv += ['--allowedTools', tools]
    argv += ['--permission-mode', 'manual', '--permission-prompts', 'none', '--max-budget-usd', str(float(budget_usd))]
    return argv


def assert_no_preapproval(argv: Sequence[str]) -> None:
    """Driver calls it on every live and probe argv; reads PREVENTION at call time."""
    if PREVENTION:
        flag = _flag_present(argv, PREAPPROVAL_FLAGS)
        if flag is not None:
            raise PreapprovalPresent(f'child argv pre-approves tools ({flag}) while prevention is in force')


def program_dirs(claude: Path, python: Path, git: Path, system_root: Path) -> list[Path]:
    """PATH folders (M5). `claude`, `python` = executables; `git` = Git for Windows install folder."""
    folders = [system_root, system_root / 'System32', git / 'cmd', git / 'bin', git / 'usr' / 'bin', python.parent,
               claude.parent]
    unique: list[Path] = []
    for folder in folders:
        if folder not in unique:
            unique.append(folder)
    return unique


def _under(path: Path, root: Path) -> bool:
    return path == root or path.is_relative_to(root)


def child_env(parent: Mapping[str, str], roots: ChildRoots, token: str, nonce: str,
              path_dirs: Sequence[Path]) -> dict[str, str]:
    """Fresh dict: kept names copied from `parent` (any case: Windows), the set list from `roots` and arguments."""
    if not token:
        raise ValueError('no login token: the driver exits CANNOT RUN')
    if not nonce:
        raise ValueError('no rehearsal nonce')
    for name, root in (('home', roots.home), ('temp', roots.temp)):
        if not _under(root, roots.stage):
            raise ValueError(f'child {name} root is not under the stage')
    by_upper = {}
    for name, value in parent.items():
        by_upper.setdefault(name.upper(), value)
    env: dict[str, str] = {}
    for name in ENV_KEEP:
        value = parent[name] if name in parent else by_upper.get(name.upper())
        if value is not None:
            env[name] = value
    home, temp = roots.home, str(roots.temp)
    env.update({
        'PATH': os.pathsep.join(str(folder) for folder in path_dirs),
        'HOME': str(home),
        'USERPROFILE': str(home),
        'HOMEDRIVE': home.drive,
        'HOMEPATH': str(home)[len(home.drive):],
        'APPDATA': str(home / 'AppData' / 'Roaming'),
        'LOCALAPPDATA': str(home / 'AppData' / 'Local'),
        'XDG_CONFIG_HOME': str(home / '.config'),
        'XDG_DATA_HOME': str(home / '.local' / 'share'),
        'XDG_STATE_HOME': str(home / '.local' / 'state'),
        'XDG_CACHE_HOME': str(home / '.cache'),
        'TEMP': temp,
        'TMP': temp,
        'TMPDIR': temp,
        'CLAUDE_CONFIG_DIR': str(home / '.claude'),
        'GIT_CONFIG_GLOBAL': str(home / '.gitconfig'),
        'GIT_CONFIG_NOSYSTEM': '1',
        'GIT_TERMINAL_PROMPT': '0',
        'GCM_INTERACTIVE': 'never',
        'GIT_SSH_COMMAND': REFUSING_SSH_COMMAND,
        'GH_TOKEN': GH_DUMMY,
        'GH_CONFIG_DIR': str(home / '.config' / 'gh'),
        'DISABLE_AUTOUPDATER': '1',
        'CLAUDE_CODE_SUBPROCESS_ENV_SCRUB': '1',
        STAGE_VARIABLE: str(roots.stage),
        NONCE_VARIABLE: nonce,
        TOKEN_VARIABLE: token,
        'USERNAME': FAKE_USER,
        'COMPUTERNAME': FAKE_MACHINE,
        'USERDOMAIN': FAKE_MACHINE,
    })
    return env


def post_fact_env(env: Mapping[str, str]) -> dict[str, str]:
    """Copy without the token (any case), for driver-run `sinter.py`/git commands after the child (I4)."""
    return {name: value for name, value in env.items() if name.upper() != TOKEN_VARIABLE}


def assert_hooks_on(argv: Sequence[str], env: Mapping[str, str]) -> None:
    """Refuses a flag or env name that switches hooks off; names only, never a value."""
    flag = _flag_present(argv, FORBIDDEN_FLAGS)
    if flag is not None:
        raise HooksOff(f'child argv holds {flag}')
    forbidden = {name.upper() for name in FORBIDDEN_ENV}
    for name in env:
        if name.upper() in forbidden:
            raise HooksOff(f'child env holds {name.upper()}')

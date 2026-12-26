"""Commands of a test map: placeholders ({python}, {node}, {knowledge}, {junit}, {basetemp}) expanded and the program
found.
Split from testing.py (its size limit); testing.py re-exports every name."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Mapping, Sequence

from git_start import find_program

WINDOWS = os.name == 'nt'
SKILL_DIR = Path(__file__).resolve().parent  # testing's own skill folder; tests patch it
KNOWLEDGE_MISSING = 'knowledge.py not found beside the testing skill: install the knowledge skill'

ENV_PREFIX = 'SINTER_'
OLD_ENV_PREFIX = 'CIDE_'  # reader: a setting an old install's user set by hand keeps working
_NOTED_OLD_ENV: set[str] = set()  # old names already reported on stderr in this process


def env_value(env: Mapping[str, str], suffix: str, prefix: str = ENV_PREFIX, old: str = OLD_ENV_PREFIX) -> str | None:
    """A setting a person sets by hand: `prefix`+`suffix`, else an old install's `old`+`suffix` (one stderr line per
    process per name). Runner-internal and test-only names are read directly, never through here."""
    def find(name: str) -> str | None:
        if name in env:
            return env[name]
        if os.name == 'nt':  # Windows names are case-insensitive; a plain dict may hold `Path` for `PATH`
            for key, found in env.items():
                if key.upper() == name.upper():
                    return found
        return None

    value = find(prefix + suffix)
    if value is not None or old == prefix:
        return value
    value = find(old + suffix)
    if value is not None and old + suffix not in _NOTED_OLD_ENV:
        _NOTED_OLD_ENV.add(old + suffix)
        print(f'{old}{suffix} is the old name of {prefix}{suffix}: set {prefix}{suffix} instead.', file=sys.stderr)
    return value


def _env_get(env: Mapping[str, str], key: str) -> str | None:
    if key in env:
        return env[key]
    if WINDOWS:  # Windows names are case-insensitive; a plain dict may hold `Path`
        for name, value in env.items():
            if name.upper() == key.upper():
                return value
    return None


def _node_fallbacks() -> tuple[str, ...]:
    """VS Code's own runtime, run as node with ELECTRON_RUN_AS_NODE=1 (mods/README.md)."""
    if sys.platform == 'darwin':
        return ('/Applications/Visual Studio Code.app/Contents/MacOS/Electron',)
    if sys.platform.startswith('linux'):
        return ('/usr/share/code/code',)
    if WINDOWS:
        found = []
        for variable, parts in (('LOCALAPPDATA', ('Programs', 'Microsoft VS Code', 'Code.exe')),
                                ('ProgramFiles', ('Microsoft VS Code', 'Code.exe'))):
            base = os.environ.get(variable)
            if base:
                found.append(os.path.join(base, *parts))
        return tuple(found)
    return ()


NODE_FALLBACKS: tuple[str, ...] = _node_fallbacks()  # tests patch this to ()


def _resolve_node(env: Mapping[str, str]) -> tuple[str, dict[str, str]] | None:
    explicit = env_value(env, 'NODE')
    if explicit:
        return explicit, {}
    search = _env_get(env, 'PATH')
    node = find_program('node', path=search)
    if node:
        return node, {}
    candidates: list[str] = []
    if WINDOWS:
        code = find_program('code', path=search)  # <VS Code>/bin/code.cmd -> <VS Code>/Code.exe
        if code:
            candidates.append(os.path.join(os.path.dirname(os.path.dirname(code)), 'Code.exe'))
    candidates.extend(NODE_FALLBACKS)
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate, {'ELECTRON_RUN_AS_NODE': '1'}
    return None


def _find_bash(env: Mapping[str, str]) -> str | None:
    """Git's bash on Windows: SINTER_BASH, else next to git (…/Git/cmd/git.exe -> …/Git/bin/bash.exe), else a bash on
    PATH that is not the WSL launcher in System32 (it runs a Linux distribution, not this checkout)."""
    explicit = env_value(env, 'BASH')
    if explicit:
        return explicit if os.path.isfile(explicit) else None
    search = _env_get(env, 'PATH')
    git = find_program('git', path=search)
    if git:
        for relative in (('..', 'bin', 'bash.exe'), ('..', '..', 'bin', 'bash.exe')):
            candidate = os.path.normpath(os.path.join(os.path.dirname(git), *relative))
            if os.path.isfile(candidate):
                return candidate
    found = find_program('bash', path=search)
    if found and os.path.normcase(os.path.dirname(found)) != os.path.normcase(
            os.path.join(_env_get(env, 'SystemRoot') or r'C:\Windows', 'System32')):
        return found
    return None


def knowledge_script(skill_dir: Path | None = None) -> str | None:
    """knowledge.py beside testing's own skill: installed `<skills>/knowledge/knowledge.py`, else the repo's
    `<skills>/knowledge/skill/knowledge.py`; None when neither is a file."""
    here = skill_dir if skill_dir is not None else SKILL_DIR
    for candidate in (here.parent / 'knowledge' / 'knowledge.py',
                      here.parent.parent / 'knowledge' / 'skill' / 'knowledge.py'):
        if candidate.is_file():
            return str(candidate)
    return None


def resolve_argv(argv: Sequence[str], env: Mapping[str, str], junit: Path | None,
                 root: Path | None = None, basetemp: Path | None = None
                 ) -> tuple[list[str], dict[str, str]] | None:
    """Placeholders expanded ({python}, {node}, {knowledge}, {junit}, {basetemp}), argv[0] found with find_program (Windows CreateProcess
    finds only .exe: npm.cmd), plus the extra env the program needs. None = cannot start. An argv[0] with a folder
    (`scripts/x.sh`) is the repo's own program: taken from root, never the cwd (run from a subfolder)."""
    resolved: list[str] = []
    extra_env: dict[str, str] = {}
    node: tuple[str, dict[str, str]] | None = None
    for element in argv:
        if '{python}' in element:
            element = element.replace('{python}', sys.executable)
        if '{knowledge}' in element:
            knowledge = knowledge_script()
            if knowledge is None:
                return None
            element = element.replace('{knowledge}', knowledge)
        if '{junit}' in element:
            if junit is None:
                return None
            element = element.replace('{junit}', str(junit))
        if '{basetemp}' in element:  # the target's own pytest temp folder: <temp>/sinter-tests/<project>/<target>
            if basetemp is None:
                return None
            element = element.replace('{basetemp}', str(basetemp))
        if '{node}' in element:
            if node is None:
                node = _resolve_node(env)
                if node is None:
                    return None
                extra_env.update(node[1])
            element = element.replace('{node}', node[0])
        resolved.append(element)
    if not resolved or not resolved[0]:
        return None
    program = resolved[0]
    separators = ('/', '\\') if WINDOWS else ('/',)
    if root is not None and not os.path.isabs(program) and any(mark in program for mark in separators):
        program = os.path.join(root, program)
    if WINDOWS and program.lower().endswith('.sh') and os.path.isfile(program):
        bash = _find_bash(env)  # Windows cannot exec a shebang script
        if bash is None:
            return None
        return [bash, program.replace('\\', '/'), *resolved[1:]], extra_env
    found = find_program(program, path=_env_get(env, 'PATH'))
    if found is None:
        return None
    resolved[0] = found
    return resolved, extra_env


def cannot_start_reason(argv: Sequence[str], env: Mapping[str, str]) -> str:
    if any('{knowledge}' in element for element in argv) and knowledge_script() is None:
        return KNOWLEDGE_MISSING
    if any('{node}' in element for element in argv) and _resolve_node(env) is None:
        return 'node not found: set SINTER_NODE or put node on PATH'
    if WINDOWS and argv[0].lower().endswith('.sh'):
        return 'bash not found: set SINTER_BASH to Git for Windows\'s bash.exe'
    return f'program not found: {argv[0]}'

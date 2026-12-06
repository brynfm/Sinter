"""Claude Code SessionStart hook, matcher "startup": one line when this machine differs from CIDE, else nothing.

Runs the installed copy of the status code under -I, <cide> only data: a hook runs outside a Bash sandbox, and
sandboxed Bash may write <cide>, so code from there would escape it. No copy yet: nothing.

Then, after that line, one more when cwd is a git work tree without a CIDE marker, or an empty folder (project_nudge).
Then, only for a session that starts on Fable, one more when the Fable week is past its share (fable_line, j116 D7).
Data only on cwd: stat and scandir, nothing in it is opened, read or run.

Never in a session's way: any failure, or a status slower than the budget, prints nothing (the entry's own
timeout is 5 s; this keeps it to about 1)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

BUDGET_SECONDS = 1.0
NUDGE = 'No CIDE project here: the new-project skill sets one up.'
MARKERS = ('.claude/rules/sessions.md', '.claude/session-roles', '.cide')  # at the git top (new-project skill)
WALK_LEVELS = 32  # cwd and this many parents
ROOT_DEFAULT = '{home}/dev'  # = cidelib/config.py ROOT_DEFAULT (a test pins it): this hook imports nothing from <cide>
MACHINE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*')
LIST_READ_BYTES = 64 * 1024
FABLE_SECONDS = 2.0  # `sessions.py fable --json`: a Python start and a registry read; the entry's timeout is 5 s
FABLE_ALIAS, FABLE_ID = 'fable', 'claude-fable'  # = sessions_fable.py is_fable (this hook imports nothing)


def _real(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def project_nudge(cwd: Path, home: Path, root: Path | None) -> str | None:
    """NUDGE when cwd sits in a git work tree whose top has no CIDE marker, or cwd is an empty folder; else None.
    Silent in home and in the projects root themselves, and where .git is a file (linked worktree, submodule: its
    top is in a file never read here). Git top = nearest .git at or above cwd; the walk stops at home (home's own .git
    never counts) or after WALK_LEVELS parents. stat and scandir only. Real paths computed once, the walk is lexical."""
    try:
        real_cwd, real_home = _real(cwd), _real(home)
        if real_cwd == real_home or (root is not None and real_cwd == _real(root)):
            return None
        start = Path(os.path.realpath(cwd))
        top = None
        for level, folder in enumerate((start, *start.parents)):
            if level > WALK_LEVELS or os.path.normcase(str(folder)) == real_home:
                break
            if (folder / '.git').exists():
                top = folder
                break
        if top is not None:
            if (top / '.git').is_file():
                return None
            return None if any((top / marker).exists() for marker in MARKERS) else NUDGE
        with os.scandir(cwd) as entries:
            return NUDGE if next(entries, None) is None else None
    except Exception:
        return None


def projects_root(claude: Path, home: Path, record) -> Path | None:
    """install --root as recorded, else the folder the last install used, else the recorded machine list's root
    (records from before j104), else the default; {home}, {claude}, {cide}
    expanded. Mirrors cidelib/doctor.py _recorded_root and config.py _root, which this hook cannot import. None when the
    record cannot be read; the machine name must be a plain name (no path), the list is read up to LIST_READ_BYTES."""
    try:
        cide = Path(record['cide'])
        root = record.get('root') or record.get('projects_folder')
        machine = record.get('machine')
        if not root and isinstance(machine, str) and machine:
            if machine != 'local' and not MACHINE_NAME.fullmatch(machine):
                return None
            listed = claude / 'cide' / 'machine.json' if machine == 'local' else cide / 'machines' / f'{machine}.json'
            with open(listed, 'rb') as handle:
                data = json.loads(handle.read(LIST_READ_BYTES).decode('utf-8-sig'))
            root = data.get('root') if isinstance(data, dict) else None
        if not isinstance(root, str) or not root:
            root = ROOT_DEFAULT
        for name, text in (('home', home), ('claude', claude), ('cide', cide)):
            root = root.replace('{' + name + '}', text.as_posix())
        return Path(root)
    except Exception:
        return None


def is_fable(model: object) -> bool:
    """j116 M3, the one rule: trimmed, lowercase, a trailing `[...]` dropped; `fable`, `fable-...`, or `claude-fable`."""
    if not isinstance(model, str):
        return False
    name = re.sub(r'\[[^\]]*\]$', '', model.strip().lower())
    return name == FABLE_ALIAS or name.startswith(FABLE_ALIAS + '-') or FABLE_ID in name


def fable_line(claude: Path, model: object) -> str | None:
    """j116 D7 (no-mod path): a session starting on Fable past its share hears it once. A non-Fable session never
    runs anything here. The installed sessions.py gives the verdict; any failure or a slow answer: None."""
    if not is_fable(model):
        return None
    try:
        script = claude / 'skills' / 'sessions' / 'sessions.py'
        if not script.is_file():
            return None
        done = subprocess.run([sys.executable, str(script), 'fable', '--json'], capture_output=True,
                              timeout=FABLE_SECONDS, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        verdict = json.loads(done.stdout.decode('utf-8', 'replace'))
        if not isinstance(verdict, dict) or verdict.get('verdict') != 'opus':
            return None
        return f"Fable is past its share ({verdict.get('reason', '')}): switch with /model opus."
    except Exception:
        return None


ENV_PREFIX = 'CIDE_'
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


def emit(line: str) -> None:
    sys.stdout.buffer.write((line + '\n').encode('utf-8'))
    sys.stdout.buffer.flush()


def main() -> int:
    if env_value(os.environ, 'USAGE_PROBE') == '1':
        return 0  # j74: `sessions.py usage --fable`'s headless claude, no session of the user's: nothing to say
    started = {}
    try:
        loaded = json.loads(sys.stdin.read() or '{}')
        started = loaded if isinstance(loaded, dict) else {}
    except Exception:
        pass
    try:
        record = None
        claude = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
        try:
            record = json.loads((claude / 'cide' / 'installed.json').read_text(encoding='utf-8'))
            done = subprocess.run([sys.executable, '-I', str(claude / 'cide' / 'notice' / 'cidelib' / 'notice.py'),
                                   record['cide']], capture_output=True, timeout=BUDGET_SECONDS,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            line = done.stdout.decode('utf-8', 'replace').strip()
            if done.returncode == 0 and line:
                emit(line)
        except Exception:
            pass
        # independent of the notice: its failure or timeout does not stop the nudge
        home = Path.home()
        line = project_nudge(Path(os.getcwd()), home, projects_root(claude, home, record) if record else None)
        if line:
            emit(line)
        line = fable_line(claude, started.get('model'))
        if line:
            emit(line)
    except Exception:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())

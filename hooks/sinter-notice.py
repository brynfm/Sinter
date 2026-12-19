"""Claude Code SessionStart hook, matcher "startup": one line when this machine differs from Sinter, else nothing.

Runs the installed copy of the status code under -I, <sinter> only data: a hook runs outside a Bash sandbox, and
sandboxed Bash may write <sinter>, so code from there would escape it. No copy yet: nothing.

Then, after that line, one more when cwd is a git work tree without a Sinter marker, an empty folder, or a non-empty
folder with no git above it (project_nudge).
Then, quietly, the marked-paths list (feeds trust setup) rewritten by the installed sessions.py (guard_paths, j325 R14).
Then, only for a session that starts on Fable, one more when the Fable week is past its share (fable_line, j116 D7).
Then, last, the rule-budget line (budget_line, j550 C3): stdin `source` startup and cwd in a git top (`.git` folder or
file: linked worktrees included) holding a marker, stat only (budget_wanted), else no spawn. The installed knowledge.py
(`-I -B`, never code from the project) is spawned before every other step and collected after fable_line; it prints
the line or nothing.
This hook's own access to cwd: stat and scandir, nothing in it is opened, read or run.
Start child read set (spec C3; the child's, not this hook's):
- stat/scandir: cwd and its parents up to the top walk's limits (`--cwd`); `<top>/.claude/rules/` tree; `<top>` and its
  parent folders for CLAUDE.md and CLAUDE.local.md (parents: stat only).
- opens: `*.md` under `<top>/.claude/rules/`; `<top>/CLAUDE.md`, `<top>/.claude/CLAUDE.md`, `<top>/CLAUDE.local.md`;
  `<top>/AGENTS.md` only under the fallback; their in-root `@` imports to KB's import depth; each only when its realpath
  is inside `<top>`'s realpath, a regular file, within KB's read cap. Outside the project, text only, regular files,
  same cap: `<top>/.git` (file form), the git dir's `commondir` and `HEAD`, the HEAD ref file, `packed-refs`; the
  tree's cache file (config dir).
- runs: nothing (no git, no subprocess). writes: nothing.

Never in a session's way: any failure, or a step slower than its own timeout, prints nothing for that step. Time rule
(spec C3), clock from main()'s entry: existing steps' worst case BUDGET_SECONDS + GUARD_PATHS_SECONDS + FABLE_SECONDS,
plus START_MARGIN_SECONDS, stays under EVENT_LIMIT_SECONDS (a test pins it); the budget child is collected by
EVENT_LIMIT_SECONDS - START_MARGIN_SECONDS, then killed, nothing printed."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

BUDGET_SECONDS = 1.0
NUDGE = 'No Sinter project here: the new-project skill sets one up.'
NUDGE_NO_GIT = 'No Sinter project or git repo here: say "new project" and the new-project skill sets one up.'
PROJECT_MARKER = '.sinter'  # a project folder this product set up (new-project skill)
OLD_PROJECT_MARKER = '.cide'  # reader: a project set up under the old product name still counts
WALK_LEVELS = 32  # cwd and this many parents
ROOT_DEFAULT = '{home}/dev'  # = sinterlib/config.py ROOT_DEFAULT (a test pins it): this hook imports nothing from <sinter>
MACHINE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*')
LIST_READ_BYTES = 64 * 1024
FABLE_SECONDS = 2.0  # `sessions.py fable --json`: a Python start and a registry read; the entry's timeout is 5 s
FABLE_ALIAS, FABLE_ID = 'fable', 'claude-fable'  # = sessions_fable.py is_fable (this hook imports nothing)
GUARD_PATHS_SECONDS = 1.0  # `sessions.py privacy guard-paths` (j325 F17: at most 1 s)
EVENT_LIMIT_SECONDS = 5.0  # = settings/shared.json SessionStart `startup` entry `timeout` (a test pins it)
# Interpreter start before main()'s clock, and the emit after the collect: covers a loaded machine's Python start
# (docs/evidence/j550/timings.md, contention.md); worst 0.9 + collect window stays under the 5 s entry (ruling).
START_MARGIN_SECONDS = 0.9


def markers() -> tuple[str, ...]:
    """What marks a project at the git top; built at each call so a test can set the two marker names."""
    return tuple(dict.fromkeys(('.claude/rules/sessions.md', '.claude/session-roles', PROJECT_MARKER,
                                OLD_PROJECT_MARKER)))


def _real(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def git_top(cwd: Path, home: Path) -> Path | None:
    """Nearest .git (folder or file) at or above cwd; the walk stops at home (home's own .git never counts) or after
    WALK_LEVELS parents. stat only. Real paths computed once, the walk is lexical."""
    real_home = _real(home)
    start = Path(os.path.realpath(cwd))
    for level, folder in enumerate((start, *start.parents)):
        if level > WALK_LEVELS or os.path.normcase(str(folder)) == real_home:
            return None
        if (folder / '.git').exists():
            return folder
    return None


def project_nudge(cwd: Path, home: Path, root: Path | None) -> str | None:
    """NUDGE when cwd sits in a git work tree whose top has no Sinter marker, or cwd is an empty folder; NUDGE_NO_GIT
    when no git top is found and cwd is not empty; else None.
    Silent in home and in the projects root themselves, and where .git is a file (linked worktree, submodule: its
    top is in a file never read here). Git top: git_top. stat and scandir only."""
    try:
        real_cwd = _real(cwd)
        if real_cwd == _real(home) or (root is not None and real_cwd == _real(root)):
            return None
        top = git_top(cwd, home)
        if top is not None:
            if (top / '.git').is_file():
                return None
            return None if any((top / marker).exists() for marker in markers()) else NUDGE
        with os.scandir(cwd) as entries:
            return NUDGE if next(entries, None) is None else NUDGE_NO_GIT
    except Exception:
        return None


def projects_root(claude: Path, home: Path, record) -> Path | None:
    """install --root as recorded, else the folder the last install used, else the recorded machine list's root
    (records from before j104), else the default; {home}, {claude}, {sinter}
    expanded. Mirrors sinterlib/doctor.py _recorded_root and config.py _root, which this hook cannot import. None when the
    record cannot be read; the machine name must be a plain name (no path), the list is read up to LIST_READ_BYTES."""
    try:
        sinter = Path(record['sinter'])
        root = record.get('root') or record.get('projects_folder')
        machine = record.get('machine')
        if not root and isinstance(machine, str) and machine:
            if machine != 'local' and not MACHINE_NAME.fullmatch(machine):
                return None
            listed = claude / 'sinter' / 'machine.json' if machine == 'local' else sinter / 'machines' / f'{machine}.json'
            with open(listed, 'rb') as handle:
                data = json.loads(handle.read(LIST_READ_BYTES).decode('utf-8-sig'))
            root = data.get('root') if isinstance(data, dict) else None
        if not isinstance(root, str) or not root:
            root = ROOT_DEFAULT
        for name, text in (('home', home), ('claude', claude), ('sinter', sinter)):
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


def guard_paths(claude: Path) -> str | None:
    """R14: the marked-paths list (guard-paths.json) rewritten at session start, in the session's folder (its repo
    listed). No guard reads it since the guard cut; it feeds trust setup's known projects (known_roots). A failure or a
    slow run leaves the list as it was (written by temp + replace); a slow run returns one line saying so, else None."""
    script = claude / 'skills' / 'sessions' / 'sessions.py'
    try:
        if script.is_file():
            subprocess.run([sys.executable, str(script), 'privacy', 'guard-paths'], capture_output=True,
                           timeout=GUARD_PATHS_SECONDS, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        return (f'Sinter: the marked-projects list (guard-paths.json) was not refreshed (over {GUARD_PATHS_SECONDS:g} '
                f's); trust setup may miss a project marked by hand until `python "{script.as_posix()}" privacy '
                f'guard-paths` runs.')
    except Exception:
        pass
    return None


def budget_wanted(started: dict, cwd: Path, home: Path) -> bool:
    """Spawn gate (spec C3): stdin `source` startup (not resume, compact, clear) and a git top (`.git` folder or file:
    linked worktrees included) holding a marker. stat only; the child's own walk finds the top again."""
    try:
        if started.get('source') != 'startup':
            return False
        top = git_top(cwd, home)
        return top is not None and any((top / marker).exists() for marker in markers())
    except Exception:
        return False


def budget_spawn(claude: Path, cwd: Path, collect_at: float) -> subprocess.Popen | None:
    """Starts `knowledge.py budget --start-line` from the Claude install's skills folder; absent or no time left: None.
    Its deadline = collect deadline - now - START_MARGIN_SECONDS, so it falls back to cached items itself first."""
    try:
        script = claude / 'skills' / 'knowledge' / 'knowledge.py'
        seconds = collect_at - time.monotonic() - START_MARGIN_SECONDS
        if seconds <= 0 or not script.is_file():
            return None
        return subprocess.Popen([sys.executable, '-I', '-B', str(script), 'budget', '--start-line', '--json',
                                 '--deadline-seconds', f'{seconds:.3f}', '--cwd', str(cwd)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except Exception:
        return None


def budget_line(child: subprocess.Popen | None, collect_at: float) -> str | None:
    """The child's `line` when non-empty and one line; past collect_at it is killed: None. Any failure: None."""
    if child is None:
        return None
    try:
        out, _ = child.communicate(timeout=max(0.0, collect_at - time.monotonic()))
        if child.returncode != 0:
            return None
        answer = json.loads(out.decode('utf-8'))
        line = answer.get('line') if isinstance(answer, dict) else None
        if not isinstance(line, str) or '\n' in line.strip() or '\r' in line.strip():
            return None
        return line.strip() or None
    except Exception:
        try:
            child.kill()
        except Exception:
            pass
        return None


def notice_seconds() -> float:
    """BUDGET_SECONDS; SINTER_NOTICE_SECONDS overrides it (tests: a loaded machine starts Python slower than 1 s)."""
    try:
        return float(os.environ.get('SINTER_NOTICE_SECONDS') or BUDGET_SECONDS)
    except ValueError:
        return BUDGET_SECONDS


def emit(line: str) -> None:
    sys.stdout.buffer.write((line + '\n').encode('utf-8'))
    sys.stdout.buffer.flush()


def main() -> int:
    collect_at = time.monotonic() + EVENT_LIMIT_SECONDS - START_MARGIN_SECONDS  # spec C3 time rule, from main()'s entry
    if os.environ.get('SINTER_USAGE_PROBE') == '1':  # a runner name (sessions_usage_probe sets it): no old-name fallback
        return 0  # j74: `sessions.py usage --fable`'s headless claude, no session of the user's: nothing to say
    started = {}
    try:
        loaded = json.loads(sys.stdin.read() or '{}')
        started = loaded if isinstance(loaded, dict) else {}
    except Exception:
        pass
    child = None
    try:
        record = None
        claude = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
        try:  # its own try: a cwd or home read failing here never costs the notice line below
            if budget_wanted(started, Path(os.getcwd()), Path.home()):  # spawned first: runs beside the steps below
                child = budget_spawn(claude, Path(os.getcwd()), collect_at)
        except Exception:
            pass
        try:
            record = json.loads((claude / 'sinter' / 'installed.json').read_text(encoding='utf-8'))
            done = subprocess.run([sys.executable, '-I', str(claude / 'sinter' / 'notice' / 'sinterlib' / 'notice.py'),
                                   record['sinter']], capture_output=True, timeout=notice_seconds(),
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
        line = guard_paths(claude)
        if line:
            emit(line)
        line = fable_line(claude, started.get('model'))
        if line:
            emit(line)
    except Exception:
        pass
    try:
        line = budget_line(child, collect_at)  # collected last, whatever the steps above did
        if line:
            emit(line)
    except Exception:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())

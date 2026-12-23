"""Scratch project for the hook probes (event_probe.py). Never installed; touches only the folder named.
    python setup_probe.py PATH                     create PATH (refused if it exists): git init, marker file, a copy of
                                                   event_probe.py in PATH/probe-hook/, .codex/hooks.json = base
    python setup_probe.py PATH --variant NAME      switch the project to a variant (VARIANTS); marker required
    python setup_probe.py PATH --show [--from N]   one line per log entry of PATH/probe-log.jsonl, from entry N (1-based)
    python setup_probe.py PATH --remove            delete PATH, only when it holds this script's marker file
Variants: base (seven events, one command, script restored) | script-bytes (P2: only the copied script's bytes
change) | hooks-json (P2: SessionStart timeout +1, commands unchanged) | stderr-note (P10: PreToolUse exits 0 with a
stderr line) | timeout (P3: every event sleeps past a short timeout) | missing-interpreter (P4: every event names a
python that does not exist). Every hooks.json variant is written whole from base plus its one change."""
import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PROBE = Path(__file__).resolve().parent / 'event_probe.py'
MARKER_FILE = 'sinter-probe-marker.txt'  # event_probe.MARKER_FILE
MARKER_LINE = 'Sinter codex probe scratch project (harness/codex/probes/setup_probe.py); --remove deletes this folder.'
LOG_FILE = 'probe-log.jsonl'  # event_probe.LOG_FILE
HOOK_FOLDER = 'probe-hook'
EVENTS = ('SessionStart', 'UserPromptSubmit', 'PreToolUse', 'PostToolUse', 'PermissionRequest', 'Stop', 'PostCompact')
BASE_TIMEOUT = 10  # seconds, every event in base
SHORT_TIMEOUT, SLEEP_SECONDS = 3, 8  # P3: each hook sleeps this far past its timeout
MISSING_PYTHON = 'C:/sinter-probe-missing/python.exe' if os.name == 'nt' else '/sinter-probe-missing/python3'
VARIANTS = ('base', 'script-bytes', 'hooks-json', 'stderr-note', 'timeout', 'missing-interpreter')


def _quoted(path: str) -> str:
    """sinterlib.antigravity.hook_command's rule: quote only a path holding whitespace."""
    return f'"{path}"' if any(char.isspace() for char in path) else path


def hook_command(project: Path, event: str, variant: str, interpreter: str) -> str:
    script = (project / HOOK_FOLDER / PROBE.name).as_posix()
    if variant == 'missing-interpreter':
        interpreter = MISSING_PYTHON
    words = [_quoted(interpreter), '-I', _quoted(script), '--project', _quoted(project.as_posix()), '--event', event]
    if variant == 'timeout':
        words += ['--sleep', str(SLEEP_SECONDS)]
    if variant == 'stderr-note' and event == 'PreToolUse':
        words.append('--stderr-note')
    return ' '.join(words)


def hooks_json(project: Path, variant: str, interpreter: str) -> dict:
    """{"hooks": {event: [{"hooks": [{"type", "command", "timeout"}]}]}}: harness/codex/hooks.json's shape."""
    hooks = {}
    for event in EVENTS:
        timeout = BASE_TIMEOUT
        if variant == 'timeout':
            timeout = SHORT_TIMEOUT
        elif variant == 'hooks-json' and event == 'SessionStart':
            timeout = BASE_TIMEOUT + 1
        hooks[event] = [{'hooks': [{'type': 'command', 'command': hook_command(project, event, variant, interpreter),
                                    'timeout': timeout}]}]
    return {'hooks': hooks}


def _write(path: Path, data: bytes) -> None:
    """Whole file: temp beside it, then replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _sha12(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12] if path.is_file() else 'missing'


def _interpreter() -> str:
    return Path(sys.executable).as_posix()


def has_marker(project: Path) -> bool:
    marker = project / MARKER_FILE
    try:
        return marker.is_file() and marker.read_text(encoding='utf-8').splitlines()[:1] == [MARKER_LINE]
    except (OSError, UnicodeDecodeError):
        return False


def apply_variant(project: Path, variant: str) -> list[str]:
    script = project / HOOK_FOLDER / PROBE.name
    if variant in ('base', 'script-bytes') and (variant == 'base' or not script.is_file()):
        _write(script, PROBE.read_bytes())
    if variant == 'script-bytes':
        stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
        _write(script, script.read_bytes() + f'# script-bytes variant {stamp}\n'.encode('utf-8'))
    else:
        text = json.dumps(hooks_json(project, variant, _interpreter()), indent=2) + '\n'
        _write(project / '.codex' / 'hooks.json', text.encode('utf-8'))
    return [f'variant {variant}: hooks.json sha12 {_sha12(project / ".codex" / "hooks.json")}, '
            f'script sha12 {_sha12(script)}']


def create(project: Path) -> list[str]:
    if project.exists():
        raise SystemExit(f'refused: {project} exists')
    if not project.parent.is_dir():
        raise SystemExit(f'refused: parent folder {project.parent} does not exist')
    project.mkdir()
    (project / MARKER_FILE).write_text(MARKER_LINE + '\n', encoding='utf-8')
    lines = [f'created {project.as_posix()}']
    done = subprocess.run(['git', 'init', '-q'], cwd=project, capture_output=True, text=True)
    lines.append('git init: ok' if done.returncode == 0 else f'git init failed: {done.stderr.strip()}')
    return lines + apply_variant(project, 'base')


def _clear_read_only(function, path, _error) -> None:
    os.chmod(path, stat.S_IWRITE)  # git object files are read-only on Windows
    function(path)


def remove(project: Path) -> list[str]:
    if not project.is_dir() or os.path.islink(project) or (hasattr(project, 'is_junction') and project.is_junction()):
        raise SystemExit(f'refused: {project} is not a plain folder')
    if project in (Path.home().resolve(), Path(project.anchor)) or not has_marker(project):
        raise SystemExit(f'refused: {project} does not hold the probe marker {MARKER_FILE}')
    if sys.version_info >= (3, 12):
        shutil.rmtree(project, onexc=_clear_read_only)
    else:
        shutil.rmtree(project, onerror=_clear_read_only)
    return [f'removed {project.as_posix()}']


def show(project: Path, start: int) -> list[str]:
    log = project / LOG_FILE
    if not log.is_file():
        return [f'no {LOG_FILE} yet']
    lines = []
    for number, raw in enumerate(log.read_text(encoding='utf-8').splitlines(), 1):
        if number < start:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            lines.append(f'{number}: not JSON')
            continue
        parts = [f'{number}: {entry.get("at", "?")[11:23]} {entry.get("event")}']
        for key in ('phase', 'mode', 'verdict', 'originator', 'command_text', 'stdin_error'):
            if entry.get(key) not in (None, 'base'):
                parts.append(f'{key}={entry[key]}')
        if 'keys' in entry:
            parts.append('keys=' + ','.join(entry['keys']))
        lines.append(' '.join(parts))
    return lines or [f'no entries from {start}']


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('path')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--variant', choices=VARIANTS)
    action.add_argument('--remove', action='store_true')
    action.add_argument('--show', action='store_true')
    parser.add_argument('--from', dest='start', type=int, default=1)
    args = parser.parse_args()
    project = Path(os.path.abspath(args.path))
    if args.remove:
        lines = remove(project)
    elif args.show:
        lines = show(project, args.start)
    elif args.variant:
        if not has_marker(project.resolve()):
            raise SystemExit(f'refused: {project} does not hold the probe marker {MARKER_FILE}')
        lines = apply_variant(project.resolve(), args.variant)
    else:
        lines = create(project)
    print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    sys.exit(main())

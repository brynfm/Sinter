"""`mode` (j68, spec 2026-11-10 D1, D2): autonomous project mode, switched from the user's own terminal only. The switch
lives in the project's database (`settings` keys `mode`, `dayStart`, `share`); absent = attended, which changes nothing.
Switching on writes the root CLAUDE.md's decision section from autonomous.md and installs the pre-push secret scan
hook (prepush_scan.py); off removes the section when unedited and the hook when it is ours.
Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import Refusal
from sessions_coordination import _project_lock
from sessions_files import _reading, _writing
from sessions_directory import find_caller, _terminal_caller

ATTENDED, AUTONOMOUS = 'attended', 'autonomous'
DEFAULT_DAY_START = '08:00'
_CLOCK = re.compile(r'(?:[01]\d|2[0-3]):[0-5]\d')
TEMPLATE_PATH = Path(__file__).with_name('autonomous.md')
HEADING = '## Decisions: autonomous project'
CLAUDE_MD = 'CLAUDE.md'
CLAUDE_MD_LOCK = 'claude-md.lock'
_BOM = b'\xef\xbb\xbf'
CHANGED = 'CLAUDE.md changed under me: run again'
EDITED_REFUSED = 'edited by hand: run with --rewrite to replace it'
EDITED_KEPT = 'edited by hand: remove it yourself'
SCANNER_PATH = Path(__file__).with_name('prepush_scan.py')
HOOK_NAME = 'pre-push'
HOOK_MARKER = '# cide prepush-scan'  # line 2 of our hook: install overwrites and attended removes only a marked hook
NO_PUSH_SCAN = ' (no push scan)'
PYTHON = 'python' if sys.platform == 'win32' else 'python3'  # as the hook's sh finds it on PATH
NO_GIT = ('mode autonomous needs git: the project is not a git repository, or git is missing; the pre-push secret '
          'scan cannot be installed.')


def read_mode(project: Path) -> str:
    """`autonomous` when the project's switch says so; else `attended` (never set, or damaged)."""
    with _reading(project) as conn:
        value = store.get_setting(conn, 'mode') if conn is not None else None
    return AUTONOMOUS if value == AUTONOMOUS else ATTENDED


def read_day_start(project: Path) -> str:
    with _reading(project) as conn:
        value = store.get_setting(conn, 'dayStart') if conn is not None else None
    return value if isinstance(value, str) and _CLOCK.fullmatch(value) else DEFAULT_DAY_START


def template_text() -> str:
    """The section `mode autonomous` writes (autonomous.md, beside this script)."""
    return TEMPLATE_PATH.read_text(encoding='utf-8')


def mode_label(root: Path) -> str:
    """The mode as `mode` and the board header show it: autonomous, with the CLAUDE.md section's integrity and
    ` (no push scan)` unless our pre-push hook is in place (absent, foreign, or git cannot say)."""
    if read_mode(root) == ATTENDED:
        return ATTENDED
    state = section_state(root / CLAUDE_MD, template_text())
    label = AUTONOMOUS if state == 'same' else f'{AUTONOMOUS} (section {state})'
    return label if hook_state(root) == 'ours' else label + NO_PUSH_SCAN


# -- the pre-push hook (j68 T3) ------------------------------------------------------------------------------------


def hooks_dir(project: Path) -> Path | None:
    """The folder git runs this project's hooks from (`git rev-parse --git-path hooks`: honours core.hooksPath and
    worktrees); None when git is absent or says nothing usable."""
    try:
        done = subprocess.run(['git', 'rev-parse', '--git-path', 'hooks'], cwd=project, capture_output=True, text=True)
    except OSError:
        return None
    path = done.stdout.strip()
    return (project / path).resolve() if done.returncode == 0 and path else None


def _sh_quoted(path: Path) -> str:
    """Single-quoted for sh: `$`, backticks and `"` stay literal; a `'` becomes `'\\''`."""
    return "'" + path.as_posix().replace("'", "'\\''") + "'"


def hook_text(scanner: Path) -> str:
    return (f'#!/bin/sh\n{HOOK_MARKER}\n# Installed by mode autonomous; the skill moved -> file not found -> every '
            f'push refused: switch mode autonomous again.\nexec {PYTHON} {_sh_quoted(scanner)} "$@"\n')


def chain_line(scanner: Path = SCANNER_PATH) -> str:
    return f'{PYTHON} {_sh_quoted(scanner)} "$@" || exit 1'


def _marked(hook: Path) -> bool | None:
    """True = our hook, False = another, None = none there."""
    try:
        lines = hook.read_bytes().decode('utf-8', 'replace').splitlines()
    except FileNotFoundError:
        return None
    except OSError:
        return False
    return len(lines) > 1 and lines[1].strip() == HOOK_MARKER


def hook_state(project: Path) -> str:
    """`ours`, `foreign`, `absent` or `unknown` (git cannot say where hooks live)."""
    folder = hooks_dir(project)
    if folder is None:
        return 'unknown'
    marked = _marked(folder / HOOK_NAME)
    return 'absent' if marked is None else 'ours' if marked else 'foreign'


def install_hook(project: Path, scanner: Path = SCANNER_PATH) -> str:
    """`installed` (new, or ours rewritten), or `foreign`: another hook is there and is never overwritten.
    Refusal when git cannot say where hooks live."""
    folder = hooks_dir(project)
    if folder is None:
        raise Refusal(NO_GIT)
    hook = folder / HOOK_NAME
    if _marked(hook) is False:
        return 'foreign'
    folder.mkdir(parents=True, exist_ok=True)
    hook.write_bytes(hook_text(scanner).encode('utf-8'))
    if sys.platform != 'win32':
        hook.chmod(0o755)
    return 'installed'


def remove_hook(project: Path) -> str:
    """`removed` when ours was there; `unknown` when git cannot say where hooks live; else `none` (absent or
    foreign). Only `removed` touches anything."""
    folder = hooks_dir(project)
    if folder is None:
        return 'unknown'
    if not _marked(folder / HOOK_NAME):
        return 'none'
    (folder / HOOK_NAME).unlink()
    return 'removed'


def _normal(text: str) -> list[str]:
    """Lines as compared: CRLF as LF, each line's trailing spaces cut, blank lines at the end dropped."""
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').split('\n')]
    while lines and not lines[-1]:
        lines.pop()
    return lines


def _split(data: bytes) -> tuple[bytes, bytes, bytes]:
    """(BOM or b'', the rest, the file's line ending: CRLF when any line has it, else LF)."""
    bom = _BOM if data.startswith(_BOM) else b''
    body = data[len(bom):]
    return bom, body, b'\r\n' if b'\r\n' in body else b'\n'


_TOP_HEADING = re.compile(rb'##?(?:[ \t]|$)')  # `# ` or `## ` ends the section; `### ` stays inside


def _find(body: bytes) -> tuple[int, int, bool] | None:
    """The section in `body`: (its heading line's offset, the offset after its last non-blank line, runs to EOF);
    None when absent. Blank lines after it stay outside: bytes outside the section are never touched."""
    heading = HEADING.encode('utf-8')
    offset, start, end = 0, None, 0
    for line in body.splitlines(keepends=True):
        bare = line.rstrip(b'\r\n')
        if start is None:
            if bare.rstrip() == heading:
                start, end = offset, offset + len(line)
        elif _TOP_HEADING.match(bare):
            return start, end, False
        elif bare.strip():
            end = offset + len(line)
        offset += len(line)
    return None if start is None else (start, end, True)


def _section_of(body: bytes, found: tuple[int, int, bool]) -> list[str]:
    return _normal(body[found[0]:found[1]].decode('utf-8', errors='replace'))


def _ending_length(data: bytes) -> int:
    return 2 if data.endswith(b'\r\n') else 1 if data.endswith((b'\n', b'\r')) else 0


def _separator(prefix: bytes, at_eof: bool) -> int:
    """How many bytes before the heading go with the section: the one line ending write_section put there (a blank
    line, or the end of a last line that had none); in the middle of a file only a blank line's."""
    first = _ending_length(prefix)
    if not first or at_eof:
        return first
    rest = prefix[:-first]
    return first if not rest or _ending_length(rest) else 0


def section_state(path: Path, template: str) -> str:
    """`same` (equal to the template), `edited`, or `missing` (no file, or no section in it)."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return 'missing'
    _, body, _ = _split(data)
    found = _find(body)
    if found is None:
        return 'missing'
    return 'same' if _section_of(body, found) == _normal(template) else 'edited'


def _seen(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _edit_claude_md(path: Path, change: Callable[[bytes | None], tuple[str, bytes | None]],
                    before_write: Callable[[], None] | None) -> str:
    """Read-modify-write `path` under the project's own CLAUDE.md lock. `change(bytes, or None: no file)` gives
    (result, the new bytes; None: leave the file; b'': delete it), computed whole before anything is written; a
    file changed since it was read is refused untouched. `before_write`: the tests' change in between."""
    with _project_lock(path.parent, CLAUDE_MD_LOCK,
                       'CLAUDE.md is busy (another write holds it): try again in a moment.'):
        seen = _seen(path)
        try:
            data: bytes | None = path.read_bytes()
        except FileNotFoundError:
            data = None
        result, new = change(data)
        if new is None:
            return result
        if before_write is not None:
            before_write()
        if _seen(path) != seen:
            raise Refusal(CHANGED)
        if not new:
            path.unlink()
            return result
        temporary = path.with_name(f'{path.name}.{os.getpid()}.tmp')
        try:
            temporary.write_bytes(new)
            os.replace(temporary, path)
        except OSError as error:
            raise Refusal(f'CLAUDE.md could not be written ({error.strerror or error}): run again.') from None
        finally:
            temporary.unlink(missing_ok=True)
    return result


def write_section(path: Path, template: str, rewrite: bool = False,
                  before_write: Callable[[], None] | None = None) -> str:
    """Put the template's section in CLAUDE.md: appended when absent (a new file holds it alone), in the file's line
    ending, after one separating line ending. `written` (also when already equal), `replaced` (an edited one, only
    with `rewrite`), or `refused-edited` (file untouched)."""
    lines = _normal(template)

    def change(data: bytes | None) -> tuple[str, bytes | None]:
        bom, body, ending = _split(data or b'')
        section = ending.join(line.encode('utf-8') for line in lines) + ending
        found = _find(body)
        if found is None:
            return 'written', bom + (body + ending if body else b'') + section
        if _section_of(body, found) == lines:
            return 'written', None
        if not rewrite:
            return 'refused-edited', None
        return 'replaced', bom + body[:found[0]] + section + body[found[1]:]

    return _edit_claude_md(path, change, before_write)


def remove_section(path: Path, template: str, before_write: Callable[[], None] | None = None) -> str:
    """Take a template-equal section out with its separator, restoring the bytes it was written over (a file left
    empty is deleted: it was made for the section). `removed`, `edited-kept` (file untouched), or `absent`."""
    def change(data: bytes | None) -> tuple[str, bytes | None]:
        if data is None:
            return 'absent', None
        bom, body, _ = _split(data)
        found = _find(body)
        if found is None:
            return 'absent', None
        if _section_of(body, found) != _normal(template):
            return 'edited-kept', None
        start, end, at_eof = found
        return 'removed', bom + body[:start - _separator(body[:start], at_eof)] + body[end:]

    return _edit_claude_md(path, change, before_write)


def run_mode(root: Path, env: Mapping[str, str], now: datetime, action: str | None, share: int | None,
             start: str | None, rewrite: bool) -> int:
    """Show the mode with the CLAUDE.md section's integrity (any caller), or switch it (the terminal only): on writes
    the section (`rewrite`: over an edited one), off removes it unless edited by hand."""
    if action is None:
        if share is not None or start is not None or rewrite:
            raise Refusal('--share, --start and --rewrite go with mode autonomous.')
        print(f'mode: {mode_label(find_caller(root, env, need_records=False).root)}')
        return 0
    project = _terminal_caller(root, env)
    if action == ATTENDED:
        if share is not None or start is not None or rewrite:
            raise Refusal('mode attended takes no --share, --start or --rewrite.')
        if remove_section(project / CLAUDE_MD, template_text()) == 'edited-kept':
            print(EDITED_KEPT)
        if remove_hook(project) == 'unknown':
            print(f'git cannot say where this project\'s hooks are: a pre-push scan hook (usually '
                  f'{(project / ".git" / "hooks" / HOOK_NAME).as_posix()}) may remain and keep scanning pushes; '
                  f'delete it by hand to stop it.')
        with _writing(project) as conn:
            store.set_setting(conn, 'mode', ATTENDED)
        print(f'mode: {ATTENDED}')
        return 0
    if start is not None and not _CLOCK.fullmatch(start):
        raise Refusal(f'--start is a time of day, HH:MM from 00:00 to 23:59 (got {start}).')
    if share is not None and not 1 <= share <= 100:
        raise Refusal(f'--share is a percent of the account\'s week, 1 to 100 (got {share}).')
    hooks = hooks_dir(project)
    if hooks is None:  # checked before anything changes
        raise Refusal(NO_GIT)
    if write_section(project / CLAUDE_MD, template_text(), rewrite=rewrite) == 'refused-edited':
        raise Refusal(EDITED_REFUSED)
    if install_hook(project) == 'foreign':
        print(f'{(hooks / HOOK_NAME).as_posix()} is not ours: kept, and no push scan installed. To chain the scan, add this line '
              f'to it before its own work:\n  {chain_line()}')
    with _writing(project) as conn:
        store.set_setting(conn, 'mode', AUTONOMOUS)
        if start is not None:
            store.set_setting(conn, 'dayStart', start)
        if share is not None:
            store.set_setting(conn, 'share', share)
    print(f'mode: {mode_label(project)}')
    return 0

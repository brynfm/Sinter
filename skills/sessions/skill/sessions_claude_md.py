"""The autonomous mode's files in the project (j68, spec 2026-11-10 D2, D3; T3): the root CLAUDE.md's decision section,
written from autonomous.md and removed only when unedited, and the scan hooks (privacy_hooks' pre-push and, j261,
commit-msg shims, j277 spec D7), installed, and removed only when ours. `mode_label`: the mode as `mode` and the board header show it. No command: the
switch is sessions_autonomous. Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import privacy_hooks  # the hook shims (spec D7): mode autonomous installs pre-push through them
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from outside_hook_privacy import ConfigUnreadable, read_config
from privacy_commits import mode_of
from sessions_base import Refusal
from sessions_coordination import _project_lock
from sessions_files import _reading
from sessions_mode import ATTENDED, AUTONOMOUS, read_mode

TEMPLATE_PATH = Path(__file__).with_name('autonomous.md')
HEADING = '## Decisions: autonomous project'
WRITTEN_KEY = 'sectionWritten'  # settings key: hash of the autonomous section as written (N3)
CLAUDE_MD = 'CLAUDE.md'
CLAUDE_MD_LOCK = 'claude-md.lock'
_BOM = b'\xef\xbb\xbf'
CHANGED = 'CLAUDE.md changed under me: run again'
EDITED_REFUSED = 'edited by hand: run with --rewrite to replace it'
EDITED_KEPT = 'edited by hand: remove it yourself'
SCANNER_PATH = privacy_hooks.HOOKS_PY  # the shim runs it; pre-push with privacy off = prepush_scan's path (P15)
HOOK_NAME = 'pre-push'
COMMIT_HOOK = 'commit-msg'  # j261 (audit I1): mode off it scans the message for keys and listed names
HOOK_NAMES = (HOOK_NAME, COMMIT_HOOK)
SCAN_OF = {HOOK_NAME: 'push scan', COMMIT_HOOK: 'commit scan'}
NO_PUSH_SCAN = ' (no push scan)'
NO_COMMIT_SCAN = ' (no commit scan)'
NO_GIT = ('mode autonomous needs git: the project is not a git repository, or git is missing; the pre-push secret '
          'scan cannot be installed.')


def template_text() -> str:
    """The section `mode autonomous` writes (autonomous.md, beside this script)."""
    return TEMPLATE_PATH.read_text(encoding='utf-8')


def mode_label(root: Path) -> str:
    """The mode as `mode` and the board header show it: autonomous, with the CLAUDE.md section's integrity and
    ` (no push scan)` unless our pre-push hook is in place (absent, foreign, or git cannot say), else ` (no commit
    scan)` unless our commit-msg hook is (j261; one switch fixes both). Attended with a section still in CLAUDE.md
    (kept as edited by hand): `attended (section left)`, the section still grants (D3)."""
    if read_mode(root) == ATTENDED:
        return f'{ATTENDED} (section left)' if section_state(root / CLAUDE_MD, '') != 'missing' else ATTENDED
    state = section_state(root / CLAUDE_MD, template_text(), _written_hash(root, WRITTEN_KEY))
    label = AUTONOMOUS if state == 'same' else f'{AUTONOMOUS} (section {state})'
    if hook_state(root) != 'ours':
        return label + NO_PUSH_SCAN
    return label if hook_state(root, COMMIT_HOOK) == 'ours' else label + NO_COMMIT_SCAN


# -- the scan hooks: pre-push (j68 T3), commit-msg (j261) ------------------------------------------------------------------------------------


def hooks_dir(project: Path) -> Path | None:
    """The folder git runs this project's hooks from (`git rev-parse --git-path hooks`: honours core.hooksPath and
    worktrees); None when git is absent or says nothing usable."""
    try:
        done = subprocess.run(['git', 'rev-parse', '--git-path', 'hooks'], cwd=project, capture_output=True, text=True)
    except OSError:
        return None
    path = done.stdout.strip()
    return (project / path).resolve() if done.returncode == 0 and path else None


def chain_line(project: Path | None = None, name: str = HOOK_NAME) -> str:
    """The lines a foreign hook takes, right after its shebang, to run the scan first (final review I4): pre-push reads
    git's ref lines once, feeds them to the scan, then to the hook's own work (git-lfs reads them). A hooks folder in
    the work tree or shared with other repos takes the guarded line instead (a clone or repo without the shim works as
    before)."""
    try:
        guarded = project is not None and privacy_hooks.place_of(project).guarded
    except privacy_hooks.HooksRefused:
        guarded = False
    return (privacy_hooks.guard_block if guarded else privacy_hooks.chain_block)(name)


def hook_file(project: Path, name: str = HOOK_NAME) -> Path:
    """The hook file that takes the scan's lines (husky v9: `.husky/<name>`, not its generated `.husky/_`)."""
    try:
        return privacy_hooks.place_of(project).scripts / name
    except privacy_hooks.HooksRefused:
        return (hooks_dir(project) or project / '.git' / 'hooks') / name


def hook_state(project: Path, name: str = HOOK_NAME) -> str:
    """`ours` (git runs our shim for `name`: as the hook, or through our chain or guarded line), `foreign`, `absent`
    or `unknown` (git cannot say where hooks live)."""
    if hooks_dir(project) is None:
        return 'unknown'
    try:
        return privacy_hooks.hook_state(project, name)
    except privacy_hooks.HooksRefused:
        return 'unknown'


def install_hook(project: Path, scanner: Path = SCANNER_PATH, name: str = HOOK_NAME) -> str:
    """`installed` (the shim for `name`, new or ours rewritten), `foreign`: another hook is there and is never changed
    here (chain_line shows the lines to add), or `shared`: the hooks folder is other repos' too, nothing written
    (chain_line shows the guarded lines). A work-tree hooks folder with no such hook gets the guarded one (it
    overwrites nothing). Refusal: git cannot say where hooks live, Python or the hooks script missing, a file changed
    while installing. Privacy off gains no pre-commit (P15); commit-msg scans the message mode off (j261)."""
    if hooks_dir(project) is None:
        raise Refusal(NO_GIT)
    declined: list[privacy_hooks.Change] = []

    def new_file_only(change: privacy_hooks.Change) -> bool:
        if change.before is None:
            return True
        declined.append(change)
        return False
    try:
        said = privacy_hooks.install(project, new_file_only, hooks=(name,), hooks_py=scanner)
    except privacy_hooks.NotShell:
        return 'foreign'
    except privacy_hooks.SharedHooks:
        return 'shared'
    except privacy_hooks.HooksRefused as refused:
        raise Refusal(str(refused)) from refused
    stale = [line for line in said if line.endswith(privacy_hooks.CHANGED)]
    if stale:
        raise Refusal(stale[0])
    return 'foreign' if declined else 'installed'


def _privacy_keeps(project: Path) -> bool:
    """Privacy mode on (or privacy.json unreadable: fail closed) keeps the scan shims when autonomous goes."""
    try:
        return mode_of(read_config(project))
    except ConfigUnreadable:
        return True


def remove_hook(project: Path, hooks: tuple[str, ...] = HOOK_NAMES) -> str:
    """`removed` when one of ours was there (our shim goes, our chain lines leave a foreign hook); `unknown` when git
    cannot say where hooks live, a file changed while removing, or git still runs one of ours (lines pasted by hand, a
    shared folder or a link kept); else `none` (absent, foreign, or privacy mode keeps them). A guarded line in a
    work-tree hook stays: it passes without the shim."""
    if hooks_dir(project) is None:
        return 'unknown'
    if _privacy_keeps(project):
        return 'none'
    try:
        was = [name for name in hooks if privacy_hooks.hook_state(project, name) == 'ours']
        said = privacy_hooks.uninstall(project, hooks=hooks)
        if any(line.endswith(privacy_hooks.CHANGED) for line in said) or \
                any(privacy_hooks.hook_state(project, name) == 'ours' for name in hooks):
            return 'unknown'
    except privacy_hooks.HooksRefused:
        return 'unknown'
    return 'removed' if was else 'none'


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


def _locate(body: bytes, heading_text: str = HEADING) -> tuple[tuple[int, int, bool] | None, int]:
    """The first section in `body`: (its heading line's offset, the offset after its last non-blank line, runs to
    EOF), None when absent; and how many heading lines the file holds (2+ = a copy: `edited`, T2-M2). Lines inside a
    ``` or ~~~ fence are text, never a heading (T2-M1). Blank lines after it stay outside: bytes outside the section
    are never touched. `heading_text`: the section's heading line (the autonomous one, or a privacy block's)."""
    heading = heading_text.encode('utf-8')
    offset, end, copies = 0, 0, 0
    start: int | None = None
    found: tuple[int, int, bool] | None = None
    fence: bytes | None = None
    for line in body.splitlines(keepends=True):
        bare = line.rstrip(b'\r\n')
        unindented = bare.lstrip(b' ')
        marker = unindented[:3] if len(bare) - len(unindented) <= 3 else b''
        inside = start is not None and found is None
        if fence is not None or marker in (b'```', b'~~~'):
            fence = None if fence is not None and marker == fence else fence or marker
            if inside:
                end = offset + len(line)
        elif bare.rstrip() == heading:
            copies += 1
            if start is None:
                start, end = offset, offset + len(line)
            elif inside:
                found = (start, end, False)
        elif start is not None and inside and _TOP_HEADING.match(bare):
            found = (start, end, False)
        elif inside and bare.strip():
            end = offset + len(line)
        offset += len(line)
    if start is not None and found is None:
        found = (start, end, True)
    return found, copies


def section_hash(template: str) -> str:
    """sha256 of the section as compared (_normal): stored as `sectionWritten` when `mode autonomous` writes it, so a
    section from an older template is told from one edited by hand (N3)."""
    return hashlib.sha256('\n'.join(_normal(template)).encode('utf-8')).hexdigest()


def _written_hash(project: Path, key: str) -> str | None:
    """The hash stored under `key` (WRITTEN_KEY; a privacy block's own key) when its section was written."""
    with _reading(project) as conn:
        value = store.get_setting(conn, key) if conn is not None else None
    return value if isinstance(value, str) else None


def _state(body: bytes, template: str, written: str | None,
           heading: str = HEADING) -> tuple[str, tuple[int, int, bool] | None]:
    """(`same`, `older template` (equal to `written`, the hash of what was written), `edited` or `missing`; where)."""
    found, copies = _locate(body, heading)
    if found is None:
        return 'missing', None
    if copies > 1:
        return 'edited', found
    lines = _section_of(body, found)
    if lines == _normal(template):
        return 'same', found
    if written and section_hash('\n'.join(lines)) == written:
        return 'older template', found
    return 'edited', found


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


def section_state(path: Path, template: str, written: str | None = None, heading: str = HEADING) -> str:
    """`same` (equal to the template), `older template` (equal to `written`: what `mode` last wrote), `edited`, or
    `missing` (no file, or no section in it)."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return 'missing'
    _, body, _ = _split(data)
    return _state(body, template, written, heading)[0]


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
    linked = path.is_symlink()
    target = path.resolve() if linked else path  # T2-M4: through a link to its target; os.replace keeps the link
    with _project_lock(path.parent, CLAUDE_MD_LOCK,
                       'CLAUDE.md is busy (another write holds it): try again in a moment.'):
        seen = _seen(target)
        try:
            data: bytes | None = target.read_bytes()
        except FileNotFoundError:
            data = None
        result, new = change(data)
        if new is None:
            return result
        if before_write is not None:
            before_write()
        if _seen(target) != seen:
            raise Refusal(CHANGED)
        if not new and not linked:  # a linked target is emptied, never deleted: it was not made for the section
            path.unlink()
            return result
        temporary = target.with_name(f'{target.name}.{os.getpid()}.tmp')
        try:
            temporary.write_bytes(new)
            os.replace(temporary, target)
        except OSError as error:
            raise Refusal(f'CLAUDE.md could not be written ({error.strerror or error}): run again.') from None
        finally:
            temporary.unlink(missing_ok=True)
    return result


def write_section(path: Path, template: str, rewrite: bool = False,
                  before_write: Callable[[], None] | None = None, written: str | None = None,
                  heading: str = HEADING) -> str:
    """Put the template's section in CLAUDE.md: appended when absent (a new file holds it alone), in the file's line
    ending, after one separating line ending. `written` (appended), `same` (already equal: file untouched),
    `replaced` (an older template's, `written` = its hash; an edited one only with `rewrite`), or `refused-edited`
    (file untouched)."""
    lines = _normal(template)

    def change(data: bytes | None) -> tuple[str, bytes | None]:
        bom, body, ending = _split(data or b'')
        section = ending.join(line.encode('utf-8') for line in lines) + ending
        state, found = _state(body, template, written, heading)
        if found is None:
            return 'written', bom + (body + ending if body else b'') + section
        if state == 'same':
            return 'same', None
        if state == 'edited' and not rewrite:
            return 'refused-edited', None
        return 'replaced', bom + body[:found[0]] + section + body[found[1]:]

    return _edit_claude_md(path, change, before_write)


def remove_section(path: Path, template: str, before_write: Callable[[], None] | None = None,
                   written: str | None = None, heading: str = HEADING) -> str:
    """Take a template-equal section (or an older template's, `written` = its hash) out with its separator,
    restoring the bytes it was written over (a file left empty is deleted: it was made for the section). `removed`,
    `edited-kept` (file untouched), or `absent`."""
    def change(data: bytes | None) -> tuple[str, bytes | None]:
        if data is None:
            return 'absent', None
        bom, body, _ = _split(data)
        state, found = _state(body, template, written, heading)
        if found is None:
            return 'absent', None
        if state == 'edited':
            return 'edited-kept', None
        start, end, at_eof = found
        return 'removed', bom + body[:start - _separator(body[:start], at_eof)] + body[end:]

    return _edit_claude_md(path, change, before_write)


def _read_or_none(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _put_back(path: Path, wrote: bytes | None, original: bytes | None) -> None:
    """N1: a failed switch puts CLAUDE.md back as it was, unless changed since this run wrote `wrote`."""
    def change(data: bytes | None) -> tuple[str, bytes | None]:
        return ('put back', b'' if original is None else original) if data == wrote else ('left', None)

    with contextlib.suppress(Refusal, OSError):
        _edit_claude_md(path, change, None)

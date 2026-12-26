"""The autonomous mode's files in the project: the decision section in the project's
instruction file (AGENTS.md or CLAUDE.md: instruction_files picks it), written from autonomous.md and removed only
when unedited, and the pre-push secret scan hook (privacy_hooks' pre-push shim), installed, and removed
only when ours. `mode_label`: the mode as `mode` and the board header show it. No command: the switch is
sessions_autonomous. Part of sessions.py, one module per area."""
from __future__ import annotations

import contextlib
import hashlib
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import privacy_hooks  # the hook shims (spec D7): mode autonomous installs pre-push through them
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from instruction_files import BothHold, NAMES, SHADOWING, _same_file, instruction_files, new_section_file, other_holder, \
    section_file, shadowing_file
from instruction_files import locate as _locate, normal as _normal, split as _split
from outside_hook_privacy import ConfigUnreadable, read_config
from privacy_commits import mode_of
from sessions_base import Refusal
from sessions_coordination import _project_lock
from sessions_files import _reading
from sessions_mode import ATTENDED, AUTONOMOUS, read_mode
from sessions_own_folder import outside_problem, refuse_outside
from sessions_own_store import refuse_foreign_store, store_problem

TEMPLATE_PATH = Path(__file__).with_name('autonomous.md')
HEADING = '## Decisions: autonomous project'
WRITTEN_KEY = 'sectionWritten'  # settings key: hash of the autonomous section as written (N3)
CLAUDE_MD = 'CLAUDE.md'
CLAUDE_MD_LOCK = 'claude-md.lock'  # in the project folder: one lock covers both instruction files
CHANGED = '{name} changed under me: run again'
BOTH_HOLD = '{first} and {second} both hold {heading}: keep one'
EDITED_REFUSED = 'edited by hand: run with --rewrite to replace it'
EDITED_KEPT = 'edited by hand: remove it yourself'
SCANNER_PATH = privacy_hooks.HOOKS_PY  # the shim runs it; pre-push with privacy off = prepush_scan's path (P15)
HOOK_NAME = 'pre-push'
NO_PUSH_SCAN = ' (no push scan)'
NO_GIT = ('mode autonomous needs git: the project is not a git repository, or git is missing; the pre-push secret '
          'scan cannot be installed.')


def template_text(path: Path | None = None) -> str:
    """The section a switch writes: `path`, beside this script; none given: autonomous.md, `mode autonomous`'s."""
    return (path or TEMPLATE_PATH).read_text(encoding='utf-8')


def mode_label(root: Path) -> str:
    """The mode as `mode` and the board header show it: autonomous, with the section's integrity and
    ` (no push scan)` unless our pre-push hook is in place (absent, foreign, or git cannot say). Attended with a
    section still in an instruction file (kept as edited by hand): `attended (section left)`, the section still
    grants (D3)."""
    if read_mode(root) == ATTENDED:
        return f'{ATTENDED} (section left)' if project_state(root, '') != 'missing' else ATTENDED
    state = project_state(root, template_text(), _written_hash(root, WRITTEN_KEY))
    label = AUTONOMOUS if state == 'same' else f'{AUTONOMOUS} (section {state})'
    return label if hook_state(root) == 'ours' else label + NO_PUSH_SCAN


def both_text(both: BothHold) -> str:
    return BOTH_HOLD.format(first=both.paths[0].name, second=both.paths[1].name, heading=both.heading)


def project_file(root: Path, heading: str = HEADING) -> Path:
    """The file a writer puts `heading`'s section in (instruction_files.section_file); both instruction files
    holding it -> Refusal naming both: a writer never picks one of two. One that cannot be read: refused too."""
    try:
        return section_file(root, heading)
    except BothHold as both:
        raise Refusal(both_text(both)) from None
    except OSError as error:
        raise Refusal(_unread_text(error)) from None


def _unread_text(error: OSError) -> str:
    name = Path(error.filename).name if error.filename else ' or '.join(NAMES)
    return f'{name} cannot be read ({error.strerror or error})'


def _imports_agents(root: Path) -> bool:
    """A Claude Code file in `root` imports its AGENTS.md (`@AGENTS.md`): loaded after all."""
    for name in SHADOWING:
        wanted = '@' + os.path.relpath(root / NAMES[0], (root / name).parent).replace(os.sep, '/')
        with contextlib.suppress(OSError):
            words = (root / name).read_bytes().decode('utf-8-sig', errors='replace').replace('@./', '@').split()
            if wanted in words:
                return True
    return False


def skipped_text(root: Path, heading: str, named: str) -> str | None:
    """`heading`'s section stands in an AGENTS.md Claude Code skips (a CLAUDE.md came later): it binds no Claude
    session. The words of the problem and its fix, else None. `named`: the block as the message calls it."""
    try:
        path = section_file(root, heading)
        if path.name != NAMES[0] or project_state(root, '', heading=heading) == 'missing':
            return None
    except (BothHold, OSError):
        return None
    shadow = shadowing_file(root)
    if shadow is None or _imports_agents(root):
        return None
    beside = os.path.relpath(shadow, root).replace(os.sep, '/')
    return (f'{named} is in {NAMES[0]}, which Claude Code skips because of {beside}: cut the block out of '
            f'{NAMES[0]}, the fix then writes it to {CLAUDE_MD}')


def block_problem(root: Path, heading: str, named: str) -> str | None:
    """What the check says of a block that should be there: an instruction file that cannot be read, the block gone, or
    skipped (skipped_text); None when it stands where it is loaded."""
    for path in instruction_files(root):
        try:
            path.read_bytes()
        except OSError as error:
            return f'{_unread_text(error)}, so {named} is not checked'
    if project_state(root, '', heading=heading) == 'missing':
        return f'{named} is gone from {file_label(root, heading)}'
    return skipped_text(root, heading, named)


def project_state(root: Path, template: str, written: str | None = None, heading: str = HEADING) -> str:
    """section_state of `heading`'s section in the project's instruction files. Both holding it, or a file that cannot
    be read -> `edited`: present (a reader keeps what the section turns on, privacy included), never `same`."""
    try:
        return section_state(section_file(root, heading), template, written, heading)
    except (BothHold, OSError):
        return 'edited'


def file_label(root: Path, heading: str) -> str:
    """The file name a message gives for `heading`'s section: the one it is in or goes to; both -> both names."""
    try:
        return section_file(root, heading).name
    except BothHold as both:
        return f'{both.paths[0].name} and {both.paths[1].name}'
    except OSError:  # one cannot be read: either may hold it
        return ' or '.join(NAMES)


def both_refusals(root: Path, headings: tuple[str, ...]) -> list[str]:
    """BOTH_HOLD for each heading both instruction files hold, a file that cannot be read and one that leads out of the
    project: a writer refuses before it writes anything."""
    refusals: list[str] = []
    for heading in headings:
        try:
            if problem := outside_problem(root, section_file(root, heading)):
                refusals.append(problem)
        except BothHold as both:
            refusals.append(both_text(both))
        except OSError as error:
            refusals.append(_unread_text(error))
    return list(dict.fromkeys(refusals))


# -- the pre-push hook (j68 T3) ------------------------------------------------------------------------------------


def hooks_dir(project: Path) -> Path | None:
    """The folder git runs this project's hooks from (`git rev-parse --git-path hooks`: honours core.hooksPath and
    worktrees); None when git is absent or says nothing usable."""
    # Not through git_start: it points core.hooksPath at nothing for every question, and git would answer with that.
    try:  # git writes UTF-8, never the locale code page; bytes that are not UTF-8 say nothing
        done = subprocess.run(['git', 'rev-parse', '--git-path', 'hooks'], cwd=project, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=5)
        path = done.stdout.decode('utf-8').strip()
    except (OSError, UnicodeDecodeError, subprocess.TimeoutExpired):
        return None
    return (project / path).resolve() if done.returncode == 0 and path else None


def chain_line(project: Path | None = None) -> str:
    """The lines a foreign pre-push hook takes, right after its shebang, to run the scan first (final review I4): git's
    ref lines read once, fed to the scan, then to the hook's own work (git-lfs reads them). A hooks folder in the work
    tree or shared with other repos takes the guarded line instead (a clone or repo without the shim pushes as before)."""
    try:
        guarded = project is not None and privacy_hooks.place_of(project).guarded
    except privacy_hooks.HooksRefused:
        guarded = False
    return (privacy_hooks.guard_block if guarded else privacy_hooks.chain_block)(HOOK_NAME)


def hook_file(project: Path) -> Path:
    """The pre-push file that takes the scan's lines (husky v9: `.husky/pre-push`, not its generated `.husky/_`)."""
    try:
        return privacy_hooks.place_of(project).scripts / HOOK_NAME
    except privacy_hooks.HooksRefused:
        return (hooks_dir(project) or project / '.git' / 'hooks') / HOOK_NAME


def hook_state(project: Path) -> str:
    """`ours` (git runs our pre-push shim: as the hook, or through our chain or guarded line), `foreign`, `absent` or
    `unknown` (git cannot say where hooks live)."""
    if hooks_dir(project) is None:
        return 'unknown'
    try:
        return privacy_hooks.hook_state(project, HOOK_NAME)
    except privacy_hooks.HooksRefused:
        return 'unknown'


def install_hook(project: Path, scanner: Path = SCANNER_PATH) -> str:
    """`installed` (the pre-push shim, new or ours rewritten), `foreign`: another hook is there and is never changed
    here (chain_line shows the lines to add), or `shared`: the hooks folder is other repos' too, nothing written
    (chain_line shows the guarded lines). A work-tree hooks folder with no pre-push gets the guarded one (it
    overwrites nothing). Refusal: git cannot say where hooks live, Python or the hooks script missing, a file changed
    while installing. P15: privacy off gains no commit hook, so pre-push only."""
    if hooks_dir(project) is None:
        raise Refusal(NO_GIT)
    refuse_foreign_store(project)
    declined: list[privacy_hooks.Change] = []

    def new_file_only(change: privacy_hooks.Change) -> bool:
        if change.before is None:
            return True
        declined.append(change)
        return False
    try:
        said = privacy_hooks.install(project, new_file_only, hooks=(HOOK_NAME,), hooks_py=scanner)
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
    """Privacy mode on (or privacy.json unreadable: fail closed) keeps the pre-push shim when autonomous goes."""
    try:
        return mode_of(read_config(project))
    except ConfigUnreadable:
        return True


def remove_hook(project: Path) -> str:
    """`removed` when ours was there (our shim goes, our chain lines leave a foreign hook); `unknown` when git cannot
    say where hooks live, a file changed while removing, or git still runs ours (lines pasted by hand, a shared folder
    or a link kept); else `none` (absent, foreign, or privacy mode keeps it). A guarded line in a work-tree hook
    stays: it passes without the shim."""
    if hooks_dir(project) is None or store_problem(project) is not None:
        return 'unknown'
    if _privacy_keeps(project):
        return 'none'
    try:
        was = privacy_hooks.hook_state(project, HOOK_NAME)
        said = privacy_hooks.uninstall(project, hooks=(HOOK_NAME,))
        if any(line.endswith(privacy_hooks.CHANGED) for line in said) or \
                privacy_hooks.hook_state(project, HOOK_NAME) == 'ours':
            return 'unknown'
    except privacy_hooks.HooksRefused:
        return 'unknown'
    return 'removed' if was == 'ours' else 'none'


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


def _chosen_elsewhere(path: Path, data: bytes | None, heading: str) -> bool:
    """A new section bound for `path`, chosen outside the lock, while an instruction file that appeared since makes
    another one the choice."""
    if path.name not in NAMES or (data is not None and _locate(_split(data)[1], heading)[0] is not None):
        return False
    chosen = new_section_file(path.parent)
    return chosen.name != path.name and not _same_file(path, chosen)


def _link_again(target: Path, pair: Path, temporary: Path) -> None:
    """`pair` a hard link of `target` again. Failed: said, never raised, as `target` is written."""
    try:
        os.link(target, temporary)
        os.replace(temporary, pair)
    except OSError as error:
        print(f'{target.name} is written, but {pair.name} is no longer the same file ({error.strerror or error}): '
              f'link it to {target.name} again, else it keeps the old text')


def _edit_claude_md(path: Path, change: Callable[[bytes | None], tuple[str, bytes | None]],
                    before_write: Callable[[], None] | None, heading: str | None = None) -> str:
    """Read-modify-write `path` under the project's own instruction-file lock. `change(bytes, or None: no file)` gives
    (result, the new bytes; None: leave the file; b'': delete it), computed whole before anything is written; a
    file changed since it was read is refused untouched. `heading`: the other instruction file holding that section
    is refused under the lock (two writers never leave it in both). A linked pair stays linked. `before_write`: the
    tests' change in between."""
    refuse_outside(path.parent, path)
    linked = path.is_symlink()
    pair = next((path.with_name(name) for name in NAMES if path.name in NAMES and name != path.name and
                 _same_file(path, path.with_name(name))), None)
    target = path.resolve() if linked else path  # T2-M4: through a link to its target; os.replace keeps the link
    with _project_lock(path.parent, CLAUDE_MD_LOCK,
                       f'{path.name} is busy (another write holds it): try again in a moment.'):
        if heading is not None:
            try:
                other = other_holder(path, heading)
            except OSError as error:
                raise Refusal(f'the other instruction file beside {path.name} cannot be read '
                              f'({error.strerror or error}): run again.') from None
            if other is not None:
                first, second = sorted((path, other), key=lambda item: item.name)
                raise Refusal(BOTH_HOLD.format(first=first.name, second=second.name, heading=heading))
        seen = _seen(target)
        try:
            data: bytes | None = target.read_bytes()
        except FileNotFoundError:
            data = None
        result, new = change(data)
        if new is None:
            return result
        if heading is not None and _chosen_elsewhere(path, data, heading):
            raise Refusal(CHANGED.format(name=path.name))
        if before_write is not None:
            before_write()
        if _seen(target) != seen:
            raise Refusal(CHANGED.format(name=path.name))
        if not new and not linked and pair is None:  # a linked file is emptied, never deleted: not made for the section
            path.unlink()
            return result
        temporary = target.with_name(f'{target.name}.{os.getpid()}.tmp')
        try:
            temporary.unlink(missing_ok=True)
            with open(temporary, 'xb') as handle:  # its name can be guessed: a link waiting there is not followed
                handle.write(new)
            os.replace(temporary, target)
        except OSError as error:
            raise Refusal(f'{path.name} could not be written ({error.strerror or error}): run again.') from None
        else:
            if pair is not None and not linked and not pair.is_symlink():  # a hard link: the replace split it
                _link_again(target, pair, temporary)
        finally:
            with contextlib.suppress(OSError):  # a folder or a held file there: the refusal above says so
                temporary.unlink(missing_ok=True)
    return result


def write_section(path: Path, template: str, rewrite: bool = False,
                  before_write: Callable[[], None] | None = None, written: str | None = None,
                  heading: str = HEADING) -> str:
    """Put the template's section in `path` (project_file picks it): appended when absent (a new file holds it
    alone), in the file's line ending, after one separating line ending. `written` (appended), `same` (already equal: file untouched),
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

    return _edit_claude_md(path, change, before_write, heading)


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

    return _edit_claude_md(path, change, before_write, heading)


def _read_or_none(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _put_back(path: Path, wrote: bytes | None, original: bytes | None) -> None:
    """N1: a failed switch puts the file back as it was, unless changed since this run wrote `wrote`."""
    def change(data: bytes | None) -> tuple[str, bytes | None]:
        return ('put back', b'' if original is None else original) if data == wrote else ('left', None)

    with contextlib.suppress(Refusal, OSError):
        _edit_claude_md(path, change, None)

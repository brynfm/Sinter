"""Editor extensions (j293, j48): those a machine needs (`vscode_extensions` in machines/<name>.json) against each
editor's own list of installed ones, each editor with its own command line: VS Code (`~/.vscode`, or VS Code Server's
`~/.vscode-server` on a remote host) through `code`, code-server through `code-server`. `install` shows the step;
`--apply` installs what is missing (a marketplace id through `<cli> --install-extension`, Sinter's own, sinter.sinter, through
its installer) and updates Sinter's own when Sinter's is newer. One installed but not needed is listed and removed only when
the user names it (`--remove-extension ID`, from every editor holding it): another project of theirs may use it. The
exception (spec D6): RETIRED, the packages sinter.sinter replaces (the id before the rename too), are removed once
without being named, before sinter.sinter installs, in every editor that needs it. A machine with no list has no step."""
import importlib.util
import json
import os
import posixpath
import shlex
import shutil
import stat as stat_module
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from sinterlib.config import Refusal, context_list_label, posix, read_json
from sinterlib.old_names import OLD_EXTENSION, OLD_RETIRED_EXTENSIONS
from sinterlib.process import run_bounded, which_outside_start

INSTALL, UPDATE, EXTRA = 'install', 'update', 'extra'
INSTALLER = 'mods/sinter-extension/install.py'
SINTER_EXTENSION = 'sinter.sinter'
OWN = {SINTER_EXTENSION: 'mods/sinter-extension'}  # Sinter's own: id -> its folder (package.json there gives the version)


def retired_ids(current: str, old: str, base: tuple[str, ...]) -> tuple[str, ...]:
    """`base` plus the id the product had before the rename; an old id equal to the current one is never retired."""
    return base + ((old,) if old != current else ())


# replaced by sinter.sinter; a list naming one means sinter.sinter
RETIRED = retired_ids(SINTER_EXTENSION, OLD_EXTENSION, OLD_RETIRED_EXTENSIONS)
RENAMED_EXTENSIONS = {OLD_EXTENSION: SINTER_EXTENSION}  # the rename: removed first, then the new one installs


def is_sinter_extension(name: str) -> bool:
    """sinter.sinter or an id it replaces (RETIRED), any case."""
    return name.casefold() == SINTER_EXTENSION or name.casefold() in RETIRED
CLASHING = 'cide.claude-board'  # same view container and view ids as sinter.sinter: its failed removal skips sinter.sinter
# mods/sinter-extension/install.py holds the same ids (a test keeps them equal)
KEPT = ('google.google-antigravity',)  # j215 spec D1 [22]: never offered for removal, never removed (casefold)
INSTALL_TIMEOUT_SECONDS = 600  # Sinter's own: builds its .vsix, then installs it
MARKETPLACE_TIMEOUT_SECONDS = 120  # a marketplace id: blocked egress must not hold an unattended install (j48 2b)
# Open VSX (code-server's marketplace): exact id, verified Anthropic namespace, pinned (j48 spec 3, security I4).
CLAUDE_CODE = 'anthropic.claude-code'
CLAUDE_CODE_OPEN_VSX_VERSION = '2.1.319'  # bumped at each Claude Code updates check; first install only (code-server's
# own auto-update moves it after)
# Coder's code-server module installs here; /tmp is anyone's, so only trusted by safe_tmp_binary (security I3).
TMP_CODE_SERVER_ROOT = '/tmp/code-server'
TMP_CODE_SERVER = TMP_CODE_SERVER_ROOT + '/bin/code-server'
# A remote host's install: fonts are the system's, so the chat's font goes on the computer that draws the window
# (CIDE j397). Said by install and --apply.
LOOK_ELSEWHERE = ("This is a remote host (VS Code Remote): JetBrains Mono, the chat's font, goes on the computer whose "
                  'VS Code window you look at. There, in its Sinter clone: python mods/sinter-extension/install.py, then '
                  'Developer: Reload Window.')
SKIP_NEEDS_FULL = '--skip-editor-extensions requires a full Claude Code installation.'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_OWN_UID = object()  # safe_tmp_binary's default: this process's uid, None where there is none (Windows)


@dataclass(frozen=True)
class Step:
    id: str
    action: str
    why: str = ''


@dataclass(frozen=True)
class Editor:
    name: str
    list_folder: str  # under home; its list = <list_folder>/extensions/extensions.json
    label: str


# vscode and vscode-server share `code`: the first whose list is here counts (one `code` serves one list).
EDITORS = (Editor('vscode', '.vscode', 'VS Code'), Editor('vscode-server', '.vscode-server', 'VS Code'),
           Editor('code-server', '.local/share/code-server', 'code-server'))
CODE_SERVER = EDITORS[2]


@dataclass(frozen=True)
class EditorPlan:
    editor: Editor
    installed: dict  # {id: version} from its list; {} for a code-server with no list yet
    missing: list  # Steps, INSTALL or UPDATE, in the machine list's order
    extras: list  # ids installed here but not needed
    retiring: list  # RETIRED ids installed here, only when sinter.sinter is needed (else they stay extras)
    cli: str | None  # code-server's, found by plan (it decides presence); VS Code's is looked up by apply, on work only
    note: str = ''  # other_files_line's: said in the plan, never pending work


@dataclass(frozen=True)
class Extensions:
    needed: tuple
    editors: list  # EditorPlan per editor here; [] = none here


def _list_path(home: Path, editor: Editor) -> Path:
    return home / editor.list_folder / 'extensions' / 'extensions.json'


def _entries(home: Path, editor: Editor) -> list | None:
    """The editor's own list, the entries with an id; None when its list is not here."""
    path = _list_path(home, editor)
    if not path.is_file():
        return None
    data = read_json(path, f"{editor.label}'s list of installed extensions")
    entries = data if isinstance(data, list) else []
    return [entry for entry in entries if isinstance(entry, dict) and isinstance(entry.get('identifier'), dict)
            and isinstance(entry['identifier'].get('id'), str)]


def _installed(home: Path, editor: Editor) -> dict | None:
    """The editor's {id: version}; None when its list is not here."""
    entries = _entries(home, editor)
    return None if entries is None else {entry['identifier']['id']: str(entry.get('version', '')) for entry in entries}


def _version(text: str) -> tuple:
    """'0.10.0' -> (0, 10, 0); a part's leading digits only ('2-beta' -> 2)."""
    parts = []
    for piece in text.split('.'):
        digits = piece[:len(piece) - len(piece.lstrip('0123456789'))]
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _own_version(ctx, key: str) -> str | None:
    path = ctx.sinter / OWN[key] / 'package.json'
    return str(read_json(path, f'{posix(path)}').get('version', '')) if path.is_file() else None


def _packed_sha(folder: Path) -> str | None:
    """What install.py --release recorded in this copy of the extension; None without a record."""
    path = folder / 'packed.json'
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding='utf-8'))
    return str(data.get('sha256', '')) if isinstance(data, dict) else ''


def _is_folder_name(name) -> bool:
    return isinstance(name, str) and name not in ('', '.', '..') and not any(sign in name for sign in '/\\:')


def other_files_line(sinter: Path, home: Path, editor: Editor, cli: str | None) -> str:
    """Sinter's extension at Sinter's version but with other files, which the version check never mends: one line
    naming the installer; else ''. `cli`: code-server's command as found, often off PATH. An unreadable file says nothing: a hint must not stop an install or status."""
    try:
        source = sinter / OWN[SINTER_EXTENSION]
        wanted = _packed_sha(source)
        own = [entry for entry in _entries(home, editor) or [] if entry['identifier']['id'].lower() == SINTER_EXTENSION]
        if wanted is None or not own:
            return ''
        version, place = str(own[-1].get('version', '')), own[-1].get('relativeLocation')
        if version != json.loads((source / 'package.json').read_text(encoding='utf-8')).get('version'):
            return ''
        name = place if _is_folder_name(place) else f'{SINTER_EXTENSION}-{version}'
        if _packed_sha(_list_path(home, editor).parent / name) == wanted:
            return ''
    except (OSError, ValueError, AttributeError, Refusal):
        return ''
    code = f' --code {_quoted(cli or "code-server")}' if editor is CODE_SERVER else ''
    return (f'In the Sinter folder: python {INSTALLER} --part board{code} ({editor.label} {SINTER_EXTENSION} {version} '
            f'here: same version, other files than Sinter has)')


def _quoted(argument: str, windows=os.name == 'nt') -> str:
    """One argument as pasted into this system's shell."""
    return (f'"{argument}"' if ' ' in argument else argument) if windows else shlex.quote(argument)


def other_files_lines(sinter: Path, home: Path) -> list:
    """status: other_files_line for each editor `plan` counts: code-server and the first VS Code list here."""
    here = {}
    for editor in EDITORS:
        if _list_path(home, editor).is_file():
            here.setdefault(editor.label, editor)
    lines = [other_files_line(sinter, home, editor, code_server_command(home=home) if editor is CODE_SERVER else None)
             for editor in here.values()]
    return [line for line in lines if line]


def safe_tmp_binary(path: str, env, stat=os.lstat, uid=_OWN_UID, realpath=os.path.realpath) -> bool:
    """Run /tmp's code-server only inside a Coder workspace (`CODER` set), when it resolves (its symlink followed: the
    standalone install links bin/ into lib/) to a regular file under /tmp/code-server, and when that file and every
    folder up to /tmp/code-server, on the path as named and on the real one, is this user's, not group- or
    world-writable, and no folder is a symlink (review focus 3, ledger T2-M1)."""
    if uid is _OWN_UID:
        uid = os.getuid() if hasattr(os, 'getuid') else None
    prefix = TMP_CODE_SERVER_ROOT + '/'
    if uid is None or 'CODER' not in env or not str(path).startswith(prefix):
        return False
    real = str(realpath(path))
    if not real.startswith(prefix):
        return False
    folders = []
    for start in (str(path), real):
        current = posixpath.dirname(start)
        while current.startswith(prefix):
            folders.append(current)
            current = posixpath.dirname(current)
    for current in [real] + list(dict.fromkeys(folders)) + [TMP_CODE_SERVER_ROOT]:
        try:
            info = stat(current)
        except OSError:
            return False
        is_kind = stat_module.S_ISREG(info.st_mode) if current == real else stat_module.S_ISDIR(info.st_mode)
        if not is_kind or info.st_uid != uid or info.st_mode & 0o022:
            return False
    return True


def code_server_command(env=None, home=None) -> str | None:
    """code-server's command line: on PATH, then ~/.local/bin (its standalone install), then Coder's /tmp one when
    safe_tmp_binary trusts it."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else Path(home)
    found = which_outside_start('code-server', which=lambda name: shutil.which(name, path=env.get('PATH', '')))
    if found:
        return found
    local = home / '.local' / 'bin' / 'code-server'
    if local.is_file():
        return str(local)
    return TMP_CODE_SERVER if safe_tmp_binary(TMP_CODE_SERVER, env) else None


def _editor_plan(ctx, editor: Editor, live: dict, needed: list, cli: str | None) -> EditorPlan:
    here = {name.lower(): version for name, version in live.items()}
    missing = []
    for name in needed:
        key = name.lower()
        if key not in here:
            missing.append(Step(name, INSTALL))
        elif key in OWN and (sinter := _own_version(ctx, key)) and _version(sinter) > _version(here[key]):
            missing.append(Step(name, UPDATE, f'{here[key]} here; Sinter has {sinter}'))
    wanted = {name.lower() for name in needed}
    retiring = [name for old in RETIRED for name in sorted(live, key=str.lower)
                if name.casefold() == old] if SINTER_EXTENSION in wanted else []  # RETIRED's order: CLASHING first
    extras = [name for name in sorted(live, key=str.lower)
              if name.lower() not in wanted and name.casefold() not in KEPT and name not in retiring]
    note = other_files_line(ctx.sinter, Path(ctx.values['home']), editor, cli) if SINTER_EXTENSION in wanted else ''
    return EditorPlan(editor, live, missing, extras, retiring, cli, note)


def plan(ctx) -> Extensions | None:
    needed = ctx.machine.get('vscode_extensions')
    if needed is None:
        return None
    if not isinstance(needed, list) or not all(isinstance(name, str) and name for name in needed):
        raise Refusal(f'"vscode_extensions" in {context_list_label(ctx)} must be a list of extension ids.')
    needed = list(dict.fromkeys(SINTER_EXTENSION if name.casefold() in RETIRED else name for name in needed))
    home = Path(ctx.values['home'])
    editors, vscode_counted = [], False
    for editor in EDITORS:
        live = _installed(home, editor)
        if editor is CODE_SERVER:
            cli = code_server_command(home=home)
            if live is None and cli is None:  # a fresh code-server has no list yet: its command line counts too
                continue
        elif live is None or vscode_counted:
            continue
        else:
            vscode_counted, cli = True, None
        editors.append(_editor_plan(ctx, editor, live or {}, needed, cli))
    return Extensions(tuple(needed), editors)


def missing_own_line(home: Path) -> str:
    """status (j387 5b): VS Code here (its list of installed extensions) without Sinter's own -> one line naming the
    installer, with the part an install would use; else ''."""
    for editor in EDITORS:
        try:
            live = _installed(home, editor)
        except Refusal:  # a corrupt list: status keeps its output, flags nothing
            return ''
        if editor is CODE_SERVER or live is None:
            continue
        if any(is_sinter_extension(name) for name in live):
            return ''
        part = 'board' if editor.name == 'vscode-server' else 'both'  # a remote host draws no text: no fonts
        return (f'Sinter extension: {editor.label} is here without it (no board in its side bar). In the Sinter '
                f'folder: python {INSTALLER} --part {part}')
    return ''


def _remote(ctx, extensions: Extensions) -> bool:
    """A remote host: its machine list says `"remote": true`, or the only VS Code list here is VS Code Server's. Not
    when code-server is the only editor here: its window is a browser tab, no VS Code elsewhere (ledger T2-M4)."""
    if extensions.editors and all(each.editor is CODE_SERVER for each in extensions.editors):
        return False
    return ctx.machine.get('remote') is True or any(each.editor.name == 'vscode-server' for each in extensions.editors)


def pending(extensions: Extensions | None) -> bool:
    return extensions is not None and any(each.missing or each.retiring for each in extensions.editors)


def format_lines(ctx, extensions: Extensions | None) -> list:
    if extensions is None:
        return []
    look = [f'  look     {LOOK_ELSEWHERE}'] if _remote(ctx, extensions) else []
    home = Path(ctx.values['home'])
    if not extensions.editors:
        return [f'  VS Code: no list of installed extensions here ({" or ".join(e.list_folder for e in EDITORS)}'
                f'/extensions under {posix(home)}) and no code-server command line; skipped.'] + look
    lines = []
    for each in extensions.editors:
        label = each.editor.label
        if not _list_path(home, each.editor).is_file():
            lines.append(f'  {label}: no list of installed extensions yet at {posix(_list_path(home, each.editor))} '
                         f'(a fresh one, or its extensions folder is set elsewhere): all needed ones install.')
        for name in each.retiring:
            lines.append(f'  retire   {label} {name}: replaced by {SINTER_EXTENSION}')
        for step in each.missing:
            lines.append(f'  {step.action:<8} {label} {step.id}' + (f' ({step.why})' if step.why else ''))
        if each.note:
            lines.append(f'  note     {each.note}')
        for name in each.extras:
            lines.append(f'  extra    {label} {name}: not needed here; remove it on your yes: --apply '
                         f'--remove-extension {name}')
        lines.append(f'  same     {len(extensions.needed) - len(each.missing)} of {len(extensions.needed)} {label} '
                     f'extensions needed here')
    return lines + look


def _labels(extensions: Extensions | None) -> str:
    return ' or '.join(dict.fromkeys(each.editor.label for each in extensions.editors)) if extensions and \
        extensions.editors else 'VS Code'


def check_removals(extensions: Extensions | None, remove: list):
    """Refuse a --remove-extension that names no extra in any editor: before anything is written."""
    extras = {name.lower() for each in extensions.editors for name in each.extras} if extensions else set()
    wrong = [name for name in remove if name.lower() not in extras]
    if wrong:
        raise Refusal(f'Not an extra {_labels(extensions)} extension here: ' + ', '.join(wrong) +
                      '. Nothing was written.')


def run_command(command: list, timeout: int = INSTALL_TIMEOUT_SECONDS) -> int:
    """The exit code; -1 when it cannot start or outlasts `timeout`. process.run_bounded (E-F5): code.cmd's own child
    can hold the pipe past subprocess.run's timeout."""
    done = run_bounded(command, timeout=timeout)
    return -1 if done is None else done.code


def code_command(ctx) -> str | None:
    """VS Code's command line: the board installer's search (PATH, then where VS Code installs it)."""
    installer = ctx.sinter / INSTALLER
    if not installer.is_file():
        return which_outside_start('code')
    spec = importlib.util.spec_from_file_location('sinter_vscode_installer', installer)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.find_code(sys.platform)


BARE_NAMES = ('code', 'code-server')  # VS Code's and code-server's command lines, as PATH finds them


def _shown(command: str, which=shutil.which, windows=os.name == 'nt') -> str:
    """A command line as pasted into this system's shell: its bare name when that ran or PATH finds this same file;
    else on Windows `& "<path>"` (PowerShell runs a quoted path only after `&`), elsewhere shell-quoted. install.py's
    shown() does the same."""
    name = (PureWindowsPath if windows else PurePosixPath)(command).name
    stem = name.rsplit('.', 1)[0] if windows and '.' in name else name
    if stem.casefold() in BARE_NAMES:
        found = command if name == command else which(stem)
        if found and os.path.normcase(os.path.abspath(found)) == os.path.normcase(os.path.abspath(command)):
            return stem
    return f'& "{command}"' if windows else shlex.quote(command)


def _marketplace_id(editor: Editor, name: str) -> str:
    return f'{name}@{CLAUDE_CODE_OPEN_VSX_VERSION}' if editor is CODE_SERVER and name.lower() == CLAUDE_CODE else name


def _no_cli_line(each: EditorPlan, removing: list, part: str) -> str:
    """The commands to run by hand where the editor's command line is (j48 spec 2a): retirements first."""
    if each.editor is CODE_SERVER:
        head = (f"code-server's command line was not found (looked: code-server on PATH, ~/.local/bin/code-server, "
                f'{TMP_CODE_SERVER} inside a Coder workspace when only you can write it)')
        cli, code = 'code-server', ' --code code-server'
    else:
        head, cli, code = "VS Code's command line (`code`) was not found", 'code', ''
    return head + '; run these where it is: ' + '; '.join(
        [f'{cli} --uninstall-extension {name}' for name in each.retiring]
        + [f'{cli} --install-extension {_marketplace_id(each.editor, step.id)}' for step in each.missing
           if step.id.lower() not in OWN]
        + [f'python {INSTALLER} --part {part}{code}' for step in each.missing if step.id.lower() in OWN]
        + [f'{cli} --uninstall-extension {name}' for name in removing])


def apply(ctx, extensions: Extensions | None, remove: list) -> tuple:
    """Install, update, and remove what the user named, in each editor through its own command line. Lines to print,
    and False only when Sinter's own extension or a named --remove-extension failed (j48 spec 2a-b: no editor, no command
    line, or a marketplace one that would not install, is a line and install carries on)."""
    if extensions is None:
        return [], True
    if not extensions.editors:
        return ['No VS Code or code-server here: extensions skipped.'], True
    names = {name.lower() for name in remove}
    lines, ok, reload, added = [], True, [], False
    remote = _remote(ctx, extensions)
    for each in extensions.editors:
        label = each.editor.label
        removing = [name for name in each.extras if name.lower() in names]
        if not each.missing and not removing and not each.retiring:
            continue
        part = 'board' if each.editor is CODE_SERVER or remote else 'both'  # board: no fonts, nothing here draws text
        cli = each.cli if each.editor is CODE_SERVER else code_command(ctx)
        if cli is None:
            lines.append(_no_cli_line(each, removing, part))
            continue
        changed = False  # the Reload line names only an editor where one install, update or removal took
        clashing = False  # CLASHING still here: sinter.sinter would bring the same views twice
        retired = False  # one old package removed here: a failed install then says to run it again
        for name in each.retiring:
            result = run_command([cli, '--uninstall-extension', name])
            if result == 0:
                lines.append(f'Removed {label} {name} (replaced by {SINTER_EXTENSION})')
                changed = retired = True
            else:
                lines.append(f'{label} could not remove {name} (exit {result}); remove it by hand: {_shown(cli)} '
                             f'--uninstall-extension {name}')
                ok = False
                clashing = clashing or name.casefold() == CLASHING
        for step in each.missing:
            if step.id.lower() in OWN:
                if clashing:
                    lines.append(f'{label}: {step.id} not installed while {CLASHING} is there (the same views).')
                    continue
                # --retired-done: install.py must not redo the removals above (a failure would be said twice)
                command = ctx.values['python'].split() + [str(ctx.sinter / INSTALLER), '--part', part, '--retired-done',
                                                          '--code', cli]
                result = run_command(command, INSTALL_TIMEOUT_SECONDS)
                ok = ok and result == 0
                again = '; the old extensions are removed; run the install again' if retired else ''
                lines.append(f'Installed {label} {step.id}' if result == 0 else
                             f'{label} could not install {step.id} (exit {result}){again}.')
            else:
                result = run_command([cli, '--install-extension', _marketplace_id(each.editor, step.id)],
                                     MARKETPLACE_TIMEOUT_SECONDS)
                lines.append(f'Installed {label} {step.id}' if result == 0 else
                             f'Could not install {step.id} in {label}: install it there by hand (Sinter carries on).')
            changed = changed or result == 0
        for name in removing:
            result = run_command([cli, '--uninstall-extension', name])
            ok = ok and result == 0
            lines.append(f'Removed {label} {name}' if result == 0 else
                         f'{label} could not remove {name} (exit {result}).')
            changed = changed or result == 0
        if changed:
            reload.append(label)
        added = added or bool(each.missing)
    if reload:
        lines.append(f'Reload each {" or ".join(dict.fromkeys(reload))} window to start or stop them.')
    if added and _remote(ctx, extensions):
        lines.append(LOOK_ELSEWHERE)
    return lines, ok

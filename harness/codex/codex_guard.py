"""Codex PreToolUse hook: judges a shell command with the shared Sinter guard under the Codex profile.
stdin = Codex hook payload (JSON). Deny -> reason on stderr, exit 2 (Codex blocks the call); allow -> no output, exit 0.
Fail closed: a guard file missing, broken or lacking a name, or any error while judging -> exit 2 on every command,
never allow-on-error. Not a command (non-JSON stdin naming no tool, no command field, unknown shape) -> exit 0, as the
guard allows on doubt; stdin not decodable for certain (F-2: no BOM yet NUL bytes, bad UTF-8/16/32) or non-JSON naming
tool_name/tool_input -> exit 2. Guard files load by path from this file's folder (never sys.path or the cwd); stale
copies in sys.modules are dropped first. Machine-wide state (guard proof, opt-in payload log) lives under
<home>/.codex/sinter/.
Stdlib only, Python 3.10+, runs under `python -I`."""
import codecs
import hashlib
import importlib.util
import json
import ntpath
import os
import posixpath
import re
import shlex
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

INSTALL_COMMAND = 'python sinter.py install --harness codex --apply'
BROKEN_TEXT = f'Sinter guard broken: every command refused; reinstall (`{INSTALL_COMMAND}`)'
ERROR_TEXT = 'Sinter guard: error judging this command, refused; report it'
STATE = ('.codex', 'sinter')  # under home: proof, log flag, log
LOG_FLAG = 'guard-log'
LOG_FILE = 'guard-stdin.jsonl'
PROOF_FILE = 'guard-proven.json'
# install writes these beside each other (this order); the proof hashes them
GUARD_FILES = ('guard.py', 'guard_windows.py', 'guard_requests.py', 'guard_claudefiles.py', 'guard_lexer.py',
               'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py', 'guard_git.py',
               'guard_codex_forms.py', 'guard_codex.py', 'codex_guard.py')
MODULE_NAMES = ('guard', 'guard_windows', 'guard_requests', 'guard_claudefiles', 'guard_lexer', 'guard_reader',
                'guard_shell', 'guard_git_tree', 'guard_git_refs', 'guard_git', 'guard_codex_forms', 'guard_codex')
GUARD_PARTS = ('guard_windows', 'guard_claudefiles', 'guard_requests', 'guard_lexer', 'guard_reader',  # guard.py's
               'guard_shell', 'guard_git_tree', 'guard_git_refs', 'guard_git')  # git half: shared with AG
PROOF_RULE = 'G1'
PROOF_PREFIX = 'guard G1:'
POSIX_SHELLS = ('bash', 'sh', 'zsh')
POWERSHELLS = ('pwsh', 'powershell')
QUOTE_TRIGGERS = frozenset(';&|<>()$`{}"' + chr(39))  # a word holding one (or whitespace) is quoted when joined
COMMAND_KEYS = ('cmd', 'command', 'argv', 'script', 'chars')  # each readable one judged (G-16); another shape refused
BYTE_ORDER_MARKS = ((codecs.BOM_UTF32_LE, 'utf-32'), (codecs.BOM_UTF32_BE, 'utf-32'), (codecs.BOM_UTF8, 'utf-8-sig'),
                    (codecs.BOM_UTF16_LE, 'utf-16'), (codecs.BOM_UTF16_BE, 'utf-16'))  # UTF-32 first: FF FE 00 00
SHELL_TOOL = re.compile(r'(?:^|[^a-z0-9])(?:exec_command|shell|bash|powershell|local_shell|unified_exec)$')


class GuardBroken(Exception):
    """A guard file missing, unloadable or lacking a name: its text refuses every command."""


class Unreadable(Exception):
    """A shell payload this adapter cannot read (shell tool without a readable command, a command key or workdir in
    another shape, a relative workdir with no session cwd): refused, never allowed unseen."""


def part_text(name):
    return (f'Sinter guard broken: {name}.py is missing or broken, so every command is refused; reinstall '
            f'(`{INSTALL_COMMAND}`)')


def _load(name, folder, loaded):
    """<folder>/<name>.py by path into sys.modules[name]; its bytes into loaded (the proof hashes what ran)."""
    path = folder / f'{name}.py'
    data = path.read_bytes()
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        exec(compile(data, str(path), 'exec'), module.__dict__)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    loaded[path.name] = data
    return module


def load_guard(folder):
    """(judge, guard_codex.anchored, {file name: bytes loaded}) from folder; GuardBroken(text) for any missing piece.
    anchored(session cwd) -> the CODEX profile for one payload."""
    for name in MODULE_NAMES:  # M5: a stale module (older copy, another folder) never stands in for a missing file
        sys.modules.pop(name, None)
    loaded = {}
    try:
        guard = _load('guard', folder, loaded)
    except Exception:
        raise GuardBroken(BROKEN_TEXT) from None
    missing = getattr(guard, 'MISSING_PART', None)
    if missing:
        raise GuardBroken(part_text(missing))
    if not getattr(guard, 'DIALECT_LOADED', False):
        raise GuardBroken(part_text('guard_windows'))
    for name in GUARD_PARTS:  # an older guard.py that does not report a part
        if name not in sys.modules:
            raise GuardBroken(part_text(name))
    judge, profile_class = getattr(guard, 'judge', None), getattr(guard, 'Profile', None)
    if not callable(judge) or not isinstance(profile_class, type):
        raise GuardBroken(BROKEN_TEXT)
    try:
        _load('guard_codex_forms', folder, loaded)
        codex = _load('guard_codex', folder, loaded)
    except Exception:
        raise GuardBroken(BROKEN_TEXT) from None
    anchored = getattr(codex, 'anchored', None)
    if not isinstance(getattr(codex, 'CODEX', None), profile_class) or not callable(anchored):
        raise GuardBroken(BROKEN_TEXT)
    return judge, anchored, loaded


def _quoted(word, windows):
    """One word quoted for the host shell the guard parses: PowerShell on win32, else POSIX."""
    if windows:
        return "'" + word.replace("'", "''") + "'"
    return shlex.quote(word)


def _joined(words, windows):
    """argv -> one command line; words with whitespace, quotes or shell syntax quoted. A quoted first word on
    PowerShell gets the call operator, else PowerShell reads it as a string, not a program."""
    parts = []
    for index, word in enumerate(words):
        if word and not any(char.isspace() or char in QUOTE_TRIGGERS for char in word):
            parts.append(word)
        else:
            parts.append(('& ' if windows and index == 0 else '') + _quoted(word, windows))
    return ' '.join(parts)


def _command_texts(tool_input, windows):
    """Every distinct non-empty command among COMMAND_KEYS (G-16: an empty `cmd` never hides `command`; both present
    and different -> both judged). A str as is, a list of str joined (never a `-c` part pulled out: the guard's runner
    handling parses inner text in its own dialect). Any other shape -> Unreadable (G-10)."""
    texts = []
    for key in COMMAND_KEYS:
        if key not in tool_input:
            continue
        value = tool_input[key]
        if isinstance(value, str):
            text = value
        elif isinstance(value, list) and all(isinstance(word, str) for word in value):
            text = _joined(value, windows) if value else ''
        else:
            raise Unreadable(key)
        if text.strip() and text not in texts:
            texts.append(text)
    return texts


def _in_shell(command, shell, windows):
    """The command as the named shell runs it, so the guard judges it in that shell's dialect; other/absent -> host."""
    if not isinstance(shell, str):
        return command
    name = ntpath.basename(shell.strip()).lower()
    if name.endswith('.exe'):
        name = name[:-len('.exe')]
    if name in POSIX_SHELLS:
        return f'{name} -c {_quoted(command, windows)}'
    if name in POWERSHELLS:
        return f'{name} -Command {_quoted(command, windows)}'
    if name == 'cmd':
        return f'cmd /c {command}'
    return command


def _absolute(path):
    """An absolute path on either platform: `/x`, `\\x`, `C:/x`, `C:\\x`."""
    return path.startswith(('/', '\\')) or bool(re.match(r'^[A-Za-z]:[\\/]', path))


def _where(workdir, cwd, anchor, home):
    """Where the command runs (the guard's cwd): workdir resolved against the anchor (relative -> anchor/workdir, `~`
    -> home, absolute as is); no workdir -> the payload's cwd. A workdir in another shape, drive-relative, or relative
    with no absolute session cwd -> Unreadable."""
    if workdir is None or workdir == '':
        return cwd
    if not isinstance(workdir, str) or re.match(r'^[A-Za-z]:(?![\\/])', workdir):
        raise Unreadable('workdir')
    if _absolute(workdir):
        return workdir
    if workdir == '~' or workdir.startswith(('~/', '~\\')):
        if home is None:
            raise Unreadable('workdir')
        base, rest = Path(home).as_posix(), workdir[2:]
    elif anchor:
        base, rest = anchor, workdir
    else:
        raise Unreadable('workdir')
    joined = posixpath.normpath(base.replace('\\', '/').rstrip('/') + '/' + rest.replace('\\', '/'))
    if not _absolute(joined):
        raise Unreadable('workdir')
    return joined


def decode_payload(raw):
    """F-2: stdin as text, a UTF-8/16/32 byte order mark read; None when not decodable for certain (refused)."""
    encoding = next((name for mark, name in BYTE_ORDER_MARKS if raw.startswith(mark)), 'utf-8')
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        return None
    return None if '\x00' in text else text


def read_payload(payload, platform=sys.platform, home=None):
    """Codex PreToolUse payload -> (anchor, [guard-shaped payloads {'toolCall': {'args': {'command', 'cwd'}}}]).
    anchor = top-level `cwd` when absolute (the session's folder: the only input to "which tree is this chat's own"),
    else None (no own tree). Each payload's cwd = where the command runs (_where). [] = not a command (allowed).
    Unreadable (refused, G-10): tool_name names a shell/exec tool and no command is read, or a command key, `workdir`
    or `tool_input` in a shape not read. sandbox_permissions, justification, prefix_rule and other keys are ignored:
    no special allow. platform = the host shell joined or wrapped text is quoted for."""
    if not isinstance(payload, dict):
        return None, []
    tool_name = payload.get('tool_name')
    shell_tool = isinstance(tool_name, str) and bool(SHELL_TOOL.search(tool_name.lower()))
    tool_input = payload.get('tool_input')
    if not isinstance(tool_input, dict):
        if shell_tool:
            raise Unreadable('tool_input')
        return None, []
    windows = platform == 'win32'
    texts = _command_texts(tool_input, windows)
    if not texts:
        if shell_tool:
            raise Unreadable('command')
        return None, []
    cwd = payload.get('cwd') if isinstance(payload.get('cwd'), str) and payload.get('cwd') else None
    anchor = cwd if cwd and _absolute(cwd) else None
    where = _where(tool_input.get('workdir'), cwd, anchor, home)
    shell = tool_input.get('shell')
    return anchor, [{'toolCall': {'args': {'command': _in_shell(text, shell, windows), 'cwd': where}}}
                    for text in texts]


def to_ag_payload(payload, platform=sys.platform):
    """The first guard-shaped payload read_payload finds, or None (no command, or unreadable)."""
    try:
        shaped = read_payload(payload, platform)[1]
    except Unreadable:
        return None
    return shaped[0] if shaped else None


def _log(raw, state):
    """Opt-in (<state>/guard-log exists): the raw payload as one line of guard-stdin.jsonl; errors ignored."""
    try:
        if not (state / LOG_FLAG).exists():
            return
        line = raw.decode('utf-8', 'replace').replace('\r', '').replace('\n', '')
        with open(state / LOG_FILE, 'a', encoding='utf-8', newline='\n') as log:
            log.write(line + '\n')
    except (OSError, ValueError):
        pass


def _hook_commands(node, under_pre=False, depth=0):
    """Every `command` string below a PreToolUse key, in file order."""
    if depth > 12:
        return
    if isinstance(node, dict):
        if under_pre and isinstance(node.get('command'), str):
            yield node['command']
        for key, value in node.items():
            yield from _hook_commands(value, under_pre or key == 'PreToolUse', depth + 1)
    elif isinstance(node, list):
        for item in node:
            yield from _hook_commands(item, under_pre, depth + 1)


def live_hook_command(home):
    """The PreToolUse command in <home>/.codex/hooks.json naming codex_guard.py, else its first one; None unread."""
    try:
        commands = list(_hook_commands(json.loads((Path(home) / '.codex' / 'hooks.json').read_text(encoding='utf-8'))))
    except (OSError, ValueError, RecursionError):
        return None
    return next((command for command in commands if 'codex_guard' in command), commands[0] if commands else None)


def _names_script(command, script):
    """G-17: hooks.json's command runs script: one of its absolute words, quotes stripped, is that very file."""
    try:
        words = shlex.split(command, posix=False)
        want = os.path.normcase(os.path.realpath(script))
        return any(os.path.isabs(word.strip(chr(34) + chr(39))) and os.path.normcase(
            os.path.realpath(word.strip(chr(34) + chr(39)))) == want for word in words)
    except (ValueError, OSError):
        return False


def write_proof(state, home, folder, loaded):
    """<state>/guard-proven.json: when this hook refused bare Python, which hook command and interpreter ran it, and
    the guard files' hashes (bytes this process loaded; the parts guard.py loads and this file: read from folder).
    Only when the live hooks.json command runs <folder>/codex_guard.py (G-17: a copy run by hand elsewhere proves
    nothing). Temp file + replace; any error -> no proof (never a false one)."""
    try:
        hashes = {}
        for name in GUARD_FILES:
            data = loaded.get(name)
            hashes[name] = hashlib.sha256(data if data is not None else (folder / name).read_bytes()).hexdigest()
        command = live_hook_command(home)
        if command is None or not _names_script(command, Path(folder) / 'codex_guard.py'):
            return
        record = {'at': datetime.now(timezone.utc).isoformat(), 'rule': PROOF_RULE,
                  'command': command, 'interpreter': os.path.realpath(sys.executable),
                  'hashes': hashes}
        state.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(prefix=PROOF_FILE + '.', suffix='.tmp', dir=state)
        try:
            with os.fdopen(handle, 'w', encoding='utf-8', newline='\n') as out:
                out.write(json.dumps(record, indent=2) + '\n')
            os.replace(temp, state / PROOF_FILE)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
    except Exception:
        pass


def hook_output(raw, home, platform, folder=None, prove=False):
    """(exit code, stderr text) for one stdin payload; never raises. prove: the hook process itself (main), the only
    caller that may write the guard proof."""
    try:
        home = Path(home)
        state = home.joinpath(*STATE)
        _log(raw, state)
        folder = Path(__file__).resolve().parent if folder is None else Path(folder)
        try:
            judge, anchored, loaded = load_guard(folder)
        except GuardBroken as broken:
            return 2, str(broken)
        try:
            text = decode_payload(raw)
            payload = None if text is None else json.loads(text)
        except ValueError:
            return (2, ERROR_TEXT) if re.search(r'tool_(?:name|input)', text) else (0, '')
        if text is None:
            return 2, ERROR_TEXT
        try:
            anchor, shaped = read_payload(payload, platform, home)
        except Unreadable:
            return 2, ERROR_TEXT
        profile = anchored(anchor)
        for one in shaped:
            text = judge(one, home.as_posix(), platform, profile=profile)
            if text:
                text = str(text)
                if prove and text.startswith(PROOF_PREFIX):
                    write_proof(state, home, folder, loaded)
                return 2, text
        return 0, ''
    except BaseException:
        return 2, ERROR_TEXT


def _stderr(text):
    """UTF-8 bytes, whatever the console code page (a cp1252 stderr would raise on the guard's text)."""
    sys.stderr.buffer.write((text + '\n').encode('utf-8', 'replace'))
    sys.stderr.buffer.flush()


def main():
    code, text = hook_output(sys.stdin.buffer.read(), Path.home(), sys.platform, prove=True)
    if text:
        _stderr(text)
    sys.exit(code)


if __name__ == '__main__':
    try:  # one top-level try: nothing escapes as a traceback and exit 1
        main()
    except SystemExit:
        raise
    except BaseException:
        try:
            _stderr(ERROR_TEXT)
        finally:
            sys.exit(2)

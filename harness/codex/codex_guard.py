"""Codex PreToolUse guard: judges a shell command with the shared Sinter guard under the Codex profile. hooks.json runs
the launcher (codex_hook.py), which calls hook_output; run directly, this file does the same for one payload.
stdin = Codex hook payload (JSON). Deny -> reason on stderr, exit 2 (Codex blocks the call); allow -> no output, exit 0.
Broken guard runs commands (owner word O2): a guard file missing, broken, exiting or lacking a name, or an error while
judging -> the never-read lists (LONE_JUDGES, each file loaded by itself) still refuse a command naming a tool's
login, history or chat records; any other -> exit 0 with OFF_TEXT, printed as off_answer(): only that JSON on
stdout reaches the model from a hook that exits 0. Not a command (non-JSON
stdin naming no tool, no command field, unknown shape) -> exit 0, as the guard allows on doubt; stdin not decodable for
certain (F-2: no BOM yet NUL bytes, bad UTF-8/16/32), non-JSON naming tool_name/tool_input, or an Unreadable shell
payload -> exit 2, whether the guard loads or not. Guard files load by path from this file's folder (never sys.path
or the cwd); stale copies in sys.modules are dropped first. Machine-wide state (guard proof, opt-in payload log)
lives under <home>/.codex/sinter/.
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
import time
from datetime import datetime, timezone
from pathlib import Path

INSTALL_COMMAND = 'python sinter.py install --harness codex --apply'
OFF_TEXT = 'Sinter guard OFF: {reason}; reinstall (`' + INSTALL_COMMAND + '`)'  # the command runs; off_answer warns
JUDGE_ERROR = 'error judging the command'  # OFF_TEXT reason: the guard loaded, then raised
ERROR_TEXT = 'Sinter guard: error judging this command, refused; report it'
STATE = ('.codex', 'sinter')  # under home: proof, log flag, log
LOG_FLAG = 'guard-log'
LOG_FILE = 'guard-stdin.jsonl'
PROOF_FILE = 'guard-proven.json'
LAUNCHER = 'codex_hook.py'  # what hooks.json runs (sinterlib/codex.py LAUNCHER): the proof needs it named there
# install writes these beside each other (this order); the proof hashes them
GUARD_FILES = ('guard.py', 'guard_windows.py', 'guard_requests.py', 'guard_names.py', 'guard_claudefiles.py',
               'guard_toolfiles.py', 'guard_lexer.py', 'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py',
               'guard_git.py', 'guard_codex_never.py', 'guard_codex_forms.py', 'guard_codex_probe.py',
               'guard_codex_fable.py', 'guard_codex.py', 'codex_hook.py', 'codex_guard.py')
MODULE_NAMES = ('guard', 'guard_windows', 'guard_requests', 'guard_names', 'guard_claudefiles', 'guard_toolfiles',
                'guard_lexer', 'guard_reader', 'guard_shell', 'guard_git_tree', 'guard_git_refs', 'guard_git', 'guard_codex_never',
                'guard_codex_forms', 'guard_codex_probe', 'guard_codex_fable', 'guard_codex')
CODEX_PARTS = MODULE_NAMES[MODULE_NAMES.index('guard_codex_never'):]  # loaded in this order, after guard.py
# (file, function, its arguments after command and home): the never-read lists that import no other guard file, so each
# still judges alone while the guard is broken: G10 (Claude's login, history, account), C10's never-list (Codex's own),
# G11 (the other tools' logins and chat records)
LONE_JUDGES = (('guard_claudefiles', 'claude_text_refusal', ()), ('guard_codex_never', 'never_text_refusal', ('cwd',)),
               ('guard_toolfiles', 'tool_text_refusal', ('cwd',)))
LONE_NAMES_SECONDS = 3.0  # each, for the names a path may open (guard_names.py), after its first verdict
GUARD_PARTS = ('guard_windows', 'guard_names', 'guard_claudefiles', 'guard_toolfiles', 'guard_requests', 'guard_lexer',
               'guard_reader', 'guard_shell', 'guard_git_tree', 'guard_git_refs', 'guard_git')  # git half: shared with AG
PROOF_RULE = 'PROBE'  # guard_codex.probe_refusal: $sinter-check's guard probe, refused on purpose
PROOF_PREFIX = 'guard PROBE:'
UNKNOWN_SURFACE = 'unknown'  # codex_hook.UNKNOWN_SURFACE: no surface reader passed
REPLACE_TRIES, REPLACE_WAIT_SECONDS = 5, 0.05  # proof file replace: well inside the hook's timeout
POSIX_SHELLS = ('bash', 'sh', 'zsh')
POWERSHELLS = ('pwsh', 'powershell')
QUOTE_TRIGGERS = frozenset(';&|<>()$`{}"' + chr(39))  # a word holding one (or whitespace) is quoted when joined
COMMAND_KEYS = ('cmd', 'command', 'argv', 'script', 'chars')  # each readable one judged (G-16); another shape refused
BYTE_ORDER_MARKS = ((codecs.BOM_UTF32_LE, 'utf-32'), (codecs.BOM_UTF32_BE, 'utf-32'), (codecs.BOM_UTF8, 'utf-8-sig'),
                    (codecs.BOM_UTF16_LE, 'utf-16'), (codecs.BOM_UTF16_BE, 'utf-16'))  # UTF-32 first: FF FE 00 00
NETWORK_PREFIXES = ('\\\\', '//')  # a UNC or network cwd: never marked (sinterlib/codex.py NETWORK_PREFIXES)
SHELL_TOOL = re.compile(r'(?:^|[^a-z0-9])(?:exec_command|shell|bash|powershell|local_shell|unified_exec)$')


class GuardBroken(Exception):
    """A guard file missing, unloadable or lacking a name; str() = OFF_TEXT's reason naming it."""


class Settled(Exception):
    """stdin answers itself before any judging; args = (exit code, stderr text)."""


class Unreadable(Exception):
    """A shell payload this adapter cannot read (shell tool without a readable command, a command key or workdir in
    another shape, a relative workdir with no session cwd): refused, never allowed unseen."""


def broken_reason(name):
    return f'{name}.py is missing or broken'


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
    """(judge, guard_codex.anchored, {file name: bytes loaded}) from folder; GuardBroken(reason) for any missing piece.
    anchored(session cwd) -> the CODEX profile for one payload."""
    for name in MODULE_NAMES:  # M5: a stale module (older copy, another folder) never stands in for a missing file
        sys.modules.pop(name, None)
    loaded = {}
    try:
        guard = _load('guard', folder, loaded)
    except BaseException:  # SystemExit too: a file that exits is as broken as one that raises
        raise GuardBroken(broken_reason('guard')) from None
    missing = getattr(guard, 'MISSING_PART', None)
    if missing:
        raise GuardBroken(broken_reason(missing))
    if not getattr(guard, 'DIALECT_LOADED', False):
        raise GuardBroken(broken_reason('guard_windows'))
    for name in GUARD_PARTS:  # an older guard.py that does not report a part
        if name not in sys.modules:
            raise GuardBroken(broken_reason(name))
    judge, profile_class = getattr(guard, 'judge', None), getattr(guard, 'Profile', None)
    if not callable(judge) or not isinstance(profile_class, type):
        raise GuardBroken(broken_reason('guard'))
    codex = None
    for name in CODEX_PARTS:
        try:
            codex = _load(name, folder, loaded)
        except BaseException:
            raise GuardBroken(broken_reason(name)) from None
    anchored = getattr(codex, 'anchored', None)
    if not isinstance(getattr(codex, 'CODEX', None), profile_class) or not callable(anchored):
        raise GuardBroken(broken_reason('guard_codex'))
    return judge, anchored, loaded


def lone_judge(folder, name, function):
    """<folder>/<name>.py's function, the file loaded by itself (kept out of sys.modules): the line as written, then by
    the names its paths may open (a file without then_names: only the first). None when it cannot load."""
    try:
        path = Path(folder) / f'{name}.py'
        spec = importlib.util.spec_from_file_location(f'{name}_alone', path)
        module = importlib.util.module_from_spec(spec)
        exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
        judge, then_names = getattr(module, function, None), getattr(module, 'then_names', None)
        if not callable(judge):
            return None
        if not callable(then_names):
            return judge
        return lambda *args: then_names(LONE_NAMES_SECONDS, *[lambda: judge(*args)] * 2)
    except BaseException:
        return None


def guard_off(shaped, home, folder, reason):
    """(exit code, text) when the guard cannot judge (reason): LONE_JUDGES still refuse a command naming a never-read
    file; else the commands run with OFF_TEXT. One of them unloadable or failing -> the others alone."""
    if not shaped:
        return 0, ''
    for name, function, more in LONE_JUDGES:
        judge = lone_judge(folder, name, function)
        for one in shaped if judge is not None else ():
            args = one['toolCall']['args']
            try:
                text = judge(args['command'], Path(home).as_posix(), *(args[key] for key in more))
            except BaseException:
                continue
            if text:
                return 2, str(text)
    return 0, OFF_TEXT.format(reason=reason)


def off_answer(text):
    """The hook's stdout for a command that runs unjudged: `additionalContext` is what the model gets from a hook that
    exits 0 (stderr reaches nobody); `systemMessage` for a screen that shows it."""
    return json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'additionalContext': text},
                       'systemMessage': text})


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
    """The PreToolUse command in <home>/.codex/hooks.json naming LAUNCHER, else its first one; None unread."""
    try:
        commands = list(_hook_commands(json.loads((Path(home) / '.codex' / 'hooks.json').read_text(encoding='utf-8'))))
    except (OSError, ValueError, RecursionError):
        return None
    return next((command for command in commands if LAUNCHER in command), commands[0] if commands else None)


def _names_script(command, script):
    """G-17: hooks.json's command runs script: one of its absolute words, quotes stripped, is that very file."""
    try:
        words = shlex.split(command, posix=False)
        want = os.path.normcase(os.path.realpath(script))
        return any(os.path.isabs(word.strip(chr(34) + chr(39))) and os.path.normcase(
            os.path.realpath(word.strip(chr(34) + chr(39)))) == want for word in words)
    except (ValueError, OSError):
        return False


def hooked_command(home, folder):
    """The live hooks.json command when it runs <folder>/codex_hook.py, else None (G-17: a copy run by hand
    elsewhere, or this file run directly, proves nothing)."""
    command = live_hook_command(home)
    return command if command is not None and _names_script(command, Path(folder) / LAUNCHER) else None


def _record(state, section, surface, entry):
    """<state>/guard-proven.json with <section>.<surface> = entry; the other entries kept, any other shape (an old
    G1-era proof) dropped. Temp file + replace."""
    try:
        old = json.loads((state / PROOF_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        old = None
    proof = {key: dict(old[key]) if isinstance(old, dict) and isinstance(old.get(key), dict) else {}
             for key in ('surfaces', 'sandbox')}
    proof[section][surface] = entry
    state.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=PROOF_FILE + '.', suffix='.tmp', dir=state)
    try:
        with os.fdopen(handle, 'w', encoding='utf-8', newline='\n') as out:
            out.write(json.dumps(proof, indent=2) + '\n')
        for attempt in range(REPLACE_TRIES):  # Windows: a reader or another hook holding the file -> PermissionError
            try:
                os.replace(temp, state / PROOF_FILE)
                break
            except PermissionError:
                if attempt == REPLACE_TRIES - 1:
                    raise
                time.sleep(REPLACE_WAIT_SECONDS)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def write_proof(state, home, folder, loaded, surface=UNKNOWN_SURFACE):
    """surfaces.<surface> in <state>/guard-proven.json: when this hook refused the guard probe, which hook command and
    interpreter ran it, and the guard files' hashes (bytes this process loaded; the parts guard.py loads and this
    file: read from folder). Only when hooked_command (G-17). Any error -> no proof (never a false one)."""
    try:
        hashes = {}
        for name in GUARD_FILES:
            data = loaded.get(name)
            hashes[name] = hashlib.sha256(data if data is not None else (folder / name).read_bytes()).hexdigest()
        command = hooked_command(home, folder)
        if command is None:
            return
        _record(state, 'surfaces', surface, {'at': datetime.now(timezone.utc).isoformat(), 'command': command,
                                             'interpreter': os.path.realpath(sys.executable), 'hashes': hashes})
    except Exception:
        pass


def mark_sandbox(state, home, folder, surface, cwd):
    """sandbox.<surface> = {tried, cwd}: the exact sandbox probe reached the guard (run or not: the plan reads the
    control file it writes in cwd). Only when hooked_command (G-17) and cwd is local (no NETWORK_PREFIXES: the plan
    would open it from the user's terminal); any error -> no mark."""
    try:
        if hooked_command(home, folder) is None or not isinstance(cwd, str) or not _absolute(cwd) \
                or cwd.startswith(NETWORK_PREFIXES):
            return
        _record(state, 'sandbox', surface, {'tried': datetime.now(timezone.utc).isoformat(), 'cwd': cwd})
    except Exception:
        pass


def _surface(reader, payload):
    """reader(payload) -> the Codex surface's name (codex_hook.originator); none or any error -> UNKNOWN_SURFACE."""
    try:
        name = reader(payload) if reader is not None else None
    except Exception:
        name = None
    return name if isinstance(name, str) and name else UNKNOWN_SURFACE


def hook_output(raw, home, platform, folder=None, prove=False, surface=None):
    """(exit code, text) for one stdin payload; never raises: 2 = the refusal, 0 = nothing or OFF_TEXT.
    prove: only the launcher (codex_hook.py, the
    script hooks.json runs) passes it, the one caller that may write the guard proof or mark a sandbox probe;
    surface: its reader of the payload's Codex surface (the proof's key)."""
    try:
        home = Path(home)
        state = home.joinpath(*STATE)
        _log(raw, state)
        folder = Path(__file__).resolve().parent if folder is None else Path(folder)
        try:
            judge, anchored, loaded = load_guard(folder)
        except GuardBroken as broken:
            return guard_off(commands_of(raw, platform, home)[2], home, folder, str(broken))
        payload, anchor, shaped = commands_of(raw, platform, home)
        try:
            profile = anchored(anchor)
            probes = sys.modules['guard_codex']  # load_guard put it there
            for one in shaped:
                args = one['toolCall']['args']
                if prove and probes.sandbox_probe(args['command'], home.as_posix()):  # side effect only: judged below
                    mark_sandbox(state, home, folder, _surface(surface, payload), args['cwd'])
                text = judge(one, home.as_posix(), platform, profile=profile)
                if text:
                    text = str(text)
                    if prove and text.startswith(PROOF_PREFIX):
                        # PROBE runs ahead of the other rules: one that raises would else pass as proven
                        others = judge(one, home.as_posix(), platform, profile=probes.without_probe(profile))
                        if others is None:
                            write_proof(state, home, folder, loaded, _surface(surface, payload))
                    return 2, text
        except BaseException:  # the guard loaded, then raised or exited: run as a broken guard (O2)
            return guard_off(shaped, home, folder, JUDGE_ERROR)
        return 0, ''
    except Settled as settled:
        return settled.args
    except BaseException:
        return 2, ERROR_TEXT


def commands_of(raw, platform, home):
    """(payload, anchor, guard-shaped payloads) from stdin bytes; Settled((code, text)) when stdin answers itself:
    not decodable for certain, non-JSON naming tool_name/tool_input, Unreadable -> (2, ERROR_TEXT); other non-JSON ->
    (0, '')."""
    text = decode_payload(raw)
    if text is None:
        raise Settled(2, ERROR_TEXT)
    try:
        payload = json.loads(text)
    except ValueError:
        raise Settled(*((2, ERROR_TEXT) if re.search(r'tool_(?:name|input)', text) else (0, ''))) from None
    try:
        anchor, shaped = read_payload(payload, platform, home)
    except Unreadable:
        raise Settled(2, ERROR_TEXT) from None
    return payload, anchor, shaped


def _write(stream, text):
    """UTF-8 bytes, whatever the console code page (a cp1252 stderr would raise on the guard's text)."""
    stream.buffer.write((text + '\n').encode('utf-8', 'replace'))
    stream.buffer.flush()


def main():
    code, text = hook_output(sys.stdin.buffer.read(), Path.home(), sys.platform)  # run directly: never proves (G-17)
    if text and code == 0:
        _write(sys.stdout, off_answer(text))
    elif text:
        _write(sys.stderr, text)
    sys.exit(code)


if __name__ == '__main__':
    try:  # one top-level try: nothing escapes as a traceback and exit 1
        main()
    except SystemExit:
        raise
    except BaseException:
        try:
            _write(sys.stderr, ERROR_TEXT)
        finally:
            sys.exit(2)

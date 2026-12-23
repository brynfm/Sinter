"""Codex hook launcher: the one command ~/.codex/hooks.json runs, under every event it registers.
stdin = Codex hook payload (JSON); the event = its `hook_event_name`.
- A known non-guard event (IDLE_HANDLERS) whose payload names no tool -> its handler: no guard file loaded, never
  blocks (exit 0, own errors swallowed). SessionStart prints session_start_lines, flushed, then privacy_lines (stdout
  = context for the chat); at least one line always, so silence means the hook did not run.
- Anything else (PreToolUse, an unknown or missing event, non-JSON, a payload naming tool_name/tool_input) -> the
  guard: codex_guard.hook_output, loaded by path from this file's folder. Refusal = exit 2, reason on stderr. Stdin
  naming no event that the guard would allow -> refused. Own failure on that path (codex_guard.py missing or broken:
  nothing can judge) -> the command runs with the OFF warning (owner word O2).
  Every OFF answer = off_answer() on stdout, exit 0; record_off keeps the first one's {at, reason} until an install
  clears it; SessionStart says since.
- Residual: past hooks.json's timeout for the event Codex runs the command and says nothing, here or in its output.
Stdlib only, Python 3.10+, runs under `python -I`: loads files by path from its own folder, never sys.path or cwd."""
import hashlib
import json
import os
import re
import sys
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path

LAUNCHER = 'codex_hook.py'  # this file's installed name (codex_guard.LAUNCHER, sinterlib/codex.py LAUNCHER)
ADAPTER = 'codex_guard.py'
ADAPTER_MODULE = 'codex_guard'
EVENT_KEY = 'hook_event_name'
TOOL_KEYS = ('tool_name', 'tool_input')  # a payload holding one goes to the guard, whatever its event
ERROR_TEXT = 'Sinter guard: error judging this command, refused; report it'  # codex_guard.ERROR_TEXT
INSTALL_COMMAND = 'python sinter.py install --harness codex --apply'  # codex_guard.INSTALL_COMMAND
OFF_TEXT = 'Sinter guard OFF: {reason}; reinstall (`' + INSTALL_COMMAND + '`)'  # codex_guard.OFF_TEXT
OFF_LINE = 'Sinter guard OFF: {reason}; reinstall'  # SessionStart: a hook file missing or not compiling
OFF_SINCE_LINE = 'Sinter guard OFF since {at}: {reason}; reinstall'  # SessionStart: GUARD_OFF_FILE's record
GUARD_OFF_FILE = 'guard-off.json'  # under STATE: {at, reason} of the first OFF answer (sinterlib/codex.py GUARD_OFF_ID)
OFF_REASON_CAP = 200  # characters of a recorded reason shown at SessionStart
AT_CAP = 40  # characters of a proof's time shown there: the file is the same user's to write
NO_EVENT_TEXT = 'Sinter guard: hook input names no event, refused; report it'
STATE = ('.codex', 'sinter')  # under home (codex_guard.STATE)
LAUNCHED_FILE = 'launched.json'  # install writes it: {"hashes": {file name: sha256}} of what it put beside this file
PROOF_FILE = 'guard-proven.json'  # codex_guard.PROOF_FILE
CHANGED_LINE = 'Sinter hook files changed since install: {names}; reinstall'
NOT_PROVEN_LINE = 'Sinter guard not proven on this surface: run $sinter-check'
PROVEN_LINE = 'Sinter: guard on, proven {at}.'  # SessionStart, all well
UNNAMED_LINE = 'Sinter: guard files in place; this Codex window gives no name, so no proof is kept for it.'
NETWORK_PREFIXES = ('\\\\', '//')  # codex_guard.NETWORK_PREFIXES: never opened (Windows offers the user's login there)
FILE_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\.py')
SESSIONS = ('.codex', 'sessions')  # under home: Codex's rollouts; transcript_path read only below it
ROLLOUT_HEAD_BYTES = 64 * 1024  # line 1 must end within these
UNKNOWN_SURFACE = 'unknown'  # codex_guard.UNKNOWN_SURFACE
SURFACE_NAME = re.compile(r'[\w .-]{1,64}')  # a key in the proof and a word in plan lines
# Beside this file, dependency order (sinterlib/codex.py PRIVACY_FILES): SessionStart's privacy line only. In
# launched.json (CHANGED_LINE) but not guard files: never in the proof, never OFF_LINE.
PRIVACY_FILES = ('outside_hook_core.py', 'outside_hook_paths.py', 'outside_hook_privacy.py')
PRIVACY_MODULE = 'outside_hook_privacy'
PRIVACY_CONFIG = ('.claude', 'privacy.json')  # outside_hook_privacy.CONFIG
PRIVACY_CONFIG_BYTES = 256 * 1024  # a larger one is not parsed: 10 MB took longer than SessionStart's timeout
PRIVACY_UNCHECKED = ('Sinter: this project has a privacy config (.claude/privacy.json) Sinter could not check: treat '
                     'every file here as private. This chat has no read check on them yet.')  # pi_session_hook's


def on_network(path):
    """A path as written, or as the system reads it (`/\\host` too), that starts with a NETWORK_PREFIXES entry."""
    return str(path).startswith(NETWORK_PREFIXES) or os.path.normpath(str(path)).startswith(NETWORK_PREFIXES)


def originator_of(first):
    """P9's one place: the Codex surface's name in the rollout's line 1 (`payload.originator`, else top-level
    `originator`); UNKNOWN_SURFACE when neither is a plain name."""
    inner = first.get('payload') if isinstance(first, dict) else None
    for holder in (inner, first):
        value = holder.get('originator') if isinstance(holder, dict) else None
        if isinstance(value, str) and SURFACE_NAME.fullmatch(value):
            return value
    return UNKNOWN_SURFACE


def originator(payload, home):
    """The surface (CLI, extension, app) running this chat: line 1 of the rollout at the payload's absolute
    `transcript_path`, read only when it resolves under <home>/.codex/sessions, first ROLLOUT_HEAD_BYTES only; any
    doubt -> UNKNOWN_SURFACE."""
    try:
        path = payload.get('transcript_path') if isinstance(payload, dict) else None
        if not isinstance(path, str) or not path or not os.path.isabs(path) or on_network(path):
            return UNKNOWN_SURFACE
        root = Path(os.path.normcase(Path(home).joinpath(*SESSIONS).resolve()))
        rollout = Path(path).resolve()
        if not Path(os.path.normcase(rollout)).is_relative_to(root) or not rollout.is_file():
            return UNKNOWN_SURFACE
        with open(rollout, 'rb') as handle:
            head = handle.read(ROLLOUT_HEAD_BYTES)
        line, newline, _ = head.partition(b'\n')
        if not newline and len(head) == ROLLOUT_HEAD_BYTES:
            return UNKNOWN_SURFACE  # line 1 longer than the cap: never parsed in part
        return originator_of(json.loads(line.decode('utf-8-sig')))
    except (OSError, ValueError, RecursionError, TypeError):
        return UNKNOWN_SURFACE


def _sha(path):
    """sha256 hex of a file's bytes; None when unreadable."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _json_file(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        return None


def _proven_at(state, live, surface):
    """When this surface's guard proof (surfaces.<surface>) was made, if it matches the hook files as they are now;
    else None. UNKNOWN_SURFACE never counts: every surface that could not be named would share it."""
    if surface == UNKNOWN_SURFACE:
        return None
    proof = _json_file(state / PROOF_FILE)
    surfaces = proof.get('surfaces') if isinstance(proof, dict) else None
    entry = surfaces.get(surface) if isinstance(surfaces, dict) else None
    if not isinstance(entry, dict) or not isinstance(entry.get('at'), str) or live is None \
            or entry.get('hashes') != live:
        return None
    return ' '.join(entry['at'].split())[:AT_CAP] or None


def _not_compiling(path):
    """'missing' or 'broken' (does not compile) for one hook file, else None. Compiled only, never run: idle events
    load no guard module."""
    try:
        data = path.read_bytes()
    except OSError:
        return 'missing'
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            compile(data, str(path), 'exec', dont_inherit=True)
    except Exception:
        return 'broken'
    return None


def guard_off_line(folder, names):
    """OFF_LINE naming each hook file in names (none: the adapter alone) missing or not compiling; else None."""
    checked = [name for name in names if FILE_NAME.fullmatch(name)] or [ADAPTER]
    off = [f'{name} {state}' for name in checked if (state := _not_compiling(Path(folder) / name))]
    return OFF_LINE.format(reason=', '.join(off)) if off else None


def record_off(home, text):
    """An OFF_TEXT answer (the command ran unjudged) -> <home>/.codex/sinter/guard-off.json {at, reason}; the first
    one stays until an install clears it. Temp file + replace; any error ignored: the verdict stands."""
    prefix, suffix = OFF_TEXT.split('{reason}')
    if not isinstance(text, str) or not text.startswith(prefix) or not text.endswith(suffix):
        return
    try:
        state = Path(home).joinpath(*STATE)
        if (state / GUARD_OFF_FILE).exists():
            return
        state.mkdir(parents=True, exist_ok=True)
        record = {'at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                  'reason': text[len(prefix):len(text) - len(suffix)]}
        handle, temp = tempfile.mkstemp(prefix=GUARD_OFF_FILE + '.', suffix='.tmp', dir=state)
        try:
            with os.fdopen(handle, 'w', encoding='utf-8', newline='\n') as out:
                out.write(json.dumps(record) + '\n')
            os.replace(temp, state / GUARD_OFF_FILE)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
    except Exception:
        pass


def off_since_line(state):
    """OFF_SINCE_LINE from <state>/guard-off.json, or None (no record, or not {at: str, reason: str})."""
    record = _json_file(Path(state) / GUARD_OFF_FILE)
    if not isinstance(record, dict) or not all(isinstance(record.get(key), str) for key in ('at', 'reason')):
        return None
    at, reason = (' '.join(record[key].split())[:OFF_REASON_CAP] for key in ('at', 'reason'))
    return OFF_SINCE_LINE.format(at=at, reason=reason)


def session_start_lines(home, folder=None, surface=UNKNOWN_SURFACE):
    """Hashes of this launcher and every file it loads (the names install recorded in launched.json) vs that record
    -> CHANGED_LINE naming each one changed or missing; no proof for these files on this surface -> NOT_PROVEN_LINE.
    First, a recorded file missing or not compiling -> OFF_LINE, then a recorded OFF answer -> OFF_SINCE_LINE (the
    guard runs commands unjudged). None of these -> PROVEN_LINE; on UNKNOWN_SURFACE, where $sinter-check could never
    clear NOT_PROVEN_LINE, UNNAMED_LINE."""
    folder = Path(__file__).resolve().parent if folder is None else Path(folder)
    state = Path(home).joinpath(*STATE)
    record = _json_file(state / LAUNCHED_FILE)
    recorded = record.get('hashes') if isinstance(record, dict) else None
    lines, live = [], None
    guard_names = [name for name in recorded if name not in PRIVACY_FILES] if isinstance(recorded, dict) else ()
    off = guard_off_line(folder, guard_names)
    if off:
        lines.append(off)
    since = off_since_line(state)
    if since:
        lines.append(since)
    if not isinstance(recorded, dict) or not recorded:
        lines.append(CHANGED_LINE.format(names=LAUNCHED_FILE))
    else:
        live = {name: _sha(folder / name) if FILE_NAME.fullmatch(name) else None for name in recorded}
        changed = [name for name in recorded if live[name] is None or live[name] != recorded[name]]
        if LAUNCHER not in recorded:
            changed.append(LAUNCHER)
        if changed:
            lines.append(CHANGED_LINE.format(names=', '.join(changed)))
    guard_live = None if live is None else {name: sha for name, sha in live.items() if name not in PRIVACY_FILES}
    proven_at = _proven_at(state, guard_live, surface)
    if surface == UNKNOWN_SURFACE and not lines:
        return [UNNAMED_LINE]
    if proven_at is None:
        lines.append(NOT_PROVEN_LINE)
    return lines or [PROVEN_LINE.format(at=proven_at)]


def _upward(start):
    """start and its parents, nearest first (tests bound the walk here)."""
    return (start, *start.parents)


class OnNetwork(Exception):
    """git_root met a path on another host: nothing opened there, so what it holds is unknown."""


def _links_to_network(path):
    """A link whose target is on the network (`\\\\?\\C:` is how Windows spells a local one)."""
    try:
        target = os.readlink(path)
    except OSError:  # no link
        return False
    return on_network(target) and not re.match(r'\\\\\?\\[A-Za-z]:', target)


def git_root(cwd):
    """The repository root for cwd, as Pi's main_tree_place finds it (no git run): the first folder from cwd up
    holding `.git`; a linked worktree's `.git` file (gitdir: <main>/.git/worktrees/<name>, its commondir) -> the main
    tree <main>, where an untracked .claude/privacy.json lives. Real path. None: cwd not an absolute path to a folder,
    or no repository. OnNetwork: cwd, `.git`, gitdir or the common folder is there (a project's own files name three of
    them). A bare or unusual layout -> the folder holding the `.git` file."""
    if not isinstance(cwd, str) or not cwd or '\0' in cwd:
        return None
    if on_network(cwd):
        raise OnNetwork
    if not os.path.isabs(cwd) or not os.path.isdir(cwd):
        return None
    top = next((folder for folder in _upward(Path(cwd)) if os.path.lexists(folder / '.git')), None)
    if top is None:
        return None
    marker = top / '.git'
    if _links_to_network(marker):
        raise OnNetwork
    if not marker.is_file():
        return Path(os.path.realpath(top))
    try:
        with marker.open('rb') as handle:  # a .git file is one short line; a huge one is not read whole (TR8-2)
            text = handle.read(4096).decode('utf-8', errors='replace').strip()
        target = text[len('gitdir:'):].strip() if text.startswith('gitdir:') else None
        gitdir = top / target if target is not None else None
        if gitdir is not None and (on_network(target) or on_network(gitdir)):
            raise OnNetwork
        common_file = gitdir / 'commondir' if gitdir is not None else None
        if common_file is None or not common_file.is_file():
            return Path(os.path.realpath(top))
        common_target = common_file.read_text(encoding='utf-8').strip()
        if on_network(common_target) or on_network(gitdir / common_target):
            raise OnNetwork
        common = Path(os.path.realpath(gitdir / common_target))
    except (OSError, ValueError):
        return Path(os.path.realpath(top))
    return common.parent if common.name == '.git' else Path(os.path.realpath(top))


def _load_by_path(folder, name):
    """<folder>/<name> into sys.modules under its module name, compiled from its bytes (no __pycache__, never
    sys.path: `python -I`); its own imports find the ones loaded before it."""
    import importlib.util  # here: only SessionStart needs it
    path = Path(folder) / name
    module_name = name[:-len('.py')]
    data = path.read_bytes()
    module = importlib.util.module_from_spec(importlib.util.spec_from_file_location(module_name, path))
    sys.modules[module_name] = module
    try:
        exec(compile(data, str(path), 'exec'), module.__dict__)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    return module


def _config_too_large(root):
    try:
        return os.stat(root.joinpath(*PRIVACY_CONFIG)).st_size > PRIVACY_CONFIG_BYTES
    except OSError:
        return False  # absent or unreadable: advisory_line's to say


def privacy_lines(folder, cwd):
    """The chat's reads are not checked against the project's private marks: outside_hook_privacy.advisory_line
    for cwd's repository root, or []. A config past PRIVACY_CONFIG_BYTES, a root on the network, or any failure with a
    config present -> PRIVACY_UNCHECKED (never silence that reads as nothing marked). Never raises."""
    try:
        root = git_root(cwd)
    except OnNetwork:
        return [PRIVACY_UNCHECKED]
    except BaseException:  # never raises, Ctrl+C included (TR8-1)
        return []
    if root is None:
        return []
    try:
        if _config_too_large(root):
            return [PRIVACY_UNCHECKED]
        for name in PRIVACY_FILES:
            _load_by_path(folder, name)
        line = sys.modules[PRIVACY_MODULE].advisory_line(root)
    except BaseException:  # SystemExit or Ctrl+C in a loaded module: the lines built before it stand (TR8-1)
        # a dangling link counts as a config
        return [PRIVACY_UNCHECKED] if os.path.lexists(root.joinpath(*PRIVACY_CONFIG)) else []
    return [line] if isinstance(line, str) and line else []


def _session_start(home, folder, payload=None):
    """The guard's lines first and apart: whatever a project's files do to the privacy part, they are out."""
    yield '\n'.join(session_start_lines(home, folder, originator(payload, home))) + '\n'
    yield ''.join(line + '\n' for line in privacy_lines(
        folder, payload.get('cwd') if isinstance(payload, dict) else None))


def _idle(home, folder, payload=None):
    return ()


IDLE_HANDLERS = {'SessionStart': _session_start, 'UserPromptSubmit': _idle, 'Stop': _idle, 'PostCompact': _idle}


def _event(payload):
    """The payload's event name, or None (not a JSON object naming one as a non-empty string)."""
    event = payload.get(EVENT_KEY) if isinstance(payload, dict) else None
    return event if isinstance(event, str) and event else None


def idle_payload(raw):
    """(IDLE_HANDLERS' entry, payload) for this stdin, or (None, None) (the guard's): plain UTF-8 JSON object, a known
    non-guard event, no tool key. Anything odd -> (None, None)."""
    try:
        payload = json.loads(raw.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None, None
    if not isinstance(payload, dict) or any(key in payload for key in TOOL_KEYS):
        return None, None
    handler = IDLE_HANDLERS.get(_event(payload))
    return (handler, payload) if handler is not None else (None, None)


def idle_handler(raw):
    """IDLE_HANDLERS' entry for this stdin, or None (the guard's)."""
    return idle_payload(raw)[0]


def off_answer(text):
    """codex_guard.off_answer, which may be what broke: stdout for a command that runs unjudged. Only this JSON reaches
    the model from a PreToolUse hook that exits 0; stderr reaches nobody."""
    return json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'additionalContext': text},
                       'systemMessage': text})


def guard_failure():
    """(exit code, text) when this launcher cannot run the guard: nothing can judge, so the command runs with the OFF
    warning (owner word O2)."""
    return 0, OFF_TEXT.format(reason=f'{ADAPTER} could not run')


def launcher_failure(idle):
    """(exit code, text) when the launcher itself fails (an idle handler, or anything escaping main): a
    known idle event never blocks; else guard_failure(). Every failure exit goes through here or guard_failure()."""
    return (0, '') if idle else guard_failure()


_idle_event = False  # respond() found a known idle event: the top-level catch answers launcher_failure(True)


def load_adapter(folder):
    """<folder>/codex_guard.py by path into sys.modules['codex_guard'] (compiled from its bytes: no __pycache__)."""
    import importlib.util  # here: idle events never need it
    path = Path(folder) / ADAPTER
    data = path.read_bytes()
    spec = importlib.util.spec_from_file_location(ADAPTER_MODULE, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[ADAPTER_MODULE] = module
    try:
        exec(compile(data, str(path), 'exec'), module.__dict__)
    except BaseException:
        sys.modules.pop(ADAPTER_MODULE, None)
        raise
    return module


def guard(raw, home, folder, platform):
    """(exit code, refusal or OFF text): codex_guard.hook_output's answer; an allow for stdin naming no event -> refused."""
    try:
        home = Path.home() if home is None else Path(home)
        adapter = load_adapter(folder)
        code, text = adapter.hook_output(raw, home, platform, folder, prove=True,
                                         surface=lambda payload: originator(payload, home))
        if code == 0:
            record_off(home, text)
            decoded = adapter.decode_payload(raw)
            try:
                payload = None if decoded is None else json.loads(decoded)
            except (ValueError, RecursionError):
                payload = None
            if _event(payload) is None:
                return 2, NO_EVENT_TEXT
        return code, text
    except BaseException:
        code, text = guard_failure()
        record_off(home, text)
        return code, text


def respond(raw, home=None, folder=None, platform=None, emit=None):
    """(exit code, stdout text, stderr text) for one stdin payload; never raises. home None = Path.home(). emit: takes
    each part of an idle event's text as it is ready (it is then not in the stdout text)."""
    folder = Path(__file__).resolve().parent if folder is None else Path(folder)
    platform = sys.platform if platform is None else platform
    global _idle_event
    handler, payload = idle_payload(raw)
    if handler is not None:
        _idle_event = True
        parts = []
        try:
            for part in handler(Path.home() if home is None else Path(home), folder, payload):
                (parts.append if emit is None else emit)(part)
        except Exception:  # what was said before the failure stands
            pass
        return launcher_failure(True)[0], ''.join(parts), ''
    code, text = guard(raw, home, folder, platform)
    return (code, off_answer(text), '') if code == 0 and text else (code, '', text)


def _emit(stream, text):
    """UTF-8 bytes, whatever the console code page."""
    if text:
        stream.buffer.write((text if text.endswith('\n') else text + '\n').encode('utf-8', 'replace'))
        stream.buffer.flush()


def main():
    code, out, err = respond(sys.stdin.buffer.read(), emit=lambda part: _emit(sys.stdout, part))
    try:
        _emit(sys.stdout, out)
        _emit(sys.stderr, err)
    except Exception:
        pass
    sys.exit(code)  # the verdict stands when a write fails: a refusal never turns into a pass


if __name__ == '__main__':
    try:  # one top-level try: nothing escapes as a traceback and exit 1
        main()
    except SystemExit:
        raise
    except BaseException:
        exit_code, failure_text = 2, ERROR_TEXT  # stands if launcher_failure itself fails
        try:
            exit_code, failure_text = launcher_failure(_idle_event)
            if exit_code == 0 and failure_text:
                _emit(sys.stdout, off_answer(failure_text))
            else:
                _emit(sys.stderr, failure_text)
        finally:
            sys.exit(exit_code)

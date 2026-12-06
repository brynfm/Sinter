"""Sinter probe hook for Antigravity (S0a): logs NAMES only, never values, to learn how hooks behave (stdlib only).
Follows agy-customizations/docs/hooks.md (Antigravity builtin skill): JSON on stdin, JSON on stdout, camelCase.
Logs: event, payload key names, tool name, env variable NAMES, conversation id, ancestor process names, duration,
start_ms (own process start to body start; Windows only), bypass_sandbox (tool args hold a BypassSandbox key: the
value is never read), outcome. Never: lastUserInput, tool args values, env values, paths.
Behaviour switches = empty flag files in the probe folder (SINTER_PROBE_DIR, else <home>/.gemini/sinter/probe):
  inject-on -> SessionStart/PreInvocation print injectSteps; fail-timeout / fail-exit1 / fail-junk -> misbehave on a
  run_command whose command holds `sinter-probe-fail`. PreToolUse on a write tool naming `sinter-probe-deny.txt` -> deny.
Always exits 0 and prints nothing on any error, except the deliberate fail-exit1 (exit 1)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOOK_TIMEOUT_SECONDS = 5  # same as hooks.json
LOG_NAME = 'hook.log'
FLAG_NAMES = ('inject-on', 'fail-timeout', 'fail-exit1', 'fail-junk')
INJECT_EVENTS = ('SessionStart', 'PreInvocation')
DENY_MARK = 'sinter-probe-deny.txt'
FAIL_MARK = 'sinter-probe-fail'
WRITE_TOOL_WORDS = ('write', 'replace', 'edit', 'create')  # unverified: Antigravity's write tool names
COMMAND_KEYS = ('CommandLine', 'commandLine', 'command', 'cmd')
MAX_ANCESTORS = 12
PS_TIMEOUT_SECONDS = 2  # under the hook's budget: a slow `ps` must not eat it


def probe_dir(env, home):
    """The probe folder: SINTER_PROBE_DIR, else under `home`, which the caller names (tests pass a temp one)."""
    given = env.get('SINTER_PROBE_DIR')
    return Path(given) if given else Path(home) / '.gemini' / 'sinter' / 'probe'


def read_flags(folder):
    try:
        return {name for name in FLAG_NAMES if (folder / name).exists()}
    except OSError:
        return set()


def _tool_call(payload):
    call = payload.get('toolCall') if isinstance(payload, dict) else None
    return call if isinstance(call, dict) else {}


def _args(payload):
    args = _tool_call(payload).get('args')
    return args if isinstance(args, dict) else {}


def _command_of(payload):
    args = _args(payload)
    return next((args[key] for key in COMMAND_KEYS if isinstance(args.get(key), str)), '')


FILETIME_EPOCH_OFFSET = 116444736000000000  # 100 ns ticks from 1601-01-01 to 1970-01-01


def process_created_at():
    """This process's creation time as epoch seconds: Windows GetProcessTimes via ctypes; None elsewhere or on error."""
    if sys.platform != 'win32':
        return None
    try:
        import ctypes
        from ctypes import wintypes

        kernel = getattr(ctypes, 'WinDLL')('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        created, spent_exit, spent_kernel, spent_user = (wintypes.FILETIME() for _ in range(4))
        if not kernel.GetProcessTimes(kernel.GetCurrentProcess(), ctypes.byref(created), ctypes.byref(spent_exit),
                                      ctypes.byref(spent_kernel), ctypes.byref(spent_user)):
            return None
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
        return (ticks - FILETIME_EPOCH_OFFSET) / 10_000_000
    except Exception:
        return None


def process_start_ms(body_started):
    """Milliseconds from this process's start to `body_started` (epoch seconds); None when unknown or negative."""
    created = process_created_at()
    if created is None:
        return None
    elapsed = (body_started - created) * 1000
    return round(elapsed, 1) if elapsed >= 0 else None


def record(event, payload, env, ancestors, started, now):
    """The log line: names only."""
    payload = payload if isinstance(payload, dict) else {}
    tool = _tool_call(payload).get('name')
    call = _tool_call(payload)
    conversation = payload.get('conversationId')
    return {
        't': now,
        'event': event,
        'payload_keys': sorted(str(key) for key in payload),
        'tool': tool if isinstance(tool, str) else None,
        'tool_arg_keys': sorted(str(key) for key in _args(payload)),
        'conversation': conversation if isinstance(conversation, str) else None,
        'env_names': sorted(str(key) for key in env),
        'ancestors': list(ancestors),
        'duration_ms': round((now - started) * 1000, 1),
        'start_ms': process_start_ms(started),
        'bypass_sandbox': ('BypassSandbox' in _args(payload)) if call else None,  # the key only, never its value
    }


def _fail_mode(payload, flags):
    tool = _tool_call(payload).get('name')
    if tool != 'run_command' or FAIL_MARK not in _command_of(payload):
        return None
    return next((name for name in ('fail-timeout', 'fail-exit1', 'fail-junk') if name in flags), None)


def reply(event, payload, flags):
    """stdout text for the event; '' = print nothing."""
    if event in INJECT_EVENTS and 'inject-on' in flags:
        text = f'Sinter probe: injected at {event}.'
        return json.dumps({'injectSteps': [{'systemMessage': {'systemMessage': text}}]})
    if event == 'PreToolUse':
        name = _tool_call(payload).get('name')
        if isinstance(name, str) and any(word in name.lower() for word in WRITE_TOOL_WORDS):
            if any(isinstance(value, str) and DENY_MARK in value for value in _args(payload).values()):
                return json.dumps({'decision': 'deny', 'reason': 'Sinter probe: this file is the deny test.'})
    return ''


def ancestor_names(pid=None):
    """Names of the processes above this one, nearest first; [] on any error."""
    try:
        pid = os.getpid() if pid is None else pid
        table = _windows_table() if sys.platform == 'win32' else _posix_table()
        names, seen = [], {pid}
        parent = table.get(pid, (0, ''))[0]
        while parent and parent not in seen and parent in table and len(names) < MAX_ANCESTORS:
            seen.add(parent)
            names.append(table[parent][1])
            parent = table[parent][0]
        return names
    except Exception:
        return []


def _windows_table():
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD),
                    ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
                    ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD), ('szExeFile', ctypes.c_wchar * 260)]

    kernel = getattr(ctypes, 'WinDLL')('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snapshot in (None, wintypes.HANDLE(-1).value):
        return {}
    table = {}
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            table[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return table


def _posix_table():
    ran = subprocess.run(['ps', '-A', '-o', 'pid=,ppid=,comm='], capture_output=True, encoding='utf-8',
                         errors='replace', timeout=PS_TIMEOUT_SECONDS)
    table = {}
    for line in ran.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3:
            table[int(parts[0])] = (int(parts[1]), os.path.basename(parts[2]))
    return table


def append_line(folder, name, line):
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / name, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(line, sort_keys=True) + '\n')
    except OSError:
        pass


def main(argv=None, stdin=None, env=None, out=None, sleep=time.sleep, clock=time.time, home=None):
    argv = sys.argv if argv is None else argv
    env = os.environ if env is None else env
    out = sys.stdout if out is None else out
    started = clock()
    try:
        raw = stdin if stdin is not None else sys.stdin.buffer.read().decode('utf-8', errors='replace')
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        event = argv[1] if len(argv) > 1 else payload.get('hookEventName')
        event = event if isinstance(event, str) else 'unknown'
        folder = probe_dir(env, Path.home() if home is None else home)
        flags = read_flags(folder)
        fail = _fail_mode(payload, flags)
        text = reply(event, payload, flags)
        outcome = 'reply' if text else 'empty'
        code = 0
        if fail == 'fail-junk':
            text, outcome = 'this is not json', 'fail-junk'
        elif fail == 'fail-exit1':
            text, outcome, code = '', 'fail-exit1', 1
        elif fail == 'fail-timeout':
            text, outcome = '', 'fail-timeout'
        line = record(event, payload, env, ancestor_names(), started, clock())
        line['outcome'] = outcome
        append_line(folder, LOG_NAME, line)
        if fail == 'fail-timeout':
            sleep(HOOK_TIMEOUT_SECONDS + 3)
        if text:
            out.write(text)
            out.flush()
        return code
    except Exception:
        return 0


if __name__ == '__main__':
    sys.exit(main())

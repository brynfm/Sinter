"""The Fable weekly window (j74 B), read headless: one `get_usage` control request to `claude -p` in stream-json mode,
answered with no model call and no user message. Neither the statusline nor the mod engine carries that window. Part
of sessions.py; stdlib only. Evidence: Claude Code 2.1.322, live check 2026-11-11 (j74 research, section 2)."""

from __future__ import annotations

import contextlib
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from program_lookup import find_program

ARGUMENTS = ('-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
             '--no-session-persistence')
REQUEST_ID = '1'
# skip_behaviors: no transcript scan (cost); the reply's limits come from the server all the same.
REQUEST = json.dumps({'type': 'control_request', 'request_id': REQUEST_ID,
                      'request': {'subtype': 'get_usage', 'skip_behaviors': True}}, separators=(',', ':')) + '\n'
PROBE_ENV = 'SINTER_USAGE_PROBE'  # Sinter's SessionStart hooks and the coordinator mod see it and stay silent
# The caller's session ids: the probe is no session of the caller's (a hook keyed on them would mistake it).
DROPPED_ENV = ('CLAUDE_PID', 'CLAUDE_CODE_SESSION_ID')
EXIT_WAIT_SECONDS = 10  # after the reply and stdin closed: the program ends by itself, else killed
FABLE = 'fable'
# Where an editor keeps its extensions under home: VS Code, a remote server, Insiders, Cursor, code-server (C-F19, j89 M2).
EDITOR_FOLDERS = ('.vscode', '.vscode-server', '.vscode-insiders', '.cursor', '.local/share/code-server')
EXTENSION = re.compile(r'anthropic\.claude-code-(\d+(?:\.\d+)*)(?:-|$)')


class ProbeFailed(Exception):
    """No reading: one plain line saying why."""


def _program_name() -> str:
    return 'claude.exe' if sys.platform == 'win32' else 'claude'


def claude_program(env: Mapping[str, str]) -> Path | None:
    """The newest extension's own binary by version across EDITOR_FOLDERS, else `claude` on PATH. The PATH one can be
    months older than the extension's, and older ones lack the Fable window."""
    home = env.get('USERPROFILE') or env.get('HOME')
    found: list[tuple[tuple[int, ...], Path]] = []
    for editor in EDITOR_FOLDERS:
        extensions = (Path(home) if home else Path.home()) / editor / 'extensions'
        with contextlib.suppress(OSError):
            for folder in extensions.iterdir():
                matched = EXTENSION.match(folder.name)
                program = folder / 'resources' / 'native-binary' / _program_name()
                if matched and program.is_file():
                    found.append((tuple(int(part) for part in matched.group(1).split('.')), program))
    if found:
        return max(found, key=lambda item: item[0])[1]
    on_path = find_program('claude', path=env.get('PATH'))
    return Path(on_path) if on_path else None


def _reader(stream: Any, lines: queue.Queue) -> None:
    with contextlib.suppress(Exception):
        for line in stream:
            lines.put(line)
    lines.put(None)


def _answer(line: str) -> dict | None:
    """The inner reply when `line` is this request's control_response; None for any other line (a hook's plain
    output included)."""
    try:
        message = json.loads(line)
    except ValueError:
        return None
    if not isinstance(message, dict) or message.get('type') != 'control_response':
        return None
    response = message.get('response')
    if not isinstance(response, dict) or response.get('request_id') != REQUEST_ID:
        return None
    if response.get('subtype') != 'success':
        raise ProbeFailed(f"claude answered with an error: {str(response.get('error') or response.get('subtype'))[:120]}")
    reply = response.get('response')
    if not isinstance(reply, dict):
        raise ProbeFailed('claude answered with no usage in its reply')
    return reply


def kill_tree(process: Any) -> None:
    """The program and every process it started (MCP servers, hooks): a hung probe left behind them would pile up,
    one set per retry. Windows: taskkill /T; else its own process group (started with start_new_session)."""
    if sys.platform == 'win32':
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=EXIT_WAIT_SECONDS,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    else:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(OSError):
        process.kill()  # taskkill or killpg missed it: the program itself at least


def _stop(process: Any, wait: float, kill: Callable[[Any], None]) -> None:
    with contextlib.suppress(OSError, ValueError):
        process.stdin.close()
    try:
        process.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        kill(process)
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            process.wait(timeout=EXIT_WAIT_SECONDS)


def probe(program: Path, folder: Path, env: Mapping[str, str], timeout: float = 60,
          run: Callable[..., Any] = subprocess.Popen, kill: Callable[[Any], None] = kill_tree) -> dict:
    """`get_usage`'s reply (`response.response`). `folder` is Sinter's own (never a project's: a project's hooks would
    register a session there). Stdin stays open until the reply comes: closed at once, the program may exit first.
    Raises ProbeFailed on no start, no reply in `timeout` seconds (the process killed), an exit, an error or bad JSON."""
    folder.mkdir(parents=True, exist_ok=True)
    child_env = {key: value for key, value in env.items() if key not in DROPPED_ENV}
    child_env[PROBE_ENV] = '1'
    try:
        process = run([str(program), *ARGUMENTS], cwd=str(folder), env=child_env, stdin=subprocess.PIPE,
                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding='utf-8', errors='replace',
                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), start_new_session=sys.platform != 'win32')
    except OSError as error:
        raise ProbeFailed(f'claude did not start: {error}') from None
    lines: queue.Queue = queue.Queue()
    threading.Thread(target=_reader, args=(process.stdout, lines), daemon=True).start()
    deadline = time.monotonic() + timeout
    wait = EXIT_WAIT_SECONDS
    try:
        process.stdin.write(REQUEST)
        process.stdin.flush()
        while True:
            try:
                line = lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                wait = 0
                raise ProbeFailed(f'no answer within {timeout:g} s') from None
            if line is None:
                raise ProbeFailed(f'claude exited before answering (exit {process.poll()})')
            if not line.strip():
                continue
            reply = _answer(line)
            if reply is not None:
                return reply
    except OSError as error:
        raise ProbeFailed(f'claude stopped reading its input: {error}') from None
    finally:
        _stop(process, wait, kill)


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _named_fable(value: object) -> bool:
    return isinstance(value, str) and value.casefold() == FABLE


def fable_window(reply: Mapping[str, Any]) -> dict | None:
    """The Fable weekly window as {'percentUsed', 'resetsAt'}: the server's `limits[]` row (its order and new meters
    need no change here), else `rate_limits.model_scoped[]`; None when the reply has neither."""
    rows = reply.get('limits')
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict) or row.get('kind') != 'weekly_scoped':
            continue
        scope = row.get('scope')
        model = scope.get('model') if isinstance(scope, dict) else None
        percent = _number(row.get('percent'))
        if isinstance(model, dict) and _named_fable(model.get('display_name')) and percent is not None:
            return {'percentUsed': percent, 'resetsAt': row.get('resets_at')}
    limits = reply.get('rate_limits')
    scoped = limits.get('model_scoped') if isinstance(limits, dict) else None
    for entry in scoped if isinstance(scoped, list) else ():
        percent = _number(entry.get('utilization')) if isinstance(entry, dict) else None
        if isinstance(entry, dict) and _named_fable(entry.get('display_name')) and percent is not None:
            return {'percentUsed': percent, 'resetsAt': entry.get('resets_at')}
    return None


def week_resets(reply: Mapping[str, Any]) -> str | None:
    """When the probed account's seven-day window resets: names the account (its anchor); None when unknown."""
    limits = reply.get('rate_limits')
    seven = limits.get('seven_day') if isinstance(limits, dict) else None
    if isinstance(seven, dict) and isinstance(seven.get('resets_at'), str):
        return seven['resets_at']
    rows = reply.get('limits')
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, dict) and row.get('kind') == 'weekly_all' and isinstance(row.get('resets_at'), str):
            return row['resets_at']
    return None

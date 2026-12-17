"""Codex's own chat files, read only (S2, j686): the thread id behind a stored hash, and what a chat's first line says
of it (folder, who started it). The store keeps a hash, never an id: an id is found here when needed, never kept. Part
of sessions.py, one module per area."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

CHAT_FILE = re.compile(r'rollout-.*-([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.jsonl')
HEADER_MAX = 2_000_000  # bytes of a first line read: it holds the chat's instructions too
USER_SOURCES = ('vscode', 'cli')  # codex 0.178: desktop app, extension and TUI say 'vscode'; `codex exec` says 'exec'


@dataclass(frozen=True)
class CodexChat:
    thread: str
    path: Path


def sessions_folder(env: Mapping[str, str]) -> Path:
    """Codex's chat files (tests: a temp folder)."""
    home = (env.get('CODEX_HOME') or '').strip()
    return (Path(home) if home else Path.home() / '.codex') / 'sessions'


def find_chat(env: Mapping[str, str], thread_hash: str) -> CodexChat | None:
    """The chat whose thread id hashes to `thread_hash`; None: no file (archived, another home) or unreadable."""
    try:
        for path in sessions_folder(env).rglob('rollout-*.jsonl'):
            found = CHAT_FILE.fullmatch(path.name)
            if found and hashlib.sha256(found.group(1).encode('utf-8')).hexdigest() == thread_hash:
                return CodexChat(found.group(1), path)
    except OSError:
        pass
    return None


def user_folder(chat: CodexChat) -> Path | None:
    """The folder a chat the user started was opened in; None when its first line does not say both: a sub-agent, a
    chat an agent created, `codex exec`, another shape."""
    try:
        with chat.path.open(encoding='utf-8') as file:
            line = json.loads(file.readline(HEADER_MAX))
    except (OSError, ValueError):
        return None
    payload = line.get('payload') if isinstance(line, dict) and line.get('type') == 'session_meta' else None
    if not isinstance(payload, dict):
        return None
    folder = payload.get('cwd')
    own = (payload.get('id') == chat.thread and payload.get('source') in USER_SOURCES
           and payload.get('thread_source') == 'user' and not payload.get('parent_thread_id'))
    return Path(folder.removeprefix('\\\\?\\')) if own and isinstance(folder, str) and folder else None

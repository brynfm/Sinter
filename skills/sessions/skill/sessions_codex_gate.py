"""The Codex gate: which sessions.py forms a Codex chat may run. Most verbs were written for a Claude Code session or
the user's terminal and check no caller; the command guard reads shell text only, so the script asks here, once, before
any of them (sessions.py `_dispatch`, beside the Antigravity gate). `msg` verbs keep their own member checks.
Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Collection, Mapping

CODEX_ENV = ('CODEX_THREAD_ID', 'CODEX_SESSION_ID')  # Codex sets both in its chats' shells
UNGATED = ('msg', 'resume', 'harnesses')  # resume, harnesses: read-only, run before the gates
CODEX_VERBS = ('This runs in a Codex chat: from here sessions.py runs only `msg <verb>`, `role show`, `inbox '
               '--external NAME`, `send --external NAME ...`, `external` (the list), `resume`, `harnesses` and '
               '`busy`, bare or with `--json`. '
               'Anything else belongs to a Claude Code session or the user.')


def codex_env(env: Mapping[str, str]) -> bool:
    """Either variable present, empty too: a stripped value is still a Codex chat's shell."""
    return any(name in env for name in CODEX_ENV)


def codex_caller(env: Mapping[str, str], markers: Callable[[], Collection[str]]) -> bool:
    """A Codex process above (`markers`: the gates' one ancestor walk), or its variables, which a Claude Code above
    cancels: a Claude session started from a Codex shell inherits them. Walk unreadable -> the variables alone."""
    above = set(markers())
    return bool(above & {'codex'}) or (codex_env(env) and not above & {'claude'})  # as `_terminal_only` reads them


def codex_allowed(args: argparse.Namespace) -> bool:
    """The forms CODEX_VERBS names: an Antigravity chat's without `ag`, plus `msg` and the reads. `busy --json` too:
    the test runner asks it, and a refusal there would read as a free machine."""
    command = getattr(args, 'command', None)
    if command in UNGATED:
        return True
    if command == 'role':
        return getattr(args, 'role_verb', None) == 'show'
    from sessions_directory import outside_allowed  # at call time: that module reads codex_env
    if command == 'busy':
        args = argparse.Namespace(**{**vars(args), 'json': False})
    return command != 'ag' and outside_allowed(args)

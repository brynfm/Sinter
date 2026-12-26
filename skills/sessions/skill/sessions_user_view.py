"""Who reads the board as the user (S2 D5). The user = no session id in the env AND a readable process walk with no
harness marker on any row (UNPROVEN counts: fail closed; never `nearest_harness`, which reads None for an unproven
nearest row since j670). A walk whose nearest marked row is not Claude Code (Codex, Pi, Antigravity, UNPROVEN) is a
non-Claude harness: on the board neither the user nor a session, whatever its env says (a Codex chat can set
CLAUDE_CODE_SESSION_ID itself). Never in a Bash sandbox: its walk is cut at the sandbox's pid 1 (j729)."""
from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator, Mapping

import role_identity  # beside this script: the process walk and its markers (S1); read through the module (tests patch)
from role_identity import Proc

CLAUDE = 'claude'
CODEX_THREAD_ENV = role_identity.CODEX_THREAD_ENV


_AS_USER: list[bool] = []  # not empty: within shown_as_user


@contextlib.contextmanager
def shown_as_user() -> Iterator[None]:
    """What is read within is the user's view, whoever stands above: the page a program writes for the user, read by nobody
    else. For reads alone."""
    _AS_USER.append(True)
    try:
        yield
    finally:
        _AS_USER.pop()


def process_walk() -> list[Proc] | None:
    """This process's chain upward, nearest first; None = unreadable here. One read per process: role_identity's
    WALKS cache, shared with find_caller's proof (T4-M2). The board and the msg verbs' test seam."""
    if _AS_USER:
        return []
    return role_identity.read_walk()


def is_user_view(session_id: str | None, walk: list[Proc] | None, env: Mapping[str, str] | None = None) -> bool:
    """The user's own view: no session id, a readable walk, no row of it marked (UNPROVEN included), and no Codex
    thread id in `env` (default this process's): a cut-walk Codex chat (ruling d410) is never the user."""
    if role_identity._has_key(os.environ if env is None else env, CODEX_THREAD_ENV):
        return False
    return (not session_id and walk is not None and all(role_identity.marker(proc) is None for proc in walk)
            and not role_identity.in_bash_sandbox())


def non_claude_walk(walk: list[Proc] | None) -> bool:
    """A readable walk whose nearest marked row carries a marker other than Claude's (UNPROVEN included)."""
    if walk is None:
        return False
    nearest = next((found for found in map(role_identity.marker, walk) if found is not None), None)
    return nearest is not None and nearest != CLAUDE

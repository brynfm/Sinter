"""Is this process in Claude Code's Linux Bash sandbox (its own PID namespace)? The one rule, stdlib only: role_identity
is on the hooks' identity path and must not load sessions_base's imports (the identity-path import test). Callers pass the kernel
reads (their own test seams): sessions_base for process_out_of_view, role_identity for the user's-own-view checks."""
from __future__ import annotations

import contextlib
import re
from collections.abc import Callable

INITIAL_PID_NAMESPACE = 'pid:[4026531836]'  # PROC_PID_INIT_INO: the kernel's first PID namespace, fixed since 3.8
SANDBOX_PID_ONE = 'bwrap'  # Claude Code's Linux Bash sandbox: bubblewrap runs as pid 1 of the namespace it makes
# Claude Code's sandbox runtime (managed sandbox) starts each command as `/proc/self/fd/<n> <shell> -c <command>`:
# pid 1 of its namespace is that fd exec (comm = the fd number), and it sets SANDBOX_RUNTIME=1.
RUNTIME_FD_EXEC = re.compile(r'/proc/self/fd/[0-9]+')  # ASCII digits: \d takes any Unicode digit
RUNTIME_SHELLS = frozenset({'bash', 'sh', 'zsh', 'dash'})


def runtime_pid_one(argv: list[str] | None, runtime_set: bool) -> bool:
    """pid 1 is the sandbox runtime's fd exec running a shell's -c command, and the runtime's flag is set. The flag
    alone is env, forgeable by anyone: it only narrows the argv match, never stands for it."""
    return (runtime_set and argv is not None and len(argv) >= 3 and RUNTIME_FD_EXEC.fullmatch(argv[0]) is not None
            and argv[1].rsplit('/', 1)[-1] in RUNTIME_SHELLS and argv[2] == '-c')


def below_first_namespace(levels: Callable[[], int], readlink: Callable[[str], str]) -> bool:
    """NSpid depth over 1, or, as bubblewrap mounts its own /proc (NSpid then shows one level), a pid namespace link
    other than the kernel's first one's. Unreadable -> False."""
    with contextlib.suppress(OSError, ValueError):
        if levels() > 1:
            return True
    with contextlib.suppress(OSError):
        return readlink('/proc/self/ns/pid') != INITIAL_PID_NAMESPACE
    return False


def live_nested(platform: str, levels: Callable[[], int], readlink: Callable[[str], str],
                pid_one_comm: Callable[[], str | None], pid_one_argv: Callable[[], list[str] | None],
                runtime_set: Callable[[], bool]) -> bool:
    """This process runs in the Bash sandbox's own PID namespace, read live from the kernel, never from a record:
    below the kernel's first namespace AND that namespace's pid 1 is bubblewrap or the sandbox runtime's fd exec. A
    container, devcontainer or WSL2 session (pid 1 init, systemd, docker-init, a shell) is not nested. Not Linux, or
    unreadable -> False."""
    if not platform.startswith('linux') or not below_first_namespace(levels, readlink):
        return False
    return pid_one_comm() == SANDBOX_PID_ONE or runtime_pid_one(pid_one_argv(), runtime_set())

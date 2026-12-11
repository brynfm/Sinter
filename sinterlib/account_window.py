"""The shortcut line for a second Claude account (j68 T10, spec D9): a second VS Code instance whose Claude Code reads
`CLAUDE_CONFIG_DIR=<home>\\.claude-<name>` (own login, settings, sessions db) and whose VS Code profile folder is
`<appdata>\\Code-<name>` (own settings and secret store; the extensions folder stays shared). The extension reads
CLAUDE_CONFIG_DIR from its own process only, hence a variable set before `code` starts, not a VS Code setting.
Windows only: other systems were not asked for."""
from __future__ import annotations

import os
import re
from typing import Mapping

from sinterlib.config import Refusal

WINDOWS = os.name == 'nt'
NAME = re.compile(r'[a-z0-9]{1,16}')


def shortcut_line(name: str, env: Mapping[str, str], windows: bool | None = None) -> str:
    """`cmd /c "set CLAUDE_CONFIG_DIR=...&& code --user-data-dir "...""`: runnable as a shortcut's target. No space
    before `&&`: `set` would keep it in the value."""
    if not (WINDOWS if windows is None else windows):
        raise Refusal('account-window is Windows only: on another system, start VS Code with CLAUDE_CONFIG_DIR set '
                      'and its own --user-data-dir (INSTALL.md, "Optional: a second Claude account on one PC").')
    if not NAME.fullmatch(name):
        raise Refusal(f'--name is 1 to 16 lowercase letters or digits (got {name!r}).')
    for variable in ('USERPROFILE', 'APPDATA'):
        if not env.get(variable):
            raise Refusal(f'{variable} is not set: it names the folders the line points at.')
    config_dir = f"{env['USERPROFILE'].rstrip(chr(92))}\\.claude-{name}"
    profile_dir = f"{env['APPDATA'].rstrip(chr(92))}\\Code-{name}"
    return f'cmd /c "set CLAUDE_CONFIG_DIR={config_dir}&& code --user-data-dir "{profile_dir}""'

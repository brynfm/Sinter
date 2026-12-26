"""land: refuses a landing that brings more new tests per new code file than the project allows (the installed
`testing.py shape` counts and holds the limit) and gives no reason; a reason given is printed. The test run itself
only warns. A counter that is missing, breaks or hangs never blocks a landing."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from git_start import Tree
from sessions_base import NO_WINDOW
from sessions_land_state import LandError, _text, ask_git
from sessions_store import title_of

MAP = Path('.claude') / 'tests.json'
SECONDS = 30
TOO_MANY = ('{subject}: {tests} new tests for {modules} new code files; {limit} pass without a reason. Drop those '
            'whose fault another test catches already, or give a commit message a line `New-tests: <why>`, then land '
            'again.')
NOT_COUNTED = 'New tests not counted: {why}.'
REASON_GIVEN = ('{subject}: {tests} new tests for {modules} new code files, past the {limit} that need no reason; the '
                'one given: {why}')
REASON = re.compile(r'^New-tests:[ \t]*(\S.*)$', re.MULTILINE | re.IGNORECASE)


def new_tests_checked(where: Path | Tree, base: str, tip: str, subject: str, runner: Path | None,
                      env: Mapping[str, str]) -> list[str]:
    """Lines to print for base..tip, checked out in `where`; LandError 1 past the limit with no `New-tests:` line."""
    tree = Path(where.folder) if isinstance(where, Tree) else where
    if runner is None or not (tree / MAP).is_file():
        return []
    try:
        code, out, err = _counted(tree, base, runner, env)
        if code != 0:
            return [NOT_COUNTED.format(why=title_of((err.strip().splitlines() or [f'exit {code}'])[-1]))]
        found = json.loads(out)['flags']
        if not found:
            return []
        said = {'subject': subject, **{key: int(found[0][key]) for key in ('tests', 'modules', 'limit')}}
        messages = ask_git(where, 'log', '--format=%B', f'{base}..{tip}')
    except (OSError, ValueError, LookupError, TypeError, subprocess.TimeoutExpired, LandError) as error:
        return [NOT_COUNTED.format(why=type(error).__name__)]
    if messages.returncode != 0:
        return [NOT_COUNTED.format(why=f'git log, exit {messages.returncode}')]
    reason = REASON.search(_text(messages.stdout))
    if reason is None:
        raise LandError(1, TOO_MANY.format(**said))
    return [REASON_GIVEN.format(**said, why=title_of(reason[1]))]


def _counted(tree: Path, base: str, runner: Path, env: Mapping[str, str]) -> tuple[int, str, str]:
    """The counter's (exit code, stdout, stderr). Files, not pipes: a pipe that a hung git still holds would keep the
    landing lock past the time limit."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        ran = subprocess.run([sys.executable, str(runner), 'shape', '--since', base, '--only', 'tests', '--json'],
                             cwd=tree, env={**os.environ, **env, 'PYTHONIOENCODING': 'utf-8',
                                            'GIT_NO_REPLACE_OBJECTS': '1'},
                             stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=SECONDS,
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
        texts = []
        for file in (out, err):
            file.seek(0)
            texts.append(file.read().decode('utf-8', 'replace'))
    return ran.returncode, texts[0], texts[1]

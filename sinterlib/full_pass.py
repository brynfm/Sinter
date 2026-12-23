"""Install's line on the full tier: does the testing record hold a passed full run on the installed sha? Warn only,
never refuse: install's Check stays the daily gate (decision 2026-12-15, testing overhaul); push-main refuses on the
same facts. Asked through `testing.py status --json`, its full_by_head field."""
import json
import subprocess
import sys
from pathlib import Path

from sinterlib import config
from sinterlib.proven import ORIGIN_MAIN, docs_after, own_commits

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
STATUS_TIMEOUT_SECONDS = 30  # status --json reads the record only
SHORT = 12
NONE = 'Full pass: none on {sha} (the push batch runs it).'
UNKNOWN = 'Full pass: unknown on {sha} ({why}).'
PASSED_EXITS = (0, 2)  # as sessions_push_main.PASSED_EXITS: a passed full line records exit 0 today


def runner(env) -> Path:
    """The installed testing.py, where push-main's lookup finds it: the config's skills."""
    return config.config_dir(env) / 'skills' / 'testing' / 'testing.py'


def lines(sinter: Path, env, canary: bool, harness: str, dirty: list, extensions_failed: bool) -> list:
    """After the canary's proof line: NONE when neither HEAD nor the pushed commit it only adds docs/ to has a passed
    full run, UNKNOWN when the record cannot say, else
    nothing. Only where proven.prove speaks: off the canary, off Claude, outside a clone's own top folder, with
    --uncommitted dirt or after a failed extensions step: nothing."""
    if not canary or harness != config.CLAUDE or dirty or extensions_failed:
        return []
    found = own_commits(sinter, 'HEAD^{commit}')
    if not found:
        return []
    sha = head = found[0]
    pushed = own_commits(sinter, f'{ORIGIN_MAIN}^{{commit}}')
    if pushed and docs_after(sinter, pushed[0], head):
        sha = pushed[0]  # the commit the proof names
    try:
        runs = _full_runs(sinter, env)
    except Exception as error:  # never refuses: whatever fails, the line says unknown
        runs = f'{type(error).__name__}: {" ".join(str(error).split())}'
    if isinstance(runs, str):
        return [UNKNOWN.format(sha=sha[:SHORT], why=runs)]
    return [] if passed(runs.get(sha)) or passed(runs.get(head)) else [NONE.format(sha=sha[:SHORT])]


def passed(run) -> bool:
    """As sessions_push_main.full_passed (tests/test_full_pass.py pins both): passed, exit 0 or 2, a full_id,
    committed_tree true, at least one covered target, not `all skipped`; a bool is no number."""
    if not isinstance(run, dict):
        return False
    code, covered = run.get('exit'), run.get('covered')
    return (run.get('passed') is True and type(code) is int and code in PASSED_EXITS
            and isinstance(run.get('full_id'), str) and run.get('committed_tree') is True
            and type(covered) is int and covered > 0 and run.get('reason') != 'all skipped')


def _full_runs(sinter: Path, env):
    """status --json's full_by_head, or why it cannot be read (a str)."""
    script, command = runner(env), 'testing.py status --json'
    if not script.is_file():
        return f'testing.py not found at {script}'
    try:
        ran = subprocess.run([sys.executable, str(script), 'status', '--json'], cwd=sinter, env=dict(env),
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=STATUS_TIMEOUT_SECONDS,
                             creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return f'{command} did not answer in {STATUS_TIMEOUT_SECONDS} s'
    if ran.returncode != 0:
        return f'{command} exited {ran.returncode}'
    try:
        status = json.loads(ran.stdout.decode('utf-8', errors='replace'))
    except (ValueError, RecursionError):
        status = None
    runs = status.get('full_by_head') if isinstance(status, dict) else None
    return runs if isinstance(runs, dict) else f'{command} printed no full_by_head'

"""Fakes for tests/test_sinter_window.py (loaded by pytest only): the fake checkout's template with stub programs on
`pre-sinter` (`cide.py`) and `sinter-rename` (`sinter.py`, `skills/sessions/skill/sessions.py`), and the stub source.

Stub: logs `[script, *argv]` to `<SINTER_STUB_DIR>/log.jsonl` (var unset, as in a rehearsal's child env:
`<HOME>/../stub`), its env to `env.jsonl` when `log_env` exists; exit 2 when no command template of its script fits the
argv (placeholders wildcard, `{rehearse}` either form); `fail_at.txt` lines `<key> <exit> [<output line>]` fail that
command before any effect. Effects: `apply` moves `<claude>/cide` -> `sinter`, a non-check rollback moves it back,
`install` adds the new extension to `editor.txt`, `rename_project` moves the test-record folder in `<claude>/sinter/tests`
(as testing.py names it), `--history` also the history folder, `plan` prints `plan.txt` when
present, `old_plan` prints `old_plan.txt` (else items computed from `editor.txt`), `old_apply*` edit `editor.txt`,
`old_plan_ag` prints `old_plan_ag.txt` (else no item). Listings (`rollback_check`, `end_check`; M6 stdout protocol):
`<key>.raw` printed as is, else REHEARSAL_LINE (rehearsing), a stray line, `LISTED <n>` and the paths of `<key>.txt`;
`end_check` adds `<claude>/sinter/tokens.db*` but SQLite sidecars. A `tokens` file in the stub folder: F8 also
writes `tokens.db.bak-<stamp>` and `tokens.db` (WAL, left open: `-wal`, `-shm` stay) there, as sessions_rename.py does."""

from __future__ import annotations

import subprocess
from pathlib import Path

DEV = {'GIT_AUTHOR_NAME': 'Dev', 'GIT_AUTHOR_EMAIL': 'dev@example.invalid',
       'GIT_COMMITTER_NAME': 'Dev', 'GIT_COMMITTER_EMAIL': 'dev@example.invalid'}
SINTER = {'GIT_AUTHOR_NAME': 'Sinter', 'GIT_AUTHOR_EMAIL': 'sinter@example.invalid',
          'GIT_COMMITTER_NAME': 'Sinter', 'GIT_COMMITTER_EMAIL': 'sinter@example.invalid'}
MACHINE = 'fakebox'
SHARED_URL = 'https://example.invalid/shared.git'
STUB_ENV = 'SINTER_STUB_DIR'

STUB = r'''"""Stub @MINE@ for the window tests: see tests/sinter_window_fakes.py."""
import json
import os
import re
import sys
from pathlib import Path

MINE = @MINE@
COMMANDS = @COMMANDS@
stub = Path(os.environ.get('SINTER_STUB_DIR') or Path(os.environ['HOME']).parent / 'stub')
claude = Path(os.environ['CLAUDE_CONFIG_DIR'])
args = sys.argv[1:]


def fits(template, given):
    for rehearse in ([], ['--rehearse', None]):
        want = []
        for item in template[1:]:
            want += rehearse if item == '{rehearse}' else [item]
        if len(want) == len(given) and all(w is None or re.fullmatch(r'\{\w+\}', w) or w == g
                                           for w, g in zip(want, given)):
            return True
    return False


def move(source, target):
    if source.exists() and not target.exists():
        source.rename(target)


def extensions(add=(), drop=()):
    path = stub / 'editor.txt'
    have = [name for name in path.read_text().split() if name not in drop]
    path.write_text(''.join(name + '\n' for name in have + [name for name in add if name not in have]))


def slug(path):
    return re.sub('[^A-Za-z0-9]', '-', path)


def record(path):
    return slug(os.path.normcase(os.path.realpath(path)))


history = MINE.endswith('sessions.py') and args[-1:] == ['--history']
given = args[:-1] if history else args
key = next((key for key, template in COMMANDS.items() if template[0] == MINE and fits(template, given)), None)
with open(stub / 'log.jsonl', 'a', encoding='utf-8') as handle:
    handle.write(json.dumps([MINE, *args]) + '\n')
if (stub / 'log_env').exists():
    with open(stub / 'env.jsonl', 'a', encoding='utf-8') as handle:
        handle.write(json.dumps(dict(os.environ)) + '\n')
if key is None:
    print('stub: no command fits', args)
    sys.exit(2)
fail_at = stub / 'fail_at.txt'
for line in fail_at.read_text().splitlines() if fail_at.exists() else ():
    parts = line.split(None, 2)
    if parts and parts[0] == key:
        print(parts[2] if len(parts) > 2 else 'stub: ' + key + ' fails')
        sys.exit(int(parts[1]))
store = claude / 'sinter'  # sessions_tokens.db_path: the state folder
if key == 'apply':
    move(claude / 'cide', claude / 'sinter')
elif key in ('rollback', 'rollback_accept'):
    move(claude / 'sinter', claude / 'cide')
elif key in ('rollback_check', 'end_check'):
    raw = stub / (key + '.raw')
    if raw.exists():
        print(raw.read_text(encoding='utf-8'), end='')
    else:
        listed = stub / (key + '.txt')
        paths = [line for line in listed.read_text(encoding='utf-8').splitlines() if line] if listed.exists() else []
        if key == 'end_check' and store.is_dir():  # migrate never lists SQLite sidecars
            paths = [str(path) for path in sorted(store.glob('tokens.db*'))
                     if not path.name.endswith(('-wal', '-shm'))] + paths
        if '--rehearse' in args:
            print('REHEARSAL: every root under ' + args[args.index('--rehearse') + 1])
        print('stub: ' + key)
        print('LISTED ' + str(len(paths)))
        print(''.join('  - ' + path + '\n' for path in paths), end='')
elif key == 'install':
    extensions(add=['sinter.sinter'])
elif key == 'rename_project':
    old, new = args[args.index('--from') + 1], args[args.index('--to') + 1]
    move(claude / 'sinter' / 'tests' / record(old), claude / 'sinter' / 'tests' / record(new))
    if history:
        move(claude / 'projects' / slug(old), claude / 'projects' / slug(new))
    if (stub / 'tokens').exists():
        import sqlite3
        store.mkdir(parents=True, exist_ok=True)
        (store / 'tokens.db.bak-20261205-120000').write_bytes(b'backup copy')
        connection = sqlite3.connect(store / 'tokens.db')
        connection.execute('pragma journal_mode=wal')
        connection.execute('create table if not exists rows (path text)')
        connection.execute("insert into rows values ('moved')")
        connection.commit()
        sys.stdout.flush()
        os._exit(0)  # the connection never closed: its -wal and -shm stay, as beside a live store
elif key == 'old_plan_ag':
    planned = stub / 'old_plan_ag.txt'
    print(planned.read_text(encoding='utf-8') if planned.exists() else 'Nothing to change.')
elif key == 'plan':
    planned = stub / 'plan.txt'
    print(planned.read_text(encoding='utf-8') if planned.exists() else 'plan: nothing refused')
elif key == 'old_plan':  # lines as cidelib/extensions.py format_lines prints them (its 226-233)
    planned = stub / 'old_plan.txt'
    have = (stub / 'editor.txt').read_text().split()
    computed = (('  install  VS Code cide.cide\n' if 'cide.cide' not in have else '')
                + ('  extra    VS Code sinter.sinter: not needed here; remove it on your yes: --apply '
                   '--remove-extension sinter.sinter\n' if 'sinter.sinter' in have else '')
                + '  same     3 of 4 VS Code extensions needed here\nReminder: restart the editor.')
    print(planned.read_text() if planned.exists() else computed)
elif key == 'old_apply':
    extensions(add=['cide.cide'])
elif key == 'old_apply_remove':
    extensions(add=['cide.cide'], drop=['sinter.sinter'])
'''


def git(cwd: Path, *args: str, env: dict, identity: dict | None = None) -> str:
    # No inherited hooks or sample files in the checkout and bare repositories copied for every test.
    if args and args[0] == 'init':
        args = ('init', '--template=', *args[1:])
    ran = subprocess.run(['git', *args], cwd=cwd, env={**env, **(identity or {})}, capture_output=True, text=True)
    assert ran.returncode == 0, f'git {args}: {ran.stderr}'
    return ran.stdout.strip()


def stub_source(mine: str, commands: dict) -> str:
    return STUB.replace('@MINE@', repr(mine)).replace('@COMMANDS@', repr(commands))


def write(root: Path, files: dict[str, str], newline: str = '\n') -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8', newline=newline)


def build_template(base: Path, crlf: bool, env: dict, script: bytes, commands: dict) -> None:
    """`Dev/CIDE` (main = `pre-sinter`, pushed to bare `remote.git`) with the window script, stub `cide.py`, and the
    old-name git state F3 moves; `sinter-rename` (Sinter identity) drops `cidelib`/`cide.py`, adds the new stubs."""
    remote, checkout = base / 'remote.git', base / 'Dev' / 'CIDE'
    ending = '\r\n' if crlf else '\n'  # a crlf checkout holds crlf files, as checkout writes them
    checkout.mkdir(parents=True)
    git(base, 'init', '-q', '--bare', '-b', 'main', str(remote), env=env)
    git(checkout, 'init', '-q', '-b', 'main', env=env)
    if crlf:
        git(checkout, 'config', 'core.autocrlf', 'true', env=env)
    (checkout / 'scripts').mkdir()
    data = script.replace(b'\r\n', b'\n')
    (checkout / 'scripts' / 'sinter_window.py').write_bytes(data.replace(b'\n', b'\r\n') if crlf else data)
    write(checkout, {'README.md': 'fake checkout\n', '.gitignore': '__pycache__/\n', 'cidelib/__init__.py': '',
                     'cide.py': stub_source('cide.py', commands)}, ending)
    git(checkout, 'add', '-A', env=env)
    git(checkout, 'commit', '-q', '-m', 'base', env=env, identity=DEV)
    git(checkout, 'tag', 'pre-sinter', env=env)
    git(checkout, 'remote', 'add', 'origin', str(remote), env=env)
    git(checkout, 'push', '-q', 'origin', 'main', env=env)
    git(checkout, 'config', 'cide.sharedUrl', SHARED_URL, env=env)
    git(checkout, 'update-ref', 'refs/cide/shared/main', 'HEAD', env=env)
    write(checkout / '.git' / 'cide', {'state.json': '{}\n'})
    git(checkout, 'checkout', '-q', '-b', 'sinter-rename', env=env)
    git(checkout, 'rm', '-q', '-r', 'cidelib', 'cide.py', env=env)
    sessions = 'skills/sessions/skill/sessions.py'
    write(checkout, {'README.md': 'fake checkout, new names\n', 'sinterlib/__init__.py': '',
                     'sinter.py': stub_source('sinter.py', commands), sessions: stub_source(sessions, commands)},
          ending)
    git(checkout, 'add', '-A', env=env)
    git(checkout, 'commit', '-q', '-m', 'rename', env=env, identity=SINTER)
    git(checkout, 'checkout', '-q', 'main', env=env)

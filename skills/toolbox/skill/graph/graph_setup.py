"""graph.py setup, remove and status: one repository's graph folder, ignore lines and its line in the setup record.

Everything a setup adds to a repository is named here, and remove deletes nothing else. The install: graph_install.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import time
from pathlib import Path
from typing import Callable, Mapping

import graph_fresh
import graph_ignore
import graph_install
import graph_run
from graph_install import Say, SetupError

FIRST_UPDATE_TIMEOUT_SECONDS = 600
WEEK_SECONDS = 7 * 86400
Refresh = Callable[[Path, list[str], Path, dict[str, str], float], tuple[bool, str]]


def _main_tree(cwd: Path) -> Path:
    """The main root when cwd is in the main tree, else a refusal."""
    main = graph_fresh.main_root(cwd)
    if main is None:
        raise SetupError('code graph: not a git repository')
    top = graph_fresh.git(cwd, 'rev-parse', '--show-toplevel')
    folders = graph_fresh.git(cwd, 'rev-parse', '--path-format=absolute', '--git-dir', '--git-common-dir')
    if top is None or folders is None:
        raise SetupError(f'code graph: run this in the main tree, {main}')
    git_dir, common_dir = (folders.splitlines() + ['', ''])[:2]
    if not graph_fresh.same_path(Path(top.strip()), main):
        raise SetupError(f'code graph: this is a linked worktree; run this in the main tree, {main}')
    if not graph_fresh.same_path(Path(git_dir), Path(common_dir)):
        raise SetupError('code graph: a bare repository has no main tree; not available here')
    return main


def _read_record(state: Path) -> dict:
    """roots.json, strictly: a damaged one stops setup and remove, or they would drop other repositories."""
    try:
        record = json.loads((state / graph_fresh.ROOTS_FILE).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {'roots': []}
    except (OSError, ValueError):
        record = None
    roots = record.get('roots') if isinstance(record, dict) else None
    if not isinstance(roots, list) or not all(isinstance(root, str) for root in roots):
        raise SetupError(f'the setup record ({graph_fresh.ROOTS_FILE} in the state folder) is damaged; '
                         'nothing changed', 1)
    return record


def _same_root(root: str, main: Path) -> bool:
    return os.path.normcase(root) == os.path.normcase(main.resolve())


def _recorded(record: dict, main: Path) -> bool:
    return any(_same_root(root, main) for root in record['roots'])


def _write_roots(state: Path, record: dict, roots: list[str]) -> None:
    text = json.dumps({**record, 'roots': roots}, indent=1) + '\n'
    graph_install.write_file(state / graph_fresh.ROOTS_FILE, text.encode())


def _drop_root(state: Path, main: Path) -> list[str]:
    """Take this root out of the record; the roots still in it."""
    record = _read_record(state)
    kept = [root for root in record['roots'] if not _same_root(root, main)]
    _write_roots(state, record, kept)
    return kept


def _gone(root: str) -> bool:
    """No repository there now: deleted, or a drive that is away. One that cannot be read still counts as there."""
    try:
        os.stat(os.path.join(root, '.git'))
        return False
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return True
    except OSError:
        return False


def _refuse_foreign_graph(main: Path, recorded: bool) -> None:
    folder = graph_fresh.graph_dir(main)
    if graph_fresh.graph_tracked(main):
        raise SetupError(f'{folder} is tracked by git, so it came with the repository; nothing changed')
    if graph_fresh.graph_linked(main):
        raise SetupError(f'{folder} is or holds a link; nothing changed')
    if not recorded and os.path.lexists(folder):
        raise SetupError(f'{folder} exists but is not in the setup record (someone else\'s graph, or this repository '
                         'was moved?); nothing changed. '
                         'Move or delete it yourself, then run setup again')


def _undo(steps: list[Callable[[], object]], folder: Path, state: Path) -> list[str]:
    """Run the steps, last first; what could not be undone."""
    problems = []
    for step in reversed(steps):
        try:
            step()
        except (OSError, SetupError) as error:
            problems.append(f'not undone: {graph_run.scrub(str(error), state)}')
    if os.path.lexists(folder):
        problems.append(f'{folder} could not be deleted whole: delete it yourself')
    return problems


def _first_graph(main: Path, state: Path, env: dict[str, str], recorded: bool, refresh: Refresh, say: Say) -> str:
    """The record, ignore lines, the graph. '' = done; else why the graph failed. A first setup that fails takes back
    all it added; a repository already set up keeps everything."""
    _refuse_foreign_graph(main, recorded)  # again: the install took minutes, and a failure deletes this folder
    folder = graph_fresh.graph_dir(main)
    exclude = graph_ignore.exclude_file(main)
    undo: list[Callable[[], object]] = []
    try:
        if not recorded:  # first in, last out: a kill at any point leaves a root that setup and remove recover
            record = _read_record(state)
            undo.append(lambda: _drop_root(state, main))
            _write_roots(state, record, [*record['roots'], str(main.resolve())])
            undo.append(lambda: graph_install.delete_tree(folder))
        if graph_ignore.add_ignore_file(main / graph_fresh.IGNORE_FILE):
            undo.append(lambda: graph_ignore.drop_ignore_file(main))
        if graph_ignore.add_exclude_lines(exclude):
            undo.append(lambda: graph_ignore.drop_exclude_lines(exclude))
        ok, detail = refresh(main, graph_run.graphify_command(state), state, env, FIRST_UPDATE_TIMEOUT_SECONDS)
    except BaseException:
        for problem in [] if recorded else _undo(undo, folder, state):
            say(f'code graph: {problem}')
        raise
    if ok:
        return ''
    return '; '.join([detail, *([] if recorded else _undo(undo, folder, state))])


def _set_up(main: Path, state: Path, environ: Mapping[str, str], say: Say, refresh: Refresh) -> int:
    recorded = _recorded(_read_record(state), main)
    _refuse_foreign_graph(main, recorded)
    graph_ignore.exclude_file(main)  # refuses a linked one before the install
    env = graph_run.child_env({**environ, 'PATH': graph_install.outside_path(environ.get('PATH', ''), main)})
    if not (graph_install.installed(state) and graph_install.starts(state, env)):
        graph_install.install(state, env, main, say)
        say(graph_install.audit(state, env, main))
    for name in graph_install.prune(state):
        say(f'old install {name} is in use: left; the next setup deletes it')
    say('building the code graph' if not recorded else 'already set up; refreshing the code graph')
    detail = _first_graph(main, state, env, recorded, refresh, say)
    if detail:
        say(f'refresh failed: {detail}' if recorded else
            f'not set up: the first graph failed ({detail}). What setup added to the repository is undone; '
            'the Graphify install stays (graph.py remove deletes it when no project uses it)')
        return 1
    say(f'code graph ready: {main} (Graphify {graph_run.pinned_version()}); folders left out of it: '
        f'{graph_fresh.IGNORE_FILE}')
    return 0


def _guarded(say: Say, state: Path, action: Callable[[], int]) -> int:
    try:
        return action()
    except SetupError as problem:
        say(str(problem))
        return problem.code
    except OSError as error:
        say(f'code graph: failed ({graph_run.scrub(str(error), state)})')
    except KeyboardInterrupt:
        say('code graph: stopped')
    return 1


def setup(cwd: Path, environ: Mapping[str, str], say: Say, refresh: Refresh) -> int:
    state = graph_run.state_dir(environ)

    def action() -> int:
        main = _main_tree(cwd)
        with graph_install.setup_lock(state):
            return _set_up(main, state, environ, say, refresh)
    return _guarded(say, state, action)


def _delete_unused_installs(state: Path, say: Say) -> bool | None:
    """With no recorded repository left on disk: delete every install of ours. The missing roots stay recorded: one on
    a drive that comes back is set up again by setup. None = one is left, nothing done; else whether all went. Lock
    held."""
    if not all(_gone(root) for root in _read_record(state)['roots']):
        return None
    before = graph_install.any_install(state)
    left = graph_install.prune(state, everything=True)
    for name in left:
        say(f'install {name} is in use: left; run remove again to delete it')
    return before and not left


def _remove(main: Path, state: Path, say: Say) -> int:
    if not _recorded(_read_record(state), main):
        deleted = _delete_unused_installs(state, say)
        say('code graph not set up here; '
            + ('the unused Graphify install is removed' if deleted else 'nothing removed'))
        return 0
    folder = graph_fresh.graph_dir(main)
    if graph_fresh.graph_tracked(main) or graph_fresh.is_link(folder):
        raise SetupError(f'{folder} is tracked by git or a link; nothing removed')
    exclude = graph_ignore.exclude_file(main)
    if os.path.lexists(folder) and not graph_install.delete_tree(folder):
        raise SetupError(f'{folder} could not be deleted whole (in use?); run remove again', 1)
    if not graph_ignore.drop_ignore_file(main):
        say(f'{graph_fresh.IGNORE_FILE} left: not setup\'s file, or tracked by git')
    graph_ignore.drop_exclude_lines(exclude)
    others = _drop_root(state, main)
    say(f'code graph removed: {main}')
    deleted = _delete_unused_installs(state, say)
    if deleted:
        say('no other project uses the Graphify install: deleted too')
    elif deleted is None:
        say(f'Graphify install kept for {len(others)} other set-up repositories')
    return 0


def drop_orphan_graph(main: Path, state: Path) -> None:
    """An update that outlived a remove made graphify-out again, unrecorded and no longer ignored: delete it. Decided
    under the lock on a strict read; a busy lock, a missing or damaged record: left."""
    if not (state / graph_fresh.ROOTS_FILE).is_file():
        return
    with contextlib.suppress(SetupError, OSError), graph_install.setup_lock(state):
        if not (_recorded(_read_record(state), main) or graph_fresh.graph_tracked(main)
                or graph_fresh.graph_linked(main)):
            graph_install.delete_tree(graph_fresh.graph_dir(main))


def remove(cwd: Path, environ: Mapping[str, str], say: Say) -> int:
    state = graph_run.state_dir(environ)

    def action() -> int:
        main = _main_tree(cwd)
        if not state.is_dir():
            raise SetupError('code graph not set up here; nothing removed')
        with graph_install.setup_lock(state):
            return _remove(main, state, say)
    return _guarded(say, state, action)


def _recent_lookups(log: Path) -> int:
    since, count = time.time() - WEEK_SECONDS, 0
    try:
        with log.open('rb') as lines:
            for line in lines:
                try:
                    at = json.loads(line)['time']
                    count += isinstance(at, (int, float)) and math.isfinite(at) and at >= since
                except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
                    continue
    except OSError:
        pass
    return count


def _graph_line(main: Path, state: Path, age: Callable[[float], str]) -> str:
    stamp = graph_fresh.read_stamp(main) if graph_fresh.set_up_here(main, state) else None
    if stamp is None:
        return 'this repository: not set up'
    try:
        size = graph_fresh.graph_path(main).stat().st_size
    except OSError:
        return 'this repository: set up, graph missing (graph.py setup makes it again)'
    return f'this repository: graph {age(time.time() - stamp["time"])} old, {size / 1_000_000:.1f} MB'


def status(cwd: Path, environ: Mapping[str, str], say: Say, age: Callable[[float], str], log_name: str) -> int:
    state = graph_run.state_dir(environ)
    present = 'installed' if graph_install.installed(state) else 'not installed (or from an older lock)'
    say(f'Graphify {graph_run.pinned_version() or "(no lock file)"}: {present}')
    try:
        roots = _read_record(state)['roots']
        say(f'set-up repositories: {len(roots)}')
        for root in roots:
            say(f'  {root}' + ('' if Path(root).is_dir() else ' (folder missing)'))
    except SetupError as problem:
        say(str(problem))
    main = graph_fresh.main_root(cwd)
    say(_graph_line(main, state, age) if main else 'this folder: not a git repository')
    say(f'lookups in the last 7 days: {_recent_lookups(state / log_name)}')
    return 0

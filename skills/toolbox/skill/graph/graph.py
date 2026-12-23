"""Code graph lookups through one pinned Graphify install per machine: the only way Sinter runs Graphify.

Usage: graph.py def|callers|callees|tests|affected NAME | importers|outline FILE [--depth N: callers, affected]
       graph.py update|status|setup|remove
Exit 0 answered, or a message why the graph cannot answer (then grep); 1 lookup error or failed setup;
2 refused argument; 3 ambiguous name; 4 no match.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import graph_fresh  # noqa: E402
import graph_run  # noqa: E402

LOG_FILE = 'lookups.jsonl'
LOOKUP_CODES = (0, 1, 3, 4)  # upstream's; any other child code -> 1 (2 = refused here only)
OLD_INSTALL = 'Graphify install is from an older lock: graph.py setup renews it'
REMOVED = 'code graph no longer set up here'
OLDER_SHOWN = 5
BRANCH_SHOWN = 20


def _say(text: str, stream=None) -> None:
    stream = stream or sys.stdout
    try:
        stream.write(text + '\n')
    except UnicodeEncodeError:  # a console code page without the character
        encoding = getattr(stream, 'encoding', None) or 'ascii'
        stream.write(text.encode(encoding, errors='replace').decode(encoding) + '\n')


def _age(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    if minutes < 60:
        return f'{minutes} min'
    if minutes < 48 * 60:
        return f'{minutes // 60} h'
    return f'{minutes // (24 * 60)} d'


def _listed(names: list[str], shown: int) -> str:
    more = len(names) - shown
    return ', '.join(names[:shown]) + (f' (+{more} more)' if more > 0 else '')


def _log(state: Path, entry: dict) -> None:
    """One line per lookup, never its arguments; a read-only state folder skips it."""
    try:
        state.mkdir(parents=True, exist_ok=True)
        with (state / LOG_FILE).open('a', encoding='utf-8') as out:
            out.write(json.dumps(entry) + '\n')
    except OSError:
        pass


def _update(main: Path, command: list[str], state: Path, env: dict[str, str],
            timeout: float = graph_run.UPDATE_TIMEOUT_SECONDS) -> tuple[bool, str]:
    """Rebuild main's graph (code only, no clustering); the stamp's values are taken before, written after exit 0."""
    stamp = graph_fresh.make_stamp(main, graph_run.pinned_version())
    result = graph_run.run_child([*command, 'update', str(main), '--no-cluster'], state, env, timeout)
    if result.code != 0:
        lines = (result.stderr or result.stdout).strip().splitlines()
        return False, graph_run.scrub(lines[-1], state) if lines else 'no output'
    try:
        graph_fresh.write_stamp(main, stamp)
    except OSError as error:
        return False, f'graph rebuilt, stamp not written: {error}'
    return True, ''


def _refresh(main: Path, command: list[str], state: Path, env: dict[str, str]) -> tuple[bool, str] | None:
    """_update for lookups and `update`, which hold no lock. None = another session's remove came between: the graph
    this update made again is deleted."""
    done = _update(main, command, state, env)
    if not graph_fresh.set_up_here(main, state):
        import graph_setup  # here: only this rare case needs it
        graph_setup.drop_orphan_graph(main, state)
        return None
    return done


def _old_install(state: Path) -> bool:
    return not graph_run.built_from_lock(state / (graph_run.pinned_version() or 'unpinned'))


def _state_problem(cwd: Path, state: Path) -> str | None:
    """The repository = the tree cwd is in and, from a worktree, the main one."""
    top = next((folder for folder in (cwd, *cwd.parents) if os.path.lexists(folder / '.git')), None)
    main = graph_fresh.main_root(cwd) if state.is_absolute() else None
    return graph_run.state_problem(state, [root for root in (top, main) if root])


class Unavailable(Exception):
    def __init__(self, outcome: str, message: str, project: str = ''):
        super().__init__(message)
        self.outcome, self.project = outcome, project


def _prepare(cwd: Path, state: Path) -> tuple[Path, dict, list[str]]:
    """(main root, stamp, Graphify command) for a repository set up on this machine, or Unavailable."""
    main = graph_fresh.main_root(cwd)
    if main is None:
        raise Unavailable('not-git', 'code graph unavailable: not a git repository')
    stamp = graph_fresh.read_stamp(main) if graph_fresh.set_up_here(main, state) else None
    if stamp is None:
        raise Unavailable('not-set-up', "code graph not set up here (toolbox: graph.py setup on the user's yes)",
                          main.name)
    command = graph_run.graphify_command(state)
    if not Path(command[0]).is_file():
        raise Unavailable('unavailable', 'code graph unavailable: the pinned Graphify is not installed '
                          '(graph.py setup)', main.name)
    try:
        state.mkdir(parents=True, exist_ok=True)  # the child's cwd
    except OSError:
        raise Unavailable('unavailable', 'code graph unavailable here: no state folder', main.name) from None
    return main, stamp, command


class Lookup:
    """One lookup's run: preconditions, refresh, the child call, notes and the log line."""

    def __init__(self, sub: str, args: list[str], cwd: Path, environ):
        self.sub, self.args, self.cwd = sub, args, cwd
        self.state = graph_run.state_dir(environ)
        self.env = graph_run.child_env(environ)
        self.started = time.monotonic()
        self.project = ''
        self.refreshed = False
        self.notes: list[str] = []

    def finish(self, outcome: str, answer: str = '', code: int = 0) -> int:
        self.log(outcome, len(answer.encode('utf-8')))
        return code

    def log(self, outcome: str, size: int) -> None:
        _log(self.state, {'time': round(time.time(), 3), 'project': self.project, 'sub': self.sub,
                          'ms': int((time.monotonic() - self.started) * 1000), 'bytes': size,
                          'refreshed': self.refreshed, 'outcome': outcome})

    def run(self) -> int:
        try:
            main, stamp, command = _prepare(self.cwd, self.state)
        except Unavailable as problem:
            self.project = problem.project
            _say(f'{problem}; use grep')
            return self.finish(problem.outcome)
        self.project = main.name
        if not self.freshen(main, stamp, command):
            _say(f'{REMOVED}; use grep')
            return self.finish('not-set-up')
        if self.refreshed:  # the graph now matches main's new HEAD and edits
            stamp = graph_fresh.read_stamp(main) or stamp
        branch = graph_fresh.branch_changes(self.cwd, stamp)
        result = graph_run.lookup([*command, self.sub, *self.args, '--graph', str(graph_fresh.graph_path(main))],
                                  graph_fresh.graph_path(main), self.state, self.env)
        if result is None:
            _say('graph busy, try again (or use grep)')
            return self.finish('busy')
        if result.code is None:
            _say(f'code graph lookup {result.stderr}; use grep')
            return self.finish('timed-out' if result.stderr == graph_run.TIMED_OUT else 'not-started')
        lines, dropped = graph_fresh.drop_branch_lines(result.stdout.splitlines(), branch, main,
                                                       self.sub == 'affected')
        answer = '\n'.join(lines)
        if answer:
            _say(answer)
        if result.stderr.strip():
            _say(result.stderr.rstrip(), sys.stderr)
        if branch:
            gone = f' ({dropped} answer lines there dropped)' if dropped else ''
            self.notes.append(f'not in graph (branch changes): {_listed(branch, BRANCH_SHOWN)}; grep these{gone}')
        if _old_install(self.state):
            self.notes.append(OLD_INSTALL)
        for note in self.notes:
            _say(note)
        code = result.code if result.code in LOOKUP_CODES else 1
        return self.finish('no-answer' if code else 'answered', answer, code)

    def freshen(self, main: Path, stamp: dict, command: list[str]) -> bool:
        """Update when the query needs it. False = no longer set up here after it."""
        changed = graph_fresh.stale(main, stamp)
        file_lookup = self.sub in graph_run.FILE_LOOKUPS
        if graph_fresh.refresh_needed(main, stamp, changed, file_lookup, self.args[0]):
            if not graph_fresh.writable(graph_fresh.graph_dir(main)):
                self.notes.append('code graph read-only here, answered from a graph '
                                  f'{_age(time.time() - stamp["time"])} old')
                if changed:
                    self.notes.append(f'graph older than: {_listed(changed, OLDER_SHOWN)}')
                return True
            _say('refreshing the code graph')
            done = _refresh(main, command, self.state, self.env)
            if done is None:
                return False
            ok, detail = done
            if ok:
                self.refreshed = True
                return True
            self.notes.append(f'refresh failed ({detail}); answered from the old graph')
        if changed:
            self.notes.append(f'graph older than: {_listed(changed, OLDER_SHOWN)}')
        return True


def update(cwd: Path, environ) -> int:
    state = graph_run.state_dir(environ)
    try:
        main, _stamp, command = _prepare(cwd, state)
    except Unavailable as problem:
        _say(str(problem))
        return 0
    if not graph_fresh.writable(graph_fresh.graph_dir(main)):
        _say('code graph read-only here: not refreshed')
        return 0
    started = time.monotonic()
    done = _refresh(main, command, state, graph_run.child_env(environ))
    if done is None:
        _say(REMOVED)
        return 0
    ok, detail = done
    _say(f'code graph updated ({time.monotonic() - started:.0f} s)' if ok else f'refresh failed: {detail}')
    if _old_install(state):
        _say(OLD_INSTALL)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ('-h', '--help'):
        _say(__doc__.strip())
        return 0 if argv else 2
    sub, args = argv[0], argv[1:]
    try:
        checked = graph_run.check_args(sub, args)
    except graph_run.Refused as refused:
        _say(f'refused: {refused.reason}', sys.stderr)
        return 2
    cwd = Path.cwd()
    if problem := _state_problem(cwd, graph_run.state_dir(os.environ)):
        _say(problem)
        return 0
    if sub == 'update':
        return update(cwd, os.environ)
    if sub in ('setup', 'remove', 'status'):
        import graph_setup  # here: lookups never need it
        if sub == 'setup':
            return graph_setup.setup(cwd, os.environ, _say, _update)
        if sub == 'remove':
            return graph_setup.remove(cwd, os.environ, _say)
        return graph_setup.status(cwd, os.environ, _say, _age, LOG_FILE)
    return Lookup(sub, checked, cwd, os.environ).run()


if __name__ == '__main__':
    sys.exit(main())

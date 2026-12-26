"""`testing.py behind`: tests what landed on the main branch in a checkout of its own, after the fact, so no session
waits for it. Run by the session that landed, as a background shell task (it reports back when it ends); by hand the
same. One pass at a time per project (OS lock). Targeted run from..to; a failure is rerun once on `to` (flaky),
checked on `from` (older break or environment: no culprit), else bisected over the first-parent commits. Open
failures live in behind-failures.jsonl until a later pass sees them green; `testing.py status` lists them. Its runs
record in a folder of their own (behind-runs): their unit locks never pause a builder's run; never the full tier,
never the short lane. Git and runs get no caller GIT_DIR, GIT_WORK_TREE ... (a hook's), no replace refs."""
from __future__ import annotations

import argparse
import json
import os
import secrets
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any, NamedTuple

import git_start
import testing_covered
import testing_once
import testing_turn
from testing_launch import NO_WINDOW, PAUSED_EXIT
from testing_leftovers import _long
from testing_queue import HELD_ERRNOS, Queue
from testing_records import BEHIND_ENV, SHARED_ENV, now_utc, stamp

LOCK_FILE = 'behind.lock'
STATE_FILE = 'behind.json'
FAILURES_FILE = 'behind-failures.jsonl'
RUNS_FOLDER = 'behind-runs'     # in the record folder: behind's own run records and unit locks
ENV_DIR = 'SINTER_BEHIND_DIR'   # the checkouts' folder; else beside the test-turn folder (checkouts_base)
ROUNDS = 3                      # passes per call while the branch tip keeps moving
WAIT_SECONDS = 60               # between tries while queued runs wait or a run pauses
WAIT_TRIES = 60                 # then this pass gives up; `from` stays, the next pass covers it
UNPROVEN_EXIT = 3               # something selected was not proven (no run, CANNOT RUN, a unit never started)
SCRUBBED = ('SINTER_TEST_TURN', 'SINTER_JOB', 'SINTER_PI_RUN', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID')
GIT_LOCATION = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY',
                'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_PREFIX')
NAME_SURROGATE = 0x20000000    # the reparse tag bit of a junction, a symlink, a volume mounted in a folder
NO_SUCH_TARGET = 'names no such target'  # testing.py's error for a target the map lacks

Runner = Callable[[Path, Sequence[str]], dict]  # (tree, testing.py words) -> its --json object


class Paused(Exception):
    """The machine stayed busy past WAIT_TRIES: the pass ends, `from` kept."""


class BehindError(Exception):
    pass


class NoAnswer(Exception):
    """A rerun died without a report: neither green nor failed. The next pass asks again."""


class CannotRun(Exception):
    """A rerun cannot run at this commit (a tool is missing there): asking again changes nothing."""


def checkouts_base(env: Mapping[str, str]) -> Path:
    """Beside the test-turn folder (per user, outside every config folder): LOCALAPPDATA's, else ~/.local/state's."""
    if override := env.get(ENV_DIR):
        return Path(override)
    return testing_turn.folder(env).parent / 'behind'


def git_env(env: Mapping[str, str]) -> dict[str, str]:
    """No repository, index or tree named by the caller (a git hook exports them; `-C` does not override them)."""
    return {**{name: value for name, value in env.items() if name.upper() not in GIT_LOCATION},
            'GIT_NO_REPLACE_OBJECTS': '1'}


def child_env(env: Mapping[str, str], folder: Path) -> dict[str, str]:
    """The runs' environment: no caller identity, job, turn token or git location; records in behind-runs."""
    found = {name: value for name, value in git_env(env).items() if name not in SCRUBBED}
    return {**found, BEHIND_ENV: '1', 'SINTER_TESTS_DIR': str(folder / RUNS_FOLDER), SHARED_ENV: str(folder)}


def parsed(stdout: str, stderr: str, code: int) -> dict:
    """The run's --json object. No object (killed, crashed, cut off) = `died` and an error, whatever the exit code:
    never a report that names nothing."""
    start = stdout.find('{')
    try:
        found, _ = json.JSONDecoder().raw_decode(stdout[start:]) if start >= 0 else (None, 0)
    except ValueError:
        found = None
    if not isinstance(found, dict):
        said = stderr.strip()
        last = f': {said.splitlines()[-1].strip()}' if said else ''
        return {'exit': code, 'died': True, 'error': said if code == 2 and said else f'exit {code}, no report{last}'}
    found.setdefault('exit', code)
    if code == 2 and 'error' not in found and 'scope' not in found:
        found['error'] = stderr.strip() or 'exit 2'
    return found


def real_runner(env: Mapping[str, str], folder: Path) -> Runner:
    script = Path(__file__).with_name('testing.py')

    def run(tree: Path, words: Sequence[str]) -> dict:
        done = subprocess.run([sys.executable, str(script), *words, '--json'], cwd=tree, env=child_env(env, folder),
                              stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW)
        return parsed(done.stdout.decode('utf-8', 'replace'), done.stderr.decode('utf-8', 'replace'), done.returncode)
    return run


# --- git --------------------------------------------------------------------------------------------------------

def _git_run(folder: Path, *args: str) -> subprocess.CompletedProcess:
    return git_start.git(folder, *args, env=git_env(os.environ), seconds=None, own=True)


def _git(folder: Path, *args: str, check: bool = True) -> str:
    done = _git_run(folder, *args)
    if check and done.returncode != 0:
        raise BehindError(f'git {" ".join(args)}: {done.stderr.decode("utf-8", "replace").strip()}')
    return done.stdout.decode('utf-8', 'replace').strip() if done.returncode == 0 else ''


def _is_ancestor(folder: Path, older: str, newer: str) -> bool:
    return _git_run(folder, 'merge-base', '--is-ancestor', older, newer).returncode == 0


def _hooks_off(tree: Path) -> list[str]:
    empty = tree.parent / 'no-hooks'
    empty.mkdir(parents=True, exist_ok=True)
    return ['-c', f'core.hooksPath={empty}']


def checkout(main: Path, tree: Path, sha: str) -> None:
    """The detached checkout at `sha`: made once, then reused; untracked files go, ignored ones stay (venvs, builds).
    Its own entry only is dropped when its folder went (never a repo-wide prune: another worktree's drive may be
    away); a stale index.lock (a pass killed mid-checkout) goes: the pass lock says no git of ours runs there."""
    off = _hooks_off(tree)
    if not (tree / '.git').exists():
        if os.path.lexists(tree):  # gone before git looks: git follows a junction and deletes what is behind it
            try:
                tree.rmdir()  # an empty folder, or a junction itself
            except OSError:
                raise BehindError(f'{tree} is in the way: not a checkout of this repository') from None
        _git(main, 'worktree', 'remove', '--force', str(tree), check=False)
        _git(main, *off, 'worktree', 'add', '--detach', str(tree), sha)
        return
    gitdir = _git(tree, 'rev-parse', '--absolute-git-dir', check=False)
    if gitdir:
        with suppress(OSError):
            (Path(gitdir) / 'index.lock').unlink()
    looks = sys.platform == 'win32'  # elsewhere git leaves what a symlink leads to alone
    if looks:
        _links_aside(tree, sha)
    _git(tree, *off, 'checkout', '--force', '--detach', sha)
    if looks:
        _loose_links_aside(tree)  # judged by the new commit's .gitignore
    _git(tree, 'clean', '-fd')


def _links_aside(tree: Path, sha: str) -> None:
    """Git for Windows enters a link a test left in the checkout and deletes or overwrites the files behind it. Before
    the checkout: each link at, over or under a path of the commit there or of `sha` goes."""
    tracked = {path.casefold() for path in (*_listed(tree, 'ls-files', '-z'),
                                            *_listed(tree, 'ls-tree', '-r', '-z', '--name-only', sha))}
    over = {above for path in tracked for above in _folders_of(path)}
    _take_away(tree, [link for link in _links_in(tree, over) if link.name.casefold() in over
                      or not tracked.isdisjoint([link.name.casefold(), *_folders_of(link.name.casefold())])])


def _loose_links_aside(tree: Path) -> None:
    """Before `git clean`, which enters a link with an ignored file behind it: each link git neither tracks nor ignores
    goes. The ignored ones stay (a package folder's own): clean leaves those alone."""
    if not (links := _links_in(tree)):
        return
    asked = git_start.git(tree, 'check-ignore', '-z', '--stdin', env=git_env(os.environ), seconds=None, own=True,
                          data='\0'.join(link.name for link in links).encode(errors='replace'))  # it cannot say: none is ignored
    kept = {name.casefold() for name in (*asked.stdout.decode('utf-8', 'replace').split('\0'),
                                         *_listed(tree, 'ls-files', '-z'))}  # a folder may keep an older name's case
    _take_away(tree, [link for link in links if link.name.casefold() not in kept])


def _listed(tree: Path, *args: str) -> list[str]:
    """Paths by a git command with -z, as they are: `_git` would strip a leading space."""
    done = _git_run(tree, *args)
    if done.returncode != 0:
        raise BehindError(f'git {" ".join(args)}: {done.stderr.decode("utf-8", "replace").strip()}')
    return [path for path in done.stdout.decode('utf-8', 'replace').split('\0') if path]


def _folders_of(path: str) -> list[str]:
    parts = path.split('/')
    return ['/'.join(parts[:count]) for count in range(1, len(parts))]


class _Link(NamedTuple):
    path: str
    name: str  # from the checkout's folder, as git writes it
    is_folder: bool


def _links_in(tree: Path, needed: Collection[str] = ()) -> list[_Link]:
    """Windows: every junction, symlink and mounted volume in the checkout, none entered. A folder that cannot be listed is
    passed over, as git cannot list it either; one in `needed` holds a path git knows by name: an error."""
    root = _long(str(tree))
    folders, found = [root], []
    while folders:
        folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT and info.st_reparse_tag & NAME_SURROGATE:
                        found.append(_Link(entry.path, os.path.relpath(entry.path, root).replace(os.sep, '/'),
                                           bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY)))
                    elif stat.S_ISDIR(info.st_mode):
                        folders.append(entry.path)
        except FileNotFoundError:
            continue  # gone since its parent was read
        except OSError as error:
            if folder == root or os.path.relpath(folder, root).replace(os.sep, '/').casefold() in needed:
                raise BehindError(f'{folder}: could not be looked at for links ({error})') from None
    return found


def _take_away(tree: Path, links: Sequence[_Link]) -> None:
    for link in links:
        try:
            (os.rmdir if link.is_folder else os.unlink)(link.path)
        except FileNotFoundError:
            continue
        except OSError as error:
            raise BehindError(f'{tree}: the link {link.name} is in the way and could not be taken away ({error}): '
                              'take it away by hand') from None


def culprit_fields(main: Path, sha: str) -> dict[str, Any]:
    """sha, subject, and the job its subject (a merge: its merged commits') names."""
    subject = _git(main, 'log', '-1', '--format=%s', sha, check=False)
    subjects = _git(main, 'log', '--format=%s', f'{sha}^1..{sha}', check=False).splitlines() or [subject]
    jobs = [job for line in subjects for job in sorted(testing_once.covered_jobs(line))]
    return {'culprit': sha, 'subject': subject, 'job': jobs[0] if jobs else None}


def read_map(tree: Path) -> dict | None:
    """The checkout's test map as written; None when absent or unreadable (the runner then decides)."""
    try:
        found = json.loads((tree / '.claude' / 'tests.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and isinstance(found.get('targets'), list) else None


def map_targets(tree: Path) -> dict[str, bool] | None:
    """Target name -> it has a `one` command, at this checkout; None: no readable map."""
    found = read_map(tree)
    if found is None:
        return None
    return {str(t['name']): bool(t.get('one')) for t in found['targets'] if isinstance(t, dict) and 'name' in t}


# --- records ----------------------------------------------------------------------------------------------------

def _read_lines(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return []
    found = []
    for raw in text.splitlines():
        with suppress(ValueError):
            line = json.loads(raw)
            if isinstance(line, dict):
                found.append(line)
    return found


def _append(folder: Path, line: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / FAILURES_FILE).open('a', encoding='utf-8') as sink:
        sink.write(json.dumps(line) + '\n')


def open_failures(folder: Path) -> list[dict]:
    """Failures a pass recorded and no later pass saw green, oldest first."""
    lines = _read_lines(folder / FAILURES_FILE)
    closed = {line.get('id') for line in lines if line.get('kind') == 'closed'}
    return [line for line in lines if line.get('kind') == 'open' and line.get('id') not in closed]


def failure_text(line: Mapping[str, Any]) -> str:
    what = f'{line.get("target")}' + (f' {line["test"]}' if line.get('test') else ' (whole target)')
    if line.get('why'):
        return f'{what}: no culprit: {line["why"]}'
    if not line.get('culprit'):
        return f'{what}: fails at {str(line.get("from"))[:10]} too (environment or an older break): no culprit'
    job = f' ({line["job"]})' if line.get('job') else ''
    log = f'; log {line["log"]}' if line.get('log') else ''
    return f'{what}: culprit {str(line["culprit"])[:10]} {line.get("subject", "")}{job}{log}'


def status_lines(folder: Path) -> list[str]:
    found = open_failures(folder)
    return [f'behind: {len(found)} open failure(s) on the main branch'] + [f'  {failure_text(f)}' for f in found] \
        if found else []


def _from_sha(main: Path, folder: Path, records: Sequence[Mapping[str, Any]], to: str) -> str:
    """behind.json's sha, else the newest passed full run's head, else to^; never one that is not an ancestor."""
    with suppress(OSError, ValueError):
        state = json.loads((folder / STATE_FILE).read_text(encoding='utf-8'))
        if isinstance(state, dict) and isinstance(state.get('from'), str) and _is_ancestor(main, state['from'], to):
            return state['from']
    for line in reversed(records):
        head = line.get('head')
        if (line.get('kind') == 'run' and line.get('target') == 'full' and line.get('passed') is True
                and isinstance(head, str) and head and _is_ancestor(main, head, to)):
            return head
    return _git(main, 'rev-parse', f'{to}^', check=False) or to


def _tickets_waiting(where: Path) -> bool:
    """A queued run or a reserved place: behind goes after them."""
    try:
        queue = Queue(where)
        now = queue.now_ns()
        return any(queue.blocking(ticket, now) for ticket in queue.listing())
    except OSError:
        return False


# --- one pass ---------------------------------------------------------------------------------------------------

class Pass:
    def __init__(self, main: Path, tree: Path, folder: Path, runner: Runner, say: Callable[[str], None],
                 sleep: Callable[[float], None], queue_dir: Path | None):
        self.main, self.tree, self.folder, self.runner, self.say = main, tree, folder, runner, say
        self.sleep, self.queue_dir = sleep, queue_dir
        self.unproven = False  # something selected was not proven this call: exit UNPROVEN_EXIT

    def _call(self, words: Sequence[str], yield_first: bool = True) -> dict:
        """One runner call; waits while queued runs wait (behind goes last) and while the run pauses."""
        for _ in range(WAIT_TRIES):
            if yield_first and self.queue_dir is not None and _tickets_waiting(self.queue_dir):
                self.sleep(WAIT_SECONDS)
                continue
            found = self.runner(self.tree, list(words))
            if found.get('exit') != PAUSED_EXIT:
                return found
            self.sleep(WAIT_SECONDS)
        raise Paused('the machine stayed busy')

    def _answer(self, words: Sequence[str], yield_first: bool = True) -> dict:
        found = self._call(words, yield_first)
        if found.get('died'):
            raise NoAnswer(str(found.get('error')))
        if found.get('exit') == UNPROVEN_EXIT:
            why = [r.get('reason') for r in found.get('results') or [] if isinstance(r, dict) and r.get('reason')]
            at = _git(self.tree, 'rev-parse', 'HEAD', check=False)[:10]
            raise CannotRun(f'cannot run at {at}: {why[0] if why else "the run gave no reason"}')
        return found

    def passes(self, target: str, test: str | None, absent_ok: bool = True) -> bool:
        """Green at the checked-out commit. A target the map there lacks is absent: good. One test goes through --one
        (absent there: good, unless `absent_ok` is off: a failure just seen proves it is there), else the whole
        target (no `one` command). NoAnswer when it died, CannotRun."""
        targets = map_targets(self.tree)
        if targets is not None and target not in targets:
            return True
        if test and (targets is None or targets[target]):
            if absent_ok and not testing_once.still_there(self.tree, test):
                return True
            found = self._answer(['run', '--one', target, test], yield_first=False)
            if not found.get('error'):
                return found.get('exit') == 0
        found = self._answer(['run', '--target', target, '--job', 'none'])
        return found.get('exit') == 0 or NO_SUCH_TARGET in str(found.get('error') or '')

    def range_run(self, start: str) -> dict:
        plan = self._call(['run', '--plan', '--since', start, '--job', 'none'], yield_first=False)
        if plan.get('error') or plan.get('nothing_to_test'):
            return plan
        if plan.get('full'):  # the range reaches what only the full tier covers: every target, as targeted lines
            written = read_map(self.tree)
            if written is None:
                return {'exit': 2, 'error': 'the range needs the full tier and the map cannot be read'}
            names = [str(t['name']) for t in written['targets'] if isinstance(t, dict) and 'name' in t]
            command = ' (not the full command: the push batch runs it)' \
                if isinstance(written.get('full'), dict) and written['full'].get('command') else ''
            self.say(f'behind: the range touches what the full tier covers: every target runs{command}')
            return self._per_target(names, [], lambda name: ['run', '--target', name, '--job', 'none'])
        if not isinstance(plan.get('selected'), list):  # not the same as an empty list: it would read as a pass
            return {'exit': 2, 'error': f'the plan lists no targets (exit {plan.get("exit")})'}
        return self._per_target([str(unit) for unit in plan['selected']],
                                [r.get('name') if isinstance(r, dict) else r for r in plan.get('reused') or []],
                                lambda name: ['run', '--since', start, '--only', name, '--job', 'none'])

    def _per_target(self, selected: list[str], reused: Sequence[Any], words: Callable[[str], list[str]]) -> dict:
        """The range's targets one per call, so a run queued for the slots gets them between two targets (a push waits
        for one target, not the whole range). The calls' reports join: results, reused and selected lists; the worst
        exit. A call that ends in an error is said and leaves its target without a result, which keeps `from`; the rest
        still runs, so a failure beside it is recorded."""
        skip = {str(unit) for unit in reused}
        joined: dict = {'exit': 0, 'results': [], 'reused': [name for name in selected if name in skip],
                        'selected': selected}
        for name in (unit for unit in selected if unit not in skip):
            found = self._call(words(name))
            if found.get('error'):
                self.say(f'behind: {name}: no result ({found["error"]})')
                continue
            joined['exit'] = max(int(joined['exit']), int(found.get('exit') or 0))
            joined['results'] += found.get('results') or []
            joined['reused'] += found.get('reused') or []
        return joined

    def _close_green(self, to: str) -> None:
        """Each pass reruns the open failures at `to`; green (or its target gone from the map) closes them."""
        for line in open_failures(self.folder):
            try:
                green = self.passes(str(line.get('target')), line.get('test'), absent_ok=False)
            except (NoAnswer, CannotRun) as err:
                self.say(f'behind: still open, its rerun gave no answer ({err}): {failure_text(line)}')
                self.unproven = True
                continue
            if green:
                _append(self.folder, {'kind': 'closed', 'id': line.get('id'), 'time': stamp(now_utc()), 'at': to})
                self.say(f'behind: green again: {failure_text(line)}')

    def covered(self, start: str, to: str) -> None:
        """Every commit in start..to has a passed job run (test each change once): nothing re-runs; open failures
        still get their rerun at `to`."""
        self.say(f'behind: {start[:10]}..{to[:10]}: every commit already had a passed job run; not re-run')
        if open_failures(self.folder):
            checkout(self.main, self.tree, to)
            self._close_green(to)

    def run(self, start: str, to: str) -> bool:
        """True: `from` may move to `to` (every selected unit passed, failed and recorded, or could not run)."""
        span = f'{start[:10]}..{to[:10]}'
        checkout(self.main, self.tree, to)
        self._close_green(to)
        found = self.range_run(start)
        if found.get('error'):
            self.say(f'behind: no run ({found["error"]}); the next pass covers {span}')
            self.unproven = True
            return False
        results = {r.get('name'): r for r in found.get('results') or [] if isinstance(r, dict)}
        reused = {r.get('name') if isinstance(r, dict) else r for r in found.get('reused') or []}
        missing = [unit for unit in found.get('selected') or [] if unit not in results and unit not in reused]
        for name, result in results.items():
            if result.get('outcome') == 'CANNOT RUN':
                self.unproven = True
                self.say(f'behind: unverified: {name} cannot run here ({result.get("reason")})')
        failed = {name: r for name, r in results.items() if r.get('outcome') == 'FAIL'}
        if failed:
            try:
                self._failures(failed, start, to)
            except NoAnswer as err:  # what is recorded so far stays; the next pass skips it
                self.say(f'behind: {span}: {", ".join(failed)} failed, but a rerun to find the cause gave no answer '
                         f'({err}); the next pass tries again')
                self.unproven = True
                return False
        elif found.get('exit') not in (0, 2, UNPROVEN_EXIT):  # 2: paths no target covers; 3: CANNOT RUN, said above
            self.say(f'behind: {span}: exit {found.get("exit")} (nothing proven); the next pass tries again')
            self.unproven = True
            return False
        if missing:
            self.say(f'behind: {span}: not proven, never ran: {", ".join(missing)}; the next pass covers it')
            self.unproven = True
            return False
        if not failed:
            self.say(f'behind: {span}: PASS (a push still needs a job run of it: `covered`)')
        return True

    def _failures(self, failed: Mapping[str, Mapping[str, Any]], start: str, to: str) -> None:
        targets = map_targets(self.tree)  # at `to`: a target with no `one` is checked and bisected as a whole
        known = {(line.get('target'), line.get('test')) for line in open_failures(self.folder)}
        cases: list[tuple[str, str | None, Any]] = []
        for target, result in failed.items():
            log = result.get('log')
            tests = [] if result.get('reason') == 'timeout' else testing_once.failed_tests(Path(log) if log else None)
            if targets is not None and not targets.get(target, True):
                tests = []
            cases += [(target, test, log) for test in (tests or [None]) if (target, test) not in known]

        def ask(case: tuple[str, str | None, Any], check: Callable[..., Any], *words: Any) -> Any:
            """None: it cannot run there, so the failure is recorded without a culprit and the others go on."""
            try:
                return check(*words)
            except CannotRun as err:
                self._record(*case, start, to, None, str(err))
                return None
        cases = [case for case in cases if ask(case, self._flaky, case, to) is False]
        checkout(self.main, self.tree, start)
        at_start = [(case, ask(case, self.passes, case[0], case[1])) for case in cases]
        for case in (case for case, good in at_start if good is False):
            self._record(*case, start, to, None)
        commits = _git(self.main, 'rev-list', '--first-parent', '--reverse', f'{start}..{to}').split()
        for case in (case for case, good in at_start if good):
            if culprit := ask(case, self._bisect, commits, case[0], case[1]):
                self._record(*case, start, to, culprit)
        checkout(self.main, self.tree, to)

    def _flaky(self, case: tuple[str, str | None, Any], to: str) -> bool:
        target, test, _ = case
        if not self.passes(target, test, absent_ok=False):
            return False
        _append(self.folder, {'kind': 'flaky', 'target': target, 'test': test, 'at': to, 'time': stamp(now_utc())})
        self.say(f'behind: flaky: {target} {test or "(whole target)"} failed, then passed on {to[:10]}')
        return True

    def _bisect(self, commits: Sequence[str], target: str, test: str | None) -> str:
        """The first commit it fails at; the range's start passes, its last commit fails."""
        good, bad = -1, len(commits) - 1
        while bad - good > 1:
            middle = (good + bad) // 2
            checkout(self.main, self.tree, commits[middle])
            if self.passes(target, test):
                good = middle
            else:
                bad = middle
        return commits[bad]

    def _record(self, target: str, test: str | None, log: Any, start: str, to: str, culprit: str | None,
                why: str | None = None) -> None:
        line = {'kind': 'open', 'id': secrets.token_hex(4), 'target': target, 'test': test, 'log': log,
                'from': start, 'to': to, 'time': stamp(now_utc()),
                **(culprit_fields(self.main, culprit) if culprit else {'culprit': None}),
                **({'why': why} if why else {})}
        _append(self.folder, line)
        self.say(f'behind FAIL {failure_text(line)}')


def behind(main: Path, folder: Path, branch: str | None, env: Mapping[str, str], runner: Runner,
           say: Callable[[str], None] = print, sleep: Callable[[float], None] = time.sleep) -> int:
    """Passes until the branch tip stays put (at most ROUNDS). 0: green, or another pass runs; 1: open failures;
    3: something selected not proven; 75: the machine stayed busy; 2: git, lock or setup error."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(folder / LOCK_FILE, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOINHERIT', 0))
    except OSError as err:
        say(f'behind: cannot open its lock in {folder} ({err})')
        return 2
    try:
        try:
            testing_turn._lock(descriptor)
        except OSError as err:
            if err.errno not in HELD_ERRNOS:
                say(f'behind: cannot lock {folder / LOCK_FILE} ({err})')
                return 2
            say('behind: already running for this project; if it began before this landing, run behind again '
                'when it ends')
            return 0
        try:
            return _rounds(main, folder, branch, env, runner, say, sleep)
        finally:
            with suppress(OSError):
                testing_turn._unlock(descriptor)
    finally:
        os.close(descriptor)


def _rounds(main: Path, folder: Path, branch: str | None, env: Mapping[str, str], runner: Runner,
            say: Callable[[str], None], sleep: Callable[[float], None]) -> int:
    from testing_records import read_records  # noqa: PLC0415
    try:
        branch = branch or _git(main, 'rev-parse', '--abbrev-ref', 'HEAD')
        tree = checkouts_base(env) / testing_turn.worktree_key(main)[:16]
        try:
            queue_dir: Path | None = testing_turn.folder(env)
        except RuntimeError:  # no home folder
            queue_dir = None
        one = Pass(main, tree, folder, runner, say, sleep, queue_dir)
        for _ in range(ROUNDS):
            to = _git(main, 'rev-parse', f'{branch}^{{commit}}')
            start = _from_sha(main, folder, read_records(folder), to)
            if start == to:
                say(f'behind: {branch} at {to[:10]}: nothing new since the last pass')
                if open_failures(folder):  # a failure that was only load closes on a quiet rerun, not on a new commit
                    checkout(main, tree, to)
                    one._close_green(to)
                break
            records = read_records(folder)
            if not testing_covered.untested(main, start, to, records, testing_covered.counter(main)):
                one.covered(start, to)
            elif not one.run(start, to):
                break
            (folder / STATE_FILE).write_text(json.dumps({'from': to, 'time': stamp(now_utc())}), encoding='utf-8')
            if _git(main, 'rev-parse', f'{branch}^{{commit}}') == to:
                break
    except Paused:
        say('behind: PAUSED: the machine stayed busy; run behind again later')
        return PAUSED_EXIT
    except (BehindError, RuntimeError, OSError) as err:  # RuntimeError: no home folder; OSError: git missing, disk
        say(f'behind: {err}')
        return 2
    return 1 if open_failures(folder) else UNPROVEN_EXIT if one.unproven else 0


def add_parser(commands: Any) -> None:
    parser = commands.add_parser(
        'behind', help='test what landed on the main branch since the last pass, in a checkout of its own; name the '
        'commit that broke a test (run it as a background task). Exit 0 green, 1 open failures (status lists them; a '
        'later pass closes the green ones), 3 something not proven, 75 machine busy, 2 setup error')
    parser.add_argument('--branch', help="the branch landings go to (default: the main tree's branch)")


def command(args: argparse.Namespace) -> int:
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    root = testing.repo_root(Path.cwd()) or Path.cwd()
    main, folder = testing.main_root(root), testing.record_dir(root, os.environ)
    return behind(main, folder, args.branch, os.environ, real_runner(os.environ, folder))

"""`push [--dry-run]`: the user, in a terminal of their own, tests and pushes the checked-out branch with one command,
whatever tool wrote the commits.
Nothing goes out that `testing.py proof` does not call proven for exactly this commit; one ref, a fast-forward, on a
lease. Needs no session record and no store; writes neither. Part of sessions.py, one module per area."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import locale
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

import git_start
import prepush_scan
import role_fence
import role_identity as identity
import sessions_role_store as roles
from privacy_hooks_install import hook_state, HooksRefused
from push_range import AS_SENT, commits_lacking, RangeUnknown
from sessions_base import _plural, config_root, load_records, NO_WINDOW, process_state, record_state, RecordsUnavailable
from sessions_base import State, this_machine_stamp
from sessions_codex_gate import CODEX_ENV
from sessions_land_ignored import nothing_in_the_way
from sessions_land_run import IN_PROGRESS, runner_candidates, runner_path
from sessions_land_state import GIT_SECONDS, LandError, LONG_PATHS
from sessions_store import Connection, sanitize

HEADS, TAGS = 'refs/heads/', 'refs/tags/'
TEST_MAP = '.claude/tests.json'
SHOWN_NAMES, SHOWN_COMMITS, SHORT = 10, 30, 7
CODEX_SANDBOX = 'CODEX_SANDBOX'  # as testing_sandbox.SANDBOX_ENV: the start of the names its sandbox sets
# Where git looks for the repository: the folder alone decides here, for git and for the tests.
REPOSITORY_ENV = frozenset({
    'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE', 'GIT_PREFIX', 'GIT_NAMESPACE', 'GIT_OBJECT_DIRECTORY',
    'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_SHALLOW_FILE', 'GIT_GRAFT_FILE', 'GIT_EXTERNAL_DIFF'})
PAUSED = 75
STOPPED = 130  # Ctrl+C
END_SECONDS = 20  # after Ctrl+C the runner ends its tests itself: this long is waited for it
FIRST_LOOK = 'first-look'  # as testing_first.NAME: the runner's quick checks, which it records nowhere
MARKS = re.compile(r'(FAIL|CANNOT RUN) +(\S+)(?:  \((.*)\)|  .*)?|  log: (.+)|(PAUSED): (.*)')  # the runner's own lines

NOTHING = 'Nothing was pushed.'
OWN_TERMINAL = 'Open a terminal of your own.'
FROM_A_CHAT = 'This window was opened from a chat ({name} is set): close the whole program, then start it yourself.'
UNDER_A_CHAT = 'A chat cannot push: this command runs under {harness}. ' + OWN_TERMINAL
# its variable also reaches a program opened from a pane (`code .`), whose new terminals carry it on
IN_HERDR = ('This is a Herdr window, or was opened from one. Other programs can type into those, so the code would '
            'prove nothing here. ' + OWN_TERMINAL + ' In a program opened from Herdr: close the whole program first, '
            'then start it yourself.')
UNSURE = 'Cannot tell whether a chat started this: {why}. ' + OWN_TERMINAL
SEAT_HELD = 'This project has a coordinator: {name} pushes (push-main).'
SEAT_CODE = 'This project has a coordinator seat: one more code is asked at the push.'
SEAT_UNCHECKED = ("This project has a coordinator seat. It is not checked at the push: Sinter's push hook is not "
                  'installed here.')
AHEAD = ('The server has {commits} you do not have. Run: git pull --no-rebase {source} {branch}\n'
         'Then run this again. A conflict: ask a chat to solve it.')
ANOTHER_SERVER = ("git would ask another server than the one it pushes to, so this command cannot check the push. Ask a "
                  "chat to look at git's url.insteadOf settings here.")
NO_TESTS = 'This project has no tests Sinter knows: nothing is tested.'
TESTS_REMOVED = "This batch removes the project's tests: nothing is tested."
OWN_RIGHTS = "The tests run this project's code with your own rights."
KEY_AGAIN = 'If git asked for a passphrase or password just now, it may ask once or twice more at the push.'
SECRET = 'Ask a chat to take it out of commit {commits}: a new commit on top is not enough.'
FAILED = 'Nothing was pushed: tests failed on {sha}{targets}.'
TELL = 'Tell any chat here: "The push stopped on failed tests. See testing.py status, fix them, commit."'
FAILED_EARLY = 'A quick check failed before the tests: its words are above.'
NOT_COMMITTED = ('Not committed, and tests read them: {names}. Ask a chat to commit these, put them aside, or add them to '
                 '.gitignore if a tool made them.')
TESTS_WROTE = 'The tests wrote {names}, which tests also read. Ask a chat to add them to .gitignore.'
TESTS_CHANGED = ('If you did not change them, the tests did: ask a chat to take them out of git and add them to '
                 '.gitignore.')
NOT_PROVEN = 'Not proven: {why}. Run this again: only what is missing is tested.'
NOT_FINISHED = 'git did not finish the push: its words are above. Run this again: what passed is not tested again.'

Walk = list[identity.Proc] | None
Ran = subprocess.CompletedProcess[bytes]
Git = Callable[..., Ran]


class Refused(Exception):
    """The command ends here; str() is what the user reads. ends: NOTHING follows as the last line."""

    def __init__(self, text: str, code: int = 1, ends: bool = True) -> None:
        super().__init__(text)
        self.code, self.ends = code, ends


@dataclass(frozen=True)
class Project:
    root: Path
    branch: str
    sha: str
    env: Mapping[str, str]
    git: Git
    runner: Path | None

    def ran(self, *args: str, console: bool = False) -> Ran:
        return self.git(self.root, *args, env=self.env, console=console)

    def ask(self, *args: str) -> str | None:
        """git's answer; None: it said no."""
        ran = self.ran(*args)
        return ran.stdout.decode('utf-8', 'replace').strip() if ran.returncode == 0 else None

    def need(self, *args: str) -> str:
        ran = self.ran(*args)
        if ran.returncode != 0:
            raise Refused(f'git {args[0]} failed: {ran.stderr.decode("utf-8", "replace").strip()}')
        return ran.stdout.decode('utf-8', 'replace').strip()


@dataclass(frozen=True)
class Target:
    remote: str
    address: str  # raw: shown only through shown_address
    server: str | None  # the branch's commit there; None: the server has no such branch
    base: str | None  # what the batch is compared with
    note: str
    held: tuple[str, ...]  # its branches' and tags' ids, in this repository or not: scan and list go by these alone
    commits: tuple[str, ...]  # what that server lacks, newest first


@dataclass(frozen=True)
class Plan:
    """Steps 1 to 6: all that is known before the code is asked. Nothing ran, nothing changed but remote-tracking refs."""
    project: Project
    target: Target
    settings: str
    proof: Mapping[str, Any]
    seat: str | None  # what to say of the coordinator's seat

    @property
    def ref(self) -> str:
        return HEADS + self.project.branch

    @property
    def to_run(self) -> list[Mapping[str, Any]]:
        return [unit for unit in self.proof['selected'] if unit['state'] == 'to_run']


def run_push(folder: Path, env: Mapping[str, str], dry_run: bool, *, walk: Callable[[], Walk] | None = None,
             console: Callable[[], identity.Console | None] | None = None, git: Git | None = None,
             runner: Path | None = None) -> int:
    """Exit 0 pushed, or nothing to push; 1 refused; 130 stopped with Ctrl+C."""
    try:
        above = (walk or identity.read_walk)()
        typed_at = _own_terminal(env, above, None if dry_run else console or identity.open_console)
        plan = _planned(folder, env, git or run_git, runner or runner_path(env))
        _say(*_plan_lines(plan))
        if dry_run:
            _say('Dry run: no test ran. ' + NOTHING)
            return 0
        _code_typed(env, above, typed_at, 'test and push' if plan.to_run else 'push')
        started = None
        if plan.to_run and _still_to_run(plan):
            started = datetime.now(timezone.utc)
            _tests_ran(plan)
        _still_proven(plan, started)
        _sent(plan)
        return 0
    except Refused as refusal:
        _say(*str(refusal).split('\n'), *([NOTHING] if refusal.ends else []))
        return refusal.code
    except KeyboardInterrupt:
        _say('', NOTHING)
        return STOPPED


def _say(*lines: str) -> None:
    """Names, subjects and paths come from the repository: no control or bidi character reaches the terminal."""
    for line in lines:
        print(sanitize(line).replace('\n', '\\n'), flush=True)


# -- 1: who, and where -------------------------------------------------------------------------------------------------

def _own_terminal(env: Mapping[str, str], walk: Walk, console: Callable[[], identity.Console | None] | None,
                  ) -> identity.Console | None:
    """owner_at_console's rule without its code, each refusal naming its cause; it judges all of it again at the code."""
    found = [mark for mark in map(identity.marker, walk or ()) if mark is not None]
    if found:
        raise Refused(UNSURE.format(why='a node program Sinter does not know runs above it')
                      if set(found) == {identity.UNPROVEN}
                      else UNDER_A_CHAT.format(harness=next(each for each in found if each != identity.UNPROVEN).title()))
    if (name := _chat_variable(env)) is not None:
        raise Refused(FROM_A_CHAT.format(name=name))
    if identity.in_herdr(env, walk):
        raise Refused(IN_HERDR)
    if walk is None:
        raise Refused(UNSURE.format(why='the programs above it cannot be read'))
    if identity.in_bash_sandbox():
        raise Refused(UNSURE.format(why='it runs in a sandbox'))
    if console is None:
        return None
    opened = console()
    if opened is None:
        raise Refused('There is no terminal here to type the code in. ' + OWN_TERMINAL)
    return opened


def _chat_variable(env: Mapping[str, str]) -> str | None:
    """The name of a variable a chat's shell carries (as _harness_env, and Codex's), never its value."""
    marks = {identity.SESSION_ENV, *identity.PI_ENV_KEYS, *CODEX_ENV}
    return next((name for name in sorted(env) if (key := name.upper()) in marks
                 or key.startswith((CODEX_SANDBOX, 'ANTIGRAVITY_'))
                 or key == 'AI_AGENT' and env[name].strip().lower() == 'pi'), None)


def _planned(folder: Path, env: Mapping[str, str], git: Git, runner: Path | None) -> Plan:
    own = {name: value for name, value in env.items()
           if name.upper() not in REPOSITORY_ENV}
    project = _project(folder, own, git, runner)
    seat = _seat(project)
    target = _target(project)
    settings = _settings(project)
    proof = _proof(project, target.base, plan=True)
    _may_test(proof)
    _scanned(project, target)
    return Plan(project, target, settings, proof, seat)


def _project(folder: Path, env: Mapping[str, str], git: Git, runner: Path | None) -> Project:
    here = Project(folder, '', '', env, git, runner)
    top = here.ask('rev-parse', '--show-toplevel')
    if not top:
        raise Refused(f'No git project here: {folder}.')
    here = replace(here, root=Path(top))
    git_folder = Path(here.need('rev-parse', '--absolute-git-dir'))
    if under_way := next((name for name in IN_PROGRESS if (git_folder / name).exists()), None):
        raise Refused(f'A {"merge" if under_way == "MERGE_HEAD" else "rebase"} is under way here: ask a chat to finish it.')
    head = here.ask('symbolic-ref', '-q', 'HEAD') or ''
    if not head.startswith(HEADS):
        raise Refused('No branch is checked out here (detached HEAD): check one out first.')
    sha = here.ask('rev-parse', '--verify', '-q', 'HEAD^{commit}')
    if not sha:
        raise Refused('This branch has no commit yet.')
    return replace(here, branch=head.removeprefix(HEADS), sha=sha)


def run_git(folder: Path, *args: str, env: Mapping[str, str], console: bool = False) -> Ran:
    """console: on the user's terminal, no time limit, so git and ssh can ask for a passphrase; an `ls-remote` answer
    is still read. Else hidden, stdin closed, by git_start: a person chose this folder. AS_SENT: checks read the
    objects a push sends."""
    command = ['git', *LONG_PATHS, *args]  # a bare name, never looked up here: sessions.py's exe search variable
    env = {**env, **AS_SENT}
    try:
        if console:
            return subprocess.run(command, cwd=folder, env=env, stdout=subprocess.PIPE if args[0] == 'ls-remote' else None)
        return git_start.git(folder, *command[1:], seconds=GIT_SECONDS, env=env, own=True)
    except (OSError, ValueError) as error:  # ValueError: a form git_start does not start
        raise Refused(f'Cannot run git: {error}') from None
    except subprocess.TimeoutExpired:
        raise Refused(f'git {args[0]} gave no answer in {GIT_SECONDS} s.') from None


# -- 2: the coordinator's seat -----------------------------------------------------------------------------------------

def _seat(project: Project) -> str | None:
    """What to say of the seat: whether the pre-push fence, which lives in Sinter's hook alone, will ask a code of its
    own. Refused where a chat that can push holds it, or where the fence would refuse everyone (a store newer than this
    code, or unreadable). Read-only. git is asked with the project's environment, so not by role_identity.project_db."""
    common = Path(project.need('rev-parse', '--git-common-dir'))
    db = (common if common.is_absolute() else project.root / common).resolve().parent / identity.PROJECT_DB
    if not db.is_file():
        return None
    role = role_fence.role_of(role_fence.PUSH)

    def read(conn: sqlite3.Connection) -> tuple[str | None, bool, str | None]:
        newer = role_fence.store_newer(conn)
        if newer is not None or not role_fence._bound(conn, role):
            return newer, False, None
        return None, True, _pushing_chat(conn, role, project.env)
    try:
        newer, bound, holder = role_fence._read(db, read)
    except sqlite3.Error as error:
        raise Refused(role_fence.HOT_JOURNAL_LINE if role_fence._hot_journal(error, db)
                      else role_fence.unreadable(error)) from None
    if newer is not None:
        raise Refused(newer)
    if holder is not None:
        raise Refused(SEAT_HELD.format(name=holder))
    if not bound:
        return None
    try:
        return SEAT_CODE if hook_state(project.root, 'pre-push') == 'ours' else SEAT_UNCHECKED
    except HooksRefused:
        return SEAT_UNCHECKED


def _pushing_chat(conn: sqlite3.Connection, role: str, env: Mapping[str, str]) -> str | None:
    """The seat's holder when it can push itself: a Claude Code chat whose process runs. Any other holder cannot, and
    a refusal for it would send the user to an untested `git push`."""
    held = conn.execute('SELECT holder FROM role_bindings WHERE role = ?', (role,)).fetchone()
    row = held and conn.execute(f'SELECT {roles._member_read(conn)} FROM role_members WHERE role = ? AND member_id = ?',
                                (role, held[0])).fetchone()
    found = roles.Member(*row) if row else None
    if found is None or found.session_row is None:
        return None
    # Only Claude Code writes the records read here: one that runs as the holder is a Claude Code chat.
    from sessions_role_seat import live_record
    root = config_root(env)
    try:
        records = load_records(root, this_machine_stamp(root, env)[0])[0]
    except RecordsUnavailable:
        return None
    record = live_record(cast(Connection, conn), found, records, process_state)
    running = record is not None and record_state(record, process_state) is State.RUNNING
    return found.label or 'a Claude Code chat' if running else None


# -- 3: what goes where ------------------------------------------------------------------------------------------------

def _target(project: Project) -> Target:
    """The branch's own name on one server, and what that server holds now. Never the upstream's name: a branch made
    from origin/main tracks `main`."""
    ref, branch = HEADS + project.branch, project.branch
    remote = _remote(project)
    addresses = project.need('remote', 'get-url', '--push', '--all', remote).splitlines()
    if len(addresses) != 1:
        raise Refused(f'{remote} has {len(addresses)} push addresses: this command sends to one server only.')
    fetched = project.need('remote', 'get-url', remote).splitlines()
    source = remote if fetched == addresses else addresses[0]  # another push address: ask the server that is pushed to
    if source != remote and project.need('ls-remote', '--get-url', '--', source) != source:  # rewritten once more
        raise Refused(ANOTHER_SERVER)
    answer = project.ran('ls-remote', '--symref', '--', source, 'HEAD', f'{HEADS}*', f'{TAGS}*', console=True)
    if answer.returncode != 0:
        raise Refused(f'{remote} did not answer: git\'s words are above.')
    rows = [line.partition('\t')[::2] for line in answer.stdout.decode('utf-8', 'replace').splitlines()]
    server = next((sha for sha, name in rows if name == ref and not sha.startswith('ref:')), None)
    default = next((sha.removeprefix('ref:').strip() for sha, name in rows if name == 'HEAD' and sha.startswith('ref:')), '')
    default_sha = next((sha for sha, name in rows if name == 'HEAD' and not sha.startswith('ref:')), None)
    held = tuple(dict.fromkeys(sha for sha, name in rows if name.startswith((HEADS, TAGS)) and not sha.startswith('ref:')))
    wanted = ref if server else default if default.startswith(HEADS) else ''
    if wanted:
        into = f'+{wanted}:refs/remotes/{remote}/{wanted.removeprefix(HEADS)}' if source == remote else wanted
        # Before the code: a hook in a tracked folder (`core.hooksPath`) must not run yet
        if project.ran('-c', f'core.hooksPath={os.devnull}', 'fetch', '-q', '--no-tags', '--no-recurse-submodules',
                       '--', source, into, console=True).returncode != 0:
            raise Refused(f'Reading {remote} failed: git\'s words are above.')
    note, base = '', server
    if server:
        within = project.ran('merge-base', '--is-ancestor', server, project.sha).returncode
        if within == 1:
            ahead = int(project.need('rev-list', '--count', f'{project.sha}..{server}'))
            try:  # git's own merge replaces an ignored file without a word
                nothing_in_the_way(project.root, _merged_tree(project, server), 'This pull')
            except LandError as error:
                raise Refused(f'The server has {_plural(ahead, "commit")} you do not have.\n{error}') from None
            # The address itself may hold a password: the line lets git name it.
            named = shlex.quote(remote) if source == remote else f'"$(git remote get-url --push {shlex.quote(remote)})"'
            raise Refused(AHEAD.format(commits=_plural(ahead, 'commit'), source=named, branch=shlex.quote(branch)))
        if within != 0:
            raise Refused(f'{remote} changed while it was read. Run this again.')
    else:
        base = project.ask('merge-base', project.sha, default_sha) or None if default_sha else None
        again = (source == remote and project.ask('config', '--get', f'branch.{branch}.merge') == ref
                 and project.ask('config', '--get', f'branch.{branch}.remote') == remote)
        note = ' (makes the branch again)' if again else ' (new branch)'
    if server == project.sha:
        raise Refused(f'Nothing to push: {remote}/{branch} is at {project.sha[:SHORT]} already.{_uncommitted(project)}',
                      code=0, ends=False)
    return Target(remote, addresses[0], server, base, note, held, _lacking(project, project.sha, held))


def _merged_tree(project: Project, server: str) -> str:
    """The tree a merge of `server` would leave, each merge driver of the config replaced by one that fails: which files
    it holds stays the same. The server's own tree for a driver `-c` cannot name and for git before 2.38: it may name a
    file this branch deleted."""
    named = project.ran('config', '--name-only', '-z', '--get-regexp', r'^merge\..*\.driver$')
    keys = [key for key in named.stdout.decode('utf-8', 'surrogateescape').split('\0') if key]
    if named.returncode not in (0, 1) or any('=' in key for key in keys):  # 1: none
        return server
    off = [word for key in keys for word in ('-c', f'{key}=false')]
    merged = project.ran('-c', 'merge.renormalize=false', *off, 'merge-tree', '--write-tree', '--no-messages', 'HEAD', server)
    told = merged.stdout.decode('utf-8', 'replace').split() if merged.returncode in (0, 1) else []  # 1: with conflicts
    return told[0] if told else server


def _lacking(project: Project, sha: str, held: Sequence[str]) -> tuple[str, ...]:
    try:
        return tuple(commits_lacking(project.root, sha, held))
    except RangeUnknown as error:
        raise Refused(f'Cannot tell which commits the server lacks: {error}') from None


def _uncommitted(project: Project) -> str:
    status = project.ran('--no-optional-locks', 'status', '--porcelain', '-z', '--untracked-files=all', '--no-renames')
    names = [entry[3:] for entry in status.stdout.decode('utf-8', 'replace').split('\0') if entry]
    are = 'is' if len(names) == 1 else 'are'
    return f' {_plural(len(names), "file")} {are} not committed ({_names(names)}).' if names else ''


def _remote(project: Project) -> str:
    remotes = (project.ask('remote') or '').splitlines()
    for key in (f'branch.{project.branch}.pushRemote', 'remote.pushDefault', f'branch.{project.branch}.remote'):
        if (chosen := project.ask('config', '--get', key)) and chosen != '.':  # `.`: it follows a branch here
            if chosen in remotes:
                return chosen
            raise Refused(f'git is set to push to {chosen}, which is no remote here. Choose one: '
                          'git config remote.pushDefault <remote>')
    if len(remotes) == 1:
        return remotes[0]
    raise Refused(f'This project has several remotes ({", ".join(remotes)}). Choose one: '
                  'git config remote.pushDefault <remote>' if remotes else
                  'This project has no server to push to. Add one: git remote add origin <address>')


def _settings(project: Project) -> str:
    """git's whole configuration as one hash: the tests may change an address, the hooks folder or the ssh command. Less
    the notes VS Code keeps under a branch: it writes them whenever it likes."""
    ran = project.ran('config', '--list', '-z')
    if ran.returncode != 0:
        raise Refused('git cannot read its settings here.')
    kept = [entry for entry in ran.stdout.split(b'\0')
            if not re.fullmatch(rb'branch\..+\.vscode-[^.]+', entry.partition(b'\n')[0])]
    return hashlib.sha256(b'\0'.join(kept)).hexdigest()


def shown_address(address: str) -> str:
    """Host and path: no user, no password or token, nothing after the path."""
    scheme = re.match(r'[a-z][a-z0-9+.-]*://', address, re.IGNORECASE)
    if scheme:
        return re.split(r'[?#]', address[scheme.end():].rsplit('@', 1)[-1])[0].removesuffix('.git')
    host = re.match(r'(?:[^/\\]*@)?([^/\\:@]{2,}):(.*)', address)  # two characters: C:/x is a folder
    return f'{host.group(1)}/{host.group(2)}'.removesuffix('.git') if host else address


# -- 4: has it all passed ----------------------------------------------------------------------------------------------

def _runner(project: Project) -> Path:
    if project.runner is None:
        raise Refused(f'testing.py not found: tried {", ".join(map(str, runner_candidates(project.env)))}.')
    return project.runner


def _runner_env(project: Project) -> dict[str, str]:
    return {**project.env, **AS_SENT, 'SINTER_JOB': 'none',  # not a job's one run
            'SINTER_TEST_HARD_CALL_LIMIT': '0'}  # no tool call to outlive: it may wait for its turn


def _proof(project: Project, base: str | None, started: datetime | None = None, plan: bool = False,
           ) -> Mapping[str, Any]:
    """plan: runs none of the project's commands, for what is asked before the code."""
    since = ['--plan'] if plan else ['--started', started.strftime('%Y-%m-%dT%H:%M:%SZ')] if started else []
    try:
        ran = subprocess.run([sys.executable, str(_runner(project)), 'proof', base or '-', project.sha, '--json', *since],
                             cwd=project.root, env=_runner_env(project), stdin=subprocess.DEVNULL, capture_output=True,
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
        found = json.loads(ran.stdout)
    except (OSError, ValueError) as error:
        raise Refused(f'testing.py gave no answer ({type(error).__name__}): install Sinter again.') from None
    if not isinstance(found, dict) or found.get('sha') != project.sha or ran.returncode not in (0, 1, 2):
        raise Refused('testing.py gave no answer for this commit: install Sinter again.')
    if ran.returncode == 2 and not found.get('cannot_tell'):
        raise Refused('testing.py cannot tell whether this commit passed.')
    return found


def _may_test(proof: Mapping[str, Any]) -> None:
    if proof['cannot_tell']:
        raise Refused(f'Cannot tell what to test: {proof["cannot_tell"].rstrip(".")}.')
    if names := proof['uncommitted_read']:
        raise Refused(NOT_COMMITTED.format(names=_names(names)))
    for unit in proof['selected']:
        if unit['state'] == 'cannot_start':
            tool = unit['why'].removeprefix('program not found: ').split(' not found')[0]
            raise Refused(f'{tool} is missing here: target {unit["name"]} cannot start ({unit["why"]}).')


def _still_to_run(plan: Plan) -> bool:
    """Asked again after the code, now with the project's own commands."""
    proof = _proof(plan.project, plan.target.base)
    _may_test(proof)
    return any(unit['state'] == 'to_run' for unit in proof['selected'])


# -- 5: secrets --------------------------------------------------------------------------------------------------------

def _scanned(project: Project, target: Target) -> None:
    """The project's own pre-push scan of exactly the commits the server lacks, whether or not its hook is installed;
    its findings go to stderr as the hook prints them."""
    code = _scan(project, target, HEADS + project.branch, project.sha, target.held)
    if code == 0:
        return
    if code != 1:
        raise Refused('The check for secrets could not run.')
    found: dict[str, set[str]] = {}  # a commit with a finding, and what it brings beside its first parent
    for commit in reversed(target.commits):
        parent = project.ask('rev-parse', '--verify', '-q', f'{commit}^1')
        held = (parent,) if parent else ()
        with contextlib.redirect_stderr(io.StringIO()):
            if _scan(project, target, 'HEAD', commit, held) == 1:
                found[commit] = {*_lacking(project, commit, held)} - {commit}
    named = [commit[:SHORT] for commit, brought in found.items() if not brought & found.keys()]
    raise Refused(SECRET.format(commits=_names(named)) if named else 'Ask a chat to give this branch another name.')


def _scan(project: Project, target: Target, ref: str, sha: str, held: Sequence[str]) -> int:
    return prepush_scan.scan_only(project.root, target.remote, target.address, [f'{ref} {sha} {ref} {"0" * len(sha)}'],
                                  held=held)


# -- 6, 7: shown, then the code ----------------------------------------------------------------------------------------

def _names(names: Sequence[str]) -> str:
    more = len(names) - SHOWN_NAMES
    return ', '.join(names[:SHOWN_NAMES]) + (f' and {more} more' if more > 0 else '')


def _plan_lines(plan: Plan) -> Iterable[str]:
    project, target, proof = plan.project, plan.target, plan.proof
    yield (f'Push {project.branch} to {target.remote}/{project.branch}{target.note} ({shown_address(target.address)}): '
           + _plural(len(target.commits), 'commit') + (f', server is at {target.server[:12]}.' if target.server else '.'))
    if shown := target.commits[:SHOWN_COMMITS]:
        log = project.need('log', '-z', '--no-show-signature', '--no-walk=unsorted', '--format=%h %s', *shown)
        yield from (f'  {line}' for line in log.split('\0') if line)
    else:
        yield '  The server has all of this already, under another name.'
    if (more := len(target.commits) - SHOWN_COMMITS) > 0:
        yield f'  and {more} more'
    if proof['no_map']:
        had = target.base and project.ask('ls-tree', '--name-only', target.base, '--', TEST_MAP)  # a partial clone has it
        yield TESTS_REMOVED if had else NO_TESTS
    else:
        yield _tests_line(plan)
        if changed := proof['how_tests_run_changed']:
            yield (f'How tests run changed in this batch: {_names(changed)}'
                   + (' (so every target runs)' if proof['every_target'] else ''))
        elif proof['every_target']:
            yield f'Every target is asked for: {proof["every_target"]}.'
        if waiting := proof['waiting']:
            yield 'Not tested here, waits for the full run: ' + _names(
                [f'{each["name"]} ({_names(each["paths"])})' for each in waiting])
        if proof['uncovered']:
            yield f'No test reads: {_names(proof["uncovered"])}'
    if loose := proof['uncommitted_other']:
        yield f'Not in this push: {_plural(len(loose), "file")} not committed ({_names(loose)})'
    if plan.to_run:
        yield OWN_RIGHTS
        if shown_address(target.address) != target.address:  # a server, not a folder
            yield KEY_AGAIN
    if plan.seat:
        yield plan.seat
    if plan.to_run:
        yield 'Nothing is pushed if a test fails.'


def _tests_line(plan: Plan) -> str:
    units, left = plan.proof['selected'], plan.to_run
    if not left:
        return 'Tests: nothing to run: ' + (
            'every commit had a passed job run.' if plan.proof['by'] == 'jobs' else
            f'{_plural(len(units), "target")} passed on this content already.' if units else
            'what changed waits for the full run.' if plan.proof['waiting'] else
            'no test reads what changed.')
    known = [unit['expected_seconds'] for unit in left if unit['expected_seconds'] is not None]
    least = len(known) < len(left) or any(unit['name'] == 'full' for unit in left)
    unread = any(unit['id_unread'] for unit in left)  # may have passed: told only after the code
    lasts = ('how long is not known yet' if not known or least and unread else
             f'{"up to about" if unread else "at least" if least else "about"} {max(1, round(sum(known) / 60))} min')
    rest = '; the rest passed on this content already' if len(left) < len(units) else ''
    return f'Tests: {"at most " if unread else ""}{len(left)} of {_plural(len(units), "target")} to run, {lasts}{rest}.'


class _Heard:
    """The console, and whether its last answer never came: late is asked once more, wrong is not."""

    def __init__(self, console: identity.Console) -> None:
        self.console, self.late = console, False

    def ask(self, prompt: str, seconds: int) -> str | None:
        answer = self.console.ask(prompt, seconds)
        self.late = answer is None
        return answer


def _code_typed(env: Mapping[str, str], walk: Walk, console: identity.Console | None, action: str) -> None:
    heard = _Heard(cast(identity.Console, console))
    for _ in range(2):
        if identity.owner_at_console(env, walk, heard, action):
            return
        if not heard.late:
            raise Refused('That was not the code.')
        _say('No code came in time.')
    raise Refused('Run this again when you are here to type it.')


# -- 8: the tests ------------------------------------------------------------------------------------------------------

def _tests_ran(plan: Plan) -> None:
    """The run, on the user's screen; returns when `proof` is to decide, raises when the run itself said no."""
    project = plan.project
    picked = ['--full'] if plan.proof['every_target'] else ['--since', str(plan.target.base)]
    code, said = _watched([sys.executable, str(_runner(project)), 'run', *picked, '--queue'], project)
    if code in (0, 2):
        return
    logs = [f'Log: {found[4]}' for found in said if found[4]]
    if code == 1:
        failed = [found[2] for found in said if found[1] == 'FAIL']
        if any(name.startswith(FIRST_LOOK) for name in failed):
            raise Refused(FAILED_EARLY)
        targets = f' (target{"" if len(failed) == 1 else "s"} {_names(failed)})' if failed else ''
        raise Refused('\n'.join([FAILED.format(sha=project.sha[:SHORT], targets=targets), *logs, TELL]), ends=False)
    if code == PAUSED:
        why = next((found[6] for found in reversed(said) if found[5]), '')
        others = re.search('another test run|already running', why)
        raise Refused(('Another test run is going' if others else f'The machine is full ({why})')
                      + '. Run this again later.')
    missing = [f'{found[2]}: {found[3]}' for found in said if found[1] == 'CANNOT RUN']
    raise Refused(f'A tool is missing here ({_names(missing)}).' if missing else f'The test run ended with exit {code}.')


def _watched(command: Sequence[str], project: Project) -> tuple[int, list[re.Match[str]]]:
    """(exit, the runner's lines MARKS knows). Its output passes through as it comes. The same process group, so Ctrl+C
    reaches the runner, which ends its tests itself; read in a thread, since a blocked read hides Ctrl+C on Windows."""
    said: list[re.Match[str]] = []
    code_page = locale.getpreferredencoding(False)  # what the runner writes to a pipe
    child = subprocess.Popen(command, cwd=project.root, env=_runner_env(project), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def passed_on() -> None:
        for raw in cast(io.BufferedReader, child.stdout):
            line = raw.decode(code_page, 'replace')
            sys.stdout.write(line)
            sys.stdout.flush()
            if (found := MARKS.fullmatch(line.rstrip())) is not None:
                said.append(found)
    reader = threading.Thread(target=passed_on, daemon=True)
    reader.start()
    try:
        while child.poll() is None:
            time.sleep(0.1)
    except BaseException:
        with contextlib.suppress(subprocess.TimeoutExpired, KeyboardInterrupt):
            child.wait(END_SECONDS)
        raise
    reader.join(END_SECONDS)
    return child.returncode, said


# -- 9, 10: once more, then the push -----------------------------------------------------------------------------------

def _still_proven(plan: Plan, started: datetime | None) -> None:
    """All that can have changed since the plan, `proof` last: the push follows at once."""
    project = plan.project
    _seat(project)
    why, more = None, ''
    if project.ask('symbolic-ref', '-q', 'HEAD') != plan.ref or project.ask('rev-parse', 'HEAD') != project.sha:
        why = 'another commit or branch was checked out meanwhile'
    elif _settings(project) != plan.settings:
        why = "git's settings changed meanwhile"
    else:
        proof = _proof(project, plan.target.base, started)
        left = [unit for unit in proof['selected'] if unit['state'] not in ('passed', 'skipped')]
        if proof['cannot_tell']:
            why = proof['cannot_tell'].rstrip('.')
        elif names := proof['uncommitted_read']:  # none at the plan: written since
            tracked = {*(project.ask('ls-files', '-z') or '').split('\0')}
            if started and (made := [name for name in names if name not in tracked]):
                raise Refused(TESTS_WROTE.format(names=_names(made)))
            why = f'files changed meanwhile ({_names(names)})'
            more = '\n' + TESTS_CHANGED if started else ''
        elif left:
            why = _names([f'{unit["name"]}: {unit["why"] or "no pass on this content"}' for unit in left])
        elif skipped := [unit['name'] for unit in proof['selected'] if unit['state'] == 'skipped']:
            _say(f'All tests skipped, so nothing said about: {_names(skipped)}')
    if why is not None:
        raise Refused(NOT_PROVEN.format(why=why) + more)


def _sent(plan: Plan) -> None:
    """Exactly the proven commit onto exactly the commit seen on the server (the lease): nothing is overwritten."""
    project, target = plan.project, plan.target
    try:
        code = project.ran('push', '--no-follow-tags', '--recurse-submodules=check',
                           f'--force-with-lease={plan.ref}:{target.server or ""}', '--', target.remote,
                           f'{project.sha}:{plan.ref}', console=True).returncode
    except KeyboardInterrupt:
        code = STOPPED
    if code != 0:  # a server may have taken it all the same: NOTHING would be a guess
        raise Refused(NOT_FINISHED, code=STOPPED if code == STOPPED else 1, ends=False)
    _say(f'Pushed {project.sha[:SHORT]} to {target.remote}/{project.branch}.')
    if target.server is None:
        project.ask('config', f'branch.{project.branch}.remote', target.remote)
        project.ask('config', f'branch.{project.branch}.merge', plan.ref)

"""`sinter.py update`: the plan for bringing this git clone of Sinter to origin's line, also after origin's history
was replaced. Reads, and fetches only into the private namespace INCOMING: never moves a branch or refs/remotes/*.
Steps numbered as in the update spec (step 1 record, 2 guards, 3 seen set, 4 fetch, 5 target, 6 class, 7 own
commits, 8 ignored files)."""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from sinterlib import config, git_start, join_lines, main_tool, plan, process, proven
from sinterlib.own_command import sinter_command

INCOMING = 'refs/sinter/update/incoming'
INCOMING_MAIN, INCOMING_GOOD = f'{INCOMING}/main', f'{INCOMING}/good'
BRANCHES = ('main', 'good')
SETTINGS = r'^(remote\.origin\.fetch|branch\.(main|good)\.remote)$'  # keys classify reads
READ_TIMEOUT = 10.0
MOVE_TIMEOUT = 600.0  # a move (switch, merge, branch, remote, update-ref) is never killed: past this, reported
STILL_RUNNING = 'git is still running (pid {pid}); wait for it, then run git status'
# A fetch here starts no gc, no maintenance and no hook: the daily check fetches with nobody asking.
FETCH_CONFIG = ('-c', 'gc.auto=0', '-c', 'maintenance.auto=false', *process.GIT_OFF)
NEWEST = 10  # incoming subjects listed
SHOWN = 5  # own subjects or ignored files named in a refusal
BACKUP_PREFIX = 'sinter-before-update-'
HASH = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?')
# Local reflog subjects whose new value is a commit origin held: a clone, a fast-forward pull from origin. A merge or
# rebase pull names a local commit holding the person's own work, a pull from another remote that remote's work: never
# counted. A missed one refuses, never drops work.
CLONE_SUBJECT = 'clone: '
PULL_FAST_FORWARD = re.compile(r'pull\b(?P<words>[^:]*): fast[- ]forward', re.IGNORECASE)
MID_WAY = (('MERGE_HEAD', 'a merge', 'git merge --abort'), ('rebase-merge', 'a rebase', 'git rebase --abort'),
           ('rebase-apply', 'a rebase', 'git rebase --abort'),
           ('CHERRY_PICK_HEAD', 'a cherry-pick', 'git cherry-pick --abort'),
           ('REVERT_HEAD', 'a revert', 'git revert --abort'))

NOTHING = ' Nothing changed.'
NOT_CLONE = 'Refused: {folder} is not a git clone of Sinter with a commit; update it the way you got it.'
NOT_INSTALLED = f'Refused: {main_tool.NOWHERE}'
OTHER_CLONE = ('Refused: Sinter{tool} here was installed from {recorded}, not this folder: update that one, or '
               'install from this one first.')
UP_TO_DATE = 'Sinter is up to date ({short}).'
AHEAD = 'This clone is ahead of the proven line; nothing to update.'
INSTALL_FAILED = 'Sinter for {name} did not end cleanly; its lines above say why. Run it again: {command}'
PI_WAITS = ("Pi install not updated: Claude Code's install did not finish, and Pi's session extension runs its "
            f"sessions.py. Once it is settled: {sinter_command('install --harness pi --apply')}")
PI_OTHER_CLONE = 'Pi install not updated: its record names another Sinter folder, {recorded}.'
PI_UNREADABLE = 'Pi install not updated: {problem}'
PI_ALONE = ("Pi install not updated: it runs from Sinter's install for Claude Code, which is not here any more. "
            f"Take it out: {sinter_command('uninstall --harness pi')}")
DIVERGED = 'Refused: this clone has {count} commit(s) of its own not on origin: {subjects}. Nothing changed.'
OWN_ON_BRANCH = ('Refused: branch {branch} has {count} commit(s) of its own not on origin: {subjects}. Keep them on a '
                 'branch of their own: git branch my-work {branch}; then point {branch} at origin: git branch -f '
                 '{branch} {target} (git reset --hard {target} when it is checked out); then run this again.' + NOTHING)
THEN = 'Then: sinter.py install --apply'
ROLLBACK = '(it backs up what it replaces; sinter.py rollback --apply undoes it). After it: reload VS Code windows.'
KEEPS = '(it backs up what it replaces).'
CODEX_AFTER = 'After it, start a new Codex chat: open ones hold the old text.'
RUN = 'Run: python sinter.py update --apply'
CURRENT_INSTALL = 'Nothing to move; --apply would only install again:'
CURRENT_TIDY = 'Nothing to move; --apply finishes what an earlier update left, then installs again:'
LIVE_GOOD = "origin's good, the line proven on the canary machine"
NO_GOOD = 'origin has no good branch'
OLD_GOOD = "origin's good is left from an older history"
SPARSE = 'Refused: update does not handle sparse checkouts; update it with git pull.' + NOTHING
IGNORED_SLOW = ('Refused: git did not finish listing the ignored files here within {seconds} s; a very large ignored '
                'folder slows it: move it out of this clone, then run this again.' + NOTHING)


@dataclass
class Situation:
    clone: Path
    branch: str  # '' when HEAD is detached
    head: str
    target_branch: str  # 'main' | 'good'
    target: str
    target_reason: str
    kind: str  # 'current' | 'forward' | 'replaced' | 'ahead' | 'diverged'
    incoming: list[str] = field(default_factory=list)  # newest NEWEST subjects the target brings
    incoming_count: int | None = 0  # None for replaced: a new history has no count
    own: dict[str, list[str]] = field(default_factory=dict)  # branch ('HEAD' detached) -> own subjects; none: left out
    ignored_hits: list[str] = field(default_factory=list)
    single_branch: bool = False  # no fetch refspec for main
    fetches_good: bool = False  # a fetch refspec for good
    good_live: bool = False
    local_good: bool = False  # refs/heads/good exists
    origin_good: bool = False  # refs/remotes/origin/good exists
    upstream_due: bool = False  # current on the target branch, whose upstream is not origin's branch of that name

    @property
    def old_good_due(self) -> bool:
        """A local good while origin's good is not live, HEAD elsewhere: apply removes it."""
        return not self.good_live and self.local_good and self.branch != 'good'


def git(clone: Path, *args: str, env, kind: str = 'read', stdin_text: str | None = None) -> process.Ran | None:
    """One git call in `clone`, bounded by kind: 'read' 10 s; 'list' (a walk of the whole tree) the fetch timeout;
    'fetch' (fetch, ls-remote) the fetch timeout, no prompt of any kind (fetch_env); a fetch writes no FETCH_HEAD,
    starts no gc; 'move' see _move. None when git is missing or ran past its time."""
    base = ['git', '-C', str(clone)]
    if kind == 'read':
        if args[0] == 'ls-tree':  # a clone without trees fetches the target's here; a question through run_git never does
            return process.run_bounded([*base, *args], timeout=READ_TIMEOUT, env=env)
        return process.run_git(clone, *args, timeout=READ_TIMEOUT, env=env, stdin_text=stdin_text)
    if kind == 'list':
        return process.run_bounded([*base, *process.GIT_OFF, *args], timeout=join_lines.FETCH_TIMEOUT,
                                   env={**env, **git_start.QUIET})
    if kind == 'move':
        return _move([*base, *args], env)
    if kind != 'fetch':
        raise ValueError(f'git kind {kind!r}')
    verb, *rest = args
    command = [*base, *FETCH_CONFIG, verb, '--no-write-fetch-head', *rest] if verb == 'fetch' else [*base, *args]
    return process.run_bounded(command, timeout=join_lines.FETCH_TIMEOUT, env=fetch_env(env))


def fetch_env(env) -> dict:
    """No sign-in prompt, no dialog: git skips every askpass program when GIT_ASKPASS is set and empty (it checks
    askpass before GIT_TERMINAL_PROMPT); ssh gets no askpass and, unless the person set their own ssh command, batch
    mode (a passphrase key not in an agent fails at once instead of waiting out the fetch timeout)."""
    return {**env, **process.NO_PROMPT_ENV, 'GIT_ASKPASS': '', 'SSH_ASKPASS': '',
            'GIT_SSH_COMMAND': env.get('GIT_SSH_COMMAND') or 'ssh -o BatchMode=yes'}


def _move(command: list[str], env) -> process.Ran | None:
    """A git step that changes branches or the tree. Killing it mid-checkout would leave a half-written tree, so past
    MOVE_TIMEOUT it is left running: STILL_RUNNING goes to stderr and None comes back. Git missing -> a failed Ran."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=dict(env),
                                    creationflags=process.NO_WINDOW)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            return process.Ran(1, '', f'git could not start: {error}')
        try:
            code = proc.wait(timeout=MOVE_TIMEOUT)
        except subprocess.TimeoutExpired:
            print(STILL_RUNNING.format(pid=proc.pid), file=sys.stderr)
            return None
        out.seek(0)
        err.seek(0)
        return process.Ran(code, out.read().decode('utf-8', 'replace'), err.read().decode('utf-8', 'replace'))


def output(clone: Path, env, *args: str) -> str | None:
    """git's output when it exits 0, else None."""
    ran = git(clone, *args, env=env)
    return ran.out if ran is not None and ran.code == 0 else None


def answer(clone: Path, env, *args: str, none: tuple[int, ...] = (), after: str = NOTHING,
           stdin_text: str | None = None) -> str | None:
    """git's output; None only when it exits with a code in `none`, its word for "no such thing". Any other end is no
    answer: refused, never taken for "not there". `after`: what the refusal says has changed so far."""
    ran = git(clone, *args, env=env, stdin_text=stdin_text)
    if ran is not None and ran.code == 0:
        return ran.out
    if ran is not None and ran.code in none:
        return None
    raise config.Refusal(f'Refused: git {args[0]} gave no answer here: {first_line(ran)}. Run this again.' + after)


def first_line(ran: process.Ran | None) -> str:
    if ran is None:
        return 'git did not finish in time'
    lines = [line.strip() for line in (ran.err + '\n' + ran.out).splitlines() if line.strip()]
    return lines[0] if lines else f'git exit {ran.code}'


def commit_at(clone: Path, env, ref: str, after: str = NOTHING) -> str | None:
    found = answer(clone, env, 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}', none=(1,), after=after)
    return (found or '').strip() or None


def _commits_at(clone: Path, env, *refs: str) -> dict[str, str | None]:
    """commit_at of each, in one question."""
    asked = answer(clone, env, 'cat-file', '--batch-check', stdin_text=''.join(f'{ref}^{{commit}}\n' for ref in refs))
    rows = [row.split() for row in asked.splitlines()]
    if len(rows) != len(refs):
        raise config.Refusal(f'Refused: git named {len(rows)} of {len(refs)} commits asked for.' + NOTHING)
    return {ref: row[0] if row[1:2] == ['commit'] else None for ref, row in zip(refs, rows)}


def _settings(clone: Path, env, pattern: str) -> dict[str, list[str]]:
    """Every value of each key `pattern` finds, in git's order: the last one is what git takes. A value may hold a line
    break, never a NUL."""
    found: dict[str, list[str]] = {}
    for row in filter(None, (answer(clone, env, 'config', '--get-regexp', '-z', pattern, none=(1,)) or '').split('\0')):
        key, _, value = row.partition('\n')
        found.setdefault(key, []).append(value)
    return found


def _same_path(one, other) -> bool:
    return os.path.normcase(str(Path(one).resolve())) == os.path.normcase(str(Path(other).resolve()))


def harnesses(clone: Path, env, record_loader=plan.load_record) -> list[str]:
    """Step 1: every tool Sinter is installed for here, the main tool first, but Codex after Claude Code: beside it,
    Codex runs the scripts Claude Code's install brings. None -> NOT_INSTALLED; Claude Code's in an account folder
    nothing names, or a record naming another folder -> refused, naming it."""
    account = main_tool.account_folder(env)
    if account is not None:
        raise config.Refusal(f'Refused: {main_tool.set_folder_line(account)}')
    names = []
    for harness in main_tool.recorded(env):
        record = record_loader(config.harness_dirs(env, harness)[1])
        if not record.sinter:
            if harness == config.CLAUDE:
                raise config.Refusal(NOT_INSTALLED)
            continue
        if not _same_path(record.sinter, clone):
            tool = '' if harness == config.CLAUDE else f' for {main_tool.NAMES[harness]}'
            raise config.Refusal(OTHER_CLONE.format(tool=tool, recorded=record.sinter))
        names.append(harness)
    if not names:
        raise config.Refusal(NOT_INSTALLED)
    main = main_tool.bare(env)
    if main == config.CODEX and config.CLAUDE in names:
        main = config.CLAUDE
    return sorted(names, key=lambda name: name != main)


def _pi_record(clone: Path, env, record_loader) -> tuple[bool, str | None]:
    """(Pi's record names this clone, the line saying why it is not updated: another clone, unreadable; else None)."""
    try:
        record = record_loader(config.harness_dirs(env, config.PI)[1])
        if not record.sinter:
            return False, None
        if not _same_path(record.sinter, clone):
            return False, PI_OTHER_CLONE.format(recorded=record.sinter)
    except (config.Refusal, AttributeError, TypeError) as problem:  # Pi's file never stops the other tools
        return False, PI_UNREADABLE.format(problem=problem)
    if config.CLAUDE not in main_tool.recorded(env):
        return False, PI_ALONE
    return True, None


def pi_names_clone(clone: Path, env, record_loader=plan.load_record) -> bool:
    """Update installs Pi too, after the other tools: its record names this clone and Claude Code's install is here."""
    return _pi_record(clone, env, record_loader)[0]


def pi_skipped_line(clone: Path, env, record_loader=plan.load_record) -> str | None:
    """A Pi record here that update leaves: the line saying why; else None."""
    return _pi_record(clone, env, record_loader)[1]


def _is_set(clone: Path, env, key: str) -> bool:
    return (answer(clone, env, 'config', '--bool', key, none=(1,)) or '').strip() == 'true'


def _branch(clone: Path, env) -> str:
    """HEAD's branch; '' when detached."""
    found = answer(clone, env, 'symbolic-ref', '-q', 'HEAD', none=(1,))
    return found.strip().removeprefix('refs/heads/') if found else ''


def guards(clone: Path, env) -> str:
    """Step 2: refuses a mid-way merge/rebase/cherry-pick/revert, a detached HEAD, a branch other than main or good,
    changed or untracked files, main or good checked out in another worktree. Returns HEAD's branch."""
    asked = [part for name, _, _ in MID_WAY for part in ('--git-path', name)]
    found = output(clone, env, 'rev-parse', *asked)
    if found is None:
        raise config.Refusal('Refused: git could not read this clone.' + NOTHING)
    for (_, what, undo), path in zip(MID_WAY, found.splitlines()):
        if (clone / path.strip()).exists():  # a linked worktree's path is absolute: it replaces clone
            raise config.Refusal(f'Refused: {what} is under way here: finish it, or undo it with {undo}; then run '
                                 'this again.' + NOTHING)
    branch = _branch(clone, env)
    if not branch:
        raise config.Refusal('Refused: HEAD is detached (no branch checked out): git switch main, then run this '
                             'again.' + NOTHING)
    if branch not in BRANCHES:
        raise config.Refusal(f'Refused: branch {branch} is checked out; update works on main or good: git switch '
                             'main, then run this again.' + NOTHING)
    status = output(clone, env, 'status', '--porcelain', '--untracked-files=normal', '--ignore-submodules=none')
    if status is None:
        raise config.Refusal('Refused: git could not read the state of this clone.' + NOTHING)
    rows = [row for row in status.splitlines() if row.strip()]
    untracked = sum(row.startswith('??') for row in rows)
    if rows:
        raise config.Refusal(f'Refused: this clone has {len(rows) - untracked} changed file(s) and {untracked} '
                             'untracked file(s): commit or move them, then run this again.' + NOTHING)
    if _is_set(clone, env, 'core.sparseCheckout'):
        raise config.Refusal(SPARSE)  # its skip-worktree rows are by design: the hidden-edits advice would not fit
    _refuse_hidden_edits(clone, env)
    _refuse_other_worktree(clone, env)
    return branch


def _refuse_hidden_edits(clone: Path, env) -> None:
    """Files git is told not to check (assume-unchanged: lowercase tag; skip-worktree: S): git status hides edits
    to them, and a move or git switch -f would overwrite those edits."""
    listing = output(clone, env, 'ls-files', '-v', '-z')
    if listing is None:
        raise config.Refusal('Refused: git could not list the files of this clone.' + NOTHING)
    assumed, skipped = [], []
    for row in filter(None, listing.split('\0')):
        tag, _, name = row.partition(' ')
        if tag == 'S' or tag == 's':
            skipped.append(name)
        elif tag.islower():
            assumed.append(name)
    if not (assumed or skipped):
        return
    clear = [f'git update-index --{flag} {" ".join(names[:SHOWN])}' for flag, names
             in (('no-assume-unchanged', assumed), ('no-skip-worktree', skipped)) if names]
    raise config.Refusal(f'Refused: git is told not to check {_named(assumed + skipped)}, so edits to them are hidden '
                         f'and an update could overwrite them. Clear that first: {"; ".join(clear)}; then commit or '
                         'move any edits and run this again.' + NOTHING)


def _refuse_other_worktree(clone: Path, env) -> None:
    listing = answer(clone, env, 'worktree', 'list', '--porcelain')
    for block in listing.replace('\r', '').split('\n\n'):
        fields = dict(line.split(' ', 1) for line in block.splitlines() if ' ' in line)
        path, branch = fields.get('worktree'), fields.get('branch', '').removeprefix('refs/heads/')
        if path and branch in BRANCHES and not _same_path(path, clone):
            raise config.Refusal(f'Refused: branch {branch} is checked out in another worktree: {config.posix(path)}. '
                                 'Switch that worktree to another branch, then run this again.' + NOTHING)


def seen_upstream(clone: Path, env, settings: dict[str, list[str]]) -> list[str]:
    """Step 3, before any fetch: commits origin is known to have held (origin/main, origin/good and their reflogs,
    the incoming refs, local main/good reflog entries taken from origin). Existing commits only."""
    known = (proven.ORIGIN_MAIN, proven.ORIGIN_GOOD, *(f'refs/heads/{branch}' for branch in BRANCHES))
    listed = answer(clone, env, 'for-each-ref', '--format=%(refname) %(objectname)', *known, INCOMING)
    tips = dict(row.split(' ', 1) for row in listed.splitlines())
    found = [tip for ref, tip in tips.items()
             if (ref in known[:2] or ref.startswith(f'{INCOMING}/')) and HASH.fullmatch(tip)]
    for ref, commit, subject in _reflogs(clone, env, [ref for ref in known if ref in tips]):
        remote = settings.get(f'branch.{ref.removeprefix("refs/heads/")}.remote', [''])[-1].strip()
        if HASH.fullmatch(commit) and (not ref.startswith('refs/heads/') or _from_origin(subject, remote)):
            found.append(commit)
    unique = list(dict.fromkeys(found))
    if not unique:
        return []
    rows = answer(clone, env, 'cat-file', '--batch-check', stdin_text='\n'.join(unique) + '\n').splitlines()
    return [row.split()[0] for row in rows if row.split()[1:2] == ['commit']]


def _reflogs(clone: Path, env, refs: list[str]) -> list[tuple[str, str, str]]:
    """(ref, commit, subject) of every reflog entry of `refs`, all of which exist."""
    if not refs:
        return []
    ran = git(clone, 'log', '-g', '--format=%gD%x00%H%x00%gs', *refs, '--', env=env)
    if len(refs) > 1 and (ran is None or ran.code != 0):  # one ref git cannot read ends the answer for all
        return [entry for ref in refs for entry in _reflogs(clone, env, [ref])]
    if ran is None:  # without its entries origin's commits would be listed as the person's
        raise config.Refusal(f'Refused: git log gave no answer here: {first_line(ran)}. Run this again.' + NOTHING)
    rows = [row.split('\0') for row in ran.out.split('\n')]  # what came still names commits
    return [(row[0].rpartition('@{')[0], row[1], row[2]) for row in rows if len(row) == 3]


def _from_origin(subject: str, configured_remote: str) -> bool:
    """A local reflog subject naming a commit taken from origin: a clone, or a fast-forward pull whose remote is
    origin (named, or none named and the branch's remote is origin)."""
    if subject.startswith(CLONE_SUBJECT):
        return True
    pulled = PULL_FAST_FORWARD.match(subject)
    if pulled is None:
        return False
    named = [word for word in pulled.group('words').split() if not word.startswith('-')]
    return (named[0] if named else configured_remote) == 'origin'


def fetch_incoming(clone: Path, env) -> None:
    """Step 4: origin's main (and good, when origin lists it; else the old incoming good goes) into INCOMING only.
    Explicit refspecs and an empty --refmap: the clone's fetch config never matters and origin/* never moves."""
    listed = git(clone, 'ls-remote', '--heads', 'origin', 'good', env=env, kind='fetch')
    if listed is None or listed.code != 0:
        raise _unreachable(listed)
    has_good = any(line.split('\t')[-1].strip() == 'refs/heads/good' for line in listed.out.splitlines())
    specs = [f'+refs/heads/main:{INCOMING_MAIN}'] + ([f'+refs/heads/good:{INCOMING_GOOD}'] if has_good else [])
    fetched = git(clone, 'fetch', '--no-tags', '--refmap=', 'origin', *specs, env=env, kind='fetch')
    if fetched is None or fetched.code != 0:
        raise _unreachable(fetched)
    if not has_good:
        git(clone, 'update-ref', '-d', INCOMING_GOOD, env=env)


def _unreachable(ran) -> config.Refusal:
    return config.Refusal(f'Refused: git could not reach origin: {first_line(ran)}. Run git fetch origin once by '
                          'hand if it needs you to sign in.' + NOTHING)


def _merge_base(clone: Path, env, one: str, other: str) -> str | None:
    """The commit where the lines of two commits part: `one` itself when `other` holds it. None: nothing in common."""
    if one == other:
        return one
    ran = git(clone, 'merge-base', one, other, env=env)
    if ran is None or ran.code not in (0, 1):
        raise config.Refusal(f'Refused: git could not compare the two lines: {first_line(ran)}.' + NOTHING)
    return ran.out.strip() if ran.code == 0 else None


def _own(clone: Path, env, ref: str, target: str, seen: list[str]) -> list[str]:
    """Subjects of commits on `ref` in neither the target nor the seen set (revisions on stdin: no length limit)."""
    revisions = '\n'.join([ref, f'^{target}', *(f'^{commit}' for commit in seen)]) + '\n'
    ran = git(clone, 'log', '--stdin', '--format=%s', env=env, stdin_text=revisions)
    if ran is None or ran.code != 0:
        raise config.Refusal(f'Refused: git could not list the commits of {ref}: {first_line(ran)}.' + NOTHING)
    return ran.out.splitlines()


def _fetches(settings: dict[str, list[str]], branch: str) -> bool:
    """A remote.origin.fetch refspec's source matches refs/heads/<branch>."""
    specs = ' '.join(settings.get('remote.origin.fetch', [])).split()
    sources = [spec.lstrip('+').split(':', 1)[0] for spec in specs]
    return any(fnmatch.fnmatchcase(f'refs/heads/{branch}', source) for source in sources)


def _subjects(clone: Path, env, *revisions: str) -> list[str]:
    told = answer(clone, env, 'log', '--format=%s', *revisions, '--')
    return told.replace('\r', ' ').split('\n')[:-1]  # a \r would print over the start of its own line


def classify(clone: Path, env) -> Situation:
    """Steps 3-8 without refusing what they find: target, class, own commits, ignored files the target tracks."""
    settings = _settings(clone, env, SETTINGS)
    seen = seen_upstream(clone, env, settings)
    fetch_incoming(clone, env)
    others = [f'refs/heads/{name}' for name in BRANCHES]
    at = _commits_at(clone, env, 'HEAD', INCOMING_MAIN, INCOMING_GOOD, *others, proven.ORIGIN_MAIN, proven.ORIGIN_GOOD)
    main_tip, good_tip, head = at[INCOMING_MAIN], at[INCOMING_GOOD], at['HEAD']
    if main_tip is None:
        raise config.Refusal('Refused: origin has no main branch.' + NOTHING)
    good_live = good_tip is not None and _merge_base(clone, env, main_tip, good_tip) is not None
    target_branch, target = ('good', good_tip) if good_live else ('main', main_tip)
    reason = LIVE_GOOD if good_live else OLD_GOOD if good_tip else NO_GOOD
    branch = _branch(clone, env)
    if head is None:
        raise config.Refusal(NOT_CLONE.format(folder=config.posix(clone)))
    situation = Situation(clone, branch, head, target_branch, target, reason, 'current', good_live=good_live,
                          single_branch=not _fetches(settings, 'main'), fetches_good=_fetches(settings, 'good'),
                          local_good=at[proven.GOOD] is not None, origin_good=at[proven.ORIGIN_GOOD] is not None)
    for name, ref in [(branch or 'HEAD', 'HEAD'), *zip(BRANCHES, others)]:
        if at[ref] is None or ref == f'refs/heads/{branch}' or at[ref] == target or at[ref] in seen:
            continue  # what is the target or was origin's holds nothing of its own
        subjects = _own(clone, env, ref, target, seen)
        if subjects:
            situation.own[name] = subjects
    base = _merge_base(clone, env, head, target)
    if head == target:  # same commit: no update, whatever the branch; but good no longer live -> back to main
        situation.kind = 'forward' if branch == 'good' and not good_live else 'current'
        situation.upstream_due = situation.kind == 'current' and branch == target_branch and \
            at[f'refs/remotes/origin/{branch}'] is not None and _upstream_due(clone, env, branch)
    elif base == head:
        situation.kind = 'forward'
    elif base is None:  # no common commit (a shallow cut looks the same: step 7 judges)
        situation.kind, situation.incoming_count = 'replaced', None
        situation.incoming = _subjects(clone, env, f'-n{NEWEST}', target)
    else:
        situation.kind = 'diverged' if (branch or 'HEAD') in situation.own else 'ahead'
    if base is not None and base != target:
        brought = _subjects(clone, env, f'{head}..{target}')
        situation.incoming, situation.incoming_count = brought[:NEWEST], len(brought)
    situation.ignored_hits = _ignored_hits(clone, env, target)
    return situation


def _upstream_due(clone: Path, env, branch: str) -> bool:
    """`branch` does not follow origin/<branch>: apply sets it (a move whose upstream step failed)."""
    found = (output(clone, env, 'rev-parse', '--symbolic-full-name', f'{branch}@{{upstream}}') or '').strip()
    return found != f'refs/remotes/origin/{branch}'


def _ignored(clone: Path, env, *more: str) -> list[str]:
    """`git ls-files -o -i` (a walk of the whole tree: the list timeout); past it, a refusal that says so."""
    ran = git(clone, 'ls-files', '-z', '-o', '-i', '--exclude-standard', *more, env=env, kind='list')
    if ran is None:
        raise config.Refusal(IGNORED_SLOW.format(seconds=int(join_lines.FETCH_TIMEOUT)))
    if ran.code != 0:
        raise config.Refusal('Refused: git could not list the ignored files here.' + NOTHING)
    return [path for path in ran.out.split('\0') if path]


def _ignored_hits(clone: Path, env, target: str) -> list[str]:
    """Step 8: ignored files here whose path the target's paths would take, which git replaces or deletes without a
    word: the same path, a folder of the target where the file is, a file of the target where a folder holding it is;
    compared case-blind when git treats this disk so. Wholly ignored folders come collapsed (`temp/`): only one the
    target touches is listed file by file, so a large ignored folder costs one entry."""
    tracked = output(clone, env, 'ls-tree', '-r', '-z', '--name-only', target)
    if tracked is None:
        raise config.Refusal('Refused: git could not list the files of the target.' + NOTHING)
    blind = _is_set(clone, env, 'core.ignorecase')
    key = str.casefold if blind else str
    files = {key(path) for path in tracked.split('\0') if path}
    folders = {path.rsplit('/', depth)[0] for path in files for depth in range(1, path.count('/') + 1)}

    def clashes(path: str) -> bool:
        folded = key(path.rstrip('/'))
        holders = {folded.rsplit('/', depth)[0] for depth in range(1, folded.count('/') + 1)}
        return folded in files or folded in folders or bool(holders & files)

    hits = []
    for path in _ignored(clone, env, '--directory'):
        if not clashes(path):
            continue
        if path.endswith('/'):  # a collapsed folder the target touches: judge its files one by one
            hits += [inner for inner in _ignored(clone, env, '--', path) if clashes(inner)]
        else:
            hits.append(path)
    return sorted(hits)


def _named(items: list[str]) -> str:
    more = len(items) - SHOWN
    return ', '.join(items[:SHOWN]) + (f' and {more} more' if more > 0 else '')


def survey(clone: Path, env) -> tuple[Situation, list[str]]:
    """Steps 1-8 for plan and apply: refuses what would lose work; 'ahead' and 'current' return normally."""
    names = harnesses(clone, env) + ([config.PI] if pi_names_clone(clone, env) else [])  # Pi last: it needs Claude's
    if proven.own_commits(clone, 'HEAD^{commit}') is None:
        raise config.Refusal(NOT_CLONE.format(folder=config.posix(clone)))
    guards(clone, env)
    situation = classify(clone, env)
    own = dict(situation.own)
    if situation.branch in own:
        subjects = own[situation.branch]
        raise config.Refusal(DIVERGED.format(count=len(subjects), subjects=_named(subjects)))
    for name, subjects in own.items():
        raise config.Refusal(OWN_ON_BRANCH.format(branch=name, count=len(subjects), subjects=_named(subjects),
                                                  target=situation.target[:12]))
    hits = situation.ignored_hits
    if hits:
        it = 'it' if len(hits) == 1 else 'them'
        raise config.Refusal(f'Refused: move or delete {_named(hits)}; the update would overwrite {it}.' + NOTHING)
    return situation, names


def adds_good(situation: Situation) -> bool:
    """Apply's real fetch must learn good: good is live and set-branches main replaced, or never held, its refspec."""
    return situation.good_live and (situation.single_branch or not situation.fetches_good)


def _git_steps(situation: Situation) -> list[str]:
    """What the apply's git part will do, one line each (spec: Move)."""
    branch, target = situation.target_branch, situation.target[:7]
    steps = []
    if situation.single_branch:
        steps.append('let this clone fetch main: git remote set-branches origin main')
    if adds_good(situation):
        steps.append('let this clone fetch good: git remote set-branches --add origin good')
    steps.append("fetch origin's branches: git fetch --prune origin")
    if not situation.good_live and situation.origin_good:
        steps.append("forget origin's old good when the fetch leaves it: git update-ref -d refs/remotes/origin/good")
    if situation.kind == 'replaced':
        steps.append(f'keep your old line: git branch {BACKUP_PREFIX}<date>-<time>')
    if situation.kind == 'forward' and situation.branch == branch:
        steps.append(f'move {branch} forward: git merge --ff-only --no-overwrite-ignore {target}')
    else:
        steps.append(f'put {branch} on the new line: git switch -C {branch} {target}')
    steps.append(f'follow origin: git branch --set-upstream-to=origin/{branch} {branch}')
    if not situation.good_live and situation.local_good:
        steps.append('remove the old good branch: git branch -D good')
    return steps


def current_steps(situation: Situation) -> list[str]:
    """What apply still does when nothing moves: the steps an earlier update left undone."""
    branch = situation.branch
    steps = [f'follow origin: git branch --set-upstream-to=origin/{branch} {branch}'] if situation.upstream_due else []
    return steps + (['remove the old good branch: git branch -D good'] if situation.old_good_due else [])


def plan_lines(situation: Situation, harnesses: list[str], main: str = config.CLAUDE) -> list[str]:
    """The plan people read: folder, branch, target and why, class, incoming, git steps, backup, install lines."""
    if situation.kind == 'current':  # apply still installs (a reinstall from this clone)
        tidy = [f'  {step}' for step in current_steps(situation)]
        return [UP_TO_DATE.format(short=situation.target[:7]), *([CURRENT_TIDY, *tidy] if tidy else [CURRENT_INSTALL]),
                *_then_lines(harnesses, main)]
    if situation.kind == 'ahead':
        return [AHEAD]
    lines = [f'Folder: {config.posix(situation.clone)}', f'Branch: {situation.branch} at {situation.head[:7]}',
             f'Target: {situation.target_branch} at {situation.target[:7]} ({situation.target_reason})']
    if situation.kind == 'replaced':
        lines += ["Update: origin's history was replaced; it has no commit in common with this clone.",
                  'Incoming: a new history, newest first:']
    elif situation.incoming_count:
        lines += [f'Update: {situation.incoming_count} new commit(s), forward from yours; nothing is lost.',
                  'Incoming, newest first:']
    else:
        lines.append(f'Update: switch from {situation.branch} to {situation.target_branch}; same commit, nothing lost.')
    lines += [f'  - {subject}' for subject in situation.incoming]
    if situation.incoming_count and situation.incoming_count > len(situation.incoming):
        lines.append(f'  and {situation.incoming_count - len(situation.incoming)} more')
    lines.append('Git will:')
    lines += [f'  {step}' for step in _git_steps(situation)]
    if situation.kind == 'replaced':
        lines.append(f'Backup: your old line stays as branch {BACKUP_PREFIX}<date>-<time>.')
    return lines + _then_lines(harnesses, main) + [RUN]


def _then_lines(harnesses: list[str], main: str) -> list[str]:
    """Each tool's install, in the order they run, and how to undo them. main: what a bare command means here."""
    then = [THEN if harness == config.CLAUDE == main else f'{THEN} --harness {harness}' for harness in harnesses]
    return [*then, ROLLBACK if config.CLAUDE in harnesses else KEEPS,
            *([CODEX_AFTER] if config.CODEX in harnesses else [])]


def main_plan(clone: Path, env) -> int:
    """`sinter.py update`: the plan, or the refusal (exit 1)."""
    try:
        situation, names = survey(clone, env)
    except config.Refusal as refusal:
        print(refusal)
        return 1
    for line in plan_lines(situation, names, main_tool.bare(env) or config.CLAUDE):
        print(line)
    skipped = pi_skipped_line(clone, env)
    if skipped:
        print(skipped)
    return 0

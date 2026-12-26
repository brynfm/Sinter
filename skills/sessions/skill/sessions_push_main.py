"""`push-main` (j554, design docs/2026-12-15-j554-push-main-design.md): the coordinator pushes the main tree's `main`
to origin: a fast-forward only, exactly the sha checked onto exactly the base checked, protected paths only on its
recorded `push-ok <sha>`. Then the good step (j741 D2, sessions_push_good): origin/good moves to the canary's newest
proof once it soaked proven.SOAK_SECONDS; other machines install origin/good. `--no-good` shares nothing (a version
caught in soak stays local), `--good-only` skips main. Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import json
import os
import posixpath
import re
import subprocess
import sys
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple, TYPE_CHECKING

import git_start
import sessions_land_worktree as worktree
from instruction_files import BOM, only_links, SHADOWING
from push_range import SHALLOW
from sessions_base import config_root, NO_WINDOW, Refusal
from sessions_coordinator_out import others_words, outcome
from sessions_land_state import NL, LandError, _text, main_tree, run_git
from sessions_pi_land import PROTECTED_BRANCH, _folded, protected_paths, SHORT_NAME
from sessions_store import sanitize

if TYPE_CHECKING:
    from sessions_coordinator_gate import CoordinatorCaller

REMOTE = 'origin'
LOCAL_REF = 'refs/heads/main'
REMOTE_REF = 'refs/remotes/origin/main'
SHORT = 12  # a sha shown cut so, as the job facts show it
# The coordinator's list (guard and harness code, machine files, files a harness reads) beyond land --branch's set;
# protected_paths adds any part starting .git, 8.3 alias parts and the test map; a name (no `/`) matches at any depth.
PROTECTED_PUSH = (*PROTECTED_BRANCH, 'mods/guard/', 'mods/coordinator/hooks/', 'harness/', 'machines/', '.mcp.json',
                  'GEMINI.md', 'skills/sessions/skill/pi/sinter-session/')
# The code that enforces the list, the OK and the powers, and the installer: exact paths from the top (ruling d259).
PROTECTED_FILES = tuple(f'skills/sessions/skill/{name}' for name in (
    'sessions_push_main.py', 'instruction_files.py', 'sessions_push_good.py', 'sessions_pi_land.py', 'sessions_land_worktree.py',
    'sessions_digest.py', 'sessions_coordination.py', 'sessions_role.py', 'role_fence.py', 'sessions_push_rights.py',
    'push_range.py', 'sessions_push.py', 'prepush_scan.py', 'privacy_hooks.py', 'role_identity.py',
    'git_start.py', 'sessions_land_state.py',
    # whose hooks and programs git may start at a landing and for a new work tree
    'sessions_land_hooks.py', 'sessions_tree_repo.py',
    # who a Codex chat is, whether it holds the seat, and what it may run
    'sessions_coordinator_gate.py', 'sessions_codex_gate.py', 'sessions_role_codex.py', 'sessions_msg_members.py',
    'sessions_msg_trust.py',
    # who may give a chat a task, whether the user's stop holds it, which chat the seat's is, and which program a seat move
    # or an offer starts
    'sessions_msg_task.py', 'sessions_msg_send.py', 'sessions_msg_unread.py', 'sessions_halt.py', 'sessions_seat.py',
    'sessions_msg_ring.py',
    # what starts a turn in an open Claude chat with nobody at it, and by whose word: who was thrown out is read in the store's
    'sessions_claude_wake.py', 'sessions_msg_store.py',
    # what goes on by the coordinator's plan with nobody at it, and whether the user's park holds a chat
    'sessions_plan_run.py', 'sessions_advance.py', 'sessions_park.py', 'sessions_beat.py', 'sessions_beat_page.py',
    'sessions_beat_notices.py', 'sessions_beat_ring.py', 'sessions_beat_requests.py', 'sessions_beat_reopen.py', 'sessions_toast.py',
    'sessions_usage.py',
    # who may land a protected change, and the user's answer to it
    'sessions_land.py', 'sessions_land_branch.py', 'sessions_land_press.py', 'sessions_relayed.py',
    # who takes the coordinator's seat or joins without a code, and what starts a chat for it
    'sessions_press.py', 'sessions_seat_press.py', 'sessions_seat_silent.py', 'sessions_seat_start.py', 'sessions_seat_move.py',
    'sessions_seat_backup.py', 'sessions_seat_look.py', 'sessions_seat_tool.py', 'sessions_seat_handover.py', 'sessions_role_seat.py',
    'sessions_join_started.py', 'sessions_join_pressed.py', 'sessions_launch.py', 'sessions_offer.py', 'sessions_offer_start.py', 'sessions_offer_outside.py',
    'codex_server.py',
    'codex_server_child.py', 'codex_server_table.py', 'codex_server_store.py', 'outside_hook_high_water.py',
    # what a Pi chat and a Pi run may open, with what guard they start, and what a proposed local model server is started with
    'outside_hook_core.py', 'outside_hook_paths.py', 'outside_hook_privacy.py', 'outside_hook_store.py', 'outside_hook_honour.py',
    'pi/guard_pi.py', 'pi/sinter-guard.ts', 'pi/pi_session_hook.py', 'pi/pi_session_snapshot.py', 'pi/pi_budget_start.py',
    'pi/llama-server-flags.json', 'sessions_pi_runner.py', 'sessions_pi_private_runner.py', 'sessions_pi_private.py',
    'sessions_pi_session_install.py'
)) + ('skills/testing/skill/testing_proof.py', 'sinter.py', 'mods/coordinator/scripts/toast.ps1',
     'skills/sessions/includes.json') + tuple(  # which file is installed as toast.ps1
    f'mods/sinter-extension/{name}.{kind}' for name in (
        'offers', 'seatMove', 'seatPress', 'seatAsk', 'pressAsk', 'openrequests', 'seatBackup',
        'terminalEnv', 'pythonProgram')  # which program a line typed in a terminal, or an open request, really starts
    for kind in ('ts', 'js'))
# Owner-only (decision 2026-12-14): marked in the listing; the coordinator asks the owner before logging its OK.
# Shipped rules/, and a root AGENTS.md no session loads (guide_at): the coordinator approves them.
OWNER_FOLDERS = ('settings',)
OWNER_NAMES = ('claude.md', 'claude.local.md', 'agents.override.md', '.claude')  # .claude: a link in the folder's place
AGENTS, CLAUDE, DOT_CLAUDE = 'AGENTS.md', 'CLAUDE.md', '.claude/CLAUDE.md'
AGENTS_NAME = AGENTS.casefold()
# Sinter's own files so named that instruct no session in its repository: exact paths, in that repository alone.
NOT_GUIDES = ('rules/agents.md', 'rules/on-demand/agents.md', 'skills/new-project/skill/templates/AGENTS.md',
              'chat/skills/new-project/templates/AGENTS.md')
LOCAL_GUIDES = ('claude.md', 'claude.local.md')
WHOLE_PATH = re.compile(r'[~/]|[A-Za-z]:')
LOADED_KEYS = frozenset(('.claude', *(name.casefold() for name in SHADOWING)))
PLAIN_MODES = ('100644', '100755')
LINK_MODE, SUBMODULE_MODE = '120000', '160000'
DEEPEST = 40  # folders below a link: one that leads into itself ends
IMPORT = re.compile(r'(?:^|\s)@((?:\\ |\S)+)')  # AGENTS.md itself, or a file of any name that may import it in turn
IMPORT_END = '.,;:!?)\'"`'  # a sentence's own marks after a name
CODE_SPAN = re.compile(r'(?<![`\\])`[^`\n]+`(?!`)')
# An index line of the guide, `- `<file>`: ...`, judged by its form alone (a commented-out one counts too); a folder or
# a pattern names no file.
AREA_LINE = re.compile(r'^[ \t]*- `(\.claude/rules/areas/[A-Za-z0-9][A-Za-z0-9_-]*\.md)`:', re.M)

NOT_FAST_FORWARD = 'REFUSED: not a fast-forward: origin/main holds commits main lacks. Nothing pushed.'
NEEDS_OK = ('REFUSED: protected paths; the coordinator logs sessions.py decided "{text}" --where <file>, then '
            'push-main --protected-ok d<N>.')
FORM = 'push-main'  # sessions_codex_gate.COORDINATOR_VERBS' key
CLAUDE_ONCE_SEATED = 'a Claude chat once it has the seat (`role release coordinator --to claude`)'
CHAT_PROTECTED = ('REFUSED: protected paths: a Codex chat does not push those. The user pushes them, or '
                  f'{CLAUDE_ONCE_SEATED}. Nothing pushed.')
CHAT_NO_FULL_PASS = ('REFUSED: no passed full run on {sha}. A run made in a Codex chat proves nothing here: the user '
                     'runs testing.py run --full in their own terminal, or a Claude chat does; then push-main '
                     'again. Nothing pushed.')
CHAT_FENCE_OFF = ('push-main: the role check of the coordinator\'s seat is off, so nothing here asks who pushes: a Claude '
                  'chat or the user pushes. Nothing pushed.')
CHAT_OTHER_PROJECT = 'push-main: this chat\'s seat is not the one of {main}. Nothing pushed.'
NO_OK = '--protected-ok {ok}: {why}. Nothing pushed.'
OWNER_ONLY = "owner-only (the owner's typed yes before the OK): {paths}"
NOW_LOADED = "instructions from this push on: {paths}: the whole text is part of the owner's yes, changed here or not"
AREA_FILES = ("area knowledge file (its session's own edit; read it: text on permissions, process or sessions still needs "
              "the owner's typed yes): {paths}")
# The full pass (decision 2026-12-15 testing overhaul): the testing record's full run on the exact sha pushed.
NO_FULL_PASS = ('REFUSED: no passed full run on {sha}: run testing.py run --full on main, or push-main '
                "--unproven-tests d<N> on the owner's recorded yes. A run with uncommitted changes proves nothing: "
                'commit or stash them (line endings alone: git add --renormalize . and commit), then run testing.py '
                'run --full again. Nothing pushed.')
NO_FOLLOWED_TAGS = '--no-follow-tags'  # a Codex chat's push alone: the hook refuses a tag push.followTags adds
NO_PROOF = 'REFUSED: cannot check the full pass on {sha}: {why}. Nothing pushed.'
NO_UNPROVEN_OK = '--unproven-tests {ok}: {why}. Nothing pushed.'
UNPROVEN_TEXT = worktree.PUSH_OK_WORD + '{sha} unproven-tests'  # a push-ok line: only the coordinator logs it
UNPROVEN = "tests: unproven (owner's yes)"
STATUS_TIMEOUT_SECONDS = 60  # status --json reads the record only: seconds
COVERED_SAYS = 'covered: '  # how testing.py covered starts its own answer
COVERED_CANNOT_TELL = COVERED_SAYS + 'cannot tell'  # ... and one that is no answer: not every commit was read
COVERED_TIMEOUT_SECONDS = 300  # `covered` asks git about each commit: slow on a busy PC, never stuck
# Said first: a caller's own shorter limit ends push-main mid-check, with nothing else printed.
COVERED_STARTS = ('Checking that every commit had a passed job run: up to {minutes} minutes on a busy PC. Cut off '
                  'before its end, nothing is pushed: run it again with a longer limit or in the background.')
# Said before the refusal, which stands: no answer is never a pass.
COVERED_UNKNOWN = ('The check whether every commit had a passed job run gave no answer: {why}. Run `testing.py covered '
                   '{base} {sha}` by hand, then push again.')
ASK_GRANT = 'Main is at {tip}: ask the coordinator for a grant on it (push-rights --grant). Nothing pushed.'
AFTER_LANDING = 'push-main runs from the main tree after landing.'  # a worktree's grantee lands first (j719 D2)
BASIS = 'Push right: {basis}.'
DRY_RUN = 'dry run, nothing pushed'
GRANT_NOT_MARKED = 'Warning: pushed, but grant {id} could not be marked used ({kind}); it expires by itself.'
PASSED_EXITS = (0, 2)  # P5's rule; a passed full line records exit 0 today (the runner's exit is never recorded)


def run_push_main(folder: Path, env: Mapping[str, str], ok: str | None, dry_run: bool,
                  unproven: str | None = None, now: datetime | None = None, no_good: bool = False,
                  good_only: bool = False, good_now: str | None = None, check_good: str | None = None) -> int:
    """`push-main`: prints each step's result and one refusal at most; exit 0 pushed or nothing to push, 1 refused,
    2 protected paths with no OK or not the main tree. The good step follows main's (sessions_push_good): its refusal
    after main is a Warning, exit 0."""
    import sessions_push_good as push_good
    moment = now or datetime.now(timezone.utc)
    chat = seated_chat(folder, env)  # before the first fetch; asked again at each push
    if chat is not None and (good_only or any(each is not None for each in (ok, unproven, good_now, check_good))):
        from sessions_codex_gate import CODEX_VERBS
        raise Refusal(CODEX_VERBS)
    if check_good is not None:
        return push_good.check_good_now(folder, env, good_now, check_good)
    if no_good and good_now is not None:
        print(push_good.BOTH)
        return 1
    if good_only:
        return push_good.run_good_only(folder, env, moment, good_now, dry_run)
    try:
        main = _main(folder)
        chosen = (push_good.good_now_sha(main, env, good_now), good_now) if good_now is not None else None
        sha, base = _checked_range(main)  # its fetch writes only refs/remotes/origin/main
        basis = _power(main, env, sha, base)  # the sha checked is the one pushed and the one a grant must name
    except LandError as error:
        print(str(error))
        return error.code

    def good_step() -> int:
        if no_good:
            print(push_good.NO_GOOD)
            return 0
        return push_good.share_good(main, env, moment, sha, dry_run=dry_run, good_now=chosen, basis=basis,
                                    required=False)
    try:
        if sha == base:
            if dry_run:
                outcome(DRY_RUN)
            print('Nothing to push.')
            return good_step()
        print(BASIS.format(basis=basis))
        print(NL.join(_reported(line) for line in _text(_git(main, 'log', '--oneline', f'{base}..{sha}').stdout)
                      .split('\n')))
        covered = _covered(main, env, ok, base, sha, for_chat=chat is not None)
        unproven_ok = _tests_checked(main, env, unproven, sha, base, for_chat=chat is not None)
        done = (f'{sha[:SHORT]} to origin/main' + (f', covered by {covered}' if covered is not None else '')
                + (f'; {UNPROVEN}' if unproven_ok else '') + '.')
        if dry_run:
            outcome(DRY_RUN)
            print(f'Dry run: would push {done}')
            return good_step()
        # Exactly the checked sha onto exactly the checked base: the lease refuses a push URL elsewhere or origin moved
        # since the fetch; a commit main gains meanwhile is not pushed; no --no-verify, the pre-push scan runs.
        pushed = _run(main, 'push', '-q', *([NO_FOLLOWED_TAGS] if chat is not None else []),
                      f'--force-with-lease={LOCAL_REF}:{base}', REMOTE, f'{sha}:{LOCAL_REF}', mutating=True)
        if pushed.returncode != 0:
            raise LandError(1, f'git push failed: {_reported(_text(pushed.stderr) or _text(pushed.stdout))}. '
                               'Nothing pushed.')
        outcome('pushed', sha[:SHORT])
        print(f'Pushed {done}')
        say_names(pushed.stderr)
        _mark_grant(main, basis)
    except LandError as error:
        print(str(error))
        return error.code
    return good_step()  # main is out: a good refusal from here is a Warning


def say_names(stderr: bytes) -> None:
    """The push hook's line on how many private names it looked for: a push that went through says nothing else."""
    for line in _text(stderr).splitlines():
        if 'private names' in line.lower():
            print(_reported(line))


def _main(folder: Path) -> Path:
    """land's main tree check (a linked worktree refused, exit 2), its words naming this command."""
    try:
        return main_tree(folder)
    except LandError as error:
        raise LandError(error.code, str(error).replace('Run land from', 'Run push-main from', 1) + ' '
                        + AFTER_LANDING) from None


def seated_chat(folder: Path, env: Mapping[str, str]) -> CoordinatorCaller | None:
    """The Codex chat that holds the seat of `folder`'s project, or a Refusal for any other Codex chat; None: no Codex chat
    asks. Never fence_rule, which lets everybody push where no seat is bound or the role check is off."""
    import role_fence
    from sessions_coordinator_gate import NO_COORDINATOR, outside_caller
    from sessions_files import _reading
    chat = outside_caller(config_root(env), env, FORM, writes=False)
    if chat is None:
        return None
    project = chat.caller.root
    try:
        main = _main(folder)
    except LandError as error:  # its words, or the chat reads a class name alone
        raise Refusal(str(error)) from None
    if not os.path.samefile(project, main):  # a project of its own inside another's repository
        raise Refusal(CHAT_OTHER_PROJECT.format(main=main))
    with _reading(project) as conn:
        if conn is None:
            raise Refusal(NO_COORDINATOR.format(verb=FORM))
        if role_fence.role_of(role_fence.PUSH) in role_fence.fence_off(conn):
            raise Refusal(CHAT_FENCE_OFF)
    return chat


def chat_basis(main: Path, env: Mapping[str, str], sha: str, ref: str) -> str | None:
    """The basis a Codex chat pushes `sha` to `ref` on, its proof asked again and its use logged in a write that is over
    before git runs; None: no Codex chat asks."""
    import role_fence
    from sessions_coordinator_gate import log_use
    chat = seated_chat(main, env)
    if chat is None:
        return None
    basis = role_fence.CHAT_BASIS.format(role=role_fence.role_of(role_fence.PUSH))
    log_use(chat.caller.root, chat, FORM, sha=sha, ref=ref, basis=basis)
    return basis


def _power(main: Path, env: Mapping[str, str], sha: str, base: str) -> str:
    """The push power for this caller pushing `sha` onto origin's main at `base` (role_fence.fence_rule: the
    coordinator seat, a push role's seat, a grant on `sha`; `base` an ancestor, _checked_range proved it), its basis as
    push-main prints it. Call-time import: role code loads only here."""
    import role_fence
    import sessions_role
    if (by_chat := chat_basis(main, env, sha, LOCAL_REF)) is not None:
        return by_chat
    basis: list[str] = []
    push = role_fence.Push(REMOTE, (role_fence.PushUpdate(sha, LOCAL_REF, base),), lambda update: True)  # range proven
    refusal = sessions_role.power_refusal(main, role_fence.PUSH, env, push=push, basis=basis)
    if refusal is not None:
        held = role_fence.POWER_REFUSED.split('{member}')[0].format(role=role_fence.role_of(role_fence.PUSH))
        hint = f'\n{ASK_GRANT.format(tip=sha[:SHORT])}' if refusal.startswith(held) else ''  # a grant could help
        raise LandError(1, refusal + hint)
    return basis[-1] if basis else role_fence.unbound_basis(role_fence.role_of(role_fence.PUSH))


def _mark_grant(main: Path, basis: str) -> None:
    """A push on a grant marks it used (j719 D2); a failure is a warning: the push stands."""
    import role_fence
    import sessions_push_rights
    found = role_fence.GRANT_BASIS_ID.fullmatch(basis)
    if found is None:
        return
    try:
        sessions_push_rights.mark_used(main, found.group(1), datetime.now(timezone.utc))
    except Exception as error:  # noqa: BLE001 - pushed already: never turned into a failure
        print(GRANT_NOT_MARKED.format(id=found.group(1), kind=type(error).__name__))


def _run(main: Path, *args: str, mutating: bool = False) -> subprocess.CompletedProcess[bytes]:
    """Every git call here: run_git ignores refs/replace, so a replace ref cannot show the check other objects than the
    push sends."""
    return run_git(main, *args, mutating=mutating)


def _git(main: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    ran = _run(main, *args)
    if ran.returncode != 0:
        raise LandError(1, f'git {args[0]} failed: {_reported(_text(ran.stderr))}. Nothing pushed.')
    return ran


def _shown(text: str) -> str:
    """One printed line: controls, escapes and bidi marks dropped, a line break shown as \\n."""
    return sanitize(text).replace('\n', '\\n')


def _reported(text: str) -> str:
    """One printed line of what git, a server or the test runner said, a path or a commit's title included: a command in
    it stays as written, never made ready to run for a Codex chat."""
    return others_words(_shown(text))


def _checked_range(main: Path) -> tuple[str, str]:
    """(main's full sha now, origin/main's after a fetch); refused unless origin/main is an ancestor of main. The
    fetch names its refspec: origin/main is fresh whatever the remote's fetch config says."""
    fetched = _run(main, 'fetch', '-q', REMOTE, f'+{LOCAL_REF}:{REMOTE_REF}', mutating=True)
    if fetched.returncode != 0:
        raise LandError(1, f'git fetch origin failed: {_reported(_text(fetched.stderr)) or "no answer"}. Nothing pushed.')
    if _text(_git(main, 'rev-parse', '--is-shallow-repository').stdout) == 'true':
        raise LandError(1, f'REFUSED: {SHALLOW}')
    sha, base = _ref_sha(main, LOCAL_REF, 'main'), _ref_sha(main, REMOTE_REF, 'origin/main')
    ancestor = _run(main, 'merge-base', '--is-ancestor', base, sha)
    if ancestor.returncode == 1:
        raise LandError(1, NOT_FAST_FORWARD)
    if ancestor.returncode != 0:
        raise LandError(1, f'git merge-base failed: {_reported(_text(ancestor.stderr))}. Nothing pushed.')
    return sha, base


def _ref_sha(main: Path, ref: str, name: str) -> str:
    ran = _run(main, 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}')
    if ran.returncode != 0 or not _text(ran.stdout):
        raise LandError(1, f'No {name} here. Nothing pushed.')
    return _text(ran.stdout)


def _key(path: str) -> list[str]:
    return [_folded(part) for part in path.replace('\\', '/').split('/')]


def protected(paths: Iterable[str], guide: GuideAt | None = None) -> list[str]:
    """The paths push-main needs the OK for, in order: PROTECTED_PUSH by land's matcher, PROTECTED_FILES exactly, and what
    `guide` (guide_over the change) imports."""
    exact = {'/'.join(_key(item)) for item in PROTECTED_FILES}
    return [path for path in paths if protected_paths([path], PROTECTED_PUSH) or '/'.join(_key(path)) in exact
            or guide is not None and guide.brings_in(path)]


class GuideAt(NamedTuple):
    """A project's guide at one commit."""
    path: str  # '': it cannot be told
    agents_loaded: bool  # the root AGENTS.md is the guide, or a file Claude Code loads brings it in
    sinter: bool = False  # Sinter's own repository: NOT_GUIDES count
    imported: frozenset[str] = frozenset()  # what the loaded files bring in by `@name`, and those in turn
    is_unread: bool = False  # git did not answer: any .md may be an import

    def brings_in(self, path: str) -> bool:
        return path in self.imported or self.is_unread and path.casefold().endswith('.md')


UNSURE = GuideAt('', True)
UNREAD = UNSURE._replace(is_unread=True)


def guide_at(main: Path, base: str) -> GuideAt:
    """The guide at `base`, what stood before the push or landing: one read from the incoming commit could exempt itself.
    Any doubt (git, a link elsewhere, a name spelled otherwise, bytes that are no text) -> UNSURE: more files are the
    owner's, never fewer. What the loaded files import is told all the same."""
    try:
        rows = _git(main, 'ls-tree', '-r', '-z', base).stdout.decode('utf-8', errors='replace').split('\0')
        modes = {path: head.split(' ')[0] for head, _, path in (row.partition('\t') for row in rows if row)}
        tree = _Tree(main, base, modes)
        found = _guide_of(tree)
        return found._replace(imported=tree.imported((*SHADOWING, AGENTS) if found.agents_loaded else SHADOWING))
    except LandError:
        return UNREAD


def _guide_of(tree: _Tree) -> GuideAt:
    modes, linked = tree.modes, False
    texts: dict[str, str] = {}
    for path in [path for path in modes if '/'.join(_key(path)) in LOADED_KEYS]:
        if modes[path] == LINK_MODE and posixpath.normpath(posixpath.join(posixpath.dirname(path), tree.text(path))) == AGENTS:
            linked = True
        elif modes[path] in PLAIN_MODES and path in SHADOWING and tree.is_text(path):
            texts[path] = tree.text(path)
        else:
            return UNSURE
    if texts.get(CLAUDE, '').strip() and not only_links(texts[CLAUDE]):
        guide = CLAUDE
    elif texts.get(DOT_CLAUDE, '').strip():
        guide = DOT_CLAUDE
    elif modes.get(AGENTS, PLAIN_MODES[0]) in PLAIN_MODES:
        guide = AGENTS
    else:
        return UNSURE
    return GuideAt(guide, guide == AGENTS or linked or any(IMPORT.search(text) for text in texts.values()),
                   modes.get('sinter.py') in PLAIN_MODES and any(path.startswith('sinterlib/') for path in modes))


class _Tree:
    """The files of one commit, each read once."""

    def __init__(self, main: Path, commit: str, modes: Mapping[str, str]):
        self.main, self.commit, self.modes = main, commit, modes
        self.held: dict[str, bytes] = {}
        self.by_key: dict[str, list[str]] = {}  # names that differ in case alone share a key
        for path in modes:
            self.by_key.setdefault('/'.join(_key(path)), []).append(path)

    def data(self, path: str) -> bytes:
        if path not in self.held:
            self.held[path] = _git(self.main, 'cat-file', 'blob', f'{self.commit}:{path}').stdout.removeprefix(BOM)
        return self.held[path]

    def text(self, path: str) -> str:
        return self.data(path).decode('utf-8', errors='replace')

    def is_text(self, path: str) -> bool:
        try:
            self.data(path).decode('utf-8')
        except UnicodeDecodeError:
            return False
        return True

    def on_the_way(self, place: str) -> list[tuple[str, tuple[str, ...]]]:
        """(entry, what of `place` lies below it): the file itself, or a link or submodule its path goes through."""
        parts = place.split('/')
        return [(path, tuple(parts[count:])) for count in range(1, len(parts) + 1)
                for path in self.by_key.get('/'.join(_key('/'.join(parts[:count]))), ())
                if count == len(parts) or self.modes[path] in (LINK_MODE, SUBMODULE_MODE)]

    def imported(self, loaded: Iterable[str]) -> frozenset[str]:
        """The files that `loaded`, the rules and the guides below the root bring in, and those in turn, as Claude Code reads
        `@name`: from the importing file's own folder."""
        loaded = list(loaded)
        todo = [each for name in (*loaded, *self.loaded_with_work()) for each in self.on_the_way(name)]
        seen: set[tuple[str, tuple[str, ...]]] = set()
        reached: set[str] = set()
        for link in self.linked_rules():
            is_whole = _key(link)[-1] == '.claude'  # its settings too
            files = [path for path in self.below(link) if is_whole or path.casefold().endswith('.md')]
            reached.update(files)
            todo += [(path, ()) for path in files if path.casefold().endswith('.md')]
        while todo:
            path, below = entry = todo.pop()
            if entry in seen or len(below) > DEEPEST:
                continue
            seen.add(entry)
            if self.modes[path] == SUBMODULE_MODE:
                continue
            names = [posixpath.join(self.text(path), *below)] if self.modes[path] == LINK_MODE else _names_in(self.text(path))
            found = [each for name in names for each in self.named(posixpath.dirname(path), name)]
            reached.update(each for each, _ in found)
            todo += found
        return frozenset(path for path in reached if '/'.join(_key(path)) not in {'/'.join(_key(name)) for name in loaded})

    def loaded_with_work(self) -> list[str]:
        """The rule files, and every CLAUDE.md or AGENTS.md below the root: loaded at the start or once work touches their
        folder."""
        return [path for key, paths in self.by_key.items() for path in paths
                if '/.claude/rules/' in f'/{key}' and key.endswith('.md') or key.rpartition('/')[2] in LOCAL_GUIDES
                or key.endswith(f'/{AGENTS_NAME}')]

    def linked_rules(self) -> list[str]:
        """The links that are a `.claude` or rules folder, or lie in one."""
        return [path for key, paths in self.by_key.items() for path in paths if self.modes[path] == LINK_MODE
                and (f'/{key}'.endswith('/.claude') or '/.claude/rules/' in f'/{key}/')]

    def below(self, link: str) -> list[str]:
        """The files under the folder `link` leads to, through other links too."""
        found: list[str] = []
        places, seen = [link], set[str]()
        while places and len(seen) < DEEPEST:
            place = '/'.join(_key(places.pop()))
            if place in seen:
                continue
            seen.add(place)
            found += [path for key, paths in self.by_key.items() if key.startswith(f'{place}/') for path in paths]
            places += [posixpath.normpath(posixpath.join(posixpath.dirname(path), self.text(path), *rest))
                       for path, rest in self.on_the_way(place) if self.modes[path] == LINK_MODE]
        return found

    def named(self, folder: str, name: str) -> list[tuple[str, tuple[str, ...]]]:
        """on_the_way of `name`, written in a file of `folder`. A whole path, or one that climbs out, may lead back in: where
        this repository lies differs by machine, so each file whose path is a tail of it counts."""
        is_whole = WHOLE_PATH.match(name) is not None
        place = name if is_whole else posixpath.normpath(posixpath.join(folder, name))
        if is_whole or place.startswith('../'):
            parts = [part for part in place.split('/') if part != '..']
            return [(path, ()) for at in range(len(parts)) for path in self.by_key.get('/'.join(_key('/'.join(parts[at:]))), ())]
        return self.on_the_way(place)


def _names_in(text: str) -> set[str]:
    """What `text` imports by `@name`, with and without the marks a sentence puts after it. In a code span only an .md
    counts: a span is told by one line here, and a guide that shows `@src/app.py` imports nothing."""
    outside = set(IMPORT.findall(CODE_SPAN.sub(' ', text)))
    names = set()
    for written in IMPORT.findall(text):
        name = written.replace('\\ ', ' ').replace('\\', '/')
        forms = {name, name.split('#')[0], name.rstrip(IMPORT_END)}
        names |= {form for form in forms if written in outside or form.casefold().endswith('.md')}
    return names


def guide_over(main: Path, base: str, sha: str) -> tuple[GuideAt, list[str]]:
    """(The guide the change is judged by, the files sessions load from it on.) Judged by the guide at `base`, but an
    AGENTS.md or an import loaded only at `sha` is the owner's too: a push that drops CLAUDE.md and rewrites AGENTS.md
    would else name the first alone."""
    before, after = guide_at(main, base), guide_at(main, sha)
    new = {after.path} - {before.path, ''} | ({AGENTS} if after.agents_loaded and not before.agents_loaded else set())
    return (before._replace(agents_loaded=before.agents_loaded or after.agents_loaded, imported=before.imported | after.imported,
                            is_unread=before.is_unread or after.is_unread),
            sorted(new | (after.imported - before.imported - {before.path})))


def owner_only(path: str, guide: GuideAt) -> bool:
    """`guide`: guide_over the change. A short name (CLAUDE~1) counts: git writes through it into a
    file whose long name nobody was shown. An AGENTS.md below the root always counts: other tools load it."""
    parts = _key(path)
    if guide.brings_in(path):
        return True
    if parts[-1] == AGENTS_NAME and (guide.agents_loaded if len(parts) == 1
                                     else not (guide.sinter and path in NOT_GUIDES)):
        return True
    return (parts[0] in OWNER_FOLDERS or parts[-1] in OWNER_NAMES or any(SHORT_NAME.search(part) for part in parts)
            or any(above == '.claude' and (part == 'rules' or part.startswith('settings')) for above, part in zip(parts, parts[1:])))


def _area_files(main: Path, base: str, sha: str, paths: Iterable[str], guide: GuideAt) -> set[str]:
    """Those of `paths` off the owner-only list: an area file `guide`, the one at `base`, origin's main,
    names by its exact path (the guide pushed never counts, or a push could exempt itself), a plain file at `sha` that
    the guide does not import: every session would load it."""
    if not guide.path:
        return set()
    text = _run(main, 'cat-file', 'blob', f'{base}:{guide.path}')
    named = set(AREA_LINE.findall(text.stdout.decode('utf-8', errors='replace'))) if text.returncode == 0 else set()
    asked = sorted(path for path in named.intersection(paths) if not guide.brings_in(path)
                   and _key(path)[-1] not in (*OWNER_NAMES, AGENTS_NAME))
    if not asked:
        return set()
    rows = _git(main, 'ls-tree', '-z', sha, '--', *asked).stdout.decode('utf-8', errors='replace').split('\0')
    plain = {row.partition('\t')[2] for row in rows if row.startswith('100644 ')}  # no link, no deleted file
    return plain.intersection(asked)


def _covered(main: Path, env: Mapping[str, str], ok: str | None, base: str, sha: str,
             for_chat: bool = False) -> str | None:
    """None when no path from `base` to `sha` is protected (any --protected-ok unread); else the OK id that covers
    them, after the paths are printed, or refused. Plumbing diff-tree, so no diff config hides a path; gitlinks seen
    (--ignore-submodules=none); --no-renames: a move out of a protected folder shows both names."""
    changed = _git(main, 'diff-tree', '-r', '--name-only', '--no-renames', '--ignore-submodules=none', '-z', base, sha)
    paths = [name for name in changed.stdout.decode('utf-8', errors='replace').split('\0') if name]
    guide, loaded = guide_over(main, base, sha)
    touched = protected(paths, guide)
    if not touched:
        return None
    print(NL.join(['PROTECTED PATHS:', *(_reported(path) for path in touched)]))
    if for_chat:
        raise LandError(2, CHAT_PROTECTED)
    areas = _area_files(main, base, sha, touched, guide)
    owners = [_reported(path) for path in touched if owner_only(path, guide) and path not in areas]
    if owners:
        print(OWNER_ONLY.format(paths=', '.join(owners)))
    if loaded:
        print(NOW_LOADED.format(paths=', '.join(_reported(path) for path in loaded)))
    if areas:
        print(AREA_FILES.format(paths=', '.join(sorted(areas))))
    wanted = worktree.PUSH_OK_WORD + sha
    if ok is None:
        raise LandError(2, NEEDS_OK.format(text=wanted))
    why = worktree.ok_refusal(main, env, ok, wanted, own_refused=False)
    if why is not None:
        raise LandError(1, NO_OK.format(ok=sanitize(ok), why=why))
    return ok


def _tests_checked(main: Path, env: Mapping[str, str], unproven: str | None, sha: str, base: str,
                   for_chat: bool = False) -> bool:
    """True: the owner's recorded yes stands in for the full pass (`--unproven-tests d<N>`, the coordinator's
    `push-ok <sha> unproven-tests`, checked as _covered checks its OK). False: no full run on `sha` failed, and
    either every commit in base..sha is covered (_range_covered), or a full run passed on `sha`, or the main run and
    the run since base did, at HEAD on a clean tree (_main_passed). Else refused. The record is asked only without the flag."""
    if unproven is not None:
        why = worktree.ok_refusal(main, env, unproven, UNPROVEN_TEXT.format(sha=sha), own_refused=False)
        if why is not None:
            raise LandError(1, NO_UNPROVEN_OK.format(ok=sanitize(unproven), why=why))
        return True
    text = (CHAT_NO_FULL_PASS if for_chat else NO_FULL_PASS).format(sha=sha[:SHORT])
    no_pass = LandError(1, text)
    covered, unknown = _range_covered(main, env, base, sha)
    if covered:  # test each change once: every commit had its job's passed run
        if _full_failed(main, env, sha):  # ... unless a full run recorded on exactly this sha failed
            raise no_pass
        return False
    if _full_failed(main, env, sha):
        raise no_pass
    if not full_passed(_full_runs(main, env, sha).get(sha)) and not _main_passed(main, env, base, sha):
        if unknown is None:
            raise no_pass
        raise LandError(1, COVERED_UNKNOWN.format(why=unknown, base=base[:SHORT], sha=sha[:SHORT]) + NL + text)
    return False


def _main_passed(main: Path, env: Mapping[str, str], base: str, sha: str) -> bool:
    """True: HEAD is `sha` on a clean tree, and two planned runs show every target already passed on its current
    content: `run --main` (the main tier) and `run --since base` (what the uncovered commits touch, so each changed
    file is read by a target that passed; a path no target reads, or a forced full tier, is not). Any doubt (no
    runner, an older one without --main, empty tier, bad json, a hang) is False: the full pass is asked for.
    A `--since` pass may cover only the test files that run picks."""
    import sessions_land_run

    runner = sessions_land_run.runner_path(env)
    if runner is None:
        return False
    try:
        head = git_start.text(main, 'rev-parse', 'HEAD', seconds=STATUS_TIMEOUT_SECONDS, env=os.environ)
        dirty = git_start.text(main, 'status', '--porcelain', '--untracked-files=no', seconds=STATUS_TIMEOUT_SECONDS,
                               env=os.environ, own=True)
    except (subprocess.TimeoutExpired, OSError):
        return False
    if head != sha or dirty != '':  # a pass on uncommitted or newer content proves nothing; None: git did not answer
        return False
    return (_plan_all_reused(main, env, runner, ['--main']) and
            _plan_all_reused(main, env, runner, ['--since', base]))


def _plan_all_reused(main: Path, env: Mapping[str, str], runner: Path, picks: list[str]) -> bool:
    """`testing.py run <picks> --plan --json` exits 0, runs the full tier for nothing, selects at least one target and
    shows every selected target reused (passed on this exact content)."""
    import json

    try:
        ran = subprocess.run([sys.executable, str(runner), 'run', *picks, '--plan', '--json'], cwd=main,
                             env=dict(env), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=STATUS_TIMEOUT_SECONDS, creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
        plan = json.loads(ran.stdout)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return False
    if ran.returncode != 0 or not isinstance(plan, dict) or plan.get('full') is True:
        return False
    selected, reused = plan.get('selected'), plan.get('reused')
    if not isinstance(selected, list) or not selected or not isinstance(reused, list):
        return False
    return {item.get('name') for item in reused if isinstance(item, dict)} == set(selected)


def _full_failed(main: Path, env: Mapping[str, str], sha: str) -> bool:
    """True: the record holds a full run on `sha` that did not pass. A record that cannot be read says nothing."""
    try:
        run = _full_runs(main, env, sha).get(sha)
    except LandError:
        return False
    return isinstance(run, dict) and run.get('passed') is False


def _range_covered(main: Path, env: Mapping[str, str], base: str, sha: str) -> tuple[bool, str | None]:
    """`testing.py covered base sha`: (True, None) on exit 0 alone, every commit pushed had a passed job run; (False,
    None) when the runner itself says no; (False, why) when it gave no answer (no runner, an older one without the
    command, a failure, a hang): not covered either, the full pass is asked for as before."""
    import sessions_land_run

    runner = sessions_land_run.runner_path(env)
    if runner is None:
        return False, 'no test runner (testing.py) found'
    print(COVERED_STARTS.format(minutes=COVERED_TIMEOUT_SECONDS // 60), flush=True)
    try:
        ran = subprocess.run([sys.executable, str(runner), 'covered', base, sha], cwd=main, env=dict(env),
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=COVERED_TIMEOUT_SECONDS,
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except subprocess.TimeoutExpired:
        return False, f'it ran out of {COVERED_TIMEOUT_SECONDS} s'
    except OSError as error:
        return False, f'it could not start: {_shown(str(error))}'
    if ran.returncode == 0:
        return True, None
    said = [line for line in _text(ran.stdout).splitlines() + _text(ran.stderr).splitlines() if line.strip()]
    if ran.returncode == 1:  # a crash exits 1 too, without the runner's own line
        own = next((line for line in said if line.startswith(COVERED_SAYS)), None)
        if own is not None:
            return False, _reported(own) if own.startswith(COVERED_CANNOT_TELL) else None
    return False, f'it failed with exit {ran.returncode}' + (f': {_reported(said[-1])}' if said else '')


def full_passed(run: object) -> bool:
    """A head's full line from status --json's full_by_head is a pass: passed, exit 0 or 2, a full_id (None: content
    changed mid-run), committed_tree true (it tested the sha's committed tree), at least one covered target, not `all
    skipped`. Anything else, a bool count included, is not.
    sinterlib/full_pass.passed holds the same rule (tests/test_full_pass.py pins both)."""
    if not isinstance(run, dict):
        return False
    code, covered = run.get('exit'), run.get('covered')
    return (run.get('passed') is True and type(code) is int and code in PASSED_EXITS
            and isinstance(run.get('full_id'), str) and run.get('committed_tree') is True
            and type(covered) is int and covered > 0 and run.get('reason') != 'all skipped')


def _full_runs(main: Path, env: Mapping[str, str], sha: str) -> Mapping[str, Any]:
    """`testing.py status --json`'s full_by_head (each head's last full line), run in the main tree; refused when the
    runner is missing, fails, hangs or prints no such object: the check could not prove the pass. Call-time import:
    the runner lookup (never the repo's copy) loads only here."""
    import sessions_land_run

    def refused(why: str) -> LandError:
        return LandError(1, NO_PROOF.format(sha=sha[:SHORT], why=why))
    runner = sessions_land_run.runner_path(env)
    if runner is None:
        tried = ', '.join(map(str, sessions_land_run.runner_candidates(env)))
        raise refused(f'testing.py not found (tried {_shown(tried)})')
    command = 'testing.py status --json'
    try:
        ran = subprocess.run([sys.executable, str(runner), 'status', '--json'], cwd=main, env=dict(env),
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=STATUS_TIMEOUT_SECONDS,
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except subprocess.TimeoutExpired:
        raise refused(f'{command} did not answer in {STATUS_TIMEOUT_SECONDS} s') from None
    except OSError as error:
        raise refused(f'{command} could not start: {_shown(str(error))}') from None
    if ran.returncode != 0:
        said = [line for line in _text(ran.stderr).splitlines() if line.strip()]
        raise refused(f'{command} exited {ran.returncode}' + (f': {_reported(said[-1])}' if said else ''))
    try:
        status = json.loads(ran.stdout.decode('utf-8', errors='replace'))
    except (ValueError, RecursionError):  # RecursionError: nesting too deep to parse
        status = None
    if not isinstance(status, dict):
        raise refused(f'{command} printed no JSON object')
    runs = status.get('full_by_head')
    if not isinstance(runs, dict):
        raise refused(f'{command} holds no full_by_head (an older testing.py: install Sinter again)')
    return runs

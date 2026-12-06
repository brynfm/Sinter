"""`pi session <verb>` (j353 spec D3): sessions_outside's verbs under its `PI` Harness, the PREFIX_FILE seam, the
paste-once text `external add pi:<role>` prints, and a joined row's own worktree (make_tree: `.claude/worktrees/pi-<role>`
on branch `pi/<role>`, through the WorktreeCreate hook's room check). Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import os
import shutil
import subprocess
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import sessions_outside as outside
import sessions_room
from sessions_base import NO_WINDOW, Refusal
from sessions_pi_clone import MAX_TREE_MB, MIN_FREE_GB, SKIP_LFS  # parity-tested copies of the hook's values
from sessions_worktrees import _blocks, _unquote

PREFIX_FILE = outside.PI.prefix_file  # the seam tests replace: each verb reads it at call time (harness())
TREE_GIT_SECONDS = 600  # a worktree add on a large repository; past it -> refused, what it made removed
TREE_FIX = 'free disk space, or ask the coordinator for another way; the role stays unjoined'
TREE_GIT_FAILED = 'Cannot make the tree {tree}: git {step} failed ({error}).'
TREE_TAKEN = '{tree} is there but is no worktree of branch {branch}: ask the user to move it, then join again.'
BRANCH_ELSEWHERE = 'Branch {branch} is checked out in {where}: a joined Pi session needs it in {tree}.'


def harness() -> outside.Harness:
    """PI's Harness with this module's PREFIX_FILE, read now: a test's replacement reaches every verb."""
    return dataclasses.replace(outside.PI, prefix_file=PREFIX_FILE)


def added_text(name: str) -> str:
    return outside.added_text(name, harness())


def run_session(env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`pi session <verb>`."""
    return outside.run_verb(env, now, args, harness())


def _git(folder: Path, *args: str, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True, encoding='utf-8',
                              errors='replace', stdin=subprocess.DEVNULL, timeout=TREE_GIT_SECONDS,
                              env={**os.environ, **(env or {}), 'GIT_TERMINAL_PROMPT': '0'}, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(args, 1, '', str(error))


def _same(one: Path, other: str) -> bool:
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def make_tree(project: Path, role: str, made: list[str] | None = None) -> Path:
    """The row's own worktree (spec D3 [I5]): <repository top>/.claude/worktrees/pi-<role> on branch pi/<role>. One
    there on that branch: kept. A lone branch: attached. Else the branch made from the main tree's HEAD. A new tree
    passes sessions_room.check_room first (cap, floor: sessions_pi_clone's parity-tested copies of the hook's);
    LFS files stay pointers. `made` gains 'tree' and 'branch' for what this call created (drop_tree removes them)."""
    top_run = _git(project, 'rev-parse', '--show-toplevel')
    if top_run.returncode != 0 or not top_run.stdout.strip():
        raise Refusal(TREE_GIT_FAILED.format(tree=project.as_posix(), step='rev-parse', error=top_run.stderr.strip()))
    top = Path(top_run.stdout.strip())
    tree, branch = top / '.claude' / 'worktrees' / outside.PI_TREE.format(role=role), outside.PI_BRANCH.format(role=role)
    listed = _git(top, 'worktree', 'list', '--porcelain')
    blocks = _blocks(listed.stdout) if listed.returncode == 0 else []
    here = next((block for block in blocks if _same(tree, _unquote(block.get('worktree', '')))), None)
    if here is not None or tree.exists():
        if here is not None and here.get('branch') == f'refs/heads/{branch}':
            return tree
        raise Refusal(TREE_TAKEN.format(tree=tree.as_posix(), branch=branch))
    elsewhere = next((block for block in blocks if block.get('branch') == f'refs/heads/{branch}'), None)
    if elsewhere is not None:
        raise Refusal(BRANCH_ELSEWHERE.format(branch=branch, where=_unquote(elsewhere.get('worktree', '')),
                                              tree=tree.as_posix()))
    lone = _git(top, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}').returncode == 0
    refused = sessions_room.check_room(str(top), branch if lone else 'HEAD', MAX_TREE_MB, MIN_FREE_GB, TREE_FIX,
                                       shutil.disk_usage)
    if refused is not None:
        raise Refusal(refused)
    added = _git(top, 'worktree', 'add', *([str(tree), branch] if lone else ['-b', branch, str(tree), 'HEAD']),
                 env=SKIP_LFS)
    tried = ['tree'] + ([] if lone else ['branch'])
    if added.returncode != 0:
        drop_tree(project, role, tried)  # a half-made tree or branch
        raise Refusal(TREE_GIT_FAILED.format(tree=tree.as_posix(), step='worktree add', error=added.stderr.strip()))
    if made is not None:
        made += tried
    return tree


def drop_tree(project: Path, role: str, made: list[str]) -> None:
    """Remove what make_tree made ('tree', 'branch'), best effort: a join that failed after it leaves nothing."""
    if not made:
        return
    top_run = _git(project, 'rev-parse', '--show-toplevel')
    top = Path(top_run.stdout.strip()) if top_run.returncode == 0 and top_run.stdout.strip() else project
    tree = top / '.claude' / 'worktrees' / outside.PI_TREE.format(role=role)
    if 'tree' in made:
        _git(top, 'worktree', 'remove', '--force', str(tree))
        with contextlib.suppress(OSError):
            shutil.rmtree(tree)
        _git(top, 'worktree', 'prune')
    if 'branch' in made:
        _git(top, 'branch', '-D', outside.PI_BRANCH.format(role=role))


def add_session_parser(verbs: argparse._SubParsersAction) -> None:
    """`pi session` and its verbs, under `pi`."""
    session = verbs.add_parser('session', help="from a Pi session: its row on this project's board")
    words = session.add_subparsers(dest='verb', required=True)
    joining = words.add_parser('join', help='take a role the coordinator added (external add pi:ROLE); makes the '
                                            "session's own tree; prints the briefing")
    joining.add_argument('--role', required=True, help='the role: lowercase letters, digits and hyphens')
    words.add_parser('leave', help='give the name back; refused while the row owns open jobs')
    status = words.add_parser('status', help='what this session is doing, or what it is stuck on')
    status.add_argument('--doing', help='what this session is doing, one line')
    status.add_argument('--stuck', help='what blocks it, or its question, one line')
    status.add_argument('--on', help='with --stuck: user, blocked or a session')
    reading = words.add_parser('inbox', help="this session's messages and jobs")
    reading.add_argument('--peek', action='store_true', help='leave the messages unread')
    going = words.add_parser('go', help='before a job: go or stop')
    going.add_argument('--entry', required=True, help='the job: j<id>')
    finishing = words.add_parser('done', help='close a job this session started')
    finishing.add_argument('job', help='the job: j<id>')
    finishing.add_argument('--note-file', help='a file holding the report')

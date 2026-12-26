"""Runs inside Codex's sandbox: how a process knows, where such a run writes its record, and what its reader may see.
The sandbox keeps the project's record folder closed, so the record goes to the tree the chat works in; the chat can
write that file too, so nothing here is proof (testing_fold.MARK)."""
from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path
from typing import Any, Mapping

import git_start
import testing_fold

CHAT_ENV = ('CODEX_THREAD_ID', 'CODEX_SESSION_ID')  # Codex sets them in its chats' shells
SANDBOX_ENV = 'CODEX_SANDBOX'  # the start of the names its sandbox itself sets, on the systems where it sets one
LEARNED = ('seconds', 'test_seconds', 'peak_rss_bytes', 'processes')  # what a later run would plan its time by
TREE_NAME = '/'.join(testing_fold.TREE_PARTS)
GIT_SECONDS = 30
SHOWN = 12  # targets `status` lists
PROOF_COMMANDS = ('behind', 'checked', 'forget-peaks')  # what they write, later runs outside rely on
OUTSIDE = 'run it from your own terminal, where it is not set'
REFUSED = ('REFUSED: testing.py {command} writes what later runs rely on, and {name} is set, as in a Codex chat: '
           + OUTSIDE)
RECORDED = 'recorded as a Codex chat\'s run, because {name} is set: no proof for a push. For proof, ' + OUTSIDE


def inside(env: Mapping[str, str]) -> bool:
    """This process may run inside Codex's sandbox. No sign is certain on every system (a chat with the sandbox off has
    the same shell), so every Codex chat's shell counts, a name with an empty value too."""
    return sign(env) is not None


def sign(env: Mapping[str, str]) -> str | None:
    """The variable that says so: the name, never its value."""
    return next((name for name in sorted(env) if name in CHAT_ENV or name.startswith(SANDBOX_ENV)), None)


def run_note(env: Mapping[str, str]) -> str | None:
    return RECORDED.format(name=sign(env)) if inside(env) else None


def refusal(args: argparse.Namespace, env: Mapping[str, str]) -> str | None:
    judged = args.command == 'worth' and args.judged
    if inside(env) and args.command == 'where' and args.answer:
        from testing_where import ready_line  # noqa: PLC0415  it imports testing_worth, which imports this module
        return f'{REFUSED.format(command="where --answer", name=sign(env))}:\n{ready_line(args, Path.cwd())}'
    if not inside(env) or not (args.command in PROOF_COMMANDS or judged):
        return None
    return REFUSED.format(command='worth --judged' if judged else args.command, name=sign(env))


def tree_place(tree: Path) -> tuple[Path | None, str]:
    """(the tree's record folder, '') or (None, why nothing may be written there): git must ignore it, or a chat's
    record would be committed; no link on the way, or it would land elsewhere."""
    folder = Path(tree)
    for part in testing_fold.TREE_PARTS:
        folder = folder / part
        try:
            info = os.lstat(folder)
        except FileNotFoundError:
            continue
        except OSError as error:
            return None, f'{TREE_NAME} cannot be read ({error.strerror})'
        if testing_fold.is_link(info):
            return None, f'{folder.relative_to(tree).as_posix()} is a link'
    asked = [f'{TREE_NAME}/', f'{TREE_NAME}/{testing_fold.RUNS_FILE}']  # the second: tracked, though ignored by rule
    try:
        done = git_start.git(tree, 'check-ignore', '--', *asked, seconds=GIT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None, 'git gave no answer'
    if len(done.stdout.splitlines()) != len(asked):
        return None, f'git does not ignore {TREE_NAME}/'
    return folder, ''


def tree_folder(tree: Path) -> Path | None:
    return tree_place(tree)[0]


def run_folder(folder: Path, tree: Path, env: Mapping[str, str]) -> tuple[Path, str]:
    """(where this run writes its record, '') or (`folder`, why it writes none). Outside a Codex chat: `folder`."""
    from testing_records import _append_lines  # noqa: PLC0415  it imports this module
    if not inside(env) or _append_lines(folder, []):
        return folder, ''
    own, why = tree_place(tree)
    if own is None:
        return folder, why
    return (own, '') if _append_lines(own, []) else (folder, f'{TREE_NAME} cannot be written')


def run_records(folder: Path, tree: Path, env: Mapping[str, str], proof: bool) -> list[dict[str, Any]]:
    """What a run may stand on. Inside a Codex chat its own earlier runs too (the job's one run, `--failed`, reuse),
    less the times and memory a run plans by; never when `proof`: another tool takes the answer as proof."""
    from testing_records import joined, read_records  # noqa: PLC0415
    if proof or not inside(env):
        return read_records(folder)
    return [_own_run(line) if testing_fold.is_marked(line) else line for line in joined(folder, tree)]


def _own_run(line: Mapping[str, Any]) -> dict[str, Any]:
    """A chat's line as the runner looks for it: its plain kind, still marked."""
    kind = line.get('kind')
    own = {'kind': testing_fold.plain_kind(kind)} if isinstance(kind, str) else {}
    return {**{key: value for key, value in line.items() if key not in LEARNED}, **own}


def last_runs(folder: Path, tree: Path) -> list[dict[str, Any]]:
    """The newest run of each target inside Codex's sandbox, for `status` to show: checked and cut as fold does."""
    from testing_records import joined, now_utc  # noqa: PLC0415
    now, last = now_utc(), {}
    for line in joined(folder, tree):
        if testing_fold.is_marked(line) and (shown := testing_fold.kept(line, now)) and 'target' in shown:
            last[shown['target']] = shown
    return sorted(last.values(), key=lambda line: line['time'], reverse=True)[:SHOWN]


def status_lines(runs: list[dict[str, Any]]) -> list[str]:
    return [f'  {run["target"]:<10} last {run["time"]} {"PASS" if run["passed"] else "FAIL"}, head '
            f'{run.get("head", "none")[:12]} (in Codex\'s sandbox: no proof)' for run in runs]

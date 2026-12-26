"""catch-up (j703, design docs/2026-12-17-j703-catch-up-design.md): one job's evidence and a lean for the catch-up
skill, read only; `--drop --why` drops it in the design's exact order: owner check, outside work refused, its agent
trees cleaned when judged removable unnamed, any git failure exit 1 with the job left open, then `job j<id> drop`.
Git evidence: sessions_catch_up_git. Part of sessions.py, one module per area."""

from __future__ import annotations

import contextlib
import io
import json
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import sessions_catch_up_git as catch_git
import sessions_decisions
import sessions_store as store
import sessions_worktrees as worktrees
from sessions_base import JOB_HANDLE, _line, NOT_SET_UP, _one_line, RecordsUnavailable, Refusal
from sessions_directory import build_directory, Caller, find_caller, _owner_name, refuse_merged_tab, _session_caller
from sessions_files import _reading, load_session_files, SessionFile
from sessions_external import frame_external
from sessions_jobs_outside import NOT_SHOWN, outside_reader, OutsideReader
from sessions_sender_verbs import sender_line
from sessions_work import _job_sender, _job_title, owned_open, run_job

DECISIONS_SEARCHED = 10  # find_decisions' limit: the date filter runs after it (design C9)
DECISIONS_MOST = 3
RELATED_MOST = 5
RELATED_WORDS = 3  # title words a closed done job shares with this one to count as related (2 matched noise: j714)
CLOSED_READ = 2000  # closed jobs read for related ones: newest first, so a long-lived job's earliest closes too
TITLE_STOP_WORDS = frozenset(
    'a an the and or of for to in on at by with from is are be this that it as not no all any each next then than so '
    'into its one new add fix make change update use run check job task work plan build test tests '
    'spec design review reviews decision decided rev docs per sinter claude'.split())  # every job title says these
DECIDED = re.compile(r' -- decided (\d{4}-\d{2}-\d{2})')
NOT_YOURS = ("j{number} is {owner}'s: its owner drops it; the coordinator can flag it "
             '(`job j{number} --to-triage --why "<line>"`).')
OUTSIDE = 'j{number} is outside work: sessions.py external drop j{number} drops it.'
ALSO_CLOSED = re.compile(r'^Closed j(\d+) with j\d+ \(folded\)', re.MULTILINE)


def _number(handle: str) -> int:
    match = JOB_HANDLE.fullmatch(handle.strip())
    if match is None:
        raise Refusal(f'catch-up takes a job handle, j<id>: {handle} is not one.')
    return int(match.group(1))


def _owner(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, row: Any) -> str:
    try:
        return _owner_name(root, build_directory(root, env, now, caller=caller), row['owner_id'])
    except RecordsUnavailable:
        return row['owner_name'] or row['owner_id'][:8]


def _words(title: str) -> set[str]:
    """Title words that say what a job is about: no stop word, and none with a digit (job ids, dates, task numbers)."""
    return {word for word in re.findall(r'[a-z0-9]+', title.lower())
            if len(word) > 2 and word not in TITLE_STOP_WORDS and not any(char.isdigit() for char in word)}


def _from_outside(row: Any) -> dict[str, str]:
    """Marks an outside job, so that no reader takes its title for a session's words."""
    return {'fromOutside': _job_sender(row) or ''} if row['origin'] == 'external' else {}


def _outside_tag(shown: Mapping[str, Any]) -> str:
    if 'fromOutside' not in shown:
        return ''
    return f" ({' '.join(['from outside', shown['fromOutside']]).strip()}, unverified)"


def _first_line(row: Any) -> str:
    """The job's text by its first line; an outside job's as `job` shows it: a sender title in place of the text."""
    text = row['text'] or ''
    if row['origin'] == 'external':
        text = sender_line(row['title']) or store.sanitize(text).strip() or _job_title(row)
    return _one_line(text.split('\n', 1)[0])


def _next_tasks(project: Path, file: SessionFile) -> list[str]:
    """The owner's next tasks: an outside job's title among them is no word of the owner's."""
    lines = list(file.status.next) if file.status is not None else []
    with _reading(project) as conn:
        for at, number in enumerate(file.next_jobs[:len(lines)] if conn is not None else ()):
            row = store.job(conn, number)  # type: ignore[arg-type]
            lines[at] += _outside_tag(_from_outside(row)) if row is not None else ''
    return lines


def _related(conn: store.Connection, row: Any) -> list[dict[str, Any]]:
    """Jobs closed done after this one was made, sharing RELATED_WORDS title words; `merged` closes are folds, not
    evidence. No created_at: none (cannot tell what came after, as _decisions)."""
    if not row['created_at']:
        return []
    mine = _words(row['title'])
    found = []
    for other in store.job_list(conn, None, True, row['created_at'], CLOSED_READ):
        if other['id'] != row['id'] and other['closed_how'] == 'done' and len(mine & _words(other['title'])) >= \
                RELATED_WORDS:
            found.append({'job': other['id'], 'title': _job_title(other), 'closedAt': other['closed_at'],
                          **_from_outside(other)})
    return found[:RELATED_MOST]


def _decisions(project: Path, env: Mapping[str, str], row: Any, cited_in: str) -> list[dict[str, Any]]:
    """Decisions decided after the job's day (same day = not newer), best first, at most DECISIONS_MOST; `cited` when
    the job's text, plan or own commit subjects name its path or slug. No created_at: none (cannot tell)."""
    if not row['created_at']:
        return []
    try:
        module = sessions_decisions._search_module(env)
        hits = module.find_decisions(project, row['title'], limit=DECISIONS_SEARCHED) if module is not None else []
    except KeyboardInterrupt:
        raise
    except BaseException:  # noqa: BLE001 - as go's lookup: a broken knowledge skill never stops the command
        return []
    found = []
    for hit in hits:
        line = str(hit.line)
        decided = DECIDED.search(line)
        if decided is None or decided.group(1) <= row['created_at'][:10]:
            continue
        path = line.split(' -- ', 1)[0]
        found.append({'path': path, 'decided': decided.group(1), 'line': line,
                      'cited': path in cited_in or Path(path).stem in cited_in})
    return found[:DECISIONS_MOST]


def _plan(project: Path, row: Any) -> Path | None:
    if not row['plan_file']:
        return None
    path = Path(row['plan_file'])
    return path if path.is_absolute() else project / path


def _plan_text(path: Path | None) -> str:
    try:
        return path.read_bytes()[:catch_git.PLAN_BYTES_MOST].decode('utf-8', 'replace') if path is not None else ''
    except OSError:
        return ''


def _lean(evidence: dict[str, Any]) -> tuple[str, str]:
    """(lean, --because hint): a hint only, never an action (design: Lean). done? first: its own landed commits are
    harder evidence than a newer decision or a similar close."""
    plan = evidence['plan']
    plan_done = plan is None or plan['total'] is None or plan['done'] == plan['total']
    ahead = any(branch['ahead'] != 0 for branch in evidence['branches'])
    if evidence['ownCommits'] and not ahead and plan_done and evidence['stage'] not in ('intake', 'spec', 'plan'):
        return 'done?', 'landed'
    if any(not decision['cited'] for decision in evidence['decisions']):
        return 'drop?', 'cancelled'
    if evidence['related']:
        return 'drop?', 'repeat'
    return 'continue', ''


def gather(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, number: int,
           outside: OutsideReader | None = None) -> dict[str, Any]:
    """Every field `catch-up j<id>` prints; a closed job: its close only. `outside`: a chat of another tool reads it,
    which owns no job here."""
    with _reading(caller.root) as conn:
        row = store.job(conn, number) if conn is not None else None
        if row is None:
            raise Refusal(f'There is no j{number} (sessions.py jobs --all lists them).')
        related = _related(conn, row) if row['closed_at'] is None and conn is not None else []
    evidence: dict[str, Any] = {'job': number, 'title': _job_title(row), 'owner': _owner(root, env, now, caller, row),
                                **_from_outside(row)}
    if row['closed_at'] is not None:
        return {**evidence, 'closed': {'how': row['closed_how'], 'at': row['closed_at']}}
    yours = False
    with contextlib.suppress(Refusal):
        yours = outside is None and owned_open(caller, number) is not None
    owner_file = load_session_files(caller.root).get(row['owner_id'])
    status = owner_file.status if owner_file is not None else None
    is_held = outside is not None and outside.is_private(row['text'] or '')  # whole: a name may run into the next line
    plan = _plan(caller.root, row)
    evidence.update({
        'closed': None, 'yours': yours, 'text': NOT_SHOWN if is_held else _first_line(row),
        'origin': row['origin'], 'stage': row['stage'], 'createdAt': row['created_at'] or '',
        'plan': None if not row['plan_file'] else {'file': row['plan_file'], 'done': row['plan_done'],
                                                    'total': row['plan_total']},
        'status': None if status is None or owner_file is None else {
            'doing': status.doing, 'next': _next_tasks(caller.root, owner_file), 'stuck': status.stuck},
        'related': related, 'git': ''})
    repo = catch_git.repo_of(caller.root)
    found = catch_git.GitEvidence()
    if repo is None:
        evidence['git'] = 'no git repository on a branch here: no commit evidence'
    else:
        found = catch_git.gather(repo, number, row['created_at'] or '', plan,
                                 owner_file.cwd if owner_file is not None else '', evidence['owner'], now.timestamp(),
                                 caller.root)
    evidence.update({
        'ownCommits': [{'sha': sha, 'subject': subject} for sha, subject in found.own],
        'paths': found.paths, 'pathsFrom': found.paths_from, 'sinceThen': found.since,
        'pathsCapped': found.paths_searched < len(found.paths),
        'branches': [{'name': branch.name, 'ahead': branch.ahead, 'behind': branch.behind,
                      'conflicts': branch.conflicts, 'sharedBy': branch.shared_by} for branch in found.branches],
        'leftovers': [{'tree': tree.name, 'branch': tree.branch, 'verdict': worktrees._verdict(tree, now.timestamp())}
                      for tree in found.trees],
        'piTrees': found.pi_trees})
    cited_in = '\n'.join([row['text'] or '', _plan_text(plan), *(subject for _, subject in found.own)])
    evidence['decisions'] = _decisions(caller.root, env, row, cited_in)
    evidence['lean'], evidence['because'] = _lean(evidence)
    return evidence


def _branch_line(branch: dict[str, Any]) -> str:
    ahead = '?' if branch['ahead'] is None else branch['ahead']
    behind = '?' if branch['behind'] is None else branch['behind']
    conflicts = branch['conflicts']
    merge = ('merge-tree could not tell (git 2.38 or later needed)' if conflicts is None else
             'merges clean' if not conflicts else 'conflicts: ' + ', '.join(conflicts))
    shared = f"; {branch['sharedBy']}'s session branch, shared by its jobs" if branch['sharedBy'] else ''
    return f"  {branch['name']}: ahead {ahead}, behind {behind}, {merge}{shared}"


def text_of(evidence: dict[str, Any], can_drop: bool = True) -> list[str]:
    number = evidence['job']
    if evidence['closed'] is not None:
        return [f"j{number} closed {evidence['closed']['how']} {evidence['closed']['at']}: {evidence['title']}"
                + _outside_tag(evidence)]
    who = 'yours' if evidence['yours'] else f"owner {evidence['owner']} ({'not yours: no drop' if can_drop else 'read only from here'})"
    plan = evidence['plan']
    is_external = 'fromOutside' in evidence
    lines = [frame_external(evidence['fromOutside'], evidence['text'])] if is_external else []
    lines += [f"j{number} {evidence['title']}{_outside_tag(evidence)} -- {who}",
             f"  stage {evidence['stage']}, origin {evidence['origin']}, created {evidence['createdAt'] or 'unknown'}"
             + (f", plan {plan['file']} {plan['done'] or 0}/{plan['total'] or '?'}" if plan else ', no plan')]
    if evidence['text'] and not is_external:
        lines.append(f"  text: {evidence['text']}")
    if evidence['status']:
        status = evidence['status']
        lines.append(f"  owner's status: doing {status['doing'] or '-'}; next {'; '.join(status['next']) or '-'}; "
                     f"stuck {status['stuck'] or '-'}")
    if evidence['git']:
        lines.append(f"  {evidence['git']}")
    own = evidence['ownCommits']
    lines.append(f'  own commits on the main branch: {len(own)}' + (':' if own else ' (none name the job)'))
    lines += [f"    {commit['sha'][:9]} {commit['subject']}" for commit in own[-catch_git.CATCH_UP_COMMITS_MOST:]]
    lines.append(f"  paths ({evidence['pathsFrom']}): " + (', '.join(evidence['paths'][:20]) or 'none found')
                 + (f" ... {len(evidence['paths']) - 20} more" if len(evidence['paths']) > 20 else ''))
    if evidence['pathsCapped']:
        lines.append('  (paths capped: since then searched only the first ones)')
    if evidence['sinceThen']:
        lines.append('  since then on the main branch, other jobs on these paths:')
        lines += [f'    {line}' for line in evidence['sinceThen']]
    for decision in evidence['decisions']:
        lines.append(f"  newer decision ({'cited' if decision['cited'] else 'not cited'}): {decision['line']}")
    for related in evidence['related']:
        lines.append(f"  related job closed done: j{related['job']} {related['title']}{_outside_tag(related)} "
                     f"({related['closedAt']})")
    if evidence['branches']:
        lines.append('  branches carrying it:')
        lines += [_branch_line(branch) for branch in evidence['branches']]
    lines += [f"  agent worktree {item['tree']} ({item['branch']}): {item['verdict']}" for item in evidence['leftovers']]
    lines += [f'  Pi role tree {line} (listed only)' for line in evidence['piTrees']]
    because = f" (job j{number} drop|done --because {evidence['because']}: a hint)" if evidence['because'] else ''
    lines.append(f"lean: {evidence['lean']}{because}")
    return lines


def _drop(root: Path, env: Mapping[str, str], now: datetime, number: int, why: str) -> int:
    reason = _line('--why', why)
    caller = _session_caller(root, env, writes=False)
    refuse_merged_tab(root, caller)  # run_job's check, read only: before any tree goes
    try:
        found = owned_open(caller, number)  # 1: read only, before any git step
    except Refusal:
        with _reading(caller.root) as conn:
            row = store.job(conn, number) if conn is not None else None
        if row is None or row['closed_at'] is not None:
            raise
        raise Refusal(NOT_YOURS.format(number=number, owner=_owner(root, env, now, caller, row))) from None
    if found['origin'] == 'external':  # 2
        raise Refusal(OUTSIDE.format(number=number))
    removed, kept, failed = _clean(caller.root, number, now.timestamp())  # 3
    if failed:  # 4: the job stays open; trees already removed were merged, clean and idle
        print(f'j{number} not dropped: its leftovers could not be judged or cleaned. Still open.')
        print('\n'.join([*(f'  removed {line}' for line in removed), *(f'  blocker: {line}' for line in failed)]))
        return 1
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = run_job(root, env, now, words=[f'j{number}', 'drop'], why=why)  # 5: owner check again inside
    print(said.getvalue(), end='')
    also = ALSO_CLOSED.findall(said.getvalue())
    print(f'Dropped j{number}: {reason}')  # 6
    print(f"  removed: {', '.join(removed) or 'nothing'}")
    print('  kept: ' + ('none' if not kept else ''))
    for line in kept:
        print(f'    {line}')
    if also:
        print(f"  also closed: {', '.join(f'j{other}' for other in also)}")
    return code


def _clean(project: Path, number: int, now: float) -> tuple[list[str], list[str], list[str]]:
    """The job's agent trees judged unnamed: removable ones (not locked) whose every commit beyond the main branch
    names this job alone, through clean_judged; the rest and every Pi tree kept. (removed lines, kept lines with
    verdicts, failures: any git failure before cleaning removes nothing.)"""
    repo, why = catch_git.repo_or_why(project)
    if repo is None:
        return [], [], [why]
    names, failed = catch_git.counted(repo, number)
    if failed:
        return [], [], failed
    try:
        trees = catch_git.agent_trees(repo, names, now)
    except Refusal as error:
        return [], [], [f'worktree scan: {error}']
    alone: dict[str, bool] = {}
    for tree in trees:
        only = catch_git.only_this_job(repo, tree.branch, number) if tree.branch else False
        if only is None:
            return [], [], [f'git log of {tree.branch} failed']
        alone[tree.name] = only
    going = [tree for tree in trees if alone[tree.name] and tree.removable(now) and not tree.named and not tree.locked]
    worktrees.clean_judged(repo.main, repo.into, going, now)
    removed = [tree.name for tree in going if tree.outcome.startswith('removed')]
    failed = [catch_git.tree_line(tree, now) for tree in going
              if 'failed' in tree.outcome or (not tree.outcome and any('failed' in why for why in tree.reasons))]
    kept = [catch_git.tree_line(tree, now) if alone[tree.name] or not tree.removable(now) else
            f'{tree.name} ({tree.branch}): names other jobs: kept' for tree in trees if tree.name not in removed]
    kept += [f'{line} (Pi role tree: never cleaned here)'
             for line in catch_git.pi_trees(repo, number, [repo.main, project])]
    return removed, kept, failed


def run_catch_up(root: Path, env: Mapping[str, str], now: datetime, handle: str, as_json: bool = False,
                 drop: bool = False, why: str | None = None) -> int:
    """`catch-up j<id> [--json]`: the evidence; `--drop --why LINE`: the drop (design: exact order)."""
    number = _number(handle)
    if drop or why is not None:
        if not drop or why is None or as_json:
            raise Refusal('catch-up j<id> --drop --why "<line>" drops a job; --why goes with --drop, --json without.')
        return _drop(root, env, now, number, why)
    outside = outside_reader(root, env)
    caller = find_caller(root, env, need_records=False) if outside is None else outside.caller
    if outside is None and not caller.set_up:
        raise Refusal(NOT_SET_UP)
    evidence = gather(root, env, now, caller, number, outside)
    if outside is not None:
        evidence = outside.evidence(evidence)
    if as_json and 'fromOutside' in evidence:
        evidence.pop('text', None)  # JSON has no frame to set outside text apart
    print(json.dumps(evidence, ensure_ascii=True) if as_json else '\n'.join(text_of(evidence, can_drop=outside is None)))
    return 0

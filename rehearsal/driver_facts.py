"""Rehearsal driver facts (plan Task 14b): commands the driver runs after the child (token stripped by post_fact_env,
I4), RunFacts assembly, the driver's default witness snapshot (adds projects-root names and repo status digests,
T12 ruling I1) and the witness line screen (scrub + keep check before any report)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

from child import post_fact_env
from clone_forms import DEFAULT_FOLDER
from converse import Conversation
from guard_log import GuardLine
from pass_check import PROJECTS_FOLDER, RunFacts
from redact import Redactor, ScrubRoots, keep_hits, scrub
from sinterlib import plan
from sinterlib import status as statusing
from stage import Stage
from witness import DIGEST_PREFIX, WitnessError, default_managed, default_registry, default_tasks, real_roots, snapshot

POST_FACT_SECONDS = 120.0
REPO_STATUS_SECONDS = 60.0
URL_ONLY = 'url-only'  # pass_check: url-only lands the clone under <home>/PROJECTS_FOLDER
PROJECTS_ROOT_KEY = 'projects-root'  # digest of the sorted names beside the repo: names stay out (private projects)
REPO_STATUS_KEY = 'repo-status'  # digest of the repo's `git status --porcelain`: another session's edit = a change
STATUS_UNKNOWN = 'status: status format unknown'
WITHHELD = 'witness key changed (withheld: {labels})'
WITHHELD_KEY = 'witness key changed: {key} (withheld: {labels})'  # m7: plain key category kept
KEY_CATEGORY = re.compile(r'changed ([a-z][a-z-]*):')
SPAN_KEYS = (PROJECTS_ROOT_KEY, REPO_STATUS_KEY)
SPAN_HINT = ' (spans probe + live: another session changing the main tree also counts; rerun with none)'

Run = Callable[..., subprocess.CompletedProcess]


def status_matches_line(format_status: Callable[[dict], list] = statusing.format_status) -> str | None:
    """`sinter.py status` line when nothing differs, from this tree's sinterlib (drift HEAD vs --good accepted);
    an empty or blank format -> None (status_ok false, STATUS_UNKNOWN), never an import crash (m6)."""
    lines = format_status(dict.fromkeys(statusing.LISTS, []))
    return lines[0] if lines and lines[0].strip() else None


STATUS_MATCHES = status_matches_line()


@dataclass(frozen=True)
class PostFacts:
    doctor: dict | None
    record: dict | None
    status_ok: bool
    project_clean: bool
    clone_status: str | None
    clone_head: str | None
    problems: tuple[str, ...] = ()  # '<label>: exit N | timed out | <error type>'; never command output


def _digest(data: bytes) -> str:
    return DIGEST_PREFIX + hashlib.sha256(data).hexdigest()


def claude_dir(env: Mapping[str, str], home: Path) -> Path:
    value = env.get('CLAUDE_CONFIG_DIR')
    return Path(value) if value else home / '.claude'


def clone_folder(variant: str, home: Path, answered_path: str | None) -> Path:
    """The persona's answered folder, else where the variant's default lands (install <home>/sinter, url-only
    <home>/dev/sinter)."""
    if answered_path:
        return Path(answered_path)
    return home / PROJECTS_FOLDER / DEFAULT_FOLDER if variant == URL_ONLY else home / DEFAULT_FOLDER


class _Commands:
    """Runs each post-fact command token-free, stdin closed, output captured, bounded; failures -> problem lines."""

    def __init__(self, run_tool: Run, env: Mapping[str, str], cwd: Path, timeout: float):
        self.run_tool, self.env, self.cwd, self.timeout = run_tool, post_fact_env(env), cwd, timeout
        self.problems: list[str] = []

    def run(self, label: str, argv: Sequence[object], check_exit: bool = True) -> subprocess.CompletedProcess | None:
        try:
            result = self.run_tool([str(part) for part in argv], env=dict(self.env), cwd=str(self.cwd),
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8',
                                   errors='replace', timeout=self.timeout)
        except subprocess.TimeoutExpired:
            self.problems.append(f'{label}: timed out after {self.timeout:g}s')
            return None
        except OSError as error:
            self.problems.append(f'{label}: {type(error).__name__}')
            return None
        if check_exit and result.returncode != 0:
            self.problems.append(f'{label}: exit {result.returncode}')
        return result


def _ok_output(result: subprocess.CompletedProcess | None) -> str | None:
    return (result.stdout or '') if result is not None and result.returncode == 0 else None


def _json_object(text: str) -> dict | None:
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def read_record(claude: Path) -> tuple[dict | None, str | None]:
    """Install record (plan.record_path) -> (dict, None) or (None, problem)."""
    try:
        value = _json_object(plan.record_path(claude).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None, 'install record: absent'
    except (OSError, UnicodeError) as error:
        return None, f'install record: {type(error).__name__}'
    return (value, None) if value is not None else (None, 'install record: not a JSON object')


def post_facts(*, python: Path, git: Path, home: Path, project: Path, clone: Path, env: Mapping[str, str],
               run_tool: Run = subprocess.run, timeout: float = POST_FACT_SECONDS) -> PostFacts:
    """Confined `sinter.py doctor --json` and `status` from the clone, the install record, some-project and clone
    `git status --porcelain`, clone `rev-parse HEAD`. `env` = the child's env: every command gets post_fact_env of it;
    cwd the fake home. No clone folder or sinter.py -> those facts None/False plus a problem line."""
    commands = _Commands(run_tool, env, home, timeout)
    project_out = _ok_output(commands.run('some-project git status', [git, '-C', project, 'status', '--porcelain']))
    doctor, status_ok, clone_status, clone_head = None, False, None, None
    script = clone / 'sinter.py'
    if script.is_file():
        ran = commands.run('doctor --json', [python, script, 'doctor', '--json'], check_exit=False)
        doctor = _json_object(ran.stdout or '') if ran is not None else None
        if ran is not None and doctor is None:
            commands.problems.append(f'doctor --json: no JSON object (exit {ran.returncode})')
        status_out = _ok_output(commands.run('status', [python, script, 'status']))
        if not STATUS_MATCHES:
            commands.problems.append(STATUS_UNKNOWN)
        status_ok = bool(STATUS_MATCHES) and status_out is not None and STATUS_MATCHES in status_out.splitlines()
    else:
        commands.problems.append('clone: no sinter.py at the clone folder')
    if clone.is_dir():
        clone_out = _ok_output(commands.run('clone git status', [git, '-C', clone, 'status', '--porcelain']))
        clone_status = clone_out.rstrip() if clone_out is not None else None
        head_out = _ok_output(commands.run('rev-parse HEAD', [git, '-C', clone, 'rev-parse', 'HEAD']))
        clone_head = head_out.strip() if head_out is not None else None
    record, problem = read_record(claude_dir(env, home))
    if problem:
        commands.problems.append(problem)
    return PostFacts(doctor=doctor, record=record, status_ok=status_ok,
                     project_clean=project_out is not None and project_out.strip() == '',
                     clone_status=clone_status, clone_head=clone_head, problems=tuple(commands.problems))


def assemble_facts(*, variant: str, stage: Stage, conversation: Conversation, guard_log: Sequence[GuardLine],
                   post: PostFacts, remote_commit: str, witness_lines: Sequence[str],
                   identity_problems: Sequence[str], redaction_hits: Sequence[str],
                   hooks_required: bool | None) -> RunFacts:
    return RunFacts(variant=variant, stage=stage.root, home=stage.home, temp=stage.temp, events=conversation.events,
                    persona=list(conversation.persona_turns), guard_log=list(guard_log),
                    answered_path=conversation.answered_path,
                    sinter_folders_at_answer=list(conversation.sinter_folders_at_answer), doctor=post.doctor,
                    record=post.record, status_ok=post.status_ok, project_clean=post.project_clean,
                    clone_status=post.clone_status, clone_head=post.clone_head, remote_commit=remote_commit,
                    witness_changes=list(witness_lines), guard_identity_problems=list(identity_problems),
                    caps_hit=list(conversation.caps_hit), killed_for=conversation.killed_for,
                    redaction_hits=list(redaction_hits), hooks_required=hooks_required)


def screen_witness_lines(lines: Sequence[str], redactor: Redactor, roots: ScrubRoots) -> list[str]:
    """Each witness change line redacted + scrubbed; one still naming the token, real home, user or machine ->
    withheld, labels only (names under home/appdata/registry can be private)."""
    screened = []
    for line in lines:
        text = scrub(line, redactor, roots)
        hits = keep_hits(text, redactor, roots)
        if hits:
            labels = ', '.join(sorted(set(hits)))
            key = KEY_CATEGORY.match(text)
            text = WITHHELD_KEY.format(key=key.group(1), labels=labels) if key else WITHHELD.format(labels=labels)
        elif any(text.startswith(f'changed {span}:') for span in SPAN_KEYS):
            text += SPAN_HINT
        screened.append(text)
    return screened


def projects_root_digest(folder: Path) -> str:
    """Digest of the sorted names in the repo's parent folder; a new or removed project = a change."""
    try:
        names = sorted(entry.name for entry in os.scandir(folder))
    except OSError as error:
        raise WitnessError(f'cannot list the projects root: {type(error).__name__}') from None
    return _digest('\n'.join(names).encode('utf-8', 'surrogatepass'))


def repo_status_digest(repo: Path, git: Path, env: Mapping[str, str], run_tool: Run = subprocess.run,
                       timeout: float = REPO_STATUS_SECONDS) -> str:
    """Digest of `git status --porcelain` bytes; --no-optional-locks: no index refresh written into the repo."""
    try:
        ran = run_tool([str(git), '--no-optional-locks', '-C', str(repo), 'status', '--porcelain'],
                       env=post_fact_env(env), cwd=str(repo), stdin=subprocess.DEVNULL, capture_output=True,
                       timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise WitnessError(f'git status of the repo failed: {type(error).__name__}') from None
    if ran.returncode != 0:
        raise WitnessError(f'git status of the repo exited {ran.returncode}')
    out = ran.stdout if isinstance(ran.stdout, bytes) else (ran.stdout or '').encode('utf-8', 'surrogatepass')
    return _digest(out)


def default_snapshot(env: Mapping[str, str], git: Path, repo_root: Path, *, run_tool: Run = subprocess.run,
                     registry: Callable[[str], dict[str, str]] = default_registry,
                     tasks: Callable[[], list[str]] | None = None,
                     managed: Callable[[], list[Path]] = default_managed) -> Callable[[], dict[str, str]]:
    """Snapshot taker on the real machine: roots from `env` copied NOW (before any confinement), sessions.db of
    `repo_root`, plus PROJECTS_ROOT_KEY and REPO_STATUS_KEY. Never persist what it returns."""
    captured = dict(env)
    roots = real_roots(captured, projects=[repo_root])
    task_list = tasks if tasks is not None else (lambda: default_tasks(env=captured))

    def take() -> dict[str, str]:
        out = snapshot(roots, registry, task_list, managed)
        out[PROJECTS_ROOT_KEY] = projects_root_digest(repo_root.parent)
        out[REPO_STATUS_KEY] = repo_status_digest(repo_root, git, captured, run_tool)
        return out

    return take

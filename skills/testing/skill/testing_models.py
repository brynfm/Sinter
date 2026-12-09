"""`testing.py models`: the model each subagent of a session ran on, beside the one asked for. Read-only.
- Asked for: the agent's `agent-<id>.meta.json` `model` (what the call named; with `modelNotNamed` or
  `launchedWithDefaults` its type's default, marked `(default)`), else the parent session's Agent call (`tool_use`
  input `model`, matched through the launch result's `agentId`). Neither -> `?`, what ran only.
- Ran: `message.model` of the agent transcript's lines, `<synthetic>` (error stand-ins) aside.
- Same: an alias matches its family's ids (`opus`, `opus[1m]` -> `claude-opus-*`); an id matches itself or a dated
  form. `inherit` or nothing named -> no verdict.
- Session: `<config>/projects/<key>/<session>.jsonl`, key = the project folder's path with every character but
  A-Z, a-z, 0-9 as `-` (tried for the working folder, its repo, the main repo; case-blind). Default: the newest.
Limits: a key Claude Code shortened (very long paths) is not found: pass `--project`."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

SYNTHETIC = '<synthetic>'
MODEL_FIRST = re.compile(rb'"message":\s*\{\s*"model":\s*"([^"\\]+)"')  # the transcript's own key order: fast path
OPTION_SUFFIX = re.compile(r'\[[^\]]*\]$')  # `opus[1m]`
NO_VERDICT = frozenset({'', 'inherit', 'default'})
AGENT_TOOLS = ('Agent', 'Task')


@dataclass
class Subagent:
    agent: str
    requested: str | None
    by_default: bool
    ran: list[str]
    description: str
    written: float  # its files' last write

    @property
    def verdict(self) -> str:
        if not self.ran:
            return 'no reply'
        verdicts = [same(self.requested, model) for model in self.ran]
        if any(verdict is None for verdict in verdicts):
            return '?'
        return 'ok' if all(verdicts) else 'DIFFERS'


def _testing() -> Any:
    import testing  # noqa: PLC0415 - testing.py registers itself under this name: no second copy, no import cycle
    return testing


def project_key(path: Path | str) -> str:
    return re.sub(r'[^A-Za-z0-9]', '-', str(path))


def same(requested: str | None, ran: str) -> bool | None:
    """Whether the model that ran is the one asked for; None when nothing definite was asked."""
    want = OPTION_SUFFIX.sub('', (requested or '').strip()).lower()
    if want in NO_VERDICT:
        return None
    ran = ran.lower()
    if want.startswith('claude-'):
        return ran == want or ran.startswith(want + '-')
    return ran == want or ran.startswith(f'claude-{want}-')


def project_folder(config: Path, starts: Sequence[Path]) -> Path | None:
    projects = config / 'projects'
    if not projects.is_dir():
        return None
    folders = {entry.name.lower(): entry for entry in projects.iterdir() if entry.is_dir()}
    for start in starts:
        folder = folders.get(project_key(start).lower())
        if folder is not None:
            return folder
    return None


def session_of(folder: Path, wanted: str | None) -> str | None:
    """The named session (whole id or a unique start), else the newest one."""
    transcripts = sorted(folder.glob('*.jsonl'), key=lambda path: path.stat().st_mtime)
    if wanted is None:
        return transcripts[-1].stem if transcripts else None
    matches = [path.stem for path in transcripts if path.stem == wanted] or \
              [path.stem for path in transcripts if path.stem.startswith(wanted)]
    return matches[0] if len(matches) == 1 else None


def _parsed_model(line: bytes) -> str | None:
    try:
        record = json.loads(line)
    except ValueError:
        return None
    message = record.get('message') if isinstance(record, dict) else None
    if not isinstance(message, dict) or message.get('role') != 'assistant':
        return None
    model = message.get('model')
    return model if isinstance(model, str) else None


def models_ran(transcript: Path) -> list[str]:
    seen: list[str] = []
    with transcript.open('rb') as handle:
        for line in handle:
            if b'"model"' not in line:
                continue
            match = MODEL_FIRST.search(line)
            model = match.group(1).decode('utf-8', 'replace') if match else _parsed_model(line)
            if model and model != SYNTHETIC and model not in seen:
                seen.append(model)
    return seen


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def parent_requests(transcript: Path, agents: set[str], known_calls: dict[str, str]) -> dict[str, str]:
    """{agent id: model its Agent call named}, from the parent session's transcript. known_calls: agent -> tool_use
    id already known (meta files); the rest are found through each launch result's `agentId`."""
    calls: dict[str, str] = {}
    launched = dict(known_calls)
    if not transcript.is_file():
        return {}
    with transcript.open('rb') as handle:
        for line in handle:
            is_call = b'tool_use' in line and any(name.encode() in line for name in AGENT_TOOLS)
            is_launch = b'toolUseResult' in line and b'agentId' in line
            if not (is_call or is_launch):
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            message = record.get('message') if isinstance(record, dict) else None
            content = message.get('content') if isinstance(message, dict) else None
            blocks = [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
            for block in blocks:
                if block.get('type') == 'tool_use' and block.get('name') in AGENT_TOOLS:
                    model = (block.get('input') or {}).get('model')
                    if isinstance(model, str):
                        calls[str(block.get('id'))] = model
            result = record.get('toolUseResult')
            agent = result.get('agentId') if isinstance(result, dict) else None
            if agent in agents and agent not in launched:
                ids = [block.get('tool_use_id') for block in blocks if block.get('type') == 'tool_result']
                if ids:
                    launched[agent] = str(ids[0])
    return {agent: calls[call] for agent, call in launched.items() if call in calls}


def subagents(folder: Path, session: str, last: int | None = None) -> list[Subagent]:
    """The session's subagents, oldest first by their files' last write; `last`: only the newest N (read only
    those: a long session holds a thousand transcripts)."""
    root = folder / session / 'subagents'
    if not root.is_dir():
        return []
    stamps: dict[str, float] = {}
    for path in root.glob('agent-*'):
        agent = path.name[len('agent-'):].split('.', 1)[0]
        stamps[agent] = max(stamps.get(agent, 0.0), path.stat().st_mtime)
    ids = sorted(stamps, key=lambda agent: (stamps[agent], agent))
    if last is not None:
        ids = ids[-last:] if last > 0 else []
    found: list[Subagent] = []
    for agent in ids:
        transcript = root / f'agent-{agent}.jsonl'
        meta = _read_json(root / f'agent-{agent}.meta.json')
        requested = meta.get('model') if isinstance(meta.get('model'), str) else None
        by_default = bool(meta.get('modelNotNamed') or meta.get('launchedWithDefaults'))
        ran = models_ran(transcript) if transcript.is_file() else []
        found.append(Subagent(agent, requested, by_default, ran, str(meta.get('description') or ''), stamps[agent]))
    unknown = {item.agent for item in found if item.requested is None}
    if unknown:
        known_calls = {}
        for agent in unknown:
            call = _read_json(root / f'agent-{agent}.meta.json').get('toolUseId')
            if isinstance(call, str):
                known_calls[agent] = call
        asked = parent_requests(folder / f'{session}.jsonl', unknown, known_calls)
        for item in found:
            item.requested = item.requested or asked.get(item.agent)
    return sorted(found, key=lambda item: item.written)


def _starts() -> list[Path]:
    testing = _testing()
    starts = [Path.cwd()]
    root = testing.repo_root(Path.cwd())
    if root is not None:
        starts += [root, testing.main_root(root)]
    return [*starts, *(Path(os.path.realpath(start)) for start in starts)]


def add_parser(commands: Any) -> None:
    models = commands.add_parser('models', help="each subagent's model asked for vs the model its transcript ran; "
                                 'exit 1 when one differs')
    models.add_argument('session', nargs='?', metavar='SESSION', help='session id or its start (default: the newest)')
    models.add_argument('--project', metavar='DIR', help='the folder the session ran in (default: this repo)')
    models.add_argument('--last', type=int, metavar='N', help='only the N subagents written last')


def command(args: argparse.Namespace) -> int:
    config = _testing().config_root(os.environ)
    starts = [Path(args.project)] if args.project else _starts()
    folder = project_folder(config, starts)
    if folder is None:
        print(f'models: no project folder for {starts[0]} under {config / "projects"}', file=sys.stderr)
        return 2
    session = session_of(folder, args.session)
    if session is None:
        print(f'models: no session {args.session or ""} in {folder} (or more than one starts so)', file=sys.stderr)
        return 2
    found = subagents(folder, session, args.last)
    print(f'models: session {session}: {len(found)} subagents')
    for item in found:
        asked = (item.requested or '?') + (' (default)' if item.by_default else '')
        print(f'{item.agent}  {asked}  {",".join(item.ran) or "-"}  {item.verdict}  {item.description[:60]}'.rstrip())
    return 1 if any(item.verdict == 'DIFFERS' for item in found) else 0

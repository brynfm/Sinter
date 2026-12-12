"""Offline placement preview. No discovery, scheduling, authority or state changes.

Supply a Local snapshot independently of the candidate. Only a trusted local adapter
can establish membership, confirm a checkout and attest a current binding. The demo
accepts two literal JSON objects for synthetic data only. See test_placement.py.
"""
from __future__ import annotations

import argparse
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

# j325 R8 spelling only. Never mint an ID or infer membership from a Git root or marker.
PROJECT_ID = re.compile(r'git:(?:[0-9a-f]{40}|[0-9a-f]{64})|marker:[0-9a-f]{32}')
CONVERSATION = re.compile(r'[0-9A-Za-z-]{1,64}')  # sessions_base.SESSION_ID
SYSTEMS = ('windows', 'linux', 'macos')
TOOLS = ('cmake', 'ninja', 'msbuild', 'dotnet', 'cargo', 'python', 'node')


@dataclass(frozen=True)
class Binding:
    """Current sessions row plus its local attachment. Advance generation on every rebind."""
    project_id: str
    logical_id: int
    id: int
    conversation_id: str
    harness: str
    host: str
    checkout: str
    generation: int


@dataclass(frozen=True)
class Local:
    """One confirmed project checkout and local member. None means absent or unconfirmed.

    (project_id, member) identifies the logical session. Start with its original sessions.id
    and retain it on a trusted handover even when the current sessions.id changes.
    """
    project_id: str
    checkout: str
    host: str
    member: int | None
    current: Binding | None
    capabilities: dict[str, object]
    free_slots: int


@dataclass(frozen=True)
class Preview:
    fits: bool
    reason: str


def _positive(value: object) -> bool:
    return type(value) is int and value > 0


def _unknown(values: object, *, host: bool) -> str:
    if not isinstance(values, dict) or not values:
        return 'missing capabilities' if host else 'missing requirements'
    if values.keys() - {'os', 'gpu', 'tools'}:
        return 'unknown capability'
    if (host or 'os' in values) and values.get('os') not in SYSTEMS:
        return 'missing or unknown OS'
    if (host or 'gpu' in values) and type(values.get('gpu')) is not bool:
        return 'missing or unknown GPU availability'
    tools = values.get('tools', None if host else [])
    if not isinstance(tools, list) or any(tool not in TOOLS for tool in tools):
        return 'missing or unknown build tools'
    return ''


def preview(local: Local, job: Mapping[str, object]) -> Preview:
    """Compare a projected sessions_store job row to independent local facts.

    jobs.project is a workstream number within the database. The enclosing project_id,
    logical_id and expected generation travel with the candidate, never as proof.
    """
    if not isinstance(local.project_id, str) or not PROJECT_ID.fullmatch(local.project_id):
        return Preview(False, 'Unrecognised local project ID')
    if not _positive(local.member):
        return Preview(False, 'No confirmed local project membership')
    if job.get('project_id') != local.project_id:
        return Preview(False, 'Job belongs to a different or unknown project')
    if not _positive(job.get('logical_id')) or job['logical_id'] != local.member:
        return Preview(False, 'Job is for a different or unknown logical session')
    bound = local.current
    if bound is None:
        return Preview(False, 'No confirmed current binding')
    if (bound.project_id != local.project_id or not _positive(bound.logical_id)
            or bound.logical_id != local.member):
        return Preview(False, 'Binding is for a different project or session')
    if not isinstance(local.host, str) or not local.host.strip() or bound.host != local.host:
        return Preview(False, 'Binding is not on the confirmed local host')
    if not isinstance(local.checkout, str) or not local.checkout.strip() or bound.checkout != local.checkout:
        return Preview(False, 'Binding is not at the confirmed checkout')
    if not isinstance(bound.conversation_id, str) or not CONVERSATION.fullmatch(bound.conversation_id):
        return Preview(False, 'Invalid runtime conversation')
    prefix = {'pi': 'pi-', 'antigravity': 'ag-', 'claude': '', 'codex': ''}
    if not isinstance(bound.harness, str) or bound.harness not in prefix:
        return Preview(False, 'Unknown harness')
    expected = next((p for p in ('pi-', 'ag-') if bound.conversation_id.startswith(p)), '')
    if prefix[bound.harness] != expected or bound.conversation_id == expected:
        return Preview(False, 'Harness and conversation disagree')
    if (not _positive(bound.generation) or not _positive(job.get('generation'))
            or job['generation'] != bound.generation or not _positive(bound.id)
            or not _positive(job.get('owner')) or job['owner'] != bound.id
            or job.get('owner_id') != bound.conversation_id):
        return Preview(False, 'Stale or missing binding generation, owner row or conversation')
    if not _positive(job.get('id')):
        return Preview(False, 'Invalid job ID')
    if 'closed_at' not in job or 'set_aside' not in job:
        return Preview(False, 'Unknown job state. Provide both closed_at and set_aside')
    if job['closed_at'] is not None or job['set_aside'] is not None:
        return Preview(False, 'Job is closed or set aside')
    if not _positive(local.free_slots):
        return Preview(False, 'No confirmed free local slot')
    needs = job.get('requires')
    for label, problem in [('Local host', _unknown(local.capabilities, host=True)),
                           ('Job', _unknown(needs, host=False))]:
        if problem:
            return Preview(False, f'{label} has {problem}')
    assert isinstance(needs, dict)
    tools = local.capabilities['tools']
    assert isinstance(tools, list)
    if 'os' in needs and needs['os'] != local.capabilities['os']:
        return Preview(False, f"Needs {needs['os']}, local OS is {local.capabilities['os']}")
    if needs.get('gpu') and not local.capabilities['gpu']:
        return Preview(False, 'Needs an available GPU')
    missing = sorted(set(needs.get('tools', [])) - set(tools))
    if missing:
        return Preview(False, 'Missing local tools: ' + ', '.join(missing))
    slots = 'slot' if local.free_slots == 1 else 'slots'
    return Preview(True, f"j{job['id']} fits locally with {bound.harness} on {local.capabilities['os']}, "
                   f"binding {bound.generation} current, requirements met, {local.free_slots} {slots} free. "
                   "Placement only. No execution permission granted.")


def main() -> int:
    parser = argparse.ArgumentParser(description='Synthetic local placement demo only. No job is started.')
    parser.add_argument('--local', required=True, help='Literal JSON for Local including current Binding')
    parser.add_argument('--job', required=True, help='Literal JSON for the candidate job and requirements')
    args = parser.parse_args()
    try:
        facts = json.loads(args.local)
        job = json.loads(args.job)
        if not isinstance(facts, dict) or not isinstance(job, dict):
            raise ValueError
        if facts.get('current') is not None:
            facts['current'] = Binding(**facts['current'])
        local = Local(**facts)
    except (ValueError, TypeError, RecursionError):
        parser.error('Expected separate synthetic local and job objects with complete local fields')
    result = preview(local, job)
    print('Preview only.', 'Match.' if result.fits else 'No match.', result.reason)
    return 0 if result.fits else 1


if __name__ == '__main__':
    raise SystemExit(main())

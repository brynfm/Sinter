"""Synthetic snapshots only. Run pytest -s -k demo here to see the CLI inputs and decisions."""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import pytest

import sessions_placement as placement
from sessions_placement import Binding, Local, preview

RIDGE = 'git:' + 'a' * 40
OTHER = 'marker:' + 'b' * 32
TREE = 'C:/build/Ridge'
ROW = Binding(RIDGE, 7, 7, '1a95c77a-2aa4-44c5-ad0d-9e2a28694636', 'claude', 'win32:bench', TREE, 1)


def local() -> Local:
    return Local(RIDGE, TREE, ROW.host, 7, ROW, {'os': 'windows', 'gpu': True, 'tools': ['cmake', 'ninja']}, 1)


def job(**changes: object) -> dict[str, object]:
    # sessions_store._JOB_SELECT projection, plus scope, expected binding generation and requirements.
    return dict(id=42, owner=7, owner_id=ROW.conversation_id, owner_name='build', title='Build example',
                project=3, stage='build', current=0, closed_at=None, set_aside=None, project_id=RIDGE, logical_id=7,
                generation=1, requires={'os': 'windows', 'gpu': True, 'tools': ['cmake']}) | changes


def test_same_named_projects_same_role_and_row_numbers_do_not_share_membership() -> None:
    tree = 'D:/other/Ridge'
    other = replace(local(), project_id=OTHER, checkout=tree, current=replace(ROW, project_id=OTHER, checkout=tree))
    assert preview(local(), job()).fits
    assert preview(other, job(project_id=OTHER)).fits
    assert not preview(other, job()).fits
    assert not preview(local(), job(project_id=OTHER)).fits
    assert not preview(replace(other, current=ROW), job(project_id=OTHER)).fits
    assert not preview(local(), job(logical_id=8)).fits
    assert preview(local(), job(project=99, owner_name='another display name')).fits


def test_move_needs_a_confirmed_checkout_even_with_the_same_git_history() -> None:
    moved = replace(ROW, checkout='D:/moved/Ridge', generation=2)
    assert not preview(replace(local(), current=moved), job(generation=2)).fits
    confirmed = replace(local(), checkout=moved.checkout, current=moved)
    assert preview(confirmed, job(generation=2)).fits
    assert not preview(confirmed, job()).fits
    assert not preview(replace(confirmed, current=ROW), job()).fits


def test_harness_handover_keeps_logical_session_and_rejects_stale_claims() -> None:
    new = replace(ROW, harness='pi', conversation_id='pi-abc', id=23, generation=2)
    current = replace(local(), current=new)
    fresh = job(generation=2, owner=23, owner_id='pi-abc')
    assert preview(current, fresh).fits and current.member == ROW.logical_id
    assert not preview(current, job()).fits
    old_fields: list[dict[str, object]] = [{'owner': 7}, {'owner_id': ROW.conversation_id},
                                           {'logical_id': 23}, {'generation': 1}]
    for stale in old_fields:
        assert not preview(current, fresh | stale).fits
    # Switch back to the original conversation. A replay still carries the old generation.
    back = replace(local(), current=replace(ROW, generation=3))
    assert not preview(back, job()).fits
    assert preview(back, job(generation=3)).fits


def test_host_change_needs_independent_local_confirmation_and_free_capacity() -> None:
    moved = replace(ROW, host='win32:second', generation=2)
    assert not preview(replace(local(), current=moved), job(generation=2)).fits
    assert preview(replace(local(), current=moved, host=moved.host), job(generation=2)).fits
    assert not preview(replace(local(), free_slots=0), job(free_slots=2)).fits


def test_job_cannot_supply_membership_binding_or_capabilities() -> None:
    forged = job(member=7, current=asdict(ROW), host=ROW.host, checkout=TREE, capabilities=local().capabilities,
                 approved=True)
    for context in [replace(local(), member=None), replace(local(), current=None),
                    replace(local(), capabilities={}), replace(local(), current=replace(ROW, logical_id=8))]:
        assert not preview(context, forged).fits


@pytest.mark.parametrize('change', [
    {'project_id': 'Ridge'}, {'project_id': 'git:'}, {'id': True}, {'owner': 7.0}, {'logical_id': '7'},
    {'generation': True}, {'closed_at': '2026-12-12'}, {'set_aside': 'later'}, {'owner_id': ''},
])
def test_bad_or_inactive_job(change: dict[str, object]) -> None:
    assert not preview(local(), job(**change)).fits


@pytest.mark.parametrize('missing', [('closed_at',), ('set_aside',), ('closed_at', 'set_aside')])
def test_unknown_job_state_is_not_open(missing: tuple[str, ...]) -> None:
    candidate = job()
    for key in missing:
        del candidate[key]
    result = preview(local(), candidate)
    assert not result.fits and 'Unknown job state' in result.reason


def test_pending_job_can_fit_without_being_current_or_cleared() -> None:
    result = preview(local(), job(stage='intake', current=0, cleared_at=None, next_rank=1))
    assert result.fits and 'No execution permission' in result.reason
    assert 'active' not in result.reason and 'cleared' not in result.reason


@pytest.mark.parametrize('binding', [
    replace(ROW, harness='unknown'), replace(ROW, harness='pi'), replace(ROW, conversation_id='ag-other'),
    replace(ROW, conversation_id=''), replace(ROW, host=''), replace(ROW, generation=0), replace(ROW, checkout=''),
])
def test_unusable_binding(binding: Binding) -> None:
    assert not preview(replace(local(), current=binding), job()).fits


@pytest.mark.parametrize('requirements, reason', [
    (None, 'missing'), ({}, 'missing'), ({'os': 'linux'}, 'linux'), ({'os': 'other'}, 'unknown OS'),
    ({'gpu': 'yes'}, 'unknown GPU'), ({'tools': 'cmake'}, 'build tools'), ({'tools': ['invented']}, 'build tools'),
    ({'tools': ['cmake', 'cargo', 'node']}, 'cargo, node'), ({'gup': True}, 'unknown capability'),
])
def test_requirements_fail_closed(requirements: object, reason: str) -> None:
    result = preview(local(), job(requires=requirements))
    assert not result.fits and reason in result.reason


def test_missing_or_unknown_host_capabilities_and_gpu_availability() -> None:
    for key in local().capabilities:
        host = local()
        del host.capabilities[key]
        assert not preview(host, job()).fits
    invalid: list[dict[str, object]] = [{'gpu': 1}, {'os': 'other'}, {'tools': ['unknown']}, {'extra': 'feature'}]
    for changes in invalid:
        assert not preview(replace(local(), capabilities=local().capabilities | changes), job()).fits
    cpu = replace(local(), capabilities=local().capabilities | {'gpu': False})
    assert not preview(cpu, job(gpu=True)).fits
    assert preview(cpu, job(requires={'os': 'windows', 'gpu': False})).fits


def test_demo(tmp_path: Path) -> None:
    empty = tmp_path / 'empty'
    empty.mkdir()
    facts = json.dumps(asdict(local()))
    print('--local', facts)
    for candidate, code, reason in [(job(), 0, 'j42 fits locally'), (job(requires={'os': 'linux'}), 1, 'Needs linux'),
                                    (job(project_id=OTHER), 1, 'different or unknown project')]:
        payload = json.dumps(candidate)
        result = subprocess.run([sys.executable, '-B', placement.__file__, '--local', facts, '--job', payload],
                                capture_output=True, text=True, cwd=empty, timeout=10)
        print('--job', payload, '\n', result.stdout)
        assert result.returncode == code and reason in result.stdout and 'Preview only' in result.stdout
    assert not list(empty.iterdir())

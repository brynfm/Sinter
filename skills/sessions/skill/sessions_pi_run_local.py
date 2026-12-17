"""pi run on a local provider (j272 Task 6, spec D1, D2, D2b, D5): which entries are local; what local adds to the
refusals (the key outside the dispatcher's env, one run at once per on-demand provider); an always-on endpoint's check
(down -> exit 75 + stuck line the first time per job, a refusal the next); an on-demand server's lease (acquire before
the claim, moved to the runner after it, dropped at every end); the key in Pi's env only; the wake lines a release left.
Lock order (D2d): nothing here runs under start.lock (update_lease, drop_lease, acquire take server.lock); probes run
outside every lock. Outside sessions.py's _PARTS: sessions_pi and the runner import it lazily (it imports the server
parts, which come after them). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import sessions_busy
import sessions_pi_fingerprint as fingerprint
import sessions_pi_server
from sessions_base import Refusal, config_root, process_creation_time
from sessions_directory import find_caller
from sessions_gpu import GpuUnreachable, Waiter, freed_waiters, job_not_closed, job_open, root_key, wake_lines
from sessions_handover import run_status
from sessions_land_state import pid_view
from sessions_pi_local import LocalProvider, is_loopback, key_env_name, read_key
from sessions_pi_models import HOME_PROVIDER
from sessions_pi_server import (MODELS_ROUTE, Lease, MachineBusy, _get, acquire, drop_lease, reconcile_local,
                                served_ids, update_lease)
from sessions_pi_server_stop import server_file, woken_of
from sessions_pi_state import (ENDED_STATES, RUNS_FOLDER, RunView, _write_atomic, load_models, read_run, reconcile,
                               state_dir)

DOWN_SUFFIX = '.down'  # <localRoot>/servers/<provider>.down: the jobs an always-on endpoint was found down for (M3)

KEEP_UP_ON_DEMAND = '--keep-up keeps an on-demand local model server up: {model} runs on {provider}, which has none.'
AT_ONCE_PROVIDER = ('{provider} is an on-demand local provider: one run on it at once ({runs} runs on it now): wait '
                    'for it to end (pi status).')
DISPATCHER_KEY = ("{variable} is in this session's environment: a local provider's key goes to Pi's process only. "
                  'Unset it, then run again.')
ENDPOINT_DOWN = 'endpoint down; check the server or `pi local setup {provider}` ({url} did not answer {job} again).'
ENDPOINT_WAIT = ('The endpoint of {provider} ({url}) does not answer: a stuck line is set. Run again once the server is '
                 'up; down again for {job} refuses.')
STUCK_DOWN = 'pi run {job}: local endpoint {provider} down ({url})'
STUCK_BUSY = 'pi run {job}: {why}'
NO_STUCK = '(No stuck line set: {why})'
PROVIDER_GONE = 'The local provider {name} is gone from models.json: rerun pi local setup {name}.'
MARKER_HELD = ('The endpoint of {provider} answers, but its down marker {path} cannot be removed ({detail}): close '
               'what holds it, then run again.')
FINGERPRINT_UNWRITABLE = ("{provider}'s model fingerprint cannot be recorded ({detail}): the run is refused and its "
                          'server lease dropped. Close what holds the file, then run again.')
FINGERPRINT_UNWRITABLE_UP = ("{provider}'s model fingerprint cannot be recorded ({detail}): the run is refused. "
                             'Close what holds the file, then run again.')  # always-on: no lease to drop
MODELS_CHANGED = 'The model list changed while this run started (pi local setup or pi models set): run again.'
NOT_LEASED = ('Pi run {run} started, but its hold on the local model server of {provider} did not move to its runner '
              '({why}): asked the run to stop (pi status {run}).')


def provider_for(state: Path, model: str) -> LocalProvider | None:
    """The local provider of model entry `model`; None for an API entry, or a name not on the list (refused later)."""
    try:
        models = load_models(state)
    except Refusal:
        return None
    entry = models.entries.get(model)
    return models.local.get(entry.provider) if entry is not None else None


def needs_projects(provider: str, local: LocalProvider | None) -> bool:
    """D1: a project list for every provider but the home one; a local one only off this machine (not loopback)."""
    return not is_loopback(local.base_url) if local is not None else provider != HOME_PROVIDER


def local_refusals(env: Mapping[str, str], local: LocalProvider, live: list[RunView]) -> None:
    """What a local entry adds to _refusals: its key in the dispatcher's env refused (D1: Pi's process only); one run
    at once per on-demand provider, whichever entry it runs (D1)."""
    variable = key_env_name(local.name)
    if env.get(variable) or os.environ.get(variable):
        raise Refusal(DISPATCHER_KEY.format(variable=variable))
    if local.mode == 'on-demand':
        same = [view.run for view in live if view.record.get('provider') == local.name]
        if same:
            raise Refusal(AT_ONCE_PROVIDER.format(provider=local.name, runs=', '.join(same)))


def record_fields(local: LocalProvider) -> dict[str, Any]:
    """The run record's `local` field: which provider, which mode (the runner, the ends and the board read it)."""
    return {'local': {'provider': local.name, 'mode': local.mode}}


def same_local(fields: Mapping[str, Any], local: LocalProvider | None) -> None:
    """M7: the claim's model list against the one the run started from (its lease, or none, was taken by that):
    changed between (pi local setup, pi models set) -> Refusal."""
    if fields.get('local') != (record_fields(local)['local'] if local is not None else None):
        raise Refusal(MODELS_CHANGED)


def run_lease(project: Path, session: str, job: str, keep_up: bool) -> Lease:
    """The dispatching pi run's lease (D2): this process's pid + start until update_lease moves it to the runner.
    `session` = the run record's dispatcher id, the id space caller_ids / stopper_ids compare (T5-N5)."""
    pid = os.getpid()
    return Lease(run='', pid=pid, start=process_creation_time(pid), view=pid_view(), keep_up=keep_up, session=session,
                 root=str(project), job=job)


def lease_key(project: str | os.PathLike[str], job: str) -> tuple[str, str]:
    return root_key(project), job


def project_of(root: Path, env: Mapping[str, str]) -> Path:
    """The caller's project (wake lines name a same-project waiter by it); the config root outside one."""
    try:
        return find_caller(root, env, need_records=False).root
    except Refusal:
        return root


def _wake(waiters: Iterable[Waiter], project: str | os.PathLike[str]) -> None:
    for line in wake_lines(list(dict.fromkeys(waiters)), project):
        print(line)


def _stuck(env: Mapping[str, str], now: datetime, job: str, text: str) -> None:
    """D2b: the session's stuck line `--on blocked` (the existing status path), tied to the job. run_status's root
    is the Claude config folder (sessions/*.json find the session), as sessions.py passes it."""
    try:
        run_status(config_root(env), env, now, None, None, text, 'blocked', job=job)
    except Refusal as refusal:
        print(NO_STUCK.format(why=refusal))


# -- before the claim (outside start.lock) ----------------------------------------------------------------------------


def bring_up(env: Mapping[str, str], now: datetime, local: LocalProvider, lease: Lease) -> int | None:
    """Spec D2 steps 2-4 (on-demand) or the endpoint check (always-on), outside every lock, each then the model
    fingerprint (T18). None: go on to the claim. sessions_busy.MACHINE_BUSY: a wait, its stuck line set. Refusal:
    refused, the wake lines of what it freed printed; a fingerprint refusal drops the lease just taken."""
    project = Path(lease.root)
    if local.mode == 'always-on':
        return _endpoint(env, now, local, lease)
    try:
        acquire(env, local, lease, 'run', now, job_open)
    except MachineBusy as busy:
        _wake(woken_of(busy), project)
        print(busy)
        _stuck(env, now, lease.job, STUCK_BUSY.format(job=lease.job, why=busy))
        return sessions_busy.MACHINE_BUSY
    except GpuUnreachable as error:  # Rev 2: an on-demand run never starts a server it cannot record
        raise Refusal(str(error)) from None
    except Refusal as refusal:
        _wake(woken_of(refusal), project)
        raise
    try:
        fingerprint.at_verify(state_dir(env), local, read_key(local, env), sessions_pi_server.HTTP_GET, now)
    except (Refusal, OSError) as error:  # an unwritable record too: never a leaked lease or a traceback
        release(env, now, local.name, project, lease.job, project, whole=True)
        if isinstance(error, Refusal):
            raise
        raise Refusal(FINGERPRINT_UNWRITABLE.format(provider=local.name, detail=error)) from None
    return None


def _down_jobs(path: Path) -> list[Any]:
    try:
        found = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return found if isinstance(found, list) else []


def _clear_marker(marker: Path, provider: str) -> None:
    try:
        marker.unlink()
    except FileNotFoundError:
        pass
    except OSError as error:  # Windows: a reader holds it
        raise Refusal(MARKER_HELD.format(provider=provider, path=marker, detail=error.strerror or error)) from None


def _endpoint(env: Mapping[str, str], now: datetime, local: LocalProvider, lease: Lease) -> int | None:
    """D1 always-on: never started or stopped here. Up (the models route answers 200 with the key; keyless: none sent,
    R26) -> its down marker
    removed, then the fingerprint flow (T18: a moved alias followed). Down -> exit 75 + stuck line (no waiter: no
    release event exists, D2b), this job added to the marker; down again while the marker names this job -> Refusal
    (M3: one 75 per job, whichever ran between)."""
    marker, key = server_file(env, local.name, DOWN_SUFFIX), read_key(local, env)
    status, body = _get(local.base_url.rstrip('/') + MODELS_ROUTE, key)
    if status == 200:
        _clear_marker(marker, local.name)
        try:
            fingerprint.at_health(state_dir(env), local, key, served_ids(body), sessions_pi_server.HTTP_GET, now)
        except OSError as error:  # an unwritable record: a refusal, never a traceback
            raise Refusal(FINGERPRINT_UNWRITABLE_UP.format(provider=local.name, detail=error)) from None
        return None
    mine, found = {'root': root_key(lease.root), 'job': lease.job}, _down_jobs(marker)
    if mine in found:
        raise Refusal(ENDPOINT_DOWN.format(provider=local.name, url=local.base_url, job=lease.job))
    marker.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(marker, json.dumps(found + [mine]))
    print(ENDPOINT_WAIT.format(provider=local.name, url=local.base_url, job=lease.job))
    _stuck(env, now, lease.job, STUCK_DOWN.format(job=lease.job, provider=local.name, url=local.base_url))
    return sessions_busy.MACHINE_BUSY


# -- after the claim (outside start.lock) -----------------------------------------------------------------------------


def hand_to_runner(env: Mapping[str, str], now: datetime, local: LocalProvider, lease: Lease, view: RunView,
                   state: Path) -> int | None:
    """Rev 2.1: the lease moves from this pi run to the runner (its pid + start). When it cannot (the server stopped
    meanwhile, server.lock busy past its wait), the run is asked to stop: a lease left on this process would end when
    it exits. None: moved; 1: not. M4: the runner ended the run first (and dropped the lease): its summary, its code."""
    if local.mode != 'on-demand':
        return None
    record = view.record
    try:
        update_lease(env, local.name, lease_key(lease.root, lease.job), view.run, int(record['runnerPid']),
                     record.get('runnerStart'), now)
    except (Refusal, KeyError, TypeError, ValueError) as error:
        ended = read_run(state, view.run)
        if ended is not None and ended.record.get('state') in ENDED_STATES:
            from sessions_pi import summary  # lazy: the caller's module, loaded
            print(summary(ended))
            return 0 if ended.record.get('state') == 'done' else 1
        (state / RUNS_FOLDER / f'{view.run}.stop').write_text('', encoding='utf-8')
        print(NOT_LEASED.format(run=view.run, provider=local.name, why=error))
        return 1
    return None


def release(env: Mapping[str, str], now: datetime, provider: str, project: str | os.PathLike[str], job: str,
            wake_to: str | os.PathLike[str] | None, whole: bool = False) -> list[Waiter]:
    """A run on an on-demand provider ended, or never started (`whole`: its keep-up part goes too, M2): its lease
    dropped (a run-started server with no live lease left stops). The waiters freed are printed to `wake_to`'s output
    when the end has a caller (R2). The GPU record unreachable (M9): said, [] returned."""
    try:
        woken = drop_lease(env, provider, lease_key(project, job), now, job_not_closed, whole)
    except GpuUnreachable as error:
        print(error)
        return []
    if wake_to is not None:
        _wake(woken, wake_to)
    return woken


def _on_demand(record: Mapping[str, Any]) -> str | None:
    local = record.get('local')
    if not isinstance(local, dict) or local.get('mode') != 'on-demand' or not isinstance(local.get('provider'), str):
        return None
    return local['provider']


def run_ended(env: Mapping[str, str], now: datetime, record: Mapping[str, Any]) -> list[Waiter]:
    """An ended run's record (pi stop --force, the runner's end): its lease dropped when it ran on-demand."""
    provider = _on_demand(record)
    if provider is None:
        return []
    return release(env, now, provider, str(record.get('project') or ''), str(record.get('job') or ''), None)


def runner_ended(record: Mapping[str, Any]) -> None:
    """The runner's own end (R2): its lease dropped; the waiters freed stay in gpu.json's freed list (no caller to
    tell): the dispatcher's wait, pi status, go and the board show them. Never fails the run's end."""
    with contextlib.suppress(Exception):
        run_ended(os.environ, datetime.now(timezone.utc), record)


def settle(project: str | os.PathLike[str], env: Mapping[str, str], now: datetime,
           woken: Iterable[Waiter] = (), state: Path | None = None) -> None:
    """D2c in a pi verb (pi status, pi stop, the dispatcher's wait): dead leases dropped and orphans stopped
    (reconcile_local), then one wake line per waiter a release freed (R2: freed ones stay until their next go).
    `state` (M5): the runs reconciled first, so a runner gone outside Sinter no longer keeps its lease live."""
    if state is not None:
        with contextlib.suppress(Refusal):
            reconcile(state, now)
    found = list(woken)
    with contextlib.suppress(Refusal, GpuUnreachable):
        found += reconcile_local(env, now, job_not_closed)
    with contextlib.suppress(Refusal, GpuUnreachable, OSError):
        found += freed_waiters(env, now)  # M6: within KEEP_HOURS
    _wake(found, project)


def pi_env(worker: dict[str, str], record: Mapping[str, Any], env: Mapping[str, str]) -> dict[str, str]:
    """Pi's env (D1): the worker env plus PI_LOCAL_KEY_<PROVIDER> for a local run, none for a keyless one (R26: Pi's
    block holds the literal). The test command and git keep the worker env without it (Rev 2: worker_env unchanged)."""
    local = record.get('local')
    if not isinstance(local, dict):
        return worker
    name = str(local.get('provider'))
    provider = load_models(state_dir(env)).local.get(name)
    if provider is None:
        raise Refusal(PROVIDER_GONE.format(name=name))
    key = read_key(provider, env)
    return worker if key is None else {**worker, key_env_name(provider.name): key}

"""Pi runs on the board and in agent counts (spec D2 ownership, D7 board, j240). A live run counts as a running agent of
the session that dispatched it: merge and retire refuse that session while it lives. The board's one `pi` line, the
`pi` key of the board JSON, the dispatcher's unreviewed runs, the GPU and local model server lines (text board only,
j272), the model fingerprint notes (T18: the text board takes each once). Reads only but those notes, never raises.
One PiSnapshot per board, merge plan or roadmap build: the run records are read once, however many sessions ask.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import sessions_pi_fingerprint as fingerprint
from sessions_gpu import BOARD_UNREACHABLE, freed_lines, gpu_lines
from sessions_pi_spend import display_usage, level, plan_line, refresh_levels
from sessions_pi_state import (ENDED_STATES, MODELS_FILE, NAME, RUN, RUNS_FOLDER, STATE_ENV, RunView, _run_order,
                               read_ledger, read_run, state_dir)

MONEY = '${usd:.2f}'
SHOWN_LEVELS = ('warn', 'wind-down', 'spent')  # the board names a level only from warn up
UNREVIEWED = 'pi: {runs} done, not reviewed: pi verdict RUN accepted|rejected, then pi land RUN or pi clean RUN.'
LOCAL_UNREADABLE = 'Local model: record unreadable.'


def _today(stamp: object, now: datetime) -> bool:
    if not isinstance(stamp, str):
        return False
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    if moment.tzinfo is None:
        return False
    return moment.astimezone().date() == now.astimezone().date()


def _run_names(folder: Path) -> list[str]:
    """Run ids with a record in the runs folder, in run order; none when the folder is missing."""
    return sorted((path.stem for path in folder.glob('*.json') if RUN.fullmatch(path.stem)), key=_run_order)


class PiSnapshot:
    """The Pi run records as they stood once. `broken`: the state could not be named or a record could not be read:
    the board shows what it read, merge counts it as an agent running (fails closed, never open). A record that cannot
    be read is skipped, never the whole count zeroed."""

    def __init__(self, state: Path | None) -> None:
        self.state = state
        self.views: list[RunView] = []
        self.broken = state is None
        self._ledger: list[dict[str, Any]] | None = None
        self._ledger_broken = False
        self.live_counts: Counter[Any] = Counter()
        self.ownerless = False
        if state is None:
            return
        try:
            names = _run_names(state / RUNS_FOLDER)
        except Exception:
            self.broken = True
            return
        for run in names:
            try:
                view = read_run(state, run)
            except Exception:  # a record locked or damaged this moment
                self.broken = True
                continue
            if view is not None:
                self.views.append(view)
        self.live_counts = Counter(view.record.get('dispatcher') for view in self.views if view.live)
        self.ownerless = any(view.live and not isinstance(view.record.get('dispatcher'), str) for view in self.views)

    def live(self, session_id: str, strict: bool = False) -> int:
        """Live runs this session dispatched: each an agent of it. `strict` (merge): unreadable state, or a live run
        with no dispatcher on record, counts as one more for every session (M7b.2): a flag for merge's any-agent test,
        never a count of runs."""
        extra = 1 if strict and (self.broken or self.ownerless) else 0
        return self.live_counts.get(session_id, 0) + extra

    def ledger(self) -> list[dict[str, Any]] | None:
        """The ledger, read once; None when it cannot be read (M7b.1: never read as empty)."""
        if self._ledger is None and not self._ledger_broken:
            try:
                self._ledger = read_ledger(self.state) if self.state is not None else []
            except Exception:
                self._ledger_broken = True
        return self._ledger

    def unreviewed(self, session_id: str) -> list[str]:
        """Run ids this session dispatched that ended `done` with no verdict line in the ledger (not failed ones),
        not cleaned (N3). A ledger that cannot be read: none (M7b.1)."""
        lines = self.ledger()
        if lines is None:
            return []
        judged = {line.get('run') for line in lines if line.get('kind') == 'verdict'}
        return [view.run for view in self.views if not view.live and view.record.get('state') == 'done'
                and not view.record.get('cleaned') and view.record.get('dispatcher') == session_id
                and view.run not in judged]

    def _run_counts(self, now: datetime) -> dict[str, Any]:
        ended = [view for view in self.views if not view.live and view.record.get('state') in ENDED_STATES
                 and _today(view.record.get('ended'), now)]
        return {'running': [{'run': view.run, 'model': view.record.get('model'), 'job': view.record.get('job')}
                            for view in self.views if view.live],
                'doneToday': sum(1 for view in ended if view.record.get('state') == 'done'),
                'failedToday': sum(1 for view in ended if view.record.get('state') != 'done')}

    def summary(self, now: datetime, take_notes: bool = False) -> dict[str, Any] | None:
        """Pi facts or a read-only legacy name diagnostic. Other configuration errors hide the summary.
        Only the text board consumes pending fingerprint notes."""
        from sessions_pi_models import ModelDiagnostic, models_for_display

        state = self.state
        if state is None:
            return None
        try:
            configured = (state / MODELS_FILE).is_file()
            models = models_for_display(state)
            if isinstance(models, ModelDiagnostic):
                counts = self._run_counts(now)
                for item in counts['running']:
                    item['job'] = item['run'].split('-', 1)[0]
                    if not isinstance(item['model'], str) or not NAME.fullmatch(item['model']):
                        item['model'] = None
                return {**counts, 'spend': [], 'diagnostic': {'warning': models.warning,
                                                             'budgets': list(models.budgets)}}
            lines = self.ledger()
            if lines is None:
                return None
            spends, plan = display_usage(state, now, models, lines, self.views)
            if not configured and not plan:
                return None
            spend = [{'provider': provider, 'usd': round(found.total, 6), 'budget': cap,
                      'workersUsd': round(found.workers, 6), 'sessionsUsd': round(found.sessions, 6),
                      'level': level(found.total, cap)} for provider, (found, cap) in spends.items()]
        except Exception:  # the board always answers
            return None
        try:  # the Pi hook's level file follows what the board shows (spends hold every capped provider)
            if configured:
                refresh_levels(state, now, spends)
        except Exception:  # advisory: the summary stands without it
            pass
        try:  # a damaged fingerprints.json: no notes here (a run refuses on it and says so)
            notes = fingerprint.notes(state, now, take=take_notes)
        except Exception:
            notes = []
        return {**self._run_counts(now), 'spend': spend, 'plan': plan, **({'notes': notes} if notes else {})}

    def board_lines(self, session_id: str, now: datetime, root: str | os.PathLike[str] | None = None) -> list[str]:
        """The board's Pi lines: the summary line, and the caller's unreviewed runs. Empty without models or plan use.
        `root` = the board's project: freed GPU waiters show for it (no root: none shown)."""
        summary = self.summary(now, take_notes=True)
        if summary is None:
            return []
        if 'diagnostic' in summary:
            return [pi_line(summary)]
        waiting = self.unreviewed(session_id) if session_id else []
        return [pi_line(summary), *summary.get('notes', []), *self.machine_lines(now, root)] + (
            [UNREVIEWED.format(runs=', '.join(waiting))] if waiting else [])

    def machine_lines(self, now: datetime, root: str | os.PathLike[str] | None = None) -> list[str]:
        """The GPU's lines (record unreachable: one short line), the waiters a release freed (R2: on every project's
        board) and each local model server's. Read only: no lock taken, gpu.json and server.json never written.
        sessions.py gpu and pi local status say the same."""
        if self.state is None:
            return []
        env = {STATE_ENV: str(self.state)}
        try:
            lines = gpu_lines(env, now)
        except Exception:  # GpuUnreachable or worse: the board always answers
            lines = [BOARD_UNREACHABLE]
        if root is not None:
            try:
                lines += freed_lines(env, root, now)
            except Exception:  # same record, same answer: the line above already says it
                pass
        try:
            import sessions_pi_server  # lazy: it imports the GPU module and the process seams
            return lines + sessions_pi_server.status_lines(env, now)
        except Exception:  # ledger T8-M2: said, never a silence that reads as no server
            return [*lines, LOCAL_UNREADABLE]


def pi_snapshot(env: Mapping[str, str] | None = None, state: Path | None = None) -> PiSnapshot:
    """The runs now: `state` ({pi_state}), else the one `env` (default: this process's) names."""
    try:
        return PiSnapshot(state if state is not None else state_dir(os.environ if env is None else env))
    except Exception:  # the folder cannot even be named
        return PiSnapshot(None)


def pi_line(summary: Mapping[str, Any]) -> str:
    """`pi: 1 running (j7-1 haiku), 2 done, 0 failed today; anthropic $1.20 of $20.00`; a provider at warn or worse
    adds its level: `anthropic $185.00 of $200.00 (wind-down)`."""
    running = summary['running']
    if 'diagnostic' in summary:
        diagnostic = summary['diagnostic']
        counts = f"pi: {len(running)} running, {summary['doneToday']} done, {summary['failedToday']} failed today."
        return ' '.join([counts, diagnostic['warning'], *diagnostic['budgets']])
    names = ', '.join(f"{item['run']} {item['model'] or '?'}" for item in running)
    money = '; '.join(f"{item['provider']} " + MONEY.format(usd=item['usd'])
                      + (' of ' + MONEY.format(usd=item['budget']) if item['budget'] is not None else '')
                      + (f" ({item['level']})" if item.get('level') in SHOWN_LEVELS else '')
                      for item in summary['spend'])
    plans = ''.join('; ' + plan_line(item) for item in summary.get('plan', []))
    return (f"pi: {len(running)} running" + (f' ({names})' if names else '')
            + f", {summary['doneToday']} done, {summary['failedToday']} failed today"
            + (f'; {money}' if money else '') + plans)


def pi_summary(state: Path, now: datetime) -> dict[str, Any] | None:
    return pi_snapshot(state=state).summary(now)


def live_for(session_id: str, state: Path | None = None) -> int:
    """Live Pi runs a session dispatched (one read of the runs: a caller asking for many sessions takes a snapshot)."""
    return pi_snapshot(state=state).live(session_id)


def unreviewed_for(session_id: str, state: Path | None = None) -> list[str]:
    return pi_snapshot(state=state).unreviewed(session_id)

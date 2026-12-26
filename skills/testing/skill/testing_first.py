"""First look: the map's `first_look` commands, a few seconds of cheap checks (lists, pins, copies) that often fail a
job's run. Goes before a heavy run joins the queue, so such a failure costs no wait and no job run. Its tests stay
in their own targets: a pass proves nothing and is never recorded."""
from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import testing_turn
from testing_queue import Queue
from testing_records import BEHIND_ENV

FIRST_SECONDS = 60  # all commands together; a slower one is left out: the look must stay cheap beside the wait it saves
NAME = 'first-look'
HELP = 'go to the queue without the map\'s first_look checks (a failure there that is not this change\'s)'


def failed(config: Any, root: Path, records: Sequence[Mapping[str, Any]], plan: Any, report: Any, hooks: Any) -> bool:
    """Whether the look found a failing test: the run ends before it waits. A look that cannot start, times out or
    breaks in another way never holds the run (exit 1 counts as failed tests, a missing pytest's too: --no-first-look);
    nor a nested or behind run, which nobody would start again, nor one with a place in the queue: it has looked."""
    if not config.first_look or os.environ.get(BEHIND_ENV) or testing_turn.nested(os.environ):
        return False
    if not any(hooks._is_heavy(config, records, unit, plan.full) for unit in plan.units if unit not in plan.reused):
        return False
    key = testing_turn.worktree_key(root)
    if any(ticket.key == key for ticket in Queue(testing_turn.folder(os.environ)).listing()):
        return False
    clock, failures = time.monotonic(), 0
    with tempfile.TemporaryDirectory(prefix='sinter-tests-', ignore_cleanup_errors=True) as temp:
        work = Path(temp) / f'{NAME}-{key[:16]}'  # {basetemp} takes this name: one folder per worktree, used again
        for folder in ('logs', 'junit'):
            (work / folder).mkdir(parents=True)
        for index, argv in enumerate(config.first_look):  # every command: one round shows all there is to fix
            left = max(FIRST_SECONDS - (time.monotonic() - clock), 1)
            outcome = hooks.run_command(f'{NAME}-{index + 1}', argv, root, work, left, False)
            if outcome.word == 'FAIL' and outcome.exit == 1 and outcome.reason != 'timeout':  # 1 = tests failed
                report.result(outcome, keep_log=False)
                failures += 1
            elif outcome.word != 'PASS':
                report.note(f'{outcome.name}: no answer ({outcome.reason or f"exit {outcome.exit}"}): left out')
    testing_turn.spend(time.monotonic() - clock)
    report.note(f'{NAME}: {time.monotonic() - clock:.0f} s before the queue, {failures or "nothing"} failed')
    if failures:
        report.note(f'{NAME} failed: nothing else ran, nothing recorded. Fix it and run the same line again; not this '
                    'change\'s failure: add --no-first-look')
    return bool(failures)

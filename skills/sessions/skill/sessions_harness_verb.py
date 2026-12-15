"""`sessions.py harnesses [--json]` (j530 D6): the harness table, read-only; no project, store or session needed.
Dispatched before the Pi and Antigravity gates, beside `role show`."""
from __future__ import annotations

import argparse
import json

import harness_table


def add_harnesses_parser(commands: argparse._SubParsersAction) -> None:
    verb = commands.add_parser('harnesses', help='what Sinter can do with each harness: wake, resume, status')
    verb.add_argument('--json', action='store_true', help='the table file as it is, after validation')


def run_harnesses(as_json: bool) -> int:
    """Text: one line per harness. JSON: the validated file unchanged. Damaged table: one line, exit 1."""
    try:
        table = harness_table.load()  # validates first: --json never prints a table that fails the checks
        if as_json:
            print(json.dumps(json.loads(harness_table.TABLE_FILE.read_text(encoding='utf-8')), indent=1))
            return 0
    except (harness_table.HarnessTableError, OSError, ValueError) as error:  # file changed after load: same line
        reason = error.reason if isinstance(error, harness_table.HarnessTableError) else str(error)
        print(json.dumps({'error': reason}) if as_json else reason)
        return 1
    for harness in table.harnesses.values():
        print(f'{harness.label}: wake {harness.wake}; resume {_resume_word(harness.resume)}; status {harness.status}')
    return 0


def _resume_word(resume: harness_table.Resume) -> str:
    if resume.by_id:
        return 'by id'
    return 'picker' if resume.picker is not None else 'none'
